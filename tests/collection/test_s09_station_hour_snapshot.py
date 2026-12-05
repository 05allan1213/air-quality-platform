import json
from decimal import Decimal
from uuid import uuid4

import pytest
from collection import services
from collection.adapters import cnemc
from collection.models import Job, Run
from collection.registration import install
from django.db import connection, transaction
from observations.models import Receipt, SiteEpoch, SourceReference, StationRevision
from observations.policy import clock
from psycopg.types.range import Range

from scripts.s09_station_hour_snapshot import load_a07_snapshot

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def publish(settings, django_user_model, monkeypatch):
    settings.CNEMC_FIXTURE_HTTP = True
    actor = django_user_model.objects.create_superuser(username="F-station-snapshot")
    ids = install(
        actor.pk,
        {
            "namespace": "cnemc.fixture",
            "collection_limits": dict(
                min_interval_seconds=0,
                period_seconds=60,
                max_requests=100,
                max_concurrent=1,
            ),
            "products": [
                dict(
                    code="station-national-hour",
                    evidence="F",
                    attribution="F",
                    source_reference={
                        "dataset": "Loopback A07 fixture",
                        "version": "r0810-station-national-f-v1",
                    },
                )
            ],
            "jobs": [
                dict(product="station-national-hour", executor=actor.pk, selection={"mode": "all"})
            ],
        },
    )
    job = Job.objects.get(pk=ids["jobs"][0])
    services.change_job(actor.pk, job.pk, "resume")
    monkeypatch.setattr(services, "publish", lambda run_id: None)
    hour = clock().replace(minute=0, second=0, microsecond=0)
    row = dict(
        StationCode="0201F",
        PositionName="F Station",
        CityCode="999999",
        Area="F City",
        TimePoint=f"/Date({int(hour.timestamp()) * 1000})/",
        AQI=31,
        PM2_5=0,
        PM10=32,
        SO2="NA",
        NO2=4,
        CO="<0.2",
        O3=21,
    )

    def run_with(*, overrides=None, remove=(), extra=()):
        body = row | (overrides or {})
        for field in remove:
            del body[field]

        def fetch(endpoint, *_args, **kwargs):
            assert endpoint == "A07" and kwargs["synthetic"] is True
            return json.dumps([body, *extra]).encode(), clock()

        monkeypatch.setattr(cnemc, "fetch", fetch)
        request = dict(
            job=job.pk, target=hour.isoformat(), request_id=str(uuid4()), reason="manual"
        )
        scheduled = services.submit(actor.pk, request)
        services.execute(scheduled.pk)
        completed = Run.objects.get(pk=scheduled.pk)
        assert completed.status == "finished" and completed.batch_id
        return completed

    return run_with


def test_original_batch_survives_later_current_revision(publish):
    run = publish()
    original = StationRevision.objects.get(key__indicator="AQI", revision_no=1)
    StationRevision.objects.filter(pk=original.pk).update(is_current=False)
    StationRevision.objects.create(
        key=original.key,
        actor=original.actor,
        kind="source_revision",
        is_current=True,
        revision_no=2,
        value=45,
        quality="valid",
        unit="1",
    )
    snapshot = load_a07_snapshot(run.batch_id)
    assert snapshot.batch_id == run.batch_id
    assert snapshot.hour == run.window.target_start
    assert snapshot.manifest_count == len(snapshot.cells) == 7
    assert snapshot.rejected_rows == snapshot.rejected_cells == snapshot.absent_cells == 0
    cells = {cell.indicator: cell for cell in snapshot.cells}
    aqi = cells["AQI"]
    assert aqi.value == Decimal("31") and aqi.standard_series == "unknown"
    assert (aqi.station_code, aqi.station_name, aqi.city_code, aqi.city_name) == (
        "0201F",
        "F Station",
        "999999",
        "F City",
    )
    assert aqi.site_epoch_id == original.key.site_epoch_id
    assert cells["PM2.5"].value == 0 and cells["PM2.5"].quality == "valid"
    assert cells["SO2"].value is None and cells["SO2"].issue == "missing_na"
    assert (cells["CO"].censor_limit, cells["CO"].censor_direction) == (Decimal("0.2"), "<")


def test_snapshot_uses_run_and_batch_material_not_current_product_pointer(publish):
    run = publish()
    before = load_a07_snapshot(run.batch_id)
    product = run.job.product
    product.source_reference = SourceReference.objects.create(
        source=product.source,
        dataset="F other dataset",
        version="F other version",
        checked_on=before.hour.date(),
        source_url="https://example.invalid",
    )
    product.save(update_fields=["source_reference"])
    assert load_a07_snapshot(run.batch_id) == before


def test_manifest_reconciles_row_rejection_bad_measure_and_absent_field(publish):
    run = publish(overrides={"PM10": False}, remove=("O3",), extra=(None,))
    snapshot = load_a07_snapshot(run.batch_id)
    assert snapshot.manifest_count == 7
    assert len(snapshot.cells) == 5
    assert (snapshot.rejected_rows, snapshot.rejected_cells, snapshot.absent_cells) == (1, 1, 1)


@pytest.mark.parametrize(
    ("defect", "error"),
    [
        ("missing", "unreconciled_a07_manifest"),
        ("wrong_revision", "unverified_a07_receipt"),
        ("wrong_period", "unverified_a07_directory"),
        ("redacted", "unverified_a07_batch"),
        ("bad_quality", "unverified_a07_quality"),
    ],
)
def test_unverifiable_evidence_is_not_silently_excluded(publish, defect, error):
    run = publish()
    receipt = Receipt.objects.get(batch_id=run.batch_id, collection_item__indicator="AQI")
    if defect == "missing":
        receipt.delete()
    elif defect == "wrong_revision":
        other = Receipt.objects.get(batch_id=run.batch_id, collection_item__indicator="PM10")
        Receipt.objects.filter(pk=receipt.pk).update(station_revision_id=other.station_revision_id)
    elif defect == "wrong_period":
        SiteEpoch.objects.update(active_period=Range(run.window.target_end, None))
    elif defect == "redacted":
        run.batch.redacted = True
        run.batch.save(update_fields=["redacted"])
    else:
        rev = receipt.station_revision
        rev.provenance["issue"] = "missing_na"
        rev.save(update_fields=["provenance"])
    with pytest.raises(ValueError, match=error):
        load_a07_snapshot(run.batch_id)


def test_requires_standalone_read_only_repeatable_read_transaction(publish):
    run = publish()
    statements = []

    def wrap(execute, sql, params, many, context):
        statements.append(sql)
        return execute(sql, params, many, context)

    with connection.execute_wrapper(wrap):
        load_a07_snapshot(run.batch_id)
    assert statements[0] == "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
    assert all(sql.startswith(("SELECT ", "SET ")) for sql in statements)
    with transaction.atomic(), pytest.raises(ValueError, match="requires_standalone_postgresql"):
        load_a07_snapshot(run.batch_id)
