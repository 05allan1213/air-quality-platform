import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from io import StringIO
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from accounts.models import GovernanceAction
from collection import writer
from collection.adapters import cnemc
from collection.cnemc_jobs import PROFILE
from collection.current_stations import register_current_stations
from collection.models import Job, Run, WorkWindow
from collection.queries import tally
from collection.writer import commit_chunk, manifest
from django.core.management import call_command
from django.db import IntegrityError, transaction
from observations import cnemc_sources
from observations.catalog import resolve
from observations.cnemc_sources import source_material
from observations.dataset_reads import directory_rows
from observations.models import (
    CatalogChange,
    City,
    CityIdentifier,
    Product,
    QualityDecision,
    Receipt,
    SiteEpoch,
    Source,
    SourceReference,
    Station,
    StationIdentifier,
)
from observations.policy import Denied, Scope, clock
from observations.quality_events import FORMAL_MAPPING, add_key_issue
from observations.queries import changes_since
from psycopg.types.range import Range

pytestmark = pytest.mark.django_db

HOUR = timedelta(hours=1)
AT = datetime(2026, 12, 4, 6, tzinfo=UTC)
FIRST = ("990701", "北城")
SECOND = ("990702", "南城")
STATION_ONLY = ("990703", "站点包独有城市")


def fix_row(code, city=FIRST, name="示例站", *, at=AT, endpoint="A07", city_code=None):
    stamp = at.astimezone(ZoneInfo(cnemc.TIMEZONE)).replace(tzinfo=None).isoformat()
    if endpoint != "A04":
        stamp = f"/Date({int(at.timestamp()) * 1000})/"
    return {
        "StationCode": code,
        "PositionName": name,
        "Area": city[1],
        "CityCode": int(city_code if city_code is not None else city[0]),
        "TimePoint": stamp,
        "AQI": 20,
        "Longitude": "120.0",
        "Latitude": "30.0",
    }


def parsed(payload, *, at=AT, endpoint="A07", return_packet=False, standard=None):
    result = cnemc.parse(
        endpoint,
        json.dumps(payload).encode(),
        at + timedelta(minutes=25),
        start=at,
        end=at + HOUR,
        selection={"mode": "all"},
        standard=standard or {},
        city_code=FIRST[0] if endpoint == "A04" else "",
        city_name=FIRST[1] if endpoint == "A04" else "",
    )
    return result if return_packet else result.rows


@pytest.fixture
def catalog(django_user_model, settings, request, monkeypatch):
    formal = getattr(request, "param", False)
    settings.CNEMC_FIXTURE_HTTP = True
    if formal:
        settings.CNEMC_MODE = "periodic"
        # Exercise the formal contract with task-owned rows and material. There is no network.
        material = {
            name: [dict(row, dataset=f"Test-only formal {name}") for row in rows]
            for name, rows in cnemc_sources._material()["cnemc.fixture"].items()
        }
        monkeypatch.setattr(cnemc_sources, "_material", lambda: {"cnemc": material})
    source = Source.objects.create(
        namespace="cnemc" if formal else "cnemc.fixture",
        publisher="F",
        collection_limits=dict(
            min_interval_seconds=0, period_seconds=60, max_requests=1, max_concurrent=1
        ),
    )
    actor = django_user_model.objects.create_superuser(username="station-operator")
    city_ids = {}
    for code, name in (FIRST, SECOND):
        city = City.objects.create(source=source, name=name, geography=code)
        city_ids[code] = city
        CityIdentifier.objects.create(
            source=source,
            city=city,
            code=code,
            evidence="F city",
            active_period=Range(AT - 2 * HOUR, None),
        )

    def run(endpoint="A07", *, at=AT, reason="manual", in_progress=False, selection=None):
        name = "station-city-hour" if endpoint == "A04" else "station-national-hour"
        product, _ = Product.objects.get_or_create(
            source=source,
            code=name,
            defaults={
                "level": "station",
                "shape": "S",
                "family": "S" if formal else "F",
                "synthetic": not formal,
                "source_timezone": cnemc.TIMEZONE,
                "contract_version": cnemc.VERSION,
            },
        )
        ref, _ = SourceReference.objects.get_or_create(
            source=source, **source_material(product, cnemc.PRODUCTS[name])[0]
        )
        if product.source_reference_id != ref.pk:
            product.source_reference = ref
            product.save(update_fields=["source_reference"])
        city = city_ids[FIRST[0]] if endpoint == "A04" else None
        if formal:
            CityIdentifier.objects.filter(source=source, source_reference=None).update(
                source_reference=ref
            )
        job = Job.objects.create(
            product=product,
            city=city,
            executor=actor,
            profile=PROFILE,
            enabled=in_progress,
            selection=selection or {},
        )
        window, _ = WorkWindow.objects.get_or_create(
            product=product,
            scope_key=f"city:{city.pk}" if city else "national",
            target_start=at,
            target_end=at + HOUR,
            profile=job.profile,
            defaults={"selection": job.selection},
        )
        attempt = {}
        if in_progress:
            owner = uuid4()
            now = datetime.now(UTC)
            window.owner = owner
            window.generation = 1
            window.lease_until = now + HOUR
            window.save(update_fields=["owner", "generation", "lease_until"])
            attempt = dict(
                status="running",
                owner=owner,
                generation=1,
                started_at=now,
                request_state="responded",
                reserved_at=at,
                fetched_at=at,
            )
        return Run.objects.create(
            job=job,
            window=window,
            actor=actor,
            executor=actor,
            endpoint=endpoint,
            reason=reason,
            source_reference=ref,
            **attempt,
        )

    return source, city_ids, run


