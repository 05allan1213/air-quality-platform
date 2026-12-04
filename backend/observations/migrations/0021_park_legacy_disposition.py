from django.db import migrations
from django.utils import timezone


def park_disposition(apps, schema_editor):
    db = schema_editor.connection.alias
    schedules = apps.get_model("django_celery_beat", "PeriodicTask").objects.using(db)
    if schedules.filter(task="observations.dispose", enabled=True).update(enabled=False):
        markers = apps.get_model("django_celery_beat", "PeriodicTasks").objects.using(db)
        markers.update_or_create(ident=1, defaults={"last_update": timezone.now()})


class Migration(migrations.Migration):
    dependencies = [
        ("observations", "0020_cityidentifier_map_place_id"),
        ("django_celery_beat", "0019_alter_periodictasks_options"),
    ]
    # Rolling back schema must never re-arm a destructive schedule.
    operations = [migrations.RunPython(park_disposition, migrations.RunPython.noop)]
