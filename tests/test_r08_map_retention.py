"""Map bindings on reviewed directory epochs in disposable PostgreSQL."""

from datetime import timedelta
from zoneinfo import ZoneInfo

import pytest
from collection.registration import install
from observations.backup_authority import wire
from observations.backup_import import ImportedSegment
from observations.backup_projection import identifier_wire
from observations.disposition import dispose_due
from observations.models import City, CityIdentifier, CityObservation, CityRevision, Product, Source
from observations.normalization import BatchContext, ProductProfile, normalize
from observations.policy import REQUIRED, Denied, clock, revoke_grant
from observations.revisions import Candidate
from s02_support import START, allow, ingest_fixture

pytestmark = pytest.mark.django_db(transaction=True)
BEIJING, PLACE = "110000", "1159151595"
L = "city-list-hour"
COORDINATES = ["coordinates"]
CATALOG = sorted(REQUIRED | {"catalog"})


@pytest.fixture
def existing(django_user_model):
    owner = django_user_model.objects.create_superuser("r08-point-curator")
    base = dict(
        namespace="cnemc.fixture",
        collection_limits=dict(
            min_interval_seconds=0, max_concurrent=1, period_seconds=1, max_requests=1
        ),
        products=[dict(code=L, evidence="F contract", attribution="F only", grants=[])],
    )
    p = Product.objects.get(pk=install(owner.pk, base)["products"][L])
    allow(owner, p, fields=CATALOG)
    row = dict(
        product=L,
        code=BEIJING,
        name="北京市",
        geography="beijing",
        evidence="F source identity",
        **{"from": START.isoformat(), "until": (START + timedelta(hours=36)).isoformat()},
    )
    install(owner.pk, base | {"cities": [row]})
    ident = CityIdentifier.objects.get(source=p.source, code=BEIJING)
    assert ident.map_place_id == ""
    return owner, p, base, row, ident


def bind(owner, base, row, **overrides):
    return install(owner.pk, base | {"cities": [row | {"map_place_id": PLACE} | overrides]})


def test_legacy_registration_requires_coordinate_retention_for_whole_epoch(existing):
    owner, p, base, row, ident = existing
    allow(owner, p, "display", fields=COORDINATES)
    with pytest.raises(Denied, match="use_denied"):
        bind(owner, base, row)
    allow(owner, p, fields=COORDINATES, data_until=START.date() + timedelta(days=1))
    with pytest.raises(Denied, match="use_denied"):
        bind(owner, base, row)
    ident.refresh_from_db()
    assert ident.map_place_id == ""

    allow(owner, p, fields=COORDINATES)
    with pytest.raises(Denied, match="catalog_period_conflict"):
        bind(owner, base, row, until=(START + timedelta(hours=35)).isoformat())
    with pytest.raises(Denied, match="catalog_conflict"):
        bind(owner, base, row, evidence="different evidence")
    for _ in range(2):
        bind(owner, base, row)
    install(owner.pk, base | {"cities": [row]})
    ident.refresh_from_db()
    assert CityIdentifier.objects.filter(source=p.source).count() == 1
    assert ident.map_place_id == PLACE and ident.city.name == row["name"]


def test_coordinate_disposition_preserves_observations_and_identity(existing):
    owner, p, base, row, ident = existing
    point_basis = allow(owner, p, fields=COORDINATES)
    allow(owner, p, "process_local", fields=CATALOG)
    display = allow(owner, p, "display", fields=COORDINATES)
    bind(owner, base, row)
    profile = ProductProfile(p.shape, p.source_timezone, "fixture", "hourly_label_unspecified")
    fields = dict(
        object_code=BEIJING,
        source_time=START.astimezone(ZoneInfo(p.source_timezone)).isoformat(),
        indicator="AQI",
        raw_value="52",
        raw_unit="1",
    )
    candidate = Candidate(normalize(profile, fields, BatchContext(clock())))
    ingest_fixture(owner.pk, p.pk, "retained city provenance", "f-national-v1", [candidate])
    observation = CityObservation.objects.get(product=p)
    revision = CityRevision.objects.get(key=observation)
    period = ident.active_period

    dispose_due(revoke_grant(owner.pk, display.pk, "F display withdrawal"))
    ident.refresh_from_db()
    assert ident.map_place_id == PLACE

    assert revoke_grant(owner.pk, point_basis.pk, "F coordinates retention withdrawal") == p.pk
    allow(owner, p, fields=COORDINATES, terms_version="F renewed after boundary")
    with pytest.raises(Denied, match="use_denied"):
        bind(owner, base, row)
    dispose_due(p.pk)
    ident.refresh_from_db()
    assert ident.map_place_id == "" and ident.active_period == period
    assert ident.evidence == row["evidence"] and ident.city_id == observation.city_id
    revision.refresh_from_db()
    assert revision.is_current and revision.value == 52

    bind(owner, base, row)
    ident.refresh_from_db()
    assert ident.map_place_id == PLACE and ident.active_period == period


def test_logical_backup_keeps_directory_whitelist_without_map_binding(existing):
    owner, p, base, row, ident = existing
    allow(owner, p, fields=COORDINATES)
    bind(owner, base, row)
    ident.refresh_from_db()
    payload = wire(identifier_wire(ident))
    assert set(payload) == {"code", "evidence", "period"}
    target = Source.objects.create(namespace="isolated.geo.restore", publisher="F restore target")
    restored_city = City.objects.create(
        source=target, name=ident.city.name, geography=ident.city.geography
    )
    importer = ImportedSegment.__new__(ImportedSegment)
    importer.source, importer.alias = target, "default"
    with pytest.raises(Denied, match="backup_integrity_failed"):
        importer.identifier(
            payload | {"map_place_id": PLACE}, CityIdentifier, "city", restored_city
        )
    restored_ident = importer.identifier(payload, CityIdentifier, "city", restored_city)
    assert restored_ident.map_place_id == "" and restored_ident.active_period == ident.active_period
