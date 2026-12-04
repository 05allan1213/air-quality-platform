"""Leave V3 history in place without reading or writing it through the active ORM."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("observations", "0026_archive_use_grants")]
    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunSQL(
                    f"ALTER TABLE observations_{model} ALTER COLUMN rights_version SET DEFAULT 0",
                    f"ALTER TABLE observations_{model} ALTER COLUMN rights_version DROP DEFAULT",
                )
                for model in ("product", "change")
            ],
            state_operations=[
                migrations.RemoveField(model, field)
                for model, field in (
                    ("product", "rights_version"),
                    ("product", "next_loss_at"),
                    ("product", "last_disposed_at"),
                    ("change", "rights_version"),
                )
            ],
        )
    ]
