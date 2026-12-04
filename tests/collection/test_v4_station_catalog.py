import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from collection.adapters import cnemc
from collection.cnemc_jobs import PROFILE
from collection.current_stations import register_current_stations
from collection.models import Job, Run, WorkWindow
from collection.writer import manifest
from django.db import IntegrityError, transaction
from observations.catalog import resolve
from observations.cnemc_sources import source_material
from observations.models import (
    City,
    CityIdentifier,
    Product,
    SiteEpoch,
    Source,
    SourceReference,
    Station,
    StationIdentifier,
)
from observations.policy import Denied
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


def parsed(payload, *, at=AT, endpoint="A07", return_packet=False):
    result = cnemc.parse(
        endpoint,
        json.dumps(payload).encode(),
        at + timedelta(minutes=25),
        start=at,
        end=at + HOUR,
        selection={"mode": "all"},
        city_code=FIRST[0] if endpoint == "A04" else "",
        city_name=FIRST[1] if endpoint == "A04" else "",
    )
    return result if return_packet else result.rows


@pytest.fixture
def catalog(django_user_model, settings):
    settings.CNEMC_FIXTURE_HTTP = True
    source = Source.objects.create(
        namespace="cnemc.fixture",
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

    def run(endpoint="A07", *, at=AT, reason="manual", in_progress=False):
        name = "station-city-hour" if endpoint == "A04" else "station-national-hour"
        product, _ = Product.objects.get_or_create(
            source=source,
            code=name,
            defaults={
                "level": "station",
                "shape": "S",
                "family": "F",
                "synthetic": True,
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
        job = Job.objects.create(
            product=product, city=city, executor=actor, profile=PROFILE, enabled=in_progress
        )
        window, _ = WorkWindow.objects.get_or_create(
            product=product,
            scope_key=f"city:{city.pk}" if city else "national",
            target_start=at,
            target_end=at + HOUR,
            profile=job.profile,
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
