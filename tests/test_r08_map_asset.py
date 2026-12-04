"""Verify the opt-in national basemap over loopback HTTP."""

import hashlib
import struct
from concurrent.futures import ThreadPoolExecutor
from wsgiref.simple_server import make_server

import httpx
import pytest
from django.core.wsgi import get_wsgi_application
from test_r08_national_publication import BEIJING
from test_r08_national_publication import dataset as dataset
from test_s04_national import START, URL, put, sample

RELIEF_URL = "/api/v1/national/map-assets/ne-relief-2.0.0-v1.webp"
RELIEF_SHA256 = "0298a960695c28771352ba75a7b613e2229162df083f39d9164fe0941ea2af84"


@pytest.fixture
def loopback_server(transactional_db, settings):
    settings.ALLOWED_HOSTS = [*settings.ALLOWED_HOSTS, "127.0.0.1"]
    with (
        make_server("127.0.0.1", 0, get_wsgi_application()) as server,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        pool.submit(server.serve_forever)
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()


def test_national_map_asset_http(loopback_server, dataset, settings):
    owner, logged_in, product, _ = dataset
    put(owner, product, "map HTTP fixture", sample(product, BEIJING, 16))
    options = dict(scope="synthetic", product=product.pk, home="1", at=START.isoformat())
    with httpx.Client(base_url=loopback_server, trust_env=False, timeout=5) as client:
        # Relief contains only public-domain terrain. It is independently cacheable.
        asset = client.get(RELIEF_URL)
        assert asset.status_code == 200
        assert asset.headers["content-type"] == "image/webp"
        assert asset.headers["cache-control"] == "public, max-age=86400"
        assert int(asset.headers["content-length"]) == len(asset.content) == 125_400
        assert hashlib.sha256(asset.content).hexdigest() == RELIEF_SHA256
        assert asset.content[:4] == b"RIFF" and asset.content[8:16] == b"WEBPVP8 "
        assert asset.content[23:26] == b"\x9d\x01\x2a"  # VP8 key frame sync code
        width, height = (value & 0x3FFF for value in struct.unpack_from("<HH", asset.content, 26))
        assert (width, height) == (1008, 816)
        head = client.head(RELIEF_URL)
        assert head.status_code == 200 and not head.content
        assert head.headers["content-length"] == asset.headers["content-length"]
        invalid_method = client.post(RELIEF_URL)
        assert invalid_method.status_code == 405
        assert invalid_method.headers["allow"] == "GET, HEAD"
        assert client.get(URL, params=options).status_code == 403

        cookie = settings.SESSION_COOKIE_NAME
        client.cookies.set(cookie, logged_in.cookies[cookie].value)
        default = client.get(URL, params=options)
        assert default.status_code == 200 and "map" not in default.json()
        legacy = client.get(URL, params=options | {"map_limit": 2})
        assert legacy.status_code == 200
        assert legacy.json()["map"] == {"state": "unavailable", "items": [], "has_more": False}

        projected = client.get(URL, params=options | {"map_limit": 2, "map_version": "points-v1"})
        assert projected.status_code == 200
        assert "no-store" in projected.headers["cache-control"]
        geography = projected.json()["map"]
        assert geography["state"] == "ok"
        assert geography["basemap"] == {
            "url": RELIEF_URL,
            "attribution": "Natural Earth",
            "bounds": [73, 3, 136, 54],
            "bounds_order": ["west", "south", "east", "north"],
            "crs": geography["crs"],
            "height": height,
            "license": "public domain",
            "media_type": "image/webp",
            "sha256": RELIEF_SHA256,
            "source": "Natural Earth 1:50m Shaded Relief Basic",
            "source_version": "2.0.0",
            "width": width,
        }
        assert geography["crs"] == "OGC:CRS84"
