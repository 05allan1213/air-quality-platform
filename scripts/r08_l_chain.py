#!/usr/bin/env python3
"""Exercise A01 acquisition and the published hourly API with a loopback F source."""

import json
import os
import secrets
import shutil
import subprocess
import sys
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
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
API = "/api/v1/overview/national/hourly/"
ZONE = ZoneInfo("Asia/Shanghai")
HOUR = timedelta(hours=1)
STANDARD = "HJ633-2026"
CITIES = ("990001", "990002")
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
            "Area": f"Fixture {code}",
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
    from observations.policy import OPERATIONS, REQUIRED

    credentials = [(f"r08-l-{role}", secrets.token_urlsafe(24)) for role in ("operator", "reader")]
    users = get_user_model().objects
    operator = users.create_superuser(credentials[0][0], password=credentials[0][1])
    users.create_user(credentials[1][0], password=credentials[1][1])
    product_code = "city-list-hour"
    grants = []
    for use, fields in (
        ("acquire_online", {"*"}),
        ("retain_normalized", {"*"}),
        ("process_local", REQUIRED | {"overview_summary", "national_hourly_share"}),
        (
            "display",
            REQUIRED
            | {"catalog", "collection_ledger", "overview_summary", "national_hourly_share"},
        ),
        ("review", {"*"}),
    ):
        grant = dict(
            operation=use,
            audience=OPERATIONS[use],
            geography="*",
            object_code="*",
            indicator="*",
            data_from=date.min.isoformat(),
            data_until=date.max.isoformat(),
            fields=sorted(fields),
            terms="R08 authored F in disposable local runtime",
            terms_version="r08-l-f-v1",
            valid_from=(first - timedelta(days=1)).isoformat(),
        )
        if use == "acquire_online":
            grant.update(endpoints=["A01"], collection_limits=LIMITS)
        grants.append(grant)
    roster = {code: ["AQI"] for code in CITIES}
    manifest = {
        "namespace": "cnemc.fixture",
        "collection_limits": LIMITS,
        "products": [
            dict(
                code=product_code, evidence="R08 A01 F", attribution="R08 authored F", grants=grants
            )
        ],
        "cities": [
            {
                "product": product_code,
                "code": code,
                "name": f"Fixture {code}",
                "geography": "F",
                "evidence": "Authored F locality",
                "from": (first - HOUR).isoformat(),
            }
            for code in CITIES
        ],
        "jobs": [
            {
                "product": product_code,
                "executor": operator.pk,
                "selection": {"mode": "include", "objects": roster},
                "expected": roster,
                "roster_basis": "R08 independent authored F schedule",
                "standard": {
                    "series": STANDARD,
                    "basis": "source_stated",
                    "evidence": "R08 authored F package definition",
                    "from": first.astimezone(ZONE).date().isoformat(),
                    "until": (second.astimezone(ZONE).date() + timedelta(days=1)).isoformat(),
                },
            }
        ],
    }
    ids = install(operator.pk, manifest)
    return ids["products"][product_code], ids["jobs"][0], credentials


