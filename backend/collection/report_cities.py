"""A daily publication identifies the city for that report day, independently of hourly codes."""

import re
from collections import defaultdict
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db.models import F, Q
from observations.cnemc_sources import endpoint_for, publication_runs
from observations.models import City, CityIdentifier
from observations.policy import Denied
from psycopg.types.range import Range

from .models import RunItem


def report_items(product):
    endpoint = endpoint_for(product)
    if endpoint not in {"A02", "A06"}:
        return RunItem.objects.none()
    items = RunItem.objects.filter(
        run__in=publication_runs(product),
        window__product=product,
        window_id=F("run__window_id"),
        report_city__source_id=product.source_id,
        run__endpoint=endpoint,
        run__request_state="responded",
        observed_at=None,
        local_report_date__isnull=False,
    )
    if endpoint == "A06":
        return items.filter(report_city_id=F("run__job__city_id"))
    return items.filter(run__job__city_id=None, window__scope_key="national")


def report_day_items(product, start, end):
    zone = ZoneInfo(product.source_timezone)
    day = start.astimezone(zone).date()
    midnight = datetime.combine(day, time.min, zone)
    if (start, end) != (midnight, midnight + timedelta(days=1)):
        return RunItem.objects.none()
    return report_items(product).filter(local_report_date=day)


def rolling_city(run, row):
    city = run.job.city
    code = row.object_code
    if city is None or city.name != row.area or city.source_id != run.job.product.source_id:
        raise Denied("city_mismatch")
    identifiers = CityIdentifier.objects.filter(source_id=city.source_id, kind="code")
    if not identifiers.filter(
        city=city, code=code, active_period__contains=run.reserved_at
    ).exists():
        raise Denied("city_identity_conflict")
    period = Range(row.time.window_start, row.time.window_end, "[)")
    if (
        identifiers.filter(Q(code=code) | Q(city=city), active_period__overlap=period)
        .exclude(city=city, code=code)
        .exists()
    ):
        raise Denied("city_identity_conflict")
    return city, city.geography


def bind_report_cities(run, rows):
    """Match code and name together. A daily association never creates an hourly epoch."""
    product = run.job.product
    labels = defaultdict(set)
    codes_for_name = defaultdict(set)
    for row in rows:
        labels[row.object_code].add(row.area)
        codes_for_name[row.area].add(row.object_code)
    known = defaultdict(set)
    overlaps = defaultdict(set)
    day = Range(run.window.target_start, run.window.target_end, "[)")
    general = CityIdentifier.objects.filter(
        source_id=product.source_id, city__source_id=product.source_id, kind="code", code__in=labels
    )
    for code, city_id, name, period in general.values_list(
        "code", "city_id", "city__name", "active_period"
    ):
        known[(code, name)].add(city_id)
        if period.lower < day.upper and (period.upper is None or day.lower < period.upper):
            overlaps[code].add((city_id, name))
    previous = report_items(product).filter(object_code__in=labels)
    for code, city_id, name in previous.values_list(
        "object_code", "report_city_id", "report_city__name"
    ).distinct():
        known[(code, name)].add(city_id)
    for code, city_id, name in previous.filter(window=run.window).values_list(
        "object_code", "report_city_id", "report_city__name"
    ):
        overlaps[code].add((city_id, name))

    # A previous interrupted manifest may already have allocated its City. Only this
    # packet's matched code/name pair supplies evidence for the date.
    allocated = defaultdict(set)
    for code, city_id, name in City.objects.filter(
        source_id=product.source_id, geography__in=labels
    ).values_list("geography", "pk", "name"):
        allocated[(code, name)].add(city_id)
    selected, conflicts = {}, {}
    for code, names in labels.items():
        if not re.fullmatch(r"[0-9]{6}", code) or code == "000000":
            conflicts[code] = "invalid_city_code"
            continue
        name = next(iter(names))
        candidates = known[(code, name)] or allocated[(code, name)]
        if (
            len(names) != 1
            or len(codes_for_name[name]) != 1
            or len(candidates) > 1
            or any(n != name or i not in candidates for i, n in overlaps[code])
        ):
            conflicts[code] = "city_identity_conflict"
            continue
        selected[code] = (
            next(iter(candidates))
            if candidates
            else City.objects.create(source_id=product.source_id, geography=code, name=name).pk
        )
    return selected, conflicts
