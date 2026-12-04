#!/usr/bin/env python3
"""One-off, explicitly armed real A01 check in the disposable S07 PG harness."""

import argparse
import csv
import hashlib
import json
import mimetypes
import os
import secrets
import shlex
import shutil
import signal
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener
from uuid import uuid4
from wsgiref.simple_server import make_server

from r08_l_chain import HOUR, STANDARD, ZONE, running
from s01_runtime import Client, wait_for
from s06_guard import IsolationError, require
from s06_runtime import QuietHTTP, Runtime
from s07_host_guard import check_postgres_container, directory, work_root
from verify_s07_host import (
    IMAGE,
    LABEL,
    ROOT,
    cluster,
    docker,
    environment,
    inspect,
    inventory,
    make_root,
    register_startup_lock,
    start_broker,
)

FIRST = datetime(2026, 12, 4, 7, tzinfo=UTC)
SECOND = FIRST + HOUR
FIRST_DUE = FIRST + timedelta(minutes=44)
LAST_DUE = SECOND + timedelta(minutes=44)
VERIFY_UNTIL = datetime(2026, 12, 4, 11, 58, tzinfo=UTC)
REFERENCE = {"dataset": "CNEMC national hourly AQI", "version": "local-sample-20261204"}
FRONTEND = ROOT.parent / "air-quality-frontend"
PRODUCT = "city-list-hour"
USER = "local-a01-observer"
API = "/api/v1/overview/national/"
LOCK_LABEL = "airquality.a01.lock"


def now():
    return datetime.now(UTC)


def lock_helper(root, script, *args):
    docker(
        "run",
        "--rm",
        "--pull=never",
        "--network=none",
        "--user",
        "0:0",
        "--name",
        f"{root.name}-lock",
        "--label",
        f"{LOCK_LABEL}={root.name}",
        "--mount",
        f"type=bind,source={root / 'V02'},target=/run/sample-lock",
        "--entrypoint",
        "sh",
        IMAGE,
        "-ec",
        script,
        *args,
        timeout=10,
    )


def setup_lock(root):
    (root / "V02").mkdir(mode=0o700)
    lock_helper(
        root,
        "touch /run/sample-lock/beat.lock; chmod 0444 /run/sample-lock/beat.lock; "
        "chown 0:0 /run/sample-lock/beat.lock /run/sample-lock; chmod 0555 /run/sample-lock",
    )


def remove_lock(root):
    path = root / "V02"
    if not path.exists():
        return
    require(path.is_dir() and not path.is_symlink() and path.resolve() == path, "invalid_lock_path")
    lock_helper(
        root,
        'rm -f /run/sample-lock/beat.lock; chown "$1" /run/sample-lock; chmod 0700 /run/sample-lock',
        "sh",
        str(os.geteuid()),
    )
    path.rmdir()


def build_frontend(root, env):
    output = root / "frontend"
    result = subprocess.run(
        ["npm", "run", "build", "--", "--outDir", str(output)],
        cwd=FRONTEND,
        env={**env, "HOME": os.environ["HOME"], "VITE_API_MODE": "real"},
        capture_output=True,
        timeout=120,
        check=False,
    )
    require(result.returncode == 0 and (output / "index.html").is_file(), "frontend_build")
    return output


def serve(frontend, *, local_observer=False):
    from django.core.wsgi import get_wsgi_application
    from django.http import FileResponse

    django = get_wsgi_application()

    def app(env, start_response):
        path = env["PATH_INFO"]
        if local_observer and path.rstrip("/") == "/api/v1/auth/register":
            start_response("403 Forbidden", [("Cache-Control", "no-store")])
            return [b""]
        if env["REQUEST_METHOD"] in {"GET", "HEAD"} and (
            path == "/app" or path.startswith(("/app/", "/assets/"))
        ):
            asset = (
                (frontend / path.lstrip("/")).resolve()
                if path.startswith("/assets/")
                else frontend / "index.html"
            )
            if asset.is_relative_to(frontend) and asset.is_file():
                result = FileResponse(
                    asset.open("rb"),
                    content_type=mimetypes.guess_type(asset)[0],
                    headers={"Cache-Control": "no-store"},
                )
                start_response("200 OK", list(result.items()))
                return result
        return django(env, start_response)

    return running(make_server("127.0.0.1", 0, app, handler_class=QuietHTTP))


