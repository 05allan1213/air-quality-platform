#!/usr/bin/env python3
"""Check the A01 sample boundary against a disposable supervised PostgreSQL and authored F."""

import json
import os
import secrets
import shlex
import subprocess
import sys
from contextlib import ExitStack
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode
from wsgiref.simple_server import make_server

import r0810_live_national as runner
from r08_l_chain import packet, running
from s01_runtime import ROOT, Client, wait_for
from s06_guard import IsolationError, require
from s06_runtime import QuietHTTP
from verify_s07_host import cluster, environment, make_root, register_startup_lock


def detached_probe():
    import django

    private = json.load(sys.stdin)
    os.environ.update(private["environment"])
    sys.path.insert(0, str(ROOT / "backend"))
    django.setup()
    from collection.models import Run
    from observations.national_source import check_sample_access, publication_runs
    from observations.policy import Denied

    run = Run.objects.select_related("job__product").get(pk=private["run"])
    require(not publication_runs(run.job.product).exists(), "outside_supervisor_sample_visible")
    try:
        check_sample_access()
    except Denied as exc:
        require(exc.code == "outside_source_sample", "unexpected_boundary_error")
    else:
        raise IsolationError("outside_supervisor_sample_access")


def exercise(env):
    import django
    from django.core.management import call_command

    django.setup()
    call_command("migrate", interactive=False, verbosity=0)
    from collection import services
    from collection.models import Job, Run
    from django.contrib.auth import get_user_model
    from django.core.wsgi import get_wsgi_application
    from django.db import connection, transaction
    from django.db.backends.utils import CursorWrapper
    from legacy_receipts import grant_count
    from observations.models import CityObservation
    from observations.national_source import SAMPLE_DEADLINE, check_sample_access, publication_runs
    from observations.policy import Denied, clock

    actual_execute = CursorWrapper.execute
    sample_clock = runner.FIRST_DUE

    def execute(cursor, sql, params=None):
        # Pin the predicate's PostgreSQL clock, not the Python application clock.
        if isinstance(sql, str) and "clock_timestamp()" in sql:
            sql = sql.replace("clock_timestamp()", f"TIMESTAMPTZ '{sample_clock.isoformat()}'")
        return actual_execute(cursor, sql, params)

    def check_denied(function, code):
        try:
            function()
        except Denied as exc:
            require(exc.code == code, "unexpected_boundary_error")
        else:
            raise IsolationError("boundary_operation_allowed")

    with patch.object(CursorWrapper, "execute", execute), ExitStack() as lifetime:
        check_denied(check_sample_access, "outside_source_sample")
        lifetime.enter_context(runner.sample_lease(env))
        Path(env["AQ_HOST_ROOT"], "arm-request").unlink()
        _, job_id, _ = runner.seed(secrets.token_urlsafe(24))
        Job.objects.filter(pk=job_id).update(enabled=True, next_due_at=runner.FIRST_DUE)
        job = Job.objects.get(pk=job_id)
        user = "a01-probe-reviewer"
        password = secrets.token_urlsafe(24)
        get_user_model().objects.create_superuser(user, password=password)
        with patch.object(services, "publish") as publish:
            services.scheduled(job_id)
            run = Run.objects.get(job_id=job_id)
            publish.assert_called_once_with(run.pk)
        body = json.dumps(packet(runner.FIRST, [("999999", 40)])).encode()
        with patch.object(
            services.cnemc_jobs.cnemc, "fetch", return_value=(body, clock())
        ) as fetch:
            services.execute(run.pk)
            fetch.assert_called_once()
        run.refresh_from_db()
        require(run.status == "finished" and run.batch_id, "fixture_write_failed")
        key = CityObservation.objects.get(product_id=job.product_id)
        require(key.indicator == "AQI" and grant_count() == 0, "unverified_probe_rows")
        visible = publication_runs(job.product)
        require(visible.filter(pk=run.pk).exists(), "sample_lineage_unavailable")

        with running(
            make_server("127.0.0.1", 0, get_wsgi_application(), handler_class=QuietHTTP)
        ) as port:
            reader = Client(f"http://127.0.0.1:{port}").login(user, password)
            product = job.product_id
            scopes = {
                "national": runner.API
                + "?"
                + urlencode(dict(product=product, at=runner.FIRST.isoformat())),
                "exact": "/api/v1/observations/current/?"
                + urlencode(
                    dict(
                        product=product,
                        city=key.city_id,
                        indicator=key.indicator,
                        observed_at=runner.FIRST.isoformat(),
                        standard_series=key.standard_series,
                        window_definition=key.window_definition,
                        report_kind=key.report_kind,
                    )
                ),
                "ledger": f"/api/v1/admin/collection-windows/{run.window_id}/",
            }
            status, national = reader.call(scopes["national"])
            require(status == 200 and len(national["results"]) == 1, "national_sample_unavailable")
            status, exact = reader.call(scopes["exact"])
            require(status == 200 and exact["count"] == 1, "exact_sample_unavailable")
            status, ledger = reader.call(scopes["ledger"])
            require(status == 200 and ledger["coverage"]["V"] == 1, "ledger_sample_unavailable")

            with transaction.atomic(), connection.cursor() as cur:
                cur.execute("SELECT set_config('airquality.s07_instance', 'wrong-instance', true)")
                require(not visible.exists(), "wrong_database_marker_visible")

            def no_sample():
                for name, path in scopes.items():
                    status, payload = reader.call(path)
                    if name == "ledger":
                        require(status == 403, "expired_ledger_visible")
                    else:
                        require(
                            status == 200 and not payload["results"], "expired_observation_visible"
                        )

            sample_clock = SAMPLE_DEADLINE
            require(not visible.exists(), "built_before_deadline_query_visible")
            check_denied(check_sample_access, "outside_source_sample")
            no_sample()
            sample_clock = runner.FIRST_DUE + timedelta(minutes=1)

            detached = subprocess.run(
                [
                    "systemd-run",
                    "--user",
                    "--quiet",
                    "--pipe",
                    "--wait",
                    "--collect",
                    f"--working-directory={ROOT}",
                    sys.executable,
                    __file__,
                    "_detached",
                ],
                input=json.dumps(
                    {
                        "environment": env
                        | {
                            key: os.environ[key]
                            for key in ("RUNTIME_DIRECTORY", "DJANGO_SETTINGS_MODULE")
                        },
                        "run": str(run.pk),
                    }
                ),
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            require(detached.returncode == 0, "detached_process_probe_failed")

            pending = visible.filter(pk=run.pk)
            with transaction.atomic(), connection.cursor() as cur:
                cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
                require(visible.exists(), "sample_missing_before_release")
                lifetime.close()
                require(not pending.exists(), "built_before_release_query_visible")
                require(Run.objects.filter(pk=run.pk).exists(), "probe_data_missing")
            require(not publication_runs(job.product).exists(), "disarmed_sample_visible")
            check_denied(check_sample_access, "outside_source_sample")
            no_sample()

            # Only the probe reacquires the lock to exercise an unplanned disconnect.
            with runner.sample_lease(env) as session:
                require(visible.exists(), "sample_missing_before_disconnect")
                pending = visible.filter(pk=run.pk)
                session.close()
                wait_for("sample lease disconnect", lambda: not pending.exists(), seconds=3)
                no_sample()

        return {
            "registration_and_fixture_write": "PASS",
            "authenticated_national_exact_and_ledger": "PASS",
            "wrong_database_marker": "PASS",
            "database_clock_cutoff": "PASS",
            "detached_process_with_the_same_database_config": "PASS",
            "old_queryset_after_release_in_same_repeatable_read_transaction": "PASS",
            "unplanned_supervisory_disconnect": "PASS",
            "disarmed_runtime": "PASS",
            "external_requests": 0,
        }


def probe(root):
    runner.service_identity(root)
    env = environment(root.name, root)
    outcome = {"origin": "F", "status": "FAIL", "rejections": []}
    try:
        runner.setup_lock(root)
        with cluster(env, outcome):
            register_startup_lock(env, outcome)
            (root / "arm-request").touch(mode=0o600, exist_ok=False)
            os.environ.update(env, CNEMC_MODE="periodic", DJANGO_SETTINGS_MODULE="config.settings")
            sys.path.insert(0, str(ROOT / "backend"))
            outcome.update(exercise(env))
        outcome["status"] = "PASS"
    finally:
        (root / "result.json").write_text(json.dumps(outcome, indent=2) + "\n")


def main():
    if sys.argv[1:] == ["_detached"]:
        detached_probe()
        return 0
    if len(sys.argv) == 3 and sys.argv[1] == "_probe":
        probe(Path(sys.argv[2]))
        return 0
    require(len(sys.argv) == 1, "invalid_sample_probe_args")
    root = make_root("s07-b-" + secrets.token_hex(6))
    python, script = sys.executable, str(Path(__file__).resolve())
    post = shlex.join([python, runner.__file__, "_cleanup", str(root)])
    print(root, flush=True)
    return subprocess.run(
        [
            "systemd-run",
            "--user",
            "--pipe",
            "--wait",
            "--collect",
            f"--unit={runner.unit_name(root)}",
            f"--working-directory={ROOT}",
            f"--setenv=PATH={os.environ['PATH']}",
            "--property=RuntimeMaxSec=90s",
            "--property=KillMode=control-group",
            "--property=TimeoutStopSec=45s",
            f"--property=RuntimeDirectory={runner.unit_name(root)}",
            "--property=RuntimeDirectoryMode=0700",
            f"--property=ExecStopPost={post}",
            python,
            script,
            "_probe",
            str(root),
        ],
        check=False,
    ).returncode


if __name__ == "__main__":
    sys.exit(main())