def register(run, rows, city_conflicts=None):
    with transaction.atomic():
        Source.objects.select_for_update().get(pk=run.job.product.source_id)
        return register_current_stations(run, rows, city_conflicts or {})


def test_a07_first_publication_creates_current_station_with_provenance(catalog):
    _, cities, make_run = catalog
    run = make_run()
    packet = parsed([fix_row("9001A"), fix_row("9002A", SECOND)])
    assert register(run, packet) == {}
    assert register(run, packet) == {}
    assert StationIdentifier.objects.count() == SiteEpoch.objects.count() == 2
    for row in packet:
        ident = StationIdentifier.objects.get(code=row.object_code)
        epoch, geography = resolve(run.job.product, row.object_code, AT)
        assert ident.station_id == epoch.station_id
        assert ident.source_reference_id == epoch.source_reference_id == run.source_reference_id
        assert epoch.city == cities[row.city_code] and geography == row.city_code
        assert ident.active_period == epoch.active_period == Range(AT, None)
        assert "A07 StationCode/PositionName + CityCode/Area" in epoch.location_evidence
        assert str(run.pk) in ident.evidence
        assert epoch.longitude is epoch.latitude is None and epoch.crs == ""
    assert run.window.expected is None
    assert run.job.expected_codes is None


def test_a07_bad_city_or_conflicting_station_does_not_block_independent_rows(catalog):
    _, _, make_run = catalog
    packet = parsed(
        [
            fix_row("9001A"),
            fix_row("9001A", SECOND),
            fix_row("9002A"),
            fix_row("9002A", name="不同站名"),
            fix_row("9003A", city_code="990799"),
            fix_row("9004A", city_code=SECOND[0]),
            fix_row("9005A"),
        ]
    )
    assert register(make_run(), packet) == {
        "9001A": "station_identity_conflict",
        "9002A": "station_identity_conflict",
        "9003A": "identity_unresolved",
        "9004A": "city_mismatch",
    }
    assert list(StationIdentifier.objects.values_list("code", flat=True)) == ["9005A"]
    assert register(make_run(), packet[-1:], {FIRST[0]: "city_identity_conflict"}) == {
        "9005A": "city_identity_conflict"
    }


def test_a04_city_code_zero_uses_job_city_and_requires_matching_area(catalog):
    _, cities, make_run = catalog
    run = make_run("A04")
    (row,) = parsed([fix_row("9001A", endpoint="A04", city_code=0)], endpoint="A04")
    assert row.city_code is None
    wrong_name = replace(row, object_code="9002A", area=SECOND[1])
    wrong_code = replace(row, object_code="9003A", city_code=SECOND[0], area=SECOND[1])
    assert register(run, [row, wrong_name, wrong_code]) == {
        "9002A": "city_mismatch",
        "9003A": "city_mismatch",
    }
    (epoch,) = SiteEpoch.objects.all()
    assert epoch.city == cities[FIRST[0]] and epoch.active_period == Range(AT, None)
    assert "A04 StationCode/PositionName + Area/Job.city" in epoch.location_evidence
    same_station = parsed([fix_row("9001A")])
    assert register(make_run(), same_station) == {}
    assert StationIdentifier.objects.count() == SiteEpoch.objects.count() == 1


def test_spurious_prior_or_changed_identity_cannot_extend_or_replace_current_epoch(catalog):
    _, cities, make_run = catalog
    run = make_run()
    assert register(run, parsed([fix_row("9001A")])) == {}
    prior = AT - HOUR
    assert register(make_run(at=prior), parsed([fix_row("9001A", at=prior)], at=prior)) == {
        "9001A": "station_identity_conflict"
    }
    with pytest.raises(Denied, match="identity_unresolved"):
        resolve(run.job.product, "9001A", prior)
    later = AT + HOUR
    assert register(make_run(at=later), parsed([fix_row("9001A", SECOND, at=later)], at=later)) == {
        "9001A": "station_identity_conflict"
    }
    epoch, _ = resolve(run.job.product, "9001A", later)
    assert epoch.city == cities[FIRST[0]] and epoch.active_period == Range(AT, None)
    assert register(make_run("A10", reason="backfill"), parsed([fix_row("9099A")])) == {}
    assert StationIdentifier.objects.count() == SiteEpoch.objects.count() == 1


