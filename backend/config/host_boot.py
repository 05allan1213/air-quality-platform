"""Read-only host preflight, followed by the selected supervised services."""

import hmac
import os
import re
import socket
import sys
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from stat import S_ISREG
from urllib.parse import urlsplit
from uuid import uuid4

from .host_config import (
    QUEUES,
    StartupError,
    endpoints,
    private_root,
    require,
)
from .instance_identity import (
    LOCK_KEY,
    LOCK_NAMESPACE,
    admitted_pair,
    broker_ready,
    database,
    pin_orm_pair,
)

if os.name == "nt":
    from .windows_processes import Children
else:
    from .posix_processes import Children


def available_http(host, port):
    try:
        family, kind, proto, _, addr = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)[0]
        listener = socket.socket(family, kind, proto)
        try:
            if os.name == "nt":
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(addr)
        except BaseException:
            listener.close()
            raise
        return listener
    except OSError:
        raise StartupError(
            f"web_port_unavailable: {host}:{port}; choose a free WEB_HOST/WEB_PORT"
        ) from None


def ready_http(host, port, proof, allowed):
    host = {"0.0.0.0": "127.0.0.1", "::": "::1"}.get(host, host)
    client = HTTPConnection(host, port, timeout=1)
    nonce = uuid4().hex
    try:
        client.request("GET", "/health/ready/", headers={"Host": allowed, "X-AQ-Probe": nonce})
        reply = client.getresponse()
        expected = hmac.digest(proof.encode(), nonce.encode(), "sha256").hex()
        return reply.status == 200 and hmac.compare_digest(
            reply.getheader("X-AQ-Ready", ""), expected
        )
    except (OSError, HTTPException):
        return False
    finally:
        client.close()


def pg_time(db):
    return db.execute("SELECT clock_timestamp()").fetchone()[0]


def pulse(db, role, after, instance):
    row = db.execute(
        "SELECT instance, observed_at, subscribed_queues FROM accounts_servicepulse "
        "WHERE component = %s AND observed_at >= %s",
        (role, after),
    ).fetchone()
    if not row or row[0] != instance:
        return False
    if role == "worker":
        require(set(row[2] or ()) == QUEUES, "worker_queue_mismatch")
    return True


def beat_ready(db, after, publisher):
    if not pulse(db, "beat", after, publisher):
        return False
    return db.execute(
        """SELECT EXISTS (
            SELECT 1 FROM pg_locks AS l JOIN pg_stat_activity AS a USING (pid)
            WHERE l.locktype = 'advisory' AND l.granted AND l.mode = 'ExclusiveLock'
              AND a.datname = current_database() AND a.usename = current_user
              AND a.application_name = %s AND a.backend_start >= %s
              AND l.classid = %s::oid AND l.objid = %s::oid AND l.objsubid = 2
        )""",
        (f"aq-beat-{publisher}", after, LOCK_NAMESPACE, LOCK_KEY),
    ).fetchone()[0]


def migration_check():
    from django.core import checks
    from django.db import connections
    from django.db.migrations.executor import MigrationExecutor

    conn = connections["default"]
    # Prevent any implicit database write from checks and migration introspection.
    with conn.cursor() as cursor:
        cursor.execute("SET default_transaction_read_only = on")
        cursor.execute("SET statement_timeout = '5s'")
    errors = checks.run_checks()
    require(not any(error.is_serious() for error in errors), "django_system_check_failed")
    executor = MigrationExecutor(conn)
    require(
        not executor.migration_plan(executor.loader.graph.leaf_nodes()),
        "migrations_pending_run_explicit_migrate",
    )
    conn.close()


def storage_paths(values, root):
    paths = {}
    for key in ("AQ_STATIC_ROOT", "S02_STAGE_DIR"):
        if values.get(key):
            path = Path(values[key])
            require(path != root and path.is_relative_to(root), f"outside_host_root_{key}")
            require(path.resolve() == path, f"redirected_{key}")
            if key != "AQ_STATIC_ROOT":
                private_root(path)
            paths[key] = path
    places = list(paths.values())
    if values.get("AQ_PRIVATE_CONFIG_PATH"):
        places.append(Path(values["AQ_PRIVATE_CONFIG_PATH"]))
    if values["POSTGRES_HOST"].startswith("/"):
        places.append(Path(values["POSTGRES_HOST"]))
    broker = urlsplit(values["CELERY_BROKER_URL"])
    if broker.scheme == "redis+socket":
        places.append(Path(broker.path).parent)
    if values.get("AQ_BEAT_LOCK_FILE"):
        places.append(Path(values["AQ_BEAT_LOCK_FILE"]))
    require(
        all(not a.is_relative_to(b) for a in places for b in places if a != b)
        and len(places) == len(set(places)),
        "overlapping_private_and_static_storage",
    )
    return paths


