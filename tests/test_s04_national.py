"""S04 L snapshots and derived releases on an isolated PostgreSQL test database."""

import secrets
from collections import defaultdict
from dataclasses import replace
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from collection.admission import cell_key
from collection.models import WorkWindow
from django.conf import settings
from django.core.cache import cache
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from legacy_receipts import grant_count
from observations.models import Batch, City, CityIdentifier, CityRevision, Product
from observations.normalization import STANDARD_2012, STANDARD_2026, UNKNOWN_STANDARD
from observations.s04_national import HOURLY, _hour_rows, _rankable, _selection
from observations.selection import TICK, ReadContext
from psycopg.types.range import TimestamptzRange
from s02_support import START, ingest_fixture, observe_db
from s05_support import candidate
from test_s04_accounts import login
from test_s04_accounts import loopback as loopback
from v4_collection_f import collect, collection_product, collection_window

pytestmark = pytest.mark.django_db(transaction=True)
URL = "/api/v1/overview/national/"
HOUR = timedelta(hours=1)


def city(product, code, name=None, geography=None):
    row = City.objects.create(
        source=product.source, name=name or f"Test {code}", geography=geography or str(code)
    )
    CityIdentifier.objects.create(
        source=product.source,
        city=row,
        code=code,
        active_period=TimestamptzRange(START, START + 12 * timedelta(days=1)),
        evidence="S04 F roster",
    )
    return row


def sample(product, code, value, at=START, standard=STANDARD_2012, token=1, indicator="AQI"):
    standard_kwargs = (
        {}
        if standard == UNKNOWN_STANDARD
        else dict(standard_series=standard, standard_basis="source_stated", standard_evidence="F")
    )
    return candidate(
        product,
        code=code,
        value=str(value),
        token=token,
        at=at,
        indicator=indicator,
        unit="1" if indicator == "AQI" else "grade",
        **standard_kwargs,
    )


def put(operator, product, label, *rows, withdrawn=False):
    if product.source.namespace not in {"s03.fixture", "cnemc.fixture"}:
        return ingest_fixture(operator.pk, product.pk, label, "f-national-v1", rows)
    grouped = defaultdict(list)
    for row in rows:
        reading = row.data
        at = reading.time.observed_at_utc
        ident = CityIdentifier.objects.get(
            source=product.source, code=reading.object_code, active_period__contains=at
        )
        grouped[at, ident.city_id if product.shape != "L" else None].append(
            (ident.city, replace(row, token=None, scheme=""))
        )
    runs = []
    for (at, city_id), contribution in grouped.items():
        place = contribution[0][0] if city_id else None
        scope = f"city:{city_id}" if city_id else "national"
        window = WorkWindow.objects.filter(
            product=product, scope_key=scope, target_start=at
        ).first()
        if window is None:
            job, window = collection_window(operator, product, place, at)
        else:
            job = window.runs.first().job
        run = collect(job, window, contribution, timezone.now())
        if withdrawn:
            Batch.objects.filter(pk=run.batch_id).update(redacted=True)
        runs.append(run)
    return runs


def http_client(user):
    # Log in through real request middleware, then use the database-backed session cookie.
    cache.clear()
    user.set_password("This-is-S04-Fixture-9N6")
    user.save(update_fields=["password"])
    client = Client(enforce_csrf_checks=True)
    csrf = client.get("/api/v1/auth/csrf/").json()["csrf_token"]
    assert (
        client.post(
            "/api/v1/auth/login/",
            {"username": user.username, "password": "This-is-S04-Fixture-9N6"},
            content_type="application/json",
            headers={"X-CSRFToken": csrf},
        ).status_code
        == 200
    )
    assert settings.SESSION_COOKIE_NAME in client.cookies
    return client


def call(client, product, status=200, **options):
    response = client.get(URL, {"product": product.pk, "scope": "synthetic", **options})
    data = response.json()
    assert response.status_code == status, data
    assert {"private", "no-store"} <= {
        part.strip() for part in response["Cache-Control"].split(",")
    }
    return data


