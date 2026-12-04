#!/usr/bin/env python3
"""V15 forward migration of a frozen S06 fixture inside the guarded R instance."""

import argparse
import json
import os
import secrets
import shutil
import subprocess
import sys
import tarfile
import tempfile
from contextlib import contextmanager
from datetime import datetime
from io import BytesIO
from pathlib import Path

import verify_s06
from s01_runtime import ROOT
from s06_guard import check_database, check_environment, require
from s06_sandbox import BASELINE_MOUNT, check_network
from s07_contract_upgrade import csrf, diagnostic, parse, session

BASELINE = "8de867853c470393617bc7ee14bb692a97fe8c5c"
BASELINE_SOURCE = "598e00c2db1d39918b2e5eecb64f35956de26c38c4ebed944401c34caa66c632"
USERNAME = "s07-upgrade-fixture"
SCRIPT = ROOT / "scripts/s07_regression_upgrade.py"
FROZEN_HELPERS = ".s06-helpers"
APPEND_ONLY_METADATA = ("auth_permission", "django_content_type", "django_migrations")
DISPOSE_TASK = "observations.dispose"


@contextmanager
def baseline(root, receipt):
    files = (*verify_s06.SOURCE_FILES, *verify_s06.SOURCE_DIRS)
    archive = subprocess.check_output(
        ["git", "archive", "--format=tar", BASELINE, "--", *files], cwd=ROOT, timeout=20
    )
    with tempfile.TemporaryDirectory(prefix="s07-baseline-", dir=root) as directory:
        tree = Path(directory)
        with tarfile.open(fileobj=BytesIO(archive), mode="r:") as source:
            source.extractall(tree, filter="data")
        digest = subprocess.check_output(
            [
                sys.executable,
                "-IBc",
                "import runpy, sys; print(runpy.run_path(sys.argv[1])['source_hash']())",
                str(tree / "scripts/s01_runtime.py"),
            ],
            cwd=tree,
            timeout=10,
            text=True,
        ).strip()
        require(digest == BASELINE_SOURCE, "s06_frozen_source_fingerprint")
        helpers = tree / "backend" / FROZEN_HELPERS
        helpers.mkdir()
        for name in ("s05_support.py", "s05_http.py"):
            shutil.copyfile(tree / "tests" / name, helpers / name)
        shutil.copyfile(tree / "scripts" / "s06_settings.py", helpers / "s06_settings.py")
        receipt["baseline"] = {
            "commit": BASELINE,
            "source": digest,
            "mounted_subtree": "backend",
            "frozen_helpers": sorted(path.name for path in helpers.iterdir()),
        }
        yield tree / "backend"


def table_columns():
    from django.db import connection

    with connection.cursor() as query:
        query.execute(
            """SELECT table_name, array_agg(column_name::text ORDER BY ordinal_position)
            FROM information_schema.columns
            WHERE table_schema = 'public' GROUP BY table_name ORDER BY table_name"""
        )
        return dict(query.fetchall())


def database_snapshot(*, reference=None, before_upgrade=False):
    from django.db import connection, transaction

    with transaction.atomic(), connection.cursor() as query:
        query.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        query.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1")
        snapshots = {}
        for (table,) in query.fetchall():
            name = connection.ops.quote_name(table)
            projection = "t.*"
            where, params = "", []
            if reference is not None:
                if table not in reference["columns"]:
                    continue
                columns = list(reference["columns"][table])
                if table == "django_celery_beat_periodictasks":
                    # Parking the old schedule advances Beat's change marker.
                    columns.remove("last_update")
                projected = [connection.ops.quote_name(column) for column in columns]
                if before_upgrade and table == "django_celery_beat_periodictask":
                    projected[columns.index("enabled")] = (
                        "CASE WHEN task = %s THEN false ELSE enabled END AS enabled"
                    )
                    params.append(DISPOSE_TASK)
                projection = ", ".join(projected)
                if table in reference["metadata_max_id"]:
                    where = "WHERE t.id <= %s"
                    params.append(reference["metadata_max_id"][table])
                if table == "auth_permission":
                    where += " AND NOT (t.id = ANY(%s))"
                    params.append(reference["retired_permission_ids"])
            query.execute(
                f"""SELECT count(*), md5(coalesce(string_agg(row::text, E'\n' ORDER BY row::text), ''))
                    FROM (SELECT to_jsonb(r) AS row FROM
                        (SELECT {projection} FROM {name} AS t {where}) r) AS rows""",
                params,
            )
            snapshots[table] = list(query.fetchone())
        return snapshots


