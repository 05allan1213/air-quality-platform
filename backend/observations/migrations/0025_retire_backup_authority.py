from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("observations", "0024_station_identity_source")]
    operations = [
        # Preserve every historical ID. Retired tables must not participate in
        # the lifecycle of active users, sessions or products. The relationship
        # between a historical intent and its historical segment stays intact.
        migrations.AlterField(
            "restoreintent",
            "session",
            models.ForeignKey(
                null=True, db_constraint=False, on_delete=models.SET_NULL, to="sessions.session"
            ),
        ),
        *[
            migrations.AlterField(
                model,
                "actor",
                models.ForeignKey(
                    settings.AUTH_USER_MODEL,
                    null=True,
                    db_constraint=False,
                    on_delete=models.SET_NULL,
                ),
            )
            for model in ("restoreintent", "backupsegment")
        ],
        *[
            migrations.AlterField(
                model,
                "product",
                models.ForeignKey(
                    "observations.product", db_constraint=False, on_delete=models.PROTECT
                ),
            )
            for model in ("backupauthorityevent", "backupsegment")
        ],
        migrations.AlterField(
            "backupsubject",
            "user",
            models.OneToOneField(
                settings.AUTH_USER_MODEL,
                primary_key=True,
                serialize=False,
                db_constraint=False,
                on_delete=models.CASCADE,
            ),
        ),
        migrations.SeparateDatabaseAndState(
            database_operations=[],
            state_operations=[
                migrations.DeleteModel(name=name)
                for name in (
                    "RestoreIntent",
                    "BackupSegment",
                    "BackupAuthorityEvent",
                    "BackupSubject",
                )
            ],
        ),
    ]
