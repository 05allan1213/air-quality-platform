#!/usr/bin/env python3
"""Exercise A01 acquisition and the published hourly API with a loopback F source."""

import json
import os
import secrets
import shutil
import subprocess
import sys
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from unittest.mock import patch
from urllib.parse import urlencode
from uuid import uuid4
from wsgiref.simple_server import make_server
from zoneinfo import ZoneInfo

from s01_runtime import ROOT, Client, wait_for
from s06_guard import IsolationError, require
from s06_runtime import QuietHTTP, Runtime
from s07_host_guard import check_broker, check_database, check_environment, check_process_network
from s07_startup_checks import (
    LEGACY_DISPOSE,
    archive_state,
    check_archived_writes,
    connect,
    wait_legacy_dispose,
)
from s08_schedule_runtime_cases import advance, setup_application
from verify_s07_host import (
    cluster,
    environment,
    freeze_source,
    inventory,
    make_root,
    sandbox_command,
)

A01 = "/CityData/GetAllCityRealTimeAQIModels"
API = "/api/v1/overview/national/"
RUNS = "/api/v1/admin/collection-runs/"
ZONE = ZoneInfo("Asia/Shanghai")
HOUR = timedelta(hours=1)
STANDARD = "HJ633-2026"
CITIES = ("110000", "990002", "990003")
REFERENCE_VERSION = "r0810-l-f-v1"
LIMITS = dict(min_interval_seconds=0, period_seconds=60, max_requests=4, max_concurrent=1)


def application(env, root):
    queues, clock_patch = setup_application(env, root)
    from django.conf import settings

    settings.S03_FIXTURE_HTTP = False
    settings.CNEMC_FIXTURE_HTTP = True
    return queues + ".run", clock_patch


@contextmanager
def running(server):
    with server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join(3)
            require(not thread.is_alive(), "loopback_thread_remaining")


def packet(stamp, readings):
    return [
        {
            "Area": "北京市" if code == CITIES[0] else f"Fixture {code}",
            "CityCode": code,
            "TimePoint": stamp.astimezone(ZONE).replace(tzinfo=None).isoformat(),
            "AQI": aqi,
        }
        for code, aqi in readings
    ]


def origin(packages, events):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            valid = (
                self.path == A01
                and self.headers.get("Accept") == "application/json"
                and self.headers.get("X-S03-Target") is None
                and len(events) < len(packages)
            )
            events.append(
                {"method": "GET", "path_matches": self.path == A01, "status": 200 if valid else 404}
            )
            if not valid:
                self.send_error(404)
                return
            payload = json.dumps(packages[len(events) - 1]).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_args):
            pass

    return running(ThreadingHTTPServer(("127.0.0.1", 0), Handler))


def worker(env, port):
    from celery.signals import task_postrun

    network_env = {key: value for key, value in env.items() if key != "DJANGO_SETTINGS_MODULE"}
    root = check_environment(network_env)
    check_process_network(env["S06_HOST_NET_NS"])
    check_database(network_env, empty=False)
    check_broker(network_env, empty=False)
    require(1024 <= port <= 65535, "origin_port")
    queue, clock_patch = application(env, root)
    from collection.adapters import transport
    from config.celery import app

    class FixtureClock(datetime):
        @classmethod
        def now(cls, tz=None):
            offset = float((root / "stage" / "clock.offset").read_text())
            return datetime.now(tz) + timedelta(seconds=offset)

    @task_postrun.connect(weak=False)
    def record(task_id, task, state, **_kwargs):
        if task.name == "collection.execute_run":
            with (root / "stage" / "a01-workers.jsonl").open("a") as out:
                out.write(json.dumps({"task_id": task_id, "state": state}) + "\n")

    transport.ORIGIN = f"http://127.0.0.1:{port}"
    with clock_patch, patch.object(transport, "datetime", FixtureClock):
        app.worker_main(
            [
                "worker",
                "-l",
                "WARNING",
                "--pool",
                "solo",
                "-Q",
                queue,
                "-n",
                "worker@" + env["AQ_INSTANCE_ID"],
                "--without-gossip",
                "--without-mingle",
                "--prefetch-multiplier",
                "1",
            ]
        )


