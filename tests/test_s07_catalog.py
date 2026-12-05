"""Session-authenticated directory, site evidence and collection status projections."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event
from urllib.parse import parse_qsl, urlsplit

import pytest
from collection.admission import cell_key, lock_job
from django.db import OperationalError, connection, transaction
from django.utils import timezone
from legacy_receipts import grant_count
from observations.models import Batch, City, Receipt, StationIdentifier
from observations.normalization import STANDARD_2012, STANDARD_2026
from s02_support import START, create_product, create_site
from s05_http import TRACE_HEADER, loopback
from s05_support import candidate
from s07_contract import Witness
from v4_collection_f import collect, collection_product, collection_run, collection_window

pytestmark = pytest.mark.django_db(transaction=True)
CATALOG = "/api/v1/catalog/objects/"
HOUR = timedelta(hours=1)
HOURLY = "hourly_label_unspecified"
OTHER_CELLS = {"mode": "include", "objects": {"other": ["CO", "O3"]}}


def test_catalog_discovers_only_attributable_references(django_user_model):
    op = django_user_model.objects.create_user("s07-catalog-op")
    user = django_user_model.objects.create_user("s07-catalog-user", password="s05-test-only")
    product = collection_product()
    visible = create_site(product)
    hidden = create_site(product, code="002", geography="B")
    hidden.name = "unpublished F name"
    hidden.save(update_fields=["name"])
    now = timezone.now()
    job, window = collection_window(op, product, visible.city, START)
    origin = collect(job, window, [(visible, candidate(product))], now)
    job, window = collection_window(op, product, hidden.city, START)
    hidden_run = collect(job, window, [(hidden, candidate(product, "002"))], now)
    # A revision whose only contributing batch is redacted must stay undiscoverable.
    Batch.objects.filter(pk=hidden_run.batch_id).update(redacted=True)
    with loopback(user) as (web, _):
        data = web.get(CATALOG, params={"scope": "synthetic", "page_size": 1}).json()
        assert data["page"]["next_cursor"] is None
        (one,) = data["results"]
        assert one["product"] == product.pk and one["site_epoch"] == visible.pk
        assert one["name"] == visible.name and one["synthetic"]
        assert one["source"] == "s03.fixture" and one["attribution"].startswith("S03")
        assert hidden.name not in str(data)
        for station, wanted in (
            (visible.station_id, [one]),
            (hidden.station_id, []),
            (hidden.station_id + 9999, []),
        ):
            narrowed = web.get(
                CATALOG, params={"scope": "synthetic", "favorite_station": station, "page_size": 1}
            )
            assert narrowed.status_code == 200 and narrowed.json()["results"] == wanted
        mixed = web.get(
            CATALOG,
            params={
                "scope": "synthetic",
                "favorite_station": visible.station_id,
                "favorite_city": visible.city_id,
            },
        )
        assert mixed.status_code == 400 and mixed.json()["code"] == "invalid_request"
        scoped = {"scope": "synthetic", "product": product.pk, "page_size": 1}
        for epochs, wanted in (
            (str(visible.pk), [one]),
            (f"{hidden.pk},{visible.pk}", [one]),
            (str(hidden.pk), []),
            (str(hidden.pk + 9999), []),
        ):
            page = web.get(CATALOG, params=scoped | {"site_epochs": epochs})
            assert page.status_code == 200 and page.json()["results"] == wanted
        for bad in (
            {"scope": "synthetic", "site_epochs": visible.pk},
            scoped | {"site_epochs": "1,2,3,4,5,6"},
            scoped | {"site_epochs": "1,1"},
            scoped | {"site_epochs": "0"},
            scoped | {"site_epochs": "1,", "favorite_station": visible.station_id},
        ):
            assert web.get(CATALOG, params=bad).status_code == 400
        assert web.get(CATALOG).json()["results"] == []
        assert web.get(one["link"]).json()["site_epoch"] == visible.pk
        assert web.get(one["history_link"]).json()["results"][0]["site_epoch"] == visible.pk
        # A second original from a batch without a run is ambiguous, even if a tagged origin exists.
        first = Receipt.objects.get(batch_id=origin.batch_id)
        outside = Batch.objects.create(product=product, profile="no-collection-origin")
        Receipt.objects.create(
            batch=outside,
            station_revision=first.station_revision,
            outcome="first",
            ordinal=1,
            rule_version=1,
        )
        assert (
            web.get(CATALOG, params={"scope": "synthetic", "product": product.pk}).json()
            == web.get(CATALOG, params={"scope": "synthetic", "product": product.pk + 9999}).json()
        )
    assert grant_count() == 0


def test_site_epoch_directory_cursor_is_bound_to_the_requested_set(django_user_model):
    user = django_user_model.objects.create_user("s09-epoch-reader", password="s05-test-only")
    product = collection_product()
    sites = [create_site(product, code=c) for c in ("001", "002", "003")]
    for code, site in zip(("001", "002", "003"), sites, strict=True):
        job, window = collection_window(user, product, site.city, START)
        collect(job, window, [(site, candidate(product, code))], timezone.now())
    first, second, unrelated = [site.pk for site in sites]
    with loopback(user) as (web, _):
        opts = {"scope": "synthetic", "product": product.pk, "page_size": 1}
        page = web.get(CATALOG, params=opts | {"site_epochs": f"{second},{first}"}).json()
        assert [row["site_epoch"] for row in page["results"]] == [first]
        cursor = page["page"]["next_cursor"]
        assert cursor
        continuation = opts | {"cursor": cursor}
        same = web.get(CATALOG, params=continuation | {"site_epochs": f"{first},{second}"}).json()
        assert [row["site_epoch"] for row in same["results"]] == [second]
        assert same["page"]["next_cursor"] is None
        assert web.get(CATALOG, params=continuation).status_code == 400
        changed = web.get(CATALOG, params=continuation | {"site_epochs": f"{first},{unrelated}"})
        assert changed.status_code == 400


def test_wide_catalog_scans_sparse_candidates_and_rechecks_anchor(django_user_model, monkeypatch):
    from observations import discovery

    user = django_user_model.objects.create_user("s09-wide-reader", password="s05-test-only")
    product = collection_product()
    inputs = (
        ("001", START, False),
        ("002", START, True),
        ("003", START + HOUR, False),
        ("004", START, False),
        ("005", START, False),
        ("006", START, True),
    )
    sites, runs = [], []
    for code, stamp, redacted in inputs:
        site = create_site(product, code=code)
        job, window = collection_window(user, product, site.city, stamp)
        run = collect(job, window, [(site, candidate(product, code, at=stamp))], timezone.now())
        if redacted:
            Batch.objects.filter(pk=run.batch_id).update(redacted=True)
        sites.append(site.pk)
        runs.append(run)

    # Use small logical chunks to put the visible continuation across a sparse boundary.
    monkeypatch.setattr(discovery, "CATALOG_CANDIDATE_CHUNK", 2)
    with loopback(user) as (web, _):
        opts = {
            "scope": "synthetic",
            "product": product.pk,
            "page_size": 1,
            "at": START.isoformat(),
        }
        seen = []
        cursor = None
        for expected in [sites[0], sites[3], sites[4]]:
            page = web.get(CATALOG, params=opts | ({"cursor": cursor} if cursor else {}))
            assert page.status_code == 200
            data = page.json()
            (row,) = data["results"]
            assert row["site_epoch"] == expected
            assert row["observed_at"].replace("Z", "+00:00") == START.isoformat()
            assert row["attribution"].startswith("S03")
            cursor = data["page"]["next_cursor"]
            seen.append(cursor)
        assert seen[0] and seen[1] and seen[0] != seen[1] and seen[2] is None

        Batch.objects.filter(pk=runs[0].batch_id).update(redacted=True)
        changed = web.get(CATALOG, params=opts | {"cursor": seen[0]})
        assert changed.status_code == 409 and changed.json() == {"code": "page_changed"}


def test_catalog_caps_sparse_preflight_and_falls_back_to_original_suffix(
    django_user_model, monkeypatch
):
    from observations import discovery

    user = django_user_model.objects.create_user("s09-sparse-reader", password="s05-test-only")
    product = collection_product()
    keys, _, _, _, _ = discovery.tables(product.level)
    for i in range(13):
        code = f"{i:03d}"
        site = create_site(product, code)
        job, window = collection_window(user, product, site.city, START)
        run = collect(job, window, [(site, candidate(product, code))], timezone.now())
        if i < 12:
            Batch.objects.filter(pk=run.batch_id).update(redacted=True)
    last_site, last_batch = site, run.batch_id
    assert keys.objects.filter(product=product).count() == 13

    sibling = collection_product("C")
    arrived, release = Event(), Event()
    visits = []
    visible = discovery._visible_candidates
    monkeypatch.setattr(discovery, "CATALOG_CANDIDATE_CHUNK", 3)

    def observe(ctx, product, at, lower, limit, ids, *hint):
        visits.append((lower, None if ids is None else len(ids)))
        if ids is None and not release.is_set():
            arrived.set()
            assert release.wait(5)
        return visible(ctx, product, at, lower, limit, ids, *hint)

    def old(ctx, product, at, lower, limit, entity_ids):
        return visible(ctx, product, at, lower, limit, entity_ids)

    def matches(web, records, opts, label):
        with monkeypatch.context() as scoped:
            scoped.setattr(discovery, "candidates", old)
            prior = web.get(CATALOG, params=opts, headers={TRACE_HEADER: label + "-old"})
        assert prior.status_code == 200 and prior.json()["page"]["next_cursor"] is None
        visits.clear()
        if not release.is_set():
            with ThreadPoolExecutor(max_workers=1) as pool:
                pending = pool.submit(web.get, CATALOG, params=opts, headers={TRACE_HEADER: label})
                try:
                    assert arrived.wait(5), (
                        "fallback did not happen within the fixed preflight limit"
                    )
                    same = {"scope": "synthetic", "page_size": "1", "product": str(sibling.pk)}
                    assert discovery.discover(user.pk, same)["results"] == []
                    with pytest.raises(OperationalError) as failure, transaction.atomic():
                        with connection.cursor() as cursor:
                            cursor.execute("SET LOCAL lock_timeout = '150ms'")
                        lock_job(job.pk)
                    assert failure.value.__cause__.sqlstate == "55P03"
                finally:
                    release.set()
                result = pending.result(timeout=5)
        else:
            result = web.get(CATALOG, params=opts, headers={TRACE_HEADER: label})
        assert result.status_code == 200 and result.json() == prior.json()
        assert [count for _, count in visits] == [3, 3, None]
        assert visits[0][0] == 0 < visits[1][0] < visits[2][0]
        assert len(records[label].queries) <= len(records[label + "-old"].queries) + 16
        assert len(records[label].sqlstates) == 0
        return result.json()["results"]

    monkeypatch.setattr(discovery, "_visible_candidates", observe)
    with loopback(user) as (web, records):
        opts = {
            "scope": "synthetic",
            "product": product.pk,
            "page_size": 1,
            "at": START.isoformat(),
        }
        (last,) = matches(web, records, opts, "last-visible")
        assert last["site_epoch"] == last_site.pk
        with transaction.atomic():
            # The writer can acquire the same dependency once the catalog transaction ends.
            assert lock_job(job.pk).pk == job.pk
        Batch.objects.filter(pk=last_batch).update(redacted=True)
        assert matches(web, records, opts, "all-withdrawn") == []


def test_query_product_view_is_the_first_readable_object_per_product(
    django_user_model, monkeypatch
):
    from observations import discovery
    from s05_support import city, ingest, product, site

    operator = django_user_model.objects.create_superuser("s09-query-products-op")
    user = django_user_model.objects.create_user(
        "s09-query-products-user", password="s05-test-only"
    )
    other = django_user_model.objects.create_user(
        "s09-query-products-peer", password="s05-test-only"
    )
    stations = collection_product()
    sites, runs = [], []
    for code in ("011", "012", "013"):
        location = create_site(stations, code=code)
        job, window = collection_window(user, stations, location.city, START)
        runs.append(collect(job, window, [(location, candidate(stations, code))], timezone.now()))
        sites.append(location)
    Batch.objects.filter(pk=runs[0].batch_id).update(redacted=True)
    for shape in ("C", "H", "L", "T"):
        item = product(f"query-products-{shape.lower()}", shape)
        (site if shape == "H" else city)(item)
        indicator = "AQI" if shape in ("L", "T") else "CO"
        ingest(operator, item, [candidate(item, at=START, indicator=indicator)])
    empty = product("query-products-empty", "S")
    site(empty)
    scope = {"scope": "synthetic", "at": START.isoformat()}
    opts = scope | {"view": "query_products", "page_size": 1}

    with loopback(user) as (web, _), loopback(other) as (peer, _):
        web.event_hooks["response"].append(Witness().inspect)
        default = web.get(CATALOG, params=scope).json()
        assert "view" not in default
        assert {row["shape"] for row in default["results"]} == {"L", "T", "C", "H", "S"}
        eligible = {}
        for row in default["results"]:
            if row["shape"] in {"C", "H", "S"}:
                eligible.setdefault(row["product"], row)
        expected = list(eligible.values())
        assert len(expected) == 3 and expected[0]["site_epoch"] == sites[1].pk
        assert len([row for row in default["results"] if row["product"] == stations.pk]) == 2
        assert empty.pk not in eligible
        old_cursor = web.get(CATALOG, params=scope | {"page_size": 1}).json()["page"]["next_cursor"]
        real_candidates = discovery.candidates
        queries = []

        def observe(ctx, product, at, lower, limit, entity_ids):
            queries.append((product.pk, lower, limit, entity_ids))
            return real_candidates(ctx, product, at, lower, limit, entity_ids)

        with monkeypatch.context() as patch:
            patch.setattr(discovery, "candidates", observe)
            head = web.get(CATALOG, params=opts).json()
        assert queries == [(row["product"], 0, 1, None) for row in expected[:2]]
        cursor = head["page"]["next_cursor"]
        assert cursor and head == {
            "view": "query_products",
            "results": expected[:1],
            "page": {"page_size": 1, "next_cursor": cursor},
        }
        token = cursor
        for row in expected[1:]:
            page = web.get(CATALOG, params=opts | {"cursor": token}).json()
            assert page["view"] == "query_products" and page["results"] == [row]
            token = page["page"]["next_cursor"]
        assert token is None
        for row in expected:
            read = web.get(row["history_link"])
            assert read.status_code == 200 and read.json()["results"]
            history = urlsplit(row["history_link"])
            query = dict(parse_qsl(history.query))
            query.pop("start")
            query.pop("end")
            latest = web.get(
                history.path, params=query | {"mode": "latest_valid", "as_of": scope["at"]}
            )
            assert latest.status_code == 200 and latest.json()["results"]
            field = "site_epoch" if "site_epoch" in row else "city"
            exact = {
                key: query[key]
                for key in (
                    "product",
                    "scope",
                    "report_kind",
                    "window_definition",
                    "standard_series",
                )
            } | {
                field: row[field],
                "indicator": row["indicator"],
                "observed_at": row["observed_at"],
            }
            current = web.get("/api/v1/observations/current/", params=exact)
            assert current.status_code == 200 and current.json()["count"] == 1

        for values in (
            opts | {"cursor": old_cursor},
            scope | {"cursor": cursor, "page_size": 1},
            opts | {"page_size": 2, "cursor": cursor},
            opts | {"at": (START + HOUR).isoformat(), "cursor": cursor},
            {"view": "query_products", "at": START.isoformat(), "page_size": 1, "cursor": cursor},
        ):
            denied = web.get(CATALOG, params=values)
            assert denied.status_code == 400 and denied.json() == {"code": "invalid_cursor"}
        foreign = peer.get(CATALOG, params=opts | {"cursor": cursor})
        assert foreign.status_code == 400 and foreign.json() == {"code": "invalid_cursor"}
        for selector in (
            "product",
            "site_epochs",
            "city",
            "observation_city",
            "favorite_city",
            "favorite_station",
        ):
            rejected = web.get(CATALOG, params=opts | {selector: "1"})
            assert rejected.status_code == 400 and rejected.json() == {"code": "invalid_request"}
        bad = web.get(CATALOG, params=opts | {"view": "unknown"})
        assert bad.status_code == 400 and bad.json() == {"code": "invalid_request"}
        duplicate = web.get(CATALOG, params=[*opts.items(), ("view", "query_products")])
        assert duplicate.status_code == 400 and duplicate.json() == {"code": "invalid_request"}

        Batch.objects.filter(pk=runs[1].batch_id).update(redacted=True)
        revoked = web.get(CATALOG, params=opts | {"cursor": cursor})
        assert revoked.status_code == 409 and revoked.json() == {"code": "page_changed"}
        (replacement,) = web.get(CATALOG, params=opts).json()["results"]
        assert replacement["site_epoch"] == sites[2].pk
        Batch.objects.filter(pk=runs[2].batch_id).update(redacted=True)
        assert all(
            row["product"] != stations.pk
            for row in web.get(CATALOG, params=opts | {"page_size": 100}).json()["results"]
        )


@pytest.mark.parametrize("view", (None, "query_products"))
def test_catalog_supervised_runtime_keeps_whole_scope_sample_deadline(
    django_user_model, monkeypatch, view
):
    from observations import discovery, national_source
    from observations.models import Product, Source
    from observations.policy import Denied
    from test_s04_national import formal_product

    user = django_user_model.objects.create_user("s09-supervised-reader", password="s05-test-only")
    if view:
        Product.objects.create(
            source=Source.objects.create(namespace="cnemc"),
            code="station-national-hour",
            family="S",
            shape="S",
            level="station",
            contract_version="cnemc.hour.v1",
            source_timezone="Asia/Shanghai",
        )
        options = {"view": view}
    else:
        options = {"product": formal_product().pk}
    # Rehearse a supervised environment without activating the host-only sample runtime.
    monkeypatch.setattr(discovery, "_sample_runtime", lambda: object())
    original = discovery.ReadContext.scope
    scopes, rechecks = [], []

    def scope(ctx, product, indicators, ids=None, **options):
        scopes.append(ids)
        ctx._sample_deadlines.add(national_source.SAMPLE_DEADLINE)
        return original(ctx, product, indicators, ids, **options)

    def expired(deadline):
        rechecks.append(deadline)
        raise Denied("outside_source_sample")

    monkeypatch.setattr(discovery.ReadContext, "scope", scope)
    monkeypatch.setattr(national_source, "check_sample_access", expired)
    with loopback(user) as (web, _):
        result = web.get(CATALOG, params=options | {"page_size": 1})
    assert result.status_code == 400 and result.json() == {"code": "outside_source_sample"}
    assert scopes and all(ids is None for ids in scopes)
    assert rechecks == [national_source.SAMPLE_DEADLINE]


def test_coordinates_require_confirmed_crs_and_attributable_source(django_user_model):
    user = django_user_model.objects.create_user("s07-site-user", password="s05-test-only")
    authored = create_product()
    epoch = create_site(authored)
    connector = collection_product(connector=True)
    remote_epoch = create_site(connector)
    for site in (epoch, remote_epoch):
        site.longitude, site.latitude, site.crs = 7, 9, "EPSG:4326"
        site.save(update_fields=["longitude", "latitude", "crs"])
    with loopback(user) as (web, _):

        def point(product, site):
            response = web.get(
                f"/api/v1/cities/{site.city_id}/stations/",
                params={
                    "product": product.pk,
                    "scope": "synthetic",
                    "at": (START + HOUR).isoformat(),
                },
            )
            assert response.status_code == 200
            (row,) = response.json()["results"]
            return row["coordinates"]

        assert point(authored, epoch) == {
            "longitude": "7.000000",
            "latitude": "9.000000",
            "crs": "EPSG:4326",
        }
        assert point(connector, remote_epoch) is None
        for field, value in (
            ("crs", "unknown"),
            ("location_evidence", ""),
            ("certainty", "unverified"),
        ):
            saved = getattr(epoch, field)
            setattr(epoch, field, value)
            epoch.save(update_fields=[field])
            assert point(authored, epoch) is None
            setattr(epoch, field, saved)
            epoch.save(update_fields=[field])
    assert grant_count() == 0


def station_window(actor, product, site, at, indicator, *, standard=None):
    return collection_window(
        actor,
        product,
        site.city,
        at,
        expected={cell_key(site.pk, at, indicator): ["001", at.isoformat(), indicator]},
        standard=standard,
    )


def failed_request(job, window, now):
    return collection_run(
        job,
        window,
        status="failed",
        error_code="upstream_transient",
        request_state="possible",
        started_at=now,
        finished_at=now,
        reserved_at=now,
    )


def test_source_status_follows_only_the_visible_window_cell(django_user_model):
    op = django_user_model.objects.create_user("s07-status-op")
    user = django_user_model.objects.create_user("s07-status-user", password="s05-test-only")
    product = collection_product()
    site = create_site(product)
    job, window = station_window(op, product, site, START, "CO")
    now = timezone.now()
    collect(job, window, [(site, candidate(product))], now - HOUR, finished=False)
    with loopback(user) as (web, _):

        def get():
            response = web.get(
                f"/api/v1/stations/{site.station_id}/",
                params={
                    "product": product.pk,
                    "scope": "synthetic",
                    "site_epoch": site.pk,
                    "indicators": "CO",
                    "as_of": START.isoformat(),
                },
            )
            assert response.status_code == 200
            return response.json()["results"][0]

        assert get()["source_event_at"] is None
        run = failed_request(job, window, now)
        row = get()
        assert row["source_status"] == "upstream_unavailable" and row["source_event_at"]
        assert row["observed_at"].startswith("2024-01-01")
        assert row["age_seconds"] > 3600 and row["freshness"] == "unknown"
        type(run).objects.filter(pk=run.pk).update(
            finished_at=now - 2 * HOUR, started_at=now - 2 * HOUR
        )
        row = get()
        assert row["source_status"] == "unknown" and row["source_event"] == "upstream_unavailable"
        type(window).objects.filter(pk=window.pk).update(selection=OTHER_CELLS)
        assert get()["source_event_at"] is None
        type(window).objects.filter(pk=window.pk).update(selection={})
        retry = collection_run(
            job,
            window,
            status="pending",
            request_state="unsent",
            error_code="budget_exhausted",
            started_at=now,
            next_retry_at=now + timedelta(minutes=5),
        )
        pending = get()
        assert pending["source_status"] == "quota_wait" and pending["source_status_until"]
        assert pending["source_event_at"] is None
        type(retry).objects.filter(pk=retry.pk).update(next_retry_at=now - timedelta(seconds=1))
        assert get()["source_status"] == "unknown"
    assert grant_count() == 0


def status_row(web, product, site, when, indicator, window, report, series):
    response = web.get(
        "/api/v1/observations/query/",
        params={
            "scope": "synthetic",
            "product": product.pk,
            "site_epochs": site.pk,
            "start": when.isoformat(),
            "end": (when + HOUR).isoformat(),
            "mode": "window",
            "indicators": indicator,
            "window_definition": window,
            "report_kind": report,
            "standard_series": series,
        },
    )
    assert response.status_code == 200, response.json()
    (row,) = response.json()["results"]
    assert (row["window_definition"], row["standard_series"]) == (window, series)
    return row["source_status"], row["source_event"]


@pytest.fixture
def status_series(django_user_model, request):
    assert connection.vendor == "postgresql"
    actor = django_user_model.objects.create_user("status-admin-F")
    reader = django_user_model.objects.create_user("status-reader-F", password="s05-test-only")
    witness = Witness()
    yield actor, reader, START + 12 * HOUR, witness
    assert grant_count() == 0
    request.node.user_properties.append(("s07_http_contract", json.dumps(witness.receipt())))


def test_source_status_uses_the_receipt_key_before_ordering_events(status_series):
    op, user, at, witness = status_series
    product = collection_product()
    site = create_site(product)
    job, window = station_window(op, product, site, at, "O3")
    now = timezone.now()
    hourly = candidate(product, at=at, indicator="O3", window="hourly_right_label")
    rolling = candidate(product, at=at, indicator="O3", window="rolling_8h_right_label")
    collect(job, window, [(site, hourly)], now - timedelta(seconds=20))
    collect(job, window, [(site, rolling)], now - timedelta(seconds=15), finished=False)
    later = collect(job, window, [(site, rolling)], now - timedelta(seconds=10))
    assert later.items.get().status == "reread"
    with loopback(user) as (web, _):
        web.event_hooks["response"].append(witness.inspect)

        def results():
            return [
                status_row(web, product, site, at, "O3", definition, report, "not_applicable")
                for definition, report in [
                    ("hourly_right_label", "hourly"),
                    ("rolling_8h_right_label", "rolling_8h"),
                ]
            ]

        assert results() == [("responded", "responded"), ("no_new", "no_new")]
        type(window).objects.filter(pk=window.pk).update(selection=OTHER_CELLS)
        assert results() == [("unknown", None), ("unknown", None)]


@pytest.mark.parametrize("indicator", ["O3", "AQI"], ids=["report-period", "frozen-standard"])
def test_source_status_without_receipt_requires_frozen_series(status_series, indicator):
    op, user, at, witness = status_series
    product = collection_product(connector=indicator == "AQI")
    site = create_site(product)
    now = timezone.now()
    if indicator == "O3":
        selections = [
            (HOURLY, "hourly", "not_applicable"),
            ("rolling_8h_right_label", "rolling_8h", "not_applicable"),
        ]
        job, window = station_window(op, product, site, at, indicator)
        rows = [candidate(product, at=at, indicator=indicator, window=w) for w, _, _ in selections]
        collect(job, window, [(site, row) for row in rows], now - HOUR, finished=False)
    else:
        selections = [(HOURLY, "hourly", series) for series in (STANDARD_2012, STANDARD_2026)]
        standard = {
            "series": STANDARD_2012,
            "basis": "source_stated",
            "evidence": "F",
            "from": at.date().isoformat(),
            "until": (at.date() + timedelta(days=1)).isoformat(),
        }
        job, window = station_window(op, product, site, at, indicator, standard=standard)
        # A window can outlive a pre-run job edit. Once a run exists, the DB freezes the job.
        type(job).objects.filter(pk=job.pk).update(standard=standard | {"series": STANDARD_2026})
        other_job, other_window = collection_window(
            op,
            product,
            site.city,
            at - timedelta(minutes=30),
            standard=standard | {"series": STANDARD_2026},
        )
        for source_job, source_window, (_, _, series) in zip(
            (job, other_job),
            (window, other_window),
            selections,
            strict=True,
        ):
            row = candidate(
                product,
                at=at,
                indicator=indicator,
                standard_series=series,
                standard_basis="source_stated",
                standard_evidence="F",
            )
            collect(source_job, source_window, [(site, row)], now - HOUR, finished=False)
    failed = failed_request(job, window, now)
    assert not failed.items.exists() and failed.batch_id is None
    with loopback(user) as (web, _):
        web.event_hooks["response"].append(witness.inspect)

        def results():
            return [status_row(web, product, site, at, indicator, *args) for args in selections]

        assert results() == [("upstream_unavailable", "upstream_unavailable"), ("unknown", None)]
        if indicator == "AQI":
            for invalid in (
                window.standard | {"evidence": 42},
                window.standard
                | {
                    "from": (at.date() - timedelta(days=1)).isoformat(),
                    "until": at.date().isoformat(),
                },
            ):
                type(window).objects.filter(pk=window.pk).update(standard=invalid)
                assert results() == [("unknown", None), ("unknown", None)]
            type(window).objects.filter(pk=window.pk).update(standard=window.standard)
        type(window).objects.filter(pk=window.pk).update(expected={})
        assert results() == [("unknown", None), ("unknown", None)]


def test_city_station_discovery_requires_a_source_identity_without_observations(django_user_model):
    reader = django_user_model.objects.create_user(
        "station-directory-reader", password="s05-test-only"
    )
    product = collection_product(connector=True)
    epoch = create_site(product)
    no_identity = create_site(product, code="002", geography="B")
    StationIdentifier.objects.filter(station=no_identity.station).delete()
    foreign_product = create_product()
    foreign = City.objects.create(source=foreign_product.source, name="F foreign", geography="B")
    with loopback(reader) as (web, _):
        query = {"scope": "synthetic", "at": START.isoformat(), "product": product.pk}

        def get(city):
            response = web.get(CATALOG, params=query | {"city": city})
            assert response.status_code == 200
            return response.json()["results"]

        assert web.get(CATALOG, params=query).json()["results"] == []
        (row,) = get(epoch.city_id)
        assert set(row) == {"city", "product", "station_directory", "synthetic"}
        assert row["product"] == product.pk and row["synthetic"]
        assert web.get(row["station_directory"]).json()["results"][0]["site_epoch"] == epoch.pk
        assert get(foreign.pk) == get(foreign.pk + 999) == []
        (empty,) = get(no_identity.city_id)
        assert web.get(empty["station_directory"]).json()["state"] == "no_data"
        outside = web.get(
            CATALOG, params=query | {"at": (START - HOUR).isoformat(), "city": epoch.city_id}
        )
        assert outside.status_code == 200
        assert (
            web.get(outside.json()["results"][0]["station_directory"]).json()["state"] == "no_data"
        )
        assert (
            web.get(CATALOG, params={"city": epoch.city_id, "product": product.pk}).json()[
                "results"
            ]
            == []
        )
        signed_out = web.post("/api/v1/auth/logout/")
        assert signed_out.status_code == 204
        assert web.get(row["station_directory"]).status_code == 403
    assert not Receipt.objects.exists() and grant_count() == 0
