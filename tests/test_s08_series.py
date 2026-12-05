"""S08 research series discovery over real Session-authenticated HTTP."""

import csv
from datetime import UTC, timedelta
from decimal import Decimal
from io import StringIO

import pytest
from accounts.models import AccountState
from legacy_receipts import grant_count
from observations import import_uci, s08_series_selection
from observations.models import (
    Batch,
    Product,
    Receipt,
    SiteEpoch,
    Source,
    StationIdentifier,
    StationObservation,
    StationRevision,
)
from observations.uci_catalog import register_uci
from observations.uci_source import TZ
from psycopg.types.range import Range
from s05_http import loopback
from s05_support import START, candidate, city, ingest, product, site
from s07_contract import check_response, specification
from test_s05_selection import DETAIL, parent

pytestmark = pytest.mark.django_db(transaction=True)

URL = "/api/v1/catalog/series/"
DAY = timedelta(days=1)


def test_series_openapi_declares_discovery_responses():
    responses = specification()["paths"][URL]["get"]["responses"]
    assert set(responses) == {"200", "400", "403", "405", "406", "409", "500", "503"}


@pytest.fixture
def actors(django_user_model):
    operator = django_user_model.objects.create_superuser("s08-series-operator")
    operator.set_password("s05-test-only")
    operator.save(update_fields=["password"])
    reader = django_user_model.objects.create_user("s08-series-reader", password="s05-test-only")
    AccountState.objects.create(user=operator)
    AccountState.objects.create(user=reader)
    return operator, reader


def query(start=START, end=START + DAY, **extra):
    values = {
        "purpose": "analysis",
        "method": "statistics",
        "start": start.isoformat(),
        "end": end.isoformat(),
        "scope": "synthetic",
    }
    return values | extra


def test_series_requires_recognized_source_and_returns_bounded_options(actors):
    operator, reader = actors
    p = product("series-city", shape="C")
    target = city(p)
    ingest(operator, p, [candidate(p, at=START + timedelta(hours=2), indicator="CO")])

    with loopback(reader) as (web, _):
        response = web.get(URL, params=query(city=target.pk, product=p.pk))
    body = check_response(response, URL, 200)
    assert body["page"] == {"page_size": 25, "next_cursor": None}
    assert body["results"] == [
        {
            "source": p.source.namespace,
            "product": p.pk,
            "shape": "C",
            "city": target.pk,
            "indicator": "CO",
            "unit": "mg/m³",
            "report_kind": "hourly",
            "window_definition": "hourly_label_unspecified",
            "standard_series": "not_applicable",
            "source_timezone": "UTC",
            "permitted_from": START.isoformat(),
            "permitted_until": (START + DAY).isoformat(),
        }
    ]
    with loopback(reader) as (web, _):
        maximum_page = web.get(URL, params=query(city=target.pk, product=p.pk, page_size="50"))
    assert len(check_response(maximum_page, URL, 200)["results"]) == 1

    assert grant_count() == 0
    Product.objects.filter(pk=p.pk).update(source_reference=None)
    with loopback(reader) as (web, _):
        denied = web.get(URL, params=query(city=target.pk, product=p.pk))
    check_response(denied, URL, 403, code="use_denied")


