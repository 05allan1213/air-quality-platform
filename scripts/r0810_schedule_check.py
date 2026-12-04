#!/usr/bin/env python3
"""Probe A01 management with a wall-clock F slot inside an isolated S07-B instance."""

import json
import os
import secrets
import shutil
import subprocess
import sys
from datetime import timedelta
from wsgiref.simple_server import make_server
from zoneinfo import ZoneInfo

from r08_l_chain import HOUR, origin, packet, running, seed
from s01_runtime import Client, wait_for
from s03_runtime import job_control
from s06_guard import IsolationError, require
from s06_runtime import QuietHTTP, Runtime
from s07_host_guard import check_broker, check_database, check_environment, check_process_network
from s08_schedule_runtime_cases import command, setup_application, start_beat, stop_beat
from verify_s07_host import (
    ROOT,
    cluster,
    environment,
    freeze_source,
    inventory,
    make_root,
    register_startup_lock,
    sandbox_command,
    start_broker,
)

ADMIN = "/api/v1/admin/"
JOBS = ADMIN + "collection-jobs/"
CATALOG = ADMIN + "catalog/products/"
LOOKUP = ADMIN + "command-receipts/lookup/"


def application(env, root):
    queue, _ = setup_application(env, root)
    from django.conf import settings

    settings.S03_FIXTURE_HTTP = False
    settings.CNEMC_FIXTURE_HTTP = True
    return queue


def worker(env, port):
    from celery.signals import task_postrun

    guard_env = {key: value for key, value in env.items() if key != "DJANGO_SETTINGS_MODULE"}
    root = check_environment(guard_env)
    check_process_network(env["S06_HOST_NET_NS"])
    check_database(guard_env, empty=False)
    check_broker(guard_env, empty=False)
    require(1024 <= port <= 65535, "origin_port")
    queue = application(env, root)
    from collection.adapters import transport
    from config.celery import app

    transport.ORIGIN = f"http://127.0.0.1:{port}"

    @task_postrun.connect(weak=False)
    def record(task_id, task, state, **_kwargs):
        if task.name in {"collection.reconcile_due", "collection.execute_run"}:
            with (root / "stage" / "a01-schedule-tasks.jsonl").open("a") as out:
                out.write(
                    json.dumps(
                        {
                            "task": task.name,
                            "id": task_id,
                            "state": state,
                            "published_by": (task.request.headers or {}).get("aq_beat_publisher"),
                        }
                    )
                    + "\n"
                )

    app.worker_main(
        [
            "worker",
            "-l",
            "WARNING",
            "--pool",
            "solo",
            "-Q",
            f"{queue},{queue}.run",
            "-n",
            "worker@" + env["AQ_INSTANCE_ID"],
            "--without-gossip",
            "--without-mingle",
            "--prefetch-multiplier",
            "1",
        ]
    )


def expect(client, path, status, data=None, **kwargs):
    actual, result = client.call(path, data, **kwargs)
    require(actual == status, f"{path.split('?')[0]}_{actual}_{result.get('code', '')}")
    return result


