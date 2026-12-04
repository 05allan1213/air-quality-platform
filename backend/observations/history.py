"""The Worker owns all staged bytes. Queue messages contain only attempt UUIDs."""

import fcntl
import io
import os
import stat
from datetime import timedelta
from uuid import UUID

from accounts.research_session import SessionCheck, lock_users_and_groups
from django.db import transaction
from django.db.models import Q
from kombu.exceptions import OperationalError
from samples.normalization import Rejected

from .controlled_storage import bound_directory, register_volume
from .disposition import PACKAGE_SCOPE, clear_stage, private_dir
from .import_uci import MAX_ARCHIVE_BYTES, PROFILE, read_archive, validate_archive
from .loss import require_continuous
from .models import ImportAttempt, Product, StagedInput
from .normalization import CONCENTRATIONS
from .policy import REQUIRED, Denied, Scope, actor, applicable, clock, locked_product
from .revisions import Candidate, ingest_batch
from .uci_catalog import NAMESPACE, STATIONS, WINDOWS


def source_product():
    pk = (
        Product.objects.filter(
            source__namespace=NAMESPACE, code="uci501", family="H", synthetic=False
        )
        .values_list("pk", flat=True)
        .first()
    )
    return locked_product(pk)


def check_import(product, actor_id, *, stage=None, now=None):
    actor(actor_id, "import_history")
    now = now or clock()
    if stage is not None and (
        stage.volume_generation is None or not stage.created_at <= now < stage.expires_at
    ):
        raise Denied("invalid_stage")
    grants = list(product.usegrant_set.filter(revoked_at__isnull=True))

    def require(operation, scope, fields):
        applicable(product, operation, scope, fields, now, grants)
        if stage is not None and operation in {"retain_raw", "retain_normalized"}:
            require_continuous(product, operation, scope, fields, now, since=stage.created_at)

    for operation in ("acquire_file", "process_local", "retain_raw"):
        require(operation, PACKAGE_SCOPE, {"archive"})
    require("retain_normalized", PACKAGE_SCOPE, {"batch_identity"})
    for station in STATIONS:
        for start, end in WINDOWS:
            for offset in range((end - start).days):
                day = start + timedelta(days=offset)
                for indicator in CONCENTRATIONS:
                    scope = Scope("beijing", station, indicator, day, day + timedelta(days=1))
                    require("retain_normalized", scope, REQUIRED)
                    require("process_local", scope, {"normalized"})


def stage_uci(actor_id, stream):
    with transaction.atomic():
        product = source_product()
        check_import(product, actor_id)
        volume = register_volume(private_dir())
        created = clock()
        stage = StagedInput.objects.create(
            product=product,
            source_reference_id=product.source_reference_id,
            owner_id=actor_id,
            created_at=created,
            expires_at=created + timedelta(minutes=20),
            volume_generation=volume,
        )
    try:
        with transaction.atomic():
            product = locked_product(product.pk)
            stage.refresh_from_db()
            if stage.state != "preparing":
                raise Denied("invalid_stage")
            check_import(product, actor_id, stage=stage)
            data = stream.read(MAX_ARCHIVE_BYTES + 1)
            validate_archive(io.BytesIO(data))
            check_import(product, actor_id, stage=stage)
            with bound_directory(private_dir(), stage.volume_generation) as directory_fd:
                fd = os.open(
                    str(stage.pk),
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                    0o600,
                    dir_fd=directory_fd,
                )
                with os.fdopen(fd, "wb") as out:
                    out.write(data)
            check_import(product, actor_id, stage=stage)
            stage.state = "ready"
            stage.save(update_fields=["state"])
    except Exception:
        cleanup(stage.pk)
        raise
    return stage.pk


def cleanup(stage_id):
    # Persist the obligation first. A failed unlink must be discoverable on recovery.
    with transaction.atomic():
        pk = StagedInput.objects.values_list("product_id", flat=True).get(pk=stage_id)
        locked_product(pk)
        stage = StagedInput.objects.get(pk=stage_id)
        if stage.state == "cleared":
            return
        stage.state = "cleanup_pending"
        stage.save(update_fields=["state"])
    with transaction.atomic():
        locked_product(pk)
        stage.refresh_from_db()
        if stage.state != "cleared":
            clear_stage(stage)
            ImportAttempt.objects.filter(stage=stage, state="pending").update(
                state="rejected", error_code="invalid_stage", finished_at=clock()
            )


def expire_stages(batch_size=200):
    cutoff = clock()
    pending = (
        StagedInput.objects.exclude(state="cleared")
        .filter(
            Q(expires_at__lte=cutoff)
            | Q(state="cleanup_pending")
            | Q(product__source__namespace=NAMESPACE)
        )
        .order_by("expires_at", "pk")
    )
    failed = False
    for stage_id, product_id, expires_at, state, created_at in pending.values_list(
        "pk", "product_id", "expires_at", "state", "created_at"
    ).iterator(chunk_size=batch_size):
        if expires_at > cutoff and state != "cleanup_pending":
            # Unexpired legacy UCI uploads can lose their raw-file basis before the local TTL.
            with transaction.atomic():
                product = locked_product(product_id)
                now = clock()
                try:
                    applicable(product, "retain_raw", PACKAGE_SCOPE, {"archive"}, now)
                    require_continuous(
                        product, "retain_raw", PACKAGE_SCOPE, {"archive"}, now, since=created_at
                    )
                except Denied:
                    pass
                else:
                    continue
        try:
            cleanup(stage_id)
        except OSError:
            failed = True
    if failed:
        raise OSError("stage_cleanup_pending")


