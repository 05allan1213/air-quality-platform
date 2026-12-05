"""Separate provable A07 writes from windows that need individual review."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, time

from django.core.exceptions import EmptyResultSet
from django.db import connection
from observations.cnemc_sources import endpoint_for
from observations.policy import Denied

from .queries import ledger_runs


@dataclass
class StationWriteDays:
    totals: dict
    proven_windows: set
    review_windows: set


def station_write_days(product, values, start, end, zone, max_windows):
    if endpoint_for(product) != "A07" or {"object_code", "indicator", "job"} & values.keys():
        return None
    # ledger_runs is stricter than collection_runs for A07. Bind both item and batch
    # to this same admitted attempt, instead of testing two memberships per receipt.
    runs = ledger_runs(product).exclude(batch=None).order_by().values("id", "batch_id", "window_id")
    try:
        runs_sql, args = runs.query.sql_with_params()
    except EmptyResultSet:
        return StationWriteDays({}, set(), set())
    sql = f"""
        WITH admitted(id,batch,win) AS MATERIALIZED ({runs_sql}),
        windows AS MATERIALIZED (
            SELECT a.*, (w.expected IS NULL AND w.selection='{{"mode":"all"}}'::jsonb AND
                NOT EXISTS (SELECT FROM collection_run other WHERE other.window_id=a.win AND other.id<>a.id)) AS simple
            FROM admitted a JOIN collection_workwindow w ON w.id=a.win
        ), directory AS MATERIALIZED (
            SELECT e.id, s.code, s.active_period * e.active_period AS active
            FROM observations_siteepoch e JOIN observations_station st ON st.id=e.station_id
            JOIN observations_city c ON c.id=e.city_id AND c.source_id=st.source_id
            JOIN observations_stationidentifier s ON s.station_id=st.id AND s.source_id=st.source_id
                 AND s.kind='code' AND s.active_period && e.active_period
            WHERE st.source_id=%s
        ), contributions AS MATERIALIZED (
            SELECT (v.created_at AT TIME ZONE %s)::date AS day, rc.outcome, w.win,
                   w.simple, k.site_epoch_id, i.object_code, i.observed_at, i.item_key
            FROM windows w JOIN observations_batch b ON b.id=w.batch AND NOT b.redacted
            JOIN collection_runitem i ON i.run_id=w.id AND i.window_id=w.win AND i.status IN ('accepted','reread')
            JOIN observations_receipt rc ON rc.collection_item_id=i.id AND rc.batch_id=b.id
            JOIN observations_stationrevision v ON v.id=rc.station_revision_id AND NOT v.candidate
            JOIN observations_stationobservation k ON k.id=v.key_id AND k.product_id=b.product_id
                 AND k.indicator=i.indicator AND k.observed_at_utc=i.observed_at AND k.object_code=i.object_code
            WHERE b.product_id=%s AND v.created_at >= %s AND v.created_at < %s
              AND ((rc.outcome='first' AND v.kind='initial') OR
                   (rc.outcome='content_changed' AND v.kind='source_revision'))
              AND NOT EXISTS (SELECT FROM observations_receipt other WHERE other.station_revision_id=v.id
                  AND other.outcome IN ('first','content_changed') AND other.id<>rc.id)
        ), facts AS (
            SELECT x.day, x.outcome, x.win,
                   (x.simple AND d.id IS NOT NULL AND split_part(x.item_key,'/',1)=d.id::text) AS proven
            FROM contributions x
            LEFT JOIN directory d ON d.id=x.site_epoch_id AND d.code=x.object_code AND d.active @> x.observed_at
        ), buckets AS (
            SELECT win, day, outcome, count(*) AS n, bool_and(proven) AS ok
            FROM facts GROUP BY win, day, outcome
        )
        SELECT win, day, outcome, n, bool_and(ok) OVER (PARTITION BY win) FROM buckets
    """
    with connection.cursor() as cur:
        cur.execute(
            sql,
            (
                *args,
                product.source_id,
                zone.key,
                product.pk,
                datetime.combine(start, time.min, zone),
                datetime.combine(end, time.min, zone),
            ),
        )
        rows = cur.fetchall()
    totals = defaultdict(Counter)
    proven_windows, review_windows = set(), set()
    for window, day, outcome, count, proven in rows:
        if not proven:
            # Keep the whole window on one path, even if only one cell needs review.
            review_windows.add(window)
            continue
        proven_windows.add(window)
        if len(proven_windows) > max_windows:
            raise Denied("query_too_large")
        totals[day][outcome] += count
    return StationWriteDays(dict(totals), proven_windows, review_windows)
