"""Private research and export contracts through Session/CSRF and PostgreSQL."""

import csv
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
from io import StringIO

import pytest
from accounts import research_exports
from accounts.models import AccountState, ExportTicket, SavedQuery
from django.core.cache import cache
from django.db import connection, connections, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import Client
from observations.models import CityObservation, CityRevision, Product, Receipt
from observations.policy import clock
from observations.tasks import expire_research
from s05_support import (
    HOUR,
    START,
    candidate,
    city,
    ingest,
    product,
    site,
)
from test_s05_selection import DETAIL, parent, post

pytestmark = pytest.mark.django_db(transaction=True)
SAVED = "/api/v1/me/saved-queries/"
EXPORTS = "/api/v1/me/exports/"
AUTH = "/api/v1/auth/"
ANALYSIS = "/api/v1/analysis/statistics/"
SCOPE = "?scope=synthetic"


@pytest.fixture
def users(django_user_model):
    cache.clear()
    operator = django_user_model.objects.create_superuser("curator", password="curator-test-abcdef")
    user = django_user_model.objects.create_user("owner", password="owner-test-abcdef")
    other = django_user_model.objects.create_user("elsewhere", password="elsewhere-test-abcdef")
    yield operator, user, other
    cache.clear()


def refresh_csrf(web):
    web.defaults["HTTP_X_CSRFTOKEN"] = web.get(AUTH + "csrf/").json()["csrf_token"]


def login(user):
    web = Client(enforce_csrf_checks=True)
    refresh_csrf(web)
    response = post(
        web,
        AUTH + "login/",
        {"username": user.username, "password": f"{user.username}-test-abcdef"},
    )
    assert response.status_code == 200, response.content
    refresh_csrf(web)
    return web


def check(response, status):
    assert response.status_code == status, response.content[:2000]
    assert "no-store" in response.headers["Cache-Control"]
    return response.json() if status != 204 else None


def create_plan(web, query):
    return check(post(web, SAVED, query | {"title": "实验窗口"}), 201)


def read_version(web, query):
    endpoint = {"detail": DETAIL, "statistics": ANALYSIS, "compare": "/api/v1/analysis/compare/"}
    result = check(post(web, endpoint[query["method"]], query), 200)
    return result, query | {"input_version": result["input_version"]}


def prepare_csv(web, *groups, kind="detail", fields=()):
    return post(web, EXPORTS, {"kind": kind, "groups": list(groups), "fields": list(fields)})


def csv_response(web, ticket):
    return web.get(EXPORTS + ticket["id"] + "/download/" + SCOPE)


def csv_rows(web, ticket):
    response = csv_response(web, ticket)
    assert response.status_code == 200, response.content
    assert response.headers["Content-Type"] == "text/csv; charset=utf-8"
    assert response.headers["Content-Disposition"] == 'attachment; filename="air-quality.csv"'
    return response, list(csv.DictReader(StringIO(response.content.decode())))


def test_v10_saved_crud_csrf_owner_and_target_deletion(users):
    op, owner, other = users
    web = login(owner)
    p = product("v10", "S")
    epoch = site(p)
    query = parent(p, [epoch], method="statistics", hours=24)
    created = create_plan(web, query)
    item = SAVED + created["id"] + "/"
    run = item + "run/" + SCOPE
    assert check(web.get(item + SCOPE), 200) == created
    assert check(web.get(SAVED + SCOPE), 200)["results"] == [created]
    assert check(post(web, run, {}), 200)["state"] == "current"
    for stranger in (other, op):
        assert check(login(stranger).get(item + SCOPE), 404) == {"code": "not_found"}
    assert check(web.get(item), 404) == {"code": "not_found"}
    stored = SavedQuery.objects.get(pk=created["id"])
    assert stored.baseline and stored.baseline_basis == [] and stored.baseline_until is None
    assert stored.intent["selection"]["site_epochs"] == []
    web.defaults.pop("HTTP_X_CSRFTOKEN")
    assert check(web.delete(item + SCOPE), 403) == {"code": "csrf_failed"}
    refresh_csrf(web)
    updated = check(
        web.patch(
            item + SCOPE, {"intent_revision": 1, "title": "新标题"}, content_type="application/json"
        ),
        200,
    )
    assert updated["intent_revision"] == 2 and updated["title"] == "新标题"
    assert check(
        web.patch(
            item + SCOPE, {"intent_revision": 1, "title": "旧版本"}, content_type="application/json"
        ),
        409,
    ) == {"code": "input_changed"}
    epoch.delete()
    assert check(post(web, run, {}), 200) == {"state": "target_unavailable"}
    assert check(web.get(item + SCOPE), 200)["selection"]["site_epochs"] == [None]
    check(web.delete(item + SCOPE), 204)
    assert check(web.get(item + SCOPE), 404) == {"code": "not_found"}


