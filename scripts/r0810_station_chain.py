#!/usr/bin/env python3
"""Run the four city/station write paths on an isolated Worker, Redis, and PG."""

import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlencode
from uuid import uuid4

from r08_l_chain import HOUR, LIMITS, ZONE, application, running, worker
from s01_runtime import ROOT, wait_for
from s06_guard import IsolationError, require
from s06_runtime import Runtime
from s07_host_guard import check_broker, check_database, check_environment, check_process_network
from s08_schedule_runtime_cases import advance
from verify_s07_host import (
    cluster,
    environment,
    freeze_source,
    inventory,
    make_root,
    sandbox_command,
)

A07 = "/HourChangesPublish/GetAllAQIPublishLive"
A04 = "/CityData/GetAQIDataPublishLive?" + urlencode({"cityName": "Fixture city"})
CITY_CODE = "990501"
A03 = "/CityData/GetAQIDataPublishLiveInfo?" + urlencode({"cityCode": CITY_CODE})
A05 = "/HourChangesPublish/GetCityRealTimeAqiHistoryByCondition?" + urlencode(
    {"citycode": CITY_CODE}
)
PRODUCTS = {
    "A07": ("station-national-hour", "r0810-station-national-f-v1"),
    "A04": ("station-city-hour", "r0810-station-city-f-v1"),
    "A03": ("city-live-hour", "r0810-city-f-v1"),
    "A05": ("city-trend-hour", "r0810-trend-f-v1"),
}


def station(code, city_code, stamp, *, name="Fixture station", area="Fixture city"):
    return {
        "StationCode": code,
        "Area": area,
        "PositionName": name,
        "CityCode": city_code,
        "TimePoint": stamp,
        "AQI": 40,
    }


def origin(first, events, *, capacity=False):
    def milliseconds(stamp):
        return f"/Date({int(stamp.timestamp()) * 1000})/"

    def local(stamp):
        return stamp.astimezone(ZONE).replace(tzinfo=None).isoformat()

    def city(stamp):
        return {"CityCode": CITY_CODE, "Area": "Fixture city", "TimePoint": stamp, "AQI": 41}

    epoch = milliseconds(first)
    second = local(first + HOUR)
    responses = {
        ("POST", A07): [
            station("9001A", CITY_CODE, epoch),
            station("9002A", "990502", epoch, area="Station-only city"),
            station("9003A", CITY_CODE, epoch),
            station("9003A", CITY_CODE, epoch, name="Conflicting station"),
            station("9004A", 0, epoch),
        ],
        ("GET", A04): [
            station("9001A", 0, second),
            station("9005A", 0, second, name="New station"),
            station("9006A", 0, second, area="Wrong city"),
        ],
        ("POST", A03): city(local(first + 2 * HOUR)) | {"PM2_5": 11},
        ("POST", A05): [city(milliseconds(first + HOUR * n)) for n in range(-1, 4)],
    }

    class Handler(BaseHTTPRequestHandler):
        def respond(self):
            if capacity:
                rows = None
                if (self.command, self.path) == ("POST", A07) and len(events) < 2:
                    stamp = milliseconds(first + len(events) * HOUR)
                    rows = [
                        station(
                            f"F{i:05}",
                            str(900000 + i % 341),
                            stamp,
                            name=f"Fixture station {i}",
                            area=f"Fixture city {i % 341}",
                        )
                        | dict(PM2_5=8, PM10=12, CO=0.3, NO2=4, SO2=5, O3=21)
                        for i in range(1601)
                    ]
            else:
                rows = responses.pop((self.command, self.path), None)
            events.append({"method": self.command, "path_matches": rows is not None})
            if rows is None:
                self.send_error(404)
                return
            data = json.dumps(rows).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = respond
        do_POST = respond

        def log_message(self, *_args):
            pass

    return running(ThreadingHTTPServer(("127.0.0.1", 0), Handler))


def seed():
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Permission

    operator = get_user_model().objects.create_user(username="r0810-station-f")
    permissions = {"manage_collection", "run_collection"}
    operator.user_permissions.set(
        Permission.objects.filter(
            content_type__app_label="observations",
            codename__in=permissions,
        )
    )
    require(
        not operator.is_superuser
        and operator.get_all_permissions() == {f"observations.{name}" for name in permissions},
        "operator_permissions",
    )
    return operator


