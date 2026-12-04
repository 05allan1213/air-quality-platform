import django.db.models.deletion
from django.db import migrations, models

# Batch provenance remains attached to the material used when it was acquired.
GUARDS = """
CREATE FUNCTION v4_reference_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'register a new dataset reference version' USING ERRCODE = '23514';
END $$;
CREATE TRIGGER v4_reference_version BEFORE UPDATE ON observations_sourcereference
    FOR EACH ROW WHEN (OLD IS DISTINCT FROM NEW) EXECUTE FUNCTION v4_reference_immutable();

CREATE FUNCTION v4_check_source_reference() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE owner_source bigint;
BEGIN
    IF TG_TABLE_NAME = 'observations_batch' THEN
        IF TG_OP = 'UPDATE' AND OLD.source_reference_id IS NOT NULL AND
           (OLD.source_reference_id, OLD.product_id) IS DISTINCT FROM
           (NEW.source_reference_id, NEW.product_id) THEN
            RAISE EXCEPTION 'batch provenance is immutable' USING ERRCODE = '23514';
        END IF;
        SELECT source_id INTO owner_source FROM observations_product WHERE id = NEW.product_id;
    ELSE
        owner_source := NEW.source_id;
        IF TG_OP = 'UPDATE' AND OLD.source_id <> NEW.source_id THEN
            RAISE EXCEPTION 'product source identity is immutable' USING ERRCODE = '23514';
        END IF;
    END IF;
    IF NEW.source_reference_id IS NOT NULL AND NOT EXISTS
       (SELECT FROM observations_sourcereference WHERE id = NEW.source_reference_id AND source_id = owner_source) THEN
        RAISE EXCEPTION 'dataset source mismatch' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER v4_batch_source BEFORE INSERT OR UPDATE OF source_reference_id,product_id ON observations_batch
    FOR EACH ROW EXECUTE FUNCTION v4_check_source_reference();
CREATE TRIGGER v4_product_source BEFORE INSERT OR UPDATE OF source_reference_id,source_id ON observations_product
    FOR EACH ROW EXECUTE FUNCTION v4_check_source_reference();
"""
REMOVE_GUARDS = """
DROP TRIGGER v4_product_source ON observations_product;
DROP TRIGGER v4_batch_source ON observations_batch;
DROP FUNCTION v4_check_source_reference();
DROP TRIGGER v4_reference_version ON observations_sourcereference;
DROP FUNCTION v4_reference_immutable();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("observations", "0021_park_legacy_disposition"),
    ]

    operations = [
        migrations.CreateModel(
            name="SourceReference",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("dataset", models.CharField(max_length=100)),
                ("version", models.CharField(max_length=100)),
                ("source_url", models.URLField(max_length=500)),
                ("checked_on", models.DateField()),
                ("credit", models.TextField()),
                ("use_basis", models.TextField()),
                ("scope", models.TextField()),
                ("restrictions", models.TextField(blank=True)),
                (
                    "source",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, to="observations.source"
                    ),
                ),
            ],
            options={
                "default_permissions": (),
            },
        ),
        migrations.AddField(
            model_name="batch",
            name="source_reference",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                to="observations.sourcereference",
            ),
        ),
        migrations.AddField(
            model_name="stagedinput",
            name="source_reference",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                to="observations.sourcereference",
            ),
        ),
        migrations.AddField(
            model_name="product",
            name="source_reference",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                to="observations.sourcereference",
            ),
        ),
        migrations.AddConstraint(
            model_name="sourcereference",
            constraint=models.UniqueConstraint(
                fields=("source", "dataset", "version"), name="dataset_version"
            ),
        ),
        migrations.RunSQL(GUARDS, REMOVE_GUARDS),
    ]
