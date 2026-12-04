"""F and injected failures on real PostgreSQL. No external HTTP transport here."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import timedelta
from threading import Barrier
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from collection import services
from collection.adapters import cnemc
from collection.models import ControlEvent, Job, Run, WorkWindow
from collection.registration import install
from django.db import IntegrityError, connections, transaction
from legacy_receipts import grant_count
from observations.cnemc_sources import publication_runs, source_material
from observations.models import CityIdentifier, Product, SourceReference
from observations.policy import Denied, clock

pytestmark = pytest.mark.django_db(transaction=True)
LIMITS = dict(min_interval_seconds=0, max_concurrent=4, period_seconds=1, max_requests=100)


VERSIONS = {
    "A03": "r0810-city-f-v1",
    "A04": "r0810-station-city-f-v1",
    "A05": "r0810-trend-f-v1",
    "A07": "r0810-station-national-f-v1",
}


def manifest(code="station-national-hour"):
    station = code.startswith("station-")
    entries = {"F-01": ["AQI"], "F-02": ["AQI"]} if station else {"999999": ["AQI"]}
    endpoint = cnemc.PRODUCTS[code]
    reference = dict(dataset=f"Loopback {endpoint} fixture", version=VERSIONS[endpoint])
    base = {"product": code, "from": "2024-01-01T00:00:00Z", "evidence": "synthetic directory"}
    spec = dict(product=code, executor=1, selection={"mode": "include", "objects": entries})
    if code in {"city-live-hour", "city-trend-hour", "station-city-hour"}:
        spec["city_code"] = "999999"
    return dict(
        namespace="cnemc.fixture",
        collection_limits=LIMITS,
        products=[
            dict(code=code, evidence="F contract", attribution="F only", source_reference=reference)
        ],
        cities=[dict(base, code="999999", name="F City", geography="F-geo")],
        stations=[dict(base, code=c, name=c, city_code="999999") for c in entries]
        if station
        else [],
        jobs=[spec],
    )


@pytest.fixture
def lab(settings, django_user_model, monkeypatch):
    settings.CNEMC_FIXTURE_HTTP = True
    operator = django_user_model.objects.create_superuser(username="F-controller")
    monkeypatch.setattr(services, "publish", lambda pk: None)

    def seed(config):
        for job in config["jobs"]:
            job["executor"] = operator.pk
        ids = install(operator.pk, config)
        return Job.objects.get(pk=ids["jobs"][0]) if ids["jobs"] else ids

    return operator, seed


def submit(job, user, reason="manual", at=None):
    at = at or clock().replace(minute=0, second=0, microsecond=0)
    return services.submit(
        user.pk, dict(job=job.pk, request_id=str(uuid4()), reason=reason, target=at.isoformat())
    )


def test_registration_idempotent_transactional_and_zero_io(lab, settings):
    operator, seed = lab
    config = manifest("city-live-hour")
    job = seed(config)
    assert not job.enabled and job.next_due_at is None
    assert seed(config).pk == job.pk and grant_count() == 0
    settings.CNEMC_FIXTURE_HTTP = False
    with pytest.raises(Denied, match="unregistered_profile"):
        services.change_job(operator.pk, job.pk, "resume")
    assert not Run.objects.exists()
    settings.CNEMC_FIXTURE_HTTP = True
    wrong = deepcopy(config)
    wrong["cities"] += wrong["cities"]
    with pytest.raises(Denied, match="duplicate_catalog_entry"):
        seed(wrong)
    wrong = deepcopy(config)
    wrong["jobs"][0]["selection"]["objects"]["unknown"] = ["AQI"]
    with pytest.raises(Denied, match="identity_unresolved"):
        seed(wrong)
    assert CityIdentifier.objects.count() == Job.objects.count() == 1


def test_whole_package_endpoint_and_history_authorization(lab):
    operator, seed = lab
    config = manifest()
    job = seed(config)
    material = source_material(job.product, "A07")[0]
    for bad in (dict(scope="everywhere"), dict(restrictions=""), dict(use_basis="arbitrary")):
        with transaction.atomic():
            spec = material | bad | {"version": "unverified"}
            ref = SourceReference.objects.create(source=job.product.source, **spec)
            Product.objects.filter(pk=job.product_id).update(source_reference=ref)
            with pytest.raises(Denied, match="source_scope_unverified"):
                services.change_job(operator.pk, job.pk, "resume")
            transaction.set_rollback(True)
    services.change_job(operator.pk, job.pk, "resume")
    with pytest.raises(Denied, match="backfill_unavailable"):
        submit(job, operator, "backfill")
    old = submit(
        job, operator, at=clock().replace(minute=0, second=0, microsecond=0) - timedelta(hours=5)
    )
    assert old.error_code == "backfill_unavailable" and old.reserved_at is None


def test_source_budget_applies_to_503_retry_and_new_uuid(lab):
    operator, seed = lab
    config = manifest("city-live-hour")
    config["collection_limits"] = LIMITS | {"max_requests": 1, "period_seconds": 3600}
    job = seed(config)
    services.change_job(operator.pk, job.pk, "resume")
    first = submit(job, operator)
    owner = services.claim(first.pk)
    assert services.reserve(first.pk, owner)[0] == "A03"
    services.record_failure(first.pk, owner, "upstream_transient", action="retry", responded=True)
    first.refresh_from_db()
    assert first.validation_grant_id is None
    # Move the retry timer only. The original PG reservation is immutable.
    Run.objects.filter(pk=first.pk).update(next_retry_at=clock() - timedelta(seconds=1))
    services.retry_due(first.pk)
    successor = first.successors.get()
    assert (
        successor.endpoint == first.endpoint
        and successor.source_reference_id == first.source_reference_id
    )
    for r in (successor, submit(job, operator)):
        owner = services.claim(r.pk)
        assert owner is not None
        assert services.reserve(r.pk, owner) is None
        r.refresh_from_db()
        assert r.error_code == "budget_exhausted" and r.reserved_at is None
    assert Run.objects.filter(reserved_at__isnull=False).count() == 1
    for model, pk, fields in (
        (Run, first.pk, {"endpoint": "A07"}),
        (Run, first.pk, {"reserved_at": None}),
        (Run, first.pk, {"source_reference_id": None}),
    ):
        with pytest.raises(IntegrityError), transaction.atomic():
            model.objects.filter(pk=pk).update(**fields)


def test_concurrent_unknown_denominator_compares_frozen_selection(lab):
    operator, seed = lab
    config = manifest()
    left = seed(config)
    different = deepcopy(config)
    del different["jobs"][0]["selection"]["objects"]["F-01"]
    right = seed(different)
    for job in (left, right):
        services.change_job(operator.pk, job.pk, "resume")
    barrier = Barrier(2)
    at = clock().replace(minute=0, second=0, microsecond=0)

    def competing(job):
        try:
            barrier.wait(timeout=5)
            return submit(job, operator, at=at).pk
        except Denied as exc:
            return exc.code
        finally:
            connections.close_all()

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(competing, (left, right)))
    assert results.count("window_contract_conflict") == 1
    winner = Run.objects.get()
    assert WorkWindow.objects.count() == 1 and winner.window.expected is None
    assert winner.window.selection == winner.job.selection
    duplicate = submit(winner.job, operator, at=at)
    owner = services.claim(winner.pk)
    assert services.reserve(winner.pk, owner)[0] == "A07"
    assert services.claim(duplicate.pk) is None
    assert Run.objects.filter(reserved_at__isnull=False).count() == 1


def test_clock_reconciliation_skips_stale_slots_and_overlapping_schedules(lab):
    operator, seed = lab
    config = manifest()
    now = clock()
    first_due = (now - timedelta(days=10)).replace(minute=25, second=0, microsecond=0)
    config["jobs"][0]["first_due"] = first_due.isoformat()
    job = seed(config)
    services.change_job(operator.pk, job.pk, "resume")
    services.scheduled(job.pk)
    job.refresh_from_db()
    skip = ControlEvent.objects.get(action="skipped_slots")
    assert skip.slot_start == first_due and skip.slot_end - first_due > timedelta(days=9)
    assert job.next_due_at > now and job.next_due_at.minute == 25
    assert Run.objects.count() == 1 and Run.objects.get().scheduled_for == skip.slot_end
    assert not Run.objects.filter(reserved_at__isnull=False).exists()
    # The registration is repeatable even after the clock advances.
    assert seed(config).pk == job.pk
    other = manifest("station-city-hour")
    other["jobs"][0]["first_due"] = first_due.isoformat()
    with pytest.raises(Denied, match="station_schedule_conflict"):
        seed(other)
    assert not Product.objects.filter(code="station-city-hour").exists()


def test_a07_partial_window_cannot_open_an_unverified_a10(lab, monkeypatch):
    import json

    from collection.queries import tally
    from observations.models import StationObservation

    operator, seed = lab
    config = manifest()
    current = clock().replace(minute=0, second=0, microsecond=0)
    old = current - timedelta(hours=1)
    config["jobs"][0].update(
        expected={"F-01": ["AQI"], "F-02": ["AQI"]},
        roster_basis="F independent manifest",
        backfill_policy={
            "equivalence_basis": "F equivalent hourly schemas",
            "lookback_hours": 2,
            "max_requests_per_scan": 1,
            "max_windows_per_scan": 2,
            "operating_from": old.isoformat(),
        },
        first_due=(current + timedelta(hours=1, minutes=25)).isoformat(),
    )
    with pytest.raises(Denied, match="backfill_unavailable"):
        seed(config)
    policy = config["jobs"][0].pop("backfill_policy")
    job = seed(config)
    services.change_job(operator.pk, job.pk, "resume")
    Job.objects.filter(pk=job.pk).update(backfill_policy=policy)

    def row(code, at, value):
        return dict(
            StationCode=code,
            PositionName=code,
            Area="F City",
            TimePoint=at.astimezone(ZoneInfo(cnemc.TIMEZONE)).isoformat(),
            CityCode="999999",
            AQI=value,
        )

    calls = []

    def fetch(endpoint, code, name, target, *, synthetic):
        assert synthetic
        calls.append((endpoint, target))
        return json.dumps([row("F-01", current, 23)]).encode(), clock()

    monkeypatch.setattr(cnemc, "fetch", fetch)
    first = submit(job, operator, at=current)
    services.execute(first.pk)
    first.refresh_from_db()
    assert first.result == "partial"
    coverage, _ = tally(first.window)
    assert [coverage[k] for k in ("E", "O", "V")] == [2, 1, 1]
    assert StationObservation.objects.count() == 1
    with pytest.raises(Denied, match="backfill_unavailable"):
        submit(job, operator, at=current, reason="backfill")
    services.reconcile_due()
    assert not Run.objects.filter(endpoint="A10").exists()
    assert calls == [("A07", current)]


def test_t_adjacent_acquisition_windows_do_not_transfer_receipts(lab, monkeypatch):
    import json

    from collection.queries import read_window
    from observations.models import CityObservation

    operator, seed = lab
    config = manifest("city-trend-hour")
    config["jobs"][0].update(expected={"999999": ["AQI"]}, roster_basis="F recent hourly products")
    job = seed(config)
    services.change_job(operator.pk, job.pk, "resume")
    current = clock().replace(minute=0, second=0, microsecond=0)
    first_target = current - timedelta(hours=1)
    # Inject two successive publication clocks; the Worker leases still use PG time.
    wall = [first_target + timedelta(minutes=30)]
    live = services.can_fetch
    monkeypatch.setattr(services, "can_fetch", lambda job, end, now: live(job, end, wall[0]))
    calls = []
    hole = current - timedelta(hours=3)

    def fetch(endpoint, code, name, target, *, synthetic):
        calls.append(endpoint)
        times = [target - timedelta(hours=i) for i in range(24)]
        if target == first_target:
            times.remove(hole)
        return json.dumps(
            [
                dict(
                    CityCode=code,
                    Area=name,
                    TimePoint=t.astimezone(ZoneInfo(cnemc.TIMEZONE)).isoformat(),
                    AQI=37,
                )
                for t in times
            ]
        ).encode(), clock()

    monkeypatch.setattr(cnemc, "fetch", fetch)
    runs = []
    for at in (first_target, current):
        wall[0] = at + timedelta(minutes=30)
        run = submit(job, operator, at=at)
        services.execute(run.pk)
        runs.append(run)
    assert calls == ["A05", "A05"] and CityObservation.objects.count() == 25
    assert not runs[0].items.filter(observed_at=hole).exists()
    assert runs[1].items.filter(observed_at=hole, accepted=True).exists()
    for run, value in zip(runs, (23, 24), strict=True):
        c = read_window(operator.pk, run.window_id)["coverage"]
        assert (c["E"], c["O"], c["V"]) == (24, value, value)


def test_processing_selection_can_exceed_independent_roster(lab, monkeypatch):
    import json

    from collection.queries import read_window
    from observations.models import StationObservation

    operator, seed = lab
    config = manifest()
    config["jobs"][0].update(expected={"F-01": ["AQI"]}, roster_basis="F documented station")
    job = seed(config)
    services.change_job(operator.pk, job.pk, "resume")
    at = clock().replace(minute=0, second=0, microsecond=0)
    extra = dict(
        StationCode="F-02",
        PositionName="F-02",
        CityCode="999999",
        Area="F City",
        TimePoint=at.astimezone(ZoneInfo(cnemc.TIMEZONE)).isoformat(),
        AQI=33,
    )
    monkeypatch.setattr(
        cnemc, "fetch", lambda *args, **kwargs: (json.dumps([extra]).encode(), clock())
    )
    run = submit(job, operator, at=at)
    services.execute(run.pk)
    window = read_window(operator.pk, run.window_id)
    assert [window["coverage"][k] for k in ("E", "O", "V")] == [1, 0, 0]
    assert window["state"] == "open"
    assert [
        (c["object_code"], c["expected"], c["valid"])
        for c in sorted(window["cells"], key=lambda c: c["object_code"])
    ] == [("F-01", True, False), ("F-02", False, True)]
    from observations.queries import read_current

    observation = StationObservation.objects.get(product=job.product)
    assert observation.object_code == "F-02"
    result = read_current(
        operator.pk,
        {
            "product": str(job.product_id),
            "scope": "synthetic",
            "site_epoch": str(observation.site_epoch_id),
            "report_kind": "hourly",
            "indicator": "AQI",
            "window_definition": "hourly_label_unspecified",
            "observed_at": at.isoformat(),
            "standard_series": "unknown",
        },
    )
    assert (
        result["count"] == 1
        and result["results"][0]["revision_id"] == observation.revisions.get(is_current=True).pk
    )


@pytest.mark.parametrize("code", sorted(cnemc.PRODUCTS.keys() - {"city-list-hour"}))
def test_legacy_registration_and_wrong_material_are_closed(lab, settings, code):
    settings.CNEMC_MODE = "periodic"
    _, seed = lab
    config = manifest(code)
    endpoint = cnemc.PRODUCTS[code]
    wrong = deepcopy(config)
    other = "A03" if endpoint != "A03" else "A07"
    wrong["products"][0]["source_reference"] = dict(
        dataset=f"Loopback {other} fixture", version=VERSIONS[other]
    )
    with pytest.raises(Denied, match="source_scope_unverified"):
        seed(wrong)
    with pytest.raises(Denied, match="source_scope_unverified"):
        seed(config | {"namespace": "cnemc"})
    wrong = deepcopy(config)
    wrong["products"][0]["grants"] = []
    with pytest.raises(Denied, match="select_dataset_reference"):
        seed(wrong)
    with pytest.raises(Denied, match="obsolete_validation_allocation"):
        seed(config | {"validation_allocation": {"basis": "obsolete", "total": 1}})
    wrong = deepcopy(config)
    wrong["jobs"][0]["validation_terms_version"] = "obsolete"
    with pytest.raises(Denied, match="obsolete_validation_allocation"):
        seed(wrong)
    assert not Product.objects.exists() and grant_count() == 0


def test_a03_run_scope_cannot_relabel_an_old_run_or_follow_changed_product_reference(lab):
    from observations.models import Batch, Source

    operator, seed = lab
    job = seed(manifest("city-live-hour"))
    services.change_job(operator.pk, job.pk, "resume")
    new = submit(job, operator)
    old_material = source_material(job.product, "A03")[0] | {
        "version": "historical-exact",
        "scope": "Original past Beijing batch only",
    }
    old_ref = SourceReference.objects.create(source=job.product.source, **old_material)
    old_batch = Batch.objects.create(
        product=job.product, source_reference=old_ref, profile=job.profile
    )
    old_run = Run.objects.create(
        endpoint="A03",
        source_reference=old_ref,
        job=job,
        window=new.window,
        batch=old_batch,
        actor=operator,
        executor=operator,
        reason="manual",
    )
    unknown_run = Run.objects.create(
        endpoint="A03",
        job=job,
        window=new.window,
        actor=operator,
        executor=operator,
        reason="manual",
    )
    with (
        pytest.raises(IntegrityError, match="immutable run source reference"),
        transaction.atomic(),
    ):
        Run.objects.filter(pk=unknown_run.pk).update(source_reference_id=new.source_reference_id)
    other_source = Source.objects.create(namespace="other.fixture", publisher="Unrelated fixture")
    foreign_ref = SourceReference.objects.create(source=other_source, **old_material)
    with pytest.raises(IntegrityError, match="different source"), transaction.atomic():
        Run.objects.create(
            endpoint="A03",
            source_reference=foreign_ref,
            job=job,
            window=new.window,
            actor=operator,
            executor=operator,
            reason="manual",
        )
    assert list(publication_runs(job.product).values_list("pk", flat=True)) == [new.pk]

    Product.objects.filter(pk=job.product_id).update(source_reference=old_ref)
    job.product.refresh_from_db()
    assert not job.product.current_publication
    assert services.claim(new.pk) is None
    new.refresh_from_db()
    assert new.error_code == "source_reference_changed" and new.reserved_at is None
    assert old_run.batch.source_reference_id == old_ref.pk
    assert list(publication_runs(job.product).values_list("pk", flat=True)) == [new.pk]
