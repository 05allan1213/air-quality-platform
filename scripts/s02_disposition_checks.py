"""Synthetic observation watermark verification on disposable services."""

from s02_history_checks import query, revision_value
from verify_s01 import http_case

HOUR = "2024-01-01T00:00:00Z"
F_SETUP = """
import json,sys
sys.path.insert(0, '/app/tests')
from django.contrib.auth.models import User
from s02_support import candidate, create_product, create_site
u=User.objects.get(username='operator')
"""


def t06_watermark(p, reader):
    product, site = map(
        int,
        p.shell(
            F_SETUP
            + """
product=create_product('t06-watermark')
site=create_site(product)
print(product.pk,site.pk)
"""
        ).split(),
    )
    path = query(product, site, HOUR, scope="synthetic")
    first_revision = None
    first_qualification = None
    for token, incoming, watermark, outcome in [
        (1, "10", 1, "first"),
        (3, "10", 3, "watermark_advanced"),
        (2, "20", 3, "late"),
    ]:
        label = f"v{token}={incoming}"
        batch = int(
            p.shell(
                F_SETUP
                + f"""
from observations.models import Product
from observations.revisions import fixture_ticket, ingest_batch
product=Product.objects.get(pk={product})
batch, created=ingest_batch(u.pk, product.pk, fixture_ticket(product.pk), product.contract_version,
    [candidate(product,{token},{incoming!r})])
assert created
print(batch.pk)
"""
            )
        )
        actual = p.sql(f"""
            SELECT k.watermark, v.value, v.revision_no, r.outcome, r.source_token,
                   (SELECT count(*) FROM observations_stationobservation WHERE product_id={product}),
                   (SELECT count(*) FROM observations_stationrevision WHERE key_id=k.id),
                   k.qualification_version
            FROM observations_receipt r JOIN observations_stationrevision v ON v.id=r.station_revision_id
            JOIN observations_stationobservation k ON k.id=v.key_id
            WHERE r.batch_id={batch} AND v.is_current
        """)
        lineage, qualification = actual.rsplit("|", 1)
        p.equal(
            "V06",
            label + " independent PostgreSQL reconciliation",
            lineage,
            f"{watermark}|10.000000|1|{outcome}|{token}|1|1",
        )
        if first_qualification is None:
            first_qualification = qualification
        p.equal(
            "V06", label + " qualification version unchanged", qualification, first_qualification
        )
        row = revision_value(
            http_case(p, "V06", label + " authorized exact F read", reader.call(path), 200)
        )
        p.equal(
            "V06",
            label + " value and synthetic flag",
            [row["value"], row["synthetic"]],
            ["10.000000", True],
        )
        if first_revision is None:
            first_revision = row["revision_id"]
        p.equal(
            "V06",
            label + " exact-read revision identity",
            row["revision_id"],
            first_revision,
        )
