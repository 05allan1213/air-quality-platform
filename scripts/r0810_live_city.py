#!/usr/bin/env python3
"""Beijing C/S personal study, two scheduled releases, disposable PostgreSQL only."""

import argparse
import json
import os
import secrets
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import r0810_live_national as local
from r08_l_chain import HOUR, STANDARD
from s01_runtime import Client, wait_for
from s06_guard import IsolationError, require

# Source hours are Beijing 20:00 and 21:00. Stagger the two normal page requests.
FIRST = datetime(2026, 12, 4, 12, tzinfo=UTC)
HOURS = (FIRST, FIRST + HOUR)
DELAYS = {"A03": timedelta(minutes=44), "A04": timedelta(minutes=46)}
FIRST_DUE = FIRST + DELAYS["A03"]
STOP = datetime(2026, 12, 4, 15, 25, tzinfo=UTC)
PRODUCTS = {"A03": "city-live-hour", "A04": "station-city-hour"}
USER = "local-city-observer"
CREDIT = "中国环境监测总站 · 全国城市空气质量实时发布平台"


def seed(password):
    from collection.models import Job
    from collection.registration import install
    from collection.services import change_job
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Permission
    from observations.cnemc_sources import (
        BEIJING_CODE,
        BEIJING_NAME,
        BEIJING_TIMES,
        BEIJING_VERSION,
    )
    from observations.models import CityIdentifier, Product
    from r0810_city_oracle import archived_grants

    require(
        not Product.objects.exists() and not archived_grants() and BEIJING_TIMES == HOURS,
        "study_database",
    )
    users = get_user_model().objects
    operator = users.create_user("local-city-operator")
    operator.user_permissions.set(
        Permission.objects.filter(
            content_type__app_label="observations",
            codename__in={"manage_collection", "run_collection"},
        )
    )
    users.create_user(USER, password=password)
    about = "https://air.cnemc.cn:18007/About/Index"
    result = install(
        operator.pk,
        {
            "namespace": "cnemc",
            "collection_limits": {
                "min_interval_seconds": 45,
                "max_concurrent": 1,
                "period_seconds": 7200,
                "max_requests": 4,
            },
            "products": [
                dict(
                    code=code,
                    attribution=CREDIT,
                    evidence=about,
                    source_reference={
                        "dataset": "CNEMC Beijing "
                        + ("city" if ep == "A03" else "station")
                        + " hourly observations",
                        "version": BEIJING_VERSION,
                    },
                )
                for ep, code in PRODUCTS.items()
            ],
            "jobs": [
                dict(
                    product=code,
                    city_code=BEIJING_CODE,
                    executor=operator.pk,
                    selection={"mode": "all"},
                    cadence=3600,
                    first_due=(FIRST + DELAYS[ep]).isoformat(),
                    standard=dict(
                        series=STANDARD,
                        basis="source_stated",
                        evidence=about,
                        **{"from": "2026-12-04", "until": "2026-12-05"},
                    ),
                )
                for ep, code in PRODUCTS.items()
            ],
        },
    )
    city = CityIdentifier.objects.select_related("city").get(code=BEIJING_CODE)
    require(city.city.name == BEIJING_NAME and city.city.geography == BEIJING_CODE, "city_binding")
    for (endpoint, _), job_id in zip(PRODUCTS.items(), result["jobs"], strict=True):
        change_job(operator.pk, job_id, "resume")
        job = Job.objects.get(pk=job_id)
        require(
            job.enabled
            and job.next_due_at == FIRST + DELAYS[endpoint]
            and job.city_id == city.city_id
            and job.expected_codes is None,
            "job_activation",
        )
    return {
        "city": city.city_id,
        "products": result["products"],
        "jobs": dict(zip(PRODUCTS, result["jobs"], strict=True)),
    }


def marks(root):
    path = root / "stage" / "tasks.jsonl"
    if not path.exists():
        return [], []
    with path.open() as stream:
        events = [json.loads(line) for line in stream if line.endswith("\n")]
    return (
        [e for e in events if e["task"] == "collection.execute_run"],
        [e for e in events if e["task"] == "collection.reconcile_due"],
    )


def worker(root, runtime, *, online):
    # The web process keeps the initially loaded off-mode settings throughout.
    os.environ["CNEMC_MODE"] = "periodic" if online else "off"
    runtime.start(
        "worker", sys.executable, str(Path(local.__file__).resolve()), "_worker", str(root)
    )
    os.environ["CNEMC_MODE"] = "off"


