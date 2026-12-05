"""F and injected failures on real PostgreSQL. No external HTTP transport here."""

import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import timedelta
from io import StringIO
from threading import Barrier
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from collection import services
from collection.adapters import cnemc
from collection.models import ControlEvent, Job, Run, WorkWindow
from collection.registration import install
from django.core.management import CommandError, call_command
from django.db import IntegrityError, connections, transaction
from legacy_receipts import grant_count
from observations.cnemc_sources import publication_runs, source_material
from observations.models import CityIdentifier, Product, SourceReference
from observations.policy import Denied, clock

pytestmark = pytest.mark.django_db(transaction=True)
LIMITS = dict(min_interval_seconds=0, max_concurrent=4, period_seconds=1, max_requests=100)


VERSIONS = {
    "A01": "r0810-l-f-v1",
    "A02": "s09-daily-aqi-f-v1",
    "A03": "r0810-city-f-v1",
    "A04": "r0810-station-city-f-v1",
    "A05": "r0810-trend-f-v1",
    "A06": "s09-city-daily-f-v1",
    "A07": "r0810-station-national-f-v1",
}


def manifest(code="station-national-hour"):
    station = code.startswith("station-")
    entries = {"F-01": ["AQI"], "F-02": ["AQI"]} if station else {"999999": ["AQI"]}
    endpoint = cnemc.PRODUCTS[code]
    reference = dict(dataset=f"Loopback {endpoint} fixture", version=VERSIONS[endpoint])
    base = {"product": code, "from": "2024-01-01T00:00:00Z", "evidence": "synthetic directory"}
    spec = dict(product=code, executor=1, selection={"mode": "include", "objects": entries})
    if code in {"city-live-hour", "city-trend-hour", "city-trend-day", "station-city-hour"}:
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


def test_private_manifest_command_replays_disabled_job_without_fetching(lab, tmp_path):
    operator, _ = lab
    document = manifest("city-live-hour")
    document["jobs"][0]["executor"] = operator.pk
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(document))
    path.chmod(0o600)
    ids = []
    for _ in range(2):
        out = StringIO()
        call_command("cnemc_register", str(path), "--actor", str(operator.pk), stdout=out)
        ids.append(json.loads(out.getvalue())["jobs"])
    assert ids[0] == ids[1] == [Job.objects.get(enabled=False, next_due_at=None).pk]
    path.write_text('{"products": [], "products": []}')
    with pytest.raises(CommandError, match="invalid_manifest"):
        call_command("cnemc_register", str(path), "--actor", str(operator.pk))
    assert Job.objects.count() == 1 and not Run.objects.exists()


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


