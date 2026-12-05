"""Authorized research-series directory for the S08 selection flow."""

from datetime import timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from accounts.research_session import SessionCheck, reject, request_transaction
from django.core.exceptions import EmptyResultSet
from django.db import connection
from rest_framework.response import Response

from . import national_source
from .analysis_query import compatible, encoded, research_receipts
from .cnemc_sources import BEIJING_DATASETS, BEIJING_DEADLINE, BEIJING_VERSION
from .dataset_reads import uses_batch_source
from .detail import unit_for
from .import_uci import SELECTED_WINDOWS
from .models import Product, SiteEpoch, Source, SourceReference
from .normalization import INDICATORS, REPORT_KIND, STANDARD_2012, STANDARD_2026, WINDOWS
from .policy import Denied, share_row_ids
from .research_spec import METHOD_VERSION
from .revisions import tables
from .s04_http import cursor_session_binding, decode_cursor, encode_cursor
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
    obs, _, entity_field, _, _ = tables(product.level)
    keys = obs.objects.filter(
        product_id=product.pk,
        retired=False,
        observed_at_utc__gte=request_selection.start,
        observed_at_utc__lt=request_selection.end,
    )
    if request_selection.object_id is not None:
        keys = keys.filter(**{f"{entity_field}_id": request_selection.object_id})
    if request_selection.station_city is not None:
        keys = keys.filter(site_epoch__city_id=request_selection.station_city)
    if request_selection.indicator is not None:
        keys = keys.filter(indicator=request_selection.indicator)
    # Prune impossible shapes before expanding identities. Only the anchor SQL
    # below may disclose a series: a key alone proves neither receipt nor identity.
    observed = set(
        keys.order_by()
        .values_list("indicator", "window_definition", "report_kind", "standard_series")
        .distinct()
    )
    if not observed:
        return []
    ids = None if request_selection.object_id is None else (request_selection.object_id,)
    if request_selection.station_city is not None:
        ids = keys.order_by().values_list("site_epoch_id", flat=True).distinct()
    identity_rows = ctx.identities(product, ids)
    indicators = INDICATORS[product.shape]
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
        (indicator, window): standards
        for indicator in indicators
        for window in _window_names(product)
        if (
            standards := tuple(
                standard
                for standard in _standards(product, indicator, window, request_selection)
                if (indicator, window, REPORT_KIND.get(window, "hourly"), standard) in observed
            )
        )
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


def _anchor_query(level, track_sample):
    obs, rev, entity_field, _, _ = tables(level)
    receipt = "p.level = a.level AND p.revision = r.id"
    join = f"JOIN published p ON {receipt}" if track_sample else ""
    keys = f"""FROM {obs._meta.db_table} k
        JOIN {rev._meta.db_table} r ON r.key_id = k.id AND r.is_current AND NOT r.candidate
        {join}
        WHERE k.product_id = a.product AND k.{entity_field}_id = a.entity
          AND NOT k.retired AND k.object_code = a.code AND k.indicator = a.indicator
          AND k.window_definition = a.window_name AND k.report_kind = a.report
          AND k.standard_series = a.standard AND r.unit = a.unit
          AND k.observed_at_utc >= a.low AND k.observed_at_utc < a.high
          AND k.source_local_date >= a.day_start AND k.source_local_date < a.day_end"""
    if track_sample:
        return f"""SELECT a.*, proof.sample_only FROM allowed a CROSS JOIN LATERAL (
            SELECT bool_and(p.limited) AS sample_only
            {keys}
        ) proof WHERE a.level = '{level}' AND proof.sample_only IS NOT NULL"""
    return f"""SELECT a.*, false AS sample_only FROM allowed a
        WHERE a.level = '{level}' AND EXISTS (
            SELECT 1 {keys} AND EXISTS (SELECT 1 FROM published p WHERE {receipt}))"""


def _published_sql(products, selected, sample_refs):
    parts = []
    params = []
    for product in products:
        fk = tables(product.level)[4]
        bounds = {
            f"{fk}__key__observed_at_utc__gte": selected.start,
            f"{fk}__key__observed_at_utc__lt": selected.end,
        }
        if selected.station_city is not None:
            bounds[f"{fk}__key__site_epoch__city_id"] = selected.station_city
        limited = sample_refs.get(product.source_id, [])
        published = research_receipts(product, bounds, metadata=bool(limited))
        try:
            sql, bindings = published.query.sql_with_params()
        except EmptyResultSet:
            continue
        if limited:
            parts.append(f"""SELECT %s::text, id, coalesce(edition = ANY(%s::bigint[]), false)
                FROM ({sql}) source(id, credit, edition, proof_at)""")
            params.extend((product.level, limited, *bindings))
        else:
            parts.append(f"SELECT %s::text, id, false FROM ({sql}) source(id)")
            params.extend((product.level, *bindings))
    return " UNION ALL ".join(parts) or "SELECT NULL::text, NULL::bigint, false WHERE false", params


