#!/usr/bin/env python3
"""Run the air-quality Web API, Worker and scheduler on native Windows or Linux."""

import argparse
import importlib.util
import os
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "component",
        nargs="?",
        default="all",
        choices=(
            "all",
            "web",
            "worker",
            "beat",
            "check",
            "init",
            "admin",
            "upgrade-v101",
            "stage-history",
        ),
    )
    parser.add_argument("--dev", action="store_true", help="use Django's development HTTP server")
    parser.add_argument("--env-file", metavar="FILE", help="read a dedicated 0600 host config")
    parser.add_argument(
        "--claim-empty",
        action="store_true",
        help="init: explicitly claim a dedicated empty DB and Redis server",
    )
    parser.add_argument(
        "--noinput",
        action="store_true",
        help="admin: use Django superuser environment instead of prompting",
    )
    parser.add_argument("--actor", help="stage-history: authorized account")
    parser.add_argument("--archive", type=Path, help="stage-history: lawful local UCI archive")
    parser.add_argument(
        "--recover-pending",
        action="store_true",
        help="init --claim-empty: replace only an unfinished new pair after its empty Redis restarted",
    )
    args = parser.parse_args()
    if args.recover_pending and not args.claim_empty:
        parser.error("--recover-pending requires init --claim-empty")
    if (
        (args.actor or args.archive)
        and args.component != "stage-history"
        or args.component == "stage-history"
        and (not args.actor or not args.archive)
    ):
        parser.error("stage-history requires --actor USER --archive FILE")
    if args.noinput and args.component != "admin":
        parser.error("--noinput requires admin")
    if args.claim_empty and args.component != "init":
        parser.error("--claim-empty requires init")
    if args.dev and args.component not in {"all", "web"}:
        parser.error("--dev requires all or web")
    if sys.platform not in {"linux", "win32"} or sys.version_info[:2] != (3, 13):
        parser.exit(1, "[air-quality] Windows or Linux with Python 3.13 is required\n")
    for module in (
        "django",
        "celery",
        "psycopg",
        "redis",
        "waitress" if os.name == "nt" else "gunicorn",
        "whitenoise",
    ):
        if importlib.util.find_spec(module) is None:
            parser.exit(
                1, f"[air-quality] missing dependency {module}; prepare with uv sync --locked\n"
            )
    backend = Path(__file__).resolve().parent / "backend"
    original_environment = os.environ.copy()
    sys.path.insert(0, str(backend))
    from config.host_config import StartupError, config_values

    try:
        values = config_values(
            original_environment, args.env_file, initialize=args.component == "init"
        )
        from config.host_boot import launch

        return launch(
            values,
            backend,
            args.component,
            args.dev,
            claim_empty=args.claim_empty,
            recover_pending=args.recover_pending,
            noinput=args.noinput,
            history=(args.actor, args.archive) if args.component == "stage-history" else None,
        )
    except StartupError as exc:
        print(f"[air-quality] {exc}", file=sys.stderr)
    except (OSError, ValueError) as exc:
        print(f"[air-quality] startup_failed_{type(exc).__name__}", file=sys.stderr)
    except Exception as exc:
        # Driver exceptions include the private endpoint or configuration.
        print(f"[air-quality] startup_service_error_{type(exc).__name__}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
