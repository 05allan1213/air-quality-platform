"""Read current, attributable observations inside their reporting identity intervals.

An interval is specific to an entity, a time-qualified source code and an indicator.
Its existence is independent of whether a value was ever published in that interval.
"""

import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db import connection
from django.db.models import Exists, OuterRef
from django.db.models.expressions import RawSQL

from .cnemc_sources import city_report
from .dataset_reads import collection_runs, directory_rows, uses_batch_source
from .models import CityIdentifier, Product, SiteEpoch, StationIdentifier
from .normalization import WINDOWS
from .policy import Denied, actor, clock, share_row_ids
from .revisions import tables

TICK = timedelta(microseconds=1)


@dataclass(frozen=True, slots=True)
class Segment:
    entity_id: int
    code: str
    geography: str
    indicator: str
    start: datetime
    end: datetime
    day_start: date
    day_end: date


class Visibility:
    def __init__(self, product, segments):
        self.product = product
        self.segments = segments

    @property
    def permitted(self):
        return bool(self.segments)

    def revisions(self, quality="valid"):
        obs, rev, entity, _, fk = tables(self.product.level)
        query = rev.objects.select_related("key").filter(
            is_current=True, candidate=False, key__product=self.product, key__retired=False
        )
        if not self.segments or not uses_batch_source(self.product):
            return query.none()
        from .projection import mapping_receipts, publication_receipts
        from .quality_events import supports_mapping

        # Correlate each lineage check to the selected revision. A receipt-wide OR
        # over two unbounded subqueries can hash every contribution in the product.
        revision = {fk: OuterRef("pk")}
        supported = Exists(publication_receipts(self.product).filter(**revision))
        if supports_mapping(self.product):
            supported |= Exists(mapping_receipts(self.product).filter(**revision))
        query = query.filter(supported)
        # Identifiers below come only from the two model schemas.
        allowed = json.dumps(
            [
                [
                    s.entity_id,
                    s.code,
                    s.indicator,
                    s.start.isoformat(),
                    s.end.isoformat(),
                    s.day_start.isoformat(),
                    s.day_end.isoformat(),
                ]
                for s in self.segments
            ]
        )
        key_sql = f"""SELECT k.id FROM {obs._meta.db_table} k
            JOIN jsonb_array_elements(%s::jsonb) AS s(v)
              ON k.{entity}_id = (s.v->>0)::bigint AND k.object_code = s.v->>1
             AND k.indicator = s.v->>2 AND k.observed_at_utc >= (s.v->>3)::timestamptz
             AND k.observed_at_utc < (s.v->>4)::timestamptz
             AND k.source_local_date >= (s.v->>5)::date AND k.source_local_date < (s.v->>6)::date
            WHERE k.product_id = %s"""
        if self.product.national_publication:
            # Do not rescan the nationwide identity array for every candidate revision.
            key_sql = f"WITH scoped_keys AS MATERIALIZED ({key_sql}) SELECT id FROM scoped_keys"
        query = query.filter(key_id__in=RawSQL(key_sql, (allowed, self.product.pk)))
        if quality == "all":
            return query
        if quality == "disputed":
            return query.filter(key__disputed=True)
        query = query.filter(key__disputed=False, quality=quality)
        return query.filter(value__isnull=False) if quality == "valid" else query


def midnight(day, zone):
    if day == date.min:
        return datetime.min.replace(tzinfo=UTC)
    return datetime.combine(day, time.min, zone).astimezone(UTC)