def seed(password):
    from collection.registration import install
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Permission
    from legacy_receipts import grant_count
    from observations.models import Product, SourceReference

    require(not Product.objects.exists() and grant_count() == 0, "unseeded_database")
    users = get_user_model().objects
    operator = users.create_user("local-a01-operator", password=secrets.token_urlsafe(24))
    operator.user_permissions.set(
        Permission.objects.filter(
            content_type__app_label="observations",
            codename__in={"manage_collection", "run_collection"},
        )
    )
    users.create_user(USER, password=password)
    day = FIRST.astimezone(ZONE).date()
    ids = install(
        operator.pk,
        {
            "namespace": "cnemc",
            "collection_limits": {
                "min_interval_seconds": 3500,
                "period_seconds": 7200,
                "max_requests": 2,
                "max_concurrent": 1,
            },
            "products": [
                {
                    "code": PRODUCT,
                    "evidence": "https://air.cnemc.cn:18007/About/Index",
                    "attribution": "CNEMC national urban air quality real-time publication",
                    "source_reference": REFERENCE,
                }
            ],
            "jobs": [
                {
                    "product": PRODUCT,
                    "executor": operator.pk,
                    "selection": {"mode": "all"},
                    "cadence": 3600,
                    "first_due": FIRST_DUE.isoformat(),
                    "standard": {
                        "series": STANDARD,
                        "basis": "source_stated",
                        "evidence": "https://air.cnemc.cn:18007/About/Index",
                        "from": day.isoformat(),
                        "until": (day + timedelta(days=1)).isoformat(),
                    },
                }
            ],
        },
    )
    require(SourceReference.objects.filter(**REFERENCE).count() == 1, "missing_approved_reference")
    return ids["products"][PRODUCT], ids["jobs"][0], operator.pk


def enable(job_id, operator_id):
    from collection.models import Job
    from collection.services import change_job

    require(now() < FIRST_DUE - timedelta(seconds=30), "missed_first_window_setup")
    result = change_job(operator_id, job_id, "resume")
    job = Job.objects.get(pk=job_id)
    require(
        job.enabled and job.next_due_at == FIRST_DUE and not job.backfill_policy, "job_activation"
    )
    return result


@contextmanager
def sample_lease(env):
    from config.beat_guard import LockSession
    from observations.national_source import SAMPLE_LOCK

    with LockSession.connect(
        host=env["POSTGRES_HOST"],
        port=env["POSTGRES_PORT"],
        dbname=env["POSTGRES_DB"],
        user=env["POSTGRES_USER"],
        password=env["POSTGRES_PASSWORD"],
        connect_timeout=3,
        options="-c default_transaction_read_only=on -c statement_timeout=2500",
        autocommit=True,
    ) as session:
        require(
            session.execute("SELECT pg_try_advisory_lock(%s, %s)", SAMPLE_LOCK).fetchone()
            == (True,),
            "sample_lease_busy",
        )
        try:
            yield session
        finally:
            if not session.closed:
                require(
                    session.execute("SELECT pg_advisory_unlock(%s, %s)", SAMPLE_LOCK).fetchone()
                    == (True,),
                    "sample_lease_lost",
                )


def runtime_phase(root, runtime, env, evidence):
    import django
    from django.core.management import call_command

    sys.path.insert(0, str(ROOT / "backend"))
    os.environ.update(
        env,
        S06_RUN=env["AQ_INSTANCE_ID"],
        DJANGO_SETTINGS_MODULE="config.settings",
        AQ_WORKER_NODE=runtime.node,
    )
    django.setup()
    call_command("migrate", interactive=False, verbosity=0)
    frontend = build_frontend(root, env)
    password = secrets.token_urlsafe(24)
    with serve(frontend) as port:
        base = f"http://127.0.0.1:{port}"
        require(Client(base).call(API)[0] == 403, "anonymous_data_visible")
        print(f"PREPARED {root} {base}", flush=True)
        while not (root / "arm-request").is_file():
            require(now() < FIRST_DUE - timedelta(seconds=30), "no_approval_before_first_window")
            time.sleep(1)
        # The file requests startup only. PG checks the live session until review ends.
        with sample_lease(env):
            (root / "arm-request").unlink()
            env = dict(os.environ, CNEMC_MODE="periodic")
            for action in ("_seed", "_enable"):
                argv = [sys.executable, __file__, action, str(root)]
                result = subprocess.run(
                    argv,
                    env={**env, "AQ_SAMPLE_PW": password},
                    capture_output=True,
                    timeout=30,
                    check=False,
                )
                if result.returncode:
                    code = result.stdout.decode(errors="replace").strip().splitlines()[-1:]
                    raise IsolationError(
                        f"{action}_{code[0] if code and code[0].isidentifier() else 'failed'}"
                    )
            evidence["schedule"] = {"planned": [FIRST_DUE.isoformat(), LAST_DUE.isoformat()]}
            ids = json.loads((root / "sample-ids").read_bytes())
            os.environ["CNEMC_MODE"] = "periodic"
            publisher = uuid4().hex
            os.environ.update(
                AQ_BEAT_LOCK_FILE=str(root / "V02" / "beat.lock"), AQ_BEAT_PUBLISHER_ID=publisher
            )
            runtime.start("worker", sys.executable, __file__, "_worker", str(root))
            runtime.start(
                "beat",
                sys.executable,
                "-m",
                "celery",
                "-A",
                "config",
                "beat",
                "-l",
                "WARNING",
                "--pidfile=",
                "--schedule",
                str(root / "stage" / "beat-schedule"),
            )
            print("ARMED", flush=True)
            verify(root, runtime, evidence, base, password, ids, publisher)