def test_manifest_auto_registers_a07_only_city_and_isolates_bad_rows(catalog):
    _, _, make_run = catalog
    run = make_run(in_progress=True)
    incoming = parsed(
        [
            fix_row("9001A"),
            fix_row("9002A", STATION_ONLY),
            fix_row("9003A", city_code="990799"),
            fix_row("9004A", (FIRST[0], "错误城市名")),
            fix_row("9005A"),
            fix_row("9005A", name="不同站名"),
            fix_row("9006A", city_code=0),
            fix_row("9007A", SECOND, city_code="990798"),
        ],
        return_packet=True,
    )
    cells, anomaly = manifest(run.pk, run.owner, incoming)
    assert anomaly and {cell.row.object_code for cell in cells} == {"9001A", "9002A"}
    ident = CityIdentifier.objects.get(code=STATION_ONLY[0])
    assert ident.city.name == STATION_ONLY[1]
    assert ident.source_reference_id == run.source_reference_id
    assert ident.map_place_id == "" and ident.map_valid_from is None
    assert StationIdentifier.objects.count() == 2
    run.refresh_from_db()
    assert run.batch.source_reference_id == run.source_reference_id
    assert {q.code: q.scope["source_rows"] for q in run.quality_issues.all()} == {
        "city_identity_conflict": [3, 8],
        "city_mismatch": [4],
        "station_identity_conflict": [5, 6],
        "invalid_city_code": [7],
    }


def test_same_source_legacy_directory_is_preserved_and_excluded_from_current_a04(catalog):
    source, cities, make_run = catalog
    run = make_run("A04")
    (row,) = parsed([fix_row("9001A", endpoint="A04", city_code=0)], endpoint="A04")
    assert register(run, [row]) == {}
    station = Station.objects.create(source=source, name="旧站")
    old_ident = StationIdentifier.objects.create(
        source=source, station=station, code="9002A", active_period=Range(AT, None)
    )
    old_epoch = SiteEpoch.objects.create(
        station=station,
        city=cities[FIRST[0]],
        name=station.name,
        active_period=Range(AT, None),
        location_evidence="historical fixture",
        certainty="documented",
    )
    legacy = Product.objects.create(
        source=source, code="legacy-station", level="station", shape="S", family="F", synthetic=True
    )
    from observations.s04_station import epoch_queryset

    assert not epoch_queryset(legacy).exists()
    assert not epoch_queryset(run.job.product).filter(pk=old_epoch.pk).exists()
    assert StationIdentifier.objects.filter(pk=old_ident.pk).exists()
    assert SiteEpoch.objects.filter(pk=old_epoch.pk).exists()
    assert CityIdentifier.objects.filter(code=FIRST[0]).exists()
    ident = StationIdentifier.objects.get(code="9001A")
    epoch = SiteEpoch.objects.get(station=ident.station)
    assert ident.source_reference_id == epoch.source_reference_id == run.source_reference_id
    assert epoch.city == cities[FIRST[0]] and epoch.city.name == FIRST[1]


def test_station_provenance_cannot_be_removed_or_borrowed_from_another_source(catalog):
    source, _, make_run = catalog
    run = make_run()
    assert register(run, parsed([fix_row("9001A")])) == {}
    ident = StationIdentifier.objects.get(code="9001A")
    with pytest.raises(IntegrityError, match="station directory source already established"):
        with transaction.atomic():
            StationIdentifier.objects.filter(pk=ident.pk).update(source_reference=None)
    other_source = Source.objects.create(namespace="other", publisher="F")
    other_city = City.objects.create(source=other_source, name="Other", geography="other")
    with pytest.raises(IntegrityError, match="site epoch city source mismatch"):
        with transaction.atomic():
            SiteEpoch.objects.filter(station=ident.station).update(city=other_city)
    with pytest.raises(IntegrityError, match="station identifier source mismatch"):
        with transaction.atomic():
            StationIdentifier.objects.filter(pk=ident.pk).update(source=other_source)
    assert SiteEpoch.objects.get(station=ident.station).city.source == source


def add_unverified_station(source, city, code="9001A"):
    station = Station.objects.create(source=source, name="示例站")
    ident = StationIdentifier.objects.create(
        source=source,
        station=station,
        code=code,
        active_period=Range(AT - 2 * HOUR, None),
        evidence="legacy code",
    )
    epoch = SiteEpoch.objects.create(
        station=station,
        city=city,
        name=station.name,
        active_period=ident.active_period,
        location_evidence="legacy site",
        certainty="documented",
    )
    return ident, epoch


def write_fixture_station(run, *, at, row_fields=None, standard=None):
    packet = parsed(
        [fix_row("9001A", at=at, endpoint=run.endpoint) | (row_fields or {})],
        at=at,
        endpoint=run.endpoint,
        return_packet=True,
        standard=standard,
    )
    cells, anomaly = manifest(run.pk, run.owner, packet)
    commit_chunk(run.pk, run.owner, cells, 0, True, response_anomaly=anomaly)
    return Receipt.objects.get(
        batch__collection_run=run, collection_item__indicator="AQI"
    ).station_revision


