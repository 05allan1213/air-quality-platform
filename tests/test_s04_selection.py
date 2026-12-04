"""S04 F: scope/quality, original lineage, stable pages and real session HTTP."""

import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from queue import Queue
from threading import Thread
from wsgiref.simple_server import make_server

import httpx
import pytest
from django.core.wsgi import get_wsgi_application
from django.db import transaction
from django.test import Client
from observations.detail import read_detail
from observations.models import (
    Batch,
    Product,
    Receipt,
    StationIdentifier,
    StationObservation,
    StationRevision,
)
from observations.policy import Denied
from observations.queries import read_current
from observations.selection import ReadContext
from s02_support import (
    BOUNDARY,
    END,
    START,
    candidate,
    create_product,
    create_site,
    in_db_session,
    ingest_fixture,
    observe_db,
    selector,
    wait_for_block,
)

pytestmark = pytest.mark.django_db(transaction=True)
HOUR = timedelta(hours=1)
URL = "/api/v1/observations/query/"


@pytest.fixture
def catalog(django_user_model):
    operator = django_user_model.objects.create_superuser("curator")
    reader = django_user_model.objects.create_user("observer")
    product = create_product("s04-history")
    site = create_site(product)
    query = dict(
        product=str(product.pk),
        scope="synthetic",
        site_epochs=str(site.pk),
        indicators="CO",
        mode="window",
        report_kind="hourly",
        window_definition="hourly_label_unspecified",
        start=START.isoformat(),
        end=END.isoformat(),
    )
    return operator, reader, product, site, query


@pytest.fixture
def loopback_http():
    with make_server("127.0.0.1", 0, get_wsgi_application()) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


def test_window_pages_and_cookies_match_independent_sql(catalog, loopback_http):
    op, reader, p, site, q = catalog
    password = secrets.token_urlsafe(24)
    reader.set_password(password)
    reader.save()
    ingest_fixture(
        op.pk,
        p.pk,
        "s04-1",
        "fixture",
        [candidate(p, value="0", at=START), candidate(p, at=START + 2 * HOUR)],
    )
    with httpx.Client(base_url=loopback_http, trust_env=False) as web, observe_db() as db:
        assert web.get(URL, params=q).json() == {"code": "not_authenticated"}
        csrf = web.get("/api/v1/auth/csrf/").json()["csrf_token"]
        assert (
            web.post(
                "/api/v1/auth/login/",
                headers={"X-CSRFToken": csrf},
                json={"username": reader.username, "password": password},
            ).status_code
            == 200
        )
        expected = db.execute(
            "SELECT k.id,r.id FROM observations_stationobservation k JOIN observations_stationrevision r ON r.key_id=k.id WHERE k.product_id=%s AND r.is_current ORDER BY k.observed_at_utc DESC,k.id DESC",
            (p.pk,),
        ).fetchall()
        response = web.get(URL, params=q | {"page_size": "1"})
        assert response.status_code == 200 and "no-store" in response.headers["Cache-Control"]
        first = response.json()
        tail = web.get(
            URL, params=q | {"page_size": "1", "cursor": first["page"]["next_cursor"]}
        ).json()
        assert [(r["key"], r["revision"]) for r in first["results"] + tail["results"]] == expected
        assert tail["page"]["next_cursor"] is None and tail["results"][0]["value"] == "0.000000"
        assert (
            read_current(reader.pk, selector(p, site))["results"][0]["revision_id"]
            == expected[-1][1]
        )
        gap = web.get(
            URL,
            params=q | {"start": (START + HOUR).isoformat(), "end": (START + 2 * HOUR).isoformat()},
        ).json()
        assert gap["results"] == [] and gap["state"] == "no_data"
        equiv = web.get(
            URL, params=q | {"start": "2024-01-01T08:00:00+08:00", "end": "2024-01-01T01:00:00Z"}
        ).json()
        assert [r["key"] for r in equiv["results"]] == [expected[-1][0]]


def test_batched_scope_matches_product_code_epoch_and_contributing_batch(catalog):
    op, reader, p, site, q = catalog
    ident = StationIdentifier.objects.get(station=site.station)
    StationIdentifier.objects.create(
        source=p.source,
        station=site.station,
        active_period=ident.active_period,
        code="002",
        evidence="F",
    )
    other = create_product("other", "S", p.source)
    ingest_fixture(op.pk, other.pk, "sibling", "F", [candidate(other)])
    batch, _ = ingest_fixture(
        op.pk, p.pk, "s04-codes", "F", [candidate(p), candidate(p, code="002", at=START + HOUR)]
    )
    hidden, _ = ingest_fixture(op.pk, p.pk, "unattributed", "F", [candidate(p, at=BOUNDARY)])
    Batch.objects.filter(pk=hidden.pk).update(redacted=True)
    visible = read_detail(reader.pk, q)["results"]
    assert [row["observed_at"] for row in visible] == [START + HOUR, START]
    assert all(row["fetched_at"] == batch.fetched_at and row["product"] == p.pk for row in visible)
    exact = read_current(reader.pk, selector(p, site))["results"][0]
    assert exact["revision_id"] == visible[-1]["revision"]
    assert read_current(reader.pk, selector(p, site, at=BOUNDARY))["count"] == 0