@pytest.mark.parametrize(
    ("city_code", "dataset", "version"),
    [
        ("city-live-hour", "CNEMC city hourly observations", "local-thesis-city-v1"),
        ("city-trend-day", "CNEMC city rolling daily observations", "local-thesis-city-daily-v1"),
    ],
)
def test_formal_city_and_station_editions_are_offline_and_endpoint_specific(
    lab, settings, city_code, dataset, version
):
    from types import SimpleNamespace

    from collection.current_catalog import register_current_cities

    settings.CNEMC_MODE = "off"
    owner, _ = lab
    city = dict(dataset=dataset, version=version)
    national_daily = dict(
        dataset="CNEMC national daily city AQI", version="local-thesis-daily-aqi-v1"
    )
    station = dict(
        dataset="CNEMC national station hourly observations", version="local-thesis-stations-v1"
    )
    base = dict(namespace="cnemc", collection_limits=LIMITS)
    cards = [
        dict(code=code, evidence="official publication", attribution="CNEMC", source_reference=ref)
        for code, ref in [(city_code, city), ("station-national-hour", station)]
    ]
    for wrong in [
        dict(cards[0], source_reference=station),
        dict(cards[1], source_reference=city),
        dict(cards[1], code="station-city-hour"),
        dict(cards[0], source_reference=national_daily),
        dict(cards[0], code="city-list-day"),
    ]:
        with pytest.raises(Denied, match="source_scope_unverified"):
            install(owner.pk, base | {"products": [wrong]})
    config = base | {
        "products": cards,
        "jobs": [dict(product=cards[1]["code"], executor=owner.pk, selection={"mode": "all"})],
    }
    result = install(owner.pk, config)
    assert install(owner.pk, config) == result
    job = Job.objects.get(pk=result["jobs"][0])
    assert job.product.source_reference.version == station["version"] and not job.enabled
    with pytest.raises(Denied, match="identity_unresolved"):
        install(
            owner.pk,
            base
            | {
                "products": cards[:1],
                "jobs": [
                    dict(
                        product=cards[0]["code"],
                        executor=owner.pk,
                        city_code="110000",
                        selection={"mode": "all"},
                    )
                ],
            },
        )
    assert not CityIdentifier.objects.exists() and not Run.objects.exists() and not grant_count()

    # A real A01 edition, but only authored identities and a disposable database.
    a01 = dict(
        code="city-list-hour",
        evidence="A01 test",
        attribution="CNEMC",
        source_reference=dict(dataset="CNEMC national hourly AQI", version="local-thesis-facts-v1"),
    )
    national = install(
        owner.pk,
        base
        | {
            "products": [a01],
            "jobs": [dict(product=a01["code"], executor=owner.pk, selection={"mode": "all"})],
        },
    )
    national_job = Job.objects.get(pk=national["jobs"][0])
    national_fields = Job.objects.filter(pk=national_job.pk).values().get()
    stamp = clock() - timedelta(hours=1)
    with transaction.atomic():
        assert not register_current_cities(
            SimpleNamespace(
                job=national_job,
                endpoint="A01",
                pk=uuid4(),
                source_reference_id=national_job.product.source_reference_id,
            ),
            [
                SimpleNamespace(
                    city_code="990501",
                    area="Test city",
                    time=SimpleNamespace(window_start=None, observed_at_utc=stamp),
                )
            ],
        )
    config["jobs"].append(
        dict(
            product=cards[0]["code"],
            executor=owner.pk,
            city_code="990501",
            selection={"mode": "all"},
        )
    )
    ids = install(owner.pk, config)
    assert ids == install(owner.pk, config) and ids["jobs"][0] == job.pk
    pilot = Job.objects.get(pk=ids["jobs"][1])
    ident = CityIdentifier.objects.get(code="990501")
    assert pilot.city_id == ident.city_id and not pilot.enabled
    assert ident.source_reference_id == national_job.product.source_reference_id
    assert pilot.product.source_reference.version == city["version"]
    assert pilot.product.source_id == job.product.source_id == national_job.product.source_id
    assert pilot.product.source.collection_limits == LIMITS
    assert Job.objects.filter(pk=national_job.pk).values().get() == national_fields
    assert pilot.next_due_at is None and not Run.objects.exists() and not grant_count()


def test_only_the_receipted_a06_statistic_for_this_indicator_is_projected(lab):
    from types import SimpleNamespace

    from observations.projection import metadata

    _, seed = lab
    p = seed(manifest("city-trend-day")).product
    r = SimpleNamespace(provenance={}, key=SimpleNamespace(indicator="O3"))
    receipt = SimpleNamespace(collection_item_id=1, collection_metadata={})
    assert "report_statistic" not in metadata(p, r, receipt)
    receipt.collection_metadata["report_statistic"] = "daily_max_8h_mean"
    assert metadata(p, r, receipt)["report_statistic"] == "daily_max_8h_mean"
    assert "report_statistic" not in metadata(p, r, receipt, lambda _: False)
    r.key.indicator = "PM2.5"
    assert "report_statistic" not in metadata(p, r, receipt)
    receipt.collection_metadata["report_statistic"] = "daily_mean"
    assert metadata(p, r, receipt)["report_statistic"] == "daily_mean"
    p.code = "city-list-day"
    assert "report_statistic" not in metadata(p, r, receipt)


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