def submit(actor_id, payload, *, request=None):
    actor(actor_id, "import_history")
    if (
        not isinstance(payload, dict)
        or set(payload) != {"profile", "stage_id", "reason"}
        or payload["profile"] != PROFILE
        or payload["reason"] != "historical_verification"
    ):
        raise Denied("invalid_request")
    try:
        stage_id = UUID(str(payload["stage_id"]))
    except ValueError:
        raise Denied("invalid_request") from None
    if request is not None and request.user.pk != actor_id:
        raise Denied("permission_denied")
    with transaction.atomic(durable=True):
        product = source_product()
        lock_users_and_groups({actor_id})
        auth = SessionCheck(request) if request is not None else None
        stage = (
            StagedInput.objects.select_for_update()
            .filter(
                pk=stage_id,
                product=product,
                owner_id=actor_id,
                state="ready",
                expires_at__gt=clock(),
            )
            .first()
        )
        if stage is None:
            raise Denied()
        check_import(product, actor_id, stage=stage)
        run = ImportAttempt.objects.create(
            product=product, stage=stage, actor_id=actor_id, reason=payload["reason"]
        )
        stage.state = "claimed"
        stage.save(update_fields=["state"])
        check_import(product, actor_id, stage=stage, now=auth.finish(()) if auth else clock())
    return publish(run)


def publish(run):
    from .tasks import process_history

    try:
        process_history.apply_async(args=[str(run.pk)], task_id=str(run.pk), retry=False)
        dispatch = "sent"
    except (OperationalError, TimeoutError):
        dispatch = "unconfirmed"
    ImportAttempt.objects.filter(pk=run.pk).update(dispatch=dispatch)
    return str(run.pk), dispatch


def redeliver(actor_id, attempt_id):
    with transaction.atomic(durable=True):
        product = source_product()
        actor(actor_id, "import_history")
        run = (
            ImportAttempt.objects.select_for_update()
            .filter(pk=attempt_id, product=product, actor_id=actor_id)
            .first()
        )
        if run is None:
            raise Denied()
        if run.state != "pending":
            check_import(product, actor_id)
            return str(run.pk), run.state
        if run.stage.state != "claimed":
            raise Denied("invalid_stage")
        check_import(product, actor_id, stage=run.stage)
    return publish(run)


def inspect_input(stage):
    if stage.state != "claimed" or stage.expires_at <= clock():
        raise Denied("invalid_stage")
    with (
        bound_directory(private_dir(), stage.volume_generation) as directory_fd,
        os.fdopen(
            os.open(
                str(stage.pk),
                os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                dir_fd=directory_fd,
            ),
            "rb",
        ) as stream,
    ):
        fcntl.flock(stream.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
        st = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(st.st_mode)
            or st.st_nlink != 1
            or st.st_uid != os.geteuid()
            or st.st_mode & 0o077
        ):
            raise Denied("invalid_stage")
        return read_archive(stream, fetched_at=clock())


def consume(attempt_id):
    run = ImportAttempt.objects.only("product_id", "stage_id").get(pk=attempt_id)
    started = clock()
    try:
        with transaction.atomic():
            product = locked_product(run.product_id)
            run = ImportAttempt.objects.select_for_update().get(pk=attempt_id)
            run.deliveries += 1
            run.save(update_fields=["deliveries"])
            if run.state != "pending":
                return "redelivery"
            check_import(product, run.actor_id, stage=run.stage)
            selection = inspect_input(run.stage)
            check_import(product, run.actor_id, stage=run.stage)
        with transaction.atomic():
            product = locked_product(run.product_id)
            run = ImportAttempt.objects.select_for_update().get(pk=attempt_id)
            if run.state != "pending":
                return "redelivery"
            if run.stage.state != "claimed":
                raise Denied("invalid_stage")
            batch, created = ingest_batch(
                run.actor_id,
                product.pk,
                selection.digest,
                PROFILE,
                (Candidate(r) for r in selection.rows),
                stage_id=run.stage_id,
            )
            check_import(product, run.actor_id, stage=run.stage)
            run.batch = batch
            run.state = "succeeded" if created else "duplicate"
            run.started_at, run.finished_at = started, clock()
            run.save(update_fields=["batch", "state", "started_at", "finished_at"])
    except Exception as exc:
        expected = isinstance(exc, (Rejected, Denied))
        with transaction.atomic():
            locked_product(run.product_id)
            run = ImportAttempt.objects.select_for_update().get(pk=attempt_id)
            if run.state == "pending":
                run.state = "rejected" if expected else "failed"
                run.error_code = exc.code if expected else "processing_failed"
                run.started_at, run.finished_at = started, clock()
                run.deliveries = max(run.deliveries, 1)
                run.save(
                    update_fields=["state", "error_code", "started_at", "finished_at", "deliveries"]
                )
    finally:
        cleanup(run.stage_id)
    return run.state