DETAIL_ORDER = ("product", "entity", "indicator", "window_name", "standard", "low")
DETAIL_FIELDS = (
    *DETAIL_ORDER,
    "high",
    "shape",
    "source",
    "zone",
    "level",
    "unit",
    "report",
    "station_city",
    "station_city_name",
)
PRODUCT_FIELDS = (
    "product",
    "shape",
    "source",
    "source_timezone",
    "report_kind",
    "window_definition",
)
PRODUCT_ORDER = ("product", "report_kind", "window_definition")
STATION_CITY_FIELDS = (*PRODUCT_FIELDS, "station_city", "station_city_name")
STATION_CITY_ORDER = ("product", "station_city", "report_kind", "window_definition")


def _full_window(selected):
    return selected.projection is not None or selected.station_city is not None


def _sql_options(selected, track_sample):
    dimensions = "shape, source, zone, level, unit, report, station_city, station_city_name"
    if not _full_window(selected):
        order = ", ".join(DETAIL_ORDER)
        # A permanent anchor must support the same upper bound, not merely the same key.
        dependency = (
            "max(high) IS DISTINCT FROM max(high) FILTER (WHERE NOT sample_only)"
            if track_sample
            else "false"
        )
        return f"""SELECT {order}, max(high) AS high, {dimensions}, {dependency} AS needs_sample
            FROM anchors GROUP BY {order}, {dimensions}"""

    series = ", ".join(DETAIL_ORDER[:-1])
    # Union only intervals whose own anchored receipt is authorized. The group
    # identity prevents complementary stations or incompatible series from lending coverage.
    covered = "range_agg(tstzrange(low, high, '[)'))"
    dependency = (
        f"NOT coalesce(({covered} FILTER (WHERE NOT sample_only)) @> requested.window, false)"
        if track_sample
        else "false"
    )
    complete = f"""SELECT {series}, min(low) AS low, max(high) AS high, {dimensions},
        {dependency} AS needs_sample
        FROM anchors CROSS JOIN requested GROUP BY {series}, {dimensions}, requested.window
        HAVING {covered} @> requested.window"""
    if not selected.projection:
        return complete
    by_city = selected.projection == "station_cities"
    city_fields = ", station_city, station_city_name" if by_city else ""
    has_city = "WHERE station_city IS NOT NULL" if by_city else ""
    return f"""SELECT product, shape, source, zone AS source_timezone,
        report AS report_kind, window_name AS window_definition{city_fields},
        bool_and(needs_sample) AS needs_sample
        FROM ({complete}) full_series {has_city}
        GROUP BY product, shape, source, zone, report, window_name{city_fields}"""


def _page_order(selected):
    if selected.projection == "station_cities":
        return STATION_CITY_ORDER
    if selected.projection == "products":
        return PRODUCT_ORDER
    return DETAIL_ORDER


def _detail_item(row):
    item = {
        "source": row["source"],
        "product": row["product"],
        "shape": row["shape"],
        "city" if row["level"] == "city" else "site_epoch": row["entity"],
        "indicator": row["indicator"],
        "unit": row["unit"],
        "report_kind": row["report"],
        "window_definition": row["window_name"],
        "standard_series": row["standard"],
        "source_timezone": row["zone"],
        "permitted_from": row["low"].isoformat(),
        "permitted_until": row["high"].isoformat(),
    }
    if row["station_city"] is not None:
        item.update(station_city=row["station_city"], station_city_name=row["station_city_name"])
    return item


