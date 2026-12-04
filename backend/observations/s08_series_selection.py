"""Authorized research-series directory for the S08 selection flow."""

from datetime import timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from accounts.research_session import SessionCheck, reject, request_transaction
from django.core.exceptions import EmptyResultSet
from django.db import connection
from rest_framework.response import Response

from .analysis_query import compatible, encoded, research_receipts
from .dataset_reads import uses_batch_source
from .detail import unit_for
from .import_uci import SELECTED_WINDOWS
from .models import Product, SiteEpoch, Source
from .normalization import INDICATORS, REPORT_KIND, STANDARD_2012, STANDARD_2026, WINDOWS
from .policy import Denied
from .research_spec import METHOD_VERSION
from .revisions import tables
from .s04_http import decode_cursor, encode_cursor
from .selection import TICK, ReadContext, Segment
from .uci_source import is_uci_product


def _window_names(product):
    if product.shape == "H":
        return ("hourly_label_unspecified",)
    return tuple(name for name in WINDOWS if name != "local_daily")


def _spec(indicator, window, standard, start, end, method):
    return SimpleNamespace(
        method=method,
        method_version=METHOD_VERSION,
        window=window,
        report=REPORT_KIND.get(window, "hourly"),
        indicators=(indicator,),
        units={indicator: unit_for(indicator)},
        standards={indicator: standard},
        start=start,
        end=end,
    )


def _identity_bounds(window, identity_start, identity_end):
    width_hours, position = WINDOWS[window]
    width = timedelta(hours=width_hours)
    low = identity_start + (width if position == "right" else timedelta(0))
    high = identity_end
    if high and position == "left":
        high += TICK - width
    elif high and position == "right":
        high += TICK
    return low, high


def _standards(product, indicator, window, selected):
    choices = (
        (STANDARD_2012, STANDARD_2026, "unknown") if indicator == "AQI" else ("not_applicable",)
    )
    for standard in choices:
        spec = _spec(indicator, window, standard, selected.start, selected.end, selected.method)
        try:
            compatible(product, spec)
        except Denied as exc:
            if exc.code != "incompatible_series":
                raise
        else:
            yield standard


def _source_segments(identity, indicator, window, selected, zone, windows):
    entity, code, geography, identity_start, identity_end = identity
    low, high = _identity_bounds(window, identity_start, identity_end)
    for lower, upper in windows:
        start = max(selected.start, lower, low)
        end = min(selected.end, upper, high or selected.end)
        if start < end:
            day_start = start.astimezone(zone).date()
            day_end = (end - TICK).astimezone(zone).date() + timedelta(days=1)
            yield Segment(entity, code, geography, indicator, start, end, day_start, day_end)


def _series_ranges(ctx, product, request_selection):
    entity_kind = "city" if product.level == "city" else "site_epoch"
    if request_selection.object_kind not in {None, entity_kind}:
        return []
    identity_rows = ctx.identities(
        product, None if request_selection.object_id is None else (request_selection.object_id,)
    )
    indicators = INDICATORS[product.shape]
    wanted = request_selection.indicator
    zone = ZoneInfo(product.source_timezone)
    source_windows = (
        tuple(
            (start.replace(tzinfo=zone), end.replace(tzinfo=zone))
            for start, end in SELECTED_WINDOWS
        )
        if is_uci_product(product)
        else ((request_selection.start, request_selection.end),)
    )
    candidates = {
        (indicator, window): tuple(_standards(product, indicator, window, request_selection))
        for indicator in indicators
        if wanted is None or wanted == indicator
        for window in _window_names(product)
    }
    ranges = []

    for identity in identity_rows:
        _, _, _, identity_start, identity_end = identity
        if identity_start and identity_start >= request_selection.end:
            continue
        if identity_end and identity_end <= request_selection.start:
            continue
        for (indicator, window), standards in candidates.items():
            for segment in _source_segments(
                identity, indicator, window, request_selection, zone, source_windows
            ):
                ranges.extend(
                    {
                        "product": product.pk,
                        "level": product.level,
                        "shape": product.shape,
                        "source": product.source.namespace,
                        "zone": product.source_timezone,
                        "entity": segment.entity_id,
                        "code": segment.code,
                        "indicator": indicator,
                        "unit": unit_for(indicator),
                        "window_name": window,
                        "report": REPORT_KIND.get(window, "hourly"),
                        "standard": standard,
                        "low": segment.start,
                        "high": segment.end,
                        "day_start": segment.day_start,
                        "day_end": segment.day_end,
                    }
                    for standard in standards
                )
    if entity_kind == "site_epoch" and ranges:
        # Source-based ranges disclose identity only once a verified receipt anchors the series.
        cities = {
            epoch: (city, name)
            for epoch, city, name in SiteEpoch.objects.filter(
                pk__in={row["entity"] for row in ranges},
                station__source_id=product.source_id,
                city__source_id=product.source_id,
            ).values_list("pk", "city_id", "city__name")
        }
        for row in ranges:
            if identity := cities.get(row["entity"]):
                row["station_city"], row["station_city_name"] = identity
    return ranges