def test_national_station_write_bucket_requires_exact_contribution_and_window(catalog):
    from collection.station_write_days import station_write_days

    _, _, make_run = catalog
    run = make_run(in_progress=True, selection={"mode": "all"})
    revision = write_fixture_station(run, at=AT)
    origin = Receipt.objects.get(station_revision=revision, outcome="first")
    zone = ZoneInfo("Asia/Shanghai")
    day = revision.created_at.astimezone(zone).date()

    def buckets(values=None, date=day):
        return station_write_days(
            run.job.product, values or {}, date, date + timedelta(days=1), zone, 10
        )

    assert buckets().totals == {day: {"first": 1}}
    counts, (cell,) = tally(run.window, indicator="AQI")
    assert (counts["E"], counts["O"], counts["accepted"], counts["V"]) == (None, 1, 1, 1)
    assert buckets().proven_windows == {run.window_id}
    assert buckets(date=day + timedelta(days=1)).totals == {}
    assert buckets({"object_code": "9001A"}) is None
    origin.pk = None
    origin.outcome, origin.ordinal = "duplicate", 101
    origin.save(force_insert=True)
    assert buckets().totals == {day: {"first": 1}}
    counts, cells = tally(run.window, indicator="AQI")
    assert (counts["O"], counts["accepted"], counts["V"]) == (1, 1, 1)
    assert cells[cell]["received"] and cells[cell]["accepted"] and cells[cell]["valid"]
    origin.pk = None
    origin.outcome, origin.ordinal = "first", 102
    origin.save(force_insert=True)
    assert buckets().totals == {}  # two producers, neither safely attributable
    counts, cells = tally(run.window, indicator="AQI")
    assert (counts["O"], counts["accepted"], counts["V"]) == (1, 1, 0)
    assert cells[cell]["received"] and cells[cell]["accepted"] and not cells[cell]["valid"]
    assert cells[cell]["reason"] == "insufficient_evidence"
    restricted = make_run(
        in_progress=True, at=AT + HOUR, selection={"mode": "include", "objects": {"9001A": ["AQI"]}}
    )
    write_fixture_station(restricted, at=AT + HOUR)
    assert buckets().totals == {}
    assert buckets().review_windows == {restricted.window_id}


@pytest.mark.parametrize("wrong_dimension", ["station", "indicator", "hour"])
def test_a07_tally_does_not_count_mismatched_receipt(catalog, wrong_dimension):
    _, _, make_run = catalog
    run = make_run("A07", in_progress=True, selection={"mode": "all"})
    original = write_fixture_station(run, at=AT, row_fields={"CO": 0.5})
    receipt = Receipt.objects.get(station_revision=original, outcome="first")
    code = original.key.object_code
    counts, (cell,) = tally(run.window, object_code=code, indicator="AQI")
    assert (counts["O"], counts["accepted"], counts["V"]) == (1, 1, 1)

    if wrong_dimension == "station":
        # A separate site/code at the same time and with the same indicator.
        other = make_run("A07", at=AT, in_progress=True, selection={"mode": "all"})
        target = write_fixture_station(other, at=AT, row_fields={"StationCode": "9002A"})
    elif wrong_dimension == "indicator":
        target = Receipt.objects.get(
            batch=receipt.batch, collection_item__indicator="CO"
        ).station_revision
    else:
        other = make_run("A07", at=AT + HOUR, in_progress=True, selection={"mode": "all"})
        target = write_fixture_station(other, at=AT + HOUR)

    def dimensions(key):
        return key.object_code, key.indicator, key.observed_at_utc

    assert target.key.product_id == original.key.product_id
    assert target.is_current and target.quality == "valid"
    assert [
        name
        for name, old, new in zip(
            ("station", "indicator", "hour"),
            dimensions(original.key),
            dimensions(target.key),
            strict=True,
        )
        if old != new
    ] == [wrong_dimension]
    # Keep the accepted item and its batch unchanged. PG enforces that relationship
    # but does not check the revision's station/indicator/hour against the item.
    assert Receipt.objects.filter(pk=receipt.pk).update(station_revision=target) == 1
    counts, cells = tally(run.window, object_code=code, indicator="AQI")
    assert (counts["E"], counts["O"], counts["accepted"], counts["V"]) == (None, 0, 0, 0)
    assert set(cells) == {cell}
    assert not any(cells[cell][key] for key in ("received", "accepted", "valid"))
    assert cells[cell]["reason"] == "insufficient_evidence"


