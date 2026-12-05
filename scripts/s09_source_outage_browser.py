#!/usr/bin/env python3
"""Drive live Django/PG/M03 against one disposable loopback station origin."""

import argparse
import hashlib
import json
import mimetypes
import os
import secrets
import shutil
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from traceback import extract_tb
from urllib.parse import urlencode
from uuid import uuid4
from wsgiref.simple_server import make_server

from s01_runtime import ROOT, Client, source_hash, wait_for
from s06_guard import IsolationError, check_database, check_environment, owned_root, require
from s06_runtime import QuietHTTP, Runtime
from s06_sandbox import check_network, sandbox_command
from verify_s06 import (
    LABEL,
    cluster,
    docker,
    environment,
    evidence_only,
    freeze_source,
    make_root,
    probe,
)

SCRIPT = ROOT / "scripts/s09_source_outage_browser.py"
LAB = Path("/fixture")
ORIGIN = "http://127.0.0.1:18080"
SOURCE_PATH = "/HourChangesPublish/GetAllAQIPublishLive"
RUNS = "/api/v1/admin/collection-runs/"
BROWSER = r"""
import assert from 'node:assert/strict';
import { createInterface } from 'node:readline';
import { chromium } from '/fixture/node_modules/playwright/index.mjs';
const commands = createInterface({ input: process.stdin });
let browser, context, page, errors = [];
try {
  for await (const line of commands) {
    const task = JSON.parse(line);
    if (task.command === 'open') {
      assert.match(task.base, /^http:\/\/127\.0\.0\.1:[0-9]+$/);
      assert.notEqual(new URL(task.base).port, '8099');
      browser = await chromium.launch({executablePath:'/opt/google/chrome/chrome', args:['--no-sandbox']});
      context = await browser.newContext({baseURL:task.base, locale:'zh-CN', timezoneId:'Asia/Shanghai', serviceWorkers:'block'});
      const csrf = await context.request.get('/api/v1/auth/csrf/');
      assert(csrf.ok());
      assert((await context.request.post('/api/v1/auth/login/', {
        data: task.account, headers: {'X-CSRFToken': (await csrf.json()).csrf_token}, maxRedirects:0,
      })).ok());
      page = await context.newPage();
      page.on('pageerror', () => errors.push('pageerror'));
      await context.route('**/*', route => {
        if (new URL(route.request().url()).origin === task.base) return route.continue();
        errors.push('external_request'); return route.abort();
      });
      console.log(JSON.stringify({version: browser.version()}));
    } else {
      const request = page.waitForResponse(r => r.url().includes(task.api) && !new URL(r.url()).searchParams.has('page_size'));
      if (page.url() === 'about:blank') await page.goto(task.path);
      else await page.reload();
      const response = await request;
      assert.equal(response.status(), 200);
      const body = await response.json();
      const result = body.results.find(row => row.indicator === 'CO');
      assert.deepEqual([result.revision, Number(result.value), result.observed_at, result.quality, result.freshness, body.source_status],
        [task.revision, 0, task.apiTime, 'valid', 'unknown', task.status]);
      const metric = page.locator('.station-metric').filter({ has: page.getByRole('heading', { name:'CO', exact:true }) });
      const recent = page.getByRole('region', {name:'最近观测记录'});
      const record = recent.getByRole('row').filter({has:page.getByRole('rowheader', {name:'CO', exact:true})});
      const evidence = page.getByRole('region', {name:'质量与证据'});
      const label = task.status === 'upstream_unavailable' ? '上游不可用' : task.status === 'no_new' ? '暂无新观测' : task.status === 'unknown' ? '未知' : '已响应';
      if (task.status === 'unknown') {
        await evidence.locator('dl div').filter({ has: page.getByText('来源状态', {exact:true}) }).getByText(label, {exact:true}).waitFor();
      } else {
        await evidence.getByText(label, {exact:true}).waitFor();
      }
      const date = await metric.locator('time').getAttribute('datetime');
      assert.equal(Date.parse(date), Date.parse(task.apiTime));
      const age = await metric.locator('time').getAttribute('title');
      assert.match(age, /观测年龄 [0-9]+ 秒/);
      const quality = await metric.getByText('有效', {exact:true}).innerText();
      assert.equal(quality, '有效');
      const reading = await metric.locator('strong').innerText();
      assert.match(reading, /^0\s*mg\/m³$/);
      const stale = await metric.locator('[data-quality="stale"]').count();
      const retained = task.status === 'upstream_unavailable';
      const notes = '保留上次有效观测 · 时效未知';
      for (const cell of [metric, record]) {
        assert.equal(await cell.getByText(notes, {exact:true}).count(), Number(retained));
        assert.equal(await cell.getByText('陈旧', {exact:true}).count(), 0);
        assert.equal(await cell.locator('[data-quality="valid"]').count(), Number(!retained));
      }
      assert.equal(await metric.evaluate(el => el.classList.contains('kpi-fresh')), !retained);
      assert.equal(Date.parse(await record.locator('time').getAttribute('datetime')), Date.parse(task.apiTime));
      assert.deepEqual(errors, []);
      await page.screenshot({path:task.screenshot, fullPage:true});
      console.log(JSON.stringify({datetime:date, age, quality, reading, source_status:label,
        stale_badges:stale, retained_note:retained ? notes : null}));
    }
  }
} catch (error) {
  console.log(JSON.stringify({error:error.name, stage:error.message.split('\n')[0]}));
  process.exitCode = 1;
} finally { await browser?.close(); }
"""