def test_v10_sessions_scope_and_method(users):
    op, owner, _ = users
    web, second = login(owner), login(owner)
    p = product("v10-method", "C")
    a = city(p)
    item = create_plan(web, parent(p, [a], method="statistics"))["id"]
    url = SAVED + item + "/run/" + SCOPE
    assert post(web, AUTH + "logout/", {}).status_code == 204
    assert check(post(web, url, {}), 403) == {"code": "not_authenticated"}
    assert check(post(second, url, {}), 200)["state"] == "current"
    p.collection_pause = "F source pause"
    p.save(update_fields=["collection_pause"])
    assert check(post(second, url, {}), 200)["state"] == "current"
    row = SavedQuery.objects.get(pk=item)
    row.intent["method_version"] = "old-test-method"
    row.save(update_fields=["intent"])
    assert check(post(second, url, {}), 200)["state"] == "method_changed"
    Product.objects.filter(pk=p.pk).update(source_reference=None)
    assert check(post(second, url, {}), 403) == {"code": "use_denied"}
    check(second.delete(SAVED + item + "/" + SCOPE), 204)


def test_v11_csv_roundtrip_and_batch_credit(users, monkeypatch):
    op, owner, other = users
    web, outsider = login(owner), login(other)
    detail_opts = ("qualification_version",)
    aggregate_opts = ("median", "minimum", "maximum")
    p = product("v11-a", "C")
    p.attribution = ' \ufeff\t＝SUM(2,3), "引号"\n第二行'
    p.save(update_fields=["attribution"])
    a = city(p)
    ingest(
        op, p, [candidate(p, at=START + i * HOUR, value=v) for i, v in enumerate([0, "<3", "NA"])]
    )
    result, group = read_version(web, parent(p, [a], hours=3))
    ticket = check(prepare_csv(web, group, fields=detail_opts), 201)
    csv_file, rows = csv_rows(web, ticket)
    assert len(rows) == 3
    assert [row["quality"] for row in rows] == ["valid", "censored", "missing"]
    assert Decimal(rows[0]["value"]) == 0 and rows[1]["value"] == ""
    assert Decimal(rows[1]["censor_limit"]) == 3 and rows[1]["censor_direction"] == "<"
    assert {row["attribution"] for row in rows} == {p.source_reference.credit}
    assert [int(row["revision"]) for row in rows] == [row["revision"] for row in result["results"]]
    assert all(row["input_version"] == result["input_version"] for row in rows)
    meta = ExportTicket.objects.get(pk=ticket["id"])
    assert (meta.row_count, meta.byte_count, meta.data_sha256) == (
        3,
        len(csv_file.content),
        sha256(csv_file.content).hexdigest(),
    )
    assert "Content-Disposition" not in csv_response(outsider, ticket).headers
    assert check(csv_response(outsider, ticket), 404) == {"code": "not_found"}

    encode = research_exports.encode_csv

    def formula_cell(fields, input_rows, budget):
        return encode(fields, (row | {"attribution": p.attribution} for row in input_rows), budget)

    # Inject punctuation and a formula at the encoder boundary without changing fixed credit.
    with monkeypatch.context() as unsafe_text:
        unsafe_text.setattr(research_exports, "encode_csv", formula_cell)
        escaped = check(prepare_csv(web, group), 201)
        _, escaped_rows = csv_rows(web, escaped)
        assert {row["attribution"] for row in escaped_rows} == {"'" + p.attribution}
    check(web.delete(EXPORTS + escaped["id"] + "/" + SCOPE), 204)

    assert check(prepare_csv(web, group, fields=["source_description"]), 400) == {
        "code": "invalid_request"
    }
    check(prepare_csv(web, group, fields=["report_kind"]), 201)
    stats, group_stats = read_version(web, parent(p, [a], method="statistics", hours=3))
    check(prepare_csv(web, group_stats, kind="aggregate"), 201)

    q = product("v11-b", "C")
    q.attribution = "F-B 独立来源"
    q.save(update_fields=["attribution"])
    b = city(q)
    ingest(op, q, [candidate(q, at=START + i * HOUR, value=i) for i in range(3)])
    stats, q_statistics = read_version(web, parent(q, [b], method="statistics", hours=3))
    aggregate = check(prepare_csv(web, q_statistics, kind="aggregate", fields=aggregate_opts), 201)
    _, summarized = csv_rows(web, aggregate)
    assert len(summarized) == 1 and "value" not in summarized[0] and "key" not in summarized[0]
    assert [int(summarized[0][name]) for name in ("E", "O", "V")] == [3, 3, 3]
    assert all(
        Decimal(summarized[0][field]) == Decimal(stats["buckets"][0][field])
        for field in ("mean", *aggregate_opts)
    )
    assert q.source_reference.credit in summarized[0]["attribution"]
    _, q_detail = read_version(web, parent(q, [b], hours=3))
    combined = check(prepare_csv(web, group, q_detail), 201)
    _, data = csv_rows(web, combined)
    assert [r["group"] for r in data] == ["1", "2"] * 3
    assert {r["source"] for r in data} == {p.source.namespace, q.source.namespace}
    assert all(
        r["attribution"] == p.source_reference.credit == q.source_reference.credit for r in data
    )
    Product.objects.filter(pk=q.pk).update(source_reference=None)
    rejected = csv_response(web, combined)
    assert check(rejected, 403) == {"code": "use_denied"}
    assert "Content-Disposition" not in rejected.headers


