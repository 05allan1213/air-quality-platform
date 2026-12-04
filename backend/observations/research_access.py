"""Resolve supported datasets and identities before exposing versions or rows."""

from datetime import timedelta
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.db.models import DateTimeField, Func

from .dataset_reads import is_authored_fixture, uses_batch_source
from .models import Product, SiteEpoch, Source, Station
from .policy import Denied
from .selection import TICK, ReadContext
from .uci_source import is_uci_product


class ResearchContext(ReadContext):
    """Share S04's identifier intersection and lock the selected dependencies."""

    def __init__(self, user_id, spec, now=None, *, locked=False, nowait=False):
        from django.db import connection

        if not connection.in_atomic_block:
            raise RuntimeError("Research reads require an atomic transaction")
        product_qs = Product.objects.filter(
            pk=spec.product_id, synthetic=spec.synthetic, source__namespace=spec.source
        )
        if not locked:
            sources = list(
                Source.objects.select_for_update(nowait=nowait)
                .filter(pk__in=product_qs.values("source_id"))
                .order_by("pk")
            )
            product_qs = product_qs.select_for_update(of=("self",), nowait=nowait)
        product = product_qs.select_related("source", "source_reference").first()
        if product is None or (not locked and (not sources or product.source_id != sources[0].pk)):
            raise Denied()
        self.products = {product.pk: product}
        self.user_id = user_id
        self._identities = {}
        self._used_national_sample = False
        self.epochs = {}
        if product.level == "station":
            epochs = SiteEpoch.objects.filter(
                pk__in=spec.ids,
                station__source_id=product.source_id,
                city__source_id=product.source_id,
            )
            if not locked:
                list(
                    Station.objects.select_for_update(nowait=nowait)
                    .filter(pk__in=epochs.values("station_id"))
                    .order_by("pk")
                )
            self.epochs = {e.pk: e for e in epochs.select_related("city", "station")}
        checked_at = (
            get_user_model()
            .objects.filter(pk=user_id, is_active=True)
            .annotate(checked_at=Func(function="clock_timestamp", output_field=DateTimeField()))
            .values_list("checked_at", flat=True)
            .first()
        )
        if checked_at is None:
            raise Denied("permission_denied")
        self.now = now or checked_at


class Access:
    def __init__(self, ctx, spec, purpose, _fields):
        self.ctx, self.spec = ctx, spec
        self.product = p = ctx.products[spec.product_id]
        if not uses_batch_source(p):
            raise Denied()
        # A local read does not imply a redistributable attachment.
        self.can_export = is_uci_product(p) or is_authored_fixture(p)
        if purpose not in {"analysis", "details"} and not (
            self.can_export and purpose in {"export", "export_aggregate"}
        ):
            raise Denied()
        self.identities = ctx.identities(p, spec.ids)
        if set(spec.ids) != {i[0] for i in self.identities} or (p.level == "city") != (
            spec.entity_key == "cities"
        ):
            raise Denied()
        zone = ZoneInfo(p.source_timezone)
        self.first = spec.start.astimezone(zone).date()
        self.last = (spec.end - TICK).astimezone(zone).date() + timedelta(days=1)

    def after(self):
        self.ctx.finish()

    def recheck(self, _now):
        self.ctx.recheck_sample()
