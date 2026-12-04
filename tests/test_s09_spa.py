"""The local business frontend owns page navigation, not API or admin responses."""

import pytest
from config.spa import spa_patterns
from django.core.exceptions import ImproperlyConfigured
from django.test import Client, override_settings


def test_real_build_routes_and_assets(tmp_path):
    (tmp_path / "index.html").write_bytes(b"<html>local SPA</html>")
    assets = tmp_path / "assets"
    assets.mkdir()
    (assets / "index-123.js").write_bytes(b"const loaded = true;")
    (tmp_path / "mark.svg").write_bytes(b"<svg/>")
    urlconf = tuple(spa_patterns(str(tmp_path)))
    with override_settings(ROOT_URLCONF=urlconf, ALLOWED_HOSTS=["testserver"]):
        client = Client()
        for route in ["/", "/app", "/app/login", "/app/cities/5", "/city", "/analysis", "/quality"]:
            res = client.get(route, HTTP_ACCEPT="text/html")
            assert res.status_code == 200 and b"".join(res) == b"<html>local SPA</html>"
            assert res.headers["Cache-Control"] == "no-cache"
        for route, data in [
            ("/assets/index-123.js", b"const loaded = true;"),
            ("/mark.svg", b"<svg/>"),
        ]:
            res = client.get(route)
            assert res.status_code == 200 and b"".join(res) == data
        for route in [
            "/api/v1/missing/",
            "/admin/example/",
            "/health/ready/",
            "/assets/absent.js",
            "/other",
        ]:
            assert client.get(route).status_code == 404
        assert client.get("/app/login", HTTP_ACCEPT="application/json").status_code == 404
        assert client.post("/app/login").status_code == 405


def test_incomplete_or_relative_frontend_directory_refused(tmp_path):
    for path in [str(tmp_path), "relative/dist"]:
        with pytest.raises(ImproperlyConfigured):
            spa_patterns(path)