def worker(root):
    from celery.signals import task_postrun
    from config.celery import app

    @task_postrun.connect(weak=False)
    def record(task_id, task, state, **_kwargs):
        if task.name in {"collection.reconcile_due", "collection.execute_run"}:
            with (root / "stage" / "tasks.jsonl").open("a") as out:
                out.write(
                    json.dumps(
                        {
                            "id": task_id,
                            "task": task.name,
                            "state": state,
                            "publisher": (task.request.headers or {}).get("aq_beat_publisher"),
                        }
                    )
                    + "\n"
                )

    app.worker_main(
        [
            "worker",
            "-l",
            "WARNING",
            "--logfile",
            os.devnull,
            "--pool",
            "solo",
            "-Q",
            "s03.collection,s02.history",
            "-n",
            "worker@" + os.environ["AQ_INSTANCE_ID"],
            "--without-gossip",
            "--without-mingle",
            "--prefetch-multiplier",
            "1",
        ]
    )


def as_time(value):
    return datetime.fromisoformat(value).astimezone(UTC)


def sql_oracle(product, runs):
    from django.db import connection, transaction

    with transaction.atomic(), connection.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cur.execute(
            """
            SELECT k.observed_at_utc, k.city_id, k.object_code, city.name, v.id,
                   v.value, ident.map_place_id, ident.map_valid_from, v.quality,
                   (v.provenance->>'comparable')::boolean, (v.provenance->>'grade')::integer
              FROM observations_cityobservation k
              JOIN observations_city city ON city.id = k.city_id
              JOIN observations_cityidentifier ident
                ON ident.city_id = k.city_id AND ident.source_id = city.source_id
               AND ident.kind = 'code' AND ident.code = k.object_code
               AND ident.active_period @> k.observed_at_utc
              JOIN observations_cityrevision v ON v.key_id = k.id
              JOIN observations_receipt receipt ON receipt.city_revision_id = v.id
              JOIN observations_batch b ON b.id = receipt.batch_id AND b.product_id = k.product_id
              JOIN collection_runitem item
                ON item.id = receipt.collection_item_id AND item.object_code = k.object_code
               AND item.indicator = k.indicator AND item.observed_at = k.observed_at_utc
              JOIN collection_run r ON r.id = item.run_id AND r.batch_id = b.id
              JOIN collection_workwindow w ON w.id = r.window_id AND w.id = item.window_id
              JOIN observations_sourcereference sr
                ON sr.id = b.source_reference_id AND sr.id = r.source_reference_id
               AND sr.source_id = city.source_id
             WHERE k.product_id = %s AND r.id = ANY(%s) AND r.endpoint = 'A01'
               AND r.status = 'finished' AND r.deliveries = 1 AND r.request_state = 'responded'
               AND w.product_id = k.product_id AND k.observed_at_utc = w.target_start
               AND w.expected IS NULL AND item.accepted AND receipt.outcome = 'first'
               AND k.indicator = 'AQI' AND k.standard_series = %s AND NOT k.disputed
               AND NOT k.retired AND v.is_current AND sr.version = %s
               AND v.raw_value IS NULL AND v.raw_unit IS NULL
             ORDER BY k.observed_at_utc, k.city_id
            """,
            [product, runs, STANDARD, REFERENCE["version"]],
        )
        rows = cur.fetchall()
        cur.execute(
            """
            SELECT key.observed_at_utc, count(*) AS keys,
                   count(*) FILTER (WHERE key.indicator = 'AQI') AS aqi,
                   count(*) FILTER (WHERE v.raw_value IS NOT NULL OR v.raw_unit IS NOT NULL) AS raw,
                   count(*) FILTER (WHERE item.id IS NOT NULL AND item.accepted) AS linked
              FROM observations_cityobservation key
              JOIN observations_cityrevision v ON v.key_id = key.id AND v.is_current
              LEFT JOIN observations_receipt receipt ON receipt.city_revision_id = v.id
              LEFT JOIN collection_runitem item ON item.id = receipt.collection_item_id
             WHERE key.product_id = %s
             GROUP BY key.observed_at_utc ORDER BY key.observed_at_utc
            """,
            [product],
        )
        totals = cur.fetchall()
        cur.execute("SELECT count(*) FROM observations_usegrant")
        require(cur.fetchone()[0] == 0, "unexpected_use_grant")
        cur.execute(
            """
            SELECT code, count(*) FROM observations_qualityissue
             WHERE product_id = %s GROUP BY code ORDER BY code
            """,
            [product],
        )
        issues = dict(cur.fetchall())
    return rows, totals, issues