def test_v11_aggregate_csv_round_trips_negative_difference_as_a_number(users):
    op, owner, _ = users
    web = login(owner)
    p = product("signed-difference", "C")
    a, b = city(p, "001"), city(p, "002")
    fields = ["mean_difference"]
    ingest(op, p, [candidate(p, "001", value=0), candidate(p, "002", value=9)])
    report, group = read_version(web, parent(p, [a, b], method="compare", hours=1))
    assert report["mean_difference"] == -9
    ticket = check(prepare_csv(web, group, kind="aggregate", fields=fields), 201)
    _, rows = csv_rows(web, ticket)
    paired = [r for r in rows if r["P"] == "1"]
    assert [(Decimal(r["mean"]), Decimal(r["mean_difference"])) for r in paired] == [
        (0, -9),
        (9, -9),
    ]


def test_partial_compare_csv_uses_common_pairs_and_rechecks_prior_bytes(users, monkeypatch):
    op, owner, _ = users
    web = login(owner)
    p = product("partial-export", "C")
    a, b = city(p, "first-day"), city(p, "002")
    fields = ["rank", "mean_difference"]
    hour = START + 23 * HOUR
    ingest(
        op,
        p,
        [
            candidate(p, "first-day", hour, 0),
            candidate(p, "002", hour, 8),
            candidate(p, "002", hour + HOUR, 100),
        ],
    )
    query = parent(p, [a, b], method="compare", hours=25)
    query["selection"]["start"] = hour.isoformat()
    report, group = read_version(web, query)
    assert report["ranking"] is report["mean_difference"] is None
    assert report["P"] == report["E_common"] == 1
    assert [(r["entity"], r["mean"]) for r in report["partial_summary"]["ranking"]] == [
        (b.pk, 8),
        (a.pk, 0),
    ]
    # Issue one ticket with the previous projection, including its genuine byte digest/signature.
    aggregate_rows = research_exports.aggregate_rows

    def previous_rows(rel):
        rows = aggregate_rows(rel)
        for row in rows:
            if row.get("P") and row["conclusion"] == "partial_coverage":
                row.update(mean=None, rank=None, mean_difference=None)
        return rows

    with monkeypatch.context() as legacy:
        legacy.setattr(research_exports, "aggregate_rows", previous_rows)
        previous = check(prepare_csv(web, group, kind="aggregate", fields=fields), 201)
        _, old_rows = csv_rows(web, previous)
        assert all(r["mean"] == "" for r in old_rows if r["P"])
    ticket = check(prepare_csv(web, group, kind="aggregate", fields=fields), 201)
    response, rows = csv_rows(web, ticket)
    common = [r for r in rows if r["P"]]
    assert [
        (
            int(r["entity"]),
            r["conclusion"],
            Decimal(r["mean"]),
            int(r["rank"]),
            Decimal(r["mean_difference"]),
        )
        for r in common
    ] == [(a.pk, "partial_coverage", 0, 2, -8), (b.pk, "partial_coverage", 8, 1, -8)]
    assert (
        sha256(response.content).hexdigest()
        == ExportTicket.objects.get(pk=ticket["id"]).data_sha256
    )
    assert check(csv_response(web, previous), 409) == {"code": "input_changed"}


