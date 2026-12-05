"""Explicit preparation and read-only admission for a registered instance."""

import os
import sys
from pathlib import Path

from django.core.management import call_command
from redis import Redis

from .beat_guard import COMPOSE_FILE, LOCK_MARKER, MODE_MARKER, LockFile
from .host_config import BROKER_MARKER, StartupError, broker_ready, database, require


def registration(db, path):
    row = db.execute(
        "SELECT current_setting(%s, true), current_setting(%s, true)", (LOCK_MARKER, MODE_MARKER)
    ).fetchone()
    require(
        row[1] in {"compose" if path == COMPOSE_FILE else "host", "shared"},
        "beat_mode_unregistered",
    )
    return row[0]


def register_broker(values):
    url = values["CELERY_BROKER_URL"].replace("redis+socket://", "unix://", 1)
    with Redis.from_url(url, socket_timeout=2, socket_connect_timeout=2) as redis:
        require(redis.connection_pool.connection_kwargs.get("db", 0) == 0, "broker_db")
        if url.startswith("unix://"):
            require(redis.info("server")["tcp_port"] == 0, "broker_not_socket_only")
        # INFO keyspace covers every logical DB; atomically claim only a pristine broker.
        ok = redis.eval(
            """
            if redis.call('GET', KEYS[1]) == ARGV[1] then return 1 end
            if redis.call('INFO', 'keyspace'):find('db%d+:') then return 0 end
            redis.call('SET', KEYS[1], ARGV[1]); return 1
        """,
            1,
            BROKER_MARKER,
            values["AQ_INSTANCE_ID"],
        )
        require(ok == 1, "broker_identity")
    broker_ready(values)


def prepare(values, *, socket_only, collect_static):
    path = Path(values["AQ_BEAT_LOCK_FILE"])
    with database(values, socket_only) as db:
        lock = LockFile.open(path)
        try:
            lock.verify(registration(db, path))
            register_broker(values)
            call_command("migrate", interactive=False)
            call_command("init_public_catalog")
            if collect_static:
                call_command("collectstatic", interactive=False, verbosity=0)
        finally:
            lock.close()


def container_main():
    import django

    from .host_boot import migration_check
    from .service_health import check_generation, start_generation

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    django.setup()
    role, *command = sys.argv[1:]
    if role == "init":
        prepare(os.environ, socket_only=False, collect_static=False)
    elif role == "admin":
        with database(os.environ, False):
            migration_check()
            call_command("createsuperuser", *command)
    elif role == "health":
        (component,) = command
        with database(os.environ, False) as db:
            check_generation(db, component)
    else:
        require(role in {"web", "worker", "beat"} and command, "unknown_service_role")
        with database(os.environ, False) as db:
            if role != "web":
                broker_ready(os.environ)
            migration_check()
            if role in {"worker", "beat"}:
                start_generation(db, role)
        os.execvp(command[0], command)


if __name__ == "__main__":
    try:
        container_main()
    except StartupError as exc:
        sys.exit(f"[air-quality] {exc}")
    except Exception as exc:
        # Driver exceptions can include endpoints and credentials.
        sys.exit(f"[air-quality] setup_or_start_failed_{type(exc).__name__}")