def map_oracle(rows, timepoint):
    data = ROOT / "backend" / "observations" / "data"
    with (data / "city_places_2026_12_04.csv").open(encoding="utf-8", newline="") as asset:
        places = {row["admin_code"]: row for row in csv.DictReader(asset)}
    by_id = {row["place_id"]: row for row in places.values()}
    with (data / "city_places_a01_bindings_2026_12_04.csv").open(
        encoding="utf-8", newline=""
    ) as asset:
        explicit = {row["source_city_code"]: row for row in csv.DictReader(asset)}
    points = {}
    for _, city, code, name, revision, value, place, valid_from, *_ in rows:
        rule = explicit.get(code)
        if rule:
            expected = (
                by_id.get(rule["place_id"])
                if as_time(rule["checked_at_utc"]) <= timepoint
                else None
            )
        else:
            expected = places.get(code)
        if expected and name not in {expected["city_name"], expected["short_name"]}:
            expected = None
        if expected:
            require(place == expected["place_id"] and valid_from <= timepoint, "map_identity")
            points[city] = (
                place,
                float(expected["longitude"]),
                float(expected["latitude"]),
                revision,
                value,
            )
        else:
            require(not place or (valid_from and valid_from > timepoint), "unverified_binding")
    return points


def candidate(value):
    return None if value is None else Decimal(value)


def api_snapshot(client, product, timepoint, rows):
    args = {
        "product": product,
        "at": timepoint.isoformat(),
        "standard_series": STANDARD,
        "map_version": "points-v1",
        "map_limit": 400,
        "page_size": 100,
        "home": 1,
    }
    sql = {city: (name, revision, value) for _, city, _, name, revision, value, *_ in rows}
    found = {}
    expected_points = map_oracle(rows, timepoint)
    snapshot_version = None
    basemap = None
    pages = 0
    for _ in range(6):
        pages += 1
        status, response = client.call(API + "?" + urlencode(args))
        require(status == 200 and not response["synthetic"], "national_status")
        require(
            response["state"] == "ok" and as_time(response["snapshot_at"]) == timepoint,
            "national_time",
        )
        coverage = response["map"]["coverage"]
        require(
            coverage
            == dict(
                observed=len(sql),
                mapped=len(expected_points),
                unlocated=len(sql) - len(expected_points),
                truncated=0,
            ),
            "map_coverage",
        )
        mapped = {}
        for item in response["map"]["items"]:
            require(len(item["series"]) == 1, "map_series")
            point = item["series"][0]
            mapped[item["city"]] = (
                item["place_id"],
                item["longitude"],
                item["latitude"],
                point["revision"],
                candidate(point["value"]),
            )
        require(mapped == expected_points, "map_vs_sql")
        projection = response["map"]["snapshot_version"]
        require(snapshot_version is None or projection == snapshot_version, "cursor_snapshot")
        snapshot_version = projection
        basemap = response["map"]["basemap"]
        for row in response["results"]:
            require(len(row["series"]) == 1 and row["city"] not in found, "list_series")
            point = row["series"][0]
            found[row["city"]] = row["name"], point["revision"], candidate(point["value"])
        if not (cursor := response["page"]["next_cursor"]):
            break
        args["cursor"] = cursor
    require(not cursor and found == sql, "paginated_list_vs_sql")
    with build_opener(ProxyHandler({})).open(client.base + basemap["url"], timeout=10) as asset:
        require(
            asset.headers.get_content_type() == "image/webp"
            and hashlib.sha256(asset.read(4 * 2**20)).hexdigest() == basemap["sha256"],
            "relief_asset",
        )
    return {**coverage, "pages": pages}, found, expected_points