def test_series_cursor_is_stable_under_unattributed_catalog_changes(actors):
    operator, reader = actors
    p = product("series-cursor", shape="C")
    first_city = city(p)
    ingest(
        operator,
        p,
        [
            candidate(p, "001", START + timedelta(hours=1), indicator="CO"),
            candidate(p, "001", START + timedelta(hours=2), indicator="NO2"),
        ],
    )
    with loopback(reader) as (web, _):
        first_page = web.get(
            URL,
            params=query(product=p.pk, page_size="1"),
        )
        cursor = check_response(first_page, URL, 200)["page"]["next_cursor"]
        assert cursor

        changed_method = web.get(
            URL,
            params=query(method="pearson", product=p.pk, page_size="1", cursor=cursor),
        )
        check_response(changed_method, URL, 400, code="invalid_cursor")
        changed_scope = web.get(
            URL,
            params=query(scope="formal", product=p.pk, page_size="1", cursor=cursor),
        )
        check_response(changed_scope, URL, 400, code="invalid_cursor")
        changed_size = web.get(
            URL,
            params=query(product=p.pk, page_size="2", cursor=cursor),
        )
        check_response(changed_size, URL, 400, code="invalid_cursor")

        city(p, "002", geography="F-other-city", name="Redacted")
        ingest(
            operator,
            p,
            [candidate(p, "002", START + timedelta(hours=3), indicator="O3")],
        )
        Batch.objects.filter(product=p).latest("pk").receipts.all().delete()
        next_page = web.get(
            URL,
            params=query(
                product=p.pk,
                page_size="1",
                cursor=cursor,
            ),
        )

    result = check_response(next_page, URL, 200)["results"]
    assert len(result) == 1
    assert result[0]["city"] == first_city.pk
    assert result[0]["indicator"] == "NO2"

    ingest(
        operator,
        p,
        [candidate(p, "001", START + timedelta(hours=3), indicator="PM2.5")],
    )
    with loopback(reader) as (web, _):
        changed_data = web.get(URL, params=query(product=p.pk, page_size="1", cursor=cursor))
    check_response(changed_data, URL, 409, code="page_changed")

    with loopback(operator) as (web, _):
        other_user = web.get(URL, params=query(product=p.pk, page_size="1", cursor=cursor))
    check_response(other_user, URL, 400, code="invalid_cursor")

    Product.objects.filter(pk=p.pk).update(source_reference=None)
    with loopback(reader) as (web, _):
        revoked = web.get(URL, params=query(product=p.pk, page_size="1", cursor=cursor))
    check_response(revoked, URL, 403, code="use_denied")


def test_series_prunes_impossible_key_shapes_but_requires_receipts(actors, monkeypatch):
    operator, reader = actors
    station_product = product("series-observed-shapes", shape="S")
    station = site(station_product)
    city_product = product("series-outside-bound", shape="C")
    city(city_product)
    ingest(operator, station_product, [candidate(station_product, indicator="CO")])
    ingest(operator, station_product, [candidate(station_product, indicator="NO2")])
    Batch.objects.filter(product=station_product).latest("pk").receipts.all().delete()
    ingest(
        operator,
        city_product,
        [candidate(city_product, at=START + DAY, indicator="O3")],
    )
    seen = []
    sql_page = s08_series_selection._sql_page

    def observe_page(ranges, *args):
        seen.extend((row["product"], row["indicator"], row["window_name"]) for row in ranges)
        return sql_page(ranges, *args)

    monkeypatch.setattr(s08_series_selection, "_sql_page", observe_page)
    with loopback(reader) as (web, _):
        body = check_response(web.get(URL, params=query(method="compare")), URL, 200)
    assert set(seen) == {
        (station_product.pk, "CO", "hourly_label_unspecified"),
        (station_product.pk, "NO2", "hourly_label_unspecified"),
    }
    assert [(row["site_epoch"], row["indicator"]) for row in body["results"]] == [
        (station.pk, "CO"),
    ]


def test_series_can_return_empty_for_an_unsupported_indicator(actors):
    _, reader = actors
    p = product("series-history", shape="H")
    target = site(p)
    with loopback(reader) as (web, _):
        absent = web.get(URL, params=query(product=p.pk, site_epoch=target.pk, indicator="AQI"))
        denied = web.get(URL, params=query(product=p.pk, site_epoch=target.pk + 1))
    assert check_response(absent, URL, 200) == {
        "results": [],
        "page": {"page_size": 25, "next_cursor": None},
    }
    check_response(denied, URL, 403, code="use_denied")


def test_series_discovers_contributing_station_city_and_binds_it_to_cursor(actors):
    operator, reader = actors
    p = product("series-history-city", shape="H")
    parent = city(p, name="Beijing")
    target = site(p, parent=parent)
    unobserved_city = city(p, "002", name="Beijing", geography="F-other-city")
    site(p, "002", parent=unobserved_city)
    ingest(
        operator,
        p,
        [candidate(p), candidate(p, indicator="NO2")],
    )

    with loopback(reader) as (web, _):
        found = check_response(web.get(URL, params=query(method="compare")), URL, 200)
        assert [
            (row["site_epoch"], row["station_city"], row["station_city_name"])
            for row in found["results"]
        ] == [
            (target.pk, parent.pk, "Beijing"),
            (target.pk, parent.pk, "Beijing"),
        ]
        assert all("city" not in row for row in found["results"])

        filters = query(method="compare", page_size="1")
        first = check_response(web.get(URL, params=filters), URL, 200)
        cursor = first["page"]["next_cursor"]
        assert cursor
        type(parent).objects.filter(pk=parent.pk).update(name="Beijing revised")
        check_response(
            web.get(URL, params=filters | {"cursor": cursor}), URL, 409, code="page_changed"
        )


