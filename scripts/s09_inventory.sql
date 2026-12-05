-- S09 persisted formal inventory. Run with psql -XAtq -v ON_ERROR_STOP=1.
-- Counts describe stored data, not a claim of publication eligibility or expected coverage.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout = '4s';
SET LOCAL lock_timeout = '400ms';
SET LOCAL TIME ZONE 'UTC';
WITH products AS MATERIALIZED (
    SELECT p.id, src.namespace AS source, p.code, p.shape, p.contract_version,
           p.source_timezone, ref.dataset AS registered_dataset, ref.version AS registered_version
      FROM observations_product p JOIN observations_source src ON src.id=p.source_id
      LEFT JOIN observations_sourcereference ref ON ref.id=p.source_reference_id
     WHERE NOT p.synthetic
), current_stock AS MATERIALIZED (
    SELECT k.product_id, k.city_id, NULL::bigint AS site_epoch_id, k.observed_at_utc,
           k.local_report_date, k.report_kind, k.standard_series, k.window_definition,
           k.disputed, k.retired, r.quality, r.kind
      FROM observations_cityobservation k JOIN products p ON p.id=k.product_id
      JOIN observations_cityrevision r ON r.key_id=k.id AND r.is_current AND NOT r.candidate
    UNION ALL
    SELECT k.product_id, e.city_id, k.site_epoch_id, k.observed_at_utc,
           k.local_report_date, k.report_kind, k.standard_series, k.window_definition,
           k.disputed, k.retired, r.quality, r.kind
      FROM observations_stationobservation k JOIN products p ON p.id=k.product_id
      JOIN observations_siteepoch e ON e.id=k.site_epoch_id
      JOIN observations_stationrevision r ON r.key_id=k.id AND r.is_current AND NOT r.candidate
), spans AS (
    SELECT product_id, report_kind, window_definition, standard_series, count(*) AS current_revisions,
           count(DISTINCT city_id) AS cities, count(DISTINCT site_epoch_id) AS site_epochs,
           count(DISTINCT observed_at_utc) AS distinct_instants,
           min(observed_at_utc) AS first_instant_utc, max(observed_at_utc) AS last_instant_utc,
           count(DISTINCT local_report_date) AS distinct_local_days,
           min(local_report_date) AS first_local_day, max(local_report_date) AS last_local_day
      FROM current_stock WHERE NOT retired
     GROUP BY product_id, report_kind, window_definition, standard_series
), counts AS (
    SELECT product_id, count(*) AS current_revisions,
           count(*) FILTER (WHERE retired) AS retired_current_revisions,
           count(*) FILTER (WHERE disputed AND NOT retired) AS disputed_active_keys,
           count(DISTINCT city_id) FILTER (WHERE NOT retired) AS active_stock_cities,
           count(DISTINCT site_epoch_id) FILTER (WHERE NOT retired) AS active_stock_site_epochs,
           count(DISTINCT observed_at_utc) FILTER (WHERE NOT retired) AS distinct_instants,
           min(observed_at_utc) FILTER (WHERE NOT retired) AS first_instant_utc,
           max(observed_at_utc) FILTER (WHERE NOT retired) AS last_instant_utc,
           count(DISTINCT local_report_date) FILTER (WHERE NOT retired) AS distinct_local_days,
           min(local_report_date) FILTER (WHERE NOT retired) AS first_local_day,
           max(local_report_date) FILTER (WHERE NOT retired) AS last_local_day,
           count(*) FILTER (WHERE quality='valid' AND NOT retired) AS stored_valid,
           count(*) FILTER (WHERE quality='missing' AND NOT retired) AS stored_missing,
           count(*) FILTER (WHERE quality='invalid' AND NOT retired) AS stored_invalid,
           count(*) FILTER (WHERE quality='suspect' AND NOT retired) AS stored_suspect,
           count(*) FILTER (WHERE quality='censored' AND NOT retired) AS stored_censored,
           count(*) FILTER (WHERE kind='initial') AS current_initial_revisions
      FROM current_stock GROUP BY product_id
), batch_receipts AS MATERIALIZED (
    SELECT rc.batch_id, count(*) AS receipts,
           count(*) FILTER (WHERE rc.outcome='first') AS first_receipts
      FROM observations_receipt rc GROUP BY rc.batch_id
), batch_items AS MATERIALIZED (
    SELECT run_id, count(*) AS persisted_items,
           count(*) FILTER (WHERE status='accepted') AS accepted,
           count(*) FILTER (WHERE status='reread') AS reread,
           count(*) FILTER (WHERE status='rejected') AS rejected,
           count(*) FILTER (WHERE status='absent') AS absent
      FROM collection_runitem GROUP BY run_id
), batches AS MATERIALIZED (
    SELECT b.product_id, b.id AS batch, b.profile, ref.version AS batch_source_version, b.redacted,
           r.endpoint, r.status AS run_status, r.result AS run_result, nullif(r.error_code,'') AS error_code,
           w.target_start AS run_target_start_utc, w.target_end AS run_target_end_utc,
           r.manifest_count, r.manifest_count - coalesce(i.persisted_items,0) AS manifest_unrecorded,
           CASE WHEN r.id IS NOT NULL THEN coalesce(i.persisted_items,0) END AS persisted_items,
           CASE WHEN r.id IS NOT NULL THEN coalesce(i.accepted,0) END AS accepted,
           CASE WHEN r.id IS NOT NULL THEN coalesce(i.reread,0) END AS reread,
           CASE WHEN r.id IS NOT NULL THEN coalesce(i.rejected,0) END AS rejected,
           CASE WHEN r.id IS NOT NULL THEN coalesce(i.absent,0) END AS absent,
           coalesce(rc.receipts,0) AS receipts, coalesce(rc.first_receipts,0) AS first_receipts
      FROM observations_batch b JOIN products p ON p.id=b.product_id
      LEFT JOIN observations_sourcereference ref ON ref.id=b.source_reference_id
      LEFT JOIN collection_run r ON r.batch_id=b.id
      LEFT JOIN collection_workwindow w ON w.id=r.window_id
      LEFT JOIN batch_items i ON i.run_id=r.id
      LEFT JOIN batch_receipts rc ON rc.batch_id=b.id
), latest_l AS (
    SELECT b.batch, b.product_id AS product, w.target_start AS instant_utc,
           b.batch_source_version AS source_version, coalesce(w.standard->>'series', 'unknown') AS standard
      FROM batches b JOIN products p ON p.id=b.product_id
      JOIN collection_run r ON r.batch_id=b.batch JOIN collection_workwindow w ON w.id=r.window_id
     WHERE p.source='cnemc' AND p.code='city-list-hour' AND p.shape='L' AND b.endpoint='A01'
       AND b.run_status='finished' AND r.request_state='responded' AND NOT b.redacted AND NOT w.disposed
       AND EXISTS (SELECT FROM observations_receipt rc WHERE rc.batch_id=b.batch AND rc.outcome='first')
     ORDER BY w.target_start DESC, b.batch ASC LIMIT 1
), latest_l_aqi AS (
    SELECT v.quality, k.city_id
      FROM latest_l l JOIN observations_receipt rc ON rc.batch_id=l.batch AND rc.outcome='first'
      JOIN observations_cityrevision v ON v.id=rc.city_revision_id AND v.is_current AND NOT v.candidate
      JOIN observations_cityobservation k ON k.id=v.key_id AND k.product_id=l.product
     WHERE k.observed_at_utc=l.instant_utc AND NOT k.retired AND NOT k.disputed AND k.indicator='AQI'
       AND k.standard_series=l.standard AND k.window_definition='hourly_label_unspecified'
)
SELECT json_build_object(
    'snapshot_at_utc', statement_timestamp(),
    'isolation', current_setting('transaction_isolation'), 'read_only', current_setting('transaction_read_only'),
    'coverage_basis', 'Persisted formal, current non-candidate revisions; quality is the stored flag on non-retired keys. Distinct times are observed, not expected.',
    'products', (SELECT json_agg(
        to_jsonb(p) || coalesce(to_jsonb(c) - 'product_id','{}'::jsonb) || jsonb_build_object(
            'spans', coalesce((SELECT json_agg(to_jsonb(s) - 'product_id'
                             ORDER BY report_kind, window_definition, standard_series)
                              FROM spans s WHERE s.product_id=p.id),'[]'::json),
            'total_receipts', (SELECT coalesce(sum(receipts),0) FROM batches b WHERE b.product_id=p.id),
            'total_first_receipts', (SELECT coalesce(sum(first_receipts),0) FROM batches b WHERE b.product_id=p.id),
            'batches', coalesce((SELECT json_agg(jsonb_strip_nulls(to_jsonb(b) - 'product_id') ORDER BY batch)
                                  FROM batches b WHERE b.product_id=p.id),'[]'::json)
        ) ORDER BY p.source,p.id) FROM products p LEFT JOIN counts c ON c.product_id=p.id),
    'latest_l', (SELECT to_jsonb(l) || jsonb_build_object(
        'stored_current_aqi_cities', (SELECT count(DISTINCT city_id) FROM latest_l_aqi),
        'stored_valid_aqi_cities', (SELECT count(DISTINCT city_id) FROM latest_l_aqi WHERE quality='valid'),
        'stored_missing_aqi_cities', (SELECT count(DISTINCT city_id) FROM latest_l_aqi WHERE quality='missing'),
        'stored_invalid_aqi_cities', (SELECT count(DISTINCT city_id) FROM latest_l_aqi WHERE quality='invalid')
    ) FROM latest_l l)
);
COMMIT;