class ReadContext:
    def __init__(self, user_id, product_ids, synthetic, *, shared_lock=False):
        if not connection.in_atomic_block:
            raise RuntimeError("an observation read requires a transaction")
        ids = set(product_ids)
        products = Product.objects.filter(pk__in=ids, synthetic=synthetic)
        if shared_lock:
            locked = share_row_ids(products)
            products = products.filter(pk__in=locked)
        else:
            products = products.select_for_update(of=("self",))
        self.products = {
            p.pk: p for p in products.select_related("source", "source_reference").order_by("pk")
        }
        if ids != self.products.keys():
            raise Denied()
        self.user_id = user_id
        actor(user_id)
        self.now = clock()
        self.projection_at = self.now
        self._identities = {}
        self._sample_deadlines = set()

    def finish(self):
        actor(self.user_id)
        self.recheck_sample()

    def recheck_sample(self):
        from .national_source import check_sample_access

        for deadline in self._sample_deadlines:
            check_sample_access(deadline)

    def _identity_rows(self, product, queryset, *fields):
        if product.source.namespace != "cnemc":
            yield from queryset.values_list(*fields)
            return
        from .cnemc_sources import BEIJING_DATASETS, BEIJING_DEADLINE, BEIJING_VERSION
        from .national_source import SAMPLE_DATASET, SAMPLE_DEADLINE, SAMPLE_VERSION

        for *values, dataset, version in queryset.values_list(
            *fields, "source_reference__dataset", "source_reference__version"
        ):
            if (dataset, version) == (SAMPLE_DATASET, SAMPLE_VERSION):
                self._sample_deadlines.add(SAMPLE_DEADLINE)
            elif version == BEIJING_VERSION and dataset in BEIJING_DATASETS:
                self._sample_deadlines.add(BEIJING_DEADLINE)
            yield values

    def identities(self, product, ids):
        cache_key = (
            product.pk,
            tuple(sorted(set(ids))) if ids is not None else None,
        )
        if cache_key in self._identities:
            return self._identities[cache_key]
        # A legacy edition with no publication provenance is not a public directory.
        # The historical Beijing exception is handled only by the exact reader.
        if not uses_batch_source(product):
            return []
        if (
            product.source.namespace == "cnemc"
            and not product.national_publication
            and product.source_reference_id is None
            and not collection_runs(product).filter(batch__isnull=False).exists()
        ):
            return []
        if product.level == "city":
            codes = CityIdentifier.objects.filter(
                source_id=product.source_id, city__source_id=product.source_id, kind="code"
            )
            codes = directory_rows(product, codes)
            if ids is not None:
                codes = codes.filter(city_id__in=ids)
            fields = ("city_id", "code", "city__geography", "active_period")
            rows = [
                (entity, code, geo, period.lower, period.upper)
                for entity, code, geo, period in self._identity_rows(product, codes, *fields)
            ]
            if city_report(product):
                from collection.report_cities import report_items

                daily = report_items(product)
                if ids is not None:
                    daily = daily.filter(report_city_id__in=ids)
                zone = ZoneInfo(product.source_timezone)
                for city, code, geo, day in daily.values_list(
                    "report_city_id", "object_code", "report_city__geography", "local_report_date"
                ).distinct():
                    start = datetime.combine(day, time.min, zone)
                    rows.append((city, code, geo, start, start + timedelta(days=1)))
        else:
            epochs = SiteEpoch.objects.filter(
                city__source_id=product.source_id, station__source_id=product.source_id
            )
            epochs = directory_rows(product, epochs, station=True)
            if ids is not None:
                epochs = epochs.filter(pk__in=ids)
            by_station = defaultdict(list)
            for epoch, station, geo, period in self._identity_rows(
                product, epochs, "pk", "station_id", "city__geography", "active_period"
            ):
                by_station[station].append((epoch, geo, period))
            codes = StationIdentifier.objects.filter(
                source_id=product.source_id, station_id__in=by_station, kind="code"
            )
            codes = directory_rows(product, codes, station=True)
            rows = []
            for station, code, period in self._identity_rows(
                product, codes, "station_id", "code", "active_period"
            ):
                for entity, geo, epoch in by_station[station]:
                    lower = max(period.lower, epoch.lower)
                    upper = min((v for v in (period.upper, epoch.upper) if v), default=None)
                    if upper is None or lower < upper:
                        rows.append((entity, code, geo, lower, upper))
        self._identities[cache_key] = rows
        return rows

    def scope(
        self,
        product,
        indicators,
        ids=None,
        *,
        start=None,
        end=None,
        window="hourly_label_unspecified",
        fields=(),
        purpose="display",
        audience=None,
        summary=False,
    ):
        if not uses_batch_source(product):
            return Visibility(product, [])
        if purpose not in {"display", "analyze"}:
            raise Denied()
        zone = ZoneInfo(product.source_timezone)
        latest = end or midnight(date.max, zone)
        segments = []
        hours, position = WINDOWS[window]
        width = timedelta(hours=hours)
        for entity, code, geo, low, high in self.identities(product, ids):
            # Full known windows must fit the same identifier and site epoch, including a right endpoint.
            low += width if position == "right" else timedelta(0)
            if high and position in ("left", "right"):
                high += TICK - (width if position == "left" else timedelta(0))
            lo, hi = max(low, start or low), min(high or latest, latest)
            if lo < hi:
                segments.extend(
                    Segment(entity, code, geo, ind, lo, hi, date.min, date.max)
                    for ind in indicators
                )
        return Visibility(product, segments)

    @staticmethod
    def latest(revisions, product):
        _, model, entity, _, _ = tables(product.level)
        series = [
            f"key__{entity}_id",
            "key__indicator",
            "key__report_kind",
            "key__window_definition",
            "unit",
            "key__standard_series",
        ]
        winners = (
            revisions.order_by(*series, "-key__observed_at_utc", "-key_id")
            .distinct(*series)
            .values("pk")
        )
        return model.objects.select_related("key").filter(pk__in=winners)

    def project(self, product, revisions):
        from .projection import public_rows

        return public_rows(self, product, list(revisions))