def ranked(client, product, status=200, **options):
    return call(client, product, status, order="aqi_desc", standard_series=STANDARD_2012, **options)


def assert_counts(payload, covered, eligible, ranked_count):
    data = payload["summary"]
    assert data["covered_city_count"] == covered
    assert data["summary_eligible_city_count"] == eligible
    group = data["groups"][STANDARD_2012]
    assert group["ranked_city_count"] == ranked_count
    assert sum(group["distribution"].values()) == ranked_count


@pytest.fixture
def national(django_user_model):
    operator = django_user_model.objects.create_superuser("s04-national-operator")
    reader = django_user_model.objects.create_user("s04-national-reader")
    product = collection_product("L")
    return operator, reader, product


def test_overview_requires_visible_current_source_contribution(national):
    operator, reader, product = national
    city(product, "001")
    city(product, "002")
    put(operator, product, "attributable", sample(product, "001", 90))
    put(operator, product, "unavailable batch", sample(product, "002", 40), withdrawn=True)
    client = http_client(reader)
    assert_counts(ranked(client, product), 1, 1, 1)
    formal = client.get(URL, {"product": product.pk})
    assert formal.status_code == 403 and formal.json() == {"code": "use_denied"}
    assert grant_count() == 0


def test_hourly_fixture_shares_follow_source_days_and_one_standard(national):
    from zoneinfo import ZoneInfo

    from observations.policy import Denied
    from observations.s04_national import fixture_hourly_shares

    operator, reader, product = national
    product.source_timezone = "Asia/Shanghai"
    product.save(update_fields=["source_timezone"])
    for code in ("001", "002"):
        city(product, code)
    at = (START + 15 * HOUR).astimezone(ZoneInfo(product.source_timezone))
    midnight = at + HOUR
    put(
        operator,
        product,
        "visible",
        sample(product, "001", 0, at=at),
        sample(product, "002", 150, at=at),
        sample(product, "002", 33, at=at, standard=STANDARD_2026),
        sample(product, "002", 9, at=at, standard=UNKNOWN_STANDARD),
        sample(product, "002", 180, at=midnight),
    )
    put(operator, product, "out of scope", sample(product, "001", 50, at=midnight), withdrawn=True)
    put(operator, product, "same content", sample(product, "001", 0, at=at))
    hours = fixture_hourly_shares(
        reader.pk, product.pk, at, midnight + 2 * HOUR, standard=STANDARD_2012
    )
    assert [r["at"] for r in hours] == [(at + i * HOUR).isoformat() for i in range(3)]
    assert [(r["good"], r["comparable"], r["ratio"]) for r in hours] == [
        (1, 2, 0.5),
        (0, 1, 0),
        (0, 0, None),
    ]
    with pytest.raises(Denied, match="invalid_request"):
        fixture_hourly_shares(reader.pk, product.pk, at, midnight, standard=UNKNOWN_STANDARD)
    formal = formal_product()
    with pytest.raises(Denied):
        fixture_hourly_shares(reader.pk, formal.pk, at, midnight, standard=STANDARD_2012)


def formal_product():
    from observations.models import Source, SourceReference
    from observations.national_source import publication_material

    source = Source.objects.create(namespace="cnemc")
    reference = SourceReference.objects.create(
        source=source, **publication_material()[source.namespace][0]
    )
    return Product.objects.create(
        source=source,
        source_reference=reference,
        family="L",
        shape="L",
        code="city-list-hour",
        level="city",
        contract_version="cnemc.hour.v1",
        source_timezone="Asia/Shanghai",
    )