def test_a02_daily_release_uses_one_report_day_from_run_through_exact_read(lab, monkeypatch):
    import json

    from collection.queries import read_window
    from observations.models import CityObservation, Receipt
    from observations.queries import read_current

    operator, seed = lab
    config = manifest("city-list-day")
    config["jobs"][0].update(expected={"999999": ["AQI"]}, roster_basis="F one daily city")
    job = seed(config)
    assert job.profile == "cnemc-day-v1" and not job.enabled and job.cadence_seconds == 86400
    services.change_job(operator.pk, job.pk, "resume")
    target = clock().replace(minute=0, second=0, microsecond=0)
    end = target.astimezone(ZoneInfo(cnemc.TIMEZONE)).replace(hour=0)
    start = end - timedelta(days=1)
    calls = []

    def fetch(endpoint, _code, _name, _target, *, synthetic):
        assert synthetic and endpoint == "A02"
        calls.append(endpoint)
        return json.dumps(
            [dict(CityCode="999999", Area="F City", TimePoint=start.isoformat(), AQI=0)]
        ).encode(), clock()

    monkeypatch.setattr(cnemc, "fetch", fetch)
    old = submit(job, operator, at=target - timedelta(days=1))
    services.execute(old.pk)
    assert old.status == "failed" and old.error_code == "backfill_unavailable" and not calls
    run = submit(job, operator, at=target)
    services.execute(run.pk)
    run.refresh_from_db()
    assert (run.status, run.error_code, run.request_state) == ("finished", "", "responded")
    assert calls == ["A02"] and run.source_reference_id == run.batch.source_reference_id
    item = run.items.get()
    key = CityObservation.objects.get(product=job.product)
    rev = key.revisions.get(is_current=True)
    assert key.observed_at_utc is item.observed_at is None
    assert key.local_report_date == item.local_report_date == start.date()
    assert rev.value == 0 and rev.quality == "valid"
    assert (
        Receipt.objects.filter(
            batch=run.batch, city_revision=rev, collection_item=item, outcome="first"
        ).count()
        == 1
    )
    detail = read_window(operator.pk, run.window_id)
    assert {k: detail["coverage"][k] for k in ("E", "O", "V")} == {"E": 1, "O": 1, "V": 1}
    assert detail["coverage"]["latest_report_date"] == start.date().isoformat()
    assert (
        detail["coverage"]["latest_observed_at"]
        is detail["coverage"]["observation_age_seconds"]
        is None
    )
    (cell,) = detail["cells"]
    assert cell["local_report_date"] == start.date().isoformat() and "observed_at" not in cell
    query = dict(
        product=str(job.product_id),
        scope="synthetic",
        city=str(key.city_id),
        report_kind="daily",
        window_definition="local_daily",
        indicator="AQI",
        standard_series="unknown",
        local_report_date=start.date().isoformat(),
    )
    result = read_current(operator.pk, query)
    assert result["count"] == 1 and result["results"][0]["revision_id"] == rev.pk
    assert (
        read_current(operator.pk, query | {"local_report_date": end.date().isoformat()})["count"]
        == 0
    )
    repeat = submit(job, operator, at=target)
    services.execute(repeat.pk)
    assert repeat.status == "coalesced" and calls == ["A02"]


def open_national(lab, code, limits=LIMITS):
    operator, seed = lab
    config = manifest(code)
    config["collection_limits"] = limits
    if "city_code" not in config["jobs"][0]:
        config["cities"] = []
    config["jobs"][0]["selection"] = {"mode": "all"}
    job = seed(config)
    services.change_job(operator.pk, job.pk, "resume")
    return job