def _anchor_query(level):
    obs, rev, entity_field, _, _ = tables(level)
    return f"""SELECT a.* FROM allowed a WHERE a.level = '{level}' AND EXISTS (
        SELECT 1 FROM {obs._meta.db_table} k
        JOIN {rev._meta.db_table} r ON r.key_id = k.id AND r.is_current AND NOT r.candidate
        WHERE k.product_id = a.product AND k.{entity_field}_id = a.entity
          AND NOT k.retired AND k.object_code = a.code AND k.indicator = a.indicator
          AND k.window_definition = a.window_name AND k.report_kind = a.report
          AND k.standard_series = a.standard AND r.unit = a.unit
          AND k.observed_at_utc >= a.low AND k.observed_at_utc < a.high
          AND k.source_local_date >= a.day_start AND k.source_local_date < a.day_end
          AND EXISTS (
              SELECT 1 FROM published p WHERE p.level = a.level AND p.revision = r.id))"""


def _published_sql(products, selected):
    parts = []
    params = []
    for product in products:
        fk = tables(product.level)[4]
        published = research_receipts(
            product,
            {
                f"{fk}__key__observed_at_utc__gte": selected.start,
                f"{fk}__key__observed_at_utc__lt": selected.end,
            },
        )
        try:
            sql, bindings = published.query.sql_with_params()
        except EmptyResultSet:
            continue
        parts.append(f"SELECT %s::text AS level, id AS revision FROM ({sql}) source(id)")
        params.extend((product.level, *bindings))
    return " UNION ALL ".join(parts) or "SELECT NULL::text, NULL::bigint WHERE false", params


def _sql_page(ranges, products, selected, last):
    order = "product, entity, indicator, window_name, standard, low"
    after = f"WHERE ({order}) > (%s, %s, %s, %s, %s, %s::timestamptz)" if last is not None else ""
    published_sql, published_params = _published_sql(products, selected)
    # Only the authorized range relation can contribute a series or affect the cursor digest.
    with connection.cursor() as cursor:
        cursor.execute(
            f"""WITH allowed AS MATERIALIZED (
                SELECT * FROM jsonb_to_recordset(%s::jsonb) AS a(
                    product bigint, level text, shape text, source text, zone text, entity bigint,
                    code text, indicator text, unit text, window_name text, report text,
                    standard text, low timestamptz, high timestamptz, day_start date, day_end date,
                    station_city bigint, station_city_name text)
            ), published(level, revision) AS MATERIALIZED (
                {published_sql}
            ), anchors AS (
                {_anchor_query("city")} UNION ALL {_anchor_query("station")}
            ), options AS MATERIALIZED (
                SELECT {order}, max(high) AS high, shape, source, zone, level, unit, report,
                    station_city, station_city_name
                FROM anchors GROUP BY {order}, shape, source, zone, level, unit, report,
                    station_city, station_city_name
            ), version AS (
                SELECT encode(sha256(convert_to(coalesce(string_agg(
                    to_jsonb(options)::text, E'\\n' ORDER BY {order}), ''), 'UTF8')), 'hex')
                    AS snapshot FROM options
            )
            SELECT snapshot, page.* FROM version LEFT JOIN LATERAL (
                SELECT * FROM options {after} ORDER BY {order} LIMIT %s
            ) page ON true ORDER BY {order}""",
            [encoded(ranges), *published_params, *(last or ()), selected.size + 1],
        )
        rows = cursor.fetchall()

    snapshot = rows[0][0]
    items = []
    for (
        _,
        product,
        entity,
        indicator,
        window,
        standard,
        start,
        end,
        shape,
        source,
        zone,
        level,
        unit,
        report,
        station_city,
        station_city_name,
    ) in rows:
        if product is not None:
            items.append(
                {
                    "source": source,
                    "product": product,
                    "shape": shape,
                    "city" if level == "city" else "site_epoch": entity,
                    "indicator": indicator,
                    "unit": unit,
                    "report_kind": report,
                    "window_definition": window,
                    "standard_series": standard,
                    "source_timezone": zone,
                    "permitted_from": start.isoformat(),
                    "permitted_until": end.isoformat(),
                    **(
                        {"station_city": station_city, "station_city_name": station_city_name}
                        if station_city is not None
                        else {}
                    ),
                }
            )
    return snapshot, items