def test_empty_compare_pairs_hide_drilldown_on_direct_and_saved_read(users):
    op, owner, _ = users
    web = login(owner)
    p = product("no-common-pairs", "C")
    a, b = city(p, "001"), city(p, "002")
    ingest(op, p, [candidate(p, "001"), candidate(p, "002", START + HOUR)])
    query = parent(p, [a, b], method="compare", hours=2)
    saved = create_plan(web, query)
    report, pinned = read_version(web, query)
    rerun = check(post(web, SAVED + saved["id"] + "/run/" + SCOPE, {}), 200)["result"]
    for data in (report, rerun):
        assert data["state"] == "ok" and data["actual_pairs"] == data["P"] == 0
        assert "paired_drilldown" not in data
    assert check(post(web, DETAIL, pinned | {"support": "paired"}), 200)["results"] == []


def test_v13_same_content_watermark_and_later_correction(users):
    op, owner, _ = users
    web = login(owner)
    p = product("v13", "C")
    a, b = city(p, "001"), city(p, "002")
    ingest(op, p, [candidate(p, "001", value=10, token=1), candidate(p, "002", value=20, token=1)])
    query = parent(p, [a, b], method="compare", hours=1)
    plan = create_plan(web, query)
    version1, group1 = read_version(web, query)
    run = SAVED + plan["id"] + "/run/" + SCOPE
    ticket1 = check(prepare_csv(web, group1), 201)

    def reconcile(report, value, watermark):
        assert [(r["E"], r["O"], r["V"]) for r in report["columns"]] == [(1, 1, 1)] * 2
        assert report["E_common"] == report["P"] == 1
        assert {r["entity"]: r["mean"] for r in report["ranking"]} == {a.pk: value, b.pk: 20}
        page = check(
            post(
                web, DETAIL, query | {"input_version": report["input_version"], "support": "paired"}
            ),
            200,
        )
        assert [(r["entity"], Decimal(r["value"])) for r in page["results"]] == [
            (a.pk, value),
            (b.pk, 20),
        ]
        key = CityObservation.objects.get(product=p, city=a)
        current = CityRevision.objects.get(key=key, is_current=True)
        first = page["results"][0]
        assert (first["key"], first["revision"], first["qualification_version"]) == (
            key.pk,
            current.pk,
            key.qualification_version,
        )
        assert int(key.watermark) == watermark and current.value == value
        return key.pk, current.pk, key.qualification_version

    original = reconcile(version1, 10, 1)
    ingest(op, p, [candidate(p, "001", value=10, token=3)])
    version3, group3 = read_version(web, query)
    assert version3["input_version"] != version1["input_version"]
    assert reconcile(version3, 10, 3) == original
    assert check(csv_response(web, ticket1), 409) == {"code": "input_changed"}
    revisited = check(post(web, run, {}), 200)
    assert (revisited["state"], revisited["result"]["input_version"]) == (
        "current",
        version3["input_version"],
    )
    ticket3 = check(prepare_csv(web, group3), 201)
    ingest(op, p, [candidate(p, "001", value=20, token=2)])
    assert (
        Receipt.objects.filter(city_revision_id=original[1], source_token=2, outcome="late").count()
        == 1
    )
    late = check(post(web, run, {}), 200)
    assert (late["state"], late["result"]["input_version"]) == (
        "current",
        version3["input_version"],
    )
    assert reconcile(late["result"], 10, 3) == original
    _, rows = csv_rows(web, ticket3)
    assert [Decimal(r["value"]) for r in rows] == [Decimal(10), Decimal(20)]
    assert all(row["input_version"] == version3["input_version"] for row in rows)
    ingest(op, p, [candidate(p, "001", value=30, token=4)])
    changed = check(post(web, run, {}), 200)
    assert (
        changed["state"] == "data_changed"
        and changed["result"]["input_version"] != version3["input_version"]
    )
    assert reconcile(changed["result"], 30, 4)[1] != original[1]
    assert check(csv_response(web, ticket3), 409) == {"code": "input_changed"}