def test_station_write_trend_reviews_only_exception_window_and_shares_limit(
    catalog, client, monkeypatch
):
    from collection import s07_admin

    _, _, make_run = catalog
    all_stations = {"mode": "all"}
    ordinary = make_run(in_progress=True, selection=all_stations)
    write_fixture_station(ordinary, at=AT)
    retried = make_run(in_progress=True, selection=all_stations, at=AT + HOUR)
    revision = write_fixture_station(retried, at=AT + HOUR)
    make_run(at=AT + HOUR, reason="retry", selection=all_stations)
    day = revision.created_at.astimezone(ZoneInfo(cnemc.TIMEZONE)).date()
    query = dict(
        product=ordinary.job.product_id,
        scope="synthetic",
        metric="writes",
        start=day.isoformat(),
        end=(day + timedelta(days=1)).isoformat(),
    )
    client.force_login(ordinary.actor)
    visited = []
    review = s07_admin.review_window

    def observe(window, *args):
        visited.append(window.pk)
        return review(window, *args)

    monkeypatch.setattr(s07_admin, "review_window", observe)
    url = "/api/v1/admin/operations/trends/"
    response = client.get(url, query)
    assert response.status_code == 200, response.json()
    assert response.json()["write_buckets"] == [
        dict(date=day.isoformat(), new_keys=2, source_revisions=0)
    ]
    assert visited == [retried.window_id, retried.window_id]  # before and after the session check
    monkeypatch.setattr(s07_admin, "MAX_WINDOWS", 1)
    response = client.get(url, query)
    assert response.status_code == 400 and response.json()["code"] == "query_too_large"


@pytest.mark.parametrize("catalog", [True], indirect=True)
@pytest.mark.parametrize("endpoint", ["A04", "A07"])
def test_same_code_open_unverified_epoch_isolated_from_formal_publication(
    catalog, endpoint, django_user_model, client, monkeypatch
):
    source, cities, make_run = catalog
    old_ident, old_epoch = add_unverified_station(source, cities[FIRST[0]])
    prior = AT - HOUR
    previous_run = make_run(endpoint, at=prior, in_progress=True)
    with monkeypatch.context() as historical_writer:
        # Reproduce an observation written before source-verified station registration.
        historical_writer.setattr(writer, "register_current_stations", lambda *args: {})
        prior_revision = write_fixture_station(previous_run, at=prior)
    assert prior_revision.key.site_epoch_id == old_epoch.pk
    run = make_run(endpoint, in_progress=True)
    revision = write_fixture_station(run, at=AT)
    product = run.job.product
    epoch = revision.key.site_epoch
    assert epoch.pk != old_epoch.pk and epoch.station_id != old_epoch.station_id
    old_ident.refresh_from_db()
    old_epoch.refresh_from_db()
    assert old_ident.active_period == old_epoch.active_period == Range(AT - 2 * HOUR, AT)
    assert old_ident.source_reference_id is old_epoch.source_reference_id is None
    assert prior_revision.key.site_epoch_id == resolve(product, "9001A", prior)[0].pk
    ident = StationIdentifier.objects.get(station=epoch.station, code="9001A")
    assert ident.active_period == epoch.active_period == Range(AT, None)
    assert ident.source_reference_id == epoch.source_reference_id == run.source_reference_id
    assert tally(run.window, indicator="AQI")[0]["V"] == 1
    run.refresh_from_db()
    assert run.status == "finished"

    client.force_login(django_user_model.objects.create_user(username="station-read"))
    directory = client.get(
        f"/api/v1/cities/{epoch.city_id}/stations/", {"product": product.pk, "at": AT.isoformat()}
    )
    assert directory.status_code == 200, directory.json()
    assert [(r["site_epoch"], r["codes"]) for r in directory.json()["results"]] == [
        (epoch.pk, ["9001A"])
    ]
    exact = {
        "product": product.pk,
        "site_epoch": epoch.pk,
        "indicator": "AQI",
        "report_kind": "hourly",
        "window_definition": revision.key.window_definition,
        "standard_series": revision.key.standard_series,
        "observed_at": AT.isoformat(),
    }
    response = client.get("/api/v1/observations/current/", exact)
    assert response.status_code == 200, response.json()
    assert [r["revision_id"] for r in response.json()["results"]] == [revision.pk]
    assert (
        client.get(
            "/api/v1/observations/current/",
            exact | {"site_epoch": old_epoch.pk, "observed_at": prior.isoformat()},
        ).status_code
        == 403
    )
    history = client.get(
        "/api/v1/observations/query/",
        {
            "product": product.pk,
            "site_epochs": epoch.pk,
            "mode": "window",
            "indicators": "AQI",
            "report_kind": "hourly",
            "window_definition": revision.key.window_definition,
            "start": prior.isoformat(),
            "end": (AT + HOUR).isoformat(),
        },
    )
    assert history.status_code == 200, history.json()
    assert [r["revision"] for r in history.json()["results"]] == [revision.pk]