@pytest.mark.parametrize(
    "outcome",
    [
        "match",
        "different",
        "rate_limited",
        "late_429",
        "budget",
        "crash",
        "outer",
        "late_send",
        "bad_input",
    ],
)
def test_a10_comparison_has_one_shared_reservation_but_no_observation_writes(
    lab, monkeypatch, outcome
):
    from types import SimpleNamespace

    from collection import station_comparison
    from collection.station_comparison import _reserve_comparison, compare_once
    from observations.models import Receipt, StationRevision

    from scripts import s09_station_hour_compare, s09_station_hour_snapshot

    user, seed = lab
    config = manifest()
    config["jobs"][0]["selection"] = {"mode": "all"}
    if outcome == "budget":
        config["collection_limits"] = LIMITS | {"period_seconds": 3600, "max_requests": 1}
    job = seed(config)
    services.change_job(user.pk, job.pk, "resume")
    target = clock().replace(minute=0, second=0, microsecond=0)
    station = dict(
        StationCode="F-01",
        PositionName="F-01",
        Area="F City",
        CityCode="999999",
        TimePoint=f"/Date({int(target.timestamp() * 1000)})/",
        AQI="22",
        PM2_5="11",
        PM10="20",
        SO2="0",
        NO2="8",
        CO="0.3",
        O3="60",
    )
    calls = []

    def fetch(endpoint, code, name, when, *, synthetic, reserved_until=None):
        assert synthetic and when == target
        assert (reserved_until is not None) == (endpoint == "A10")
        calls.append(endpoint)
        if endpoint == "A10" and outcome in {"rate_limited", "late_429"}:
            if outcome == "late_429":
                # The response arrived after an intervening job pause and lease recovery.
                services.change_job(user.pk, job.pk, "pause")
                probe = Run.objects.get(endpoint="A10")
                WorkWindow.objects.filter(pk=probe.window_id).update(
                    lease_until=clock() - timedelta(seconds=1)
                )
                services.reconcile_due()
            raise cnemc.WireError(
                "upstream_rate_limited", responded=True, retry_after=clock() + timedelta(minutes=4)
            )
        return json.dumps([station]).encode(), clock()

    monkeypatch.setattr(cnemc, "fetch", fetch)
    original = submit(job, user, at=target)
    services.execute(original.pk)
    original.refresh_from_db()
    snapshot = SimpleNamespace(batch_id=original.batch_id, hour=target)
    assert snapshot.batch_id and original.status == "finished"

    def load(pk):
        assert pk == snapshot.batch_id
        if outcome == "bad_input":
            raise ValueError("unverified_a07_receipt")
        return snapshot

    monkeypatch.setattr(s09_station_hour_snapshot, "load_a07_snapshot", load)
    before = WorkWindow.objects.values().get(pk=original.window_id)
    n = (Receipt.objects.count(), StationRevision.objects.count())
    if outcome == "budget":
        with pytest.raises(Denied, match="budget_exhausted"):
            compare_once(snapshot.batch_id, user.pk)
        assert calls == ["A07"] and not Run.objects.filter(endpoint="A10").exists()
    elif outcome == "crash":
        run, _ = _reserve_comparison(snapshot.batch_id, user.pk)
        from collection import writer

        with pytest.raises(Denied, match="comparison_read_only"):
            writer.manifest(run.pk, run.owner, None)
        with pytest.raises(Denied, match="comparison_read_only"):
            writer.commit_chunk(run.pk, run.owner, [], 0, True, response_anomaly=False)
        WorkWindow.objects.filter(pk=run.window_id).update(
            lease_until=clock() - timedelta(seconds=1)
        )
        services.reconcile_due()
        run.refresh_from_db()
        assert run.status == "expired" and run.next_retry_at is None and calls == ["A07"]
    elif outcome == "outer":
        with transaction.atomic(), pytest.raises(Denied, match="comparison_requires_autocommit"):
            compare_once(snapshot.batch_id, user.pk)
        assert calls == ["A07"] and not Run.objects.filter(endpoint="A10").exists()
    elif outcome == "bad_input":
        with pytest.raises(ValueError, match="unverified_a07_receipt"):
            compare_once(snapshot.batch_id, user.pk)
        assert calls == ["A07"] and not Run.objects.filter(endpoint="A10").exists()
    elif outcome == "late_send":
        reserve = station_comparison._reserve_comparison

        def delayed(*args):
            result = reserve(*args)
            Run.objects.filter(pk=result[0].pk).update(occupied_until=clock())
            return result

        monkeypatch.setattr(station_comparison, "_reserve_comparison", delayed)
        with pytest.raises(Denied, match="comparison_reservation_expired"):
            compare_once(snapshot.batch_id, user.pk)
        assert calls == ["A07"] and Run.objects.get(endpoint="A10").status == "failed"
    else:

        def compare(body, snap, *, fetched_at):
            assert json.loads(body) == [station] and snap == snapshot and fetched_at >= target
            return dict(equivalent=outcome == "match")

        monkeypatch.setattr(s09_station_hour_compare, "compare_station_hour", compare)
        if outcome in {"rate_limited", "late_429"}:
            with pytest.raises(cnemc.WireError, match="upstream_rate_limited"):
                compare_once(snapshot.batch_id, user.pk)
            job.product.source.refresh_from_db()
            assert job.product.source.collection_pause == "upstream_rate_limited"
            assert job.product.source.collection_resume_after > clock()
        else:
            result = compare_once(snapshot.batch_id, user.pk)
            assert result["equivalent"] == (outcome == "match")
            with pytest.raises(Denied, match="comparison_already_attempted"):
                compare_once(snapshot.batch_id, user.pk)
        run = Run.objects.get(endpoint="A10")
        assert run.source_reference_id != original.source_reference_id and run.batch_id is None
        assert not run.items.exists() and run.next_retry_at is None
        assert run.reserved_at and run.request_state == "responded" and run.window.owner is None
        assert calls == ["A07", "A10"]
    assert (Receipt.objects.count(), StationRevision.objects.count()) == n
    assert WorkWindow.objects.values().get(pk=original.window_id) == before
    if outcome == "match":
        reread = submit(job, user, reason="review", at=target)
        services.execute(reread.pk)
        reread.refresh_from_db()
        assert reread.status == "finished" and reread.batch_id != original.batch_id
        assert reread.window_id == original.window_id
        with pytest.raises(Denied, match="comparison_already_attempted"):
            _reserve_comparison(reread.batch_id, user.pk)
        assert calls == ["A07", "A10", "A07"]