def test_v18_cleanup_expired_metadata(users):
    op, owner, _ = users
    web = login(owner)
    p = product("v18", "C")
    a = city(p)
    ingest(op, p, [candidate(p)])
    _, group = read_version(web, parent(p, [a]))
    ticket = check(prepare_csv(web, group), 201)
    current = check(prepare_csv(web, group), 201)
    saved = create_plan(web, parent(p, [a], method="statistics"))
    now = clock()
    ExportTicket.objects.filter(pk=ticket["id"]).update(
        created_at=now - timedelta(seconds=2), expires_at=now - timedelta(seconds=1)
    )
    SavedQuery.objects.filter(pk=saved["id"]).update(baseline_until=now - timedelta(seconds=1))
    metadata = check(web.get(EXPORTS + ticket["id"] + "/" + SCOPE), 200)
    assert metadata["id"] == ticket["id"] and metadata["kind"] == "detail"
    assert check(csv_response(web, ticket), 410) == {"code": "expired"}
    expire_research()
    assert check(web.get(EXPORTS + ticket["id"] + "/" + SCOPE), 404) == {"code": "not_found"}
    assert check(csv_response(web, ticket), 404) == {"code": "not_found"}
    assert csv_response(web, current).status_code == 200
    stored = SavedQuery.objects.get(pk=saved["id"])
    assert (stored.baseline, stored.baseline_basis, stored.baseline_until) == ("", [], None)
    assert stored.owner == owner and stored.title == saved["title"]
    rerun = check(post(web, SAVED + saved["id"] + "/run/" + SCOPE, {}), 200)
    assert rerun["state"] == "baseline_unavailable" and rerun["result"]["input_version"]


