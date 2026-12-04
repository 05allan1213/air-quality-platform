from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("samples", "0001_initial")]
    replaces = [("samples", "0002_local_grants")]

    # Fresh installations skip the seed; upgraded databases keep the old table and rows.
    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[migrations.DeleteModel(name="FixtureGrant")],
        )
    ]
