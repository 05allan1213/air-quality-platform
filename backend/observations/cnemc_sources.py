"""Connector-owned material for city and station publications, separate from A01."""

import json
from datetime import UTC, date, datetime, timedelta
from functools import cache
from pathlib import Path

from django.db.models import F, Q

from .models import SourceReference

# No profile exists for A10. Enabling another endpoint requires its own material.
PROFILES = {
    "city-live-hour": ("A03", "C"),
    "station-city-hour": ("A04", "S"),
    "city-trend-hour": ("A05", "T"),
    "station-national-hour": ("A07", "S"),
}


# One dated source-specific study. The operator cannot extend it in a manifest.
BEIJING_VERSION = "beijing-local-20261204"
BEIJING_DATASETS = {
    "CNEMC Beijing city hourly observations",
    "CNEMC Beijing station hourly observations",
}
BEIJING_TIMES = (datetime(2026, 12, 4, 12, tzinfo=UTC), datetime(2026, 12, 4, 13, tzinfo=UTC))
BEIJING_DEADLINE = datetime(2026, 12, 4, 15, 30, tzinfo=UTC)
BEIJING_IDENTIFIED_AT = datetime(2026, 12, 4, 6, 15, tzinfo=UTC)
BEIJING_CODE = "110000"
BEIJING_NAME = "北京市"


def beijing_sample(ref):
    return ref is not None and ref.version == BEIJING_VERSION and ref.dataset in BEIJING_DATASETS


def material_rows(source_id, material):
    rows = SourceReference.objects.filter(source_id=source_id, **material)
    if material["version"] == BEIJING_VERSION and material["dataset"] in BEIJING_DATASETS:
        from .national_source import supervised_sample_rows

        return supervised_sample_rows(rows, BEIJING_DEADLINE)
    return rows


def endpoint_for(product):
    profile = PROFILES.get(product.code)
    if (
        profile
        and product.shape == profile[1]
        and product.level == ("station" if profile[1] == "S" else "city")
        and product.family == ("F" if product.synthetic else profile[1])
        and product.contract_version == "cnemc.hour.v1"
        and product.source_timezone == "Asia/Shanghai"
        and product.source.namespace == ("cnemc.fixture" if product.synthetic else "cnemc")
    ):
        return profile[0]
    return None


@cache
def _material():
    path = Path(__file__).with_name("data") / "cnemc_sources.json"
    return json.loads(path.read_bytes())


def source_material(product, endpoint):
    if endpoint != endpoint_for(product) or endpoint is None:
        return ()
    return tuple(
        dict(row, checked_on=date.fromisoformat(row["checked_on"]))
        for row in _material().get(product.source.namespace, {}).get(endpoint, ())
    )


def reference_matches(product, endpoint, reference):
    return (
        reference is not None
        and reference.source_id == product.source_id
        and any(
            all(getattr(reference, k) == v for k, v in material.items())
            and (
                not beijing_sample(reference)
                or material_rows(product.source_id, material).filter(pk=reference.pk).exists()
            )
            for material in source_material(product, endpoint)
        )
    )


def directory_sources(product, *, station):
    """An identified city or station may be shared by these concrete CNEMC publications."""
    from .national_source import publication_sources

    refs = SourceReference.objects.none() if station else publication_sources(product.source)
    editions = _material().get(product.source.namespace, {})
    for endpoint in ("A04", "A07") if station else ("A01", "A03", "A04", "A05", "A07"):
        for row in editions.get(endpoint, ()):
            refs |= material_rows(product.source_id, row)
    return refs


def publication_runs(product):
    """Evidence for city/station data is bound to the run, not the current product pointer."""
    from collection.models import Run

    if product.national_publication:
        from .national_source import publication_runs as national_runs

        return national_runs(product)
    endpoint = endpoint_for(product)
    refs = SourceReference.objects.none()
    for material in source_material(product, endpoint):
        refs |= material_rows(product.source_id, material)
    runs = (
        Run.objects.filter(
            endpoint=endpoint,
            validation_grant_id=None,
            job__product=product,
            window__product=product,
            window__disposed=False,
            source_reference_id__in=refs.values("pk"),
        )
        .exclude(request_state="disposed")
        .filter(
            Q(batch__isnull=True)
            | Q(
                batch__product=product,
                batch__redacted=False,
                batch__source_reference_id=F("source_reference_id"),
            )
        )
    )
    if product.source.namespace == "cnemc":
        runs = runs.filter(
            ~Q(source_reference__version=BEIJING_VERSION)
            | Q(
                reason="scheduled",
                scheduled_for__isnull=False,
                job__city__name=BEIJING_NAME,
                job__city__geography=BEIJING_CODE,
                window__target_start__in=BEIJING_TIMES,
                window__target_end=F("window__target_start") + timedelta(hours=1),
            )
        )
    return runs