def _cursor_key(row):
    return [
        row["product"],
        row.get("city", row.get("site_epoch")),
        row["indicator"],
        row["window_definition"],
        row["standard_series"],
        row["permitted_from"],
    ]


def _candidate_products(selected):
    products = Product.objects.filter(synthetic=selected.synthetic, shape__in=("C", "S", "H"))
    if selected.product is not None:
        products = products.filter(pk=selected.product)
    if selected.object_kind is not None:
        products = products.filter(level="city" if selected.object_kind == "city" else "station")
    return {
        product.pk: product.source_id
        for product in products.select_related("source", "source_reference")
        if uses_batch_source(product)
    }


def read_series(request, selected):
    try:
        with request_transaction():
            product_sources = _candidate_products(selected)
            locked_sources = set(
                Source.objects.select_for_update()
                .filter(pk__in=product_sources.values())
                .order_by("pk")
                .values_list("pk", flat=True)
            )
            ctx = ReadContext(request.user.pk, product_sources, selected.synthetic)
            if any(p.source_id not in locked_sources for p in ctx.products.values()):
                raise Denied("page_changed")
            auth = SessionCheck(request)
            conditions = [
                selected.method,
                selected.start,
                selected.end,
                selected.synthetic,
                selected.product,
                selected.object_kind,
                selected.object_id,
                selected.indicator,
                selected.size,
            ]
            cursor = decode_cursor(selected.cursor, "catalog-series", auth.user_id, conditions)
            last = None
            if cursor:
                last = cursor.get("last")
                if not isinstance(last, list) or len(last) != 6:
                    raise Denied("invalid_cursor")

            source_products = [p for p in ctx.products.values() if uses_batch_source(p)]
            if not source_products:
                raise Denied()
            if selected.object_id is not None and not any(
                ctx.identities(p, (selected.object_id,)) for p in source_products
            ):
                raise Denied()
            ranges = [
                row for product in source_products for row in _series_ranges(ctx, product, selected)
            ]

            snapshot, rows = _sql_page(ranges, source_products, selected, last)
            if cursor and cursor.get("snapshot") != snapshot:
                raise Denied("page_changed")
            page = rows[: selected.size]
            next_cursor = None
            if len(rows) > selected.size:
                next_cursor = encode_cursor(
                    "catalog-series",
                    auth.user_id,
                    conditions,
                    {"last": _cursor_key(page[-1]), "snapshot": snapshot},
                )
            response = {
                "results": page,
                "page": {"page_size": selected.size, "next_cursor": next_cursor},
            }
            auth.finish([])
        return Response(response)
    except Denied as exc:
        if exc.code == "page_changed":
            return Response({"code": exc.code}, status=409)
        return reject(exc)
