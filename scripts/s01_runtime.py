"""Disposable local Compose project, a real HTTP client, and redacted evidence."""

import hashlib
import http.cookiejar
import json
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_POST = {"fixture_key": "co-hour-v1", "reason": "local_verification"}
RUNS = "/api/v1/admin/fixture-runs/"
AUTH = "/api/v1/auth/"
OBS = "/api/v1/fixtures/observations/?product=F&observed_at=2001-02-03T00:00:00Z"


CONTRACT_SPEC = Path("docs/api/openapi.v1.json")
BROKER_MARKER = "airquality:s07:instance"
WORKER_BINDINGS = {"_kombu.binding_deadlines"} | {
    f"_kombu.{kind}.{exchange}"
    for kind in ("binding", "binding_permanent")
    for exchange in ("s01.fixture", "s02.history", "s03.collection", "celery.pidbox", "celeryev")
}


def source_hash():
    digest = hashlib.sha256()
    paths = [
        ROOT / name
        for name in (
            "Dockerfile",
            ".dockerignore",
            ".env.example",
            ".python-version",
            "compose.yaml",
            "pyproject.toml",
            "uv.lock",
        )
    ]
    for folder in ["backend", "tests", "docker", "scripts"]:
        paths.extend(
            p for p in (ROOT / folder).rglob("*") if p.is_file() and "__pycache__" not in p.parts
        )
    paths.extend(ROOT.glob("compose.*.yaml"))
    if (ROOT / "main.py").is_file():
        paths.append(ROOT / "main.py")
    # S01/S05 archives predate the optional S07 contract candidate.
    if (ROOT / CONTRACT_SPEC).is_file():
        paths.append(ROOT / CONTRACT_SPEC)
    for path in sorted(paths):
        digest.update(str(path.relative_to(ROOT)).encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


def wait_for(description, probe, seconds=35):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if value := probe():
            return value
        time.sleep(0.25)
    raise AssertionError(f"Timed out waiting for {description}")


class Client:
    def __init__(self, base):
        self.base = base
        self.cookies = http.cookiejar.CookieJar()
        self.http = build_opener(ProxyHandler({}), HTTPCookieProcessor(self.cookies))
        self.token = None

    def call(self, path, data=None, token=True, headers=None):
        extra = {"Accept": "application/json", **(headers or {})}
        if data is not None:
            extra["Content-Type"] = "application/json"
            if csrf := (self.token if token is True else token):
                extra["X-CSRFToken"] = csrf
        if data is not None and not isinstance(data, bytes):
            data = json.dumps(data).encode()
        request = Request(
            self.base + path,
            data=data,
            headers=extra,
        )
        try:
            response = self.http.open(request, timeout=10)
        except HTTPError as exc:
            response = exc
        with response:
            body = response.read()
            try:
                payload = json.loads(body) if body else None
            except ValueError:
                payload = {"non_json": True}
            return response.status, payload

    def csrf(self):
        status, body = self.call(AUTH + "csrf/")
        assert status == 200
        self.token = body["csrf_token"]
        return self.token

    def login(self, username, password):
        self.csrf()
        assert self.call(AUTH + "login/", {"username": username, "password": password})[0] == 200
        self.csrf()
        return self
