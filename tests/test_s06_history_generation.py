"""Exercise the UCI input lifecycle with synthetic bytes in a private directory."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from io import BytesIO
from queue import Queue
from threading import Event

import pytest
from django.db import transaction
from legacy_receipts import grant_count
from observations import history, import_uci, revisions
from observations.models import (
    Batch,
    ImportAttempt,
    Receipt,
    SiteEpoch,
    StagedInput,
    StationObservation,
    StationRevision,
)
from observations.normalization import BatchContext, normalize
from observations.policy import Denied, clock
from observations.uci_catalog import register_uci
from observations.uci_source import is_uci_import_batch, uci_receipt_lineage
from s02_support import in_db_session, observe_db

pytestmark = pytest.mark.django_db(transaction=True)
PAYLOAD = b"synthetic input for historical generation regression"


@pytest.fixture
def source(django_user_model, settings, tmp_path, monkeypatch):
    user = django_user_model.objects.create_user("historical_operator", is_superuser=True)
    product = register_uci(user.pk)
    tmp_path.chmod(0o700)
    settings.S02_STAGE_DIR = str(tmp_path)

    def validate(stream):
        assert stream.read() == PAYLOAD
        return import_uci.SHA256

    def read(stream, *, fetched_at):
        validate(stream)
        return import_uci.Selection(import_uci.SHA256, (sample(fetched_at),), 1, 1, len(PAYLOAD))

    monkeypatch.setattr(history, "validate_archive", validate)
    monkeypatch.setattr(history, "read_archive", read)
    monkeypatch.setattr(history, "publish", lambda run: (str(run.pk), "unconfirmed"))
    return user, product, tmp_path


def sample(fetched_at):
    return normalize(
        import_uci.NORMALIZATION,
        {
            "object_code": "Changping",
            "indicator": "PM2.5",
            "source_time": "2013-03-01T00:00:00",
            "raw_unit": "µg/m³",
            "raw_value": "12",
            "row_locator": "synthetic:1",
        },
        BatchContext(fetched_at),
    )


def stage(user):
    return history.stage_uci(user.pk, BytesIO(PAYLOAD))


def submit(user, stage_id):
    attempt_id, _ = history.submit(
        user.pk,
        {"profile": import_uci.PROFILE, "stage_id": stage_id, "reason": "historical_verification"},
    )
    return ImportAttempt.objects.get(pk=attempt_id)


def expire(*stage_ids):
    StagedInput.objects.filter(pk__in=stage_ids).update(expires_at=clock())


def test_expired_stages_cannot_be_submitted_or_retried_and_fresh_archive_deduplicates(source):
    user, product, _ = source
    ready = stage(user)
    claimed = stage(user)
    attempt = submit(user, claimed)

    expire(ready, claimed)
    with pytest.raises(Denied):
        submit(user, ready)
    with pytest.raises(Denied):
        history.redeliver(user.pk, attempt.pk)
    with pytest.raises(Denied):
        revisions.ingest_batch(
            user.pk,
            product.pk,
            import_uci.SHA256,
            import_uci.PROFILE,
            [revisions.Candidate(sample(clock()))],
            stage_id=claimed,
        )
    assert not Batch.objects.filter(product=product).exists()

    history.expire_stages()
    with pytest.raises(Denied):
        submit(user, ready)
    fresh = submit(user, stage(user))
    assert history.consume(fresh.pk) == "succeeded"
    duplicate = submit(user, stage(user))
    assert history.consume(duplicate.pk) == "duplicate"
    fresh.refresh_from_db()
    duplicate.refresh_from_db()
    assert fresh.batch_id == duplicate.batch_id
    assert Receipt.objects.filter(batch=fresh.batch).count() == 1
    assert grant_count() == 0


def test_stage_reaper_leaves_an_unexpired_stage_and_its_input(source):
    user, _, root = source
    stage_id = stage(user)
    history.expire_stages()
    assert (root / str(stage_id)).is_file()
    attempt = submit(user, stage_id)
    assert history.consume(attempt.pk) == "succeeded"


def test_unreferenced_legacy_stage_cannot_be_submitted(source):
    user, product, root = source
    stage_id = stage(user)
    StagedInput.objects.filter(pk=stage_id).update(source_reference=None)
    with pytest.raises(Denied, match="invalid_stage"):
        submit(user, stage_id)
    assert not ImportAttempt.objects.exists()
    stage_row = StagedInput.objects.get(pk=stage_id, product=product)
    assert stage_row.state == "ready" and (root / str(stage_id)).is_file()
    expire(stage_id)
    history.expire_stages()
    assert not (root / str(stage_id)).exists()


def test_replayed_legacy_archive_keeps_its_original_batch_scope(source):
    user, product, _ = source
    legacy = Batch.objects.create(
        product=product, profile=import_uci.PROFILE, identity=import_uci.SHA256
    )
    attempt = submit(user, stage(user))
    assert history.consume(attempt.pk) == "rejected"
    attempt.refresh_from_db()
    legacy.refresh_from_db()
    assert attempt.error_code == "unverified_historical_batch"
    assert attempt.batch_id is None and Batch.objects.count() == 1
    assert legacy.source_reference_id is None and not legacy.receipts.exists()
    assert attempt.stage.source_reference_id == product.source_reference_id


def test_uci_receipt_lineage_checks_archive_dataset_and_projection(source):
    user, product, _ = source
    epoch = SiteEpoch.objects.get(station__source=product.source, name="Changping")
    datum = sample(clock())
    key = StationObservation.objects.create(
        product=product,
        site_epoch=epoch,
        object_code=datum.object_code,
        indicator=datum.indicator,
        report_kind=datum.time.report_kind,
        window_definition=datum.time.window_definition,
        standard_series=datum.standard_series,
        observed_at_utc=datum.time.observed_at_utc,
        source_local_date=datum.time.source_local_date,
    )
    revision = StationRevision.objects.create(
        key=key,
        revision_no=1,
        value=datum.value,
        unit=datum.unit,
        quality="valid",
        actor=user,
        kind="initial",
        is_current=True,
    )
    batch = Batch.objects.create(
        product=product,
        profile=import_uci.PROFILE,
        identity=import_uci.SHA256,
        source_reference_id=product.source_reference_id,
    )
    receipt = Receipt.objects.create(
        batch=batch, station_revision=revision, rule_version=1, ordinal=1, outcome="first"
    )
    matched = Receipt.objects.filter(uci_receipt_lineage(product))
    assert is_uci_import_batch(product, batch) and matched.get() == receipt
    StationObservation.objects.filter(pk=key.pk).update(
        observed_at_utc=datum.time.observed_at_utc + timedelta(days=2),
        source_local_date=datum.time.source_local_date + timedelta(days=2),
    )
    assert not matched.exists()
    StationObservation.objects.filter(pk=key.pk).update(
        observed_at_utc=datum.time.observed_at_utc, source_local_date=datum.time.source_local_date
    )
    Batch.objects.filter(pk=batch.pk).update(identity="not-the-official-archive")
    batch.refresh_from_db()
    assert not is_uci_import_batch(product, batch) and not matched.exists()
    legacy = Batch.objects.create(
        product=product, profile=import_uci.PROFILE, identity=import_uci.SHA256
    )
    Receipt.objects.filter(pk=receipt.pk).update(batch=legacy)
    assert not is_uci_import_batch(product, legacy) and not matched.exists()


def test_stage_registration_cannot_read_stream_after_expiry_cleanup(source, monkeypatch):
    user, product, root = source
    registered = Event()
    proceed = Event()
    read = Event()
    actual = StagedInput.objects.create

    class TracedUpload(BytesIO):
        def read(self, size=-1):
            read.set()
            return super().read(size)

    def pause_after_registration_commit(**values):
        stage = actual(**values)

        def wait_before_read():
            registered.set()
            assert proceed.wait(20)

        transaction.on_commit(wait_before_read)
        return stage

    monkeypatch.setattr(StagedInput.objects, "create", pause_after_registration_commit)
    pid_queue = Queue()
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(
            in_db_session, pid_queue, lambda: history.stage_uci(user.pk, TracedUpload(PAYLOAD))
        )
        try:
            pid_queue.get(timeout=5)
            assert registered.wait(10)
            staged = StagedInput.objects.get(product=product, state="preparing")
            expire(staged.pk)
            history.expire_stages()
        finally:
            proceed.set()
        with pytest.raises(Denied):
            future.result(timeout=15)

    assert not read.is_set()
    staged.refresh_from_db()
    assert staged.state == "cleared" and not (root / str(staged.pk)).exists()


def test_parsed_rows_cannot_commit_after_expiry_cleanup(source, monkeypatch):
    user, _, root = source
    stage_id = stage(user)
    attempt = submit(user, stage_id)
    parsed = Event()
    proceed = Event()
    actual = history.read_archive

    def pause_after_parse_commit(stream, *, fetched_at):
        selection = actual(stream, fetched_at=fetched_at)

        def wait_between_transactions():
            parsed.set()
            assert proceed.wait(20)

        transaction.on_commit(wait_between_transactions)
        return selection

    monkeypatch.setattr(history, "read_archive", pause_after_parse_commit)
    pid_queue = Queue()
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(in_db_session, pid_queue, lambda: history.consume(attempt.pk))
        try:
            worker_pid = pid_queue.get(timeout=5)
            assert parsed.wait(10)
            with observe_db() as observer:
                record = observer.execute(
                    "SELECT state, deliveries, pg_backend_pid() "
                    "FROM observations_importattempt WHERE id = %s",
                    (attempt.pk,),
                ).fetchone()
                assert record[:2] == ("pending", 1) and record[2] != worker_pid
            expire(stage_id)
            history.expire_stages()
        finally:
            proceed.set()
        assert future.result(timeout=15) in {"rejected", "redelivery"}

    attempt.refresh_from_db()
    assert (attempt.state, attempt.batch_id) == ("rejected", None)
    assert StagedInput.objects.get(pk=stage_id).state == "cleared"
    assert not (root / str(stage_id)).exists()
    with observe_db() as observer:
        for relation in ("batch", "stationobservation", "stationrevision", "receipt"):
            assert observer.execute(f"SELECT count(*) FROM observations_{relation}").fetchone() == (
                0,
            )


def test_history_lookup_recovers_only_original_actor_stage_command(
    source, django_user_model, monkeypatch
):
    from django.test import Client
    from observations.stage_storage import clear_stage

    user, _, _ = source
    other = django_user_model.objects.create_superuser("other-history-reader")
    submissions = []

    def publish(attempt):
        submissions.append(attempt.pk)
        return str(attempt.pk), "unconfirmed"

    monkeypatch.setattr(history, "publish", publish)
    stages = [stage(user) for _ in range(2)]
    attempts = [submit(user, stage_id) for stage_id in stages]
    clear_stage(StagedInput.objects.get(pk=stages[0]))
    web = Client()
    web.force_login(user)
    url = "/api/v1/admin/command-receipts/lookup/"

    def lookup(target, **overrides):
        command = {
            "stage_id": target,
            "profile": import_uci.PROFILE,
            "reason": "historical_verification",
        }
        return web.post(
            url,
            {"family": "history_import", "target": target, "command": command | overrides},
            content_type="application/json",
        )

    for i in (0, 1, 0):
        result = lookup(stages[i])
        assert (result.status_code, result.json()) == (200, {"attempt_id": str(attempts[i].pk)})
    assert lookup(stages[0], stage_id=stages[1]).status_code == 404
    assert lookup("not-uuid").status_code == 400
    web.force_login(other)
    assert lookup(stages[1]).json() == {"code": "not_found"}
    web.force_login(user)
    assert lookup(stages[0]).status_code == 200
    assert ImportAttempt.objects.count() == len(submissions) == 2


def test_expiry_clears_only_the_expired_upload(source):
    user, _, root = source
    stage_id = stage(user)
    other = stage(user)
    attempt = submit(user, stage_id)
    expire(stage_id)
    history.expire_stages()
    attempt.refresh_from_db()
    assert not (root / str(stage_id)).exists()
    assert (attempt.state, attempt.error_code) == ("rejected", "invalid_stage")
    assert (root / str(other)).is_file()


def test_import_keeps_source_version_attached_at_upload(source):
    from tests.test_v4_sources import reference

    user, product, _ = source
    before = product.source_reference
    stage_id = stage(user)
    product.source_reference = reference(product.source, "v2")
    product.save(update_fields=["source_reference"])
    with pytest.raises(Denied, match="source_reference_required"):
        stage(user)
    attempt = submit(user, stage_id)
    assert history.consume(attempt.pk) == "succeeded"
    attempt.refresh_from_db()
    assert attempt.stage.source_reference_id == attempt.batch.source_reference_id == before.pk