def configure_fixture():
    from collection.adapters import cnemc
    from django.conf import settings
    from observations import cnemc_sources

    check_environment(os.environ)
    check_network()
    require(settings.CNEMC_MODE == "off", "expected_origin_disabled")
    # Keep authored provenance while exercising the formal HTTP domain expected by the unmodified SPA.
    material = cnemc_sources._material()["cnemc.fixture"]["A07"]
    cnemc_sources._material = lambda: {"cnemc": {"A07": material}}
    cnemc.ORIGIN = ORIGIN
    settings.CNEMC_MODE = "periodic"
    return material[0]


class StationRuntime(Runtime):
    def start(self, name, *command):
        if name == "worker":
            require(command[1:3] == ("-m", "celery"), "worker_command")
            command = (command[0], str(SCRIPT), "--worker", *command[3:])
        super().start(name, *command)


@contextmanager
def serve(application, handler, *, port=0):
    with make_server("127.0.0.1", port, application, handler_class=handler) as server:
        require(server.server_port != 8099, "reserved_business_port")
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield "http://127.0.0.1:" + str(server.server_port)
        finally:
            server.shutdown()
            thread.join(3)
            require(not thread.is_alive(), "web_not_stopped")


def same_origin(django):
    def dispatch(environ, start):
        path = environ["PATH_INFO"]
        if path.startswith(("/api/", "/health/")):
            return django(environ, start)
        path = LAB / "dist" / (path.lstrip("/") if path.startswith("/assets/") else "index.html")
        if not path.resolve().is_relative_to(LAB / "dist") or not path.is_file():
            start("404 Not Found", [])
            return []
        body = path.read_bytes()
        start(
            "200 OK",
            [("Content-Type", mimetypes.guess_type(path)[0] or "application/octet-stream")],
        )
        return [body]

    return dispatch


@contextmanager
def browser_process():
    with subprocess.Popen(
        [str(LAB / "node"), "--input-type=module", "-e", BROWSER],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as child:
        try:
            yield child
        finally:
            child.stdin.close()
            try:
                child.wait(timeout=12)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=4)


def browser_call(child, **command):
    child.stdin.write(json.dumps(command) + "\n")
    child.stdin.flush()
    line = child.stdout.readline()
    require(line, "browser_no_receipt")
    result = json.loads(line)
    require("error" not in result, "browser_" + result.get("error", ""))
    return result


def seed_previous_hour(job, epoch, at):
    """Use a disposable F ledger fixture, not a purported historical wire response."""
    from collection.models import WorkWindow
    from s05_support import candidate
    from v4_collection_f import collect

    previous = at - timedelta(hours=1)
    window = WorkWindow.objects.create(
        product=job.product,
        scope_key="national",
        profile=job.profile,
        target_start=previous,
        target_end=at,
    )
    return collect(
        job,
        window,
        [(epoch, candidate(job.product, "F-01", at=previous, value="0"))],
        previous + timedelta(minutes=5),
    )