def job(operator, endpoint):
    from collection.models import Job
    from collection.registration import install
    from collection.services import change_job

    code, version = PRODUCTS[endpoint]
    spec = {"product": code, "executor": operator.pk, "selection": {"mode": "all"}}
    if endpoint != "A07":
        spec["city_code"] = CITY_CODE
    registered = install(
        operator.pk,
        {
            "namespace": "cnemc.fixture",
            "collection_limits": LIMITS,
            "products": [
                {
                    "code": code,
                    "attribution": "08.10 authored F",
                    "evidence": "Loopback Worker test",
                    "source_reference": {
                        "dataset": f"Loopback {endpoint} fixture",
                        "version": version,
                    },
                }
            ],
            "jobs": [spec],
        },
    )
    record = Job.objects.get(pk=registered["jobs"][0])
    change_job(operator.pk, record.pk, "resume")
    return record


def verify(root, runtime, first, result, *, capacity=False):
    from collection.models import Run
    from collection.services import submit
    from config.celery import app
    from django.db import connection
    from legacy_receipts import grant_count
    from observations.models import CityIdentifier, SiteEpoch, StationIdentifier

    operator = seed()
    advance(root, first + timedelta(minutes=10))
    require(
        not CityIdentifier.objects.exists() and not SiteEpoch.objects.exists(), "not_empty_catalog"
    )
    events = result["origin_requests"] = []
    attempts = result["runs"] = []
    with origin(first, events, capacity=capacity) as port:
        runtime.start("worker", sys.executable, __file__, "_worker", str(port))

        def subscribed():
            runtime.check_process(runtime.children["worker"])
            return app.control.inspect(destination=[runtime.node], timeout=1).active_queues()

        wait_for("08.10 S Worker subscription", subscribed, seconds=15)
        for offset, endpoint in enumerate(("A07", "A07") if capacity else PRODUCTS):
            stamp = first + offset * HOUR
            advance(root, stamp + timedelta(minutes=10))
            if not capacity or offset == 0:
                record = job(operator, endpoint)
            started = time.monotonic()
            run = submit(
                operator.pk,
                dict(
                    job=record.pk,
                    request_id=str(uuid4()),
                    reason="manual",
                    target=stamp.isoformat(),
                ),
            )

            def settled(run_id=run.pk):
                current = Run.objects.get(pk=run_id)
                return current if current.status not in {"pending", "running"} else None

            run = wait_for("station Worker write", settled, seconds=610 if capacity else 25)
            require(run.status == "finished", f"station_{run.status}_{run.error_code}")
            require(
                run.source_reference_id
                == run.batch.source_reference_id
                == record.product.source_reference_id,
                "run_batch_origin",
            )
            require(run.window.expected is None, "unknown_roster_changed")
            attempts.append(
                {
                    "endpoint": endpoint,
                    "elapsed_seconds": round(time.monotonic() - started, 3),
                    "status": run.status,
                    "accepted": run.items.filter(accepted=True).count(),
                    "quality_rows": {
                        q.code: q.scope["source_rows"]
                        for q in run.quality_issues.all()
                        if "source_rows" in q.scope
                    },
                    "expected": run.window.expected,
                }
            )

    if capacity:
        from observations.models import Receipt

        require(len(events) == 2 and all(r["path_matches"] for r in events), "capacity_requests")
        require(
            StationIdentifier.objects.count() == SiteEpoch.objects.count() == 1601,
            "capacity_station_epochs",
        )
        require(CityIdentifier.objects.count() == 341, "capacity_cities")
        require(
            all(r["accepted"] == 7 * 1601 and not r["quality_rows"] for r in attempts),
            "capacity_items",
        )
        require(
            Receipt.objects.filter(station_revision__is_current=True, outcome="first").count()
            == 2 * 7 * 1601,
            "capacity_receipts",
        )
        return

    with connection.cursor() as cur:
        cur.execute("""
            SELECT run.endpoint, count(*), count(*) FILTER (
                WHERE ident.source_reference_id = ep.source_reference_id
                  AND batch.source_reference_id = run.source_reference_id)
            FROM observations_stationobservation ob
            JOIN observations_siteepoch ep ON ep.id = ob.site_epoch_id
            JOIN observations_stationidentifier ident
              ON ident.station_id = ep.station_id AND ident.code = ob.object_code
            JOIN observations_stationrevision rev ON rev.key_id = ob.id AND rev.is_current
            JOIN observations_receipt receipt ON receipt.station_revision_id = rev.id
            JOIN observations_batch batch ON batch.id = receipt.batch_id
            JOIN collection_run run ON run.batch_id = batch.id
            GROUP BY run.endpoint ORDER BY run.endpoint
            """)
        sql_rows = cur.fetchall()
        cur.execute("""
            SELECT run.endpoint, count(*), count(*) FILTER (
                WHERE ident.source_reference_id <> batch.source_reference_id
                  AND batch.source_reference_id = run.source_reference_id)
            FROM observations_cityobservation ob
            JOIN observations_cityidentifier ident ON ident.city_id = ob.city_id
            JOIN observations_cityrevision rev ON rev.key_id = ob.id AND rev.is_current
            JOIN observations_receipt receipt ON receipt.city_revision_id = rev.id
            JOIN observations_batch batch ON batch.id = receipt.batch_id
            JOIN collection_run run ON run.batch_id = batch.id
            GROUP BY run.endpoint ORDER BY run.endpoint
            """)
        city_sql = cur.fetchall()
    require(sql_rows == [("A04", 2, 2), ("A07", 2, 2)], "station_sql_oracle")
    require(StationIdentifier.objects.count() == SiteEpoch.objects.count() == 3, "site_duplicate")
    require(len(events) == 4 and all(r["path_matches"] for r in events), "origin_counts")
    require(
        attempts[0]["quality_rows"]
        == {"invalid_city_code": [5], "station_identity_conflict": [3, 4]},
        "a07_quality_rows",
    )
    require(attempts[1]["quality_rows"] == {"city_mismatch": [3]}, "a04_quality_rows")
    require(city_sql == [("A03", 2, 2), ("A05", 4, 4)], "city_sql_oracle")
    require(attempts[3]["quality_rows"] == {"identity_unresolved": [1]}, "a05_history_guard")
    require(
        CityIdentifier.objects.get(code=CITY_CODE).active_period.lower == first, "a05_backdated"
    )
    require(grant_count() == 0, "legacy_fixture_grants")
    result["postgres_oracle"] = sql_rows
    result["city_postgres_oracle"] = city_sql
    result["legacy_fixture_grants"] = grant_count()
    result["station_epochs"] = SiteEpoch.objects.count()


