"""Published L projections on disposable PostgreSQL using authored observations."""

from datetime import UTC, datetime, timedelta

import pytest
from collection.admission import cell_key
from collection.models import Run, WorkWindow
from collection.registration import catalog
from django.db import transaction
from legacy_receipts import grant_count
from observations import s04_national
from observations.models import Batch, CityIdentifier, SourceReference
from observations.normalization import STANDARD_2012, STANDARD_2026, UNKNOWN_STANDARD
from observations.policy import Denied
from s02_support import START
from s07_contract import validate_schema
from test_s04_national import HOUR, URL, formal_product, http_client, put, sample
from v4_collection_f import collection_product

pytestmark = pytest.mark.django_db(transaction=True)
HOURLY = URL + "hourly/"
BEIJING, SHANGHAI = "110000", "310000"
MAP_START = datetime(2026, 12, 4, tzinfo=UTC)


@pytest.fixture
def dataset(django_user_model):
    owner = django_user_model.objects.create_superuser("r08-curator")
    client = http_client(django_user_model.objects.create_user("r08-reader"))
    product = collection_product("L", connector=True)
    source = product.source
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
    catalog(
        source,
        {product.code: product},
        [{key: value for key, value in row.items() if key != "map_place_id"} for row in entries],
        [],
    )
    # Exercise the historical identifiers backed by the legacy Natural Earth catalogue.
    for row in entries:
        CityIdentifier.objects.filter(source=source, code=row["code"]).update(
            map_place_id=row["map_place_id"]
        )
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
        catalog(p.source, {p.code: p}, entries, [])
    current = [
        row | {"from": MAP_START.isoformat(), "until": (MAP_START + 36 * HOUR).isoformat()}
        for row in entries
    ]
    with pytest.raises(Denied, match="invalid_map_identity"):
        catalog(
            p.source, {p.code: p}, [current[0] | {"map_place_id": current[1]["map_place_id"]}], []
        )
    with pytest.raises(Denied, match="invalid_map_identity"):
        catalog(p.source, {p.code: p}, [current[0] | {"name": "上海市"}], [])
    catalog(p.source, {p.code: p}, current, [])
    catalog(p.source, {p.code: p}, current, [])
    ident = CityIdentifier.objects.get(
        source=p.source, code=BEIJING, active_period__contains=MAP_START
    )
    assert ident.map_place_id == entries[0]["map_place_id"] and ident.map_valid_from == MAP_START


def test_map_matches_snapshot_not_page_and_supports_frozen_request(dataset):
    owner, client, p, _ = dataset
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
    assert all(
        point["series"][0]["rights_attributions"] == [p.source_reference.credit]
        for point in (first_point, second_point)
    )
    assert first["map"]["coverage"] == {"observed": 2, "mapped": 2, "unlocated": 0, "truncated": 0}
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
    assert short["coverage"] == {"observed": 2, "mapped": 2, "unlocated": 0, "truncated": 1}
    only = data(client, URL, p, **opts, q="上海")["map"]
    assert only["items"] == [second_point] and not only["has_more"]
    changed = data(client, URL, p, **(opts | {"at": at.isoformat()}))["map"]
    assert [r["city"] for r in changed["items"]] == [second_point["city"]]
    assert changed["items"][0]["series"][0]["grade"] is None
    assert changed["snapshot_version"] != first["map"]["snapshot_version"]
    CityIdentifier.objects.filter(source=p.source, code=SHANGHAI).update(map_place_id="")
    hidden = data(client, URL, p, **opts)
    assert hidden["map"]["coverage"] == {"observed": 2, "mapped": 1, "unlocated": 1, "truncated": 0}
    assert [point["city"] for point in hidden["map"]["items"]] == [first_point["city"]]
    assert data(client, URL, p, 409, **opts, cursor=first["page"]["next_cursor"]) == {
        "code": "page_changed"
    }
    assert grant_count() == 0