def retired_permissions():
    from django.contrib.auth.models import Permission
    from django.db.models import Q

    return Permission.objects.filter(
        Q(content_type__app_label="observations")
        & (
            Q(content_type__model__in=("usegrant", "dispositionjob"))
            | Q(content_type__model="product", codename="manage_grants")
        )
        | Q(
            content_type__app_label="accounts",
            content_type__model="accountstate",
            codename__in=("manage_backups", "restore_backup"),
        )
    )


def comparison_reference():
    from django.db import connection

    with connection.cursor() as query:
        limits = {}
        for table in APPEND_ONLY_METADATA:
            query.execute(f"SELECT max(id) FROM {connection.ops.quote_name(table)}")
            limits[table] = query.fetchone()[0]
    return {
        "columns": table_columns(),
        "metadata_max_id": limits,
        "retired_permission_ids": list(retired_permissions().values_list("pk", flat=True)),
    }


def migration_state():
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor

    executor = MigrationExecutor(connection)
    leaves = executor.loader.graph.leaf_nodes()
    return {
        "leaves": sorted(map(list, leaves)),
        "pending": [
            [migration.app_label, migration.name, backwards]
            for migration, backwards in executor.migration_plan(leaves)
        ],
    }


def seed():
    import django
    from django.core.management import call_command

    django.setup()
    import config.settings
    import s05_http
    import s05_support
    import s06_settings
    from accounts.models import AccountState
    from collection.models import Job, Run, WorkWindow
    from django.contrib.auth import get_user_model
    from django_celery_beat.models import PeriodicTask, PeriodicTasks
    from observations.models import CityRevision, DispositionJob
    from observations.policy import revoke_grant
    from s05_support import HOUR, START, authorize, candidate, city, ingest, product

    require(Path(config.settings.__file__).is_relative_to(BASELINE_MOUNT), "wrong_s06_seed_code")
    require(
        all(
            Path(helper.__file__).is_relative_to(BASELINE_MOUNT / FROZEN_HELPERS)
            for helper in (s05_http, s05_support, s06_settings)
        ),
        "wrong_s06_fixture_helpers",
    )
    call_command("migrate", interactive=False, verbosity=0)
    password = secrets.token_urlsafe(24)
    user = get_user_model().objects.create_user(USERNAME, password=password, is_superuser=True)
    AccountState.objects.create(user=user)
    item = product("s07-forward-C", "C")
    owner = city(item)
    rights = authorize(user, item)
    ingest(user, item, [candidate(item, token=1, value="10")])
    ingest(user, item, [candidate(item, token=2, value="11")])
    require(CityRevision.objects.filter(key__product=item).count() == 2, "seed_revisions")
    job = Job.objects.create(product=item, executor=user, city=owner, profile="f-exact-v1")
    window = WorkWindow.objects.create(
        product=item,
        scope_key="F-city",
        profile=job.profile,
        target_start=START,
        target_end=START + HOUR,
        closed_at=START + HOUR,
        result="complete",
    )
    Run.objects.create(
        window=window,
        job=job,
        actor=user,
        executor=user,
        reason="manual",
        status="finished",
        result="complete",
        started_at=START,
        finished_at=START + HOUR,
    )
    revoke_grant(user.pk, rights["retain_normalized"].pk, "F upgrade disposition witness")
    job = DispositionJob.objects.get(product=item, reason="revocation")
    require(
        job.completed_at is None and job.boundary_grant_id is not None, "seed_pending_disposition"
    )
    with session() as client:
        csrf(client)
        response = client.post(
            "/api/v1/auth/login/", json={"username": USERNAME, "password": password}
        )
        parse(response, 200, "s06_fixture_login")
        require(
            parse(client.get("/api/v1/me/"), 200, "s06_session")["username"] == USERNAME,
            "s06_session_owner",
        )
        cookie = client.cookies.get("sessionid")
    require(cookie, "s06_missing_session")
    reference = comparison_reference()
    require(reference["retired_permission_ids"], "missing_s06_retired_permissions")
    disposals = PeriodicTask.objects.filter(task=DISPOSE_TASK, enabled=True).count()
    marker = PeriodicTasks.last_change()
    require(disposals >= 2 and marker is not None, "s06_active_disposition_schedule")
    return {
        "session": cookie,
        "database": database_snapshot(),
        "preserved": database_snapshot(reference=reference, before_upgrade=True),
        "reference": reference,
        "dispositions": disposals,
        "beat_marker": marker.isoformat(),
        "migrations": migration_state(),
    }


