from django.db import migrations, models

GUARDS = """
CREATE FUNCTION v4_station_directory_origin() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE station_source bigint;
BEGIN
    IF TG_OP = 'UPDATE' AND OLD.source_reference_id IS NOT NULL AND
       OLD.source_reference_id IS DISTINCT FROM NEW.source_reference_id THEN
        RAISE EXCEPTION 'station directory source already established' USING ERRCODE = '23514';
    END IF;
    IF NEW.source_reference_id IS NULL THEN
        RETURN NEW;
    END IF;
    SELECT source_id INTO station_source FROM observations_station WHERE id = NEW.station_id;
    IF NOT EXISTS (SELECT FROM observations_sourcereference WHERE id = NEW.source_reference_id
                   AND source_id = station_source) THEN
        RAISE EXCEPTION 'station directory source mismatch' USING ERRCODE = '23514';
    END IF;
    IF TG_TABLE_NAME = 'observations_stationidentifier' THEN
        IF NEW.source_id IS DISTINCT FROM station_source THEN
            RAISE EXCEPTION 'station identifier source mismatch' USING ERRCODE = '23514';
        END IF;
    ELSE
        IF NOT EXISTS (SELECT FROM observations_city WHERE id = NEW.city_id
                       AND source_id = station_source) THEN
            RAISE EXCEPTION 'site epoch city source mismatch' USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER v4_station_identifier_origin BEFORE INSERT OR UPDATE OF source_reference_id,source_id,station_id
ON observations_stationidentifier FOR EACH ROW EXECUTE FUNCTION v4_station_directory_origin();
CREATE TRIGGER v4_site_epoch_origin BEFORE INSERT OR UPDATE OF source_reference_id,city_id,station_id
ON observations_siteepoch FOR EACH ROW EXECUTE FUNCTION v4_station_directory_origin();
"""
REMOVE_GUARDS = """
DROP TRIGGER v4_site_epoch_origin ON observations_siteepoch;
DROP TRIGGER v4_station_identifier_origin ON observations_stationidentifier;
DROP FUNCTION v4_station_directory_origin();
"""


class Migration(migrations.Migration):
    dependencies = [("observations", "0023_city_identifier_source")]
    operations = [
        migrations.AddField(
            model_name=model,
            name="source_reference",
            field=models.ForeignKey(
                null=True, on_delete=models.PROTECT, to="observations.sourcereference"
            ),
        )
        for model in ("stationidentifier", "siteepoch")
    ] + [migrations.RunSQL(GUARDS, REMOVE_GUARDS)]