def test_a06_overlapping_packets_keep_each_day_city_and_original_receipt(lab, monkeypatch):
    from collection import writer
    from collection.models import RunItem
    from collection.queries import read_window
    from observations.models import City, CityObservation, QualityIssue, Receipt
    from observations.policy import Scope
    from observations.quality_events import source_issue
    from observations.queries import read_current

    actor, seed = lab
    now = clock().astimezone(ZoneInfo(cnemc.TIMEZONE))
    end = now.replace(hour=0, minute=0, second=0, microsecond=0)
    cfg = manifest("city-trend-day")
    cfg["jobs"][0]["selection"] = {"mode": "all"}
    # The current code was only observed today. It selects the HTTP request; the
    # returned code and Area prove each earlier report, not a 14-day hourly epoch.
    cfg["cities"][0]["from"] = end.isoformat()
    job = seed(cfg)
    services.change_job(actor.pk, job.pk, "resume")
    report = end - timedelta(days=3)
    wall = [now]
    monkeypatch.setattr(services, "clock", lambda: wall[0])
    monkeypatch.setattr(writer, "clock", lambda: wall[0])

    ozone = [31]

    def fetch(endpoint, code, name, target, *, synthetic):
        assert synthetic and (endpoint, code, name) == ("A06", "999999", "F City")
        packet = [
            dict(
                CityCode=code,
                Area=name,
                TimePoint=f"/Date({int(report.timestamp() * 1000)})/",
                AQI=42,
                O3_8h_24h=ozone[0],
                CO_24h="0.34",
            )
        ]
        return json.dumps(packet).encode(), wall[0]

    monkeypatch.setattr(cnemc, "fetch", fetch)
    runs = []
    for delivery in (now, now + timedelta(days=1)):
        wall[0] = delivery
        run = submit(job, actor, at=delivery.replace(minute=0, second=0, microsecond=0))
        services.execute(run.pk)
        run.refresh_from_db()
        assert (run.status, run.request_state) == ("finished", "responded")
        assert run.window.target_end - run.window.target_start == timedelta(days=14)
        assert set(run.items.values_list("local_report_date", "report_city_id")) == {
            (report.date(), job.city_id)
        }
        assert not run.items.exclude(observed_at=None).exists()
        assert read_window(actor.pk, run.window_id)["coverage"]["V"] == 3
        runs.append(run)
    assert runs[0].window_id != runs[1].window_id
    assert CityObservation.objects.filter(product=job.product).count() == 3
    for run, outcome in zip(runs, ("first", "duplicate"), strict=True):
        assert Receipt.objects.filter(batch=run.batch, outcome=outcome).count() == 3
    key = CityObservation.objects.get(product=job.product, indicator="O3")
    q = dict(
        product=str(job.product_id),
        city=str(job.city_id),
        scope="synthetic",
        local_report_date=report.date().isoformat(),
        indicator="O3",
        report_kind="daily",
        window_definition="local_daily",
        standard_series="not_applicable",
    )
    exact = read_current(actor.pk, q)
    assert exact["count"] == 1 and exact["results"][0]["revision_id"] == key.revisions.get().pk
    assert exact["results"][0]["report_statistic"] == "daily_max_8h_mean"
    # An unreported day before the first hourly epoch is not an evidenced identity.
    with pytest.raises(Denied):
        read_current(
            actor.pk, q | {"local_report_date": (report.date() + timedelta(days=1)).isoformat()}
        )
    assert read_current(actor.pk, q | {"local_report_date": end.date().isoformat()})["count"] == 0
    assert not CityIdentifier.objects.filter(city=job.city, active_period__contains=report).exists()
    issue = QualityIssue.objects.filter(
        run=runs[0], run_item__indicator="SO2", code="missing_key"
    ).get()
    source_issue(
        job.product,
        issue,
        None,
        Scope(
            job.city.geography, "999999", "SO2", report.date(), report.date() + timedelta(days=1)
        ),
    )
    other_city = City.objects.create(
        source=job.product.source, name="F elsewhere", geography="999901"
    )
    invalid = dict(
        run=runs[0],
        window=runs[0].window,
        object_code="999999",
        indicator="AQI",
        generation=1,
        owner=uuid4(),
        item_key="invalid",
        report_city=job.city,
        local_report_date=report.date(),
    )
    for edit in (
        {"report_city": other_city},
        {"local_report_date": end.date()},
        {"local_report_date": end.date() - timedelta(days=15)},
        {"run": runs[1]},
    ):
        with pytest.raises(IntegrityError), transaction.atomic():
            RunItem.objects.create(**(invalid | edit))
    ozone[0] = 45
    wall[0] += timedelta(days=1)
    conflict = submit(job, actor, at=wall[0].replace(minute=0, second=0, microsecond=0))
    services.execute(conflict.pk)
    conflict.refresh_from_db()
    assert (
        Receipt.objects.filter(
            batch=conflict.batch, outcome="unordered_conflict", city_revision__key=key
        ).count()
        == 1
    )
    assert read_current(actor.pk, q)["reason"] == "unresolved_dispute"


