"""Validate the offline native instance before connecting. No shell or Docker discovery."""

import ipaddress
import os
import re
import stat
from pathlib import Path
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

from runtime_files import StartupError, config_file, instance_id, private_root, require

POSTGRES_MARKER = "airquality.s07_instance"  # v1.0.1 database registration
BROKER_MARKER = "airquality:s07:instance"
QUEUES = frozenset({"s01.fixture", "s02.history", "s03.collection"})
REDIS_FIELDS = {
    "REDIS_HOST",
    "REDIS_PORT",
    "REDIS_USERNAME",
    "REDIS_PASSWORD",
    "REDIS_DB",
    "REDIS_TLS",
    "REDIS_CA_CERT",
}
CONFIG_KEYS = REDIS_FIELDS | {
    "AQ_INSTANCE_ID",
    "AQ_HOST_ROOT",
    "AQ_STATIC_ROOT",
    "AQ_WORKER_NODE",
    "AQ_BEAT_LOCK_FILE",
    "DJANGO_SECRET_KEY",
    "DJANGO_ALLOWED_HOSTS",
    "DJANGO_CSRF_TRUSTED_ORIGINS",
    "COOKIE_SECURE",
    "POSTGRES_HOST",
    "POSTGRES_PORT",
    "POSTGRES_DB",
    "POSTGRES_USER",
    "POSTGRES_PASSWORD",
    "POSTGRES_CONNECT_TIMEOUT",
    "POSTGRES_SSLMODE",
    "POSTGRES_SSLROOTCERT",
    "CELERY_BROKER_URL",
    "REDIS_CONNECT_TIMEOUT",
    "WEB_HOST",
    "WEB_PORT",
    "WEB_THREADS",
    "CNEMC_MODE",
    "CNEMC_FIXTURE_HTTP",
    "S03_FIXTURE_HTTP",
    "AQ_S08_FIXTURE_SCHEDULE",
    "S02_STAGE_DIR",
}


def number(value, low, high, error):
    require(
        isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 5, error
    )
    parsed = int(value)
    require(low <= parsed <= high, error)
    return parsed


def hostname(value, label):
    try:
        return ipaddress.ip_address(value).compressed
    except ValueError:
        require(
            len(value) <= 253
            and all(
                re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", part)
                for part in value.rstrip(".").split(".")
            ),
            f"invalid_{label}",
        )
        return value


def loopback(host):
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host.lower() == "localhost"


def authority(host):
    return f"[{host}]" if ":" in host else host


def csrf_origins(values):
    raw = values.get("DJANGO_CSRF_TRUSTED_ORIGINS", "")
    origins = raw.split(",") if raw else []
    allowed = values.get("DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost").lower().split(",")
    for origin in origins:
        try:
            url = urlsplit(origin)
            port = url.port
        except ValueError:
            raise StartupError("invalid_CSRF_trusted_origin") from None
        require(
            url.scheme in {"http", "https"}
            and url.hostname
            and authority(url.hostname) in allowed
            and url.username is None
            and url.password is None
            and not (url.path or url.query or url.fragment)
            and (port is None or port > 0)
            and origin == f"{url.scheme}://{url.netloc}"
            and not re.search(r"[\s*]", origin),
            "invalid_CSRF_trusted_origin: use an exact browser origin in DJANGO_ALLOWED_HOSTS",
        )
    return origins


def pg_options(values):
    options = {
        "connect_timeout": number(
            values.get("POSTGRES_CONNECT_TIMEOUT", "3"), 1, 30, "invalid_POSTGRES_CONNECT_TIMEOUT"
        ),
        "sslmode": values.get("POSTGRES_SSLMODE", "prefer"),
    }
    require(
        options["sslmode"] in {"disable", "prefer", "require", "verify-ca", "verify-full"},
        "invalid_POSTGRES_SSLMODE",
    )
    if values.get("POSTGRES_SSLROOTCERT"):
        options["sslrootcert"] = values["POSTGRES_SSLROOTCERT"]
    return options


