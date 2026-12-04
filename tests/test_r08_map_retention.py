"""Map bindings on reviewed directory epochs in disposable PostgreSQL."""

from datetime import timedelta

import pytest
from collection.registration import install
from legacy_receipts import grant_count
from observations.models import CityIdentifier, CityObservation, CityRevision, Product
from observations.national_source import publication_material
from observations.policy import Denied
from test_r08_national_publication import MAP_START
from test_s04_national import put, sample

pytestmark = pytest.mark.django_db(transaction=True)
BEIJING, PLACE = "110000", "1159151595"
L = "city-list-hour"


@pytest.fixture
def existing(django_user_model):
    owner = django_user_model.objects.create_superuser("r08-point-curator")
    reference = publication_material()["cnemc.fixture"][0]
    base = dict(
        namespace="cnemc.fixture",
        collection_limits=dict(
            min_interval_seconds=0, max_concurrent=1, period_seconds=1, max_requests=1
        ),
        products=[
            dict(
                code=L,
                evidence="F contract",
                attribution="F only",
                source_reference={key: reference[key] for key in ("dataset", "version")},
            )
        ],
    )
    p = Product.objects.get(pk=install(owner.pk, base)["products"][L])
    row = dict(
        product=L,
        code=BEIJING,
        name="北京市",
        geography="beijing",
        evidence="F source identity",
        **{"from": MAP_START.isoformat(), "until": (MAP_START + timedelta(hours=36)).isoformat()},
    )
    install(owner.pk, base | {"cities": [row]})
    ident = CityIdentifier.objects.get(source=p.source, code=BEIJING)
    assert ident.map_place_id == ""
    return owner, p, base, row, ident


def bind(owner, base, row, **overrides):
    return install(owner.pk, base | {"cities": [row | {"map_place_id": PLACE} | overrides]})


def test_registration_checks_fixed_source_and_coordinate_epoch(existing):
    owner, p, base, row, ident = existing
    invalid = base["products"][0] | {"source_reference": {"dataset": "F", "version": "unreviewed"}}
    with pytest.raises(Denied, match="source_scope_unverified"):
        bind(owner, base | {"products": [invalid]}, row)
    ident.refresh_from_db()
    assert ident.map_place_id == ""

    with pytest.raises(Denied, match="catalog_period_conflict"):
        bind(owner, base, row, until=(MAP_START + timedelta(hours=35)).isoformat())
    with pytest.raises(Denied, match="catalog_conflict"):
        bind(owner, base, row, evidence="different evidence")
    for _ in range(2):
        bind(owner, base, row)
    install(owner.pk, base | {"cities": [row]})
    ident.refresh_from_db()
    assert CityIdentifier.objects.filter(source=p.source).count() == 1
    assert ident.map_place_id == PLACE and ident.city.name == row["name"]
    assert grant_count() == 0


def test_failed_coordinate_rebind_preserves_observations_and_identity(existing):
    owner, p, base, row, ident = existing
    bind(owner, base, row)
    (run,) = put(owner, p, "retained city provenance", sample(p, BEIJING, 52, at=MAP_START))
    observation = CityObservation.objects.get(product=p)
    revision = CityRevision.objects.get(key=observation)
    period = ident.active_period

    with pytest.raises(Denied, match="invalid_map_identity"):
        bind(owner, base, row, map_place_id="1159151605")
    ident.refresh_from_db()
    assert ident.map_place_id == PLACE and ident.active_period == period
    assert ident.evidence == row["evidence"] and ident.city_id == observation.city_id
    revision.refresh_from_db()
    assert revision.is_current and revision.value == 52
    assert revision.receipt_set.get().batch_id == run.batch_id

    bind(owner, base, row)
    ident.refresh_from_db()
    assert ident.map_place_id == PLACE and ident.active_period == period