def verify_scheduled_retry(runtime, result, job, epoch, user, browser, at, seeded):
    from collection.models import Run
    from django_celery_beat.models import PeriodicTask
    from observations.models import Batch, Receipt, StationRevision
    from observations.normalization import INDICATORS

    station_api = f"/api/v1/stations/{epoch.station_id}/?" + urlencode(
        {"product": job.product_id, "site_epoch": epoch.pk}
    )
    web_path = station_api.replace("/api/v1/", "/app/").replace(
        f"{epoch.station_id}/?", f"{epoch.station_id}?"
    )
    phases = result["phases"] = {}
    result["source_reference_version"] = job.product.source_reference.version

    def read_at(expected, revision, *, seeded=False):
        status, data = user.call(station_api)
        require(status == 200 and data["state"] == "ok", "retry_station_read")
        co = next(row for row in data["results"] if row["indicator"] == "CO")
        require(
            datetime.fromisoformat(co["observed_at"]) == expected
            and co["revision"] == revision.pk
            and float(co["value"]) == 0
            and co["quality"] == "valid"
            and co["freshness"] == "unknown"
            and co["source_event"] == "responded"
            and co["source_status"] in ({"responded", "unknown"} if seeded else {"responded"})
            and co["attribution"] == job.product.source_reference.credit,
            "retry_station_projection",
        )
        return {
            "http": status,
            **{
                name: co[name]
                for name in ("revision", "observed_at", "quality", "freshness", "source_status")
            },
        }

    def page(name, reading):
        return browser_call(
            browser,
            path=web_path,
            api=station_api.split("?")[0],
            revision=reading["revision"],
            apiTime=reading["observed_at"],
            status=reading["source_status"],
            screenshot=str(runtime.root / "V01" / f"station-retry-{name}.png"),
        )

    revisions = StationRevision.objects.filter(key__product=job.product, is_current=True)
    first_receipts = Receipt.objects.filter(batch__product=job.product, outcome="first")
    old = revisions.get(key__indicator="CO")
    old_at = at - timedelta(hours=1)
    require(
        Run.objects.filter(job=job).count() == 1
        and seeded.batch_id
        and seeded.window.target_start == old_at
        and first_receipts.filter(batch_id=seeded.batch_id, station_revision=old).count() == 1,
        "retry_previous_fixture",
    )
    initial = read_at(old_at, old, seeded=True)
    phases["previous"] = {
        "seed": "isolated ledger fixture, no HTTP origin request",
        "batch": seeded.batch_id,
        "reading": initial,
        "page": page("previous", initial),
    }
    scanner = PeriodicTask.objects.get(name="s03.reconcile")
    require(scanner.total_run_count == 0, "retry_scanner_already_dispatched")
    runtime.beat()
    failed = wait_for(
        "scheduled Worker source 503",
        lambda: (
            Run.objects.filter(job=job, reason="scheduled", status="failed")
            .select_related("window")
            .first()
        ),
        seconds=24,
    )
    retry_due = failed.next_retry_at
    require(
        failed.scheduled_for == at
        and failed.window.target_start == at
        and failed.window.target_end == at + timedelta(hours=1)
        and failed.attempt == 1
        and failed.predecessor_id is None
        and failed.request_id is None
        and failed.request_state == "responded"
        and failed.error_code == "upstream_transient"
        and failed.batch_id is None
        and failed.manifest_count is None
        and not failed.items.exists()
        and not first_receipts.filter(collection_item__run_id=failed.pk).exists()
        and not revisions.filter(key__observed_at_utc=at).exists()
        and retry_due is not None
        and retry_due > failed.finished_at,
        "retry_failure_and_original_backoff",
    )
    phases["source_503"] = {
        "attempt": failed.attempt,
        "reason": failed.reason,
        "state": failed.status,
        "request": failed.request_state,
        "error_code": failed.error_code,
        "run": str(failed.pk),
        "batch": None,
        "first_receipts": 0,
        "items": 0,
        "opened_at": failed.window.target_start.isoformat(),
        "finished_at": failed.finished_at.isoformat(),
        "retry_due": retry_due.isoformat(),
    }
    retried = wait_for(
        "automatic scheduled successor Worker write",
        lambda: Run.objects.filter(predecessor=failed, reason="retry", status="finished").first(),
        seconds=26,
    )
    failed.refresh_from_db()
    # The all-fields parser manifests absent cells too, but only the three
    # supplied fields have accepted items and first receipts (including null NO2).
    items = list(retried.items.order_by("indicator").values_list("indicator", "status", "accepted"))
    provided = {"AQI", "CO", "NO2"}
    expected_items = {
        (name, "accepted", True) if name in provided else (name, "absent", False)
        for name in INDICATORS["S"]
    }
    result["successor_item_states"] = items
    run_checks = {
        "attempt": retried.attempt == 2,
        "no_manual_request": retried.request_id is None,
        "same_job_and_window": retried.job_id == job.pk and retried.window_id == failed.window_id,
        "responded": retried.request_state == "responded",
        "not_before_scheduled_backoff": retried.created_at >= retry_due,
        "reservation_then_fetch": retried.created_at <= retried.reserved_at <= retried.fetched_at,
        "new_batch": retried.batch_id is not None and retried.batch_id != seeded.batch_id,
        "broker_delivered": retried.dispatch == "sent" and retried.deliveries >= 1,
        "manifest_and_items": retried.manifest_count == len(items) == len(expected_items)
        and set(items) == expected_items,
        "failed_run_preserved": failed.status == "failed" and failed.batch_id is None,
        "retry_consumed": failed.next_retry_at is None,
        "expected_run_count": Run.objects.filter(job=job).count() == 3,
        "expected_batch_count": Batch.objects.filter(product=job.product).count() == 2,
    }
    result["successor_checks"] = run_checks
    require(all(run_checks.values()), "retry_successor_lineage_and_dispatch")
    scanner = wait_for(
        "Beat to persist both collection scan publications",
        lambda: PeriodicTask.objects.filter(pk=scanner.pk, total_run_count__gte=2).first(),
        seconds=8,
    )
    new = revisions.get(key__observed_at_utc=at, key__indicator="CO")
    require(
        new.pk != old.pk
        and revisions.filter(pk=old.pk).exists()
        and first_receipts.filter(batch_id=retried.batch_id).count() == 3
        and first_receipts.filter(
            batch_id=retried.batch_id,
            station_revision=new,
            collection_item__run_id=retried.pk,
            collection_item__observed_at=at,
            collection_item__accepted=True,
        ).count()
        == 1,
        "retry_first_receipt_new_hour",
    )
    current = read_at(at, new)
    phases["scheduled_recovery"] = {
        "attempt": retried.attempt,
        "reason": retried.reason,
        "state": retried.status,
        "dispatch": retried.dispatch,
        "deliveries": retried.deliveries,
        "run": str(retried.pk),
        "predecessor": str(retried.predecessor_id),
        "batch": retried.batch_id,
        "first_receipts": len(provided),
        "beat_scanner_dispatch_count": scanner.total_run_count,
        "created_at": retried.created_at.isoformat(),
        "fetched_at": retried.fetched_at.isoformat(),
        "reading": current,
        "page": page("recovered", current),
    }