def test_series_projections_only_show_full_anchored_series_and_station_cities(actors):
    operator, reader = actors
    partial = product("series-projection-partial", shape="S")
    pivot = START + DAY / 2
    first = site(partial, "001", end=pivot)
    second = site(partial, "002", parent=first.city, start=pivot)
    ingest(operator, partial, [candidate(partial), candidate(partial, "002", pivot)])

    complete = product("series-projection-complete", shape="S")
    anchored = site(complete, "001")
    early_code = StationIdentifier.objects.get(station=anchored.station)
    late_code = StationIdentifier.objects.create(
        source=complete.source,
        station=anchored.station,
        code="002",
        active_period=Range(pivot, START + DAY, "[)"),
        evidence=early_code.evidence,
    )
    StationIdentifier.objects.filter(pk=early_code.pk).update(
        active_period=Range(START, pivot, "[)")
    )
    ingest(
        operator,
        complete,
        [candidate(complete), candidate(complete, late_code.code, pivot + timedelta(hours=1))],
    )
    unproved = site(complete, "003")
    ingest(operator, complete, [candidate(complete, "003")])
    Batch.objects.filter(product=complete).latest("pk").receipts.all().delete()

    with loopback(reader) as (web, _):
        unfiltered = web.get(URL, params=query(product=partial.pk)).json()
        assert {row["site_epoch"] for row in unfiltered["results"]} == {first.pk, second.pk}

        products = web.get(URL, params=query(projection="products"))
        assert products.status_code == 200
        assert products.json() == {
            "projection": "products",
            "results": [
                {
                    "product": complete.pk,
                    "shape": "S",
                    "source": complete.source.namespace,
                    "source_timezone": "UTC",
                    "report_kind": "hourly",
                    "window_definition": "hourly_label_unspecified",
                }
            ],
            "page": {"page_size": 25, "next_cursor": None},
        }
        filters = query(projection="station_cities", product=complete.pk)
        cities = web.get(URL, params=filters)
        assert cities.status_code == 200
        assert cities.json() == {
            "projection": "station_cities",
            "results": [
                products.json()["results"][0]
                | {"station_city": anchored.city_id, "station_city_name": anchored.city.name}
            ],
            "page": {"page_size": 25, "next_cursor": None},
        }

        details = web.get(URL, params=query(product=complete.pk, station_city=anchored.city_id))
        assert details.status_code == 200
        (row,) = details.json()["results"]
        assert row["site_epoch"] == anchored.pk
        assert row["permitted_from"] == START.isoformat()
        assert row["permitted_until"] == (START + DAY).isoformat()
        assert "projection" not in details.json()

        hidden = web.get(URL, params=query(product=complete.pk, station_city=unproved.city_id))
        assert hidden.status_code == 200 and hidden.json()["results"] == []
        partial_city = web.get(URL, params=query(product=partial.pk, station_city=first.city_id))
        assert partial_city.status_code == 200 and partial_city.json()["results"] == []

        StationIdentifier.objects.filter(pk=late_code.pk).update(
            active_period=Range(pivot + timedelta(minutes=1), START + DAY, "[)")
        )
        still_anchored = web.get(URL, params=query(product=complete.pk))
        assert still_anchored.status_code == 200 and len(still_anchored.json()["results"]) == 2
        broken = web.get(URL, params=filters)
        assert broken.status_code == 200 and broken.json()["results"] == []


def test_series_projection_methods_cannot_promote_unknown_aqi(actors):
    operator, reader = actors
    unknown = product("series-projection-aqi-unknown", shape="C")
    city(unknown)
    known = product("series-projection-aqi-known", shape="C")
    city(known)
    ingest(operator, unknown, [candidate(unknown, indicator="AQI")])
    ingest(
        operator,
        known,
        [
            candidate(
                known,
                indicator="AQI",
                standard_series="HJ633-2012",
                standard_basis="source_stated",
                standard_evidence="F",
            )
        ],
    )
    with loopback(reader) as (web, _):
        for method, expected in (
            ("statistics", [unknown.pk, known.pk]),
            ("compare", [known.pk]),
            ("pearson", []),
        ):
            response = web.get(URL, params=query(projection="products", method=method))
            assert response.status_code == 200
            assert [row["product"] for row in response.json()["results"]] == expected