def test_v08_anchor_then_filter_and_ties(national):
    operator, reader, product = national
    a = city(product, "001", "甲市", "east")
    b = city(product, "002", "乙市", "west")
    c = city(product, "003", "丙市", "west")
    d = city(product, "004", "丁市", "other")
    product_c = collection_product("C")
    put(
        operator,
        product,
        "national anchor",
        sample(product, "001", 90),
        sample(product, "002", 60),
        sample(product, "003", 60),
        sample(product, "002", 80, at=START + HOUR),
        sample(product, "001", 2, indicator="PM2.5Level"),
    )
    put(
        operator,
        product_c,
        "C only and C link",
        sample(product_c, "004", 100),
        sample(product_c, "001", 70),
    )
    client = http_client(reader)
    result = ranked(client, product, at=START.isoformat())
    assert_counts(result, 3, 3, 3)
    assert result["summary"]["expected"] is None and result["summary"]["completeness"] == "unknown"
    assert [(row["city"], row["series"][0]["rank"]) for row in result["results"]] == [
        (a.pk, 1),
        (b.pk, 2),
        (c.pk, 2),
    ]
    assert result["results"][0]["levels"][0]["unit"] == "grade"
    assert d.pk not in {row["city"] for row in result["results"]}
    [link] = result["results"][0]["links"]["city"]
    assert link["product"] == product_c.pk
    assert parse_qs(urlsplit(link["href"]).query) == {
        "product": [str(product_c.pk)],
        "scope": ["synthetic"],
        "at": [START.isoformat()],
    }
    latest = call(client, product)
    selected_stamp = latest["snapshot_at"]
    assert selected_stamp.startswith("2024-01-01T01:00:00")
    assert [r["city"] for r in latest["results"]] == [b.pk]
    for filters in [{"q": "甲"}, {"geography": "east"}]:
        automatic = call(client, product, **filters)
        assert (automatic["snapshot_at"], automatic["results"]) == (selected_stamp, [])
        fixed = ranked(client, product, at=START.isoformat(), **filters)
        assert_counts(fixed, 1, 1, 1)
        assert [row["city"] for row in fixed["results"]] == [a.pk]
    empty = ranked(client, product, at=(START + 2 * HOUR).isoformat())
    assert_counts(empty, 0, 0, 0)
    assert empty["results"] == [] and empty["state"] == "no_data"
    no_anchor = call(client, product, standard_series=STANDARD_2026)
    assert no_anchor["snapshot_at"] is None and no_anchor["results"] == []


def test_newest_visible_same_standard_ignores_unattributable_later_batch(national):
    operator, reader, product = national
    a, b = city(product, "001"), city(product, "002")
    day = START + timedelta(days=1)
    put(
        operator,
        product,
        "different standards",
        sample(product, "001", 90),
        sample(product, "002", 80, at=day),
        sample(product, "001", 70, at=day + HOUR, standard=STANDARD_2026),
    )
    put(
        operator,
        product,
        "later redacted",
        sample(product, "001", 190, at=day + 2 * HOUR),
        withdrawn=True,
    )
    client = http_client(reader)
    current = ranked(client, product)
    assert current["snapshot_at"].startswith("2024-01-02T00:00:00")
    assert [row["city"] for row in current["results"]] == [b.pk]
    assert_counts(current, 1, 1, 1)
    newest = call(client, product)
    assert newest["snapshot_at"].startswith("2024-01-02T01:00:00")
    assert [row["city"] for row in newest["results"]] == [a.pk]