def test_unsupported_boundary_does_not_detach_existing_observation(catalog, monkeypatch):
    source, cities, make_run = catalog
    old_ident, old_epoch = add_unverified_station(source, cities[FIRST[0]])
    later = AT + HOUR
    previous_run = make_run(at=later, in_progress=True)
    with monkeypatch.context() as historical_writer:
        historical_writer.setattr(writer, "register_current_stations", lambda *args: {})
        prior_revision = write_fixture_station(previous_run, at=later)
    assert prior_revision.key.site_epoch_id == old_epoch.pk
    run = make_run()
    assert register(run, parsed([fix_row("9001A")])) == {"9001A": "station_identity_conflict"}
    old_ident.refresh_from_db()
    old_epoch.refresh_from_db()
    assert old_ident.active_period == old_epoch.active_period == Range(AT - 2 * HOUR, None)
    assert StationIdentifier.objects.count() == SiteEpoch.objects.count() == 1


def governance_lookup(client, family, target, command):
    return client.post(
        "/api/v1/admin/command-receipts/lookup/",
        {"family": family, "target": target, "command": command},
        content_type="application/json",
    )


def governance_audit(client, kind, target):
    now = clock()
    return client.get(
        "/api/v1/admin/object-audit/",
        {
            "kind": kind,
            "id": target,
            "start": (now - HOUR).isoformat(),
            "end": (now + HOUR).isoformat(),
        },
    )


def assert_committed_action(client, family, target, command, expected):
    key = "event_version" if family == "quality" else "version"
    lookup = governance_lookup(client, family, target, command)
    assert lookup.status_code == 200, lookup.json()
    row = lookup.json()
    assert (row["action_id"], row["state"], row["version"]) == (
        expected["action_id"],
        expected["status"],
        expected[key],
    )
    return row


def assert_audited_action(client, kind, target, expected):
    response = governance_audit(client, kind, target)
    assert response.status_code == 200, response.json()
    (row,) = response.json()["results"]
    assert row["action"] == expected and row["actor_relation"] == "self"


@pytest.mark.parametrize("catalog", [True], indirect=True)
@pytest.mark.parametrize("endpoint", ["A04", "A07"])
def test_formal_grade_mapping_keeps_origin_and_reads_derived(
    catalog, client, django_user_model, endpoint
):
    from django.contrib.auth.models import Permission

    _, _, make_run = catalog
    run = make_run(endpoint, in_progress=True)
    original = write_fixture_station(
        run,
        at=AT,
        row_fields={"AqiLevel": 1},
        standard={
            "series": "HJ633-2026",
            "basis": "source_stated",
            "evidence": "Test-only declaration",
            "from": "2026-12-01",
            "until": "2027-01-01",
        },
    )
    key, product = original.key, run.job.product
    origin = Receipt.objects.get(station_revision=original)
    assert cnemc_sources.endpoint_for(product) == endpoint and not product.synthetic
    assert origin.collection_metadata["source_grade"] == 1
    assert original.provenance["grade"] == 1 and original.raw_value is None
    # Model a previously faulty local grade projection. The original source value is unchanged.
    original.provenance = dict(original.provenance, grade=2, color="#FFFF00")
    original.save(update_fields=["provenance"])
    event = add_key_issue(key, "mapping_review_required", batch=origin.batch, receipt=origin)
    path = f"/api/v1/admin/quality-issues/{event.pk}/"
    reviewer = django_user_model.objects.create_user(username="grade-reviewer")
    reviewer.user_permissions.add(Permission.objects.get(codename="review_observation"))
    client.force_login(reviewer)
    preview = client.get(path)
    assert preview.status_code == 200, preview.json()
    assert preview.json()["evidence"] == {}
    client.force_login(run.actor)
    rejected = client.get(path, {"mapping_target": "9002A"})
    assert rejected.status_code == 200 and rejected.json()["evidence"] == {}
    preview = client.get(path)
    assert preview.status_code == 200, preview.json()
    command = {
        "action": "correct_mapping",
        "reason_code": "registered_mapping",
        "request_id": str(uuid4()),
        "expected_version": preview.json()["event_version"],
        "evidence_ref": preview.json()["evidence"]["correct_mapping"],
    }
    actor = django_user_model.objects.create_user(username="grade-adjudicator")
    adjudicate = Permission.objects.get(codename="adjudicate_quality")
    review = Permission.objects.get(codename="review_observation")
    actor.user_permissions.add(adjudicate, review)
    client.force_login(actor)
    preview = client.get(path).json()
    command["evidence_ref"] = preview["evidence"]["correct_mapping"]
    response = client.post(path + "actions/", command, content_type="application/json")
    assert response.status_code == 200, response.json()
    applied = response.json()
    assert applied["outcome"] == "local_mapping_fix"
    # Recover the committed command before repeating the write or reading other state.
    recovered = assert_committed_action(client, "quality", event.pk, command, applied)
    assert recovered["impact"] == {
        "state": "available",
        "affected": applied["affected"],
        "outcome": "local_mapping_fix",
    }
    assert_committed_action(client, "quality", event.pk, command, applied)
    assert_audited_action(client, "quality_issue", event.pk, "correct_mapping")
    client.force_login(run.actor)
    assert governance_lookup(client, "quality", event.pk, command).status_code == 404
    client.force_login(actor)
    mapped = key.revisions.get(is_current=True)
    original.refresh_from_db()
    assert not original.is_current and original.provenance["grade"] == 2
    assert mapped.value == original.value == Decimal("20")
    assert mapped.provenance["grade"] == 1 and mapped.provenance["mapping"] == FORMAL_MAPPING
    proof = Receipt.objects.get(station_revision=mapped).collection_metadata
    assert proof == origin.collection_metadata | {"derived_from_receipt": origin.pk}
    counts, _ = tally(run.window, indicator="AQI")
    assert (counts["E"], counts["O"], counts["accepted"], counts["V"]) == (None, 1, 1, 1)
    assert (
        QualityDecision.objects.filter(station_before=original, station_after=mapped).count() == 1
    )
    response = client.get(
        "/api/v1/observations/current/",
        {
            "product": product.pk,
            "site_epoch": key.site_epoch_id,
            "indicator": "AQI",
            "report_kind": "hourly",
            "window_definition": key.window_definition,
            "standard_series": key.standard_series,
            "observed_at": AT.isoformat(),
        },
    )
    assert response.status_code == 200, response.json()
    row = response.json()["results"][0]
    assert row["revision_id"] == mapped.pk and row["grade"] == row["source_grade"] == 1
    history = client.get(
        "/api/v1/observations/query/",
        {
            "product": product.pk,
            "site_epochs": key.site_epoch_id,
            "mode": "window",
            "indicators": "AQI",
            "report_kind": "hourly",
            "window_definition": key.window_definition,
            "start": AT.isoformat(),
            "end": (AT + HOUR).isoformat(),
        },
    )
    assert history.status_code == 200, history.json()
    assert [r["revision"] for r in history.json()["results"]] == [mapped.pk]
    replay = client.post(path + "actions/", command, content_type="application/json")
    assert replay.status_code == 200 and QualityDecision.objects.count() == 1, replay.json()
    assert GovernanceAction.objects.filter(pk=applied["action_id"]).count() == 1
    actor.user_permissions.remove(adjudicate)
    assert governance_lookup(client, "quality", event.pk, command).status_code == 404
    actor.user_permissions.remove(review)
    assert governance_audit(client, "quality_issue", event.pk).status_code == 403
    actor.user_permissions.add(adjudicate, review)
    origin.batch.redacted = True
    origin.batch.save(update_fields=["redacted"])
    assert client.get(path).status_code == 404
    assert governance_lookup(client, "quality", event.pk, command).status_code == 404
    audit_response = governance_audit(client, "quality_issue", event.pk)
    assert audit_response.status_code == 403 and audit_response.json() == {"code": "use_denied"}