def api_hourly(client, product, rows, last):
    hours = (FIRST - HOUR, FIRST) if last == FIRST else (FIRST - HOUR, FIRST, SECOND)
    points = verify_hour_grid(client, product, rows, hours)
    require(all(p["comparable"] > 0 for p in points[1:]), "empty_comparable_hour")
    return points


def verify_hour_grid(client, product, rows, hours):
    expected = {}
    for hour in hours:
        values = [
            (value, grade)
            for stamp, _, _, _, _, value, _, _, quality, comparable, grade in rows
            if stamp == hour and quality == "valid" and comparable
        ]
        for value, grade in values:
            require(
                value is not None and 1 <= grade <= 6 and (grade <= 2) == (0 <= value <= 100),
                "invalid_grade",
            )
        expected[hour] = (sum(grade <= 2 for _, grade in values), len(values))
    args = {
        "product": product,
        "start": hours[0].isoformat(),
        "end": (hours[-1] + HOUR).isoformat(),
        "standard_series": STANDARD,
    }
    status, hourly = client.call(API + "hourly/?" + urlencode(args))
    require(
        status == 200 and not hourly["synthetic"] and hourly["timezone"] == "Asia/Shanghai",
        "hourly_status",
    )
    verify_points = []
    require(len(hourly["points"]) == len(hours), "hourly_grid")
    for point in hourly["points"]:
        hour = as_time(point["at"])
        good, total = expected[hour]
        require((point["good"], point["comparable"]) == (good, total), "hourly_vs_sql")
        require(point["expected"] is None and point["coverage"] == "unknown", "roster_unknown")
        present = any(row[0] == hour for row in rows)
        require(
            point["state"] == ("ok" if total else "no_comparable" if present else "no_data"),
            "hourly_state",
        )
        require(point["ratio"] == (good / total if total else None), "hourly_ratio")
        verify_points.append(
            {key: point[key] for key in ("at", "good", "comparable", "ratio", "state")}
        )
    require([as_time(p["at"]) for p in verify_points] == list(expected), "hourly_order")
    return verify_points


def browser(root, options):
    result = subprocess.run(
        ["node", str(ROOT / "scripts" / "r0810_live_national_browser.mjs")],
        input=json.dumps(options),
        text=True,
        capture_output=True,
        timeout=100,
        check=False,
        cwd=FRONTEND,
        env={**os.environ, "TMPDIR": str(root / "stage")},
    )
    try:
        summary = json.loads(result.stdout)
    except ValueError:
        raise IsolationError("browser_process_failed") from None
    require(isinstance(summary, dict) and summary.get("stage", "").isidentifier(), "browser_result")
    require(result.returncode == 0, "browser_" + summary["stage"])
    return summary