def test_v08_national_domain_allows_empty_reads_without_city_identifiers(national, loopback):
    _, reader, product = national
    assert not CityIdentifier.objects.filter(source=product.source).exists()
    exact = {"at": START.isoformat()}
    ranking = {"order": "aqi_desc", "standard_series": STANDARD_2012}
    cache.clear()
    password = secrets.token_urlsafe(24)
    reader.set_password(password)
    reader.save(update_fields=["password"])
    with httpx.Client(base_url=loopback, trust_env=False) as web:
        query = {"product": product.pk, "scope": "synthetic"}
        assert web.get(URL, params=query).status_code == 403
        login(web, reader.username, password)

        def read(**options):
            response = web.get(URL, params=query | options)
            assert response.status_code == 200, response.text
            assert (
                "private" in response.headers["Cache-Control"]
                and "no-store" in response.headers["Cache-Control"]
            )
            return response.json()

        assert read()["snapshot_at"] is None
        assert read(as_of=START.isoformat())["snapshot_at"] is None
        for options in ({}, exact, exact | {"q": "甲市", "geography": "east"}):
            empty = read(**options, **ranking)
            assert empty["results"] == [] and empty["state"] == "no_data"
            assert (
                empty["snapshot_at"] == options.get("at", "").replace("+00:00", "Z") or not options
            )
            assert_counts(empty, 0, 0, 0)
        assert web.get(URL, params={"product": product.pk}).status_code == 403


def test_roster_requires_independent_evidence_and_matching_source_cells(national):
    operator, reader, product = national
    a, b = city(product, "001"), city(product, "002")
    (run,) = put(operator, product, "one city", sample(product, "001", 90))
    expected = {
        cell_key(row.pk, START, "AQI"): [code, START.isoformat(), "AQI"]
        for row, code in ((a, "001"), (b, "002"))
    }
    client = http_client(reader)
    assert ranked(client, product)["summary"]["expected"] is None
    WorkWindow.objects.filter(pk=run.window_id).update(
        expected=expected, roster_basis="F independently recorded roster"
    )
    result = ranked(client, product)["summary"]
    assert (result["expected"], result["completeness"]) == (2, "partial")
    expected[cell_key(b.pk, START, "AQI")][0] = "other"
    WorkWindow.objects.filter(pk=run.window_id).update(expected=expected)
    assert ranked(client, product)["summary"]["expected"] is None


def test_v09_hidden_rows_do_not_change_anchors_aggregates_or_next_page(national):
    op, reader, product = national
    a, hidden, c = [city(product, f"{i:03}") for i in range(1, 4)]
    put(op, product, "visible", sample(product, "001", 90), sample(product, "003", 60))
    client = http_client(reader)
    first = ranked(client, product, page_size=1)
    assert [row["city"] for row in first["results"]] == [a.pk]
    cursor = first["page"]["next_cursor"]
    put(
        op,
        product,
        "unattributable",
        sample(product, "002", 181),
        sample(product, "002", 220, at=START + HOUR),
        withdrawn=True,
    )
    newest = ranked(client, product, page_size=1)
    assert (newest["snapshot_at"], newest["summary"]) == (first["snapshot_at"], first["summary"])
    next_page = ranked(client, product, page_size=1, cursor=cursor)
    assert [row["city"] for row in next_page["results"]] == [c.pk]
    assert next_page["page"]["next_cursor"] is None
    assert hidden.pk not in {row["city"] for row in next_page["results"]}


def test_v10_partial_summary_excludes_unknown_standard_from_rank(national):
    operator, reader, product = national
    a, b, c = [city(product, f"{i:03}") for i in range(1, 4)]
    put(
        operator,
        product,
        "mixed standards",
        sample(product, "001", 90),
        sample(product, "002", 120, standard=UNKNOWN_STANDARD),
    )
    put(operator, product, "ineligible source", sample(product, "003", 180), withdrawn=True)
    client = http_client(reader)
    all_cities = call(client, product)
    assert [r["city"] for r in all_cities["results"]] == [a.pk, b.pk]
    assert all_cities["results"][1]["series"][0]["grade"] is None
    assert_counts(all_cities, 2, 2, 1)
    assert [r["city"] for r in ranked(client, product)["results"]] == [a.pk]
    assert c.pk not in {row["city"] for row in all_cities["results"]}