def sandbox(env, *, capacity=False):
    root = check_environment(env)
    result = {"status": "FAIL", "network": check_process_network(env["S06_HOST_NET_NS"])}
    result["database"] = check_database(env, empty=True)
    env["S06_RUN"] = env["AQ_INSTANCE_ID"]
    runtime = Runtime(root)
    try:
        from django.core.management import call_command
        from verify_s07_host import start_broker

        with runtime.managed():
            start_broker(runtime, env)
            result["broker"] = check_broker(env, empty=True)
            _, clock_patch = application(env, root)
            call_command("migrate", verbosity=0, interactive=False)
            first = (datetime.now(UTC) + HOUR).replace(minute=0, second=0, microsecond=0)
            with clock_patch:
                verify(root, runtime, first, result, capacity=capacity)
        result["status"] = "PASS"
    finally:
        result["lifecycle"] = runtime.lifecycle
        (root / "V01" / "station-chain.json").write_text(json.dumps(result, indent=2) + "\n")
    return 0


def host(*, capacity=False):
    name = f"s07-b-{secrets.token_hex(6)}"
    root = make_root(name)
    env = environment(name, root)
    result = {
        "scope": "S09 A07 two 1601-station F packages"
        if capacity
        else "08.10 A03/A04/A05/A07 Worker",
        "origin": "F",
        "status": "FAIL",
        "rejections": [],
    }
    print(root.relative_to(ROOT), flush=True)
    try:
        with freeze_source(root) as (snapshot, digest), cluster(env, result):
            result["source_sha256"] = digest
            cmd = sandbox_command(env, snapshot, "guard")[:-3] + [
                __file__,
                "_capacity" if capacity else "_sandbox",
            ]
            result["sandbox_exit"] = subprocess.run(
                cmd, cwd=ROOT, env=env, check=False, timeout=1300 if capacity else 100
            ).returncode
        result["status"] = "PASS" if result["sandbox_exit"] == 0 else "FAIL"
    finally:
        result["remaining_resources"] = inventory(name)
        for directory in ("pg", "broker", "stage"):
            path = root / directory
            require(path.resolve(strict=True) == path and path.is_dir(), "cleanup_path")
            shutil.rmtree(path)
        (root / "V01" / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    return int(result["status"] != "PASS" or any(result["remaining_resources"].values()))


if __name__ == "__main__":
    if sys.argv[1:] in (["_sandbox"], ["_capacity"]):
        raise SystemExit(sandbox(os.environ, capacity=sys.argv[1] == "_capacity"))
    if len(sys.argv) == 3 and sys.argv[1] == "_worker":
        worker(os.environ, int(sys.argv[2]))
    elif sys.argv[1:] in ([], ["--capacity"]):
        raise SystemExit(host(capacity=bool(sys.argv[1:])))
    else:
        raise IsolationError("invalid_argument")
