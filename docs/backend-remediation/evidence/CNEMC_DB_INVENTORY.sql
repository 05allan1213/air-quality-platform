BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;

SELECT 'R08_INV|' || jsonb_build_object('kind', 'transaction', 'read_only', current_setting('transaction_read_only'), 'isolation', current_setting('transaction_isolation'))::text;

SELECT 'R08_INV|' || jsonb_build_object('kind', 'migration_heads', 'rows', jsonb_agg(r ORDER BY r.app))::text
FROM (SELECT app, max(name) AS latest, count(*) AS applied FROM django_migrations WHERE app IN ('collection', 'observations') GROUP BY app) r;

WITH city AS (
  SELECT product_id, count(*) AS keys, count(DISTINCT city_id) AS cities,
         count(DISTINCT observed_at_utc) AS hours, count(DISTINCT local_report_date) AS days,
         count(DISTINCT observed_at_utc) FILTER (WHERE indicator = 'AQI' AND NOT retired AND NOT disputed) AS undisputed_aqi_hours,
         min(observed_at_utc) AS earliest_hour, max(observed_at_utc) AS latest_hour
  FROM observations_cityobservation GROUP BY product_id
), station AS (
  SELECT product_id, count(*) AS keys, count(DISTINCT site_epoch_id) AS station_epochs,
         count(DISTINCT observed_at_utc) AS hours, count(DISTINCT local_report_date) AS days
  FROM observations_stationobservation GROUP BY product_id
), rev AS (
  SELECT k.product_id, count(*) AS revisions, count(*) FILTER (WHERE r.is_current) AS current,
         count(*) FILTER (WHERE r.raw_value IS NOT NULL) AS raw_value_fields,
         count(*) FILTER (WHERE r.raw_unit IS NOT NULL) AS raw_unit_fields
  FROM observations_cityrevision r JOIN observations_cityobservation k ON k.id = r.key_id
  GROUP BY k.product_id
), run AS (
  SELECT w.product_id, count(*) AS runs,
         count(*) FILTER (WHERE r.request_state = 'responded' AND r.status = 'finished') AS finished_responded,
         count(*) FILTER (WHERE r.reason = 'scheduled') AS scheduled,
         count(*) FILTER (WHERE r.request_state IN ('possible', 'responded')) AS requests_reserved
  FROM collection_run r JOIN collection_workwindow w ON w.id = r.window_id GROUP BY w.product_id
), receipts AS (
  SELECT b.product_id, count(*) AS receipts
  FROM observations_receipt r JOIN observations_batch b ON b.id = r.batch_id GROUP BY b.product_id
), jobs AS (
  SELECT product_id, count(*) AS jobs, count(*) FILTER (WHERE enabled) AS enabled_jobs,
         count(*) FILTER (WHERE next_due_at IS NOT NULL) AS jobs_with_due_time
  FROM collection_job GROUP BY product_id
)
SELECT 'R08_INV|' || jsonb_build_object('kind', 'products', 'rows', coalesce(jsonb_agg(
  jsonb_build_object('namespace', ns.namespace, 'product', p.code, 'family', p.family,
    'city_keys', coalesce(c.keys, 0), 'city_distinct', coalesce(c.cities, 0), 'city_hours', coalesce(c.hours, 0),
    'city_report_dates', coalesce(c.days, 0), 'city_undisputed_aqi_hours', coalesce(c.undisputed_aqi_hours, 0),
    'city_first_hour', c.earliest_hour, 'city_last_hour', c.latest_hour,
    'station_keys', coalesce(s.keys, 0), 'station_epochs', coalesce(s.station_epochs, 0), 'station_hours', coalesce(s.hours, 0), 'station_report_dates', coalesce(s.days,0),
    'city_revisions', coalesce(v.revisions, 0), 'city_current_revisions', coalesce(v.current, 0),
    'city_revision_raw_value_field_count', coalesce(v.raw_value_fields, 0), 'city_revision_raw_unit_field_count', coalesce(v.raw_unit_fields, 0),
    'runs', coalesce(a.runs, 0), 'finished_responded', coalesce(a.finished_responded, 0), 'scheduled', coalesce(a.scheduled, 0), 'requests_reserved', coalesce(a.requests_reserved, 0),
    'jobs', coalesce(j.jobs, 0), 'enabled_jobs', coalesce(j.enabled_jobs, 0), 'jobs_with_due_time', coalesce(j.jobs_with_due_time, 0), 'receipts', coalesce(r.receipts, 0)
  ) ORDER BY ns.namespace, p.code), '[]'::jsonb))::text
FROM observations_product p JOIN observations_source ns ON ns.id = p.source_id
LEFT JOIN city c ON p.id = c.product_id LEFT JOIN station s ON p.id = s.product_id LEFT JOIN rev v ON p.id = v.product_id
LEFT JOIN run a ON p.id = a.product_id LEFT JOIN jobs j ON p.id = j.product_id LEFT JOIN receipts r ON p.id = r.product_id
WHERE NOT p.synthetic AND ns.namespace IN ('cnemc', 'uci.501');

WITH families AS (SELECT unnest(ARRAY['L', 'C', 'S', 'T', 'D', 'H']) AS family)
SELECT 'R08_INV|' || jsonb_build_object('kind', 'non_synthetic_products_by_family', 'rows', jsonb_agg(r ORDER BY r.family))::text
FROM (SELECT f.family, count(p.id) AS products FROM families f LEFT JOIN observations_product p ON p.family = f.family AND NOT p.synthetic GROUP BY f.family) r;

SELECT 'R08_INV|' || jsonb_build_object('kind', 'collection_runs', 'rows', coalesce(jsonb_agg(r ORDER BY r.endpoint, r.status, r.request_state), '[]'::jsonb))::text
FROM (SELECT r.endpoint, r.status, r.request_state, count(*) AS runs, min(r.fetched_at) AS first_fetched_utc, max(r.fetched_at) AS last_fetched_utc
      FROM collection_run r JOIN collection_workwindow w ON w.id = r.window_id
      JOIN observations_product p ON p.id = w.product_id JOIN observations_source s ON s.id = p.source_id
      WHERE s.namespace = 'cnemc' AND NOT p.synthetic GROUP BY r.endpoint, r.status, r.request_state) r;

SELECT 'R08_INV|' || jsonb_build_object('kind', 'cnemc_grant_operations', 'rows', coalesce(jsonb_agg(r ORDER BY r.product, r.operation, r.audience), '[]'::jsonb))::text
FROM (SELECT p.code AS product, g.operation, g.audience, count(*) AS grants,
             count(*) FILTER (WHERE g.effect = 'allow' AND g.revoked_at IS NULL AND g.valid_from <= clock_timestamp()
               AND (g.valid_until IS NULL OR g.valid_until > clock_timestamp()) AND (g.retain_until IS NULL OR g.retain_until > clock_timestamp())) AS active_allow_rows,
             max(g.max_total_requests) AS max_total_request_ceiling
      FROM observations_usegrant g JOIN observations_product p ON p.id = g.product_id JOIN observations_source s ON s.id = p.source_id
      WHERE s.namespace = 'cnemc' AND NOT p.synthetic GROUP BY p.code, g.operation, g.audience) r;

ROLLBACK;
