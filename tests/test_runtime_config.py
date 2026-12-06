"""Native startup boundaries; no connection, service, or real configuration is used."""

from urllib.parse import parse_qs, unquote, urlsplit

import pytest
from config.host_boot import storage_paths
from config.host_config import config_values, endpoints, redis_url
from runtime_files import StartupError, create_private, private_text


def config(tmp_path, **fields):
    root = tmp_path / "毕业设计 My Projects"
    root.mkdir(mode=0o700)
    values = {
        "POSTGRES_DB": "专属业务库",
        "POSTGRES_USER": "owned app",
        "POSTGRES_PASSWORD": "pg:#$ @%\\pass",
        "REDIS_PASSWORD": "r:#$ @%\\pass",
        "DJANGO_SECRET_KEY": "private-test-only-" * 3,
    } | fields
    path = root / "backend.env"
    create_private(path, "".join(f"{k}={v}\n" for k, v in values.items()))
    return path


def test_defaults_identity_precedence_and_literal_secrets(tmp_path):
    path = config(tmp_path, WEB_PORT="8765", REDIS_USERNAME="user @ local")
    values = config_values(
        {"WEB_PORT": "9123", "HTTPS_PROXY": "unsupported"}, path, initialize=True
    )
    assert endpoints(values) == (path.parent, 9123, False)
    assert values["POSTGRES_HOST"] == "127.0.0.1" and values["POSTGRES_PORT"] == "5432"
    url = urlsplit(values["CELERY_BROKER_URL"])
    assert (url.hostname, url.port, url.path) == ("127.0.0.1", 6379, "/0")
    assert unquote(url.password) == "r:#$ @%\\pass" and unquote(url.username) == "user @ local"
    assert values["POSTGRES_PASSWORD"] == "pg:#$ @%\\pass" and "HTTPS_PROXY" not in values
    assert (
        config_values({}, path)["AQ_INSTANCE_ID"]
        == private_text(path.parent / "instance.id").strip()
    )
    with pytest.raises(FileExistsError):
        create_private(path, "do not overwrite")
    assert config_values({}, path)["WEB_PORT"] == "8765"


def test_static_root_cannot_contain_selected_private_config(tmp_path):
    path = config(
        tmp_path, AQ_HOST_ROOT=str(tmp_path), AQ_STATIC_ROOT=str(tmp_path / "毕业设计 My Projects")
    )
    values = config_values({}, path, initialize=True)
    root, *_ = endpoints(values)
    with pytest.raises(StartupError, match="overlapping_private_and_static_storage"):
        storage_paths(values, root)


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("POSTGRES_PORT", "0", "invalid_POSTGRES_PORT"),
        ("WEB_HOST", "http://localhost", "invalid_WEB_HOST"),
        ("WEB_THREADS", "33", "invalid_WEB_THREADS"),
        ("POSTGRES_HOST", "example.invalid", "requires_POSTGRES_SSLMODE"),
        ("DJANGO_CSRF_TRUSTED_ORIGINS", "http://*.example.invalid", "invalid_CSRF"),
        ("CNEMC_MODE", "periodic", "offline_requires"),
        ("REDIS_DB", "1", "requires_DB_0"),
        ("REDIS_HOST", "example.invalid", "remote_Redis"),
        ("REDIS_CONNECT_TIMEOUT", "31", "invalid_REDIS_CONNECT_TIMEOUT"),
        ("CELERY_BROKER_URL", "redis://:private-test-only@localhost", "choose_CELERY_BROKER_URL"),
    ],
)
def test_invalid_config_no_secrets_in_diagnostic(tmp_path, field, value, code):
    path = config(tmp_path)
    with pytest.raises(StartupError, match=code) as error:
        endpoints(config_values({field: value}, path, initialize=True))
    assert not any(token in str(error.value) for token in ("private-test-only", "#$", "@%"))


def test_verified_remote_tls_and_no_plaintext_fallback(tmp_path):
    path = config(
        tmp_path,
        POSTGRES_HOST="pg.example.invalid",
        POSTGRES_PORT="35432",
        POSTGRES_SSLMODE="verify-full",
        REDIS_HOST="redis.example.invalid",
        REDIS_PORT="36379",
        REDIS_TLS="1",
        REDIS_CA_CERT=str(tmp_path / "ca cert.pem"),
    )
    vals = config_values({}, path, initialize=True)
    endpoints(vals)
    url = urlsplit(vals["CELERY_BROKER_URL"])
    assert (url.scheme, url.hostname, url.port) == ("rediss", "redis.example.invalid", 36379)
    assert parse_qs(url.query) == {
        "ssl_cert_reqs": ["required"],
        "ssl_check_hostname": ["true"],
        "ssl_ca_certs": [str(tmp_path / "ca cert.pem")],
    }
    for query in ("ssl_cert_reqs=none", "ssl_check_hostname=false"):
        with pytest.raises(StartupError, match="verified_TLS"):
            redis_url({"CELERY_BROKER_URL": url._replace(query=query).geturl()})
