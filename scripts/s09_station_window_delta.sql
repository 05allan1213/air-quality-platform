-- Compare two different scheduled A07 publications; site ids and counts are not a roster.
-- psql -X -v ON_ERROR_STOP=1 -v earlier=<batch> -v later=<batch>
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout = '20s';
WITH publications AS (
    SELECT r.batch_id AS batch,r.id AS run,r.job_id,r.window_id,r.scheduled_for,r.created_at,
           r.started_at,r.reserved_at,r.fetched_at,r.finished_at,r.deliveries,r.manifest_count,r.result,
           w.target_start AS hour,w.product_id,p.source_id,w.owner IS NULL AND w.lease_until IS NULL AS released
    FROM collection_run r JOIN collection_workwindow w ON w.id=r.window_id AND NOT w.disposed AND w.expected IS NULL
    JOIN observations_batch b ON b.id=r.batch_id AND b.product_id=w.product_id AND NOT b.redacted
    JOIN observations_product p ON p.id=w.product_id AND p.code='station-national-hour' AND NOT p.synthetic
    JOIN observations_source s ON s.id=p.source_id AND s.namespace='cnemc'
    JOIN observations_sourcereference ref ON ref.id=r.source_reference_id AND ref.id=b.source_reference_id
         AND ref.source_id=s.id AND ref.version='local-thesis-stations-v1'
    WHERE r.batch_id IN (:'earlier'::bigint, :'later'::bigint) AND r.endpoint='A07'
      AND r.reason='scheduled' AND r.status='finished' AND r.request_state='responded'
), pair AS (
    SELECT a.batch AS earlier,b.batch AS later FROM publications a JOIN publications b
      ON a.job_id=b.job_id AND a.product_id=b.product_id AND a.hour<b.hour
    WHERE a.batch=:'earlier'::bigint AND b.batch=:'later'::bigint
), facts AS (
    SELECT p.batch,v.id AS revision,v.value,v.quality,k.object_code,ep.id AS epoch,ep.city_id
    FROM publications p JOIN observations_receipt rc ON rc.batch_id=p.batch AND rc.outcome='first'
    JOIN collection_runitem i ON i.id=rc.collection_item_id AND i.accepted AND i.run_id=p.run
         AND i.window_id=p.window_id AND i.observed_at=p.hour
    JOIN observations_stationrevision v ON v.id=rc.station_revision_id AND v.is_current
         AND v.raw_value IS NULL AND v.raw_unit IS NULL
    JOIN observations_stationobservation k ON k.id=v.key_id AND k.product_id=p.product_id
         AND k.observed_at_utc=i.observed_at AND k.indicator=i.indicator AND k.object_code=i.object_code
         AND NOT k.disputed AND NOT k.retired
    JOIN observations_siteepoch ep ON ep.id=k.site_epoch_id AND ep.active_period @> p.hour
    JOIN observations_stationidentifier si ON si.station_id=ep.station_id AND si.kind='code'
         AND si.source_id=p.source_id AND si.code=k.object_code AND si.active_period @> p.hour
), sites AS (
    SELECT DISTINCT batch,object_code,epoch,city_id FROM facts
), delta AS (
    SELECT count(*) FILTER (WHERE a.epoch=b.epoch AND a.city_id=b.city_id) AS reused,
           count(*) FILTER (WHERE a.epoch IS NULL) AS added_codes,
           count(*) FILTER (WHERE b.epoch IS NULL) AS absent_codes,
           count(*) FILTER (WHERE a.epoch<>b.epoch OR a.city_id<>b.city_id) AS changed
    FROM (SELECT * FROM sites WHERE batch=:'earlier'::bigint) a
    FULL JOIN (SELECT * FROM sites WHERE batch=:'later'::bigint) b USING (object_code)
), summary AS (
    SELECT p.*,
      (SELECT count(*) FROM collection_runitem i WHERE i.run_id=p.run) AS items,
      (SELECT count(*) FROM collection_runitem i WHERE i.run_id=p.run AND NOT i.accepted) AS unaccepted,
      (SELECT count(*) FROM observations_receipt c WHERE c.batch_id=p.batch) AS receipts,
      (SELECT count(DISTINCT revision) FROM facts f WHERE f.batch=p.batch) AS revisions,
      (SELECT count(DISTINCT epoch) FROM sites s WHERE s.batch=p.batch) AS sites,
      (SELECT count(DISTINCT city_id) FROM sites s WHERE s.batch=p.batch) AS cities,
      (SELECT jsonb_object_agg(quality,n) FROM (SELECT quality,count(*) AS n FROM facts f WHERE f.batch=p.batch GROUP BY quality) q) AS qualities,
      (SELECT count(*) FROM facts f WHERE f.batch=p.batch AND f.quality='valid' AND f.value=0) AS valid_zero,
      (SELECT jsonb_object_agg(code,n) FROM (SELECT code,count(*) AS n FROM observations_qualityissue e WHERE e.batch_id=p.batch AND e.run_id=p.run GROUP BY code) q) AS events,
      (SELECT count(*) FROM collection_run r JOIN collection_job j ON r.job_id=j.id JOIN observations_product v ON v.id=j.product_id AND v.source_id=p.source_id
       WHERE r.reserved_at>p.reserved_at-interval '1 hour' AND r.reserved_at<=p.reserved_at) AS rolling_reservations
    FROM publications p
)
SELECT json_build_object('windows',(SELECT json_agg(s ORDER BY hour) FROM summary s),
                         'sites',(SELECT row_to_json(d) FROM delta d)) FROM pair;
COMMIT;