def check_static(static):
    require(static.is_dir(), "staticfiles_missing_run_collectstatic")
    if os.name != "nt":
        require(static.stat().st_uid == os.geteuid(), "staticfiles_owner")
        for line in Path("/proc/self/mountinfo").read_text().splitlines():
            target = Path(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), line.split()[4]))
            require(not target.is_relative_to(static), "staticfiles_mounted_path")
    for folder, dirs, files in os.walk(static):
        require(
            all(
                not (Path(folder) / name).is_symlink() and not (Path(folder) / name).is_junction()
                for name in dirs
            )
            and all(
                S_ISREG(info.st_mode)
                and info.st_nlink == 1
                and not (getattr(info, "st_file_attributes", 0) & 0x400)
                for name in files
                for info in [(Path(folder) / name).lstat()]
            ),
            "staticfiles_redirected_entry",
        )


def check_storage(values, root, *, serve_static):
    from observations.controlled_storage import bound_directory
    from observations.models import StagedInput
    from observations.stage_storage import private_dir

    paths = storage_paths(values, root)
    if serve_static:
        check_static(paths["AQ_STATIC_ROOT"])
    stages = StagedInput.objects.exclude(state="cleared").values_list(
        "volume_generation", flat=True
    )
    generations = list(stages.order_by().distinct()[:2])
    if os.name == "nt":
        require(
            "S02_STAGE_DIR" not in values,
            "Windows_history_uses_private_worker_memory_not_a_disk_directory",
        )
        if generations:
            from observations.windows_stage import identity

            require(
                generations == [identity()[1]],
                "stage_storage_unavailable: restore original H volume identity",
            )
        return
    if "S02_STAGE_DIR" in paths or generations:
        require("S02_STAGE_DIR" in paths, "stage_storage_required")
        try:
            stage = private_dir()
            for generation in generations:
                with bound_directory(stage, generation):
                    pass
        except OSError:
            raise StartupError("stage_storage_unavailable") from None