def verify(root, runtime, evidence, base, password, ids, publisher):
    from accounts.models import ServicePulse
    from collection.models import Run, WorkWindow

    product, job_id, _ = ids

    def services_ready():
        for component in ("worker", "beat"):
            runtime.check_process(runtime.children[component])
        return (
            ServicePulse.objects.filter(component="worker", instance=runtime.node).exists()
            and ServicePulse.objects.filter(component="beat", instance=publisher).exists()
        )

    try:
        wait_for("Worker and Beat heartbeats", services_ready, seconds=25)
    except AssertionError:
        raise IsolationError("startup_pulses_missing") from None
    require(
        now() < FIRST_DUE and not Run.objects.exists() and not WorkWindow.objects.exists(),
        "prewindow_requests",
    )
    evidence["schedule"]["both_started_before_windows"] = True
    print("READY single Beat and Worker, no due-slot requests", flush=True)

    def finished(count):
        for component in ("worker", "beat"):
            runtime.check_process(runtime.children[component])
        runs = list(Run.objects.select_related("window").order_by("created_at"))
        evidence["runs"] = [
            {
                "due_at": run.scheduled_for,
                "target_at": run.window.target_start,
                "reserved_at": run.reserved_at,
                "fetched_at": run.fetched_at,
                "status": run.status,
                "endpoint": run.endpoint,
                "reason": run.reason,
                "error": run.error_code,
                "deliveries": run.deliveries,
                "request": run.request_state,
                "manifest_count": run.manifest_count,
            }
            for run in runs
        ]
        require(len(runs) <= 2, "outbound_scope")
        require(
            all(
                run.endpoint == "A01"
                and run.reason == "scheduled"
                and run.job_id == job_id
                and run.scheduled_for == (FIRST_DUE, LAST_DUE)[index]
                and run.window.target_start == (FIRST, SECOND)[index]
                for index, run in enumerate(runs)
            ),
            "natural_slots",
        )
        require(
            not any(run.status in {"failed", "expired", "paused", "coalesced"} for run in runs),
            "source_slot_failure",
        )
        return runs if len(runs) == count and all(r.status == "finished" for r in runs) else None

    def marks():
        with (root / "stage" / "tasks.jsonl").open() as stream:
            events = [json.loads(row) for row in stream.readlines() if row.endswith("\n")]
        attempts = [event for event in events if event["task"] == "collection.execute_run"]
        scans = [event for event in events if event["task"] == "collection.reconcile_due"]
        return attempts, scans

    reader = Client(base).login(USER, password)
    evidence["anonymous_national_status"] = Client(base).call(API)[0]
    require(evidence["anonymous_national_status"] == 403, "anonymous_data_visible")
    failures = evidence["projection_failures"] = []
    pages = evidence["browser"] = []
    runs = None
    for count, due in enumerate((FIRST_DUE, LAST_DUE), 1):
        try:
            runs = wait_for(
                f"A01 natural slot {count}",
                lambda count=count: finished(count),
                seconds=max(1, (due + timedelta(minutes=3) - now()).total_seconds()),
            )
            wait_for(
                "Worker completion receipt", lambda count=count: len(marks()[0]) >= count, seconds=4
            )
        except AssertionError:
            raise IsolationError(f"natural_slot_{count}_timeout") from None
        if count == 2:
            runtime.stop("beat")
            runtime.stop("worker")
        print(f"COLLECTED slot {count}; {count} known A01 responses", flush=True)
        existing = [(FIRST, FIRST_DUE), (SECOND, LAST_DUE)][:count]
        rows, totals, issues = sql_oracle(product, [r.pk for r in runs])
        evidence["quality_counts"] = issues
        require([group[0] for group in totals] == [hour for hour, _ in existing], "sql_timepoints")
        evidence["snapshots"] = []
        try:
            for hour, keys, aqi, raw, linked in totals:
                sample = [row for row in rows if row[0] == hour]
                require(
                    300 <= aqi == len(sample) <= 512 and raw == 0 and keys == linked,
                    "sql_coverage_and_provenance",
                )
                coverage, values, points = api_snapshot(reader, product, hour, sample)
                evidence["snapshots"].append(
                    dict(at=hour, keys=keys, linked=linked, raw_fields=raw, **coverage)
                )
            hourly = evidence["hourly"] = api_hourly(reader, product, rows, existing[-1][0])
            # The formal homepage selects the latest publication. Check each sample before it is superseded.
            snapshot = dict(
                at=hour.isoformat(),
                coverage=coverage,
                pins=list(points),
                rows=[
                    [name, str(value.normalize()) if value is not None else None]
                    for name, _, value in values.values()
                ],
            )
            pages.append(
                browser(
                    root,
                    dict(
                        base=base,
                        username=USER,
                        password=password,
                        product=product,
                        standard=STANDARD,
                        snapshots=[snapshot],
                        hourly=hourly,
                    )
                    | {"playwright": str(FRONTEND / "node_modules" / "playwright" / "index.mjs")},
                )
            )
            print(f"MATCHED slot {count} SQL/API/browser", flush=True)
        except Exception as error:
            code = str(error)
            failures.append(
                {
                    "slot": count,
                    "code": code
                    if isinstance(error, IsolationError) and code.isidentifier()
                    else type(error).__name__,
                }
            )
            print(f"CHECK FAILED slot {count} {failures[-1]['code']}", flush=True)
            if code == "sql_coverage_and_provenance":
                raise

    require(WorkWindow.objects.count() == Run.objects.count() == 2, "window_count")
    require(
        all(
            r.deliveries == 1
            and r.request_state == "responded"
            and r.reserved_at >= r.scheduled_for
            and r.fetched_at > r.reserved_at
            for r in runs
        ),
        "exact_attempts",
    )
    attempts, scans = marks()
    require(
        len(attempts) == 2 and all(ev["state"] == "SUCCESS" for ev in attempts), "worker_attempts"
    )
    require(scans and all(ev["publisher"] == publisher for ev in scans), "single_beat_publisher")
    evidence["schedule"].update(attempts=len(attempts), beat_scans=len(scans), beat_publishers=1)
    require(not failures, "projection_checks_failed")


def unit_name(root):
    return f"aq-{root.name}"