def test_series_rechecks_limited_receipt_after_sql_without_limiting_permanent_rows(
    actors, monkeypatch
):
    from collection.models import Job, Run, RunItem, WorkWindow
    from observations import national_source
    from observations.cnemc_sources import BEIJING_DEADLINE, BEIJING_TIMES, source_material
    from observations.models import (
        City,
        CityIdentifier,
        CityObservation,
        CityRevision,
        SourceReference,
    )
    from observations.policy import Denied

    operator, reader = actors
    start, later = BEIJING_TIMES
    hour = timedelta(hours=1)
    source = Source.objects.create(namespace="cnemc", publisher="CNEMC")
    p = Product.objects.create(
        source=source,
        family="C",
        shape="C",
        level="city",
        code="city-live-hour",
        contract_version="cnemc.hour.v1",
        source_timezone="Asia/Shanghai",
    )
    sample_material, permanent_material = source_material(p, "A03")
    limited = SourceReference.objects.create(source=source, **sample_material)
    permanent = SourceReference.objects.create(source=source, **permanent_material)
    p.source_reference = permanent
    p.save(update_fields=["source_reference"])
    entity = City.objects.create(source=source, name="北京市", geography="110000")
    CityIdentifier.objects.create(
        source=source,
        city=entity,
        code="110000",
        source_reference=permanent,
        active_period=Range(start, None, "[)"),
        evidence="isolated permanent directory",
    )
    job = Job.objects.create(product=p, city=entity, executor=operator, profile="cnemc-hour-v1")

    def observe(edition, at):
        batch = Batch.objects.create(product=p, source_reference=edition, profile=job.profile)
        window = WorkWindow.objects.create(
            product=p,
            profile=job.profile,
            scope_key=f"city:{entity.pk}",
            target_start=at,
            target_end=at + hour,
        )
        run = Run.objects.create(
            job=job,
            window=window,
            executor=operator,
            actor=operator,
            endpoint="A03",
            reason="scheduled",
            scheduled_for=at,
            source_reference=edition,
            batch=batch,
            status="finished",
            request_state="responded",
            reserved_at=at,
            fetched_at=at,
        )
        item = RunItem.objects.create(
            run=run,
            window=window,
            item_key=f"{entity.pk}/{at.isoformat()}/CO",
            object_code="110000",
            indicator="CO",
            observed_at=at,
            generation=1,
            owner=run.pk,
            accepted=True,
            status="accepted",
        )
        key = CityObservation.objects.create(
            product=p,
            city=entity,
            object_code="110000",
            indicator="CO",
            report_kind="hourly",
            window_definition="hourly_label_unspecified",
            standard_series="not_applicable",
            observed_at_utc=at,
            source_local_date=at.date(),
        )
        rev = CityRevision.objects.create(
            key=key,
            revision_no=1,
            is_current=True,
            actor=operator,
            value=1,
            unit="mg/m³",
            kind="initial",
            quality="valid",
        )
        Receipt.objects.create(
            batch=batch,
            city_revision=rev,
            collection_item=item,
            ordinal=1,
            rule_version=1,
            outcome="first",
        )

    observe(limited, start)
    observed_deadlines = []
    state = {"live": True, "stop_after_sql": False}
    original_sample_rows = national_source.supervised_sample_rows

    def sample_rows(rows, deadline):
        if deadline != BEIJING_DEADLINE:
            return original_sample_rows(rows, deadline)
        return rows if state["live"] else rows.none()

    def verify_sample(deadline):
        observed_deadlines.append(deadline)
        if not state["live"]:
            raise Denied("outside_source_sample")

    real_page = s08_series_selection._sql_page

    def page_then_stop(*args):
        result = real_page(*args)
        if state["stop_after_sql"]:
            state["live"] = False
        return result

    # Inject only the supervisor transition. Permanent identity selection and the
    # originating receipt/run/batch join still run on the real database.
    with loopback(reader) as (web, _):
        filters = query(start, later + hour, projection="products", scope="formal", product=p.pk)
        outside = web.get(URL, params=filters)
        assert outside.status_code == 200 and outside.json()["results"] == []

        monkeypatch.setattr(national_source, "supervised_sample_rows", sample_rows)
        monkeypatch.setattr(national_source, "check_sample_access", verify_sample)
        monkeypatch.setattr(s08_series_selection, "_sql_page", page_then_stop)
        supervised = web.get(URL, params=filters)
        assert supervised.status_code == 200 and supervised.json()["results"][0]["product"] == p.pk
        assert observed_deadlines == [BEIJING_DEADLINE]

        state["stop_after_sql"] = True
        denied = web.get(URL, params=filters)
        assert denied.status_code == 403 and denied.json() == {"code": "use_denied"}
        assert observed_deadlines == [BEIJING_DEADLINE, BEIJING_DEADLINE]

        observe(permanent, later)
        state["live"] = True
        unaffected = web.get(URL, params=filters)
        assert unaffected.status_code == 200 and unaffected.json() == supervised.json()
        assert observed_deadlines == [BEIJING_DEADLINE, BEIJING_DEADLINE]


