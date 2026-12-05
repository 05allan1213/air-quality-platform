from importlib import import_module

from django.db import migrations, models

# Retain the immutable historical Run checks verbatim. Extend only the exact connector pair.
PREVIOUS = import_module("collection.migrations.0013_freeze_historical_allocations").FORWARD
ORIGINAL_RUN = PREVIOUS[PREVIOUS.index("CREATE OR REPLACE FUNCTION cnemc_run_contract") :]
DAILY_RUN = ORIGINAL_RUN.replace(
    "(j.profile <> 'cnemc-hour-v1' AND NEW.endpoint=''",
    "(j.profile='cnemc-day-v1' AND NEW.endpoint='A02' AND p.code='city-list-day' "
    "AND p.shape='D' AND p.contract_version='cnemc.day.v1' AND j.city_id IS NULL) "
    "OR (j.profile NOT IN ('cnemc-hour-v1','cnemc-day-v1') AND NEW.endpoint=''",
)


class Migration(migrations.Migration):
    dependencies = [("collection", "0013_freeze_historical_allocations")]
    operations = [
        migrations.RunSQL(DAILY_RUN, ORIGINAL_RUN),
        migrations.AddField(
            model_name="runitem", name="local_report_date", field=models.DateField(null=True)
        ),
        migrations.AddField(
            model_name="runitem",
            name="report_city",
            field=models.ForeignKey(null=True, on_delete=models.PROTECT, to="observations.city"),
        ),
        migrations.AlterField(
            model_name="runitem", name="observed_at", field=models.DateTimeField(null=True)
        ),
        migrations.AddConstraint(
            model_name="runitem",
            constraint=models.CheckConstraint(
                condition=models.Q(observed_at__isnull=False, local_report_date__isnull=True)
                | models.Q(observed_at__isnull=True, local_report_date__isnull=False),
                name="s09_item_one_time_key",
            ),
        ),
        # A nullable hour on an hourly item would invalidate existing ledger consumers. Bind
        # the time dimension to the frozen window and verify the whole source-local day.
        migrations.RunSQL(
            """CREATE FUNCTION s09_item_time_dimension() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                IF NOT EXISTS (
                    SELECT FROM collection_workwindow w
                    JOIN observations_product p ON p.id=w.product_id
                    WHERE w.id=NEW.window_id AND (
                        (p.shape<>'D' AND NEW.local_report_date IS NULL AND NEW.report_city_id IS NULL) OR
                        (p.shape='D' AND NEW.local_report_date IS NOT NULL AND
                         p.source_timezone='Asia/Shanghai' AND
                         EXISTS (SELECT FROM observations_city c WHERE c.id=NEW.report_city_id AND c.source_id=p.source_id) AND
                         w.target_start=(NEW.local_report_date::timestamp AT TIME ZONE p.source_timezone) AND
                         w.target_end=((NEW.local_report_date + 1)::timestamp AT TIME ZONE p.source_timezone))
                    )
                ) THEN RAISE EXCEPTION 'item time dimension outside product window' USING ERRCODE='23514';
                END IF;
                RETURN NEW;
            END $$;
            CREATE TRIGGER s09_item_time_dimension BEFORE INSERT OR UPDATE OF window_id,local_report_date,observed_at,report_city_id
            ON collection_runitem FOR EACH ROW EXECUTE FUNCTION s09_item_time_dimension();""",
            """DROP TRIGGER s09_item_time_dimension ON collection_runitem;
            DROP FUNCTION s09_item_time_dimension();""",
        ),
    ]
