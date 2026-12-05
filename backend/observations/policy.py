"""Application identity, observation spans and transaction locks."""

from dataclasses import dataclass
from datetime import date

from django.contrib.auth import get_user_model
from django.core.exceptions import EmptyResultSet
from django.db import connection

from .models import Product, Source
from .shenzhen_daily import SOURCE as SHENZHEN_D_SOURCE


class Denied(ValueError):
    def __init__(self, code="use_denied"):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class Scope:
    geography: str
    object_code: str
    indicator: str
    start: date
    end: date

    def serialize(self):
        return {
            "geography": self.geography,
            "object_code": self.object_code,
            "indicator": self.indicator,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
        }

    @classmethod
    def from_issue(cls, fields):
        if not fields:
            return cls("*", "*", "*", date.min, date.max)
        return cls(
            fields["geography"],
            fields["object_code"],
            fields["indicator"],
            date.fromisoformat(fields["start"]),
            date.fromisoformat(fields["end"]),
        )


def clock():
    with connection.cursor() as cursor:
        cursor.execute("SELECT clock_timestamp()")
        return cursor.fetchone()[0]


def share_row_ids(queryset):
    """Lock a single model's rows for reading, including protection from non-key updates."""
    if not connection.in_atomic_block:
        raise RuntimeError("a shared row lock requires a transaction")
    query = queryset.order_by("pk").values_list("pk", flat=True)
    try:
        sql, params = query.query.sql_with_params()
    except EmptyResultSet:
        return []
    table = connection.ops.quote_name(queryset.model._meta.db_table)
    with connection.cursor() as cursor:
        cursor.execute(f"{sql} FOR SHARE OF {table}", params)
        return [row[0] for row in cursor.fetchall()]


def locked_product(product_id):
    try:
        return (
            Product.objects.select_for_update(of=("self",))
            .select_related("source")
            .get(pk=product_id)
        )
    except Product.DoesNotExist:
        raise Denied() from None


def locked_catalog_product(product_id):
    """Serialize directory changes across products of the same managed source."""
    source_id = (
        Product.objects.filter(
            pk=product_id, source__namespace__in=("cnemc", "cnemc.fixture", SHENZHEN_D_SOURCE)
        )
        .values_list("source_id", flat=True)
        .first()
    )
    if source_id is None:
        return locked_product(product_id), ()
    source = Source.objects.select_for_update().get(pk=source_id)
    siblings = list(Product.objects.select_for_update().filter(source=source).order_by("pk"))
    for product in siblings:
        product.source = source
        if product.pk == product_id:
            target = product
    return target, siblings


def actor(actor_id, permission=None):
    user = get_user_model().objects.filter(pk=actor_id, is_active=True).first()
    if user is None or (permission and not user.has_perm("observations." + permission)):
        raise Denied("permission_denied")
    return user