def test_same_hour_review_does_not_extend_a01_publication(dataset):
    owner, client, p, _ = dataset
    cities = dict(CityIdentifier.objects.filter(source=p.source).values_list("code", "city_id"))
    (original,) = put(owner, p, "first publication", sample(p, BEIJING, 151))
    (review,) = put(
        owner,
        p,
        "same hour review",
        sample(p, SHANGHAI, 16),
        sample(p, BEIJING, 2, indicator="PM2.5Level"),
    )
    Run.objects.filter(pk=review.pk).update(reason="review", predecessor=original)
    assert review.window_id == original.window_id and review.batch_id != original.batch_id
    expected = {
        cell_key(city, START, "AQI"): [code, START.isoformat(), "AQI"]
        for code, city in cities.items()
    }
    WorkWindow.objects.filter(pk=original.window_id).update(
        expected=expected, roster_basis="F independent roster"
    )
    opts = dict(at=START.isoformat(), standard_series=STANDARD_2012, page_size="1")
    overview = data(client, URL, p, **opts)
    assert overview["summary"]["covered_city_count"] == 1
    [a] = overview["results"]
    assert a["city"] == cities[BEIJING] and a["levels"] == []
    assert (overview["summary"]["expected"], overview["summary"]["completeness"]) == (2, "partial")
    assert overview["page"]["next_cursor"] is None
    home = data(client, URL, p, **opts, home="1", map_version="points-v1", map_limit="2")
    [point] = home["map"]["items"]
    assert (
        point["city"] == a["city"] and point["series"][0]["revision"] == a["series"][0]["revision"]
    )
    assert home["map"]["coverage"] == {"observed": 1, "mapped": 1, "unlocated": 0, "truncated": 0}
    assert data(client, URL, p, **opts, q="上海")["results"] == []
    [slot] = data(
        client,
        HOURLY,
        p,
        start=START.isoformat(),
        end=(START + HOUR).isoformat(),
        standard_series=STANDARD_2012,
    )["points"]
    assert (slot["good"], slot["comparable"], slot["ratio"]) == (0, 1, 0)
    assert (slot["expected"], slot["coverage"]) == (2, "partial")
    assert slot["rights_attributions"] == [p.source_reference.credit]


def test_a01_cursor_retains_publication_and_revalidation(dataset):
    owner, client, p, _ = dataset
    (original,) = put(owner, p, "first", sample(p, BEIJING, 51), sample(p, SHANGHAI, 61))
    opts = dict(standard_series=STANDARD_2012, page_size="1")
    home_opts = opts | dict(home="1", map_version="points-v1", map_limit="2")
    home = data(client, URL, p, **home_opts)
    classic = data(client, URL, p, **opts)
    (review,) = put(
        owner,
        p,
        "reread",
        sample(p, SHANGHAI, 61),
        sample(p, SHANGHAI, 2, indicator="PM2.5Level"),
    )
    Run.objects.filter(pk=review.pk).update(reason="review", predecessor=original)
    next_page = data(client, URL, p, **home_opts, cursor=home["page"]["next_cursor"])
    assert next_page["map"] == home["map"]
    assert next_page["results"][0]["levels"] == []

    put(owner, p, "unordered conflict", sample(p, BEIJING, 151))
    updated = data(client, URL, p, **home_opts)
    assert updated["map"]["items"] == home["map"]["items"][1:]
    assert data(client, URL, p, 409, **home_opts, cursor=home["page"]["next_cursor"]) == {
        "code": "page_changed"
    }
    [slot] = data(
        client,
        HOURLY,
        p,
        start=START.isoformat(),
        end=(START + HOUR).isoformat(),
        standard_series=STANDARD_2012,
    )["points"]
    assert (slot["good"], slot["comparable"], slot["ratio"]) == (1, 1, 1)

    Batch.objects.filter(pk=original.batch_id).update(redacted=True)
    assert data(client, URL, p, 409, **opts, cursor=classic["page"]["next_cursor"]) == {
        "code": "page_changed"
    }
    redacted = data(client, URL, p, **opts, at=START.isoformat())
    assert redacted["results"] == []


def test_a01_standard_filter_does_not_replace_the_publication(dataset):
    owner, client, p, _ = dataset
    newest = START + HOUR
    put(
        owner,
        p,
        "hourly publications",
        sample(p, BEIJING, 51),
        sample(p, BEIJING, 151, at=newest, standard=UNKNOWN_STANDARD),
    )
    put(owner, p, "another batch", sample(p, SHANGHAI, 16, at=newest))
    fixed = data(client, URL, p, at=newest.isoformat(), standard_series=STANDARD_2012)
    assert not fixed["results"]
    default = data(client, URL, p, standard_series=STANDARD_2012)
    assert default["snapshot_at"] == START.isoformat().replace("+00:00", "Z")
    prior, latest = data(
        client,
        HOURLY,
        p,
        start=START.isoformat(),
        end=(newest + HOUR).isoformat(),
        standard_series=STANDARD_2012,
    )["points"]
    assert prior["comparable"] == 1 and latest["state"] == "no_data"
    assert prior["rights_attributions"] == [p.source_reference.credit]
    assert latest["rights_attributions"] == []


