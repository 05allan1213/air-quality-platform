"""Session-authenticated directory, site evidence and collection status projections."""

import json
from datetime import timedelta

import pytest
from collection.admission import cell_key
from django.db import connection
from django.utils import timezone
from legacy_receipts import grant_count
from observations.models import Batch, City, Receipt, StationIdentifier
from observations.normalization import STANDARD_2012, STANDARD_2026
from s02_support import START, create_product, create_site
from s05_http import loopback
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