def verify_slots(root, runtime, evidence, base, password, ids, publisher):
    from importlib import reload

    import r0810_city_oracle
    from accounts.models import ServicePulse
    from collection.models import Run, WorkWindow

    def ready():
        for name in ("worker", "beat"):
            runtime.check_process(runtime.children[name])
        return (
            ServicePulse.objects.filter(component="beat", instance=publisher).exists()
            and ServicePulse.objects.filter(component="worker", instance=runtime.node).exists()
        )

    wait_for("Beat and Worker", ready, seconds=30)
    require(
        local.now() < FIRST_DUE and not Run.objects.exists() and not WorkWindow.objects.exists(),
        "requests_before_schedule",
    )
    reader = Client(base).login(USER, password)
    checks = evidence["checks"] = []
    failures = evidence["projection_failures"] = []
    plan = [(hour, ep, hour + delay) for hour in HOURS for ep, delay in DELAYS.items()]

    passed = set()

    def check_stored(slot, *, recheck=False):
        code_head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        try:
            if recheck:
                reload(r0810_city_oracle)
            result = r0810_city_oracle.compare(
                root, reader, base, USER, password, ids, HOURS[:slot]
            )
            checks.append(dict(result, slot=slot, stored_recheck=recheck, verifier_head=code_head))
            passed.add(slot)
        except Exception as exc:
            code = str(exc)
            failure = (
                code
                if isinstance(exc, IsolationError) and code.isidentifier()
                else type(exc).__name__
            )
            failures.append({"slot": slot, "reason": failure, "stored_recheck": recheck})
            print("CHECK FAILED", slot, failure, flush=True)
        (root / "checkpoint.json").write_text(json.dumps(evidence, indent=2, default=str) + "\n")

    def acquired(count):
        for component in ("worker", "beat"):
            runtime.check_process(runtime.children[component])
        runs = list(Run.objects.select_related("window").order_by("created_at"))
        evidence["runs"] = [
            dict(
                endpoint=r.endpoint,
                due=r.scheduled_for,
                target=r.window.target_start,
                reserved=r.reserved_at,
                fetched=r.fetched_at,
                status=r.status,
                reason=r.reason,
                error=r.error_code,
                deliveries=r.deliveries,
                request=r.request_state,
                manifest=r.manifest_count,
            )
            for r in runs
        ]
        require(len(runs) <= len(plan), "unexpected_attempt")
        for r, (hour, ep, due) in zip(runs, plan, strict=False):
            require(
                r.endpoint == ep
                and r.job_id == ids["jobs"][ep]
                and r.scheduled_for == due
                and r.window.target_start == hour
                and r.reason == "scheduled"
                and r.status not in {"paused", "failed", "expired", "coalesced"},
                "source_slot_failed",
            )
        return len(runs) == count and all(
            r.status == "finished" and r.request_state == "responded" and r.deliveries == 1
            for r in runs
        )

    for slot, hour in enumerate(HOURS, 1):
        due = hour + DELAYS["A04"]
        while not acquired(slot * 2):
            require(local.now() < due + timedelta(minutes=4), "slot_timeout")
            # Catch a refusal before the next endpoint, with sparse polling while idle.
            time.sleep(2 if local.now() > hour + DELAYS["A03"] else 8)
        wait_for(
            "Worker completion", lambda target=slot * 2: len(marks(root)[0]) >= target, seconds=12
        )
        print(f"COLLECTED {slot} Beijing release(s)", flush=True)
        runtime.stop("worker")
        if slot == 2:
            runtime.stop("beat")
        require(os.environ["CNEMC_MODE"] == "off", "web_egress_mode")
        # The only process that can fetch is stopped. Exercise the stored result
        # before re-enabling the Worker for the next genuine scheduled release.
        check_stored(slot)
        require(
            Run.objects.filter(reserved_at__isnull=False).count() == slot * 2, "unexpected_fetch"
        )
        if slot == 1:
            worker(root, runtime, online=True)
    attempts, scans = marks(root)
    require(
        len(attempts) == 4
        and all(e["state"] == "SUCCESS" for e in attempts)
        and scans
        and {e["publisher"] for e in scans} == {publisher},
        "natural_delivery",
    )
    require(Run.objects.count() == WorkWindow.objects.count() == 4, "ledger_count")
    evidence["schedule"] = {
        "beat_publishers": 1,
        "execute_tasks": len(attempts),
        "beat_scans": len(scans),
        "readback_worker_stopped": True,
        "worker_restarted_before_second_release": True,
    }
    # A corrected verifier can re-read the same two releases without contacting the source.
    # The supervisor still owns the absolute deadline and removes the entire sample.
    while passed != {1, 2} and local.now() < STOP - timedelta(minutes=3):
        marker = root / "recheck-stored"
        if marker.is_file():
            marker.unlink()
            local.build_frontend(root, dict(os.environ))
            for slot in sorted({1, 2} - passed):
                check_stored(slot, recheck=True)
        time.sleep(2)
    require(passed == {1, 2}, "projection_checks_failed")