def test_hourly_per_slot_source_roster_and_quality(dataset):
    owner, client, p, _ = dataset
    ids = dict(CityIdentifier.objects.filter(source=p.source).values_list("code", "city_id"))
    at = START + 15 * HOUR
    midnight = at + HOUR
    first, *_ = put(
        owner,
        p,
        "slots",
        sample(p, BEIJING, 0, at=at),
        sample(p, SHANGHAI, 180, at=at),
        sample(p, SHANGHAI, 10, at=at, standard=STANDARD_2026),
        sample(p, BEIJING, 125, at=midnight),
        sample(p, BEIJING, 99, at=midnight, standard=UNKNOWN_STANDARD),
        sample(p, BEIJING, "", at=midnight + HOUR),
    )
    put(owner, p, "outside source selection", sample(p, SHANGHAI, 80, at=midnight), withdrawn=True)
    expected = {cell_key(pk, at, "AQI"): [code, at.isoformat(), "AQI"] for code, pk in ids.items()}
    WorkWindow.objects.filter(pk=first.window_id).update(
        expected=expected, roster_basis="F independent roster"
    )
    opts = dict(
        start=at.isoformat(), end=(midnight + 3 * HOUR).isoformat(), standard_series=STANDARD_2012
    )
    rt = data(client, HOURLY, p, **opts)
    assert rt["synthetic"] and rt["method"] == "platform_authorized_comparable_cities"
    pts = rt["points"]
    assert [(i["good"], i["comparable"], i["ratio"], i["state"]) for i in pts] == [
        (1, 2, 0.5, "ok"),
        (0, 1, 0, "ok"),
        (0, 0, None, "no_comparable"),
        (0, 0, None, "no_data"),
    ]
    assert (pts[0]["expected"], pts[0]["coverage"]) == (2, "complete")
    assert (pts[1]["expected"], pts[1]["coverage"]) == (None, "unknown")
    assert [slot["rights_attributions"] for slot in pts] == [
        [p.source_reference.credit],
        [p.source_reference.credit],
        [p.source_reference.credit],  # An attributable missing observation is not an empty slot.
        [],
    ]
    for invalid in (
        {"standard_series": "unknown"},
        {"end": (at + 25 * HOUR).isoformat()},
        {"page_size": "1"},
    ):
        assert data(client, HOURLY, p, 400, **(opts | invalid)) == {"code": "invalid_request"}
    # An expired study is not an hourly publication. No count, roster or credit from F leaks.
    expired = data(client, HOURLY, formal_product(), **opts)["points"]
    assert len(expired) == 4 and all(
        (
            row["state"],
            row["good"],
            row["comparable"],
            row["ratio"],
            row["expected"],
            row["rights_attributions"],
        )
        == ("no_data", 0, 0, None, None, [])
        for row in expired
    )
    denied = client.get(HOURLY, {"product": p.pk, **opts})
    assert denied.status_code == 403 and denied.json() == {"code": "use_denied"}


def test_hourly_rechecks_session_after_snapshot(dataset, monkeypatch):
    from accounts.models import AccountState
    from django.contrib.sessions.models import Session

    owner, client, p, _ = dataset
    put(owner, p, "F session check", sample(p, BEIJING, 51))
    reader_pk = Session.objects.get(session_key=client.cookies["sessionid"].value).get_decoded()[
        "_auth_user_id"
    ]
    account = AccountState.objects.create(user_id=reader_pk)
    read = s04_national._read_hourly

    def read_then_expire(*args):
        result, snapshot = read(*args)
        assert result["points"][0]["comparable"] == 1
        transaction.on_commit(
            lambda: AccountState.objects.filter(pk=account.pk).update(session_generation=1)
        )
        return result, snapshot

    monkeypatch.setattr(s04_national, "_read_hourly", read_then_expire)
    options = dict(
        start=START.isoformat(), end=(START + HOUR).isoformat(), standard_series=STANDARD_2012
    )
    assert data(client, HOURLY, p, 403, **options) == {"code": "not_authenticated"}


