"""Controlled registration of the Shenzhen daily product and its source directory."""

import re
from datetime import date, datetime, time

from collection.registration import check_catalog, identifier
from django.db import transaction
from psycopg.types.range import Range

from .models import City, CityIdentifier, Product, Source
from .policy import (
    OPERATIONS,
    REQUIRED,
    Denied,
    actor,
    clock,
    locked_catalog_product,
    register_grant,
)
from .shenzhen_daily import (
    ATTRIBUTION,
    CATALOGUE,
    CITY,
    CITY_NAME,
    GEOGRAPHY,
    METADATA,
    PRODUCT,
    PUBLISHER,
    SOURCE,
    TERMS,
    ZONE,
    product_id,
    require_daily_product,
)

USES = {
    "acquire_file": ("acquire_file", "AQI", {"normalized"}),
    "process_local": ("process_local", "AQI", {"normalized"}),
    "retain_normalized": ("retain_normalized", "AQI", REQUIRED | METADATA),
    "retain_catalog": ("retain_normalized", "*", {"catalog"}),
    "display": ("display", "AQI", REQUIRED | METADATA),
}


def check_dates(date_from, date_until):
    if type(date_from) is not date or type(date_until) is not date or date_from >= date_until:
        raise Denied("invalid_declared_dates")


@transaction.atomic
def register_product(actor_id):
    actor(actor_id, "manage_grants")
    source, _ = Source.objects.get_or_create(namespace=SOURCE, defaults={"publisher": PUBLISHER})
    source = Source.objects.select_for_update().get(pk=source.pk)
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
    require_daily_product(product)
    return product


@transaction.atomic
def confirm_use(actor_id, use, date_from, date_until, valid_until, basis):
    actor(actor_id, "manage_grants")
    check_dates(date_from, date_until)
    if (
        use not in USES
        or not isinstance(basis, str)
        or not re.fullmatch(r"[A-Za-z0-9._/-]{1,80}", basis)
    ):
        raise Denied("invalid_confirmation")
    product, _ = locked_catalog_product(product_id())
    require_daily_product(product)
    now = clock()
    if (
        not isinstance(valid_until, datetime)
        or valid_until.utcoffset() is None
        or valid_until <= now
    ):
        raise Denied("invalid_confirmation_expiry")
    operation, indicator, fields = USES[use]
    scope = dict(
        terms_version=basis,
        operation=operation,
        audience=OPERATIONS[operation],
        geography=GEOGRAPHY,
        object_code=CITY,
        indicator=indicator,
        data_from=date_from,
        data_until=date_until,
    )
    terms = dict(
        fields=sorted(fields),
        terms=f"{TERMS} | fourth item (I) 1/3/6, (II) 2/5/6 | reviewed basis: {basis}",
        attribution=product.attribution,
        valid_until=valid_until,
        expiry_mode="recoverable" if operation == "retain_normalized" else "hard",
        effect="allow",
        restrictions={},
    )
    # The catalog/product lock serializes retries. Preserve the first confirmation time.
    existing = list(product.usegrant_set.filter(**scope)[:2])
    if existing:
        previous = existing[0]
        if (
            len(existing) != 1
            or previous.revoked_at is not None
            or any(getattr(previous, key) != value for key, value in terms.items())
        ):
            raise Denied("registration_conflict")
        return previous
    return register_grant(actor_id, product.pk, **scope, **terms, valid_from=now)


@transaction.atomic
def register_city(actor_id, date_from, date_until):
    user = actor(actor_id)
    if not user.has_perm("accounts.manage_catalog"):
        raise Denied("permission_denied")
    check_dates(date_from, date_until)
    product, _ = locked_catalog_product(product_id())
    require_daily_product(product)
    period = Range(
        datetime.combine(date_from, time.min, tzinfo=ZONE),
        datetime.combine(date_until, time.min, tzinfo=ZONE),
        "[)",
    )
    check_catalog(product, CITY, GEOGRAPHY, period)
    existing = identifier(product.source, CITY, period, CityIdentifier)
    if existing is not None:
        if (existing.city.name, existing.city.geography, existing.evidence) != (
            CITY_NAME,
            GEOGRAPHY,
            CATALOGUE,
        ):
            raise Denied("catalog_conflict")
        return existing.city
    prior_cities = list(
        City.objects.filter(
            source=product.source,
            cityidentifier__source=product.source,
            cityidentifier__kind="code",
            cityidentifier__code=CITY,
        ).distinct()[:2]
    )
    if (
        len(prior_cities) > 1
        or prior_cities
        and (prior_cities[0].name, prior_cities[0].geography) != (CITY_NAME, GEOGRAPHY)
    ):
        raise Denied("catalog_conflict")
    city = (
        prior_cities[0]
        if prior_cities
        else City.objects.create(source=product.source, name=CITY_NAME, geography=GEOGRAPHY)
    )
    CityIdentifier.objects.create(
        source=product.source, city=city, code=CITY, active_period=period, evidence=CATALOGUE
    )
    return city