def test_series_projection_cursor_binds_level_filter_and_session(actors):
    operator, reader = actors
    p = product("series-projection-pages", shape="H")
    a = site(p, "001")
    b = site(p, "002")
    ingest(operator, p, [candidate(p), candidate(p, "002")])
    other = product("series-projection-second-page", shape="C")
    city(other)
    ingest(operator, other, [candidate(other)])

    with loopback(reader) as (web, _):
        products = query(projection="products", page_size="1")
        one = web.get(URL, params=products)
        assert one.status_code == 200 and one.json()["results"][0]["product"] == p.pk
        product_cursor = one.json()["page"]["next_cursor"]
        assert product_cursor
        two = web.get(URL, params=products | {"cursor": product_cursor})
        assert two.status_code == 200 and two.json()["results"][0]["product"] == other.pk
        assert two.json()["page"]["next_cursor"] is None

        cities = query(projection="station_cities", product=p.pk, page_size="1")
        first = web.get(URL, params=cities)
        assert first.status_code == 200 and first.json()["results"][0]["station_city"] == a.city_id
        cursor = first.json()["page"]["next_cursor"]
        assert cursor
        for filters in (
            cities | {"indicator": "NO2"},
            products,
            query(product=p.pk, page_size="1"),
        ):
            invalid = web.get(URL, params=filters | {"cursor": cursor})
            assert invalid.status_code == 400 and invalid.json() == {"code": "invalid_cursor"}
        second = web.get(URL, params=cities | {"cursor": cursor})
        assert (
            second.status_code == 200 and second.json()["results"][0]["station_city"] == b.city_id
        )

        type(b.city).objects.filter(pk=b.city_id).update(name="Revised city")
        changed = web.get(URL, params=cities | {"cursor": cursor})
        assert changed.status_code == 409 and changed.json() == {"code": "page_changed"}

    with loopback(reader) as (another_session, _):
        invalid = another_session.get(URL, params=cities | {"cursor": cursor})
        assert invalid.status_code == 400 and invalid.json() == {"code": "invalid_cursor"}


@pytest.mark.parametrize(
    "extra",
    [
        {"projection": "detail"},
        {"projection": ""},
        {"projection": "station_cities"},
        {"projection": "station_cities", "product": 1, "city": 1},
        {"station_city": 1},
        {"station_city": 1, "product": 1, "projection": "products"},
        {"station_city": 1, "product": 1, "projection": "station_cities"},
        {"station_city": 1, "product": 1, "city": 1},
        {"station_city": 0, "product": 1},
    ],
)
def test_series_rejects_invalid_projection_filter_combinations(actors, extra):
    _, reader = actors
    with loopback(reader) as (web, _):
        response = web.get(URL, params=query(**extra))
    assert response.status_code == 400 and response.json() == {"code": "invalid_request"}


