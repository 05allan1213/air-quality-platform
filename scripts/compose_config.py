"""Translate private settings into the explicitly selected container topology (stdlib only)."""

import ipaddress
import os
import re
import sys
from hashlib import sha256
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend/config"), str(ROOT / "backend")]
from host_config import CONFIG_KEYS, authority, hostname, loopback, number, pg_options, redis_url  # noqa: E402
from runtime_files import config_file, instance_id, private_root, require  # noqa: E402

DOCKER_KEYS = {
    "POSTGRES_ADMIN_PASSWORD",
    "FRONTEND_PORT",
    "AQ_FRONTEND_DIR",
    "EXTERNAL_POSTGRES",
    "EXTERNAL_REDIS",
    "CNEMC_MODE",
}
# Only for reading an existing v1.0.1 installation. Never regenerate or mix conflicting credentials.
LEGACY_KEYS = {"PG_HOST_PORT", "REDIS_HOST_PORT", "REDIS_PASSWORD", "COMPOSE_PROJECT_NAME"}


def network_target(value):
    if value == "host.docker.internal":
        return value
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        require(False, "external_destination_requires_fixed_IP_or_host.docker.internal")
    require(
        not (ip.is_loopback or ip.is_unspecified or ip.is_multicast or ip.is_link_local),
        "invalid_external_destination",
    )
    return authority(ip.compressed)


