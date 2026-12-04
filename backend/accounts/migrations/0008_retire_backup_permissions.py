from django.db import migrations


def retire_backup_permissions(apps, schema_editor):
    db = schema_editor.connection.alias
    apps.get_model("auth", "Permission").objects.using(db).filter(
        content_type__app_label="accounts",
        content_type__model="accountstate",
        codename__in=("manage_backups", "restore_backup"),
    ).delete()


class Migration(migrations.Migration):
    dependencies = [("accounts", "0007_alter_accountstate_options")]
    operations = [
        migrations.AlterModelOptions(
            name="accountstate",
            options={
                "default_permissions": (),
                "permissions": [
                    ("manage_accounts", "Manage subordinate accounts"),
                    ("adjudicate_quality", "Adjudicate authorized quality evidence"),
                    ("manage_catalog", "Govern authorized station identities"),
                    ("maintain_city_search_alias", "Maintain local city search aliases"),
                    ("diagnose_operations", "Read authorized operational diagnostics"),
                ],
            },
        ),
        migrations.RunPython(retire_backup_permissions, migrations.RunPython.noop),
    ]