def test_formal_uci_series_requires_unique_source_receipts_not_grants(actors):
    operator, reader = actors
    uci = register_uci(operator.pk)
    stations = {
        epoch.name: epoch
        for epoch in SiteEpoch.objects.filter(station__source=uci.source).select_related("city")
    }
    (first_start, first_end), (last_start, last_end) = (
        (start.replace(tzinfo=TZ), end.replace(tzinfo=TZ))
        for start, end in import_uci.SELECTED_WINDOWS
    )
    verified = Batch.objects.create(
        product=uci,
        profile=import_uci.PROFILE,
        identity=import_uci.SHA256,
        source_reference_id=uci.source_reference_id,
    )
    unknown = Batch.objects.create(product=uci, profile="unverified", identity="fixture")
    ordinal = iter(range(1, 10))

    def observe(station, indicator, at, *batches):
        key = StationObservation.objects.create(
            product=uci,
            site_epoch=stations[station],
            object_code=station,
            indicator=indicator,
            report_kind="hourly",
            window_definition="hourly_label_unspecified",
            standard_series="not_applicable",
            observed_at_utc=at,
            source_local_date=at.date(),
        )
        revision = StationRevision.objects.create(
            key=key,
            revision_no=1,
            value=12,
            unit="µg/m³",
            quality="valid",
            actor=operator,
            kind="initial",
            is_current=True,
        )
        for batch in batches:
            Receipt.objects.create(
                batch=batch,
                station_revision=revision,
                rule_version=1,
                ordinal=next(ordinal),
                outcome="first",
            )

    first_filters = query(first_start - DAY, first_end + DAY, scope="formal", method="compare")
    with loopback(reader) as (web, _):
        empty = check_response(web.get(URL, params=first_filters), URL, 200)
        assert empty["results"] == []
        assert grant_count() == 0

        observe("Aotizhongxin", "PM2.5", first_start, verified)
        observe("Changping", "PM2.5", first_end - timedelta(hours=1), verified)
        observe("Changping", "PM2.5", last_end - timedelta(hours=1), verified)
        observe("Aotizhongxin", "O3", first_end, verified)
        observe("Aotizhongxin", "NO2", first_start)
        observe("Aotizhongxin", "PM10", first_start, unknown)
        observe("Aotizhongxin", "SO2", first_start, verified, unknown)

        first = check_response(web.get(URL, params=first_filters), URL, 200)
        assert {row["site_epoch"] for row in first["results"]} == {
            station.pk for station in stations.values()
        }
        assert len(first["results"]) == 2
        assert {row["indicator"] for row in first["results"]} == {"PM2.5"}
        for row in first["results"]:
            assert row["product"] == uci.pk
            assert row["station_city"] == stations["Changping"].city_id
            assert row["station_city_name"] == "Beijing"
            assert row["permitted_from"] == first_start.astimezone(UTC).isoformat()
            assert row["permitted_until"] == first_end.astimezone(UTC).isoformat()

        summary = {"projection": "station_cities", "product": uci.pk}
        outside = web.get(URL, params=first_filters | summary)
        assert outside.status_code == 200 and outside.json()["results"] == []
        inside = web.get(
            URL, params=query(first_start, first_end, scope="formal", method="compare", **summary)
        )
        assert inside.status_code == 200
        (station_city,) = inside.json()["results"]
        assert station_city["station_city"] == stations["Changping"].city_id

        paged = first_filters | {"page_size": "1"}
        one = check_response(web.get(URL, params=paged), URL, 200)
        assert one["results"] == first["results"][:1]
        cursor = one["page"]["next_cursor"]
        assert cursor

        synthetic = product("uci-isolation-synthetic", shape="H")
        site(synthetic)
        ingest(operator, synthetic, [candidate(synthetic)])
        assert grant_count() == 0
        two = check_response(web.get(URL, params=paged | {"cursor": cursor}), URL, 200)
        assert two["results"] == first["results"][1:]
        assert two["page"]["next_cursor"] is None

        last = check_response(
            web.get(URL, params=query(last_start - DAY, last_end + DAY, scope="formal")), URL, 200
        )
        assert len(last["results"]) == 1
        assert last["results"][0]["site_epoch"] == stations["Changping"].pk
        assert last["results"][0]["permitted_from"] == last_start.astimezone(UTC).isoformat()
        assert last["results"][0]["permitted_until"] == last_end.astimezone(UTC).isoformat()