def seed(first, second):
    from collection.registration import install
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Permission
    from django.db.models import Q
    from observations.models import CityIdentifier, Product

    credentials = [
        (f"r0810-l-{role}", secrets.token_urlsafe(24)) for role in ("operator", "reader")
    ]
    users = get_user_model().objects
    operator = users.create_user(credentials[0][0], password=credentials[0][1])
    users.create_user(credentials[1][0], password=credentials[1][1])
    permissions = {"manage_collection", "run_collection", "review_observation"}
    operator.user_permissions.set(
        Permission.objects.filter(
            Q(content_type__app_label="observations", codename__in=permissions)
            | Q(content_type__app_label="accounts", codename="diagnose_operations")
        )
    )
    require(
        not operator.is_superuser
        and operator.get_all_permissions()
        == {f"observations.{name}" for name in permissions} | {"accounts.diagnose_operations"},
        "operator_permissions",
    )
    product_code = "city-list-hour"
    manifest = {
        "namespace": "cnemc.fixture",
        "collection_limits": LIMITS,
        "products": [
            {
                "code": product_code,
                "evidence": "Authored F packet definitions",
                "attribution": "08.10 authored F",
                "source_reference": {
                    "dataset": "Loopback A01 fixture",
                    "version": REFERENCE_VERSION,
                },
            }
        ],
        "jobs": [
            {
                "product": product_code,
                "executor": operator.pk,
                "selection": {"mode": "all"},
                "standard": {
                    "series": STANDARD,
                    "basis": "source_stated",
                    "evidence": "Authored F package definition",
                    "from": first.astimezone(ZONE).date().isoformat(),
                    "until": (second.astimezone(ZONE).date() + timedelta(days=1)).isoformat(),
                },
            }
        ],
    }
    ids = install(operator.pk, manifest)
    product = Product.objects.get(pk=ids["products"][product_code])
    require(product.source_reference.version == REFERENCE_VERSION, "product_reference")
    require(not CityIdentifier.objects.filter(source=product.source).exists(), "not_empty_catalog")
    return product, ids["jobs"][0], credentials