def test_private_lists_page_only_the_current_accounts_rows(users):
    op, owner, other = users
    web, peer = login(owner), login(other)
    p = product("private-pages", "C")
    target = city(p)
    ingest(op, p, [candidate(p)])
    query = parent(p, [target], method="statistics")
    _, group = read_version(web, parent(p, [target]))

    def create(path, client):
        if path == SAVED:
            return create_plan(client, query)["id"]
        return check(prepare_csv(client, group), 201)["id"]

    for path in (SAVED, EXPORTS):
        first, peer_id, second = create(path, web), create(path, peer), create(path, web)
        params = {"scope": "synthetic", "page_size": 1}
        page = check(web.get(path, params), 200)
        assert [row["id"] for row in page["results"]] == [second]
        cursor = page["page"]["next_cursor"]
        assert cursor
        rest = check(web.get(path, params | {"cursor": cursor}), 200)
        assert [row["id"] for row in rest["results"]] == [first]
        assert rest["page"]["next_cursor"] is None
        peer_page = check(peer.get(path, params), 200)
        assert [row["id"] for row in peer_page["results"]] == [peer_id]
        assert peer_page["page"]["next_cursor"] is None
        assert check(peer.get(path, params | {"cursor": cursor}), 400) == {"code": "invalid_cursor"}
        assert check(web.get(path, params | {"cursor": cursor, "scope": "formal"}), 400) == {
            "code": "invalid_cursor"
        }
        item = path + first + "/"
        if path == SAVED:
            assert check(post(peer, item + "run/" + SCOPE, {}), 404) == {"code": "not_found"}
            patch = {"intent_revision": 1, "title": "another title"}
            assert check(peer.patch(item + SCOPE, patch, content_type="application/json"), 404) == {
                "code": "not_found"
            }
        assert check(peer.delete(item + SCOPE), 404) == {"code": "not_found"}
        assert check(web.get(item + SCOPE), 200)["id"] == first


def test_export_rate_and_active_quota_are_separate_and_owner_scoped(users):
    op, owner, other = users
    web, peer = login(owner), login(other)
    p = product("private-quota", "C")
    target = city(p)
    ingest(op, p, [candidate(p)])
    _, group = read_version(web, parent(p, [target]))
    tickets = ExportTicket.objects.filter(owner=owner)
    for _ in range(research_exports.TICKET_RATE):
        check(prepare_csv(web, group), 201)
    assert check(prepare_csv(web, group), 429) == {"code": "rate_limited"}
    assert tickets.count() == research_exports.TICKET_RATE
    # Age issuance times in this disposable database, keeping the tickets active.
    for _ in range(research_exports.TICKET_LIMIT - research_exports.TICKET_RATE):
        tickets.update(created_at=clock() - timedelta(minutes=2))
        check(prepare_csv(web, group), 201)
    assert check(prepare_csv(web, group), 429) == {"code": "rate_limited"}
    assert tickets.count() == research_exports.TICKET_LIMIT
    check(prepare_csv(peer, group), 201)
    expired = tickets.order_by("created_at").first()
    tickets.filter(pk=expired.pk).update(expires_at=clock() - timedelta(seconds=1))
    check(prepare_csv(web, group), 201)


def reject(response, status=403, code="use_denied"):
    assert check(response, status) == {"code": code}
    assert "Content-Disposition" not in response


def test_export_prepare_cannot_probe_restricted_product_lock(users):
    op, owner, _ = users
    web = login(owner)
    p = product("preflight-restricted", "C")
    target = city(p)
    _, group = read_version(web, parent(p, [target]))
    Product.objects.filter(pk=p.pk).update(source_reference=None)
    missing = deepcopy(group)
    missing["selection"]["product"] += 10_000

    def responses():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_backend_pid()")
                reader_pid = cursor.fetchone()[0]
            return reader_pid, prepare_csv(web, group), prepare_csv(web, missing)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool, transaction.atomic():
        Product.objects.select_for_update().get(pk=p.pk)
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_backend_pid()")
            writer_pid = cursor.fetchone()[0]
        reader_pid, restricted, absent = pool.submit(responses).result(timeout=5)
        assert reader_pid != writer_pid
        reject(restricted)
        reject(absent)


def test_export_authorizes_every_group_before_compatibility_and_versions(users):
    op, owner, _ = users
    web = login(owner)
    allowed, restricted = product("preflight-allowed", "C"), product("preflight-denied", "C")
    a, b = city(allowed), city(restricted)
    _, visible = read_version(web, parent(allowed, [a]))
    _, hidden = read_version(web, parent(restricted, [b]))
    Product.objects.filter(pk=restricted.pk).update(source_reference=None)
    incompatible = deepcopy(visible)
    incompatible["selection"]["units"] = {"CO": "µg/m³"}
    reject(prepare_csv(web, incompatible), 422, "incompatible_series")
    for changed in (incompatible, visible | {"method_version": "old-method"}):
        reject(prepare_csv(web, changed, hidden))
        reject(prepare_csv(web, hidden, changed))