def redis_url(values, *, internal=False):
    if url := values.get("CELERY_BROKER_URL"):
        require(
            not any(values.get(k) for k in REDIS_FIELDS), "choose_CELERY_BROKER_URL_or_REDIS_fields"
        )
    else:
        host = hostname(values.get("REDIS_HOST", "127.0.0.1"), "REDIS_HOST")
        port = number(values.get("REDIS_PORT", "6379"), 1, 65535, "invalid_REDIS_PORT")
        require(values.get("REDIS_DB", "0") == "0", "dedicated_broker_requires_DB_0")
        require(values.get("REDIS_PASSWORD"), "missing_REDIS_PASSWORD")
        user = quote(values.get("REDIS_USERNAME", ""), safe="")
        password = quote(values["REDIS_PASSWORD"], safe="")
        tls = values.get("REDIS_TLS", "0")
        require(tls in {"0", "1"}, "invalid_REDIS_TLS")
        require(tls == "1" or not values.get("REDIS_CA_CERT"), "REDIS_CA_CERT_requires_TLS")
        query = {"ssl_cert_reqs": "required", "ssl_check_hostname": "true"} if tls == "1" else {}
        if values.get("REDIS_CA_CERT"):
            query["ssl_ca_certs"] = values["REDIS_CA_CERT"]
        url = (
            f"{'rediss' if tls == '1' else 'redis'}://{user}:{password}@{authority(host)}:{port}/0"
        )
        if query:
            url += "?" + urlencode(query)
    try:
        parsed = urlsplit(url)
        port = parsed.port
        options = dict(parse_qsl(parsed.query, strict_parsing=True))
    except ValueError:
        raise StartupError("invalid_CELERY_BROKER_URL") from None
    require(
        not parsed.fragment and not re.search(r"[\x00-\x20;]", url), "invalid_CELERY_BROKER_URL"
    )
    if parsed.scheme == "redis+socket":
        require(
            os.name == "posix"
            and not parsed.netloc
            and not parsed.query
            and parsed.path.startswith("/"),
            "invalid_broker_socket",
        )
        return url
    require(
        parsed.scheme in {"redis", "rediss"}
        and parsed.password
        and parsed.hostname
        and parsed.path in {"", "/", "/0"}
        and (port is None or port > 0),
        "dedicated_authenticated_Redis_DB_0_required",
    )
    hostname(parsed.hostname, "redis_host")
    if parsed.scheme == "redis":
        require(
            not options and (internal or loopback(parsed.hostname)),
            "remote_Redis_requires_rediss_TLS",
        )
    else:
        require(
            options.keys() <= {"ssl_cert_reqs", "ssl_check_hostname", "ssl_ca_certs"}
            and options.get("ssl_cert_reqs", "required") == "required"
            and options.get("ssl_check_hostname", "true").lower() == "true",
            "Redis_requires_verified_TLS",
        )
        options.update(ssl_cert_reqs="required", ssl_check_hostname="true")
        url = parsed._replace(query=urlencode(options)).geturl()
    return url


def config_values(environment, selected=None, *, initialize=False):
    explicit = selected or environment.get("AQ_HOST_CONFIG")
    local = Path(__file__).resolve().parents[2] / ".runtime/backend.env"
    old = (
        Path(environment.get("XDG_CONFIG_HOME", Path.home() / ".config"))
        / "air-quality-platform/backend.env"
    )
    path = (
        Path(explicit).expanduser().absolute()
        if explicit
        else old
        if not local.exists() and old.exists()
        else local
    )
    require(path != local.parents[1] / ".env", "shared_config_refused: use .runtime/backend.env")
    values = config_file(path, CONFIG_KEYS) if explicit or path.exists() else {}
    values.update({k: environment[k] for k in CONFIG_KEYS & environment.keys()})
    for key in ("DJANGO_SECRET_KEY", "POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD"):
        require(values.get(key), f"missing_{key}: configure the private backend.env")
    root = Path(values.get("AQ_HOST_ROOT") or path.parent)
    root = private_root(root if root.is_absolute() else path.parent / root)
    values["AQ_HOST_ROOT"] = str(root)
    values["AQ_PRIVATE_CONFIG_PATH"] = str(path)
    values["AQ_INSTANCE_ID"] = instance_id(
        root, values.get("AQ_INSTANCE_ID", ""), create=initialize
    )
    values["CELERY_BROKER_URL"] = redis_url(values)
    for key in REDIS_FIELDS:
        values.pop(key, None)
    return values