@pytest.mark.parametrize("catalog", [True], indirect=True)
def test_formal_directory_published_label_uses_origin_and_manager(
    catalog, client, django_user_model
):
    from django.contrib.auth.models import Permission

    _, cities, make_run = catalog
    run = make_run("A04", in_progress=True)
    revision = write_fixture_station(run, at=AT)
    origin = Receipt.objects.get(station_revision=revision)
    epoch = revision.key.site_epoch
    ident = StationIdentifier.objects.get(station=epoch.station)
    product = run.job.product
    path = f"/api/v1/admin/stations/{epoch.station_id}/changes/"
    selector = {
        "product": product.pk,
        "action": "rename",
        "identifier": ident.pk,
        "at": AT.isoformat(),
        "target": epoch.name,
    }
    reviewer = django_user_model.objects.create_user(username="directory-reviewer")
    reviewer.user_permissions.add(Permission.objects.get(codename="review_observation"))
    client.force_login(reviewer)
    assert client.get(path, selector).status_code == 403
    manager = django_user_model.objects.create_user(username="formal-directory-manager")
    manage = Permission.objects.get(codename="manage_catalog")
    manager.user_permissions.add(Permission.objects.get(codename="review_observation"), manage)
    client.force_login(manager)
    assert client.get(path, selector | {"target": "未有来源的名字"}).status_code == 403
    assert client.get(path, selector | {"at": (AT + HOUR).isoformat()}).status_code == 403
    assert (
        client.get(
            path, selector | {"action": "relocate", "target": cities[SECOND[0]].pk}
        ).status_code
        == 403
    )
    preview = client.get(path, selector)
    assert preview.status_code == 200, preview.json()
    commands = {
        "action": "rename",
        "reason_code": "documented_rename",
        "expected_version": preview.json()["version"],
        "request_id": str(uuid4()),
        "evidence_ref": preview.json()["evidence_ref"],
    }
    response = client.post(path, commands, content_type="application/json")
    assert response.status_code == 200, response.json()
    applied = response.json()
    assert applied["status"] == "applied"
    assert_committed_action(client, "station_change", epoch.station_id, commands, applied)
    assert_audited_action(client, "station", epoch.station_id, "rename")
    client.force_login(run.actor)
    assert (
        governance_lookup(client, "station_change", epoch.station_id, commands).status_code == 404
    )
    client.force_login(manager)
    record = CatalogChange.objects.get(epoch=epoch, identifier=ident)
    assert record.label.source_reference_id == origin.batch.source_reference_id
    assert record.label.code == epoch.name
    assert record.label.evidence.endswith(f"receipt {origin.pk}")
    ident.refresh_from_db()
    assert ident.active_period == Range(AT, None) and record.active_period == ident.active_period
    day = revision.key.source_local_date
    scope = Scope("*", "*", "*", day, day + timedelta(days=1))
    assert any(
        v["kind"] == "catalog_changed" for v in changes_since(0, product.pk, scope, run.actor_id)
    )
    replay = client.post(path, commands, content_type="application/json")
    assert replay.status_code == 200 and replay.json()["action_id"] == response.json()["action_id"]
    assert CatalogChange.objects.filter(action_id=applied["action_id"]).count() == 1
    manager.user_permissions.remove(manage)
    assert (
        governance_lookup(client, "station_change", epoch.station_id, commands).status_code == 404
    )
    assert governance_audit(client, "station", epoch.station_id).status_code == 403
    manager.user_permissions.add(manage)
    origin.batch.redacted = True
    origin.batch.save(update_fields=["redacted"])
    assert client.post(path, commands, content_type="application/json").status_code == 403
    assert (
        governance_lookup(client, "station_change", epoch.station_id, commands).status_code == 404
    )
    audit_response = governance_audit(client, "station", epoch.station_id)
    assert audit_response.status_code == 403 and audit_response.json() == {"code": "use_denied"}
    assert not any(
        v["kind"] == "catalog_changed" for v in changes_since(0, product.pk, scope, run.actor_id)
    )


