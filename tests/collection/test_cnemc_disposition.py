"""CNEMC station ledger projections and preservation on disposable PostgreSQL."""

import json
from zoneinfo import ZoneInfo

import pytest
from collection import services
from collection.adapters import cnemc
from collection.admission import data_scope
from collection.models import Job
from collection.queries import read_run_issues, read_window
from collection.registration import install
from legacy_receipts import grant_count
from observations.models import (
    QualityIssue,
    Receipt,
    SiteEpoch,
    StationIdentifier,
    StationObservation,
)
from observations.policy import Denied, clock
from observations.quality_events import record_run_issue

from tests.collection.test_cnemc_jobs import manifest, submit

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def station_job(settings, django_user_model, monkeypatch):
    settings.CNEMC_FIXTURE_HTTP = True
    operator = django_user_model.objects.create_superuser(username="F-station-ledger")
    monkeypatch.setattr(services, "publish", lambda pk: None)

    def start(*, known):
        config = manifest()
        spec = config["jobs"][0]
        spec["executor"] = operator.pk
        if known:
            spec["expected"] = spec["selection"]["objects"]
            spec["roster_basis"] = "F independent roster"
        job = Job.objects.get(pk=install(operator.pk, config)["jobs"][0])
        services.change_job(operator.pk, job.pk, "resume")
        target = clock().replace(minute=0, second=0, microsecond=0)
        packet = [
            {
                "StationCode": code,
                "CityCode": 999999,
                "Area": "F City",
                "PositionName": code,
                "TimePoint": target.astimezone(ZoneInfo(cnemc.TIMEZONE)).isoformat(),
                "AQI": 45,
                "Quality": f"F optional text {code}",
            }
            for code in spec["selection"]["objects"]
        ]
        monkeypatch.setattr(cnemc, "fetch", lambda *a, **kw: (json.dumps(packet).encode(), clock()))
        run = submit(job, operator, at=target)
        services.execute(run.pk)
        run.refresh_from_db()
        assert run.status == "finished", run.error_code
        assert run.items.filter(accepted=True).count() == 2
        return operator, job, run

    return start


def test_unknown_roster_projects_only_the_requested_station(station_job):
    operator, job, run = station_job(known=False)
    result = read_window(operator.pk, run.window_id, {"object_code": "F-02"})
    coverage = result["coverage"]
    assert (coverage["E"], coverage["O"], coverage["V"]) == (None, 1, 1)
    assert set(coverage["by_indicator"]) == {"AQI"}
    assert {cell["object_code"] for cell in result["cells"]} == {"F-02"}
    assert len(result["receipts"]) == 1
    assert result["receipts"][0]["metadata"]["source_description"] == "F optional text F-02"
    with pytest.raises(Denied):
        read_window(operator.pk, run.window_id, {"object_code": "outside-selection"})
    assert run.items.count() == StationObservation.objects.count() == 2
    assert grant_count(job.product) == 0


def test_run_issue_requires_linkage_to_the_actual_batch(station_job):
    operator, job, run = station_job(known=False)
    scope = data_scope(job, run.window.target_start, run.window.target_end)
    issue = record_run_issue(run, "invalid_row", scope, batch=run.batch, rule=1)
    assert issue is not None
    QualityIssue.objects.create(product=job.product, code="unattributed", scope=scope.serialize())
    projection = read_window(operator.pk, run.window_id, {"run": str(run.pk)})
    assert {row["code"] for row in read_run_issues(run, projection)} == {"invalid_row"}
    assert Receipt.objects.filter(batch=run.batch).count() == run.items.count() == 2


def test_source_pause_preserves_roster_and_station_lineage(station_job):
    operator, job, run = station_job(known=True)
    source = job.product.source
    source.collection_pause = "operator_pause"
    source.save(update_fields=["collection_pause"])
    services.reconcile_due()
    with pytest.raises(Denied, match="collection_paused"):
        submit(job, operator, reason="review")
    job.refresh_from_db()
    assert not job.disposed and job.expected_codes == {"F-01": ["AQI"], "F-02": ["AQI"]}
    assert StationIdentifier.objects.count() == SiteEpoch.objects.count() == 2
    assert read_window(operator.pk, run.window_id)["coverage"]["V"] == 2