def compose_settings(root, *, native, online):
    root = private_root(root)
    app = config_file(root / "backend.env", CONFIG_KEYS)
    app.update({k: os.environ[k] for k in CONFIG_KEYS & os.environ.keys()})
    cfg = config_file(root / "compose.env", DOCKER_KEYS | LEGACY_KEYS | CONFIG_KEYS)
    for key in ("POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD", "DJANGO_SECRET_KEY"):
        require(
            app.get(key) and cfg.get(key, app[key]) == app[key], "missing_or_conflicting_" + key
        )
    require(len(app["DJANGO_SECRET_KEY"]) >= 32, "weak_DJANGO_SECRET_KEY")
    project = instance_id(root, app.get("AQ_INSTANCE_ID", ""), create=True)
    require(
        re.fullmatch(r"aq-[a-f0-9]{12,48}", project)
        and cfg.get("COMPOSE_PROJECT_NAME", project) == project
        and cfg.get("AQ_INSTANCE_ID", project) == project
        and Path(cfg.get("AQ_HOST_ROOT", root)) == root,
        "compose_project_identity_mismatch",
    )
    proto = urlsplit(redis_url(app))
    require(proto.scheme in {"redis", "rediss"}, "Compose_requires_TCP_Redis")
    pgport = app.get("POSTGRES_PORT", "5432")
    number(pgport, 1, 65535, "invalid_POSTGRES_PORT")
    require(
        cfg.get("PG_HOST_PORT", pgport) == pgport
        and cfg.get("REDIS_HOST_PORT", str(proto.port or 6379)) == str(proto.port or 6379)
        and cfg.get("REDIS_PASSWORD", unquote(proto.password)) == unquote(proto.password),
        "conflicting_legacy_compose_credentials_or_ports",
    )
    pgdst, rdst = cfg.get("EXTERNAL_POSTGRES"), cfg.get("EXTERNAL_REDIS")
    require(
        not (online and (pgdst or rdst)),
        "online_collection_requires_the_isolated_embedded_topology",
    )
    mode = "online" if online else "native" if native else "standard"
    profiles = [mode]
    if pgdst:
        mode += "-external-pg"
    else:
        profiles.append("embedded-pg")
    if rdst:
        mode += "-external-redis"
    else:
        profiles.append("embedded-redis")
    require(
        native or not online or cfg.get("CNEMC_MODE", "off") in {"off", "periodic"},
        "invalid_CNEMC_MODE",
    )
    pg_opts = pg_options(app)
    env = {
        k: app[k]
        for k in (
            "POSTGRES_DB",
            "POSTGRES_USER",
            "POSTGRES_PASSWORD",
            "DJANGO_SECRET_KEY",
            "DJANGO_ALLOWED_HOSTS",
            "DJANGO_CSRF_TRUSTED_ORIGINS",
            "COOKIE_SECURE",
            "WEB_THREADS",
            "REDIS_CONNECT_TIMEOUT",
            "POSTGRES_CONNECT_TIMEOUT",
        )
        if k in app
    }
    env.update(
        AQ_INSTANCE_ID=project,
        COMPOSE_PROJECT_NAME=project,
        COMPOSE_PROFILES=",".join(profiles),
        AQ_DEPLOY_MODE=mode,
        AQ_ONLINE_MODE=cfg.get("CNEMC_MODE", "off") if online else "off",
        PG_HOST_PORT=pgport,
        REDIS_HOST_PORT=str(proto.port or 6379),
        FRONTEND_PORT=cfg.get("FRONTEND_PORT", "8080"),
    )
    number(env["FRONTEND_PORT"], 1, 65535, "invalid_FRONTEND_PORT")
    number(env.get("WEB_THREADS", "8"), 1, 32, "invalid_WEB_THREADS")
    number(env.get("REDIS_CONNECT_TIMEOUT", "3"), 1, 30, "invalid_REDIS_CONNECT_TIMEOUT")
    if cfg.get("AQ_FRONTEND_DIR"):
        env["AQ_FRONTEND_DIR"] = cfg["AQ_FRONTEND_DIR"]
    if not pgdst:
        require(cfg.get("POSTGRES_ADMIN_PASSWORD"), "embedded_PG_requires_POSTGRES_ADMIN_PASSWORD")
        env["POSTGRES_ADMIN_PASSWORD"] = cfg["POSTGRES_ADMIN_PASSWORD"]
    # The optional gateway has no client-selected targets. Only it joins a network with a route.
    configs, mounts, aliases, forwards = {}, [], ["aq-fixed-infra"], []

    def ca(path, name):
        path = Path(path)
        require(
            path.is_file() and path.is_absolute(), "external_CA_requires_absolute_certificate_file"
        )
        data = path.read_text(encoding="ascii")
        require(
            len(data) < 262144
            and "-----BEGIN CERTIFICATE-----" in data
            and "PRIVATE KEY" not in data,
            "invalid_public_CA_file",
        )
        target = "/run/configs/" + name + ".pem"
        configs[name] = {"content": data}
        mounts.append({"source": name, "target": target})
        return target

    def forward(name, configured, port, dest, localport, tls):
        target = network_target(dest)
        require(dest == "host.docker.internal" or tls, "external_network_requires_verified_TLS")
        if tls:
            hostname(configured, "certificate_hostname")
            require(
                not loopback(configured)
                and re.search(r"[a-zA-Z]", configured)
                and ":" not in configured
                and configured
                not in {"db", "redis", "web", "worker", "beat", "frontend", "cnemc-gateway"},
                "external_TLS_requires_a_distinct_DNS_certificate_name",
            )
            alias = configured
        else:
            alias = "aq-external-" + name
        aliases.append(alias)
        forwards.append(
            f"listen {name}\n    bind aq-fixed-infra:{localport}\n    server dedicated {target}:{port}\n"
        )
        return alias

    if pgdst and not native:
        tls = pg_opts["sslmode"] == "verify-full"
        env["AQ_APP_PG_HOST"] = forward(
            "pg", app.get("POSTGRES_HOST", "127.0.0.1"), pgport, pgdst, 15432, tls
        )
        env.update(AQ_APP_PG_PORT="15432", AQ_APP_PG_SSLMODE=pg_opts["sslmode"])
        if "sslrootcert" in pg_opts:
            env["AQ_APP_PG_CA"] = ca(pg_opts["sslrootcert"], "pg-ca")
    if rdst and not native:
        alias = forward(
            "redis", proto.hostname, proto.port or 6379, rdst, 16379, proto.scheme == "rediss"
        )
        options = dict(parse_qsl(proto.query))
        ca_file = options.get("ssl_ca_certs")
        if ca_file:
            options["ssl_ca_certs"] = ca(ca_file, "redis-ca")
        env["AQ_APP_BROKER_URL"] = proto._replace(
            netloc=proto.netloc.rsplit("@", 1)[0] + f"@{alias}:16379", query=urlencode(options)
        ).geturl()
    else:
        require(
            rdst or (proto.username in (None, "", "default") and proto.scheme == "redis"),
            "embedded_Redis_requires_default_password_user",
        )
        env["AQ_EMBEDDED_REDIS_PASSWORD"] = unquote(proto.password)
        env["AQ_APP_BROKER_URL"] = proto._replace(
            netloc=proto.netloc.rsplit("@", 1)[0] + "@redis:6379"
        ).geturl()
    if not forwards:
        return env, None
    configs["infra-forward"] = {
        "content": "global\n    maxconn 128\n\ndefaults\n    mode tcp\n    timeout connect 3s\n    timeout client 1h\n    timeout server 1h\n\n"
        + "\n".join(forwards)
    }
    services = {role: {"configs": mounts} for role in ("web", "worker", "beat", "setup") if mounts}
    services["infra-link"] = {
        "image": "haproxy:3.2.27-alpine@sha256:7816a9801a6846b912bc37e48529808e2fa87c3c47992441940f68e393ebcfeb",
        "labels": {"airquality.mode": mode},
        "read_only": True,
        "cap_drop": ["ALL"],
        "security_opt": ["no-new-privileges:true"],
        "sysctls": {"net.ipv4.ip_forward": "0"},
        "extra_hosts": ["host.docker.internal:host-gateway"],
        "networks": {"backend": {"aliases": sorted(set(aliases))}, "infra-uplink": {}},
        "configs": [{"source": "infra-forward", "target": "/usr/local/etc/haproxy/haproxy.cfg"}],
        "healthcheck": {
            "test": ["CMD", "nc", "-z", "-w", "1", "aq-fixed-infra", "15432" if pgdst else "16379"],
            "interval": "3s",
            "timeout": "2s",
            "retries": 10,
        },
    }
    for role in ("web", "worker", "beat", "setup"):
        services.setdefault(role, {})["depends_on"] = {
            "infra-link": {"condition": "service_healthy"}
        }
    # Local Compose bind-mounts file-backed configs. Keep immutable public files alive
    # across later `up`/Engine restarts. The enclosing host directory stays owner-only.
    derived = root / "container-configs"
    derived.mkdir(mode=0o700, exist_ok=True)
    private_root(derived)
    for spec in configs.values():
        data = spec.pop("content").encode("utf-8")
        path = derived / (sha256(data).hexdigest() + ".public")
        try:
            with open(path, "xb", opener=lambda name, flags: os.open(name, flags, 0o444)) as output:
                output.write(data)
                if os.name != "nt":
                    os.fchmod(output.fileno(), 0o444)
        except FileExistsError:
            require(
                path.resolve() == path
                and path.is_file()
                and path.stat().st_nlink == 1
                and path.read_bytes() == data,
                "invalid_derived_container_config",
            )
        spec["file"] = str(path).replace("$", "$$")
    return env, {
        "services": services,
        "networks": {"infra-uplink": {"enable_ipv6": False}},
        "configs": configs,
    }