@pytest.mark.parametrize("catalog", [True], indirect=True)
def test_formal_site_and_city_changes_use_independent_local_material(catalog, tmp_path):
    source, cities, make_run = catalog
    run = make_run("A07", at=AT, reason="scheduled", in_progress=True)
    revision = write_fixture_station(run, at=AT)
    p = run.job.product
    old = revision.key.site_epoch
    ident = StationIdentifier.objects.get(station=old.station)
    at = AT + HOUR

    def registered_material(product, row, action, statement, **fields):
        path = tmp_path / "material.json"
        path.write_text(
            json.dumps(
                {
                    "action": action,
                    "product": product.pk,
                    "request_id": str(uuid4()),
                    "identifier": row.pk,
                    "code": row.code,
                    "at": at.isoformat(),
                    "evidence": {
                        "publisher": "Injected catalogue authority",
                        "citation": "Fixture notice A, section 1",
                        "statement": statement,
                    },
                }
                | fields
            ),
            encoding="utf-8",
        )
        out = StringIO()
        call_command(
            "catalog_evidence", "--actor", run.actor.username, "--record", str(path), stdout=out
        )
        result = json.loads(out.getvalue())
        assert result["status"] == "applied", result
        out = StringIO()
        call_command(
            "catalog_evidence",
            "--actor",
            run.actor.username,
            "--show",
            result["action_id"],
            stdout=out,
        )
        assert json.loads(out.getvalue()) == result
        return result

    move = registered_material(
        p,
        ident,
        "relocate",
        "At 07:00 UTC the 9001A station moved to 990702.",
        epoch=old.pk,
        target=cities[SECOND[0]].pk,
        target_city_code=SECOND[0],
    )
    moved = resolve(p, ident.code, at)[0]
    assert moved.pk == move["result"]["new_epoch"] and moved.city_id == cities[SECOND[0]].pk
    assert directory_rows(p, SiteEpoch.objects.filter(pk=moved.pk), station=True).exists()
    revision.key.refresh_from_db()
    assert revision.key.site_epoch_id == old.pk

    live_city = Product.objects.create(
        source=source,
        code="city-live-hour",
        level="city",
        shape="C",
        family="C",
        contract_version=cnemc.VERSION,
        source_timezone=cnemc.TIMEZONE,
    )
    live_city.source_reference = SourceReference.objects.create(
        source=source,
        **source_material(live_city, "A03")[0],
    )
    live_city.save(update_fields=["source_reference"])
    city_code = CityIdentifier.objects.get(city=cities[FIRST[0]])
    change = registered_material(
        live_city,
        city_code,
        "city_code_change",
        "At 07:00 UTC code 990701 becomes 990711.",
        new_code="990711",
    )
    assert resolve(live_city, "990711", at)[0] == cities[FIRST[0]]
    new_code = CityIdentifier.objects.filter(pk=change["result"]["new_identifier"])
    assert directory_rows(live_city, new_code).exists()
    assert new_code.get().source_reference_id == city_code.source_reference_id
