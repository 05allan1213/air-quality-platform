import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("collection", "0010_schedule_plans"),
        ("observations", "0022_dataset_source_reference"),
    ]
    operations = [
        migrations.AddField(
            model_name="run",
            name="source_reference",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                to="observations.sourcereference",
            ),
        ),
    ]
