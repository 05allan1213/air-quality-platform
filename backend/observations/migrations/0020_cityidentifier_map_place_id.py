from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("observations", "0019_product_schedule_permission")]
    operations = [
        migrations.AddField(
            model_name="cityidentifier",
            name="map_place_id",
            field=models.CharField(blank=True, max_length=16),
        )
    ]
