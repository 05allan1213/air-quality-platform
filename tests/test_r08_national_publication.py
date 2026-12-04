"""Published L projections on disposable PostgreSQL using authored observations."""

from datetime import timedelta

import pytest
from collection.admission import cell_key
from collection.models import WorkWindow
from collection.registration import catalog
from django.db import transaction
from observations import s04_national
from observations.models import CityIdentifier, Source
from observations.normalization import STANDARD_2012, STANDARD_2026, UNKNOWN_STANDARD
from observations.policy import REQUIRED, Denied, revoke_grant
from s02_support import START, allow, create_product
from s07_contract import validate_schema
from test_s04_national import HOUR, URL, http_client, put, sample, summary_grants

pytestmark = pytest.mark.django_db(transaction=True)
HOURLY = URL + "hourly/"
FIELDS = sorted(REQUIRED | {"catalog", "coordinates", "collection_ledger"})
RELEASE = sorted(REQUIRED | {"overview_summary", "national_hourly_share"})
BEIJING, SHANGHAI = "110000", "310000"


@pytest.fixture
def dataset(django_user_model):
    owner = django_user_model.objects.create_superuser("r08-curator")
    client = http_client(django_user_model.objects.create_user("r08-reader"))
    source = Source.objects.create(namespace="cnemc.fixture", publisher="Authored F")
    product = create_product("city-list-hour", "L", source)
    for op in ("retain_normalized", "process_local", "display"):
        allow(owner, product, op, fields=FIELDS)
    base = {
        "product": product.code,
        "from": START.isoformat(),
        "until": (START + timedelta(hours=36)).isoformat(),
        "evidence": "F qualified catalog",
    }
    entries = [
        base | dict(code=code, name=name, geography=code, map_place_id=ne_id)
        for code, name, ne_id in (
            (BEIJING, "北京市", "1159151595"),
            (SHANGHAI, "上海市", "1159151605"),
        )
    ]
    catalog(source, {product.code: product}, entries, [])
    return owner, client, product, entries


def data(client, url, product, status=200, **values):
    args = {"scope": "synthetic", "product": product.pk} if product.synthetic else {}
    response = client.get(url, args | values)
    assert response.status_code == status, response.content[:1000]
    assert "no-store" in response["Cache-Control"]
    result = response.json()
    if status == 200:
        schema = "NationalResult" if url == URL else "NationalHourlyShares"
        validate_schema(result, {"$ref": "#/components/schemas/" + schema})
    return result


def test_point_registration_matches_code_name_and_source_epoch(dataset):
    _, _, p, entries = dataset
    with pytest.raises(Denied, match="invalid_map_identity"):
        catalog(
            p.source, {p.code: p}, [entries[0] | {"map_place_id": entries[1]["map_place_id"]}], []
        )
    with pytest.raises(Denied, match="invalid_map_identity"):
        catalog(p.source, {p.code: p}, [entries[0] | {"name": "上海市"}], [])
    ident = CityIdentifier.objects.get(source=p.source, code=BEIJING)
    ident.map_place_id = ""
    ident.save(update_fields=["map_place_id"])
    catalog(p.source, {p.code: p}, entries, [])
    catalog(p.source, {p.code: p}, entries, [])
    ident.refresh_from_db()
    assert ident.map_place_id == entries[0]["map_place_id"]