@pytest.mark.parametrize("field", ["format", "method", "compatibility"])
def test_export_download_prioritizes_current_use_over_frozen_versions(users, field):
    op, owner, other = users
    web, outsider = login(owner), login(other)
    allowed, expiring = product("download-allowed", "C"), product("download-denied", "C")
    a, b = city(allowed), city(expiring)
    ingest(op, allowed, [candidate(allowed, token=1)])
    ingest(op, expiring, [candidate(expiring, token=1)])
    _, first = read_version(web, parent(allowed, [a]))
    _, second = read_version(web, parent(expiring, [b]))
    tickets = [
        check(prepare_csv(web, *groups), 201) for groups in ((first, second), (second, first))
    ]
    for info in tickets:
        ticket = ExportTicket.objects.get(pk=info["id"])
        group = next(g for g in ticket.groups if g["selection"]["product"] == allowed.pk)
        if field == "format":
            ticket.format_version = "old-format"
        elif field == "method":
            group["method_version"] = "old-method"
        else:
            group["selection"]["units"] = {"CO": "µg/m³"}
        ticket.save(update_fields=["format_version", "groups"])
        if field == "compatibility":
            reject(csv_response(web, info), 422, "incompatible_series")
        else:
            reject(csv_response(web, info), 409, "method_changed")
        reject(csv_response(outsider, info), 404, "not_found")

    Product.objects.filter(pk=expiring.pk).update(source_reference=None)
    for info in tickets:
        assert ExportTicket.objects.get(pk=info["id"]).invalidated_at is None
        reject(csv_response(web, info))


@pytest.mark.parametrize("kind,width", [("detail", 24), ("aggregate", 25)])
def test_csv_v2_scope_in_downloaded_bytes(users, kind, width):
    op, owner, _ = users
    web = login(owner)
    p = product("neutral", "C")
    a = city(p)
    ingest(op, p, [candidate(p, value=1), candidate(p, at=START + HOUR, value=2)])
    query = parent(p, [a], method="detail" if kind == "detail" else "statistics")
    _, group = read_version(web, query)
    ticket = check(post(web, EXPORTS, {"kind": kind, "groups": [group]}), 201)
    download = web.get(f"{EXPORTS}{ticket['id']}/download/?scope=synthetic")
    assert download.status_code == 200, download.content
    rows = list(csv.reader(StringIO(download.content.decode("utf-8"))))
    assert rows[0][:3] == ["group", "data_scope", "source"]
    assert len(rows[0]) == width
    assert {tuple(row[:3]) for row in rows[1:]} == {("1", "synthetic", p.source.namespace)}
    reject(web.get(f"{EXPORTS}{ticket['id']}/download/?scope=formal"), 404, "not_found")
    persisted = ExportTicket.objects.get(pk=ticket["id"])
    assert persisted.format_version == "s05.csv.v2"
    assert (len(download.content), len(rows) - 1, sha256(download.content).hexdigest()) == (
        persisted.byte_count,
        persisted.row_count,
        persisted.data_sha256,
    )


def test_csv_scope_column_cannot_be_deselected(users):
    op, owner, _ = users
    web = login(owner)
    p = product("csv-field-grants", "C")
    a = city(p)
    ingest(op, p, [candidate(p)])
    _, group = read_version(web, parent(p, [a]))
    ticket = check(prepare_csv(web, group, fields=["qualification_version"]), 201)
    _, rows = csv_rows(web, ticket)
    assert {row["data_scope"] for row in rows} == {"synthetic"}


