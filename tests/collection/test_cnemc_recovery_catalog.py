"""F station relocation and historical A10 isolation on disposable PostgreSQL."""

import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from collection import services
from collection.adapters import cnemc
from collection.models import Job, Run
from collection.registration import install
from observations.catalog import relocate
from observations.models import SiteEpoch, StationIdentifier, StationObservation
from observations.policy import Denied, clock
from observations.queries import read_current

from tests.collection.test_cnemc_jobs import manifest, submit

pytestmark = pytest.mark.django_db(transaction=True)
HOUR = timedelta(hours=1)
LOCAL = ZoneInfo(cnemc.TIMEZONE)


@pytest.fixture
def station_setup(settings, django_user_model, monkeypatch):
    settings.CNEMC_FIXTURE_HTTP = True
    operator = django_user_model.objects.create_superuser(username="F-station-edge")
    config = manifest()
    config["stations"] = config["stations"][:1]
    spec = config["jobs"][0]
    spec.update(executor=operator.pk, expected={"F-01": ["AQI"]}, roster_basis="F roster")
    spec["selection"]["objects"] = spec["expected"]
    monkeypatch.setattr(services, "publish", lambda pk: None)
    return operator, config


def start_job(operator, config):
    job = Job.objects.get(pk=install(operator.pk, config)["jobs"][0])
    services.change_job(operator.pk, job.pk, "resume")
    return job


def publication(monkeypatch, at, samples):
    # Shift the source publication clock only. Reservations and leases use real time.
    live = services.can_fetch
    monkeypatch.setattr(services, "can_fetch", lambda job, end, now: live(job, end, at[0]))
    calls = []

    def fetch(endpoint, code, name, target, *, synthetic):
        assert synthetic
        calls.append((endpoint, target))
        position, value = samples[target]
        row = dict(
            StationCode="F-01",
            PositionName=position,
            Area="F City",
            TimePoint=target.astimezone(LOCAL).isoformat(),
            AQI=value,
        )
        if endpoint == "A07":
            row["CityCode"] = "999999"
        return json.dumps([row]).encode(), clock()

    monkeypatch.setattr(cnemc, "fetch", fetch)
    return calls


def test_observations_preserve_station_identity_across_relocation(station_setup, monkeypatch):
    operator, config = station_setup
    job = start_job(operator, config)
    original = SiteEpoch.objects.get()
    before = datetime(2025, 1, 1, 23, tzinfo=LOCAL)
    after = before + HOUR
    at = [before]
    publication(monkeypatch, at, {before: (original.name, 21), after: ("F relocated", 34)})
    services.execute(submit(job, operator, at=before).pk)
    moved = relocate(
        original.station,
        after,
        city=original.city,
        name="F relocated",
        location_evidence="F relocation",
        certainty="documented",
        source_reference=job.product.source_reference,
    )
    at[0] = after
    services.execute(submit(job, operator, at=after).pk)
    rows = list(StationObservation.objects.order_by("observed_at_utc"))
    assert [row.site_epoch_id for row in rows] == [original.pk, moved.pk]
    assert (
        moved.source_reference_id == original.source_reference_id == job.product.source_reference_id
    )
    queries = [
        dict(
            product=str(job.product_id),
            scope="synthetic",
            site_epoch=str(row.site_epoch_id),
            indicator="AQI",
            observed_at=row.observed_at_utc.isoformat(),
            report_kind="hourly",
            window_definition=row.window_definition,
            standard_series=row.standard_series,
        )
        for row in rows
    ]
    services.change_job(operator.pk, job.pk, "pause")
    assert StationIdentifier.objects.filter(code="F-01").count() == 1
    assert [read_current(operator.pk, q)["results"][0]["value"] for q in queries] == [
        "21.000000",
        "34.000000",
    ]

    with pytest.raises(Denied, match="collection_paused"):
        submit(job, operator, at=after)


def test_existing_a10_run_does_not_create_retry_or_fetch(station_setup, monkeypatch):
    operator, config = station_setup
    midnight = datetime(2025, 1, 2, tzinfo=LOCAL)
    job = start_job(operator, config)
    calls = publication(monkeypatch, [midnight], {midnight: ("F-01", 23)})
    latest = submit(job, operator, at=midnight)
    for status in ("pending", "failed"):
        historical = Run.objects.create(
            endpoint="A10",
            window=latest.window,
            job=job,
            actor=operator,
            executor=operator,
            reason="backfill",
            status=status,
            next_retry_at=clock() if status == "failed" else None,
            source_reference=job.product.source_reference,
        )
        services.execute(historical.pk)
    services.reconcile_due()
    assert Run.objects.filter(endpoint="A10").count() == 2
    assert not Run.objects.filter(endpoint="A10", reserved_at__isnull=False).exists()
    assert not calls and not StationObservation.objects.exists()
