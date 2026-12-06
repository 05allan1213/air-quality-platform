"""Explicit preparation and read-only admission for a registered instance."""

import getpass
import os
import sys

from django.core.management import call_command

from .host_config import StartupError, require
from .instance_identity import (
    admitted_pair,
    broker_ready,
    database,
    initialize,
    pg_target,
    pin_orm_pair,
    redis_target,
    retire_legacy,
)


def prepare(values, *, socket_only, collect_static, claim_empty=False, recover_pending=False):
    def migrate(pair):
        pin_orm_pair(pair)
        call_command("migrate", interactive=False)
        call_command("init_public_catalog")
        if collect_static:
            call_command("collectstatic", interactive=False, verbosity=0)

    initialize(values, socket_only, claim_empty, migrate, recover_pending=recover_pending)


def upgrade(values):
    print(
        f"Offline v1.0.1 upgrade: PostgreSQL {pg_target(values)}; Redis {redis_target(values)}",
        flush=True,
    )
    user = input("One-time database administrator login: ").strip()
    require(user, "administrator_login_required")
    retire_legacy(values, user, getpass.getpass("One-time administrator password: "))
    print("Old Beat admission retired. Run explicit init with the original endpoints.")


def container_main():
    import django

    from .host_boot import migration_check
    from .service_health import check_generation, start_generation

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    django.setup()
    role, *command = sys.argv[1:]
    if role == "init":
        require(
            command in ([], ["--claim-empty"], ["--claim-empty", "--recover-pending"]),
            "invalid_init_option",
        )
        prepare(
            os.environ,
            socket_only=False,
            collect_static=False,
            claim_empty=bool(command),
            recover_pending="--recover-pending" in command,
        )
    elif role == "upgrade-v101":
        upgrade(os.environ)
    elif role == "admin":
        with database(os.environ, False) as db:
            pin_orm_pair(admitted_pair(db, os.environ, False))
            migration_check()
            call_command("createsuperuser", *command)
    elif role == "health":
        (component,) = command
        with database(os.environ, False) as db:
            check_generation(db, component)
    else:
        require(role in {"web", "worker", "beat"} and command, "unknown_service_role")
        with database(os.environ, False) as db:
            pin_orm_pair(admitted_pair(db, os.environ, False))
            broker_ready(os.environ, db=db, allow_unavailable=role == "web")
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