def test_filtered_summary_uses_only_attributable_rows_in_matching_directory(national):
    operator, reader, product = national
    eligible = city(product, "001", "Eligible", "east")
    city(product, "002", "Unattributed", "west")
    city(product, "003", "No observation", "north")
    put(operator, product, "eligible", sample(product, "001", 90))
    put(operator, product, "redacted", sample(product, "002", 80), withdrawn=True)
    client = http_client(reader)
    assert_counts(call(client, product), 1, 1, 1)
    assert [row["city"] for row in ranked(client, product)["results"]] == [eligible.pk]
    for filters in ({"q": "Unattributed"}, {"geography": "west"}, {"geography": "north"}):
        empty = ranked(client, product, **filters)
        assert empty["snapshot_at"].startswith("2024-01-01T00:00:00")
        assert empty["results"] == [] and empty["state"] == "no_data"
        assert_counts(empty, 0, 0, 0)
    no_anchor = call(client, product, standard_series=STANDARD_2026, order="aqi_desc")
    assert no_anchor["snapshot_at"] is None and no_anchor["results"] == []


def sql_ranking(product):
    with observe_db() as pg, pg.cursor() as cursor:
        cursor.execute(
            """
            SELECT k.city_id, r.id, DENSE_RANK() OVER (ORDER BY r.value DESC)
            FROM observations_cityobservation k
            JOIN observations_cityrevision r ON r.key_id = k.id
            WHERE k.product_id = %s AND k.indicator = 'AQI' AND k.observed_at_utc = %s
              AND k.standard_series = %s AND k.window_definition = %s
              AND NOT k.disputed AND NOT k.retired AND r.is_current AND NOT r.candidate
              AND r.quality = 'valid' AND r.value IS NOT NULL
            ORDER BY r.value DESC, k.city_id ASC
            """,
            (product.pk, START, STANDARD_2012, HOURLY),
        )
        return cursor.fetchall()


def test_v11_rank_paging_comparison_and_revisions(national, django_user_model):
    operator, reader, product = national
    city(product, "001")
    city(product, "002")
    city(product, "003")
    put(
        operator,
        product,
        "A90 B80 C70",
        sample(product, "001", 90),
        sample(product, "002", 80),
        sample(product, "003", 70),
    )
    client = http_client(reader)

    def all_pages(size):
        data = []
        next_page = {}
        while True:
            result = ranked(client, product, page_size=size, **next_page)
            data.extend(
                (r["city"], r["series"][0]["revision"], r["series"][0]["rank"])
                for r in result["results"]
            )
            next_cursor = result["page"]["next_cursor"]
            if not next_cursor:
                return data
            next_page = {"cursor": next_cursor}

    for size in (1, 2, 100):
        assert all_pages(size) == sql_ranking(product)
    first = ranked(client, product, page_size=2)
    cursor = first["page"]["next_cursor"]
    newcomer = http_client(django_user_model.objects.create_user("s04-national-second-reader"))
    assert ranked(newcomer, product, 400, page_size=2, cursor=cursor) == {"code": "invalid_cursor"}
    assert ranked(client, product, 400, page_size=1, cursor=cursor) == {"code": "invalid_cursor"}
    assert ranked(client, product, 400, page_size=2, cursor=cursor + "bad") == {
        "code": "invalid_cursor"
    }
    put(operator, product, "C reread conflicts", sample(product, "003", 95, token=2))
    moved = ranked(client, product, page_size=2, cursor=cursor)
    assert moved["results"] == [] and moved["page"]["next_cursor"] is None
    assert all_pages(2) == sql_ranking(product)
    city(product, "004")
    put(operator, product, "initial fourth city", sample(product, "004", 60))
    first = ranked(client, product, page_size=1)
    put(operator, product, "displayed A changes", sample(product, "001", 60, token=2))
    assert ranked(client, product, 409, page_size=1, cursor=first["page"]["next_cursor"]) == {
        "code": "page_changed"
    }
    assert all_pages(2) == sql_ranking(product)


