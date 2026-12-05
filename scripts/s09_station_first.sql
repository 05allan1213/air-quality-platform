-- S09 station first-publication audit. A04 and A07 remain separate products.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
WITH publication AS (
    SELECT r.id AS run, r.job_id AS job, r.batch_id AS batch, r.endpoint, r.window_id,
           r.manifest_count, w.target_start AS hour, p.id AS product, p.source_id, ref.credit
    FROM collection_run r
    JOIN collection_workwindow w ON w.id=r.window_id AND NOT w.disposed
    JOIN observations_batch b ON b.id=r.batch_id AND b.product_id=w.product_id AND NOT b.redacted
    JOIN observations_product p ON p.id=w.product_id AND NOT p.synthetic
    JOIN observations_source src ON src.id=p.source_id AND src.namespace='cnemc'
    JOIN observations_sourcereference ref ON ref.id=r.source_reference_id
         AND ref.id=b.source_reference_id AND ref.source_id=p.source_id
    WHERE b.id=:'batch'::bigint AND r.status='finished' AND r.request_state='responded'
      AND w.expected IS NULL AND (r.endpoint,p.code,ref.version) IN (
          ('A04','station-city-hour','local-thesis-city-stations-v1'),
          ('A07','station-national-hour','local-thesis-stations-v1'))
), facts AS (
    SELECT e.city_id, e.station_id, e.id AS entity, e.name, k.indicator, k.observed_at_utc AS at,
           v.value::text, v.quality, v.limit_value::text AS censor_limit,
           v.limit_operator AS censor_direction, v.unit, k.standard_series, k.window_definition,
           k.report_kind, v.id AS revision
    FROM publication p
    JOIN observations_receipt receipt ON receipt.batch_id=p.batch AND receipt.outcome='first'
    JOIN collection_runitem i ON i.id=receipt.collection_item_id AND i.accepted
         AND i.run_id=p.run AND i.window_id=p.window_id AND i.observed_at=p.hour
    JOIN observations_stationrevision v ON v.id=receipt.station_revision_id AND v.is_current
         AND v.raw_value IS NULL AND v.raw_unit IS NULL
    JOIN observations_stationobservation k ON k.id=v.key_id AND k.product_id=p.product
         AND k.observed_at_utc=i.observed_at AND k.indicator=i.indicator AND k.object_code=i.object_code
         AND NOT k.disputed AND NOT k.retired
    JOIN observations_siteepoch e ON e.id=k.site_epoch_id AND e.active_period @> p.hour
    JOIN observations_stationidentifier s ON s.station_id=e.station_id AND s.kind='code'
         AND s.source_id=p.source_id AND s.code=k.object_code AND s.active_period @> p.hour
), city AS (
    SELECT c.city_id FROM observations_cityidentifier c JOIN publication p
      ON c.source_id=p.source_id AND c.active_period @> p.hour
    WHERE c.kind='code' AND c.code=:'city_code'
)
SELECT json_build_object('publication', (SELECT row_to_json(p) FROM publication p),
    'earlier', EXISTS (SELECT FROM observations_stationobservation k JOIN publication p
                             ON k.product_id=p.product AND k.observed_at_utc<p.hour),
    'counts', (SELECT json_object_agg(quality,n) FROM (SELECT quality,count(*) n FROM facts GROUP BY quality) q),
    'revisions', (SELECT count(DISTINCT revision) FROM facts),
    'sites', (SELECT count(DISTINCT entity) FROM facts), 'cities', (SELECT count(DISTINCT city_id) FROM facts),
    'rows', (SELECT json_agg(f ORDER BY entity,indicator) FROM facts f JOIN city USING (city_id)));
COMMIT;
