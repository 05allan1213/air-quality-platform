"""Provenance of locally authored observation fixtures, never an online source."""

from datetime import date

from django.db.models import F, Q

from .models import SourceReference

MATERIAL = {
    "dataset": "air-quality-platform authored observations",
    "version": "authored-f-v1",
    "source_url": "https://github.com/05allan1213/air-quality-platform/tree/main/tests",
    "checked_on": date(2026, 12, 4),
    "credit": "城市空气质量平台 · 项目自编 F 测试数据",
    "use_basis": "Project-authored test inputs, not external environmental observations.",
    "scope": "Local synthetic queries, analysis, test exports and verification.",
    "restrictions": "Label as F. Not evidence of real publication, identity or coordinates.",
}


def references(source):
    return SourceReference.objects.filter(source=source, **MATERIAL)


def local_namespace(namespace):
    return namespace.startswith(("test.s02.", "test.s05.")) or namespace == "s07.fixture"


def is_authored_fixture(product):
    if not (
        product.synthetic
        and product.family == "F"
        and product.source_reference_id
        and local_namespace(product.source.namespace)
    ):
        return False
    ref = product.source_reference
    return ref.source_id == product.source_id and all(
        getattr(ref, k) == v for k, v in MATERIAL.items()
    )


def receipt_lineage(product):
    """The signed fixture importer records a UUID batch and has no HTTP Run or item."""
    key = f"{product.level}_revision__key__"
    return Q(
        batch__product_id=product.pk,
        batch__source_reference_id__in=references(product.source).values("pk"),
        batch__profile=product.contract_version,
        batch__identity__regex=r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
        batch__redacted=False,
        batch__collection_run__isnull=True,
        collection_item__isnull=True,
        **{key + "product_id": F("batch__product_id")},
    )