def test_v11_validation_and_constant_query_count_with_page_size(national):
    from django.db import transaction

    operator, reader, product = national
    codes = [f"{i:03}" for i in range(1, 36)]
    for code in codes:
        city(product, code)
    put(operator, product, "bounded list", *(sample(product, code, 70) for code in codes))
    client = http_client(reader)
    for query in (
        {"page_size": 0},
        {"at": "2024-01-01T00:00:00"},
        {"at": "2024-01-01T00:00:03Z"},
        {"standard_series": "not_applicable"},
        {"as_of": "2099-01-01T00:00:00Z"},
        {"window_definition": "rolling_8h_right_label"},
        {"order": "-source"},
        {"at": START.isoformat(), "as_of": START.isoformat()},
        {"at": [START.isoformat(), START.isoformat()]},
    ):
        assert call(client, product, 400, **query) == {"code": "invalid_request"}
    assert call(client, product, 400, page_size=101) == {"code": "query_too_large"}
    lengths = []
    for size in (1, 100):
        with CaptureQueriesContext(connection) as captured:
            response = ranked(client, product, page_size=size)
        lengths.append(len(captured))
        assert len(response["results"]) == min(size, len(codes))
    assert lengths[0] == lengths[1], lengths

    with transaction.atomic():
        _, selected, _ = _selection({"product": str(product.pk), "scope": "synthetic"})
        ctx = ReadContext(reader.pk, [product.pk], True)
        scope = ctx.scope(product, ("AQI",), start=START, end=START + TICK, summary=True)
        plan = (
            _rankable(_hour_rows(scope, selected))
            .order_by("-value", "key__city_id")
            .explain(analyze=True, buffers=True)
        )
    assert "observations_cityobservation" in plan and "Buffers:" in plan
    assert CityRevision.objects.filter(key__product=product, is_current=True).count() == len(codes)


def test_other_source_codes_do_not_supply_a_second_series_without_contribution(national):
    operator, reader, product = national
    main = city(product, "001", "目录名", "east")
    CityIdentifier.objects.create(
        source=product.source,
        city=main,
        code="002",
        active_period=TimestamptzRange(START, START + timedelta(days=2)),
        evidence="F second source code",
    )
    put(operator, product, "contributing code", sample(product, "001", 90))
    put(
        operator,
        product,
        "no second source",
        sample(product, "002", 110, standard=STANDARD_2026),
        withdrawn=True,
    )
    client = http_client(reader)
    for query in ({}, {"q": "目录名"}, {"geography": "east"}):
        [row] = call(client, product, **query)["results"]
        assert (
            row["city"] == main.pk
            and row["name"] == main.name
            and row["geography"] == main.geography
        )
        assert [series["standard_series"] for series in row["series"]] == [STANDARD_2012]


def test_v08_accepts_hour_labels_in_the_product_timezone(national):
    from zoneinfo import ZoneInfo

    operator, reader, product = national
    product.source_timezone = "Asia/Kolkata"
    product.save(update_fields=["source_timezone"])
    a = city(product, "001")
    b = city(product, "002")
    anchor = START + timedelta(minutes=30)
    local_label = anchor.astimezone(ZoneInfo(product.source_timezone)).isoformat()
    utc_label = anchor.isoformat()
    put(
        operator,
        product,
        "half hour offset",
        *(
            sample(product, code, 80, at=anchor, standard=UNKNOWN_STANDARD)
            for code in ("001", "002")
        ),
    )
    client = http_client(reader)
    first = call(client, product, at=local_label, page_size=1)
    assert [row["city"] for row in first["results"]] == [a.pk]
    next_page = call(
        client, product, at=utc_label, page_size=1, cursor=first["page"]["next_cursor"]
    )
    assert [row["city"] for row in next_page["results"]] == [b.pk]
    assert next_page["snapshot_at"] == first["snapshot_at"]
    assert call(client, product, 400, at=START.isoformat()) == {"code": "invalid_request"}