def launch(
    values,
    backend,
    action,
    development,
    *,
    claim_empty=False,
    recover_pending=False,
    noinput=False,
    history=None,
):
    import django
    from django.db import connections

    root, port, socket_only = endpoints(values, allow_missing_broker=action == "web")
    roles = {"web", "worker", "beat"} if action == "all" else {action} - {"check"}
    if values.get("AQ_S08_FIXTURE_SCHEDULE") == "1":
        require("beat" not in roles, "schedule_fixture_refuses_beat")
        if roles != {"web"}:
            values = values | {"AQ_S08_FIXTURE_SCHEDULE": "0"}
    base = {
        k: os.environ[k]
        for k in (
            "SystemRoot",
            "WINDIR",
            "TEMP",
            "TMP",
            "USERPROFILE",
            "LOCALAPPDATA",
            "APPDATA",
            "HOME",
        )
        if k in os.environ
    }
    environment = (
        base
        | values
        | {
            "PATH": str(Path(sys.executable).parent) if os.name == "nt" else os.defpath,
            "PYTHONUTF8": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "DJANGO_SETTINGS_MODULE": "config.settings",
            "AQ_HOST_OFFLINE": "1",
            "AQ_REQUIRE_REGISTERED_DB": "1",
            "PYTHONPATH": str(backend),
            "S02_STAGE_DIR": values.get("S02_STAGE_DIR", str(root / "history-stage")),
        }
    )
    if action == "admin" and noinput:
        for k in (
            "DJANGO_SUPERUSER_USERNAME",
            "DJANGO_SUPERUSER_PASSWORD",
            "DJANGO_SUPERUSER_EMAIL",
        ):
            if k in os.environ:
                environment[k] = os.environ[k]
        require(environment.get("DJANGO_SUPERUSER_PASSWORD"), "admin_noinput_requires_password")
    # Drivers and children see only admitted variables; proxy/PG/service overrides do not leak in.
    os.environ.clear()
    os.environ.update(environment)
    if action == "upgrade-v101":
        from .instance_setup import upgrade

        upgrade(values)
        return 0
    if action in {"init", "admin", "stage-history"}:
        from django.core.management import call_command

        from .instance_setup import prepare

        django.setup()
        if action == "init":
            static = storage_paths(values, root)["AQ_STATIC_ROOT"]
            if static.exists():
                check_static(static)
            prepare(
                values,
                socket_only=socket_only,
                collect_static=True,
                claim_empty=claim_empty,
                recover_pending=recover_pending,
            )
        else:
            with database(values, socket_only) as db:
                pin_orm_pair(admitted_pair(db, values, socket_only))
                migration_check()
                if action == "admin":
                    call_command("createsuperuser", interactive=not noinput)
                else:
                    actor, archive = history
                    call_command("s02_stage_uci", actor=actor, archive=archive)
        return 0
    with database(values, socket_only) as db:
        # Read-only autocommit keeps each polling snapshot current.
        broker_ready(values, db=db, allow_unavailable=action == "web")
        environment["AQ_EXPECTED_PAIR"] = admitted_pair(db, values, socket_only)
        pin_orm_pair(environment["AQ_EXPECTED_PAIR"])
        django.setup()
        migration_check()
        # Runtime children get normal DB sessions. Parent introspection never writes.
        conn = connections["default"]
        conn.ensure_connection()
        with conn.cursor() as cursor:
            cursor.execute("SET default_transaction_read_only = on")
        try:
            check_storage(values, root, serve_static=bool(roles & {"web"}))
        finally:
            conn.close()
        if action == "check":
            print("[air-quality] config, database, broker and migrations ready", flush=True)
            return 0
        children = Children(root, backend, environment)
        success = True
        with children.lock(roles), children.signals():
            try:
                if "web" in roles:
                    host = values["WEB_HOST"]
                    bind = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
                    proof = uuid4().hex
                    extra = {"AQ_WEB_PROOF": proof}
                    with available_http(host, port) as listener:
                        if development or os.name == "nt":
                            listener.close()
                            args = (
                                ["manage.py", "runserver", bind, "--noreload"]
                                if development
                                else [
                                    "-m",
                                    "waitress",
                                    f"--listen={bind}",
                                    f"--threads={values['WEB_THREADS']}",
                                    "config.wsgi:application",
                                ]
                            )
                            children.start("web", args, extra_env=extra)
                        else:
                            listener.listen()
                            children.start(
                                "web",
                                [
                                    "-m",
                                    "gunicorn",
                                    "config.wsgi:application",
                                    "-c",
                                    "python:config.gunicorn_local",
                                    "--threads",
                                    values["WEB_THREADS"],
                                    "--bind",
                                    f"fd://{listener.fileno()}",
                                ],
                                pass_fds=(listener.fileno(),),
                                extra_env=extra,
                            )
                    children.ready(
                        "web",
                        lambda: ready_http(
                            host, port, proof, values["DJANGO_ALLOWED_HOSTS"].split(",")[0]
                        ),
                        30,
                    )
                if "worker" in roles:
                    children.start(
                        "s03_reconcile_due",
                        ["manage.py", "s03_reconcile_due"],
                        role="worker",
                        quiet=True,
                    )
                    children.wait("s03_reconcile_due", 30)
                    after = pg_time(db)
                    node = values["AQ_WORKER_NODE"]
                    children.start(
                        "worker",
                        [
                            "-m",
                            "celery",
                            "-A",
                            "config",
                            "worker",
                            "-l",
                            "WARNING",
                            "-n",
                            node,
                            "-Q",
                            ",".join(sorted(QUEUES)),
                            "--concurrency=1",
                            *(["--pool=solo"] if os.name == "nt" else []),
                        ],
                        quiet=True,
                    )
                    children.ready("worker", lambda: pulse(db, "worker", after, node), 20)
                if "beat" in roles:
                    after = pg_time(db)
                    publisher = uuid4().hex
                    children.start(
                        "beat",
                        ["-m", "celery", "-A", "config", "beat", "-l", "WARNING"],
                        extra_env={"AQ_BEAT_PUBLISHER_ID": publisher},
                        quiet=True,
                    )
                    children.ready("beat", lambda: beat_ready(db, after, publisher), 16)
                if "web" in roles:
                    print(f"[air-quality] API http://{bind}/health/ready/", flush=True)
                children.serve()
            except InterruptedError:
                pass
            finally:
                success = children.stop()
        return int(not success)