def test_a06_midnight_code_rollover_uses_reserved_city_and_original_window(lab, monkeypatch):
    from collection import writer
    from observations.models import CityObservation
    from psycopg.types.range import Range

    user, _ = lab
    job = open_national(lab, "city-trend-day")
    zone = ZoneInfo(cnemc.TIMEZONE)
    midnight = clock().astimezone(zone).replace(
        hour=0, minute=0, second=0, microsecond=0
    ) + timedelta(days=1)
    ident = CityIdentifier.objects.get(city=job.city)
    old_code = ident.code
    CityIdentifier.objects.filter(pk=ident.pk).update(
        active_period=Range(ident.active_period.lower, midnight, "[)")
    )
    ident.pk = None
    ident.code = "999998"
    ident.active_period = Range(midnight, None, "[)")
    ident.save(force_insert=True)
    wall = [midnight - timedelta(seconds=2)]
    monkeypatch.setattr(services, "clock", lambda: wall[0])
    monkeypatch.setattr(writer, "clock", lambda: wall[0])
    calls = []

    def fetch(endpoint, code, name, _target, *, synthetic):
        assert synthetic and endpoint == "A06"
        calls.append(code)
        wall[0] = midnight + timedelta(seconds=len(calls))
        # The second response uses a new code. Historical days on which the old
        # code was valid must not be attributed to it.
        day = midnight - timedelta(days=2)
        return json.dumps(
            [
                dict(
                    TimePoint=f"/Date({int(day.timestamp() * 1000)})/",
                    CityCode=code,
                    Area=name,
                    AQI=41,
                )
            ]
        ).encode(), wall[0]

    monkeypatch.setattr(cnemc, "fetch", fetch)
    before = submit(job, user, at=midnight - timedelta(hours=1))
    services.execute(before.pk)
    before.refresh_from_db()
    assert before.status == "finished" and before.reserved_at < midnight < before.fetched_at
    after = submit(job, user, at=midnight)
    services.execute(after.pk)
    after.refresh_from_db()
    assert calls == [old_code, "999998"] and not after.items.exists()
    assert CityObservation.objects.get(product=job.product).object_code == old_code


def test_formal_daily_card_is_offline_and_cannot_relabel_an_hourly_source(lab, settings):
    user, seed = lab
    settings.CNEMC_MODE = "off"
    config = manifest("city-list-day")
    config.update(namespace="cnemc", cities=[])
    config["jobs"][0]["selection"] = {"mode": "all"}
    card = config["products"][0]
    card["source_reference"] = dict(
        dataset="CNEMC city hourly observations", version="local-thesis-city-v1"
    )
    with pytest.raises(Denied, match="source_scope_unverified"):
        seed(config)
    card["source_reference"] = dict(
        dataset="CNEMC national daily city AQI", version="local-thesis-daily-aqi-v1"
    )
    job = seed(config)
    assert seed(config).pk == job.pk
    assert job.product.shape == "D" and not job.product.synthetic
    assert not job.enabled and job.next_due_at is None and not Run.objects.exists()
    with pytest.raises(Denied, match="unregistered_profile"):
        services.change_job(user.pk, job.pk, "resume")
    assert not Run.objects.exists()