def sql_oracle(product, runs):
    from django.db import connection, transaction

    with transaction.atomic(), connection.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cur.execute(
            """
            SELECT k.observed_at_utc, k.city_id, k.object_code, city.name, v.id, v.value,
                   sr.version, r.id
            FROM observations_cityobservation AS k
            JOIN observations_city AS city ON city.id = k.city_id
            JOIN observations_cityidentifier AS ident
              ON ident.city_id = k.city_id AND ident.source_id = city.source_id
              AND ident.kind = 'code' AND ident.code = k.object_code
              AND ident.active_period @> k.observed_at_utc
            JOIN observations_cityrevision AS v ON v.key_id = k.id
            JOIN observations_receipt AS receipt ON receipt.city_revision_id = v.id
            JOIN observations_batch AS b ON b.id = receipt.batch_id AND b.product_id = k.product_id
            JOIN collection_runitem AS item
              ON item.id = receipt.collection_item_id AND item.object_code = k.object_code
              AND item.indicator = k.indicator AND item.observed_at = k.observed_at_utc
            JOIN collection_run AS r ON r.id = item.run_id AND r.batch_id = b.id
            JOIN collection_workwindow AS w ON w.id = r.window_id AND w.id = item.window_id
            JOIN observations_sourcereference AS sr
              ON sr.id = b.source_reference_id AND sr.id = r.source_reference_id
              AND sr.source_id = city.source_id
            WHERE k.product_id = %s AND r.id = ANY(%s) AND r.endpoint = 'A01'
              AND r.status = 'finished' AND r.deliveries = 1 AND r.request_state = 'responded'
              AND w.product_id = k.product_id AND k.observed_at_utc = w.target_start
              AND w.expected IS NULL AND item.accepted AND receipt.outcome = 'first'
              AND k.indicator = 'AQI' AND k.standard_series = %s AND NOT k.disputed
              AND NOT k.retired AND v.is_current AND v.quality = 'valid' AND v.unit = '1'
            ORDER BY k.observed_at_utc, k.city_id
            """,
            [product.pk, runs, STANDARD],
        )
        cities = cur.fetchall()
        cur.execute(
            """
            SELECT observed_at_utc, count(DISTINCT city_id) FILTER (WHERE value BETWEEN 0 AND 100),
                   count(DISTINCT city_id)
              FROM observations_cityobservation AS k
              JOIN observations_cityrevision AS v ON v.key_id = k.id
             WHERE k.product_id = %s AND k.indicator = 'AQI' AND k.standard_series = %s
               AND NOT k.disputed AND NOT k.retired AND v.is_current AND v.quality = 'valid'
               AND v.unit = '1' AND v.value BETWEEN 0 AND 500
             GROUP BY observed_at_utc ORDER BY observed_at_utc
            """,
            [product.pk, STANDARD],
        )
        totals = cur.fetchall()
        cur.execute(
            "SELECT code, city_id FROM observations_cityidentifier "
            "WHERE source_id = %s AND kind = 'code' ORDER BY code",
            [product.source_id],
        )
        catalog = cur.fetchall()
        cur.execute(
            "SELECT count(*) FROM observations_receipt AS receipt "
            "JOIN observations_batch AS batch ON batch.id = receipt.batch_id "
            "WHERE batch.product_id = %s",
            [product.pk],
        )
        require(cur.fetchone()[0] == len(cities), "extra_observation_receipts")
        cur.execute(
            "SELECT run_id, code, scope->>'source_rows' FROM observations_qualityissue "
            "WHERE product_id = %s ORDER BY run_id, code",
            [product.pk],
        )
        issues = cur.fetchall()
        cur.execute(
            "SELECT count(*) FROM observations_usegrant WHERE product_id = %s", [product.pk]
        )
        require(cur.fetchone()[0] == 0, "unexpected_usegrant")
    return cities, totals, catalog, issues


def page_national(reader, product, first, sql_rows):
    params = {
        "product": product.pk,
        "scope": "synthetic",
        "standard_series": STANDARD,
        "at": first.isoformat(),
        "page_size": 1,
    }
    items = []
    pages = []
    for _ in range(len(sql_rows)):
        status, response = reader.call(API + "?" + urlencode(params))
        pages.append(status)
        require(status == 200, f"list_http_{status}_{response.get('code', '')}")
        require(
            response["state"] == "ok"
            and response["synthetic"] is True
            and datetime.fromisoformat(response["snapshot_at"]) == first
            and len(response["results"]) == 1,
            "list_page",
        )
        row = response["results"][0]
        require(len(row["series"]) == 1, "list_series")
        point = row["series"][0]
        items.append((row["city"], row["name"], point["revision"], Decimal(point["value"])))
        params["cursor"] = response["page"]["next_cursor"]
        if not params["cursor"]:
            break
    require(not params["cursor"] and items == sql_rows, "national_pagination_vs_sql")
    return {"statuses": pages, "city_ids": [item[0] for item in items]}