def test_retained_legacy_csv_expires_by_format(users):
    op, owner, other = users
    web, outsider = login(owner), login(other)
    p = product("csv-v1", "C")
    a = city(p)
    ingest(op, p, [candidate(p)])
    _, group = read_version(web, parent(p, [a]))
    ticket = check(prepare_csv(web, group), 201)
    old = ExportTicket.objects.get(pk=ticket["id"])
    old.format_version = "s05.csv.v1"
    old.fields.remove("data_scope")
    old.save(update_fields=["format_version", "fields"])
    for client, status, code in ((web, 409, "method_changed"), (outsider, 404, "not_found")):
        response = csv_response(client, ticket)
        assert (response.status_code, response.json()) == (status, {"code": code})
        assert "Content-Disposition" not in response.headers


def test_v4_legacy_csv_metadata_survives_migration_without_reading_data(users, monkeypatch):
    _, owner, other = users
    p = product("legacy-csv-upgrade", "C")
    target = city(p)
    Product.objects.filter(pk=p.pk).update(source_reference=None)
    spec = research_exports.parse_spec(parent(p, [target]))
    assert spec.method_version == "s05.v1"
    executor = MigrationExecutor(connection)
    leaves = executor.loader.graph.leaf_nodes()
    tickets = []
    try:
        legacy = executor.migrate([("observations", "0024_station_identity_source")]).apps
        old_tickets = legacy.get_model("accounts", "ExportTicket")
        web, stale_session, outsider = login(owner), login(owner), login(other)
        now = clock()
        for version in ("s05.csv.v1", "s05.csv.v2"):
            fields = list(research_exports.DETAIL_REQUIRED)
            if version == "s05.csv.v1":
                fields.remove("data_scope")
            for expired in (False, True):
                row = old_tickets.objects.create(
                    owner_id=owner.pk,
                    synthetic_scope=True,
                    kind="detail",
                    format_version=version,
                    groups=[spec.canonical],
                    fields=fields,
                    basis=[{"product": p.pk, "operation": "export", "ids": [1]}],
                    input_versions=["1" * 64],
                    projection_signature="2" * 64,
                    data_sha256="3" * 64,
                    row_count=1,
                    byte_count=100,
                    created_at=now - timedelta(minutes=5),
                    expires_at=now + timedelta(minutes=-1 if expired else 10),
                )
                row.products.add(p.pk)
                tickets.append((row.pk, expired))
        before = list(old_tickets.objects.order_by("pk").values())
    finally:
        MigrationExecutor(connection).migrate(leaves)

    assert list(ExportTicket.objects.order_by("pk").values()) == before
    assert check(web.get("/api/v1/me/"), 200)["username"] == owner.username

    def forbidden(*args, **kwargs):
        pytest.fail("Legacy downloads must not parse, authorize, or recompute any inputs")

    for fn in ("frozen_specs", "export_accesses", "lock_dependencies", "materialize"):
        monkeypatch.setattr(research_exports, fn, forbidden)

    for pk, expired in tickets:
        path = f"{EXPORTS}{pk}/download/"
        status, code = (410, "expired") if expired else (409, "method_changed")
        reject(web.get(path + SCOPE), status, code)
        reject(web.get(path), 404, "not_found")
        reject(outsider.get(path + SCOPE), 404, "not_found")

    AccountState.objects.update_or_create(user=owner, defaults={"session_generation": 1})
    for pk, _ in tickets:
        reject(stale_session.get(f"{EXPORTS}{pk}/download/{SCOPE}"), 403, "not_authenticated")


def test_csv_no_data_and_invalid_group_combinations_leave_no_ticket(users):
    op, owner, _ = users
    web = login(owner)
    p = product("no-data", "C")
    a = city(p)
    _, group = read_version(web, parent(p, [a]))
    assert check(prepare_csv(web, group), 200) == {"state": "no_data"}
    formal = group | {"selection": group["selection"] | {"scope": "formal"}}
    for groups, kind, code in (
        ([group, formal], "detail", "invalid_request"),
        ([group, group], "detail", "invalid_request"),
        ([group] * 3, "detail", "query_too_large"),
        ([group], "summary", "invalid_request"),
    ):
        assert check(prepare_csv(web, *groups, kind=kind), 400) == {"code": code}
    assert not ExportTicket.objects.exists()
