-- Read only. Bind the latest publication to its original scheduled run and first receipts.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
WITH windows AS (
    SELECT w.target_start AS hour, r.id AS run, r.batch_id, r.manifest_count, w.product_id,
           r.window_id, s.source_id
      FROM collection_run r
      JOIN collection_workwindow w ON w.id = r.window_id
      JOIN observations_batch b ON b.id = r.batch_id AND b.product_id = w.product_id
      JOIN observations_product p ON p.id = w.product_id
      JOIN observations_sourcereference s ON s.id = r.source_reference_id
           AND s.id = b.source_reference_id AND s.source_id = p.source_id
      JOIN observations_source src ON src.id = s.source_id
     WHERE src.namespace = 'cnemc' AND p.code = 'city-list-hour' AND NOT p.synthetic
       AND s.dataset = 'CNEMC national hourly AQI' AND s.version = 'local-thesis-facts-v1'
       AND r.endpoint = 'A01' AND r.reason = 'scheduled' AND r.status = 'finished'
       AND r.request_state = 'responded' AND r.deliveries = 1 AND w.expected IS NULL
), recent AS (
    SELECT * FROM windows WHERE hour > (SELECT max(hour) FROM windows) - interval '24 hours'
), facts AS (
    SELECT w.hour, k.city_id, k.object_code, city.name, v.id AS revision, v.value,
           i.map_place_id, i.map_valid_from, v.quality,
           (v.provenance->>'comparable')::boolean AS comparable,
           (v.provenance->>'grade')::integer AS grade, k.indicator,
           (v.raw_value IS NOT NULL OR v.raw_unit IS NOT NULL) AS raw, w.run
      FROM recent w
      JOIN observations_receipt receipt ON receipt.batch_id = w.batch_id AND receipt.outcome = 'first'
      JOIN collection_runitem item ON item.id = receipt.collection_item_id
           AND item.run_id = w.run AND item.window_id = w.window_id AND item.accepted
      JOIN observations_cityrevision v ON v.id = receipt.city_revision_id AND v.is_current
      JOIN observations_cityobservation k ON k.id = v.key_id AND k.product_id = w.product_id
           AND k.indicator = item.indicator AND k.object_code = item.object_code
           AND k.observed_at_utc = w.hour AND k.observed_at_utc = item.observed_at
      JOIN observations_city city ON city.id = k.city_id AND city.source_id = w.source_id
      JOIN observations_cityidentifier i ON i.city_id = k.city_id AND i.source_id = w.source_id
           AND i.kind = 'code' AND i.code = k.object_code AND i.active_period @> w.hour
     WHERE k.standard_series = 'HJ633-2026' AND NOT k.disputed AND NOT k.retired
)
SELECT json_build_object(
    'windows', (SELECT json_agg(json_build_object('hour', hour, 'run', run, 'batch', batch_id,
                  'product', product_id, 'manifest', manifest_count) ORDER BY hour) FROM recent),
    'counts', (SELECT json_object_agg(run, n) FROM (SELECT run, count(*) n FROM facts GROUP BY run) g),
    'raw', (SELECT count(*) FROM facts WHERE raw),
    'rows', (SELECT json_agg(json_build_array(hour, city_id, object_code, name, revision, value::text,
                  map_place_id, map_valid_from, quality, comparable, grade) ORDER BY hour, city_id)
             FROM facts WHERE indicator = 'AQI')
);
COMMIT;