def verify(root, runtime, queue, evidence):
    from accounts.models import ServicePulse
    from collection.models import Job, Run, WorkWindow
    from collection.s08_schedule import register_template
    from collection.services import register_job
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Permission
    from django.core.wsgi import get_wsgi_application
    from django.db import connection
    from legacy_receipts import grant_count
    from observations.models import QualityIssue
    from observations.policy import Scope, clock

    start = clock()
    product, basis_id, credentials = seed(start, start + HOUR)
    basis = Job.objects.get(pk=basis_id)
    operator_account = basis.executor
    for app_label, permission in (
        ("observations", "configure_collection_schedule"),
        ("observations", "review_observation"),
        ("accounts", "diagnose_operations"),
    ):
        operator_account.user_permissions.add(
            Permission.objects.get(content_type__app_label=app_label, codename=permission)
        )
    peer_credential = secrets.token_urlsafe(24)
    peer = get_user_model().objects.create_user("r0810-schedule-peer", password=peer_credential)
    peer.user_permissions.add(Permission.objects.get(codename="configure_collection_schedule"))
    require(grant_count() == 0, "seed_grants")
    events = evidence["origin_requests"] = []
    now = clock()
    due = (now + timedelta(seconds=29)).replace(second=0, microsecond=0) + timedelta(minutes=1)
    hour = due.replace(minute=0)
    packages = [packet(hour, [("990001", 43)]) + [42]]
    with (
        origin(packages, events) as origin_port,
        running(
            make_server("127.0.0.1", 0, get_wsgi_application(), handler_class=QuietHTTP)
        ) as web_port,
    ):
        editor, reader = [
            Client(f"http://127.0.0.1:{web_port}").login(*entry) for entry in credentials
        ]
        peer_web = Client(editor.base).login(peer.username, peer_credential)
        first_template = register_template(operator_account.pk, basis.pk, [3600], due.minute)
        root_draft = expect(
            editor,
            JOBS,
            201,
            command(
                "create_draft",
                first_template.version,
                template=first_template.pk,
                cadence_seconds=3600,
                first_due_at=(due + HOUR).isoformat(),
            ),
        )
        root_discard = expect(
            editor,
            f"{JOBS}{root_draft['job']}/schedule/",
            200,
            command(
                "discard",
                root_draft["version"],
                template_version=first_template.version,
                expected_predecessor_version=None,
            ),
        )
        require(
            root_draft["state"] == "draft" and root_discard["state"] == "discarded", "first_draft"
        )
        evidence["initial_draft"] = {"created": True, "discarded": True}
        # Enroll an eligible legacy slot due in the next 90 seconds. Then use the catalog and
        # activation APIs for the successor.
        scheduled = register_job(
            operator_account.pk,
            operator_account.pk,
            product.pk,
            None,
            basis.profile,
            3600,
            due.isoformat(),
            None,
            "",
            selection=basis.selection,
            standard=basis.standard,
        )
        status, resumed = job_control(editor, scheduled.pk, "resume")
        require(status == 200 and resumed["enabled"], "job_resume")
        template = register_template(
            operator_account.pk, scheduled.pk, [3600, 7200], due.minute, phase=due.isoformat()
        )
        scheduled.refresh_from_db()
        require(scheduled.plan_state == "active" and scheduled.next_due_at == due, "enrollment")
        runtime.start("worker", sys.executable, __file__, "_worker", str(origin_port))
        wait_for(
            "isolated Worker queue receipt",
            lambda: ServicePulse.objects.filter(
                component="worker",
                instance=runtime.node,
                subscribed_queues=[queue, queue + ".run"],
            ).exists(),
            seconds=18,
        )
        publisher = start_beat(runtime, root)
        require(
            clock() < due and not Run.objects.exists() and not WorkWindow.objects.exists(),
            "before_wall_slot",
        )
        catalog = expect(
            editor, CATALOG + f"?purpose=configure&scope=synthetic&product={product.pk}", 200
        )
        require(
            {row["template"] for row in catalog["results"]} == {first_template.pk, template.pk},
            "template_discovery",
        )
        request = command(
            "propose",
            scheduled.control_version,
            template_version=template.version,
            cadence_seconds=7200,
            first_due_at=(due + HOUR).isoformat(),
        )
        draft = expect(editor, f"{JOBS}{scheduled.pk}/schedule/", 201, request)
        address = f"{JOBS}{draft['job']}/schedule/"
        activation = command(
            "activate",
            draft["version"],
            template_version=template.version,
            expected_predecessor_version=draft["predecessor_version"],
        )
        require(
            expect(editor, address, 403, activation, token=False)["code"] == "csrf_failed",
            "activation_csrf",
        )
        expect(reader, address, 403, activation)
        active = expect(editor, address, 200, activation)
        require(
            active["state"] == "active" and expect(editor, address, 200, activation) == active,
            "activation_replay",
        )
        check = {"family": "schedule", "target": draft["job"], "command": activation}
        require(expect(editor, LOOKUP, 200, check)["job"] == draft["job"], "activation_lookup")
        expect(reader, LOOKUP, 404, check)
        expect(peer_web, LOOKUP, 404, check)
        evidence["successor"] = {
            "job": draft["job"],
            "state": active["state"],
            "replay": True,
            "receipt": True,
            "csrf": True,
            "ownership": True,
        }

        def finished():
            runtime.check_process(runtime.children["worker"])
            runtime.check_process(runtime.children["beat"])
            return Run.objects.filter(job=scheduled, status="finished", scheduled_for=due).first()

        run = wait_for("Beat dispatch of A01 wall-clock job", finished, seconds=100)
        stop_beat(runtime)
        require(
            run.reason == "scheduled" and run.endpoint == "A01" and run.created_at >= due,
            "scheduled_identity",
        )
        require(len(events) == 1 and events[0]["status"] == 200, "origin_request")
        require(Run.objects.count() == 1 and WorkWindow.objects.count() == 1, "single_window")
        require(grant_count() == 0, "grant_count")
        require(not (root / "stage" / "clock.offset").exists(), "clock_offset_created")
        tasks = [
            json.loads(line)
            for line in (root / "stage" / "a01-schedule-tasks.jsonl").read_text().splitlines()
        ]
        require(
            any(
                row["published_by"] == publisher
                and row["task"] == "collection.reconcile_due"
                and row["state"] == "SUCCESS"
                for row in tasks
            ),
            "beat_worker_receipt",
        )
        require(
            any(
                row["task"] == "collection.execute_run" and row["state"] == "SUCCESS"
                for row in tasks
            ),
            "execute_worker_receipt",
        )

        day = run.window.target_start.astimezone(ZoneInfo(product.source_timezone)).date()
        search = (
            f"&scope=synthetic&start={day.isoformat()}&end={(day + timedelta(days=1)).isoformat()}"
        )
        collection_urls = {
            "jobs": JOBS + "?scope=synthetic",
            **{
                name: CATALOG + "?purpose=" + name + search
                for name in ("ledger", "quality", "operations")
            },
            "run": f"{ADMIN}collection-runs/{run.pk}/",
            "window": f"{ADMIN}collection-windows/{run.window_id}/",
        }
        responses = {name: expect(editor, url, 200) for name, url in collection_urls.items()}
        for url in collection_urls.values():
            expect(reader, url, 403)
        require(
            scheduled.pk in {item["id"] for item in responses["jobs"]["results"]}, "job_visibility"
        )
        for name in ("ledger", "quality", "operations"):
            require(
                [row["product"] for row in responses[name]["results"]] == [product.pk],
                "product_visibility_" + name,
            )
        window = responses["window"]
        run_detail = responses["run"]
        require(
            window["product"] == product.pk
            and window["coverage"]["E"] is None
            and len(window["receipts"]) == 1,
            "window_projection",
        )
        require(
            [row["code"] for row in run_detail["quality_issues"]].count("invalid_row") == 1,
            "quality_visibility",
        )
        ledger_links = responses["ledger"]["results"][0]["links"]
        require(
            str(run.pk)
            in {row["id"] for row in expect(editor, ledger_links["runs"], 200)["results"]},
            "run_listing",
        )
        require(
            run.window_id
            in {row["id"] for row in expect(editor, ledger_links["windows"], 200)["results"]},
            "window_listing",
        )
        quality_link = responses["quality"]["results"][0]["links"]["quality_issues"]
        quality = expect(editor, quality_link, 200)
        require(
            any(
                row["code"] == "invalid_row" and row["run"] == str(run.pk)
                for row in quality["results"]
            ),
            "quality_listing",
        )
        expect(reader, quality_link, 403)
        for link in responses["operations"]["results"][0]["links"].values():
            expect(editor, link, 200)

        # A pre-cutover run still uses its legacy projection, even though its product
        # now names a source for new acquisitions.
        old_window = WorkWindow.objects.create(
            product=product,
            scope_key=run.window.scope_key,
            target_start=hour - HOUR,
            target_end=hour,
            profile=basis.profile,
            selection=basis.selection,
            standard=basis.standard,
        )
        old_run = Run.objects.create(
            window=old_window,
            job=basis,
            actor=operator_account,
            executor=operator_account,
            endpoint="A01",
            reason="manual",
            status="finished",
            request_state="responded",
            reserved_at=hour - timedelta(minutes=10),
        )
        old_issue = QualityIssue.objects.create(
            product=product,
            run=old_run,
            code="invalid_row",
            scope=Scope("*", "*", "*", day, day + timedelta(days=1)).serialize(),
        )
        expect(editor, f"{ADMIN}collection-runs/{old_run.pk}/", 403)
        expect(editor, f"{ADMIN}collection-windows/{old_window.pk}/", 403)
        require(
            old_issue.pk not in {row["id"] for row in expect(editor, quality_link, 200)["results"]},
            "legacy_issue_visibility",
        )
        evidence["legacy_boundary"] = {
            "window_denied": True,
            "run_denied": True,
            "issue_hidden": True,
        }

        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT clock_timestamp(), count(*) FROM observations_cityobservation WHERE product_id=%s",
                [product.pk],
            )
            db_now, count = cursor.fetchone()
        require(count == 1 and db_now >= due, "pg_wall_and_observation")
        evidence["management"] = {
            "grants": 0,
            "visible": sorted(responses),
            "denied_to_reader": sorted(responses),
            "quality_codes": [row["code"] for row in quality["results"]],
        }
        evidence["wall_slot"] = {
            "due_at": due.isoformat(),
            "created_at": run.created_at.isoformat(),
            "observed_at": hour.isoformat(),
            "finished_at": run.finished_at.isoformat(),
            "db_observations": count,
            "job": scheduled.pk,
            "window": run.window_id,
            "run": str(run.pk),
            "beat_publisher": publisher,
            "worker_tasks": tasks,
        }


