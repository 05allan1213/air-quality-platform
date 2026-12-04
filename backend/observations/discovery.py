"""Discover objects from attributable stored observations, not missing sibling products."""

from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import Case, Q, When
from django.urls import path

from . import import_uci as uci
from .authored_fixture import MATERIAL as AUTHORED
from .cnemc_sources import PROFILES as CURRENT_PRODUCTS
from .dataset_reads import receipt_credit, uses_batch_source
from .models import City, Product
from .normalization import INDICATORS, STANDARD_2012, STANDARD_2026, WINDOWS
from .policy import Denied
from .projection import originals, publication_receipts
from .queries import pk
from .revisions import tables
from .s04_http import (
    decode_cursor,
    encode_cursor,
    fingerprint,
    instant,
    page_size,
    params,
    read_view,
)
from .s04_station import (
    CATALOG,
    HOUR,
    directory_permitted,
    epoch_queryset,
    history_link,
    observation_link,
    synthetic_scope,
)
from .selection import TICK, ReadContext
from .shenzhen_daily import PRODUCT as SHENZHEN_PRODUCT
from .shenzhen_daily import SOURCE as SHENZHEN_SOURCE

ROUTE = "catalog-objects"


def candidates(ctx, product, at, lower, limit):
    """Take a bounded, authorized prefix per window; merge by stable entity identity."""
    _, model, entity, _, _ = tables(product.level)
    ref = "key__" + entity + "_id"
    windows = (
        ("local_daily",)
        if product.shape == "D"
        else (
            ("hourly_label_unspecified",)
            if product.shape == "H"
            else tuple(w for w in WINDOWS if w != "local_daily")
        )
    )
    selected = {}
    for window in windows:
        visibility = ctx.scope(product, INDICATORS[product.shape], end=at + TICK, window=window)
        if not visibility.permitted:
            continue
        if product.shape == "D":
            cells = Q(pk__in=[])
            for segment in visibility.segments:
                cells |= Q(
                    key__city_id=segment.entity_id,
                    key__object_code=segment.code,
                    key__indicator=segment.indicator,
                    key__local_report_date__gte=segment.day_start,
                    key__local_report_date__lt=segment.day_end,
                )
            revisions = model.objects.filter(
                cells,
                key__product=product,
                key__retired=False,
                key__disputed=False,
                key__local_report_date__lte=at.astimezone(ZoneInfo(product.source_timezone)).date(),
                is_current=True,
                candidate=False,
                quality="valid",
                value__isnull=False,
            )
            revisions = revisions.filter(
                pk__in=publication_receipts(product).values("city_revision_id")
            )
            stamp_field = "key__local_report_date"
        else:
            revisions = visibility.revisions().filter(key__observed_at_utc__lte=at)
            stamp_field = "key__observed_at_utc"
        # Only AQI can anchor a national snapshot. At the same observed instant,
        # prefer a readable AQI over a pollutant grade before breaking ties by key.
        tie = [Case(When(key__indicator="AQI", then=0), default=1)] if product.shape == "L" else []
        found = (
            revisions.filter(key__window_definition=window, **{ref + "__gte": lower})
            .select_related("key__" + entity)
            .order_by(ref, "-" + stamp_field, *tie, "-key_id")
            .distinct(ref)[:limit]
        )
        for revision in found:
            key = revision.key
            identity = getattr(key, entity + "_id")
            order = (
                key.observed_at_utc or key.local_report_date,
                product.shape == "L" and key.indicator == "AQI",
                key.pk,
            )
            if identity not in selected or order > selected[identity][0]:
                selected[identity] = order, revision
    return [selected[i][1] for i in sorted(selected)[:limit]]


def entry(ctx, product, key, receipt=None):
    _, _, field, _, _ = tables(product.level)
    obj = getattr(key, field)
    site = field == "site_epoch"
    attribution = receipt_credit(product, receipt)
    stamp = key.observed_at_utc
    if product.shape == "D":
        href = observation_link(
            "observations/current",
            product,
            city=obj.pk,
            local_report_date=key.local_report_date.isoformat(),
            indicator=key.indicator,
            report_kind=key.report_kind,
            window_definition=key.window_definition,
            standard_series=key.standard_series,
        )
        history = href
    else:
        history = history_link(
            product,
            obj.pk,
            key.window_definition,
            [key.indicator],
            stamp,
            stamp + HOUR,
            standard_series=key.standard_series,
        )
        if site:
            href = observation_link(
                f"stations/{obj.station_id}", product, site_epoch=obj.pk, as_of=stamp.isoformat()
            )
        elif product.shape == "C":
            href = observation_link(f"cities/{obj.pk}", product, at=stamp.isoformat())
        elif product.shape == "T":
            href = observation_link(f"cities/{obj.pk}/trend", product, anchor=stamp.isoformat())
        elif key.indicator != "AQI":
            # A city may expose only a grade, or its latest grade may be newer
            # than AQI. Link to the authorized observation at its actual window.
            href = history
        else:
            series = (
                {"standard_series": key.standard_series}
                if key.standard_series in (STANDARD_2012, STANDARD_2026)
                else {}
            )
            href = observation_link(
                "overview/national",
                product,
                at=stamp.isoformat(),
                window_definition=key.window_definition,
                **series,
            )
    return {
        "product": product.pk,
        "shape": product.shape,
        "source": product.source.namespace,
        "synthetic": product.synthetic,
        field: obj.pk,
        "name": obj.name,
        "attribution": attribution,
        "rights_attributions": [attribution],
        "observed_at": stamp,
        "local_report_date": key.local_report_date,
        "indicator": key.indicator,
        "link": href,
        "history_link": history,
    }