def service_identity(root):
    require(
        root.name.startswith("s07-b-") and directory(work_root(root.name), 0o700) == root,
        "wrong_service_root",
    )
    private = Path("/run/user") / str(os.geteuid()) / unit_name(root)
    require(os.environ.get("RUNTIME_DIRECTORY") == str(private), "service_runtime_directory")
    directory(private, 0o700)
    group = subprocess.check_output(
        ["systemctl", "--user", "show", "--property=ControlGroup", "--value", unit_name(root)],
        text=True,
        timeout=5,
    ).strip()
    require(
        group.endswith(f"/{unit_name(root)}.service")
        and Path("/proc/self/cgroup").read_text().strip() == "0::" + group,
        "wrong_service_cgroup",
    )
    return private, Path("/sys/fs/cgroup") / group.lstrip("/")


def supervised(action, seconds, *, program=__file__):
    require(
        seconds > 0 and action in {"_run", "_preflight", "_cleanup_probe"},
        "invalid_service_duration",
    )
    root = make_root("s07-b-" + secrets.token_hex(6))
    python, script = sys.executable, str(Path(__file__).resolve())
    post = shlex.join([python, script, "_cleanup", str(root)])
    print(f"GUARDED {root} {unit_name(root)}", flush=True)
    return subprocess.run(
        [
            "systemd-run",
            "--user",
            "--wait",
            "--collect",
            f"--unit={unit_name(root)}",
            f"--working-directory={ROOT}",
            f"--setenv=PATH={os.environ['PATH']}",
            "--setenv=PYTHONDONTWRITEBYTECODE=1",
            f"--property=RuntimeMaxSec={seconds}s",
            "--property=KillMode=control-group",
            "--property=TimeoutStopSec=45s",
            f"--property=RuntimeDirectory={unit_name(root)}",
            "--property=RuntimeDirectoryMode=0700",
            f"--property=ExecStopPost={post}",
            python,
            str(Path(program).resolve()),
            action,
            str(root),
        ],
        check=False,
    ).returncode


def lock_containers(root):
    return docker(
        "ps", "-aq", "--no-trunc", "--filter", f"label={LOCK_LABEL}={root.name}", timeout=5
    ).splitlines()


def supervised_cleanup(root):
    private, group = service_identity(root)
    remaining = set(map(int, (group / "cgroup.procs").read_text().split())) - {os.getpid()}
    evidence = {
        "status": "FAIL",
        "service_result": os.environ.get("SERVICE_RESULT"),
        "surviving_service_processes": sorted(remaining),
    }
    try:
        require(not remaining, "surviving_service_processes")
        for container in lock_containers(root):
            info = inspect(container)
            require(
                info["Id"] == container
                and info["Name"] == f"/{root.name}-lock"
                and info["Image"] == IMAGE.split("@", 1)[1]
                and info["Config"]["Labels"].get(LOCK_LABEL) == root.name
                and info["HostConfig"]["NetworkMode"] == "none"
                and [(m["Type"], m["Source"], m["Destination"]) for m in info["Mounts"]]
                == [("bind", str(root / "V02"), "/run/sample-lock")],
                "foreign_lock_helper",
            )
            docker("rm", "-f", container, timeout=5)
        for container in docker(
            "ps", "-aq", "--no-trunc", "--filter", f"label={LABEL}={root.name}", timeout=5
        ).splitlines():
            info = inspect(container)
            check_postgres_container(info, root.name, container, IMAGE.split("@", 1)[1])
            if info["State"]["Running"]:
                docker(
                    "exec",
                    "-u",
                    "0",
                    container,
                    "chown",
                    str(os.geteuid()),
                    "/run/postgresql",
                    timeout=5,
                )
                docker("stop", "--time", "3", container, timeout=6)
            docker("rm", container, timeout=5)
        remove_lock(root)
        for path in root.iterdir():
            if path.name == "result.json" and path.is_file() and not path.is_symlink():
                continue
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink()
        shutil.rmtree(private)
        evidence.update(
            remaining=inventory(root.name),
            remaining_lock_helpers=lock_containers(root),
            private_directory_present=private.exists(),
            unexpected_paths=sorted(p.name for p in root.iterdir() if p.name != "result.json"),
        )
        require(
            not any(evidence["remaining"].values())
            and not evidence["remaining_lock_helpers"]
            and not evidence["private_directory_present"]
            and not evidence["unexpected_paths"],
            "cleanup_residuals",
        )
        evidence["status"] = "PASS"
    except Exception as error:
        detail = str(error)
        evidence["error"] = (
            detail
            if isinstance(error, IsolationError) and detail.isidentifier()
            else type(error).__name__
        )
    evidence["completed_at"] = now().isoformat()
    (root / "supervised-cleanup.json").write_text(json.dumps(evidence, indent=2) + "\n")
    return 0 if evidence["status"] == "PASS" else 1