def test_hourly_partial_roster_and_per_slot_attributions(dataset):
    owner, client, p, _ = dataset
    following = START + HOUR
    (run, _) = put(
        owner, p, "two slots", sample(p, BEIJING, 51), sample(p, BEIJING, 105, at=following)
    )
    put(owner, p, "redacted", sample(p, SHANGHAI, 180), withdrawn=True)
    ids = CityIdentifier.objects.filter(source=p.source).values_list("code", "city_id")
    WorkWindow.objects.filter(pk=run.window_id).update(
        expected={cell_key(pk, START, "AQI"): [code, START.isoformat(), "AQI"] for code, pk in ids},
        roster_basis="independent authored directory",
    )
    single = data(client, URL, p, home="1", at=START.isoformat(), standard_series=STANDARD_2012)
    assert (single["summary"]["expected"], single["summary"]["completeness"]) == (2, "partial")
    opts = dict(
        start=START.isoformat(),
        end=(following + 2 * HOUR).isoformat(),
        standard_series=STANDARD_2012,
    )
    first, second, empty = data(client, HOURLY, p, **opts)["points"]
    assert (first["comparable"], first["expected"], first["coverage"]) == (1, 2, "partial")
    assert (
        first["rights_attributions"] == second["rights_attributions"] == [p.source_reference.credit]
    )
    assert empty["state"] == "no_data" and empty["rights_attributions"] == []
    for row in (first, second):
        assert (
            0 <= row["good"] <= row["comparable"]
            and row["ratio"] == row["good"] / row["comparable"]
        )


def use_unverified_reference(product):
    product.source_reference = SourceReference.objects.create(
        source=product.source,
        dataset="unverified",
        version="F2",
        source_url="https://example.invalid/unverified",
        checked_on=product.source_reference.checked_on,
        credit="unverified replacement",
        scope="F negative",
        use_basis="none",
    )
    product.save(update_fields=["source_reference"])


def test_hourly_credits_remain_pinned_to_contributing_source_version(dataset):
    owner, client, p, _ = dataset
    put(owner, p, "pinned credit", sample(p, BEIJING, 51))
    original = p.source_reference
    use_unverified_reference(p)
    options = dict(
        start=START.isoformat(), end=(START + HOUR).isoformat(), standard_series=STANDARD_2012
    )
    [point] = data(client, HOURLY, p, **options)["points"]
    assert point["rights_attributions"] == [original.credit] and point["comparable"] == 1
    # Stopping acquisition by removing the current edition is not withdrawal of the old batch.
    p.source_reference = None
    p.save(update_fields=["source_reference"])
    assert data(client, HOURLY, p, **options)["points"] == [point]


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


def test_map_does_not_inherit_same_name_or_expired_identifier(dataset, monkeypatch):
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
    opts = dict(
        home="1", at=START.isoformat(), map_version="points-v1", map_limit="2", page_size="1"
    )
    old = data(client, URL, p, **opts)
    assert old["synthetic"] and len(old["map"]["items"]) == 2
    expired = data(client, URL, formal_product(), **opts)
    assert not expired["synthetic"] and expired["state"] == "no_data" and not expired["results"]
    assert expired["map"]["items"] == [] and expired["map"]["coverage"]["observed"] == 0
    denied = client.get(URL, {"product": p.pk, **opts})
    assert denied.status_code == 403 and denied.json() == {"code": "use_denied"}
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
    owner, client, p, entries = dataset
    unverified_city = entries[0] | {"code": "999999", "name": "F unverified city"}
    del unverified_city["map_place_id"]
    catalog(p.source, {p.code: p}, [unverified_city], [])
    put(
        owner,
        p,
        "mixed grades",
        sample(p, BEIJING, 51),
        sample(p, SHANGHAI, ""),
        sample(p, SHANGHAI, "", at=START + HOUR),
    )
    fixed_credit = p.source_reference.credit
    use_unverified_reference(p)
    put(owner, p, "unverified source", sample(p, "999999", 52))
    comparable, missing = data(
        client,
        HOURLY,
        p,
        start=START.isoformat(),
        end=(START + 2 * HOUR).isoformat(),
        standard_series=STANDARD_2012,
    )["points"]
    assert comparable["comparable"] == 1 and comparable["expected"] is None
    assert comparable["rights_attributions"] == [fixed_credit]
    assert missing["state"] == "no_comparable" and missing["rights_attributions"] == [fixed_credit]
