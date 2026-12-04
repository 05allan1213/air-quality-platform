"""Versioned, attributed representative points and relief for the national map."""

import csv
import json
from datetime import UTC, datetime
from functools import cache
from pathlib import Path

from django.http import FileResponse
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_safe

from .catalog import identity_instant
from .models import City, CityIdentifier
from .normalization import WINDOWS
from .s04_city import city_navigation

GEOMETRY_VERSION = "city-places-2026-12-04"
POINT_CREDIT = (
    "Natural Earth v5.1.2 (public domain) · GeoNames 2026-12-04 "
    "(https://www.geonames.org/, CC BY 4.0: https://creativecommons.org/licenses/by/4.0/). "
    "按民政部行政区划核对、筛选城市代表点。"
)
DATA = Path(__file__).with_name("data")
RELIEF_ROUTE = "national-map-relief-v1"


@cache
def _relief_metadata():
    manifest = json.loads((DATA / "national_relief.json").read_bytes())
    return {
        field: manifest[field]
        for field in (
            "attribution",
            "bounds",
            "bounds_order",
            "crs",
            "height",
            "license",
            "media_type",
            "sha256",
            "source",
            "source_version",
            "width",
        )
    }


# The immutable resource accepts only safe methods, including without a session.
@csrf_exempt
@require_safe
def national_map_relief(request):
    response = FileResponse((DATA / "national_relief.webp").open("rb"), content_type="image/webp")
    response["Cache-Control"] = "public, max-age=86400"
    return response


@cache
def _places():
    with (DATA / "city_places_2026_12_04.csv").open(encoding="utf-8", newline="") as stream:
        return {row["place_id"]: row for row in csv.DictReader(stream)}


@cache
def _source_codes():
    with (DATA / "city_places_a01_bindings_2026_12_04.csv").open(
        encoding="utf-8", newline=""
    ) as stream:
        overrides = {
            row["source_city_code"]: (
                row["place_id"],
                datetime.fromisoformat(row["checked_at_utc"]),
            )
            for row in csv.DictReader(stream)
        }
    official = {row["admin_code"]: row["place_id"] for row in _places().values()}
    return official, overrides


def current_place(code, name, instant):
    official, overrides = _source_codes()
    if code in overrides:
        place_id, checked_at = overrides[code]
        if instant < checked_at:
            return None
    else:
        if instant < datetime(2026, 12, 4, tzinfo=UTC):
            return None
        place_id = official.get(code)
    point = _places().get(place_id)
    if point and name in (point["city_name"], point["short_name"]):
        return point
    return None


@cache
def _previous_places():
    with (DATA / "city_places_ne_5_1_2.csv").open(encoding="utf-8", newline="") as stream:
        return {row["ne_id"]: row for row in csv.DictReader(stream)}


def verified_place(code, name, place_id, *, at):
    current = current_place(code, name, at)
    if current and current["place_id"] == place_id:
        return current
    return None


def documented_place(code, name, place_id, *, at):
    # The explicitly registered historical catalogue supplies its own period evidence.
    # Do not project points introduced by the 2026 directory into those older epochs.
    previous = _previous_places().get(place_id)
    if (
        previous
        and code == previous["admin_code"]
        and name in (previous["city_name"], previous["short_name"])
    ):
        return {**previous, "place_id": place_id}
    return verified_place(code, name, place_id, at=at)


def map_points(ctx, product, anchor, selection, visible, catalog_rows):
    result = {
        "state": "unavailable",
        "items": [],
        "has_more": False,
        "geometry_version": GEOMETRY_VERSION,
        "crs": "OGC:CRS84",
        "attribution": POINT_CREDIT,
        "coverage": dict(observed=0, mapped=0, unlocated=0, truncated=0),
        "basemap": {"url": reverse(RELIEF_ROUTE), **_relief_metadata()},
    }
    observed = visible.order_by().values("key__city_id").distinct().count()
    result["coverage"].update(observed=observed, unlocated=observed)
    if anchor is None or product.source.namespace not in ("cnemc", "cnemc.fixture"):
        return result
    # Geometry is joined by the exact source code and observation epoch below.
    rows = visible
    identifiers = (
        CityIdentifier.objects.filter(
            source_id=product.source_id,
            city__source_id=product.source_id,
            kind="code",
            city_id__in=rows.values("key__city_id"),
        )
        .exclude(map_place_id="")
        .exclude(evidence="")
    )
    # Match the exact code as well as the stable city in the stored revision.
    # The L interval query has already checked the complete reporting window.
    instant = identity_instant(anchor, anchor if WINDOWS[selection.window][1] == "right" else None)
    points = {}
    for ident in identifiers.filter(active_period__contains=instant).select_related("city"):
        if ident.map_valid_from and instant < ident.map_valid_from:
            continue
        lookup = verified_place if ident.map_valid_from else documented_place
        place = lookup(ident.code, ident.city.name, ident.map_place_id, at=instant)
        if place:
            points[ident.city_id, ident.code] = place
    if not points:
        return result
    items = {}
    revisions = []
    matched_cities = set()
    for row in (
        rows.filter(key__city_id__in={city for city, code in points})
        .select_related("key")
        .order_by("key__city_id", "key__standard_series")
    ):
        city = row.key.city_id
        binding = points.get((city, row.key.object_code))
        if binding is None:
            continue
        place = binding
        matched_cities.add(city)
        if city not in items and len(items) == selection.map_limit:
            result["has_more"] = True
            continue
        items.setdefault(
            city,
            {
                "city": city,
                "place_id": place["place_id"],
                "longitude": float(place["longitude"]),
                "latitude": float(place["latitude"]),
                "series": [],
            },
        )
        revisions.append(row)
    mapped = len(matched_cities)
    result["coverage"].update(
        mapped=mapped, unlocated=observed - mapped, truncated=mapped - len(items)
    )
    if items:
        for reading in ctx.project(product, revisions):
            items[reading["city"]]["series"].append(
                {
                    field: reading[field]
                    for field in (
                        "revision",
                        "standard_series",
                        "value",
                        "grade",
                        "attribution",
                        "rights_attributions",
                    )
                }
            )
        destinations = city_navigation(
            ctx,
            (p for p in ctx.products.values() if p.pk != product.pk),
            City.objects.filter(pk__in=items),
            anchor,
        )
        for city, item in items.items():
            item["links"] = dict(destinations[city])
        result.update(state="ok", items=list(items.values()))
    return result