def verify(runtime, result, material, *, scheduled_retry=False):
    from collection.models import Job, Run
    from collection.registration import install
    from collection.services import change_job
    from django.contrib.auth.models import Permission, User
    from django.core.wsgi import get_wsgi_application
    from observations.models import (
        Batch,
        City,
        CityIdentifier,
        Product,
        Receipt,
        SiteEpoch,
        Station,
        StationIdentifier,
        StationRevision,
    )
    from observations.policy import clock
    from psycopg.types.range import Range

    password = secrets.token_urlsafe(24)
    operator = User.objects.create_user("s09-outage-operator", password=password)
    reader = User.objects.create_user("s09-outage-reader", password=password)
    operator.user_permissions.add(
        *Permission.objects.filter(
            codename__in=(
                "manage_catalog",
                "manage_collection",
                "run_collection",
                "review_observation",
            )
        )
    )
    code = "station-national-hour"
    city, station = "回环来源验收市", "回环来源验收站"
    manifest = {
        "namespace": "cnemc",
        "collection_limits": {
            "min_interval_seconds": 0,
            "max_concurrent": 1,
            "period_seconds": 60,
            "max_requests": 6,
        },
        "products": [
            {
                "code": code,
                "evidence": "F/I only",
                "attribution": "Synthetic and isolated only",
                "source_reference": {key: material[key] for key in ("dataset", "version")},
            }
        ],
    }
    registration = install(operator.pk, manifest)
    product = Product.objects.get(pk=registration["products"][code])
    at = clock().replace(minute=0, second=0, microsecond=0)
    # Task-owned directory fixture, not evidence that these identities were observed earlier.
    first_identity = at - timedelta(hours=1) if scheduled_retry else at
    identity = {
        "source_reference": product.source_reference,
        "active_period": Range(first_identity, None),
    }
    c = City.objects.create(source=product.source, name=city, geography="990701")
    CityIdentifier.objects.create(
        source=product.source, city=c, code="990701", evidence="F/I only", **identity
    )
    s = Station.objects.create(source=product.source, name=station)
    StationIdentifier.objects.create(
        source=product.source, station=s, code="F-01", evidence="F/I only", **identity
    )
    epoch = SiteEpoch.objects.create(
        station=s,
        city=c,
        name=station,
        location_evidence="F/I only",
        certainty="confirmed",
        **identity,
    )
    registration = install(
        operator.pk,
        {
            **manifest,
            "jobs": [
                {
                    "product": code,
                    "executor": operator.pk,
                    "selection": {"mode": "all"},
                    "expected": {"F-01": ["AQI", "CO", "NO2"]},
                    "roster_basis": "F/I selected indicators",
                    **({"first_due": at.isoformat()} if scheduled_retry else {}),
                }
            ],
        },
    )
    job = Job.objects.get(pk=registration["jobs"][0])
    change_job(operator.pk, job.pk, "resume")
    end = at + timedelta(hours=1)
    require(end - clock() > timedelta(minutes=3), "not_enough_time_in_source_window")
    packet = [
        {
            "StationCode": "F-01",
            "PositionName": station,
            "Area": city,
            "CityCode": 990701,
            "TimePoint": f"/Date({int(at.timestamp()) * 1000})/",
            "AQI": 41,
            "CO": 0,
            "NO2": None,
        }
    ]
    seeded = seed_previous_hour(job, epoch, at) if scheduled_retry else None
    expected_codes = [503, 200] if scheduled_retry else [200, 503, 200]
    status_codes = expected_codes.copy()
    received = []

    class Origin(BaseHTTPRequestHandler):
        def do_POST(self):
            if (
                self.path != SOURCE_PATH
                or not status_codes
                or int(self.headers.get("Content-Length", 0))
            ):
                received.append(404)
                self.send_error(404)
                return
            status = status_codes.pop(0)
            received.append(status)
            body = json.dumps(
                packet if status == 200 else {"fault": "F/I deliberate outage"}
            ).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    origin = ThreadingHTTPServer(("127.0.0.1", 18080), Origin)
    thread = Thread(target=origin.serve_forever)
    thread.start()
    result["origin_http"] = received
    try:
        runtime.redis()
        runtime.worker()
        with (
            serve(same_origin(get_wsgi_application()), QuietHTTP) as base,
            browser_process() as browser,
        ):
            user = Client(base).login(reader.username, password)
            result["browser"] = browser_call(
                browser,
                command="open",
                base=base,
                account={"username": reader.username, "password": password},
            )
            if scheduled_retry:
                verify_scheduled_retry(runtime, result, job, epoch, user, browser, at, seeded)
                require(received == expected_codes and not status_codes, "retry_origin_sequence")
                return
            admin = Client(base).login(operator.username, password)
            phases = result["phases"] = {}
            initial = None
            for name, reason in (
                ("baseline", "manual"),
                ("outage", "review"),
                ("recovered", "review"),
            ):
                status, ack = admin.call(
                    RUNS,
                    {
                        "job": job.pk,
                        "reason": reason,
                        "request_id": str(uuid4()),
                        "target": at.isoformat(),
                    },
                )
                require(status == 202, f"{name}_enqueue_{status}")
                run = wait_for(
                    "isolated Worker result",
                    lambda pk=ack["run_id"]: (
                        Run.objects.exclude(status__in=("pending", "running")).filter(pk=pk).first()
                    ),
                    seconds=16,
                )
                phases[name] = {
                    "run": str(run.pk),
                    "window": run.window_id,
                    "state": run.status,
                    "request": run.request_state,
                    "code": run.error_code,
                    "batch": run.batch_id,
                }
                epoch = SiteEpoch.objects.get(station__source_id=job.product.source_id)
                station_api = f"/api/v1/stations/{epoch.station_id}/?" + urlencode(
                    {"product": job.product_id, "site_epoch": epoch.pk}
                )
                web_path = station_api.replace("/api/v1/", "/app/").replace(
                    f"{epoch.station_id}/?", f"{epoch.station_id}?"
                )
                http, data = user.call(station_api)
                require(http == 200 and data["state"] == "ok", f"{name}_read_not_available")
                co = next(row for row in data["results"] if row["indicator"] == "CO")
                stable = {
                    key: co[key]
                    for key in (
                        "revision",
                        "observed_at",
                        "quality",
                        "value",
                        "unit",
                        "fetched_at",
                        "attribution",
                    )
                }
                phases[name]["co"] = stable
                require(co["quality"] == "valid" and float(co["value"]) == 0, "wrong_co_reading")
                require(datetime.fromisoformat(co["observed_at"]) == at, "wrong_co_time")
                require(
                    float(co["age_seconds"]) >= 0 and co["freshness"] == "unknown",
                    "unexpected_freshness_contract",
                )
                inventory = list(
                    StationRevision.objects.filter(key__product=job.product, is_current=True)
                    .order_by("key__indicator")
                    .values_list("key__indicator", "quality", "pk")
                )
                batches = Batch.objects.filter(product=job.product).count()
                receipts = Receipt.objects.filter(batch__product=job.product).count()
                phases[name].update(
                    {
                        "station_http": http,
                        "inventory": inventory,
                        "batches": batches,
                        "receipts": receipts,
                        "co": stable,
                        "freshness": co["freshness"],
                        "age_seconds": co["age_seconds"],
                        "source_status": co["source_status"],
                        "source_event": co["source_event"],
                    }
                )
                if name == "baseline":
                    initial = (stable, inventory, batches, receipts, run.window_id)
                    require(
                        run.status == "finished"
                        and run.batch_id
                        and co["source_status"] == "responded"
                        and len(inventory) == 3
                        and any(row[:2] == ("NO2", "missing") for row in inventory),
                        "baseline_fixture",
                    )
                else:
                    require(
                        (stable, inventory, run.window_id) == (initial[0], initial[1], initial[4]),
                        "original_inventory_modified",
                    )
                    if name == "outage":
                        require(
                            (run.status, run.error_code, run.request_state, run.batch_id)
                            == ("failed", "upstream_transient", "responded", None)
                            and (batches, receipts) == initial[2:4]
                            and co["source_status"] == "upstream_unavailable",
                            "outage_state",
                        )
                    else:
                        require(
                            run.status == "finished"
                            and run.batch_id
                            and (batches, receipts) == (initial[2] + 1, initial[3] * 2)
                            and co["source_status"] == "no_new",
                            "recovery_state",
                        )
                phases[name]["page"] = browser_call(
                    browser,
                    path=web_path,
                    api=station_api.split("?")[0],
                    revision=co["revision"],
                    apiTime=co["observed_at"],
                    status=co["source_status"],
                    screenshot=str(runtime.root / "V01" / f"station-{name}.png"),
                )
        require(received == expected_codes and not status_codes, "origin_sequence")
    finally:
        origin.shutdown()
        origin.server_close()
        thread.join(3)
        require(not thread.is_alive(), "origin_not_stopped")