def test_quality_and_original_receipt(catalog):
    op, reader, p, site, q = catalog
    first, _ = ingest_fixture(
        op.pk,
        p.pk,
        "s04-quality",
        "F",
        [
            candidate(p, 1, "0"),
            candidate(p, 1, "NA", at=START + HOUR),
            candidate(p, 1, "<3", at=START + 2 * HOUR),
            candidate(p, 1, "65", at=START + 3 * HOUR),
            candidate(p, value="6", at=START + 4 * HOUR),
        ],
    )
    ingest_fixture(op.pk, p.pk, "s04-conflict", "F", [candidate(p, value="7", at=START + 4 * HOUR)])
    duplicate, _ = ingest_fixture(op.pk, p.pk, "s04-repeat", "F", [candidate(p, 2, "0")])
    duplicate.receipts.update(collection_metadata={"source_description": "later text"})
    rows = read_detail(reader.pk, q | {"quality": "all"})["results"]
    assert [(r["quality"], r["value"]) for r in rows] == [
        ("disputed", None),
        ("suspect", "65.000000"),
        ("censored", None),
        ("missing", None),
        ("valid", "0.000000"),
    ]
    assert rows[2]["censor_limit"] == "3.000000" and rows[2]["censor_direction"] == "<"
    assert rows[-1]["fetched_at"] == first.fetched_at and not rows[-1]["source_description"]
    assert [r["key"] for r in read_detail(reader.pk, q)["results"]] == [rows[-1]["key"]]
    assert not any(r["comparable"] for r in rows[:-1])
    StationObservation.objects.filter(pk=rows[-1]["key"]).update(retired=True)
    assert read_detail(reader.pk, q)["results"] == []
    assert Receipt.objects.filter(batch=first).count() == 5


def test_detail_rejects_competing_contribution_in_another_product(catalog):
    op, reader, p, _, q = catalog
    origin, _ = ingest_fixture(
        op.pk, p.pk, "s04-receipt-origin", "F", [candidate(p), candidate(p, at=START + HOUR)]
    )
    other = create_product("s04-receipt-foreign", "S", p.source)
    foreign_batch = Batch.objects.create(product=other, profile="other")
    revision = StationRevision.objects.get(key__product=p, key__observed_at_utc=START)
    extra = Receipt.objects.create(
        batch=foreign_batch,
        ordinal=1,
        rule_version=revision.rule_version,
        station_revision=revision,
        outcome="reread",
    )
    rows = read_detail(reader.pk, q)["results"]
    assert [row["observed_at"] for row in rows] == [START + HOUR, START]
    assert rows[-1]["fetched_at"] == origin.fetched_at

    Receipt.objects.filter(pk=extra.pk).update(outcome="first")
    rows = read_detail(reader.pk, q)["results"]
    assert [row["observed_at"] for row in rows] == [START + HOUR]


def test_cursor_rechecks_visible_set_and_request_limits(catalog):
    op, reader, p, site, q = catalog
    ingest_fixture(
        op.pk, p.pk, "s04-cursor", "F", [candidate(p, at=START), candidate(p, at=BOUNDARY)]
    )
    q = q | {"page_size": "1"}
    client = Client()
    client.force_login(reader)
    token = client.get(URL, q).json()["page"]["next_cursor"]
    for args, code in [
        (q | {"cursor": token + "X"}, "invalid_cursor"),
        (q | {"page_size": "2", "cursor": token}, "invalid_cursor"),
        (q | {"end": START.isoformat()}, "invalid_request"),
        (q | {"start": "2024-01-01T00:00:00"}, "invalid_request"),
        (q | {"unit": "µg/m³"}, "invalid_request"),
        (q | {"standard_series": "unknown"}, "invalid_request"),
        (q | {"end": (START + timedelta(days=31)).isoformat()}, "query_too_large"),
        (q | {"page_size": "101"}, "query_too_large"),
        (q | {"cities": "1"}, "invalid_request"),
        (q | {"product": [p.pk, p.pk]}, "invalid_request"),
        (q | {"x": "1"}, "invalid_request"),
    ]:
        r = client.get(URL, args)
        assert (r.status_code, r.json()) == (400, {"code": code})
    StationObservation.objects.filter(product=p, observed_at_utc=BOUNDARY).update(retired=True)
    assert client.get(URL, q | {"cursor": token}).status_code == 409
    Product.objects.filter(pk=p.pk).update(source_reference=None)
    r = client.get(URL, q | {"cursor": token})
    assert (r.status_code, r.json()) == (403, {"code": "use_denied"}) and "private" in r[
        "Cache-Control"
    ]


