"""Create private configuration for a NEW local instance (never opens a service)."""

import argparse
import os
import re
import secrets
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path(".runtime"))
    for key, port in (("pg", 55432), ("redis", 56379), ("web", 8000), ("frontend", 8080)):
        parser.add_argument(f"--{key}-port", type=int, default=port)
    args = parser.parse_args()
    root = args.directory.absolute()
    if root != root.resolve() or not re.fullmatch(r"/[A-Za-z0-9._/-]+", str(root)):
        parser.error(
            "choose a local absolute path without symlinks, spaces or shell metacharacters"
        )
    ports = (args.pg_port, args.redis_port, args.web_port, args.frontend_port)
    if (
        len(set(ports)) != len(ports)
        or not all(1024 <= p <= 65535 for p in ports)
        or args.pg_port == 5432
        or args.redis_port == 6379
    ):
        parser.error("use distinct unprivileged ports and dedicated PG/Redis endpoints")
    os.umask(0o077)
    try:
        root.mkdir(mode=0o700)
    except FileExistsError:
        parser.exit(1, f"{root} already exists. Reuse its settings or select a new directory.\n")
    (root / "custody").mkdir()
    instance = "aq-" + secrets.token_hex(6)
    common = dict(
        AQ_INSTANCE_ID=instance,
        POSTGRES_DB="air_quality",
        POSTGRES_USER="air_app",
        POSTGRES_PASSWORD=secrets.token_hex(24),
        DJANGO_SECRET_KEY=secrets.token_hex(40),
        WEB_PORT=args.web_port,
        COOKIE_SECURE=0,
        DJANGO_ALLOWED_HOSTS="127.0.0.1,localhost",
    )
    redis_password = secrets.token_hex(24)
    compose = common | dict(
        COMPOSE_PROJECT_NAME=instance,
        AQ_HOST_ROOT=root,
        POSTGRES_ADMIN_PASSWORD=secrets.token_hex(24),
        REDIS_PASSWORD=redis_password,
        PG_HOST_PORT=args.pg_port,
        REDIS_HOST_PORT=args.redis_port,
        FRONTEND_PORT=args.frontend_port,
    )
    native = common | dict(
        AQ_HOST_ROOT=root,
        POSTGRES_HOST="127.0.0.1",
        POSTGRES_PORT=args.pg_port,
        CELERY_BROKER_URL=f"redis://:{redis_password}@127.0.0.1:{args.redis_port}/0",
        AQ_BEAT_LOCK_FILE=root / "custody/beat.lock",
    )
    for name, config in (("compose.env", compose), ("backend.env", native)):
        with (root / name).open("x") as output:
            output.writelines(f"{key}={value}\n" for key, value in config.items())
    print(f"Created {root}/compose.env and backend.env (0600), instance {instance}.")


if __name__ == "__main__":
    main()