def test_daily_identity_does_not_backdate_hours_or_credit_another_city(lab, monkeypatch):
    from collection.queries import read_window
    from observations.catalog import resolve
    from observations.models import CityObservation, Receipt
    from observations.queries import read_current

    user, _ = lab
    daily = open_national(lab, "city-list-day")
    hourly = open_national(lab, "city-list-hour")
    target = clock().astimezone(ZoneInfo(cnemc.TIMEZONE)).replace(minute=0, second=0, microsecond=0)
    day = target.replace(hour=0) - timedelta(days=1)

    def fetch(endpoint, _code, _name, _at, *, synthetic):
        assert synthetic
        packet = [
            dict(CityCode="999991", Area="F first", AQI=0),
            dict(CityCode="999992", Area="F second", AQI=23),
        ]
        if endpoint == "A02":
            packet += [dict(CityCode="999993", Area=name, AQI=99) for name in ("F X", "F Y")]
        at = day if endpoint == "A02" else target
        return json.dumps([r | {"TimePoint": at.isoformat()} for r in packet]).encode(), clock()

    monkeypatch.setattr(cnemc, "fetch", fetch)
    run = submit(daily, user, at=target)
    services.execute(run.pk)
    run.refresh_from_db()
    a, b = run.items.order_by("object_code")
    assert (a.object_code, b.object_code) == ("999991", "999992")
    assert run.result == "partial" and not CityIdentifier.objects.exists()
    assert (
        read_current(
            user.pk,
            dict(
                product=str(daily.product_id),
                scope="synthetic",
                city=str(a.report_city_id),
                report_kind="daily",
                window_definition="local_daily",
                indicator="AQI",
                standard_series="unknown",
                local_report_date=day.date().isoformat(),
            ),
        )["count"]
        == 1
    )
    with pytest.raises(Denied, match="identity_unresolved"):
        resolve(hourly.product, a.object_code, day)
    services.execute(submit(hourly, user, at=target).pk)
    ident = CityIdentifier.objects.get(code=a.object_code)
    assert (ident.city_id, ident.active_period.lower) == (a.report_city_id, target)
    assert CityObservation.objects.filter(
        product=hourly.product, city_id=a.report_city_id, observed_at_utc=target
    ).exists()
    with pytest.raises(Denied, match="identity_unresolved"):
        resolve(hourly.product, a.object_code, day)

    # Inject a reread pointing at the other city's legitimate current revision.
    original = Receipt.objects.get(collection_item=a)
    original.city_revision = Receipt.objects.get(collection_item=b).city_revision
    original.outcome = "duplicate"
    original.save(update_fields=["city_revision", "outcome"])
    detail = read_window(user.pk, run.window_id)
    assert (detail["coverage"]["O"], detail["coverage"]["V"]) == (1, 1)
    assert [r["item_id"] for r in detail["receipts"]] == [b.pk]


def test_daily_old_publication_leaves_gap_and_allows_next_window(lab, monkeypatch):
    from collection import writer
    from observations.models import CityObservation

    user, _ = lab
    job = open_national(lab, "city-list-day")
    now = clock().astimezone(ZoneInfo(cnemc.TIMEZONE))
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    # Advance only the delivery clock; PG keeps controlling leases and commits.
    available = [now]
    monkeypatch.setattr(services, "clock", lambda: available[0])
    monkeypatch.setattr(writer, "clock", lambda: available[0])
    calls = []

    def fetch(endpoint, _code, _name, _at, *, synthetic):
        assert endpoint == "A02" and synthetic
        calls.append(endpoint)
        label = day - timedelta(days=2 if len(calls) == 1 else 0)
        return json.dumps(
            [dict(TimePoint=label.isoformat(), CityCode="999991", Area="F City", AQI=41)]
        ).encode(), available[0]

    monkeypatch.setattr(cnemc, "fetch", fetch)
    prior = submit(job, user, at=day)
    services.execute(prior.pk)
    prior.refresh_from_db()
    assert (
        prior.status,
        prior.error_code,
        prior.request_state,
        prior.batch_id,
        prior.next_retry_at,
    ) == ("failed", "report_not_published", "responded", None, None)
    job.product.refresh_from_db()
    assert not CityObservation.objects.exists() and not job.product.collection_pause
    available[0] = now + timedelta(days=1)
    current = submit(job, user, at=day + timedelta(days=1))
    services.execute(current.pk)
    current.refresh_from_db()
    assert current.status == "finished" and calls == ["A02", "A02"]
    assert CityObservation.objects.get().local_report_date == day.date()