def cleanup_probe(root):
    from s07_host_guard import check_broker, check_database

    private, _ = service_identity(root)
    env = environment(root.name, root)
    setup_lock(root)
    with cluster(env, {"rejections": []}):
        require(check_database(env, empty=True)["business_tables"] == 0, "probe_has_tables")
        os.environ["S06_RUN"] = root.name
        runtime = Runtime(root)
        with runtime.managed():
            start_broker(runtime, env)
            check_broker(env, empty=True)
            # A detached descendant exercises the same cgroup boundary as Chrome.
            subprocess.Popen(["sleep", "120"], start_new_session=True)
            (private / "probe-profile").touch()
            for name in ("frontend", "stage", "V01"):
                (root / name).mkdir(exist_ok=True)
                (root / name / "probe").touch()
            (root / "abandoned-probe-bootstrap-file").touch(mode=0o600)
            (root / "probe-ready").touch()
            while True:
                time.sleep(1)


def run(root, *, first_due=FIRST_DUE, until=VERIFY_UNTIL, phase=runtime_phase, description=None):
    service_identity(root)
    require(now() < first_due - timedelta(minutes=1), "first_slot_elapsed")
    instance = root.name
    env = environment(instance, root)
    scope = description or {"domain": "real_L", "reference": REFERENCE}
    evidence = dict(scope, status="FAIL", rejections=[])

    def stop(_sig, _frame):
        raise IsolationError("hard_stop")

    for signum in (signal.SIGTERM, signal.SIGALRM, signal.SIGINT):
        signal.signal(signum, stop)
    signal.alarm(int((until - now()).total_seconds()))
    try:
        setup_lock(root)
        with cluster(env, evidence):
            register_startup_lock(env, evidence)
            os.environ["S06_RUN"] = instance
            runtime = Runtime(root)
            with runtime.managed():
                start_broker(runtime, env)
                phase(root, runtime, env, evidence)
        evidence["status"] = "PASS"
    except Exception as error:
        detail = str(error)
        evidence["error"] = (
            detail
            if isinstance(error, IsolationError) and detail.isidentifier()
            else type(error).__name__
        )
    finally:
        signal.alarm(0)
        evidence["cleanup_receipt"] = "supervised-cleanup.json"
        evidence["completed_at"] = now().isoformat()
        (root / "result.json").write_text(json.dumps(evidence, indent=2, default=str) + "\n")
        print(f"{evidence['status']} {root / 'result.json'}", flush=True)
    return 0 if evidence["status"] == "PASS" else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=(
            "run",
            "cleanup-probe",
            "arm",
            "_run",
            "_cleanup",
            "_cleanup_probe",
            "_worker",
            "_seed",
            "_enable",
        ),
    )
    parser.add_argument("root", nargs="?", type=Path)
    args = parser.parse_args()
    if args.action == "run":
        require(now() < FIRST_DUE - timedelta(minutes=1), "first_slot_elapsed")
        return supervised("_run", int((VERIFY_UNTIL - now()).total_seconds()))
    if args.action == "cleanup-probe":
        return supervised("_cleanup_probe", 20)
    if args.action == "_run":
        return run(args.root)
    if args.action == "_cleanup":
        return supervised_cleanup(args.root)
    if args.action == "_cleanup_probe":
        return cleanup_probe(args.root)
    if args.action == "arm":
        root = directory(work_root(args.root.name), 0o700)
        require(
            root == args.root.resolve()
            and (root / "frontend" / "index.html").is_file()
            and (root / "broker" / "redis.sock").is_socket()
            and now() < FIRST_DUE - timedelta(minutes=1),
            "not_prepared",
        )
        (root / "arm-request").touch(mode=0o600, exist_ok=False)
        return 0
    from s07_host_guard import check_broker, check_database, check_environment

    env = dict(os.environ, CNEMC_MODE="off")
    env.pop("DJANGO_SETTINGS_MODULE", None)
    require(check_environment(env) == args.root, "wrong_instance")
    check_database(env, empty=False)
    check_broker(env, empty=False)
    if args.action == "_worker":
        worker(args.root)
    else:
        import django
        from django.core.management import call_command

        django.setup()
        try:
            if args.action == "_seed":
                call_command("migrate", interactive=False, verbosity=0)
                ids = seed(os.environ["AQ_SAMPLE_PW"])
                (args.root / "sample-ids").write_text(json.dumps(ids))
            else:
                _, job_id, operator_id = json.loads((args.root / "sample-ids").read_bytes())
                enable(job_id, operator_id)
        except Exception as error:
            code = getattr(error, "code", str(error))
            print(code if isinstance(code, str) and code.isidentifier() else type(error).__name__)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
