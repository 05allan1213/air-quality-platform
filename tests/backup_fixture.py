"""Synthetic national fixture used by the isolated backup/restore test."""

import secrets
from datetime import timedelta
from zoneinfo import ZoneInfo

from s06_guard import require

ZONE = ZoneInfo("Asia/Shanghai")
STANDARD = "HJ633-2026"
REFERENCE_VERSION = "r0810-l-f-v1"
LIMITS = dict(min_interval_seconds=0, period_seconds=60, max_requests=4, max_concurrent=1)


def seed(first, second):
    from collection.registration import install
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Permission
    from django.db.models import Q
    from observations.models import CityIdentifier, Product

    credentials = [
        (f"r0810-l-{role}", secrets.token_urlsafe(24)) for role in ("operator", "reader")
    ]
    users = get_user_model().objects
    operator = users.create_user(credentials[0][0], password=credentials[0][1])
    users.create_user(credentials[1][0], password=credentials[1][1])
    permissions = {"manage_collection", "run_collection", "review_observation"}
    operator.user_permissions.set(
        Permission.objects.filter(
            Q(content_type__app_label="observations", codename__in=permissions)
            | Q(content_type__app_label="accounts", codename="diagnose_operations")
        )
    )
    require(
        not operator.is_superuser
        and operator.get_all_permissions()
        == {f"observations.{name}" for name in permissions} | {"accounts.diagnose_operations"},
        "operator_permissions",
    )
    product_code = "city-list-hour"
    manifest = {
        "namespace": "cnemc.fixture",
        "collection_limits": LIMITS,
        "products": [
            {
                "code": product_code,
                "evidence": "Authored F packet definitions",
                "attribution": "08.10 authored F",
                "source_reference": {
                    "dataset": "Loopback A01 fixture",
                    "version": REFERENCE_VERSION,
                },
            }
        ],
        "jobs": [
            {
                "product": product_code,
                "executor": operator.pk,
                "selection": {"mode": "all"},
                "standard": {
                    "series": STANDARD,
                    "basis": "source_stated",
                    "evidence": "Authored F package definition",
                    "from": first.astimezone(ZONE).date().isoformat(),
                    "until": (second.astimezone(ZONE).date() + timedelta(days=1)).isoformat(),
                },
            }
        ],
    }
    ids = install(operator.pk, manifest)
    product = Product.objects.get(pk=ids["products"][product_code])
    require(product.source_reference.version == REFERENCE_VERSION, "product_reference")
    require(not CityIdentifier.objects.filter(source=product.source).exists(), "not_empty_catalog")
    return product, ids["jobs"][0], credentials