def test_map_matches_snapshot_not_page_and_supports_frozen_request(dataset):
    owner, client, p, _ = dataset
    allow(
        owner,
        p,
        "display",
        fields=["coordinates"],
        object_code=BEIJING,
        attribution="Beijing point terms",
    )
    at = START + HOUR
    put(
        owner,
        p,
        "first",
        sample(p, BEIJING, 16),
        sample(p, SHANGHAI, 80),
        sample(p, SHANGHAI, 0, at=at, standard=UNKNOWN_STANDARD),
    )
    options = dict(home="1", at=START.isoformat(), map_limit="2", page_size="1")
    legacy = data(client, URL, p, **options)
    assert legacy["map"] == {"state": "unavailable", "items": [], "has_more": False}
    opts = options | {"map_version": "points-v1"}
    first = data(client, URL, p, **opts)
    second = data(client, URL, p, **opts, cursor=first["page"]["next_cursor"])
    assert second["map"] == first["map"]
    first_point, second_point = first["map"]["items"]
    assert first_point["series"][0]["rights_attributions"] == ["Beijing point terms"]
    assert second_point["series"][0]["rights_attributions"] == []
    for index, (point, row) in enumerate(
        zip((first_point, second_point), first["results"] + second["results"], strict=True)
    ):
        assert (
            point["city"] == row["city"]
            and point["series"][0]["revision"] == row["series"][0]["revision"]
        )
        assert (point["longitude"], point["latitude"]) == (
            (116.394201, 39.90172),
            (121.434559, 31.218398),
        )[index]
    short = data(client, URL, p, **(opts | {"map_limit": "1"}))["map"]
    assert short["items"] == [first_point] and short["has_more"]
    only = data(client, URL, p, **opts, q="上海")["map"]
    assert only["items"] == [second_point] and not only["has_more"]
    changed = data(client, URL, p, **(opts | {"at": at.isoformat()}))["map"]
    assert [r["city"] for r in changed["items"]] == [second_point["city"]]
    assert changed["items"][0]["series"][0]["grade"] is None
    assert changed["snapshot_version"] != first["map"]["snapshot_version"]
    allow(owner, p, "display", effect="deny", object_code=SHANGHAI, fields=["coordinates"])
    assert data(client, URL, p, **opts)["map"]["items"] == [first_point]
    assert data(client, URL, p, 409, **opts, cursor=first["page"]["next_cursor"]) == {
        "code": "page_changed"
    }
    allow(owner, p, "display", effect="deny", object_code=BEIJING, fields=["catalog"])
    assert data(client, URL, p, **opts)["map"]["state"] == "unavailable"
    assert data(client, URL, p, 400, home="1", map_version="points-v1") == {
        "code": "invalid_request"
    }


@pytest.mark.parametrize("formal", [False, True])
def test_hourly_per_slot_scope_roster_and_quality(dataset, formal):
    owner, client, p, _ = dataset
    ids = dict(CityIdentifier.objects.filter(source=p.source).values_list("code", "city_id"))
    at = START + 23 * HOUR
    midnight = at + HOUR
    put(
        owner,
        p,
        "r08 slots",
        sample(p, BEIJING, 0, at=at),
        sample(p, SHANGHAI, 180, at=at),
        sample(p, SHANGHAI, 10, at=at, standard=STANDARD_2026),
        sample(p, SHANGHAI, 80, at=midnight),
        sample(p, BEIJING, 125, at=midnight),
        sample(p, BEIJING, 99, at=midnight, standard=UNKNOWN_STANDARD),
        sample(p, BEIJING, "", at=midnight + HOUR),
    )
    if formal:
        # I: the identical authored ledger exercises the formal default selector on disposable PG only.
        p.source.namespace = "cnemc"
        p.source.save(update_fields=["namespace"])
        p.synthetic = False
        p.family = "L"
        p.save(update_fields=["family", "synthetic"])
    opts = dict(
        start=at.isoformat(), end=(midnight + 3 * HOUR).isoformat(), standard_series=STANDARD_2012
    )
    for op in ("process_local", "display"):
        allow(owner, p, op, fields=["*"])
    summary_grants(owner, p)
    assert data(client, HOURLY, p, 403, **opts) == {"code": "use_denied"}
    for op in ("display", "process_local"):
        allow(owner, p, op, fields=RELEASE, data_until=midnight.date())
    rt = data(client, HOURLY, p, **opts)
    assert (
        rt["synthetic"] is (not formal) and rt["method"] == "platform_authorized_comparable_cities"
    )
    assert [(i["good"], i["comparable"]) for i in rt["points"]] == [
        (1, 2),
        (None, None),
        (None, None),
        (None, None),
    ]
    assert rt["points"][0]["coverage"] == "unknown" and rt["points"][1]["state"] == "restricted"
    for op in ("display", "process_local"):
        allow(owner, p, op, fields=RELEASE, data_from=midnight.date(), object_code=BEIJING)
    expected = {cell_key(id, at, "AQI"): [code, at.isoformat(), "AQI"] for code, id in ids.items()}
    WorkWindow.objects.create(
        product=p,
        scope_key="national",
        target_start=at,
        target_end=at + HOUR,
        expected=expected,
        roster_basis="F independent roster",
        profile="f-test",
    )
    pts = data(client, HOURLY, p, **opts)["points"]
    assert [(i["good"], i["comparable"], i["ratio"], i["state"]) for i in pts] == [
        (1, 2, 0.5, "ok"),
        (0, 1, 0, "ok"),
        (0, 0, None, "no_comparable"),
        (0, 0, None, "no_data"),
    ]
    assert (pts[0]["expected"], pts[0]["coverage"]) == (2, "complete")
    assert (pts[1]["expected"], pts[1]["coverage"]) == (None, "unknown")
    for invalid in (
        {"standard_series": "unknown"},
        {"end": (at + 25 * HOUR).isoformat()},
        {"page_size": "1"},
    ):
        assert data(client, HOURLY, p, 400, **(opts | invalid)) == {"code": "invalid_request"}