def test_detail_cursor_isolated_by_session_account_and_domain(catalog, django_user_model):
    op, reader, p, _, q = catalog
    ingest_fixture(
        op.pk,
        p.pk,
        "s04-session",
        "F",
        [candidate(p, at=START + i * HOUR) for i in range(3)],
    )
    q = q | {"page_size": "1"}
    original, same_account, different_account = Client(), Client(), Client()
    original.force_login(reader)
    same_account.force_login(reader)
    different_account.force_login(django_user_model.objects.create_user("other-observer"))
    initial = original.get(URL, q)
    assert initial.status_code == 200
    token = initial.json()["page"]["next_cursor"]
    assert token
    continuation = q | {"cursor": token}
    for session in (same_account, different_account):
        response = session.get(URL, continuation)
        assert (response.status_code, response.json()) == (400, {"code": "invalid_cursor"})
        restart = session.get(URL, q)
        assert restart.status_code == 200
        assert restart.json()["results"][0]["key"] == initial.json()["results"][0]["key"]
        own_token = restart.json()["page"]["next_cursor"]
        assert own_token and own_token != token
        assert session.get(URL, q | {"cursor": own_token}).status_code == 200

    formal_query = {key: value for key, value in continuation.items() if key != "scope"}
    response = original.get(URL, formal_query)
    assert (response.status_code, response.json()) == (403, {"code": "use_denied"})
    page_two = original.get(URL, continuation)
    assert page_two.status_code == 200
    assert page_two.json()["results"][0]["key"] != initial.json()["results"][0]["key"]


def test_product_lock_and_end_check_cover_empty_pages(catalog):
    _, reader, p, site, q = catalog
    queue = Queue()
    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            ctx = ReadContext(reader.pk, [p.pk], True)
            assert ctx.scope(p, ["CO"], [site.pk]).permitted
            future = pool.submit(
                in_db_session,
                queue,
                lambda: Product.objects.filter(pk=p.pk).update(source_reference=None),
            )
            wait_for_block(queue.get(timeout=5))
            ctx.finish()
        assert future.result(timeout=5) == 1
    with pytest.raises(Denied):
        read_detail(reader.pk, q)
    with transaction.atomic():
        ctx = ReadContext(reader.pk, [p.pk], True)
        reader.is_active = False
        reader.save(update_fields=["is_active"])
        with pytest.raises(Denied, match="permission_denied"):
            ctx.finish()
    assert not StationRevision.objects.filter(key__product=p).exists()


def test_outside_epoch_requires_a_confirmed_site(catalog):
    _, reader, _, site, q = catalog
    outside = q | {"start": (END + HOUR).isoformat(), "end": (END + 2 * HOUR).isoformat()}
    assert read_detail(reader.pk, outside)["state"] == "no_coverage"
    site.certainty = "unverified"
    site.save(update_fields=["certainty"])
    with pytest.raises(Denied):
        read_detail(reader.pk, outside)


def test_source_local_day_and_separate_rolling_window(catalog):
    from dataclasses import replace
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from django.utils import timezone
    from observations.normalization import BatchContext, ProductProfile, normalize

    op, reader, p, site, q = catalog
    p.source_timezone = "Asia/Shanghai"
    p.save(update_fields=["source_timezone"])
    zone = ZoneInfo(p.source_timezone)
    local_midnight = datetime(2024, 1, 2, tzinfo=zone)
    inputs = []
    for window in ("hourly_right_label", "rolling_8h_right_label"):
        for at in (local_midnight - HOUR, local_midnight):
            sample = normalize(
                ProductProfile("S", p.source_timezone, "F", window),
                {
                    "indicator": "O3",
                    "object_code": "001",
                    "source_time": at.isoformat(),
                    "raw_value": "31",
                    "raw_unit": "µg/m³",
                    "row_locator": "F",
                },
                BatchContext(timezone.now()),
            )
            inputs.append(replace(candidate(p), data=sample))
    ingest_fixture(op.pk, p.pk, "local-day", "F", inputs)
    for mode, window in [
        ("hourly", "hourly_right_label"),
        ("rolling_8h", "rolling_8h_right_label"),
    ]:
        options = q | {
            "indicators": "O3",
            "report_kind": mode,
            "window_definition": window,
            "start": (local_midnight - HOUR).isoformat(),
            "end": (local_midnight + HOUR).isoformat(),
        }
        rows = read_detail(reader.pk, options)["results"]
        assert [row["observed_at"] for row in rows] == [local_midnight, local_midnight - HOUR]
        assert [row["source_local_date"] for row in rows] == [
            local_midnight.date(),
            (local_midnight - HOUR).date(),
        ]
        assert all(
            row["window_definition"] == window and row["report_kind"] == mode for row in rows
        )
        narrowed = read_detail(reader.pk, options | {"start": local_midnight.isoformat()})[
            "results"
        ]
        assert [row["key"] for row in narrowed] == [rows[0]["key"]]


