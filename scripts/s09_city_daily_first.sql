-- First A06 batch only. Keep the detailed projection private; publish counts, not a dataset.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
WITH delivery AS (
    SELECT r.id AS run, r.window_id, r.batch_id AS batch, r.job_id, p.id AS product,
           j.city_id AS city, w.target_start, w.target_end, r.manifest_count, r.fetched_at,
           r.reserved_at, r.result, ref.version, ref.credit, src.id AS source
      FROM collection_run r JOIN collection_job j ON j.id=r.job_id
      JOIN collection_workwindow w ON w.id=r.window_id AND w.product_id=j.product_id
      JOIN observations_product p ON p.id=j.product_id AND p.code='city-trend-day'
      JOIN observations_source src ON p.source_id=src.id AND src.namespace='cnemc'
      JOIN observations_batch b ON b.id=r.batch_id AND b.product_id=p.id AND NOT b.redacted
      JOIN observations_sourcereference ref ON ref.id=r.source_reference_id AND ref.id=b.source_reference_id AND ref.source_id=src.id
      JOIN observations_city c ON c.id=j.city_id AND c.source_id=src.id
     WHERE b.id=:'batch'::bigint AND NOT p.synthetic AND p.shape='D' AND r.endpoint='A06'
       AND r.status='finished' AND r.request_state='responded' AND r.reserved_at<=r.fetched_at
       AND w.scope_key='city:' || j.city_id::text AND w.profile=j.profile AND j.profile=b.profile
       AND j.profile='cnemc-day-v1' AND p.contract_version='cnemc.day.v1' AND p.source_timezone='Asia/Shanghai'
       AND w.target_end-w.target_start=interval '14 days'
       AND w.target_end=date_trunc('day',r.reserved_at AT TIME ZONE p.source_timezone) AT TIME ZONE p.source_timezone
       AND ref.dataset='CNEMC city rolling daily observations' AND ref.version='local-thesis-city-daily-v1'
), items AS (
    SELECT i.* FROM delivery d JOIN collection_runitem i ON i.run_id=d.run AND i.window_id=d.window_id
), facts AS (
    SELECT k.local_report_date AS day, k.indicator, v.id AS revision, v.value::text, v.quality,
           v.unit, k.standard_series, rc.collection_metadata->>'report_statistic' AS statistic
      FROM delivery d JOIN items i ON i.run_id=d.run AND i.report_city_id=d.city
      JOIN observations_receipt rc ON rc.collection_item_id=i.id AND rc.batch_id=d.batch AND rc.outcome='first'
      JOIN observations_cityrevision v ON v.id=rc.city_revision_id AND v.kind='initial' AND v.is_current
      JOIN observations_cityobservation k ON k.id=v.key_id AND k.product_id=d.product AND k.city_id=d.city
     WHERE i.accepted AND i.status='accepted' AND i.object_code=k.object_code AND i.indicator=k.indicator
       AND k.observed_at_utc IS NULL AND i.observed_at IS NULL AND k.local_report_date=i.local_report_date
       AND k.source_local_date=i.local_report_date AND i.local_report_date >= (d.target_start AT TIME ZONE 'Asia/Shanghai')::date
       AND i.local_report_date < (d.target_end AT TIME ZONE 'Asia/Shanghai')::date
       AND EXISTS (SELECT FROM observations_cityidentifier ci WHERE ci.kind='code' AND ci.source_id=d.source
                    AND ci.city_id=d.city AND ci.code=i.object_code AND ci.active_period @> d.reserved_at)
       AND k.report_kind='daily' AND k.window_definition='local_daily' AND NOT k.disputed AND NOT k.retired AND NOT v.candidate
       AND v.raw_value IS NULL AND v.raw_unit IS NULL
), audit AS (
    SELECT count(*) FILTER (WHERE NOT COALESCE(
        unit = CASE indicator WHEN 'AQI' THEN '1' WHEN 'CO' THEN 'mg/m³' ELSE 'µg/m³' END
        AND statistic = CASE indicator WHEN 'AQI' THEN 'daily_aqi' WHEN 'O3' THEN 'daily_max_8h_mean' ELSE 'daily_mean' END
        AND standard_series = CASE indicator WHEN 'AQI' THEN 'unknown' ELSE 'not_applicable' END
        AND indicator IN ('AQI','CO','O3','SO2','NO2','PM2.5','PM10'),FALSE)) AS mismatches
      FROM facts
)
SELECT json_build_object(
    'delivery',(SELECT row_to_json(d) FROM delivery d),
    'items',(SELECT count(*) FROM items), 'accepted',(SELECT count(*) FROM items WHERE accepted),
    'absent',(SELECT count(*) FROM items WHERE status='absent'), 'rejected',(SELECT count(*) FROM items WHERE status='rejected'),
    'receipts',(SELECT count(*) FROM delivery d JOIN observations_receipt rc ON rc.batch_id=d.batch),
    'linked',(SELECT count(*) FROM facts), 'distinct_keys',(SELECT count(DISTINCT (day,indicator)) FROM facts),
    'mismatches',(SELECT mismatches FROM audit), 'days',(SELECT count(DISTINCT day) FROM facts),
    'first_day',(SELECT min(day) FROM facts), 'last_day',(SELECT max(day) FROM facts),
    'valid',(SELECT count(*) FROM facts WHERE quality='valid' AND value IS NOT NULL),
    'missing',(SELECT count(*) FROM facts WHERE quality='missing' AND value IS NULL),
    'zero',(SELECT count(*) FROM facts WHERE quality='valid' AND value::numeric=0),
    'rows',(SELECT json_agg(row_to_json(f) ORDER BY day,indicator) FROM facts f)
);
COMMIT;