def upgrade(result, env):
    import django
    from django.core.management import call_command

    require(os.statvfs(BASELINE_MOUNT).f_flag & os.ST_RDONLY, "s06_baseline_mount_not_read_only")
    old = subprocess.run(
        [sys.executable, "-BP", str(SCRIPT), "--old"],
        cwd=BASELINE_MOUNT,
        env=env
        | {
            "PYTHONPATH": os.pathsep.join(
                map(str, (BASELINE_MOUNT, BASELINE_MOUNT / FROZEN_HELPERS, ROOT / "scripts"))
            )
        },
        check=False,
        capture_output=True,
        text=True,
        timeout=75,
    )
    if old.returncode:
        result["old_seed"] = json.loads(old.stdout) if old.stdout else {"exit": old.returncode}
    require(old.returncode == 0, f"s06_writers_fixture_exit_{old.returncode}")
    original = json.loads(old.stdout)
    result["old_writers_exited"] = True
    result["s06"] = original["migrations"]
    require(not result["s06"]["pending"], "s06_pending_migrations")
    django.setup()
    from django.contrib.auth.models import Permission
    from django_celery_beat.models import PeriodicTask, PeriodicTasks

    result["s07_before"] = migration_state()
    pending = result["s07_before"]["pending"]
    require(pending and all(not step[-1] for step in pending), "expected_forward_only_migration")
    call_command("migrate", interactive=False, verbosity=0)
    result["s07_first"] = migration_state()
    require(not result["s07_first"]["pending"], "pending_s07_migrations")
    first = database_snapshot()
    call_command("migrate", interactive=False, verbosity=0)
    result["s07_second"] = migration_state()
    require(result["s07_first"] == result["s07_second"], "second_migration_drift")
    after = database_snapshot()
    require(after == first, "second_migration_row_drift")
    before = original["database"]
    retained = database_snapshot(reference=original["reference"])
    expected = original["preserved"]
    require(
        not retired_permissions().exists()
        and not Permission.objects.filter(
            pk__in=original["reference"]["retired_permission_ids"]
        ).exists(),
        "obsolete_permission_not_retired",
    )
    result["retired_permissions"] = len(original["reference"]["retired_permission_ids"])
    marker = PeriodicTasks.last_change()
    require(
        PeriodicTask.objects.filter(task=DISPOSE_TASK, enabled=False).count()
        == original["dispositions"]
        and not PeriodicTask.objects.filter(task=DISPOSE_TASK, enabled=True).exists()
        and marker is not None
        and marker > datetime.fromisoformat(original["beat_marker"]),
        "old_disposition_schedule_not_parked",
    )
    result["parked_disposition_schedules"] = original["dispositions"]
    result["tables"] = {
        table: {
            "s06_rows": before[table][0] if table in before else None,
            "current_rows": after[table][0] if table in after else None,
            "contents_preserved": retained.get(table) == expected.get(table),
        }
        for table in sorted(before.keys() | after.keys())
    }
    require(retained == expected, "old_row_drift")
    require(
        all(not after[table][0] for table in after.keys() - before.keys()),
        "unexpected_new_data_table_rows",
    )
    with session() as client:
        client.cookies.set("sessionid", original["session"])
        response = client.get("/api/v1/me/")
        result["old_session_http"] = response.status_code
        require(
            response.status_code == 200 and response.json()["username"] == USERNAME,
            "s07_session_preservation",
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inside", choices=("upgrade",), help=argparse.SUPPRESS)
    parser.add_argument("--old", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.old or args.inside == "upgrade":
        env = os.environ.copy()
        root = check_environment(env)
        check_network()
        check_database(env, expected_marker=env["S06_RUN"], empty=True)
        if args.old:
            require(Path.cwd() == BASELINE_MOUNT, "s06_seed_cwd")
            try:
                original = seed()
            except Exception as error:
                print(json.dumps(diagnostic(error)), flush=True)
                return 1
            print(json.dumps(original), flush=True)
            return 0
        result = {"scope": "V15-R-forward", "origin": "F", "status": "FAIL"}
        try:
            upgrade(result, env)
            result["status"] = "PASS"
        except Exception as error:
            result["error"] = diagnostic(error)
        finally:
            (root / "upgrade.json").write_text(json.dumps(result, indent=2) + "\n")
        return int(result["status"] != "PASS")
    require(args.inside is None, "invalid_regression_entry")
    sandbox = verify_s06.sandbox_command

    def command(env, snapshot, action, *selectors, old=None):
        argv = sandbox(env, snapshot, action, *selectors, old=old)
        if action != "upgrade":
            return argv
        require(argv[-2:] == [str(ROOT / "scripts/s06_sandbox.py"), "upgrade"], "sandbox_entry")
        return [*argv[:-2], str(SCRIPT), "--inside", "upgrade"]

    verify_s06.baseline_code = baseline
    verify_s06.sandbox_command = command
    sys.argv[1:] = ["upgrade"]
    return verify_s06.main()


if __name__ == "__main__":
    sys.exit(main())
