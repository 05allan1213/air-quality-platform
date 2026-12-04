"""Evidence for the official UCI 501 archive and its fixed historical projection."""

from datetime import date
from zoneinfo import ZoneInfo

from django.db.models import F, Q

from . import import_uci as uci
from .models import SourceReference
from .normalization import CONCENTRATIONS

PUBLISHER = "UCI Machine Learning Repository"
DOI = "https://doi.org/10.24432/C5RK5G"
DATASET = "uci501"
SOURCE_VERSION = f"sha256:{uci.SHA256}"
TZ = ZoneInfo(uci.NORMALIZATION.source_timezone)
CERTAINTY = "dataset_reporting_identity_only"
SOURCE_MATERIAL = {
    "source_url": uci.UCI_URL,
    "checked_on": date(2026, 12, 4),
    "credit": uci.ATTRIBUTION,
    "use_basis": uci.LICENSE_URL,
    "scope": (
        "UCI dataset 501 official archive. The local profile selects Aotizhongxin and Changping, "
        "six concentration indicators, and two full 48-hour reporting windows. "
        "Asia/Shanghai is assumed; hourly label positions are unspecified. "
        "Station names identify reporting sites in this dataset only."
    ),
    "restrictions": (
        "CC BY 4.0: retain source credit and license reference and indicate changes. "
        "Do not assert independently verified station locations or official AQI grades."
    ),
}


def is_uci_product(product):
    return (
        (product.source.namespace, product.source.publisher, product.code)
        == (uci.SOURCE, PUBLISHER, uci.PRODUCT)
        and (product.family, product.shape, product.level, product.synthetic)
        == ("H", "H", "station", False)
        and product.source_timezone == TZ.key
        and product.evidence == DOI
    )


def uci_references(source):
    return SourceReference.objects.filter(
        source=source, dataset=DATASET, version=SOURCE_VERSION, **SOURCE_MATERIAL
    )


def is_uci_stage(product, stage):
    return (
        stage is not None
        and is_uci_product(product)
        and stage.product_id == product.pk
        and stage.source_reference_id is not None
        and uci_references(product.source).filter(pk=stage.source_reference_id).exists()
    )


def is_uci_import_batch(product, batch):
    return (
        batch is not None
        and is_uci_product(product)
        and batch.product_id == product.pk
        and (batch.profile, batch.identity) == (uci.PROFILE, uci.SHA256)
        and not batch.redacted
        and batch.source_reference_id is not None
        and uci_references(product.source).filter(pk=batch.source_reference_id).exists()
    )


def uci_receipt_lineage(product):
    key = "station_revision__key__"
    refs = uci_references(product.source).values("pk")
    windows = Q()
    for lower, upper in uci.SELECTED_WINDOWS:
        windows |= Q(
            **{
                key + "observed_at_utc__gte": lower.replace(tzinfo=TZ),
                key + "observed_at_utc__lt": upper.replace(tzinfo=TZ),
                key + "source_local_date__gte": lower.date(),
                key + "source_local_date__lt": upper.date(),
            }
        )
    return windows & Q(
        batch__redacted=False,
        batch__profile=uci.PROFILE,
        batch__identity=uci.SHA256,
        batch__source_reference_id__in=refs,
        batch__collection_run__isnull=True,
        collection_item__isnull=True,
        locator__isnull=True,
        source_token__isnull=True,
        station_revision__raw_value__isnull=True,
        station_revision__raw_unit__isnull=True,
        **{
            key + "product_id": product.pk,
            key + "site_epoch__station__source_id": product.source_id,
            key + "site_epoch__city__source_id": product.source_id,
            key + "site_epoch__source_reference_id__in": refs,
            key + "site_epoch__name": F(key + "object_code"),
            key + "site_epoch__certainty": CERTAINTY,
            key + "site_epoch__location_evidence": DOI,
            key + "object_code__in": uci.SELECTED_STATIONS,
            key + "indicator__in": CONCENTRATIONS,
            key + "report_kind": "hourly",
            key + "window_definition": uci.NORMALIZATION.window_definition,
            key + "standard_series": "not_applicable",
        },
    )
