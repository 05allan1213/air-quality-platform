"""One fixed-hour diagnostic request. Never publish an observation or replay a packet."""

from datetime import timedelta
from uuid import uuid4

from django.db import connection, transaction
from observations.cnemc_sources import publication_runs, station_comparison_material
from observations.models import SourceReference
from observations.policy import Denied, actor, clock

from . import schedule_segments
from .adapters import cnemc
from .adapters.transport import HTTP_DEADLINE, WireError
from .admission import HOUR, admission, budget, lock_job
from .models import Run, WorkWindow

REASON = "compare_hour"


def scope_key(window_id):
    return f"compare:{window_id}"


def source_run(job, original_id, actor_id, now):
    # Check the regular A07 scope as well as the separate A10 comparison edition.
    actor(actor_id, "review_observation")
    original = (
        publication_runs(job.product)
        .select_related("window")
        .filter(
            pk=original_id,
            job=job,
            endpoint="A07",
            request_state="responded",
            status="finished",
            batch__isnull=False,
            window__scope_key="national",
            window__closed_at__isnull=False,
            window__profile=job.profile,
            batch__profile=job.profile,
            window__selection={"mode": "all"},
        )
        .first()
    )
    if not original or original.executor_id != job.executor_id or job.city_id is not None:
        raise Denied("comparison_unavailable")
    w = original.window
    if not (
        w.target_start == w.target_start.replace(minute=0, second=0, microsecond=0)
        and w.target_end == w.target_start + HOUR
        and w.target_start <= original.reserved_at <= original.fetched_at <= now
        and now < w.target_end + HOUR
    ):
        raise Denied("comparison_stale")
    schedule_segments.check_owner(job, w.target_start, now)
    schedule_segments.check_owner(job, now, now)
    caps = admission(job, actor_id, w.target_start, w.target_end, endpoint="A07")
    if (
        publication_runs(job.product)
        .filter(
            status="finished",
            request_state="responded",
            batch__isnull=False,
            window__target_start__gt=w.target_start,
        )
        .exists()
    ):
        raise Denied("comparison_stale")
    return original, caps


def authority(run):
    original, caps = source_run(run.job, run.predecessor_id, run.actor_id, clock())
    material = station_comparison_material(run.job.product)
    if not (
        run.endpoint == "A10"
        and run.batch_id is None
        and not run.window.disposed
        and run.window.scope_key == scope_key(original.window_id)
        and (original.window.target_start, original.window.target_end)
        == (run.window.target_start, run.window.target_end)
        and material
        and SourceReference.objects.filter(
            pk=run.source_reference_id, source_id=run.job.product.source_id, **material
        ).exists()
    ):
        raise Denied("comparison_unavailable")
    return caps


@transaction.atomic(durable=True)
def _reserve_comparison(batch_id, actor_id):
    from .services import LEASE, guard_update

    pair = Run.objects.filter(batch_id=batch_id, endpoint="A07").values_list("job_id", "pk").first()
    if not pair:
        raise Denied("comparison_unavailable")
    job = lock_job(pair[0])
    original, caps = source_run(job, pair[1], actor_id, clock())
    material = station_comparison_material(job.product)
    if not material:
        raise Denied("source_scope_unverified")
    ref, _ = SourceReference.objects.get_or_create(
        source_id=job.product.source_id,
        dataset=material["dataset"],
        version=material["version"],
        defaults=material,
    )
    if not all(getattr(ref, k) == v for k, v in material.items()):
        raise Denied("source_material_mismatch")
    w = original.window
    key = scope_key(original.window_id)
    if WorkWindow.objects.filter(product=job.product, scope_key=key).exists():
        raise Denied("comparison_already_attempted")
    now = clock()
    budget(job, caps, now)
    token = uuid4()
    audit = WorkWindow.objects.create(
        product=job.product,
        scope_key=key,
        profile=job.profile,
        selection=w.selection,
        standard=w.standard,
        target_start=w.target_start,
        target_end=w.target_end,
        generation=1,
        owner=token,
        lease_until=now + LEASE,
    )
    run = Run.objects.create(
        job=job,
        window=audit,
        actor_id=actor_id,
        executor_id=job.executor_id,
        endpoint="A10",
        reason=REASON,
        predecessor=original,
        source_reference=ref,
        request_state="possible",
        status="running",
        started_at=now,
        reserved_at=now,
        generation=1,
        owner=token,
        occupied_until=now + timedelta(seconds=HTTP_DEADLINE + 2),
    )
    authority(run)
    guard_update(run, token, lease_until=now + LEASE)
    return run, w.target_start


