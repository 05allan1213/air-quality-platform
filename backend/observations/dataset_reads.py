"""Products whose normal reads use the observed dataset, not legacy grant rows."""

from .authored_fixture import is_authored_fixture
from .cnemc_sources import endpoint_for
from .shenzhen_daily import is_shenzhen_daily
from .uci_source import is_uci_product


def national_catalog(product):
    """The public A01 product identity is not evidence that any batch can be read."""
    return product.national_publication and not product.synthetic


def uses_batch_source(product):
    from collection.admission import is_fixture_product

    return (
        product.national_publication
        or endpoint_for(product) is not None
        or is_shenzhen_daily(product)
        or is_uci_product(product)
        or is_authored_fixture(product)
        or is_fixture_product(product)
    )


def directory_rows(product, queryset, *, station=False):
    """Select only identities supported by a known edition of this dataset."""
    from collection.admission import is_fixture_product
    from django.db.models import Q

    from .cnemc_sources import directory_sources
    from .shenzhen_daily import shenzhen_references
    from .uci_source import uci_references

    if is_authored_fixture(product):
        # S02/S05 authored fixtures predate recorded directory editions.
        return queryset.filter(
            Q(source_reference_id=product.source_reference_id) | Q(source_reference=None)
        )
    if is_fixture_product(product):
        return queryset.filter(source_reference=None)
    if is_uci_product(product):
        editions = uci_references(product.source)
    elif is_shenzhen_daily(product):
        editions = shenzhen_references(product.source)
    elif product.national_publication or endpoint_for(product) is not None:
        # A later connector configuration does not reattribute an existing identity.
        # Select the actual directory edition, not the current product pointer.
        editions = directory_sources(product, station=station)
    else:
        return queryset.none()
    return queryset.filter(source_reference_id__in=editions.values("pk"))


def collection_runs(product):
    from collection.admission import fixture_runs, is_fixture_product

    from .cnemc_sources import publication_runs

    return fixture_runs(product) if is_fixture_product(product) else publication_runs(product)


def receipt_credit(product, receipt):
    from collection.admission import is_fixture_product

    from .policy import Denied

    if receipt is not None:
        if receipt.batch.source_reference_id:
            return receipt.batch.source_reference.credit
        if is_fixture_product(product) and receipt.collection_item_id:
            return "S03 · project-authored loopback fixture"
    raise Denied("unattributed_observation")