def sandbox(*, scheduled_retry=False):
    env = os.environ
    root = check_environment(env)
    result = {"status": "FAIL", "source": source_hash(), "network": check_network()}
    check_database(env, expected_marker=env["S06_RUN"], empty=True)
    runtime = StationRuntime(root)
    try:
        import django
        from django.core.management import call_command

        django.setup()
        material = configure_fixture()
        call_command("migrate", verbosity=0, interactive=False)
        with runtime.managed():
            verify(runtime, result, material, scheduled_retry=scheduled_retry)
        result["status"] = "PASS"
        result["freshness_label"] = "UNKNOWN / NOT CLASSIFIED STALE"
    except Exception as exc:
        result["error"] = type(exc).__name__
        if isinstance(exc, IsolationError):
            result["check"] = str(exc)
        if type(exc).__name__ == "Denied":
            result["check"] = exc.code
        result["frames"] = [
            f"{Path(f.filename).name}:{f.lineno}" for f in extract_tb(exc.__traceback__)[-6:]
        ]
    result["processes"] = runtime.lifecycle
    result["remaining_processes"] = len(runtime.children)
    print(json.dumps(result, ensure_ascii=False))
    return int(result["status"] != "PASS")


def frontend_hash(build):
    digest = hashlib.sha256()
    for path in sorted(build.rglob("*")):
        require(not path.is_symlink(), "redirected_spa_asset")
        if path.is_file():
            digest.update(str(path.relative_to(build)).encode() + b"\0")
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def host(build, *, scheduled_retry=False):
    require(
        (build / "index.html").is_file() and (build / "assets").is_dir(), "missing_real_spa_build"
    )
    modules = ROOT.parent / "air-quality-frontend/node_modules"
    node = shutil.which("node")
    require(
        node and all((modules / pkg).is_dir() for pkg in ("playwright", "playwright-core")),
        "missing_playwright",
    )
    build_digest = frontend_hash(build)
    run = "s06-" + secrets.token_hex(6)
    root = make_root(run)
    env = environment(run, root, secrets.token_hex(32))
    receipt = {"run": run, "status": "FAIL", "origin": "F/I", "rejected": []}
    if scheduled_retry:
        receipt["mode"] = "scheduled_retry"
    receipt["frontend_index_sha256"] = hashlib.sha256(
        (build / "index.html").read_bytes()
    ).hexdigest()
    receipt["frontend_build_sha256"] = build_digest
    print(root.relative_to(ROOT), flush=True)
    try:
        with freeze_source(root) as (snapshot, digest), cluster(env, receipt):
            receipt["source_before"] = digest
            probe(env, receipt, snapshot)
            argv = sandbox_command(env, snapshot, "s09_source_outage")
            bindings = [
                (build, LAB / "dist"),
                (Path(node).resolve(), LAB / "node"),
                (Path("/opt/google/chrome"), Path("/opt/google/chrome")),
                (Path("/etc/fonts"), Path("/etc/fonts")),
            ]
            bindings += [
                (modules / pkg, LAB / "node_modules" / pkg)
                for pkg in ("playwright", "playwright-core")
            ]
            if scheduled_retry:
                lock = root / "stage" / "beat.lock"
                require(str(lock) == env["AQ_BEAT_LOCK_FILE"], "invalid_beat_lock_file")
                bindings.append((lock, lock))
            argv[argv.index("--") : argv.index("--")] = [
                str(x) for src, dst in bindings for x in ("--ro-bind", src, dst)
            ]
            argv[-2:] = [str(SCRIPT), "--sandbox-retry" if scheduled_retry else "--sandbox"]
            proc = subprocess.run(
                argv, env=env, cwd=ROOT, capture_output=True, timeout=160, check=False
            )
            receipt["sandbox_exit"] = proc.returncode
            if proc.stdout:
                receipt["verification"] = json.loads(proc.stdout)
    except (IsolationError, OSError, ValueError, subprocess.SubprocessError) as exc:
        receipt["error"] = str(exc) if isinstance(exc, IsolationError) else type(exc).__name__
    finally:
        receipt["remaining_containers"] = int(
            bool(docker("ps", "-aq", "--filter", f"label={LABEL}={run}"))
        )
        owned_root(run)
        for name in ("pg", "broker", "stage"):
            path = root / name
            require(path.resolve(strict=True) == path and path.is_dir(), "cleanup_path")
            shutil.rmtree(path)
        receipt["cleanup"] = not receipt["remaining_containers"] and evidence_only(root)
        verified = receipt.get("verification", {})
        receipt["frontend_unchanged"] = frontend_hash(build) == build_digest
        if (
            receipt["cleanup"]
            and receipt["frontend_unchanged"]
            and receipt.get("sandbox_exit") == 0
            and verified.get("source") == receipt["source_before"]
            and verified.get("remaining_processes") == 0
        ):
            receipt["status"] = "PASS"
        name = "scheduled-source-retry.json" if scheduled_retry else "source-outage.json"
        (root / "V01" / name).write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    print("S09 source outage", receipt["status"], run, flush=True)
    return int(receipt["status"] != "PASS")


if __name__ == "__main__":
    if sys.argv[1:] in (["--sandbox"], ["--sandbox-retry"]):
        sys.exit(sandbox(scheduled_retry=sys.argv[1] == "--sandbox-retry"))
    if sys.argv[1:2] == ["--worker"]:
        import django
        from config.celery import app

        check_environment(os.environ)
        check_network()
        check_database(os.environ, expected_marker=os.environ["S06_RUN"], empty=False)
        django.setup()
        configure_fixture()
        sys.exit(app.worker_main(sys.argv[2:]))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("real_build", type=lambda value: Path(value).resolve(strict=True))
    parser.add_argument("--scheduled-retry", action="store_true")
    args = parser.parse_args()
    sys.exit(host(args.real_build, scheduled_retry=args.scheduled_retry))
