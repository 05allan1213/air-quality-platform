-- A02 first-edition facts only. Do not fetch a second packet for reconciliation.
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
WITH delivery AS (
    SELECT r.id AS run, r.window_id, r.batch_id AS batch, r.job_id, p.id AS product,
           (w.target_start AT TIME ZONE p.source_timezone)::date AS report_day,
           w.target_start, w.target_end, r.manifest_count, r.fetched_at, r.reserved_at,
           r.result, ref.version, ref.credit, src.id AS source
      FROM collection_run r JOIN collection_job j ON j.id=r.job_id
      JOIN collection_workwindow w ON w.id=r.window_id AND w.product_id=j.product_id
      JOIN observations_product p ON p.id=j.product_id AND p.code='city-list-day' AND p.shape='D'
      JOIN observations_source src ON p.source_id=src.id AND src.namespace='cnemc'
      JOIN observations_batch b ON b.id=r.batch_id AND b.product_id=p.id AND NOT b.redacted
      JOIN observations_sourcereference ref ON ref.id=r.source_reference_id AND ref.id=b.source_reference_id AND ref.source_id=src.id
     WHERE b.id=:'batch'::bigint AND NOT p.synthetic AND r.endpoint='A02' AND r.status='finished'
       AND r.request_state='responded' AND r.reserved_at IS NOT NULL AND w.scope_key='national'
       AND w.profile=j.profile AND j.profile=b.profile AND j.profile='cnemc-day-v1'
       AND p.contract_version='cnemc.day.v1' AND p.source_timezone='Asia/Shanghai' AND j.city_id IS NULL
), facts AS (
    SELECT i.id AS item, k.city_id, k.object_code AS code, k.local_report_date AS day,
           v.id AS revision, v.value, v.quality, v.unit, k.standard_series, rc.id AS receipt,
           coalesce(rc.collection_metadata->>'source_description','') AS source_description
      FROM delivery d JOIN collection_runitem i ON i.run_id=d.run AND i.window_id=d.window_id
      JOIN observations_receipt rc ON rc.collection_item_id=i.id AND rc.batch_id=d.batch AND rc.outcome='first'
      JOIN observations_cityrevision v ON v.id=rc.city_revision_id AND v.kind='initial' AND v.is_current
      JOIN observations_cityobservation k ON k.id=v.key_id AND k.product_id=d.product
      JOIN observations_city c ON c.id=k.city_id AND c.source_id=d.source
     WHERE i.accepted AND i.status='accepted' AND i.report_city_id=k.city_id
       AND i.object_code=k.object_code AND i.indicator=k.indicator AND k.indicator='AQI'
       AND i.local_report_date=d.report_day AND i.local_report_date=k.local_report_date
       AND k.observed_at_utc IS NULL AND i.observed_at IS NULL AND k.source_local_date=d.report_day
       AND k.window_definition='local_daily' AND k.report_kind='daily' AND v.unit='1'
       AND NOT k.disputed AND NOT k.retired AND NOT v.candidate AND v.raw_value IS NULL AND v.raw_unit IS NULL
       AND d.target_start=(d.report_day::timestamp AT TIME ZONE 'Asia/Shanghai')
       AND d.target_end=((d.report_day+1)::timestamp AT TIME ZONE 'Asia/Shanghai')
), items AS (
    SELECT i.* FROM delivery d JOIN collection_runitem i ON i.run_id=d.run AND i.window_id=d.window_id
)
SELECT json_build_object(
    'delivery',(SELECT row_to_json(d) FROM delivery d),
    'items',(SELECT count(*) FROM items), 'accepted',(SELECT count(*) FROM items WHERE accepted),
    'receipts',(SELECT count(*) FROM delivery d JOIN observations_receipt rc ON rc.batch_id=d.batch),
    'linked',(SELECT count(*) FROM facts), 'cities',(SELECT count(DISTINCT city_id) FROM facts),
    'valid',(SELECT count(*) FROM facts WHERE quality='valid' AND value IS NOT NULL),
    'missing',(SELECT count(*) FROM facts WHERE quality='missing' AND value IS NULL),
    'zero',(SELECT count(*) FROM facts WHERE quality='valid' AND value=0),
    'sample',(SELECT row_to_json(f) FROM facts f WHERE quality='valid' ORDER BY code LIMIT 1)
);
COMMIT;
