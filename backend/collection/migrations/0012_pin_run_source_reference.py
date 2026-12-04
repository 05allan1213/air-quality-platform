from django.db import migrations

FORWARD = """
CREATE FUNCTION v4_run_source_origin() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.source_reference_id IS DISTINCT FROM OLD.source_reference_id
       AND (OLD.source_reference_id IS NOT NULL OR OLD.endpoint <> '') THEN
        RAISE EXCEPTION 'immutable run source reference' USING ERRCODE = '23514';
    END IF;
    IF NEW.source_reference_id IS NOT NULL AND NOT EXISTS (
        SELECT FROM observations_sourcereference ref
        JOIN observations_product p ON p.source_id = ref.source_id
        JOIN collection_job j ON j.product_id = p.id
        WHERE j.id = NEW.job_id AND ref.id = NEW.source_reference_id
    ) THEN
        RAISE EXCEPTION 'run source reference belongs to a different source' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER v4_run_source_origin BEFORE INSERT OR UPDATE OF source_reference_id,job_id
ON collection_run FOR EACH ROW EXECUTE FUNCTION v4_run_source_origin();
"""

REVERSE = """
DROP TRIGGER v4_run_source_origin ON collection_run;
DROP FUNCTION v4_run_source_origin();
"""


class Migration(migrations.Migration):
    dependencies = [("collection", "0011_run_source_reference")]
    operations = [migrations.RunSQL(FORWARD, REVERSE)]