@pytest.mark.parametrize("code", ["city-list-day", "city-trend-day"])
def test_daily_reservation_waits_on_hourly_source_and_expires_at_midnight(lab, monkeypatch, code):
    user, _ = lab
    limits = dict(min_interval_seconds=45, max_concurrent=1, period_seconds=3600, max_requests=6)
    daily = open_national(lab, code, limits)
    hourly = open_national(lab, "city-list-hour", limits)
    midnight = clock().astimezone(ZoneInfo(cnemc.TIMEZONE)).replace(
        hour=0, minute=0, second=0, microsecond=0
    ) + timedelta(days=1)
    wall = [midnight - timedelta(seconds=5)]
    monkeypatch.setattr(services, "clock", lambda: wall[0])
    target = wall[0].replace(minute=0, second=0, microsecond=0)
    hog = submit(hourly, user, at=target)
    assert services.reserve(hog.pk, services.claim(hog.pk))[0] == "A01"
    wait = submit(daily, user, at=target)
    assert services.reserve(wait.pk, services.claim(wait.pk)) is None
    wait.refresh_from_db()
    assert wait.next_retry_at == midnight and wait.reserved_at is None
    wall[0] = midnight
    services.retry_due(wait.pk)
    wait.refresh_from_db()
    assert (wait.status, wait.error_code, wait.reserved_at) == (
        "failed",
        "backfill_unavailable",
        None,
    )
    assert Run.objects.filter(reserved_at__isnull=False).count() == 1


@pytest.mark.parametrize("wait_for_quota", [False, True])
@pytest.mark.parametrize("code", ["city-list-day", "city-trend-day"])
def test_daily_handoff_checks_actual_admission_reservation_and_late_clock(
    lab, monkeypatch, wait_for_quota, code
):
    from collection.models import ScheduleTemplate
    from collection.s08_management_catalog import _check_execution

    user, _ = lab
    limits = dict(min_interval_seconds=45, max_concurrent=1, period_seconds=3600, max_requests=6)
    basis = open_national(lab, code, limits)
    now = clock().astimezone(ZoneInfo(cnemc.TIMEZONE))
    boundary = now.replace(hour=12, minute=0, second=0, microsecond=0) + timedelta(days=1)
    prev = boundary - timedelta(hours=1)
    template = ScheduleTemplate.objects.create(basis_job=basis, allowed_cadences=[86400])
    spec = dict(
        product=basis.product,
        city=basis.city,
        executor=user,
        profile=basis.profile,
        selection=basis.selection,
        cadence_seconds=86400,
        plan_state="active",
        enabled=True,
        schedule_template=template,
        schedule_template_version=template.version,
    )
    old = Job.objects.create(
        **spec,
        schedule_anchor_at=prev,
        effective_from=prev,
        effective_until=boundary,
        next_due_at=prev,
    )
    new = Job.objects.create(
        **spec, schedule_anchor_at=boundary, effective_from=boundary, predecessor=old
    )
    wall = [boundary - timedelta(seconds=1)]
    monkeypatch.setattr(services, "clock", lambda: wall[0])
    if wait_for_quota:
        hourly = open_national(lab, "city-list-hour", limits)
        other = submit(hourly, user, at=prev)
        assert services.reserve(other.pk, services.claim(other.pk))[0] == "A01"
    booked = submit(old, user, at=prev)
    owner = services.claim(booked.pk)
    assert owner
    if wait_for_quota:
        assert services.reserve(booked.pk, owner) is None
        booked.refresh_from_db()
        assert booked.next_retry_at == boundary
    # The worker crosses the segment boundary without its PG lease expiring.
    wall[0] = boundary + timedelta(seconds=1)
    with pytest.raises(Denied, match="precondition_conflict"):
        submit(old, user, at=prev)
    with pytest.raises(Denied, match="precondition_conflict"):
        _check_execution(old, user.pk, prev, "manual", wall[0])
    if wait_for_quota:
        services.retry_due(booked.pk)
        booked.refresh_from_db()
        assert booked.error_code == "precondition_conflict" and booked.status == "paused"
    else:
        with pytest.raises(Denied, match="precondition_conflict"):
            services.reserve(booked.pk, owner)
    services.scheduled(old.pk)
    old.refresh_from_db()
    assert (
        old.enabled
        and old.next_due_at is None
        and not Run.objects.filter(job=old, reason="scheduled").exists()
    )
    assert ControlEvent.objects.filter(
        job=old, action="skipped_slots", slot_start=prev, slot_end=boundary
    ).exists()
    assert submit(new, user, at=boundary).window_id == booked.window_id
    assert not Run.objects.filter(endpoint=cnemc.PRODUCTS[code], reserved_at__isnull=False).exists()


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