def endpoints(values, *, allow_missing_broker=False):
    root = private_root(values["AQ_HOST_ROOT"])
    require(
        re.fullmatch(r"[a-z0-9][a-z0-9-]{7,62}", values["AQ_INSTANCE_ID"]),
        "invalid_instance_identity",
    )
    for key in ("POSTGRES_DB", "POSTGRES_USER"):
        require(
            0 < len(values[key].encode()) <= 63 and not re.search(r"[\x00-\x1f\x7f]", values[key]),
            f"invalid_{key}",
        )
    for key, expected in (
        ("CNEMC_MODE", "off"),
        ("CNEMC_FIXTURE_HTTP", "0"),
        ("S03_FIXTURE_HTTP", "0"),
    ):
        require(values.setdefault(key, expected) == expected, f"offline_requires_{key}")
    fixture = values.get("AQ_S08_FIXTURE_SCHEDULE", "0")
    require(fixture in {"0", "1"}, "invalid_schedule_fixture_mode")
    if fixture == "1":
        suffix = values["AQ_INSTANCE_ID"][-12:]
        require(
            re.fullmatch(r"s08-b-[0-9a-f]{12}", values["AQ_INSTANCE_ID"])
            and values["POSTGRES_DB"] == f"s08_db_{suffix}"
            and values["POSTGRES_USER"] == f"s08_app_{suffix}"
            and root == Path("/tmp/s08-host")
            and values["POSTGRES_HOST"] == str(root / "pg")
            and values["CELERY_BROKER_URL"] == f"redis+socket://{root}/broker/redis.sock",
            "schedule_fixture_instance_required",
        )
    port = number(values.setdefault("POSTGRES_PORT", "5432"), 1, 65535, "invalid_POSTGRES_PORT")
    host = values.setdefault("POSTGRES_HOST", "127.0.0.1")
    socket_only = host.startswith("/")
    if socket_only:
        path = Path(host)
        require(
            os.name == "posix"
            and path != root
            and path.is_relative_to(root)
            and path.resolve() == path
            and (path / f".s.PGSQL.{port}").is_socket(),
            "invalid_postgres_socket",
        )
    else:
        hostname(host, "POSTGRES_HOST")
        if not loopback(host):
            require(
                pg_options(values)["sslmode"] == "verify-full",
                "remote_PostgreSQL_requires_POSTGRES_SSLMODE_verify-full",
            )
    pg_options(values)
    broker = urlsplit(values["CELERY_BROKER_URL"])
    if broker.scheme == "redis+socket":
        path = Path(broker.path)
        require(
            path.parent != root and path.is_relative_to(root) and path.resolve() == path,
            "invalid_broker_socket",
        )
        if path.exists():
            info = path.lstat()
            require(
                stat.S_ISSOCK(info.st_mode)
                and info.st_uid == os.geteuid()
                and not info.st_mode & 0o077,
                "invalid_broker_socket",
            )
        else:
            require(allow_missing_broker, "broker_socket_missing")
    web_port = number(values.setdefault("WEB_PORT", "8000"), 1, 65535, "invalid_WEB_PORT")
    hostname(values.setdefault("WEB_HOST", "127.0.0.1"), "WEB_HOST")
    number(values.setdefault("WEB_THREADS", "8"), 1, 32, "invalid_WEB_THREADS")
    number(values.setdefault("REDIS_CONNECT_TIMEOUT", "3"), 1, 30, "invalid_REDIS_CONNECT_TIMEOUT")
    node = values.setdefault("AQ_WORKER_NODE", f"worker@{values['AQ_INSTANCE_ID']}")
    require(
        re.fullmatch(r"[a-zA-Z0-9_-]+@[a-zA-Z0-9_-]+", node) and len(node) <= 100,
        "invalid_worker_node",
    )
    require(values.get("COOKIE_SECURE", "0") in {"0", "1"}, "invalid_COOKIE_SECURE")
    for allowed in values.setdefault("DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost,[::1]").split(
        ","
    ):
        hostname(allowed.strip("[]"), "DJANGO_ALLOWED_HOSTS")
    csrf_origins(values)
    require(len(values["DJANGO_SECRET_KEY"]) >= 32, "weak_DJANGO_SECRET_KEY")
    values.setdefault("AQ_STATIC_ROOT", str(root / "staticfiles"))
    return root, web_port, socket_only
