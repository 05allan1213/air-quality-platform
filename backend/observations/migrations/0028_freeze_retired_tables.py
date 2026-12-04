"""Protect the remaining V3 archives against writes, including empty statements."""

from django.db import migrations

ARCHIVES = (
    "observations_backupsegment",
    "observations_backupauthorityevent",
    "observations_backupsubject",
    "observations_restoreintent",
    "samples_fixturegrant",
)


class Migration(migrations.Migration):
    dependencies = [
        ("observations", "0027_retire_policy_watermarks"),
        ("samples", "0003_retire_fixture_grant"),
    ]
    operations = [
        migrations.RunSQL(
            f"CREATE TRIGGER v4_closed_archive BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE "
            f"ON {table} FOR EACH STATEMENT EXECUTE FUNCTION v4_closed_archive()",
            f"DROP TRIGGER v4_closed_archive ON {table}",
        )
        for table in ARCHIVES
    ]