def test_hourly_rechecks_committed_withdrawal(dataset, monkeypatch):
    owner, client, p, _ = dataset
    allow(owner, p, "process_local", fields=RELEASE)
    display = allow(owner, p, "display", fields=RELEASE)
    read = s04_national._read_hourly

    def read_then_revoke(*args):
        result = read(*args)
        transaction.on_commit(lambda: revoke_grant(owner.pk, display.pk, "withdraw F hourly"))
        return result

    monkeypatch.setattr(s04_national, "_read_hourly", read_then_revoke)
    assert data(
        client,
        HOURLY,
        p,
        403,
        start=START.isoformat(),
        end=(START + HOUR).isoformat(),
        standard_series=STANDARD_2012,
    ) == {"code": "use_denied"}


def test_hourly_partial_roster_and_per_slot_attributions(dataset):
    owner, client, p, _ = dataset
    at = START + 23 * HOUR
    following = at + HOUR
    put(
        owner,
        p,
        "terms",
        sample(p, BEIJING, 51, at=at),
        sample(p, SHANGHAI, 180, at=at),
        sample(p, BEIJING, 105, at=following),
    )
    ids = CityIdentifier.objects.filter(source=p.source).values_list("code", "city_id")
    WorkWindow.objects.create(
        product=p,
        scope_key="national",
        target_start=at,
        target_end=following,
        expected={cell_key(id, at, "AQI"): [code, at.isoformat(), "AQI"] for code, id in ids},
        roster_basis="independent authored directory",
        profile="f-test",
    )
    summary_grants(owner, p)
    for op in ("display", "process_local"):
        allow(
            owner,
            p,
            op,
            fields=RELEASE,
            object_code=BEIJING,
            data_until=following.date(),
            attribution="first " + op,
        )
        allow(
            owner,
            p,
            op,
            fields=RELEASE,
            object_code=BEIJING,
            data_from=following.date(),
            attribution="second " + op,
        )
    # Display-only credit on the second city is outside the authorized calculation.
    allow(owner, p, "display", fields=RELEASE, object_code=SHANGHAI, attribution="hidden source")
    single = data(client, URL, p, home="1", at=at.isoformat(), standard_series=STANDARD_2012)
    assert (single["summary"]["expected"], single["summary"]["completeness"]) == (2, "complete")
    opts = dict(
        start=at.isoformat(), end=(following + 2 * HOUR).isoformat(), standard_series=STANDARD_2012
    )
    first, second, empty = data(client, HOURLY, p, **opts)["points"]
    assert (first["comparable"], first["expected"], first["coverage"]) == (1, None, "unknown")
    assert set(first["rights_attributions"]) == {"first process_local", "first display"}
    assert set(second["rights_attributions"]) == {"second process_local", "second display"}
    assert empty["state"] == "no_data" and empty["rights_attributions"] == []
    for row in (first, second):
        assert (
            0 <= row["good"] <= row["comparable"]
            and row["ratio"] == row["good"] / row["comparable"]
        )


def test_hourly_rechecks_derived_processing_credits(dataset, monkeypatch):
    owner, client, p, _ = dataset
    put(owner, p, "terms race", sample(p, BEIJING, 0))
    allow(owner, p, "process_local", fields=RELEASE, attribution="ongoing processing")
    retiring = allow(owner, p, "process_local", fields=RELEASE, attribution="expiring processing")
    allow(owner, p, "display", fields=RELEASE)
    read = s04_national._read_hourly

    def read_then_revoke(*args):
        result = read(*args)
        transaction.on_commit(
            lambda: revoke_grant(owner.pk, retiring.pk, "retired processing terms")
        )
        return result

    monkeypatch.setattr(s04_national, "_read_hourly", read_then_revoke)
    assert data(
        client,
        HOURLY,
        p,
        403,
        start=START.isoformat(),
        end=(START + HOUR).isoformat(),
        standard_series=STANDARD_2012,
    ) == {"code": "use_denied"}