def _sql_page(ranges, products, selected, last):
    ordering = _page_order(selected)
    order = ", ".join(ordering)
    placeholders = ", ".join("%s::timestamptz" if key == "low" else "%s" for key in ordering)
    after = f"WHERE ({order}) > ({placeholders})" if last is not None else ""
    fields = (
        STATION_CITY_FIELDS
        if selected.projection == "station_cities"
        else PRODUCT_FIELDS
        if selected.projection == "products"
        else DETAIL_FIELDS
    )
    range_products = {row["product"] for row in ranges}
    products = [product for product in products if product.pk in range_products]
    sample_refs = {}
    cnemc_sources = {p.source_id for p in products if p.source.namespace == "cnemc"}
    if cnemc_sources:
        for source, ref in SourceReference.objects.filter(
            source_id__in=cnemc_sources, dataset__in=BEIJING_DATASETS, version=BEIJING_VERSION
        ).values_list("source_id", "pk"):
            sample_refs.setdefault(source, []).append(ref)
    track_sample = bool(sample_refs)
    published_sql, published_params = _published_sql(products, selected, sample_refs)
    requested = (
        ", requested AS (SELECT tstzrange(%s, %s, '[)') AS window)"
        if _full_window(selected)
        else ""
    )
    # Only the authorized range relation can contribute a series or affect the cursor digest.
    with connection.cursor() as cursor:
        cursor.execute(
            f"""WITH allowed AS MATERIALIZED (
                SELECT * FROM jsonb_to_recordset(%s::jsonb) AS a(
                    product bigint, level text, shape text, source text, zone text, entity bigint,
                    code text, indicator text, unit text, window_name text, report text,
                    standard text, low timestamptz, high timestamptz, day_start date, day_end date,
                    station_city bigint, station_city_name text)
            ), published(level, revision, limited) AS MATERIALIZED (
                {published_sql}
            ), anchors AS (
                {_anchor_query("city", track_sample)} UNION ALL {_anchor_query("station", track_sample)}
            ){requested}, options AS MATERIALIZED (
                {_sql_options(selected, track_sample)}
            ), version AS (
                SELECT encode(sha256(convert_to(coalesce(string_agg(
                    (to_jsonb(options) - 'needs_sample')::text, E'\\n' ORDER BY {order}), ''), 'UTF8')), 'hex')
                    AS snapshot, coalesce(bool_or(needs_sample), false) AS needs_sample FROM options
            )
            SELECT snapshot, needs_sample, page.* FROM version LEFT JOIN LATERAL (
                SELECT {", ".join(fields)} FROM options {after} ORDER BY {order} LIMIT %s
            ) page ON true ORDER BY {order}""",
            [
                encoded(ranges),
                *published_params,
                *((selected.start, selected.end) if _full_window(selected) else ()),
                *(last or ()),
                selected.size + 1,
            ],
        )
        rows = cursor.fetchall()

    snapshot, needs_sample = rows[0][:2]
    items = [dict(zip(fields, row[2:], strict=True)) for row in rows if row[2] is not None]
    return (
        snapshot,
        items if selected.projection else [_detail_item(row) for row in items],
        needs_sample,
    )


def _cursor_key(row, selected):
    if selected.projection:
        return [row[key] for key in _page_order(selected)]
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
    if selected.projection == "station_cities" or selected.station_city is not None:
        products = products.filter(level="station", shape__in=("S", "H"))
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
                share_row_ids(Source.objects.filter(pk__in=product_sources.values()))
            )
            ctx = ReadContext(
                request.user.pk, product_sources, selected.synthetic, shared_lock=True
            )
            if any(p.source_id not in locked_sources for p in ctx.products.values()):
                raise Denied("page_changed")
            auth = SessionCheck(request, shared_lock=True)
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
            if _full_window(selected):
                conditions.extend(
                    [selected.projection, selected.station_city, cursor_session_binding(request)]
                )
            cursor = decode_cursor(selected.cursor, "catalog-series", auth.user_id, conditions)
            last = None
            if cursor:
                last = cursor.get("last")
                if not isinstance(last, list) or len(last) != len(_page_order(selected)):
                    raise Denied("invalid_cursor")

            source_products = [p for p in ctx.products.values() if uses_batch_source(p)]
            if not source_products:
                raise Denied()
            if (
                not _full_window(selected)
                and selected.object_id is not None
                and not any(ctx.identities(p, (selected.object_id,)) for p in source_products)
            ):
                raise Denied()
            ranges = [
                row for product in source_products for row in _series_ranges(ctx, product, selected)
            ]

            snapshot, rows, needs_sample = _sql_page(ranges, source_products, selected, last)
            page = rows[: selected.size]
            next_cursor = None
            if len(rows) > selected.size:
                next_cursor = encode_cursor(
                    "catalog-series",
                    auth.user_id,
                    conditions,
                    {"last": _cursor_key(page[-1], selected), "snapshot": snapshot},
                )
            response = {
                "results": page,
                "page": {"page_size": selected.size, "next_cursor": next_cursor},
            }
            if selected.projection:
                response["projection"] = selected.projection
            auth.finish([])
            if _full_window(selected):
                ctx.recheck_sample()
            if needs_sample:
                try:
                    national_source.check_sample_access(BEIJING_DEADLINE)
                except Denied:
                    raise Denied() from None
            if cursor and cursor.get("snapshot") != snapshot:
                raise Denied("page_changed")
        return Response(response)
    except Denied as exc:
        if exc.code == "page_changed":
            return Response({"code": exc.code}, status=409)
        return reject(exc)