def check_map_and_exact(reader, product, first, cities):
    from django.db import connection

    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT DISTINCT c.city_id, c.map_place_id FROM observations_cityidentifier c
            JOIN observations_cityobservation k ON k.city_id = c.city_id AND k.object_code=c.code
            WHERE k.product_id=%s AND k.observed_at_utc=%s AND c.active_period @> k.observed_at_utc
            AND c.map_valid_from <= k.observed_at_utc AND c.map_place_id <> ''
            ORDER BY c.city_id
        """,
            [product.pk, first],
        )
        mapped = cur.fetchall()
    params = dict(
        product=product.pk,
        scope="synthetic",
        at=first.isoformat(),
        page_size=1,
        home=1,
        map_limit=400,
        map_version="points-v1",
    )
    status, page = reader.call(API + "?" + urlencode(params))
    require(status == 200 and page.get("map", {}).get("state") == "ok", "map_response")
    observed = [r for r in cities if r[0] == first]
    coverage = dict(
        observed=len(observed),
        mapped=len(mapped),
        unlocated=len(observed) - len(mapped),
        truncated=0,
    )
    points = page["map"]["items"]
    require(
        page["map"]["coverage"] == coverage == dict(observed=2, mapped=1, unlocated=1, truncated=0)
        and [(r["city"], r["place_id"]) for r in points] == mapped
        and (points[0]["longitude"], points[0]["latitude"]) == (116.394201, 39.90172)
        and points[0]["series"][0]["revision"] == observed[0][4],
        "map_sql_snapshot",
    )
    exact = dict(
        product=product.pk,
        scope="synthetic",
        city=observed[0][1],
        indicator="AQI",
        report_kind="hourly",
        window_definition="hourly_label_unspecified",
        standard_series=STANDARD,
        observed_at=first.isoformat(),
    )
    status, point = reader.call("/api/v1/observations/current/?" + urlencode(exact))
    require(
        status == 200
        and point["count"] == 1
        and point["results"][0]["revision_id"] == observed[0][4]
        and Decimal(point["results"][0]["value"]) == observed[0][5]
        and point["attribution"] == "08.10 authored F",
        "exact_vs_sql",
    )
    status, catalog = reader.call(
        "/api/v1/catalog/objects/?"
        + urlencode(dict(product=product.pk, scope="synthetic", at=first.isoformat()))
    )
    require(
        status == 200 and {r["city"] for r in catalog["results"]} == {r[1] for r in observed},
        "discovery_vs_sql",
    )
    return {
        "map_coverage": coverage,
        "point_revision": points[0]["series"][0]["revision"],
        "exact_revision": point["results"][0]["revision_id"],
        "discovered_cities": len(catalog["results"]),
    }


def check_legacy_cleanup(runtime, queue, product, first, runs):
    from config.celery import app
    from observations.models import City, CityIdentifier, Product
    from psycopg.types.range import Range

    legacy = Product.objects.create(
        source=product.source,
        code="city-live-hour",
        level="city",
        shape="C",
        family="F",
        synthetic=True,
    )
    old_city = City.objects.create(source=product.source, name="Old F", geography="999998")
    identifier = CityIdentifier.objects.create(
        source=product.source,
        city=old_city,
        code="999998",
        evidence="Older F directory",
        active_period=Range(first, None, "[)"),
    )
    before = sql_oracle(product, runs)
    with connect(os.environ, write=True) as db:
        archived = archive_state(db)
        app.send_task(LEGACY_DISPOSE, args=[legacy.pk], queue=queue, retry=False)
        log = runtime.stderr["worker"]
        wait_legacy_dispose(lambda: os.pread(log.fileno(), 262144, 0).decode(errors="replace"))
        runtime.check_process(runtime.children["worker"])
        rejected = check_archived_writes(db)
        require(archive_state(db) == archived, "archived_source_control_changed")
    require(sql_oracle(product, runs) == before, "shared_source_disposition")
    require(CityIdentifier.objects.filter(pk=identifier.pk).exists(), "legacy_identity_deleted")
    return {
        "legacy_task_rejected": True,
        "archive_writes_rejected": rejected,
        "archive_unchanged": True,
        "legacy_city_identity_preserved": True,
        "a01_keys_preserved": len(before[0]),
        "a01_issues_preserved": len(before[3]),
    }


def check_source_switch(operator, reader, product, first, runs):
    """Inject mixed material in this disposable window after exercising the real writer."""
    from collection.models import Run, RunItem
    from collection.queries import read_window
    from django.contrib.auth import get_user_model
    from observations.models import Batch, Product, Receipt, SourceReference
    from observations.policy import Denied

    def get(path, **params):
        status, body = reader.call(
            path + "?" + urlencode(dict(product=product.pk, scope="synthetic", **params))
        )
        code = body.get("code") if isinstance(body, dict) else None
        require(status == 200, f"source_switch_{path.rstrip('/')}_{status}_{code}")
        return body

    run = Run.objects.get(pk=runs[0])
    source = run.source_reference
    origin = run.batch.receipts.get(
        city_revision__key__object_code=CITIES[0], city_revision__key__indicator="AQI"
    )
    cell = origin.collection_item
    exact = dict(
        city=origin.city_revision.key.city_id,
        indicator="AQI",
        report_kind="hourly",
        standard_series=STANDARD,
        observed_at=first.isoformat(),
        window_definition="hourly_label_unspecified",
    )

    def view(expect_beijing):
        page = get(API, at=first.isoformat(), home=1, map_limit=400, map_version="points-v1")
        points = {row["city"]: row["series"][0] for row in page["results"]}
        city = exact["city"]
        present = int(expect_beijing)
        require(
            len(points) == 1 + present and (city in points) == expect_beijing, "source_switch_list"
        )
        require(len(page["map"]["items"]) == present, "source_switch_map")
        slot = get(
            API + "hourly/",
            start=first.isoformat(),
            end=(first + HOUR).isoformat(),
            standard_series=STANDARD,
        )["points"][0]
        require((slot["good"], slot["comparable"]) == (present, 1 + present), "source_switch_share")
        point = get("/api/v1/observations/current/", **exact)
        require(point["count"] == present, "source_switch_exact")
        if expect_beijing:
            require(
                point["attribution"] == points[city]["attribution"] == source.credit
                and points[city]["source_event"] == "responded"
                and slot["rights_attributions"] == [source.credit],
                "source_switch_credit_or_event",
            )
            return points[city]["source_event_at"]

    event_at = view(True)
    other = SourceReference.objects.create(
        source=product.source,
        dataset="Scoped old F sample",
        version="exact-only",
        source_url="https://example.invalid/fixture",
        checked_on=first.date(),
        credit="Other sample",
        use_basis="Authored counterexample",
        scope="Exact legacy sample only",
        restrictions="Not A01 publication material",
    )

    def ledger(visible):
        filters = dict(object_code=cell.object_code, indicator=cell.indicator)
        window_path = f"/api/v1/admin/collection-windows/{run.window_id}/?{urlencode(filters)}"
        status, detail = operator.call(window_path)
        require(status == 200 and detail["result"] == run.window.result, "pure_window_http")
        require(
            any(entry["id"] == origin.pk for entry in detail["receipts"]),
            "origin_receipt_not_reviewable",
        )
        local_date = first.astimezone(ZONE).date()
        trends_path = "/api/v1/admin/operations/trends/?" + urlencode(
            dict(
                filters,
                product=product.pk,
                scope="synthetic",
                start=local_date.isoformat(),
                end=(local_date + timedelta(days=1)).isoformat(),
            )
        )
        status, trends = operator.call(trends_path)
        require(status == 200, "pure_window_trends_http")
        bucket = trends["buckets"][0]
        # A second clean window on the same local day can add its own first observation.
        additional = sum(
            Run.objects.get(pk=pk).window.target_start.astimezone(ZONE).date() == local_date
            for pk in runs[1:]
        )
        require(
            (detail["coverage"]["O"], detail["coverage"]["V"]) == (1, visible)
            and (bucket["coverage"]["O"], bucket["coverage"]["V"])
            == (1 + additional, visible + additional)
            and bucket["first_observation_window_rate"]["numerator"] == visible + additional,
            "pure_window_attributed_coverage",
        )

    ledger(1)
    other_product = Product.objects.get(source=product.source, code="city-live-hour")
    for target in (product, other_product):
        batch = Batch.objects.create(
            product=target, profile="r0810-injected", source_reference=other
        )
        extra = Receipt.objects.create(
            batch=batch,
            city_revision=origin.city_revision,
            ordinal=1,
            rule_version=1,
            outcome="first",
        )
        view(False)
        ledger(0)
        extra.outcome = "duplicate"
        extra.save(update_fields=["outcome"])
        require(view(True) == event_at, "duplicate_claimed_origin")
        ledger(1)

    product.source_reference = other
    product.save(update_fields=["source_reference"])
    bad = Run.objects.create(
        window_id=run.window_id,
        job_id=run.job_id,
        actor_id=run.actor_id,
        executor_id=run.executor_id,
        reason="review",
        status="failed",
        request_state="responded",
        endpoint="A01",
        reserved_at=run.finished_at,
        finished_at=run.finished_at + timedelta(seconds=1),
        error_code="upstream_rate_limited",
        source_reference=other,
    )
    RunItem.objects.create(
        run=bad,
        window_id=run.window_id,
        item_key=cell.item_key,
        object_code=cell.object_code,
        observed_at=cell.observed_at,
        indicator=cell.indicator,
        generation=1,
        owner=uuid4(),
        status="absent",
    )
    require(view(True) == event_at, "scoped_run_replaced_source_event")
    reviewer = get_user_model().objects.create_superuser("r0810-scope-review")
    for filters in ({}, {"run": str(run.pk)}):
        detail = read_window(reviewer.pk, run.window_id, filters)
        require(
            [r["id"] for r in detail["runs"]] == [run.pk]
            and detail["result"] is None
            and detail["coverage"]["E"] is None
            and all(row["run_id"] == run.pk for row in detail["items"]),
            "mixed_window_ledger",
        )
    try:
        read_window(reviewer.pk, run.window_id, {"run": str(bad.pk)})
    except Denied:
        pass
    else:
        raise AssertionError("restricted_run_visible")
    return {
        "same_window": True,
        "eligible_run_visible": True,
        "excluded_run_hidden": True,
        "same_and_cross_product_ambiguity_hidden": True,
        "authenticated_pure_window_and_trends": {
            "O_preserved": True,
            "V_excludes_ambiguity": True,
            "first_observation_excludes_ambiguity": True,
            "original_receipt_preserved": True,
        },
        "duplicate_preserves_credit": True,
    }


def verify(root, runtime, queue, evidence):
    from collection.models import Run, WorkWindow
    from config.celery import app
    from django.core.wsgi import get_wsgi_application
    from s03_runtime import job_control

    first = datetime.now(UTC).replace(minute=0, second=0, microsecond=0) + HOUR
    second = first + 2 * HOUR
    product, job, credentials = seed(first, second)
    advance(root, first + timedelta(minutes=10))
    events = evidence["origin_requests"] = []
    first_packet = packet(first, [(CITIES[0], 43), (CITIES[1], 130), (CITIES[2], 30)])
    conflict = first_packet[-1] | {"Area": "Different name for the same code"}
    bad_code = first_packet[0] | {"CityCode": "123"}
    payloads = [first_packet + [conflict, 42, bad_code], packet(second, [(CITIES[0], 70)])]
    with (
        origin(payloads, events) as origin_port,
        running(
            make_server("127.0.0.1", 0, get_wsgi_application(), handler_class=QuietHTTP)
        ) as web_port,
    ):
        runtime.start("worker", sys.executable, __file__, "_worker", str(origin_port))

        def subscribed():
            runtime.check_process(runtime.children["worker"])
            with app.connection_for_write() as broker:
                reply = app.control.inspect(
                    destination=[runtime.node], timeout=1, connection=broker
                ).active_queues()
            return reply and [q["name"] for q in reply.get(runtime.node, ())] == [queue]

        wait_for("08.10 Celery subscription", subscribed, seconds=15)
        operator, reader = [
            Client(f"http://127.0.0.1:{web_port}").login(*entry) for entry in credentials
        ]
        status, resumed = job_control(operator, job, "resume")
        require(
            status == 200 and resumed["enabled"], f"job_resume_{status}_{resumed.get('code', '')}"
        )
        runs = []
        for stamp in (first, second):
            advance(root, stamp + timedelta(minutes=10))
            request = {
                "job": job,
                "target": stamp.isoformat(),
                "request_id": str(uuid4()),
                "reason": "manual",
            }
            status, dispatch = operator.call(RUNS, request)
            require(status == 202, f"run_http_{status}_{dispatch.get('code', '')}")

            def settled(run_id=dispatch["run_id"]):
                run = Run.objects.get(pk=run_id)
                return run if run.status not in {"pending", "running"} else None

            run = wait_for("A01 worker write", settled, seconds=25)
            require(run.status == "finished", f"run_{run.status}_{run.error_code}")
            runs.append(run.pk)
            if stamp == first:
                status, repeated = operator.call(RUNS, request)
                require(
                    status == 202 and repeated["run_id"] == str(run.pk), "request_replay_identity"
                )
                duplicate = app.send_task("collection.execute_run", args=[str(run.pk)], queue=queue)

                def observed_duplicate(task_id=duplicate.id):
                    path = root / "stage" / "a01-workers.jsonl"
                    if path.exists():
                        rows = [json.loads(line) for line in path.read_text().splitlines()]
                        return {"task_id": task_id, "state": "SUCCESS"} in rows
                    return False

                wait_for("same publication Celery redelivery", observed_duplicate, seconds=15)
                require(len(events) == 1, "redelivery_fetched_again")
                evidence["replay"] = {
                    "same_request_id": True,
                    "worker_observed": True,
                    "extra_fetches": 0,
                }
        require(len(events) == 2 and all(r["status"] == 200 for r in events), "origin_requests")
        require(Run.objects.count() == 2 and WorkWindow.objects.count() == 2, "business_windows")
        evidence["run_ids"] = list(map(str, runs))
        cities, totals, catalog, issues = sql_oracle(product, runs)
        require(totals == [(first, 1, 2), (second, 1, 1)], "hourly_sql_totals")
        require(
            {(row[0], row[2], row[5]) for row in cities}
            == {(first, CITIES[0], 43), (first, CITIES[1], 130), (second, CITIES[0], 70)}
            and len(cities) == 3
            and all(row[6] == REFERENCE_VERSION for row in cities),
            "sql_identity_and_lineage",
        )
        require(
            [code for code, _ in catalog] == list(CITIES[:2])
            and all(dict(catalog)[row[2]] == row[1] for row in cities),
            "catalog_contains_only_verified_codes",
        )
        issue_rows = {
            (run_id, code): tuple(json.loads(ordinals)) if ordinals else ()
            for run_id, code, ordinals in issues
        }
        evidence["quality_issues"] = [
            {"run_id": str(run_id), "code": code, "source_rows": list(ordinals)}
            for (run_id, code), ordinals in issue_rows.items()
        ]
        require(
            issue_rows.get((runs[0], "invalid_row")) == (5,)
            and issue_rows.get((runs[0], "invalid_city_code")) == (6,)
            and issue_rows.get((runs[0], "city_identity_conflict")) == (3, 4),
            "row_quality_issues",
        )
        evidence["sql"] = {
            "hourly": [
                dict(at=at.isoformat(), good=good, comparable=total) for at, good, total in totals
            ],
            "valid_city_rows": len(cities),
            "city_codes": [code for code, _ in catalog],
            "per_receipt_source_version": [row[6] for row in cities],
            "usegrant_count": 0,
        }
        evidence["map_and_reads"] = check_map_and_exact(reader, product, first, cities)
        evidence["cleanup_isolation"] = check_legacy_cleanup(runtime, queue, product, first, runs)
        evidence["pagination"] = page_national(
            reader,
            product,
            first,
            [(row[1], row[3], row[4], row[5]) for row in cities if row[0] == first],
        )
        url = (
            API
            + "hourly/?"
            + urlencode(
                dict(
                    product=product.pk,
                    scope="synthetic",
                    standard_series=STANDARD,
                    start=first.isoformat(),
                    end=(second + HOUR).isoformat(),
                )
            )
        )
        status, series = reader.call(url)
        require(status == 200, f"series_http_{status}_{series.get('code', '')}")
        require(series["synthetic"] is True, "series_provenance")
        expected = [
            (first, "ok", 1, 2, 0.5, None, "unknown"),
            (first + HOUR, "no_data", 0, 0, None, None, "unknown"),
            (second, "ok", 1, 1, 1.0, None, "unknown"),
        ]
        require(
            [
                (
                    datetime.fromisoformat(p["at"]),
                    p["state"],
                    p["good"],
                    p["comparable"],
                    p["ratio"],
                    p["expected"],
                    p["coverage"],
                )
                for p in series["points"]
            ]
            == expected,
            "series_points",
        )
        evidence["hourly"] = {
            "status": status,
            "method": series["method"],
            "points": series["points"],
        }
        evidence["source_switch"] = check_source_switch(operator, reader, product, first, runs)


def sandbox(env):
    root = check_environment(env)
    evidence = {"status": "FAIL", "network": check_process_network(env["S06_HOST_NET_NS"])}
    evidence["database"] = check_database(env, empty=True)
    env["S06_RUN"] = env["AQ_INSTANCE_ID"]
    runtime = Runtime(root)
    try:
        from django.core.management import call_command

        with runtime.managed():
            from verify_s07_host import start_broker

            start_broker(runtime, env)
            evidence["broker"] = check_broker(env, empty=True)
            queue, clock_patch = application(env, root)
            call_command("migrate", verbosity=0, interactive=False)
            with clock_patch:
                verify(root, runtime, queue, evidence)
        evidence["status"] = "PASS"
    except (AssertionError, IsolationError, OSError, subprocess.SubprocessError) as exc:
        evidence["error"] = (
            str(exc) if isinstance(exc, (AssertionError, IsolationError)) else type(exc).__name__
        )
    finally:
        evidence["lifecycle"] = runtime.lifecycle
        evidence["remaining_processes"] = len(runtime.children)
        (root / "V01" / "l-chain.json").write_text(json.dumps(evidence, indent=2) + "\n")
    return int(evidence["status"] != "PASS")


def host():
    run = f"s07-b-{secrets.token_hex(6)}"
    root = make_root(run)
    env = environment(run, root)
    receipt = {
        "run": run,
        "scope": "08.10-A01-chain",
        "origin": "F",
        "status": "FAIL",
        "rejections": [],
    }
    print(root.relative_to(ROOT), flush=True)
    try:
        require(not any(inventory(run).values()), "run_exists")
        with freeze_source(root) as (snapshot, digest), cluster(env, receipt):
            receipt["source_sha256"] = digest
            args = sandbox_command(env, snapshot, "guard")[:-3] + [__file__, "_sandbox"]
            receipt["sandbox_exit"] = subprocess.run(
                args, cwd=ROOT, env=env, check=False, timeout=100
            ).returncode
            evidence = root / "V01" / "l-chain.json"
            if evidence.exists():
                receipt["sandbox"] = json.loads(evidence.read_text())
            require(receipt["sandbox_exit"] == 0, "sandbox_exit")
    except (IsolationError, OSError, subprocess.SubprocessError) as exc:
        receipt["error"] = str(exc) if isinstance(exc, IsolationError) else type(exc).__name__
    finally:
        receipt["remaining_resources"] = inventory(run)
        for name in ("pg", "broker", "stage"):
            path = root / name
            require(path.resolve(strict=True) == path and path.is_dir(), "cleanup_path")
            shutil.rmtree(path)
        receipt["cleanup"] = not any(receipt["remaining_resources"].values())
        if receipt.get("sandbox", {}).get("status") == "PASS" and receipt["cleanup"]:
            receipt["status"] = "PASS"
        (root / "V01" / "result.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(f"08.10 A01 {receipt['status']} {run}")
    return int(receipt["status"] != "PASS")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        raise SystemExit(host())
    if sys.argv[1:] == ["_sandbox"]:
        raise SystemExit(sandbox(os.environ))
    if len(sys.argv) == 3 and sys.argv[1] == "_worker":
        raise SystemExit(worker(os.environ, int(sys.argv[2])))
    raise SystemExit("invalid runtime entry point")