def test_hourly_schema_rejects_impossible_slot_disclosures():
    from s07_contract import schema_errors

    schema = {"$ref": "#/components/schemas/NationalHourlyShares/properties/points/items"}
    slot = dict(
        at=START.isoformat(),
        state="ok",
        good=1,
        comparable=2,
        ratio=0.5,
        expected=None,
        coverage="unknown",
        rights_attributions=[],
    )
    assert not schema_errors(slot, schema)
    for changes in (
        dict(state="restricted"),
        dict(state="no_data"),
        dict(state="no_comparable"),
        dict(comparable=0),
        dict(coverage="complete"),
        dict(expected=3),
        dict(
            state="restricted",
            good=None,
            comparable=None,
            ratio=None,
            rights_attributions=["hidden"],
        ),
    ):
        assert schema_errors(slot | changes, schema), changes


def test_formal_map_does_not_inherit_same_name_or_expired_identifier(dataset, monkeypatch):
    from observations import national_places
    from psycopg.types.range import Range

    owner, client, p, entries = dataset
    boundary = START + 2 * HOUR
    previous = CityIdentifier.objects.get(source=p.source, code=BEIJING)
    previous.active_period = Range(START, boundary, "[)")
    previous.save(update_fields=["active_period"])
    # Authored, explicitly unbound identities. One shares the old source code, the
    # other shares the city name. Neither supplies evidence for the old geometry.
    replacement = {k: v for k, v in entries[0].items() if k != "map_place_id"}
    catalog(
        p.source,
        {p.code: p},
        [
            replacement | {"from": boundary.isoformat()},
            replacement | {"code": "999999", "geography": "other"},
        ],
        [],
    )
    for i, t in enumerate((START, boundary)):
        put(
            owner,
            p,
            f"identity-{i}",
            sample(p, BEIJING, 51, at=t),
            sample(p, "999999", 53, at=t),
            sample(p, SHANGHAI, 60, at=t),
        )
    # Exercise the default formal selector on authored data in the isolated DB.
    p.source.namespace = "cnemc"
    p.source.save(update_fields=["namespace"])
    p.synthetic = False
    p.family = "L"
    p.save(update_fields=["synthetic", "family"])
    opts = dict(
        home="1", at=START.isoformat(), map_version="points-v1", map_limit="2", page_size="1"
    )
    old = data(client, URL, p, **opts)
    assert old["synthetic"] is False and len(old["map"]["items"]) == 2
    assert {i["city"] for i in old["map"]["items"]} == {
        previous.city_id,
        CityIdentifier.objects.get(source=p.source, code=SHANGHAI).city_id,
    }
    after = data(client, URL, p, **(opts | {"at": boundary.isoformat()}))["map"]
    assert [i["place_id"] for i in after["items"]] == [entries[1]["map_place_id"]]
    monkeypatch.setattr(national_places, "GEOMETRY_VERSION", "authored-revised-geometry")
    assert data(client, URL, p, 409, **opts, cursor=old["page"]["next_cursor"]) == {
        "code": "page_changed"
    }


def test_credits_only_for_contributors_to_mixed_quality_slot(dataset):
    owner, client, p, _ = dataset
    put(
        owner,
        p,
        "mixed grades",
        sample(p, BEIJING, 51),
        sample(p, SHANGHAI, ""),
        sample(p, SHANGHAI, "", at=START + HOUR),
    )
    for code in (BEIJING, SHANGHAI):
        for op in ("process_local", "display"):
            allow(owner, p, op, object_code=code, fields=RELEASE, attribution=f"terms-{code}")
    comparable, missing = data(
        client,
        HOURLY,
        p,
        start=START.isoformat(),
        end=(START + 2 * HOUR).isoformat(),
        standard_series=STANDARD_2012,
    )["points"]
    assert comparable["comparable"] == 1 and comparable["expected"] is None
    assert comparable["rights_attributions"] == [f"terms-{BEIJING}"]
    assert missing["state"] == "no_comparable" and missing["rights_attributions"] == [
        f"terms-{SHANGHAI}"
    ]