def test_exact_rechecks_contributing_batch_after_projection(catalog, monkeypatch):
    from observations import queries

    op, reader, p, site, _ = catalog
    batch, _ = ingest_fixture(op.pk, p.pk, "exact-source", "F", [candidate(p)])
    first = read_current(reader.pk, selector(p, site))
    assert first["rights_attributions"] == [p.source_reference.credit]
    assert (
        first["results"][0]["input_version"]
        == read_current(reader.pk, selector(p, site))["results"][0]["input_version"]
    )
    original = queries.metadata

    def lose_lineage(*args):
        Batch.objects.filter(pk=batch.pk).update(redacted=True)
        return original(*args)

    monkeypatch.setattr(queries, "metadata", lose_lineage)
    with pytest.raises(Denied):
        read_current(reader.pk, selector(p, site))


def test_exact_and_range_deny_ended_station_epoch_even_with_active_code(catalog):
    from observations.catalog import relocate

    op, reader, p, old, q = catalog
    relocate(
        old.station,
        BOUNDARY,
        city=old.city,
        name="new F epoch",
        location_evidence="F",
        certainty="confirmed",
    )
    with pytest.raises(Denied, match="use_denied"):
        read_current(reader.pk, selector(p, old, at=BOUNDARY))
    outside = read_detail(reader.pk, q | {"start": BOUNDARY.isoformat()})
    assert outside["state"] == "no_coverage" and outside["results"] == []


def test_cursor_binds_full_authorized_projection(catalog):
    op, reader, p, site, q = catalog
    hidden = create_site(p, code="002")
    q = q | {"page_size": "2", "site_epochs": f"{site.pk},{hidden.pk}"}
    ingest_fixture(
        op.pk, p.pk, "seen", "F", [candidate(p, 1, at=START + n * HOUR) for n in range(3)]
    )
    token = read_detail(reader.pk, q)["page"]["next_cursor"]
    continuation = q | {"cursor": token}
    # An untraceable batch never appears in this continuation.
    hidden_batch, _ = ingest_fixture(op.pk, p.pk, "unseen", "F", [candidate(p, 1, code="002")])
    Batch.objects.filter(pk=hidden_batch.pk).update(redacted=True)
    assert len(read_detail(reader.pk, continuation)["results"]) == 1
    # Update the first displayed row; the previous page's last row is unchanged.
    ingest_fixture(op.pk, p.pk, "revision", "F", [candidate(p, 2, value="12", at=START + 2 * HOUR)])
    with pytest.raises(Denied, match="page_changed"):
        read_detail(reader.pk, continuation)
    token = read_detail(reader.pk, q)["page"]["next_cursor"]
    ingest_fixture(op.pk, p.pk, "insert", "F", [candidate(p, 1, at=START + 3 * HOUR)])
    with pytest.raises(Denied, match="page_changed"):
        read_detail(reader.pk, q | {"cursor": token})


def test_continuation_waits_for_non_anchor_correction(catalog):
    op, reader, p, _, q = catalog
    ingest_fixture(
        op.pk, p.pk, "before", "F", [candidate(p, 1, at=START + i * HOUR) for i in range(3)]
    )
    q = q | {"page_size": "2"}
    continuation = q | {"cursor": read_detail(reader.pk, q)["page"]["next_cursor"]}
    queue = Queue()
    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            ingest_fixture(
                op.pk, p.pk, "change", "F", [candidate(p, 2, at=START + 2 * HOUR, value="13")]
            )
            read = pool.submit(in_db_session, queue, lambda: read_detail(reader.pk, continuation))
            wait_for_block(queue.get(timeout=5))
        with pytest.raises(Denied, match="page_changed"):
            read.result(timeout=5)