def station_directories(ctx, city_id, at, size, after, conditions):
    city = City.objects.filter(pk=city_id).first()
    rows = []
    anchor_visible = after is None
    for product in ctx.products.values():
        if city is None or product.source_id != city.source_id:
            continue
        epochs = epoch_queryset(product).filter(city=city, active_period__contains=at)
        if (
            not directory_permitted(ctx, product, city, at)
            and not ctx.scope(
                product,
                INDICATORS[product.shape],
                epochs.values_list("pk", flat=True),
                start=at,
                end=at + TICK,
                fields=CATALOG,
            ).permitted
        ):
            continue
        if after and product.pk == after["product"]:
            anchor_visible = True
            continue
        rows.append(
            {
                "city": city_id,
                "product": product.pk,
                "synthetic": product.synthetic,
                "station_directory": observation_link(
                    f"cities/{city_id}/stations", product, at=at.isoformat()
                ),
            }
        )
        if len(rows) > size:
            break
    if not anchor_visible:
        raise Denied()
    cursor = None
    if len(rows) > size:
        cursor = encode_cursor(
            ROUTE,
            ctx.user_id,
            conditions,
            {"product": rows[size - 1]["product"], "at": at.isoformat()},
        )
    ctx.finish()
    return {"results": rows[:size], "page": {"page_size": size, "next_cursor": cursor}}


@transaction.atomic
def discover(user_id, query):
    values = params(query, {"scope", "product", "city", "at", "page_size", "cursor"})
    synthetic = synthetic_scope(values)
    selection = pk(values["product"]) if "product" in values else None
    size = page_size(values)
    requested = instant(values["at"]) if "at" in values else None
    conditions = [selection, synthetic, requested, size]
    city = pk(values["city"]) if "city" in values else None
    if city is not None:
        conditions.append(city)
    after = decode_cursor(values.get("cursor"), ROUTE, user_id, conditions)
    datasets = (
        Q(
            code="city-list-hour",
            shape="L",
            source__namespace__in=("cnemc", "cnemc.fixture"),
        )
        | Q(
            code__in=CURRENT_PRODUCTS,
            source__namespace__in=("cnemc", "cnemc.fixture"),
        )
        | Q(source__namespace=SHENZHEN_SOURCE, code=SHENZHEN_PRODUCT, shape="D", synthetic=False)
        | Q(
            source__namespace=uci.SOURCE,
            code=uci.PRODUCT,
            shape="H",
            synthetic=False,
        )
    )
    if synthetic:
        datasets |= Q(
            source_reference__dataset=AUTHORED["dataset"],
            source_reference__version=AUTHORED["version"],
        ) | Q(source__namespace="s03.fixture", contract_version="s03.f.v1")
    products = Product.objects.filter(datasets, synthetic=synthetic)
    if city is not None:
        products = products.filter(shape="S", level="station")
    if selection:
        products = products.filter(pk=selection)
    if after:
        products = products.filter(pk__gte=after["product"])
    ctx = ReadContext(user_id, products.values_list("pk", flat=True), synthetic)
    at = instant(after["at"]) if after else requested or ctx.now
    if at > ctx.now:
        raise Denied("invalid_request")
    if city is not None:
        return station_directories(ctx, city, at, size, after, conditions)
    entries = []
    seen_anchor = not after
    for product in ctx.products.values():
        lower = after["object"] if after and after["product"] == product.pk else 0
        found = candidates(ctx, product, at, lower, size + 2)
        receipts = originals(product, found) if uses_batch_source(product) else {}
        for revision in found:
            row = entry(ctx, product, revision.key, receipts.get(revision.pk))
            identity = (row["product"], row.get("city", row.get("site_epoch")))
            if not seen_anchor:
                if (
                    identity != (after["product"], after["object"])
                    or fingerprint(row) != after["row"]
                ):
                    raise Denied("page_changed")
                seen_anchor = True
                continue
            entries.append((identity, row))
            if len(entries) > size:
                break
        if len(entries) > size:
            break
    if not seen_anchor:
        raise Denied("page_changed")
    ctx.finish()
    cursor = None
    if len(entries) > size:
        (last_product, last_id), last = entries[size - 1]
        cursor = encode_cursor(
            ROUTE,
            user_id,
            conditions,
            {
                "product": last_product,
                "object": last_id,
                "row": fingerprint(last),
                "at": at.isoformat(),
            },
        )
    return {
        "results": [row for _, row in entries[:size]],
        "page": {"page_size": size, "next_cursor": cursor},
    }


urlpatterns = [path("catalog/objects/", read_view(discover))]