def sql_oracle(product, runs):
    from django.db import connection

    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT win.target_start, count(DISTINCT r.id), count(DISTINCT r.batch_id), count(c.id),
                   count(DISTINCT k.city_id) FILTER (WHERE v.value BETWEEN 0 AND 100),
                   count(DISTINCT k.city_id), (SELECT count(*) FROM jsonb_object_keys(win.expected))
            FROM collection_run AS r
            JOIN collection_workwindow AS win ON r.window_id = win.id
            JOIN observations_receipt AS c ON c.batch_id = r.batch_id
            JOIN observations_cityrevision AS v ON v.id = c.city_revision_id
            JOIN observations_cityobservation AS k ON k.id = v.key_id
            WHERE win.product_id = %s AND r.id = ANY(%s) AND r.endpoint = 'A01'
              AND r.status = 'finished' AND r.deliveries = 1 AND r.request_state = 'responded'
              AND k.product_id = win.product_id AND k.observed_at_utc = win.target_start
              AND k.indicator = 'AQI' AND k.standard_series = %s AND NOT k.disputed
              AND NOT k.retired AND v.is_current AND v.quality = 'valid' AND v.unit = '1'
            GROUP BY win.id, win.target_start ORDER BY win.target_start
            """,
            [product, runs, STANDARD],
        )
        return cur.fetchall()


def verify(root, runtime, queue, evidence):
    from collection.models import Run
    from config.celery import app
    from django.core.wsgi import get_wsgi_application
    from s03_runtime import job_control

    first = datetime.now(UTC).replace(minute=0, second=0, microsecond=0) + HOUR
    second = first + 2 * HOUR
    # Let PostgreSQL record the grant witnesses at real registration time before
    # advancing the sandbox's application clock for the two publications.
    product, job, credentials = seed(first, second)
    advance(root, first + timedelta(minutes=10))
    events = evidence["origin_requests"] = []
    payloads = [
        packet(first, [(CITIES[0], 43), (CITIES[1], 130)]),
        packet(second, [(CITIES[0], 70)]),
    ]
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

        wait_for("R08 Celery subscription", subscribed, seconds=15)
        operator, reader = [
            Client(f"http://127.0.0.1:{web_port}").login(*entry) for entry in credentials
        ]
        status, resumed = job_control(operator, job, "resume")
        require(status == 200 and resumed["enabled"], "job_resume")
        runs = []
        for stamp in (first, second):
            advance(root, stamp + timedelta(minutes=10))
            status, dispatch = operator.call(
                "/api/v1/admin/collection-runs/",
                {
                    "job": job,
                    "target": stamp.isoformat(),
                    "request_id": str(uuid4()),
                    "reason": "manual",
                },
            )
            require(status == 202, f"run_http_{status}_{dispatch.get('code', '')}")

            def settled(run_id=dispatch["run_id"]):
                run = Run.objects.get(pk=run_id)
                return run if run.status not in {"pending", "running"} else None

            run = wait_for("A01 worker write", settled, seconds=25)
            require(run.status == "finished", f"run_{run.status}_{run.error_code}")
            runs.append(run.pk)
        require(len(events) == 2 and all(r["status"] == 200 for r in events), "origin_requests")
        evidence["run_ids"] = list(map(str, runs))
        rows = sql_oracle(product, runs)
        require(rows == [(first, 1, 1, 2, 1, 2, 2), (second, 1, 1, 1, 1, 1, 2)], "sql_oracle")
        evidence["sql"] = [
            dict(
                at=row[0].isoformat(),
                runs=row[1],
                batches=row[2],
                receipts=row[3],
                good=row[4],
                comparable=row[5],
                expected=row[6],
            )
            for row in rows
        ]
        url = (
            API
            + "?"
            + urlencode(
                dict(
                    product=product,
                    scope="synthetic",
                    standard_series=STANDARD,
                    start=first.isoformat(),
                    end=(second + HOUR).isoformat(),
                )
            )
        )
        status, series = reader.call(url)
        evidence["http"] = {"status": status, "response": series}
        require(status == 200, f"series_http_{status}_{series.get('code', '')}")
        require(
            series["synthetic"] is True
            and series["method"] == "platform_authorized_comparable_cities",
            "series_provenance",
        )
        expected = [
            (first, "ok", 1, 2, 0.5, 2, "complete"),
            (first + HOUR, "no_data", 0, 0, None, None, "unknown"),
            (second, "ok", 1, 1, 1.0, 2, "partial"),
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
        require(Run.objects.count() == 2, "run_count")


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
        "scope": "R08-A01-chain",
        "origin": "F/I",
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
    print(f"R08 A01 {receipt['status']} {run}")
    return int(receipt["status"] != "PASS")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        raise SystemExit(host())
    if sys.argv[1:] == ["_sandbox"]:
        raise SystemExit(sandbox(os.environ))
    if len(sys.argv) == 3 and sys.argv[1] == "_worker":
        raise SystemExit(worker(os.environ, int(sys.argv[2])))
    raise SystemExit("invalid runtime entry point")
