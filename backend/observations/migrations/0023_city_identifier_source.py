from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("observations", "0022_dataset_source_reference")]
    operations = [
        migrations.AddField(
            model_name="cityidentifier",
            name="source_reference",
            field=models.ForeignKey(
                null=True, on_delete=models.PROTECT, to="observations.sourcereference"
            ),
        ),
        migrations.AddField(
            model_name="cityidentifier",
            name="map_valid_from",
            field=models.DateTimeField(null=True, blank=True),
        ),
        migrations.RunSQL(
            """
            CREATE FUNCTION v4_city_identity_origin() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                IF TG_OP = 'UPDATE' AND OLD.source_reference_id IS NOT NULL AND
                   OLD.source_reference_id IS DISTINCT FROM NEW.source_reference_id THEN
                    RAISE EXCEPTION 'city identity source already established' USING ERRCODE = '23514';
                END IF;
                IF NEW.source_reference_id IS NOT NULL AND NOT EXISTS
                   (SELECT FROM observations_sourcereference WHERE id = NEW.source_reference_id
                    AND source_id = NEW.source_id) THEN
                    RAISE EXCEPTION 'city identifier source mismatch' USING ERRCODE = '23514';
                END IF;
                RETURN NEW;
            END $$;
            CREATE TRIGGER v4_city_identity_origin BEFORE INSERT OR UPDATE OF source_id,source_reference_id
            ON observations_cityidentifier FOR EACH ROW EXECUTE FUNCTION v4_city_identity_origin();
            """,
            "DROP TRIGGER v4_city_identity_origin ON observations_cityidentifier; DROP FUNCTION v4_city_identity_origin();",
        ),
    ]
