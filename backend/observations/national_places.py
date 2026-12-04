"""Versioned Natural Earth points and relief for the national map."""

import csv
import json
from datetime import timedelta
from functools import cache
from pathlib import Path

from django.http import FileResponse
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_safe

from .catalog import identity_instant
from .models import City, CityIdentifier
from .normalization import WINDOWS
from .policy import Denied, Scope
from .s04_city import city_navigation
from .selection import TICK

GEOMETRY_VERSION = "ne-5.1.2-places-cn-20261204.1"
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
    with (DATA / "city_places_ne_5_1_2.csv").open(encoding="utf-8", newline="") as stream:
        return {row["ne_id"]: row for row in csv.DictReader(stream)}


def verified_place(code, name, place_id):
    point = _places().get(place_id)
    if point and code == point["admin_code"] and name in (point["city_name"], point["short_name"]):
        return point
    return None


def map_points(ctx, product, anchor, selection, visible, catalog_rows):
    result = {
        "state": "unavailable",
        "items": [],
        "has_more": False,
        "geometry_version": GEOMETRY_VERSION,
        "crs": "OGC:CRS84",
        "attribution": "Natural Earth 1:10m Populated Places v5.1.2 (public domain)",
        "basemap": {"url": reverse(RELIEF_ROUTE), **_relief_metadata()},
    }
    if anchor is None or product.source.namespace not in ("cnemc", "cnemc.fixture"):
        return result
    # Authorize coordinates, catalog and values on the very same revision, not
    # three potentially different codes attached to the same city.
    locatable = ctx.scope(
        product,
        ("AQI",),
        start=anchor,
        end=anchor + TICK,
        window=selection.window,
        fields=("coordinates",),
    ).revisions()
    rows = visible.filter(pk__in=catalog_rows.values("pk")).filter(pk__in=locatable.values("pk"))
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
        place = verified_place(ident.code, ident.city.name, ident.map_place_id)
        if place:
            points[ident.city_id, ident.code] = place, ident.city.geography
    if not points:
        return result
    items = {}
    revisions = []
    point_credits = {}
    for row in rows.filter(key__city_id__in={city for city, code in points}).order_by(
        "key__city_id", "key__standard_series"
    ):
        city = row.key.city_id
        binding = points.get((city, row.key.object_code))
        if binding is None:
            continue
        place, geo = binding
        if city not in items and len(items) == selection.map_limit:
            result["has_more"] = True
            break
        items.setdefault(
            city,
            {
                "city": city,
                "place_id": place["ne_id"],
                "longitude": float(place["longitude"]),
                "latitude": float(place["latitude"]),
                "series": [],
            },
        )
        day = row.key.source_local_date
        scope = Scope(geo, row.key.object_code, "AQI", day, day + timedelta(days=1))
        credits = set()
        for field in ("catalog", "coordinates"):
            basis = ctx.basis(product, scope, (field,))
            if basis is None:
                raise Denied()
            credits.update(basis.attributions)
        point_credits[row.pk] = credits
        revisions.append(row)
    if items:
        for reading in ctx.project(product, revisions):
            reading["rights_attributions"] = sorted(
                point_credits[reading["revision"]].union(reading["rights_attributions"])
            )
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
