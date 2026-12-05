"""Discover objects from attributable stored observations, not missing sibling products."""

from datetime import time, timedelta
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import Case, Q, When
from django.urls import path

from . import import_uci as uci
from .authored_fixture import MATERIAL as AUTHORED
from .cnemc_sources import PROFILES as CURRENT_PRODUCTS
from .cnemc_sources import city_report
from .dataset_reads import receipt_credit, uses_batch_source
from .models import City, Product, SiteEpoch, Station
from .national_source import _sample_runtime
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
QUERY_PRODUCTS = "query_products"
QUERY_SHAPES = ("C", "S", "H", "D")
CATALOG_CANDIDATE_CHUNK = 64
CATALOG_CANDIDATE_MAX_CHUNKS = 2


def candidates(ctx, product, at, lower, limit, entity_ids=None):
    """Take a bounded, authorized prefix per window; merge by stable entity identity."""
    # Keep whole-scope identity/deadline rechecks in the supervised, time-limited
    # sandbox; its sample identities can never be made available by this hint.
    if (
        entity_ids is not None
        or product.shape == "D"
        or (product.source.namespace == "cnemc" and _sample_runtime() is not None)
    ):
        return _visible_candidates(ctx, product, at, lower, limit, entity_ids)

    # Logical keys are only a search hint, never a source of visible objects. Use
    # a bounded identity set for the expensive interval and receipt checks, and
    # keep scanning when missing/withdrawn rows leave a sparse visible page.
    keys, _, entity, _, _ = tables(product.level)
    field = entity + "_id"
    eligible = (
        keys.objects.filter(product=product, observed_at_utc__lte=at, retired=False, disputed=False)
        .order_by(field)
        .values_list(field, flat=True)
        .distinct()
    )
    result = []
    chunk = max(CATALOG_CANDIDATE_CHUNK, limit)
    for _ in range(CATALOG_CANDIDATE_MAX_CHUNKS):
        ids = list(eligible.filter(**{field + "__gte": lower})[:chunk])
        if not ids:
            return result
        present_windows = set(
            eligible.filter(**{field + "__in": ids})
            .order_by()
            .values_list("window_definition", flat=True)
            .distinct()
        )
        result.extend(
            _visible_candidates(ctx, product, at, lower, limit - len(result), ids, present_windows)
        )
        if len(result) == limit or len(ids) < chunk:
            return result
        lower = ids[-1] + 1
    # Avoid an unbounded series of queries while the product is locked. The
    # original authorization query returns the exact unscanned suffix.
    result.extend(_visible_candidates(ctx, product, at, lower, limit - len(result), None))
    return result


def _visible_candidates(ctx, product, at, lower, limit, entity_ids, present_windows=None):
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
        if present_windows is not None and window not in present_windows:
            continue
        visibility = ctx.scope(
            product,
            INDICATORS[product.shape],
            entity_ids,
            end=at + TICK,
            window=window,
        )
        if not visibility.permitted:
            continue
        if product.shape == "D":
            if city_report(product):
                # The originating item identifies the city over its complete report day.
                cells = Q()
            else:
                cells = Q(pk__in=[])
                zone = ZoneInfo(product.source_timezone)
                for segment in visibility.segments:
                    low = segment.start.astimezone(zone)
                    high = segment.end.astimezone(zone)
                    first = low.date() + timedelta(days=low.time() != time.min)
                    cells |= Q(
                        key__city_id=segment.entity_id,
                        key__object_code=segment.code,
                        key__indicator=segment.indicator,
                        key__local_report_date__gte=max(first, segment.day_start),
                        key__local_report_date__lt=min(high.date(), segment.day_end),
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
            if entity_ids is not None:
                revisions = revisions.filter(key__city_id__in=entity_ids)
            stamp_field = "key__local_report_date"
        else:
            revisions = visibility.revisions().filter(key__observed_at_utc__lte=at)
            if present_windows is not None:
                revisions = revisions.filter(**{ref + "__in": entity_ids})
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
        **(
            {
                "dataset_label": "单城日报明细"
                if product.code == "city-trend-day"
                else "全国城市日报摘要"
            }
            if city_report(product)
            else {}
        ),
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
    selectors = {"city", "observation_city", "favorite_city", "favorite_station", "site_epochs"}
    values = params(query, {"scope", "product", "at", "page_size", "cursor", "view"} | selectors)
    view = values.get("view")
    if len(selectors & values.keys()) > 1 or (
        view is not None and (view != QUERY_PRODUCTS or (selectors | {"product"}) & values.keys())
    ):
        raise Denied("invalid_request")
    synthetic = synthetic_scope(values)
    selection = pk(values["product"]) if "product" in values else None
    size = page_size(values)
    requested = instant(values["at"]) if "at" in values else None
    conditions = [selection, synthetic, requested, size]
    if view == QUERY_PRODUCTS:
        conditions.extend(("view", view))
    epochs = None
    if "site_epochs" in values:
        parts = values["site_epochs"].split(",")
        if selection is None or len(parts) > 5:
            raise Denied("invalid_request")
        epochs = sorted({pk(part) for part in parts})
        if len(epochs) != len(parts):
            raise Denied("invalid_request")
        conditions.extend(("site-epochs", epochs))
    city = pk(values["city"]) if "city" in values else None
    observation_city = pk(values["observation_city"]) if "observation_city" in values else None
    favorite_city = pk(values["favorite_city"]) if "favorite_city" in values else None
    favorite_station = pk(values["favorite_station"]) if "favorite_station" in values else None
    if observation_city is not None:
        conditions.extend(("city-observations", observation_city))
    if favorite_city is not None:
        conditions.extend(("favorite-city", favorite_city))
    if favorite_station is not None:
        conditions.extend(("favorite-station", favorite_station))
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
    if view == QUERY_PRODUCTS:
        products = products.filter(shape__in=QUERY_SHAPES)
    if city is not None:
        products = products.filter(shape="S", level="station")
    entity_ids = None
    city_target = observation_city or favorite_city
    if city_target is not None:
        entity_ids = [city_target]
        products = products.filter(
            level="city",
            shape__in=("C", "T", "D") if observation_city else ("C", "T", "L"),
            source_id__in=City.objects.filter(pk=city_target).values("source_id"),
        )
    elif epochs is not None:
        entity_ids = epochs
        products = products.filter(level="station", shape__in=("S", "H"))
    elif favorite_station is not None:
        entity_ids = SiteEpoch.objects.filter(station_id=favorite_station).values_list(
            "pk", flat=True
        )
        products = products.filter(
            level="station",
            shape__in=("S", "H"),
            source_id__in=Station.objects.filter(pk=favorite_station).values("source_id"),
        )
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
        # A product cursor must recheck the first authorized representative, not
        # resume within that product. Both views keep the existing row proof.
        is_anchor = after and after["product"] == product.pk
        lower = after["object"] if is_anchor and view is None else 0
        limit = 1 if view == QUERY_PRODUCTS else size + 2
        found = candidates(ctx, product, at, lower, limit, entity_ids)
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
        **({"view": view} if view == QUERY_PRODUCTS else {}),
        "results": [row for _, row in entries[:size]],
        "page": {"page_size": size, "next_cursor": cursor},
    }


urlpatterns = [path("catalog/objects/", read_view(discover))]