def phase(root, runtime, env, evidence, *, preflight=False):
    import django
    from django.core.management import call_command

    sys.path.insert(0, str(local.ROOT / "backend"))
    os.environ.update(
        env,
        S06_RUN=env["AQ_INSTANCE_ID"],
        DJANGO_SETTINGS_MODULE="config.settings",
        AQ_WORKER_NODE=runtime.node,
    )
    django.setup()
    call_command("migrate", interactive=False, verbosity=0)
    frontend = local.build_frontend(root, env)
    password = secrets.token_urlsafe(24)
    with local.sample_lease(env), local.serve(frontend, local_observer=True) as port:
        base = f"http://127.0.0.1:{port}"
        require(
            Client(base).call("/api/v1/cities/1/?product=1")[0] == 403, "anonymous_data_visible"
        )
        command = subprocess.run(
            [sys.executable, __file__, "_seed", str(root)],
            env={**os.environ, "CNEMC_MODE": "periodic", "AQ_SAMPLE_PW": password},
            capture_output=True,
            timeout=35,
            check=False,
        )
        if command.returncode:
            errors = command.stdout.decode(errors="replace").strip().splitlines()[-1:]
            raise IsolationError(
                "seed_" + (errors[0] if errors and errors[0].isidentifier() else "failed")
            )
        ids = json.loads(command.stdout)
        evidence.update(
            city_code="110000",
            planned=[(h + delay).isoformat() for h in HOURS for delay in DELAYS.values()],
            anonymous_status=403,
            application_mode="off",
        )
        if preflight:
            from collection.models import Run
            from r0810_city_oracle import archived_grants

            require(not Run.objects.exists() and not archived_grants(), "preflight_attempt")
            evidence["observation_requests"] = 0
            return
        publisher = uuid4().hex
        os.environ.update(
            AQ_BEAT_LOCK_FILE=str(root / "V02" / "beat.lock"), AQ_BEAT_PUBLISHER_ID=publisher
        )
        worker(root, runtime, online=True)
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
        print("READY single Beat, Beijing C/S", flush=True)
        verify_slots(root, runtime, evidence, base, password, ids, publisher)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("preflight", "run", "_preflight", "_run", "_seed"))
    parser.add_argument("root", nargs="?", type=Path)
    args = parser.parse_args()
    if args.action in {"run", "preflight"}:
        require(local.now() < FIRST_DUE - timedelta(minutes=2), "first_slot_elapsed")
        seconds = int((STOP - local.now()).total_seconds()) if args.action == "run" else 160
        return local.supervised("_" + args.action, seconds, program=__file__)
    if args.action == "_seed":
        from s07_host_guard import check_broker, check_database, check_environment

        env = dict(os.environ, CNEMC_MODE="off")
        env.pop("DJANGO_SETTINGS_MODULE", None)
        require(check_environment(env) == args.root, "wrong_instance")
        local.service_identity(args.root)
        check_broker(env, empty=False)
        check_database(env, empty=False)
        import django

        django.setup()
        try:
            print(json.dumps(seed(os.environ["AQ_SAMPLE_PW"])))
        except Exception as error:
            code = getattr(error, "code", str(error))
            print(code if isinstance(code, str) and code.isidentifier() else type(error).__name__)
            return 1
        return 0
    return local.run(
        args.root,
        first_due=FIRST_DUE,
        until=STOP,
        phase=lambda *a: phase(*a, preflight=args.action == "_preflight"),
        description={
            "domain": "preflight_no_observations"
            if args.action == "_preflight"
            else "CNEMC Beijing C/S",
            "backend_head": subprocess.check_output(
                ["git", "rev-parse", "HEAD"], text=True
            ).strip(),
            "frontend_head": subprocess.check_output(
                ["git", "-C", str(local.FRONTEND), "rev-parse", "HEAD"], text=True
            ).strip(),
        },
    )


if __name__ == "__main__":
    sys.exit(main())
