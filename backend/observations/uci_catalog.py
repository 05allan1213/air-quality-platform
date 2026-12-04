from django.db import transaction
from psycopg.types.range import Range

from . import import_uci as uci
from .models import (
    City,
    CityIdentifier,
    Product,
    SiteEpoch,
    Source,
    SourceReference,
    Station,
    StationIdentifier,
)
from .policy import Denied, actor
from .uci_source import (
    CERTAINTY,
    DOI,
    PUBLISHER,
    SOURCE_MATERIAL,
    SOURCE_VERSION,
    TZ,
    is_uci_product,
    uci_references,
)
from .uci_source import DATASET as DATASET_KEY

NAMESPACE = uci.SOURCE
DATASET = DOI
LICENSE = uci.LICENSE_URL
ATTRIBUTION = uci.ATTRIBUTION
STATIONS = uci.SELECTED_STATIONS
WINDOWS = tuple((start.date(), end.date()) for start, end in uci.SELECTED_WINDOWS)


def bind_reference(row, ref):
    if row.source_reference_id is None:
        row.source_reference = ref
        row.save(update_fields=["source_reference"])
    elif row.source_reference_id != ref.pk:
        raise Denied("catalog_conflict")


def identity(query, ref, **expected):
    records = list(query[:2])
    if not records:
        return query.create(source_reference=ref, **expected)
    row = records[0]
    if len(records) != 1 or any(getattr(row, field) != value for field, value in expected.items()):
        raise Denied("catalog_conflict")
    bind_reference(row, ref)
    return row


@transaction.atomic
def register_uci(actor_id):
    if not actor(actor_id).has_perm("accounts.manage_catalog"):
        raise Denied("permission_denied")
    source, _ = Source.objects.get_or_create(namespace=NAMESPACE, defaults={"publisher": PUBLISHER})
    source = Source.objects.select_for_update().get(pk=source.pk)
    ref, _ = SourceReference.objects.get_or_create(
        source=source, dataset=DATASET_KEY, version=SOURCE_VERSION, defaults=SOURCE_MATERIAL
    )
    if not uci_references(source).filter(pk=ref.pk).exists():
        raise Denied("source_reference_conflict")
    product, _ = Product.objects.get_or_create(
        source=source,
        code=uci.PRODUCT,
        defaults=dict(
            family="H",
            shape="H",
            level="station",
            source_timezone=uci.NORMALIZATION.source_timezone,
            evidence=DOI,
            attribution=uci.ATTRIBUTION,
        ),
    )
    product = Product.objects.select_for_update().get(pk=product.pk)
    product.source = source
    if not is_uci_product(product):
        raise Denied("product_mismatch")
    bind_reference(product, ref)
    cities = list(City.objects.filter(source=source, name="Beijing")[:2])
    if len(cities) > 1 or (cities and cities[0].geography != "beijing"):
        raise Denied("catalog_conflict")
    city = (
        cities[0]
        if cities
        else City.objects.create(source=source, name="Beijing", geography="beijing")
    )
    period = Range(uci.START.replace(tzinfo=TZ), uci.END.replace(tzinfo=TZ), "[)")
    identity(
        CityIdentifier.objects.filter(source=source, kind="code", code="Beijing"),
        ref,
        source=source,
        code="Beijing",
        kind="code",
        city=city,
        active_period=period,
        evidence=DOI,
    )
    for code in STATIONS:
        stations = list(Station.objects.filter(source=source, name=code)[:2])
        if len(stations) > 1:
            raise Denied("catalog_conflict")
        station = stations[0] if stations else Station.objects.create(source=source, name=code)
        identity(
            StationIdentifier.objects.filter(source=source, kind="code", code=code),
            ref,
            source=source,
            station=station,
            code=code,
            kind="code",
            active_period=period,
            evidence=DOI,
        )
        identity(
            SiteEpoch.objects.filter(station=station),
            ref,
            station=station,
            city=city,
            name=code,
            active_period=period,
            location_evidence=DOI,
            certainty=CERTAINTY,
            longitude=None,
            latitude=None,
            crs="",
        )
    return product
