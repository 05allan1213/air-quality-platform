"""Keep old allocation IDs as historical facts and retire the live foreign keys."""

from importlib import import_module

from django.db import migrations, models

FORWARD = """
CREATE OR REPLACE FUNCTION s03_freeze_job() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.validation_grant_id IS NOT NULL THEN
            RAISE EXCEPTION 'retired allocation' USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.validation_grant_id IS DISTINCT FROM NEW.validation_grant_id
       OR (OLD.disposed AND NEW IS DISTINCT FROM OLD) THEN
        RAISE EXCEPTION 'immutable historical job' USING ERRCODE = '23514';
    END IF;
    IF (ROW(NEW.product_id,NEW.city_id,NEW.profile,NEW.executor_id,NEW.cadence_seconds)
        IS DISTINCT FROM ROW(OLD.product_id,OLD.city_id,OLD.profile,OLD.executor_id,OLD.cadence_seconds)
        OR ROW(NEW.expected_codes,NEW.roster_basis,NEW.selection,NEW.backfill_policy,NEW.standard,NEW.disposed)
        IS DISTINCT FROM ROW(OLD.expected_codes,OLD.roster_basis,OLD.selection,OLD.backfill_policy,OLD.standard,OLD.disposed))
        AND EXISTS (SELECT FROM collection_run WHERE job_id=OLD.id) THEN
        RAISE EXCEPTION 'create a new job configuration' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;
DROP TRIGGER s03_freeze_job ON collection_job;
CREATE TRIGGER s03_freeze_job BEFORE INSERT OR UPDATE ON collection_job
FOR EACH ROW EXECUTE FUNCTION s03_freeze_job();
CREATE OR REPLACE FUNCTION cnemc_run_contract() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (TG_OP='INSERT' AND NEW.validation_grant_id IS NOT NULL)
        OR (TG_OP='UPDATE' AND NEW.validation_grant_id IS DISTINCT FROM OLD.validation_grant_id) THEN
        RAISE EXCEPTION 'retired allocation' USING ERRCODE = '23514';
    END IF;
    IF TG_OP='UPDATE' AND OLD.request_state='disposed' AND
        ROW(NEW.request_state,NEW.reserved_at,NEW.occupied_until) IS DISTINCT FROM
        ROW(OLD.request_state,OLD.reserved_at,OLD.occupied_until) THEN
        RAISE EXCEPTION 'request ledger disposed' USING ERRCODE = '23514';
    END IF;
    IF TG_OP='UPDATE' AND OLD.endpoint <> '' AND
        (ROW(NEW.job_id,NEW.window_id,NEW.endpoint) IS DISTINCT FROM ROW(OLD.job_id,OLD.window_id,OLD.endpoint)
         OR OLD.reserved_at IS NOT NULL AND NEW.reserved_at IS DISTINCT FROM OLD.reserved_at) THEN
        RAISE EXCEPTION 'immutable request contract' USING ERRCODE = '23514';
    END IF;
    IF NOT EXISTS (SELECT FROM collection_job j JOIN observations_product p ON p.id=j.product_id
        JOIN collection_workwindow w ON w.id=NEW.window_id AND w.product_id=p.id AND w.profile=j.profile
        WHERE j.id=NEW.job_id AND NEW.validation_grant_id IS NOT DISTINCT FROM j.validation_grant_id AND (
            (j.profile <> 'cnemc-hour-v1' AND NEW.endpoint='' AND NEW.validation_grant_id IS NULL)
            OR (j.profile='cnemc-hour-v1' AND (p.code,NEW.endpoint) IN (
                ('city-list-hour','A01'),('city-live-hour','A03'),('station-city-hour','A04'),
                ('city-trend-hour','A05'),('station-national-hour','A07'),('station-national-hour','A10'))))) THEN
        RAISE EXCEPTION 'inconsistent request contract' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;
"""

# Reinstate the verified V3 trigger bodies on backwards migration.
original = (
    import_module("collection.migrations.0007_cnemc_window_contracts").Migration.operations[-1].sql
)
REVERSE = (
    original[
        original.index("CREATE OR REPLACE FUNCTION s03_freeze_job") : original.index(
            "CREATE TRIGGER cnemc_run_contract"
        )
    ].replace("CREATE FUNCTION cnemc_run_contract", "CREATE OR REPLACE FUNCTION cnemc_run_contract")
    + """DROP TRIGGER s03_freeze_job ON collection_job;
CREATE TRIGGER s03_freeze_job BEFORE UPDATE ON collection_job FOR EACH ROW EXECUTE FUNCTION s03_freeze_job();"""
)


class Migration(migrations.Migration):
    dependencies = [("collection", "0012_pin_run_source_reference")]
    operations = [
        migrations.AlterField(
            model,
            "validation_grant",
            models.ForeignKey(
                "observations.usegrant",
                null=True,
                db_constraint=False,
                on_delete=models.PROTECT,
                related_name="+",
            ),
        )
        for model in ("job", "run")
    ] + [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.RemoveConstraint("run", "s03_request_budget"),
                *[
                    operation
                    for model in ("job", "run")
                    for operation in (
                        migrations.RemoveField(model, "validation_grant"),
                        migrations.AddField(
                            model,
                            "validation_grant_id",
                            models.BigIntegerField(null=True, editable=False, db_index=True),
                        ),
                    )
                ],
                migrations.AddConstraint(
                    "run",
                    models.CheckConstraint(
                        name="s03_request_budget",
                        condition=models.Q(request_state="unsent", reserved_at=None)
                        | models.Q(
                            request_state__in=["possible", "responded"], reserved_at__isnull=False
                        )
                        | (
                            models.Q(
                                request_state="disposed",
                                validation_grant_id=None,
                                reserved_at=None,
                                occupied_until=None,
                            )
                            & ~models.Q(endpoint="")
                            & ~models.Q(status__in=["pending", "running"])
                        ),
                    ),
                ),
            ]
        ),
        migrations.RunSQL(FORWARD, REVERSE),
    ]