def test_formal_uci_csv_uses_the_contributing_batch_and_private_scope(actors):
    operator, reader = actors
    uci = register_uci(operator.pk)
    epoch = SiteEpoch.objects.get(station__source=uci.source, name="Aotizhongxin")
    at = import_uci.SELECTED_WINDOWS[0][0].replace(tzinfo=TZ)
    key = StationObservation.objects.create(
        product=uci,
        site_epoch=epoch,
        object_code=epoch.name,
        indicator="PM2.5",
        report_kind="hourly",
        window_definition="hourly_label_unspecified",
        standard_series="not_applicable",
        observed_at_utc=at,
        source_local_date=at.date(),
    )
    revision = StationRevision.objects.create(
        key=key,
        revision_no=1,
        value=12,
        unit="µg/m³",
        quality="valid",
        actor=operator,
        kind="initial",
        is_current=True,
    )
    batch = Batch.objects.create(
        product=uci,
        profile=import_uci.PROFILE,
        identity=import_uci.SHA256,
        source_reference_id=uci.source_reference_id,
    )
    Receipt.objects.create(
        batch=batch, station_revision=revision, rule_version=1, ordinal=1, outcome="first"
    )
    exports = "/api/v1/me/exports/"
    statistics = "/api/v1/analysis/statistics/"
    with loopback(reader) as (web, _):
        for kind, method, endpoint, expected_width in (
            ("detail", "detail", DETAIL, 24),
            ("aggregate", "statistics", statistics, 25),
        ):
            query_body = parent(uci, [epoch], method=method, hours=1, indicators=("PM2.5",))
            query_body["selection"].update(
                scope="formal", start=at.isoformat(), end=(at + timedelta(hours=1)).isoformat()
            )
            report = check_response(web.post(endpoint, json=query_body), endpoint, 200)
            group = query_body | {"input_version": report["input_version"]}
            prepared = web.post(exports, json={"kind": kind, "groups": [group]})
            assert prepared.status_code == 201, prepared.content
            path = exports + prepared.json()["id"] + "/download/"
            response = web.get(path + "?scope=formal")
            assert response.status_code == 200 and response.headers["content-type"] == (
                "text/csv; charset=utf-8"
            )
            header, row = csv.reader(StringIO(response.content.decode("utf-8"), newline=""))
            assert len(header) == len(row) == expected_width
            values = dict(zip(header, row, strict=True))
            assert values["data_scope"] == "formal"
            assert values["source"] == uci.source.namespace
            assert values["attribution"] == batch.source_reference.credit
            assert values["input_version"] == report["input_version"]
            assert Decimal(values["value" if kind == "detail" else "mean"]) == 12
            denied = web.get(path + "?scope=synthetic")
            assert denied.status_code == 404 and denied.json() == {"code": "not_found"}
            with loopback(operator) as (outsider, _):
                denied = outsider.get(path + "?scope=formal")
            assert denied.status_code == 404 and denied.json() == {"code": "not_found"}


def test_readable_loopback_product_cannot_prepare_csv(actors):
    _, reader = actors
    source = Source.objects.create(namespace="s03.fixture", publisher="S03 local fixture")
    fixture = product("C", shape="C", source=source)
    fixture.contract_version = "s03.f.v1"
    fixture.save(update_fields=["contract_version"])
    target = city(fixture)
    with loopback(reader) as (web, _):
        query_body = parent(fixture, [target])
        report = check_response(web.post(DETAIL, json=query_body), DETAIL, 200)
        assert report["state"] == "no_data"
        response = web.post(
            "/api/v1/me/exports/",
            json={
                "kind": "detail",
                "groups": [query_body | {"input_version": report["input_version"]}],
            },
        )
        assert response.status_code == 403 and response.json() == {"code": "use_denied"}


def test_series_rejects_invalid_use_shape_and_oversized_page(actors):
    _, reader = actors
    with loopback(reader) as (web, _):
        bad_method = web.get(URL, params=query(method="details"))
        oversized = web.get(URL, params=query(page_size="51"))
        duplicate = web.get(
            URL
            + "?"
            + "&".join([f"{key}={value}" for key, value in query().items()] + ["method=compare"])
        )
    assert bad_method.status_code == 400
    assert bad_method.json() == {"code": "invalid_request"}
    assert oversized.status_code == 400
    assert oversized.json() == {"code": "query_too_large"}
    assert duplicate.status_code == 400
    assert duplicate.json() == {"code": "invalid_request"}
