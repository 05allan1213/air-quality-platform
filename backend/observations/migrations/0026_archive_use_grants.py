"""Archive V3 source-control rows in place. Keep their primary keys and history."""

from django.conf import settings
from django.db import migrations, models
from django.db.models import Q

ARCHIVES = ("observations_usegrant", "observations_dispositionjob")
READ_ONLY = """
CREATE FUNCTION v4_closed_archive() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'archived source-control table' USING ERRCODE = '55000';
END $$;
""" + "\n".join(
    f"CREATE TRIGGER v4_closed_archive BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE "
    f"ON {table} FOR EACH STATEMENT EXECUTE FUNCTION v4_closed_archive();"
    for table in ARCHIVES
)
UNFREEZE = (
    "\n".join(f"DROP TRIGGER v4_closed_archive ON {table};" for table in ARCHIVES)
    + "\nDROP FUNCTION v4_closed_archive();"
)


def retire_permissions(apps, schema_editor):
    apps.get_model("auth", "Permission").objects.using(schema_editor.connection.alias).filter(
        Q(content_type__model__in=("usegrant", "dispositionjob"))
        | Q(content_type__model="product", codename="manage_grants"),
        content_type__app_label="observations",
    ).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("observations", "0025_retire_backup_authority"),
        ("collection", "0013_freeze_historical_allocations"),
    ]
    operations = (
        [
            migrations.AlterField(
                model,
                "product",
                models.ForeignKey(
                    "observations.product", db_constraint=False, on_delete=models.PROTECT
                ),
            )
            for model in ("usegrant", "dispositionjob")
        ]
        + [
            migrations.AlterField(
                "usegrant",
                field,
                models.ForeignKey(
                    settings.AUTH_USER_MODEL,
                    null=field == "revoked_by",
                    db_constraint=False,
                    on_delete=models.PROTECT,
                    related_name="+",
                ),
            )
            for field in ("confirmed_by", "revoked_by")
        ]
        + [
            migrations.AlterModelOptions(
                "product",
                options={
                    "permissions": [
                        ("manage_collection", "Manage collection jobs and pauses"),
                        ("run_collection", "Execute authorized collection jobs"),
                        ("configure_collection_schedule", "Configure collection schedules"),
                        ("import_history", "Import a controlled historical batch"),
                        ("review_observation", "Review authorized observation evidence"),
                    ]
                },
            ),
            migrations.SeparateDatabaseAndState(
                state_operations=[
                    migrations.DeleteModel("DispositionJob"),
                    migrations.DeleteModel("UseGrant"),
                ]
            ),
            migrations.RunPython(retire_permissions, migrations.RunPython.noop),
            migrations.RunSQL(READ_ONLY, UNFREEZE),
        ]
    )