@transaction.atomic(durable=True)
def _before_fetch(run_id, owner):
    from .services import fence, locked

    run = locked(run_id)
    fence(run, owner)
    authority(run)
    if (
        run.request_state != "possible"
        or clock() + timedelta(seconds=HTTP_DEADLINE) >= run.occupied_until
    ):
        raise Denied("comparison_reservation_expired")
    return run.occupied_until


@transaction.atomic
def finish(run_id, owner, equivalent):
    from .services import fence, guard_update, locked, terminal

    run = locked(run_id)
    fence(run, owner)
    authority(run)
    if run.request_state != "responded":
        raise Denied("comparison_unavailable")
    run.result = "comparison_match" if equivalent else "comparison_mismatch"
    run.save(update_fields=["result"])
    guard_update(run, owner, owner=None, lease_until=None, closed_at=clock(), result=run.result)
    terminal(run, "finished")


@transaction.atomic(durable=True)
def _record_failure(run_id, owner, code, *, responded=False, retry_after=None):
    from .services import locked, pause_target, release_slot, terminal

    run = locked(run_id)
    if run.reason != REASON or run.endpoint != "A10" or run.owner != owner or not run.reserved_at:
        raise Denied("comparison_unavailable")
    # Access limits are transport evidence, even after the job is paused or lease expires.
    source_failure = code in {
        "upstream_denied",
        "upstream_rate_limited",
        "transport_security",
        "unexpected_redirect",
    }
    if source_failure:
        pause_target(run, "source", code, retry_after)
    if responded and run.request_state == "possible":
        run.request_state = "responded"
        run.fetched_at = clock()
        release_slot(run, run.fetched_at)
        run.save(update_fields=["request_state", "fetched_at", "occupied_until"])
    w = run.window
    if run.status == "running" and w.owner == owner and w.generation == run.generation:
        w.owner = w.lease_until = None
        w.result = "failed"
        w.save(update_fields=["owner", "lease_until", "result"])
        terminal(run, "paused" if source_failure else "failed", code)


def compare_once(batch_id, actor_id):
    from scripts.s09_station_hour_compare import compare_station_hour
    from scripts.s09_station_hour_snapshot import load_a07_snapshot

    from .services import mark_response

    if connection.in_atomic_block or not connection.get_autocommit():
        raise Denied("comparison_requires_autocommit")
    actor(actor_id, "review_observation")
    actor(actor_id, "run_collection")
    snapshot = load_a07_snapshot(batch_id)

    run, target = _reserve_comparison(batch_id, actor_id)
    try:
        if snapshot.hour != target:
            raise Denied("comparison_unavailable")
        expires = _before_fetch(run.pk, run.owner)
        if clock() + timedelta(seconds=HTTP_DEADLINE) >= expires:
            raise Denied("comparison_reservation_expired")
        body, fetched = cnemc.fetch(
            "A10", None, "", target, synthetic=run.job.product.synthetic, reserved_until=expires
        )
        mark_response(run.pk, run.owner, fetched)
        # A07's standard declaration is not evidence that the A10 service uses it.
        summary = compare_station_hour(body, snapshot, fetched_at=fetched)
        del body
        finish(run.pk, run.owner, summary["equivalent"])
        return summary | {"comparison_run": str(run.pk), "reserved_at": run.reserved_at.isoformat()}
    except WireError as exc:
        _record_failure(
            run.pk,
            run.owner,
            exc.code,
            responded=exc.responded,
            retry_after=exc.retry_after,
        )
        raise
    except Exception:
        _record_failure(run.pk, run.owner, "comparison_failed")
        raise
