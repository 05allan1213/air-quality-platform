"""Prepare private settings without connecting to any service or invoking a shell."""

import argparse
import getpass
import re
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from runtime_files import StartupError, create_private, local_path, private_root  # noqa: E402


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--directory", type=Path, default=Path(".runtime"))
    p.add_argument(
        "--compose", action="store_true", help="also prepare optional Docker-only settings"
    )
    p.add_argument(
        "--existing",
        action="store_true",
        help="prompt privately for existing database/Redis passwords",
    )
    for key, default in [
        ("pg-port", 5432),
        ("redis-port", 6379),
        ("web-port", 8000),
        ("frontend-port", 8080),
    ]:
        p.add_argument("--" + key, type=int, default=default)
    for key, default in [
        ("pg-host", "127.0.0.1"),
        ("pg-database", "air_quality"),
        ("pg-user", "air_app"),
        ("redis-host", "127.0.0.1"),
        ("redis-user", ""),
    ]:
        p.add_argument("--" + key, default=default)
    a = p.parse_args()
    if not all(1 <= n <= 65535 for n in (a.pg_port, a.redis_port, a.web_port, a.frontend_port)):
        p.error("ports must be 1..65535")
    root = local_path(a.directory)
    root.mkdir(mode=0o700, exist_ok=True)
    private_root(root)
    native = root / "backend.env"
    if not native.exists():
        fields = dict(
            POSTGRES_HOST=a.pg_host,
            POSTGRES_PORT=a.pg_port,
            POSTGRES_DB=a.pg_database,
            POSTGRES_USER=a.pg_user,
            REDIS_HOST=a.redis_host,
            REDIS_PORT=a.redis_port,
            REDIS_USERNAME=a.redis_user,
            WEB_PORT=a.web_port,
            DJANGO_SECRET_KEY=secrets.token_hex(40),
        )
        for k in ("POSTGRES_PASSWORD", "REDIS_PASSWORD"):
            fields[k] = (
                getpass.getpass(f"{k} (private): ") if a.existing else secrets.token_urlsafe(32)
            )
        if any(re.search(r"[\x00-\x1f\x7f]", str(v)) for v in fields.values()):
            p.error("configuration values must be single-line")
        template = (ROOT / ".env.example").read_text(encoding="utf-8")
        text = (
            "\n".join(
                line.split("=", 1)[0] + "=" + str(fields[line.split("=", 1)[0]])
                if line.split("=", 1)[0] in fields
                else line
                for line in template.splitlines()
            )
            + "\n"
        )
        create_private(native, text)
        print("Created backend.env; edit connection settings before explicit initialization.")
    else:
        print("Preserved existing backend.env. Edit it directly to change settings.")
    if a.compose:
        compose = root / "compose.env"
        if not compose.exists():
            # Native secrets and endpoint fields have ONE user-owned source: backend.env.
            create_private(
                compose,
                "# 仅可选容器设置；与后端共用的账号和密码来自 backend.env。\n"
                "# 外置 PG/Redis 分别取消注释；本机用 host.docker.internal，远端填固定 IP 并在 backend.env 配置验证 TLS。\n"
                "# EXTERNAL_POSTGRES=host.docker.internal\n# EXTERNAL_REDIS=host.docker.internal\n"
                "# 有权的 --online 专属实例可设置 CNEMC_MODE=periodic；不得与外置拓扑混用。\n"
                f"POSTGRES_ADMIN_PASSWORD={secrets.token_urlsafe(32)}\nFRONTEND_PORT={a.frontend_port}\n",
            )
            print("Created optional compose.env.")
        else:
            print("Preserved existing compose.env.")
    # Defer identity for pre-existing configurations (including v1.0.1) to init/deploy.
    if not native.exists():
        raise StartupError("config_creation_failed")


if __name__ == "__main__":
    try:
        main()
    except (OSError, StartupError) as error:
        sys.exit(
            f"[air-quality] {error}"
            if isinstance(error, StartupError)
            else "[air-quality] cannot create private configuration"
        )
