from importlib import import_module

from django.db import migrations

old = import_module("collection.migrations.0014_daily_runitem")
old_function = (
    old.Migration.operations[-1]
    .sql.split("CREATE TRIGGER", 1)[0]
    .replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
)
run_function = old.DAILY_RUN.replace(
    "OR (j.profile NOT IN ('cnemc-hour-v1','cnemc-day-v1')",
    """OR (j.profile='cnemc-day-v1' AND NEW.endpoint='A06' AND p.code='city-trend-day'
        AND p.shape='D' AND p.contract_version='cnemc.day.v1' AND p.level='city'
        AND p.source_timezone='Asia/Shanghai' AND w.scope_key='city:' || j.city_id::text
        AND EXISTS (SELECT FROM observations_city c WHERE c.id=j.city_id AND c.source_id=p.source_id)
        AND w.target_end=(date_trunc('day',w.target_end AT TIME ZONE p.source_timezone) AT TIME ZONE p.source_timezone)
        AND w.target_start=((w.target_end AT TIME ZONE p.source_timezone - interval '14 days') AT TIME ZONE p.source_timezone))
    OR (j.profile NOT IN ('cnemc-hour-v1','cnemc-day-v1')""",
)

item_function = """
CREATE OR REPLACE FUNCTION s09_item_time_dimension() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NOT EXISTS (
    SELECT FROM collection_workwindow w
    JOIN observations_product p ON p.id=w.product_id
    WHERE w.id=NEW.window_id AND (
      (p.shape<>'D' AND NEW.local_report_date IS NULL AND NEW.report_city_id IS NULL)
      OR (p.shape='D' AND NEW.local_report_date IS NOT NULL AND p.source_timezone='Asia/Shanghai'
        AND EXISTS (SELECT FROM observations_city c WHERE c.id=NEW.report_city_id AND c.source_id=p.source_id)
        AND ((p.code<>'city-trend-day'
          AND w.target_start=(NEW.local_report_date::timestamp AT TIME ZONE p.source_timezone)
          AND w.target_end=((NEW.local_report_date+1)::timestamp AT TIME ZONE p.source_timezone))
        OR (p.code='city-trend-day'
          AND NEW.local_report_date >= (w.target_start AT TIME ZONE p.source_timezone)::date
          AND NEW.local_report_date < (w.target_end AT TIME ZONE p.source_timezone)::date
          AND EXISTS (SELECT FROM collection_run r JOIN collection_job j ON r.job_id=j.id
            WHERE r.id=NEW.run_id AND r.window_id=w.id AND r.endpoint='A06'
              AND j.product_id=p.id AND j.city_id=NEW.report_city_id)))))
  ) THEN RAISE EXCEPTION 'item time dimension outside product window' USING ERRCODE='23514';
  END IF;
  RETURN NEW;
END $$;
"""


def trigger(fields):
    return f"""DROP TRIGGER s09_item_time_dimension ON collection_runitem;
    CREATE TRIGGER s09_item_time_dimension BEFORE INSERT OR UPDATE OF {fields}
    ON collection_runitem FOR EACH ROW EXECUTE FUNCTION s09_item_time_dimension();"""


item_fields = "window_id,local_report_date,observed_at,report_city_id"


class Migration(migrations.Migration):
    dependencies = [("collection", "0014_daily_runitem")]
    operations = [
        migrations.RunSQL(
            run_function + item_function + trigger(item_fields + ",run_id"),
            old.DAILY_RUN + old_function + trigger(item_fields),
        )
    ]
