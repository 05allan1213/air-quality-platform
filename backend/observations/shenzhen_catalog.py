"""Register the reviewed Shenzhen daily dataset and its city identity on import."""

from datetime import datetime, time

from psycopg.types.range import Range

from .models import City, CityIdentifier, Product, Source, SourceReference
from .policy import Denied
from .shenzhen_daily import (
    ATTRIBUTION,
    CATALOGUE,
    CITY,
    CITY_NAME,
    DATASET,
    DAY,
    GEOGRAPHY,
    PRODUCT,
    PUBLISHER,
    SOURCE,
    SOURCE_MATERIAL,
    SOURCE_VERSION,
    ZONE,
    is_shenzhen_daily,
    shenzhen_references,
)


def register_product():
    """Caller holds an import transaction. Acquire the Source before its Product."""
    source, _ = Source.objects.get_or_create(namespace=SOURCE, defaults={"publisher": PUBLISHER})
    source = Source.objects.select_for_update().get(pk=source.pk)
    if source.publisher != PUBLISHER:
        raise Denied("product_mismatch")
    ref, _ = SourceReference.objects.get_or_create(
        source=source, dataset=DATASET, version=SOURCE_VERSION, defaults=SOURCE_MATERIAL
    )
    if not shenzhen_references(source).filter(pk=ref.pk).exists():
        raise Denied("source_reference_conflict")
    product, _ = Product.objects.get_or_create(
        source=source,
        code=PRODUCT,
        defaults={
            "family": "D",
            "shape": "D",
            "level": "city",
            "source_timezone": ZONE.key,
            "evidence": CATALOGUE,
            "attribution": ATTRIBUTION,
        },
    )
    product = Product.objects.select_for_update().get(pk=product.pk)
    product.source = source
    if not is_shenzhen_daily(product):
        raise Denied("product_mismatch")
    if product.source_reference_id != ref.pk:
        product.source_reference = ref
        product.save(update_fields=["source_reference"])
    return product


def ensure_city(product, days):
    """Match one dataset city across validated days without relabelling legacy epochs."""
    identities = list(
        CityIdentifier.objects.filter(source=product.source, kind="code", code=CITY)
        .select_related("city")
        .order_by("pk")
    )
    if (
        any(
            (ident.city.source_id, ident.city.name, ident.city.geography, ident.evidence)
            != (product.source_id, CITY_NAME, GEOGRAPHY, CATALOGUE)
            for ident in identities
        )
        or len({ident.city_id for ident in identities}) > 1
    ):
        raise Denied("catalog_conflict")
    city = (
        identities[0].city
        if identities
        else City.objects.create(source=product.source, name=CITY_NAME, geography=GEOGRAPHY)
    )
    for day in days:
        start = datetime.combine(day, time.min, tzinfo=ZONE)
        end = datetime.combine(day + DAY, time.min, tzinfo=ZONE)
        if any(
            start in ident.active_period
            and (ident.active_period.upper is None or end <= ident.active_period.upper)
            for ident in identities
        ):
            continue
        if any(
            start < (ident.active_period.upper or end) and ident.active_period.lower < end
            for ident in identities
        ):
            raise Denied("catalog_conflict")
        # Only the newest verified interval can establish a current directory entry.
        upper = end if any(ident.active_period.lower > start for ident in identities) else None
        identities.append(
            CityIdentifier.objects.create(
                source=product.source,
                source_reference_id=product.source_reference_id,
                city=city,
                code=CITY,
                active_period=Range(start, upper, "[)"),
                evidence=CATALOGUE,
            )
        )
    return city