def sandbox(env):
    root = check_environment(env)
    evidence = {"status": "FAIL", "network": check_process_network(env["S06_HOST_NET_NS"])}
    evidence["database"] = check_database(env, empty=True)
    env["S06_RUN"] = env["AQ_INSTANCE_ID"]
    runtime = Runtime(root)
    try:
        from django.core.management import call_command

        with runtime.managed():
            start_broker(runtime, env)
            evidence["broker"] = check_broker(env, empty=True)
            queue = application(env, root)
            call_command("migrate", verbosity=0, interactive=False)
            verify(root, runtime, queue, evidence)
        evidence["status"] = "PASS"
    except (AssertionError, IsolationError, OSError, subprocess.SubprocessError) as exc:
        evidence["error"] = (
            str(exc) if isinstance(exc, (AssertionError, IsolationError)) else type(exc).__name__
        )
    finally:
        evidence["lifecycle"] = runtime.lifecycle
        evidence["remaining_processes"] = len(runtime.children)
        (root / "V01" / "schedule.json").write_text(json.dumps(evidence, indent=2) + "\n")
    return int(evidence["status"] != "PASS")


def host():
    run = f"s07-b-{secrets.token_hex(6)}"
    root = make_root(run)
    env = environment(run, root)
    receipt = {
        "run": run,
        "scope": "08.10-A01-natural-schedule-and-management",
        "rejections": [],
        "origin": "F",
        "status": "FAIL",
    }
    target = root / "V01" / "result.json"
    print(target.relative_to(ROOT), flush=True)
    try:
        require(not any(inventory(run).values()), "run_exists")
        with freeze_source(root) as (snapshot, digest), cluster(env, receipt):
            receipt["source_sha256"] = digest
            lock = root / "V02" / "beat.lock"
            lock.parent.mkdir(mode=0o700)
            lock.touch(mode=0o444, exist_ok=False)
            register_startup_lock(env, receipt)
            args = sandbox_command(env, snapshot, "singleton")[:-3] + [__file__, "_sandbox"]
            receipt["sandbox_exit"] = subprocess.run(
                args, cwd=ROOT, env=env, check=False, timeout=160
            ).returncode
            evidence = root / "V01" / "schedule.json"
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
        receipt["cleanup"] = (
            not any(receipt["remaining_resources"].values())
            and receipt.get("sandbox", {}).get("remaining_processes") == 0
        )
        if receipt.get("sandbox", {}).get("status") == "PASS" and receipt["cleanup"]:
            receipt["status"] = "PASS"
        target.write_text(json.dumps(receipt, indent=2) + "\n")
    print(f"08.10 A01 schedule {receipt['status']} {run}")
    return int(receipt["status"] != "PASS")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        raise SystemExit(host())
    if sys.argv[1:] == ["_sandbox"]:
        raise SystemExit(sandbox(os.environ))
    if len(sys.argv) == 3 and sys.argv[1] == "_worker":
        raise SystemExit(worker(os.environ, int(sys.argv[2])))
    raise SystemExit("invalid runtime entry point")
