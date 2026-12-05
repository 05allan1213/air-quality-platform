"""Catalogue identity, source boundaries and PG-serialized request budgets."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db.models import F, Q, TextField, Value
from django.db.models.functions import Concat
from observations.catalog import resolve
from observations.models import CityIdentifier, Source
from observations.normalization import INDICATORS
from observations.policy import Denied, Scope, actor, locked_product

from . import cnemc_jobs
from .models import Job, Run

HOUR = timedelta(hours=1)
PROFILES = {"f-exact-v1", "f-latest-v1"}


def validate_limits(limits):
    bounds = {
        "min_interval_seconds": (0, 86400),
        "max_concurrent": (1, 32),
        "period_seconds": (1, 86400),
        "max_requests": (1, 10000),
    }
    if (
        not isinstance(limits, dict)
        or set(limits) != set(bounds)
        or any(
            type(limits[k]) is not int or not lo <= limits[k] <= hi
            for k, (lo, hi) in bounds.items()
        )
    ):
        raise Denied("unconfirmed_limits")
    return limits


def lock_job(job_id):
    path = Job.objects.filter(pk=job_id).values_list("product__source_id", "product_id").first()
    if not path:
        raise Denied()
    source = Source.objects.select_for_update().get(pk=path[0])
    product = locked_product(path[1])
    product.source = source
    job = Job.objects.select_for_update(of=("self",)).select_related("city").get(pk=job_id)
    job.product = product
    return job


def is_fixture_product(p):
    return (
        p.source.namespace == "s03.fixture"
        and p.synthetic
        and p.family == "F"
        and p.shape in {"L", "C", "S", "T"}
        and p.level == ("station" if p.shape == "S" else "city")
        and p.code == p.shape
        and p.contract_version == "s03.f.v1"
    )


def is_fixture_profile(job):
    p = job.product
    return (
        is_fixture_product(p)
        and job.profile in PROFILES
        and (
            (p.shape == "L" and job.city_id is None)
            or (p.shape != "L" and job.city_id and job.city.source_id == p.source_id)
        )
    )


def fixture_runs(product, *, include_disposed=False):
    """S03's local test ledger is distinct from verified CNEMC publications."""
    if not is_fixture_product(product):
        return Run.objects.none()
    scope = (
        Q(job__city__isnull=True, window__scope_key="national")
        if product.shape == "L"
        else Q(
            job__city__source_id=product.source_id,
            window__scope_key=Concat(Value("city:"), F("job__city_id"), output_field=TextField()),
        )
    )
    runs = Run.objects.filter(
        scope,
        Q(batch__isnull=True)
        | Q(batch__source_reference_id=F("source_reference_id"))
        | Q(batch__source_reference_id=None, source_reference_id=None),
        endpoint="",
        job__product=product,
        window__product=product,
        job__profile__in=PROFILES,
        window__profile=F("job__profile"),
        executor_id=F("job__executor_id"),
        validation_grant_id=None,
        job__validation_grant_id=None,
    )
    if include_disposed:
        return runs
    return runs.filter(
        Q(batch__isnull=True)
        | Q(batch__product=product, batch__redacted=False, batch__profile=F("job__profile")),
        job__disposed=False,
        window__disposed=False,
    ).exclude(request_state="disposed")


def registry(job, endpoint="", *, registration=False):
    if cnemc_jobs.managed(job):
        return cnemc_jobs.registry(
            job, endpoint or cnemc_jobs.endpoint_for(job, "manual"), registration=registration
        )
    if not (settings.S03_FIXTURE_HTTP and is_fixture_profile(job)):
        raise Denied("unregistered_profile")


def parse_hour(value):
    if not isinstance(value, str) or len(value) > 40:
        raise Denied("invalid_target")
    try:
        ts = datetime.fromisoformat(value)
        if ts.utcoffset() is None:
            raise ValueError
        ts = ts.astimezone(UTC)
        if ts.minute or ts.second or ts.microsecond or not 2 <= ts.year <= 9998:
            raise ValueError
        return ts
    except (ValueError, OverflowError):
        raise Denied("invalid_target") from None


def bounds(job, target):
    # The supplied trigger is a delivery slot. A02 reports the previous completed civil day.
    if job.profile == cnemc_jobs.DAY_PROFILE:
        end = target.astimezone(ZoneInfo(cnemc_jobs.cnemc.TIMEZONE)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        days = cnemc_jobs.cnemc.RECENT_REPORT_DAYS if job.product.code == "city-trend-day" else 1
        return end - timedelta(days=days), end
    return (target - 23 * HOUR if job.product.shape == "T" else target, target + HOUR)


def target_code(job, target):
    if not job.city_id:
        return ""
    codes = list(
        CityIdentifier.objects.filter(
            city_id=job.city_id,
            source=job.product.source,
            kind="code",
            active_period__contains=target,
        ).values_list("code", flat=True)[:2]
    )
    if len(codes) != 1:
        raise Denied("identity_unresolved")
    return codes[0]


def data_scope(job, start, end):
    zone = ZoneInfo(job.product.source_timezone)
    return Scope(
        job.city.geography if job.city_id else "*",
        target_code(job, end - HOUR) if job.product.shape in {"C", "T"} else "*",
        "*",
        start.astimezone(zone).date(),
        (end - timedelta(microseconds=1)).astimezone(zone).date() + timedelta(days=1),
    )


def admission(job, actor_id, start, end, *, allow_paused=False, endpoint="", registration=False):
    endpoint = endpoint or cnemc_jobs.endpoint_for(job, "manual")
    registry(job, endpoint, registration=registration)
    return _authorized_caps(job, actor_id, start, end, allow_paused, endpoint)


def check_sample_trigger(endpoint, reference, reason, scheduled_for=None):
    from observations.cnemc_sources import beijing_sample
    from observations.national_source import local_sample

    sample = (endpoint == "A01" and local_sample(reference)) or beijing_sample(reference)
    if sample and (reason != "scheduled" or scheduled_for is None):
        raise Denied("outside_source_sample")


def schedule_fixture_caps(job, start, end):
    """Preview an isolated host template without opening the execution registry."""
    if not settings.S08_FIXTURE_SCHEDULE or not is_fixture_profile(job):
        raise Denied("unregistered_profile")
    return _authorized_caps(job, job.executor_id, start, end, True, "")


def _authorized_caps(job, actor_id, start, end, allow_paused, endpoint):
    actor(actor_id, "run_collection")
    actor(job.executor_id, "run_collection")
    if job.disposed:
        raise Denied("job_disposed")
    if job.validation_grant_id:
        raise Denied("obsolete_validation_allocation")
    if not allow_paused and (
        not job.enabled
        or job.pause_reason
        or job.product.source.collection_pause
        or job.product.collection_pause
    ):
        raise Denied("collection_paused")
    p = job.product
    if endpoint == "A01":
        if not p.national_publication or not p.source_reference_id:
            raise Denied("source_reference_missing")
        from observations.national_source import (
            SAMPLE_DEADLINE,
            check_sample_window,
            local_sample,
            publication_sources,
        )

        if not publication_sources(p.source).filter(pk=p.source_reference_id).exists():
            raise Denied("source_scope_unverified")
        check_sample_window(p.source_reference, start, end)
        boundary = SAMPLE_DEADLINE if local_sample(p.source_reference) else None
        return validate_limits(p.source.collection_limits), boundary
    if endpoint:
        from observations.cnemc_sources import (
            BEIJING_CODE,
            BEIJING_DEADLINE,
            BEIJING_NAME,
            BEIJING_TIMES,
            beijing_sample,
            reference_matches,
        )

        if not reference_matches(p, endpoint, p.source_reference):
            raise Denied("source_scope_unverified")
    code = target_code(job, end - HOUR) if job.city_id and endpoint != "A06" else None
    if endpoint and beijing_sample(p.source_reference):
        if (
            start not in BEIJING_TIMES
            or end != start + HOUR
            or code != BEIJING_CODE
            or job.city.name != BEIJING_NAME
            or job.city.geography != BEIJING_CODE
        ):
            raise Denied("outside_source_sample")
        return validate_limits(p.source.collection_limits), BEIJING_DEADLINE
    return validate_limits(p.source.collection_limits), None


def can_fetch(job, end, now):
    if job.profile == cnemc_jobs.DAY_PROFILE:
        return end <= now < end + timedelta(days=1)
    if end - HOUR > now:
        return False
    if job.profile == "f-exact-v1":
        return True
    # A latest-only request must never be advertised as retrieving a historical window.
    return now < end


class BudgetExhausted(Denied):
    def __init__(self, check_at):
        super().__init__("budget_exhausted")
        self.check_at = check_at


def check_budget(runs, limits, now):
    """Earliest admissible time under one set of limits, under the Source lock."""

    def nth_latest(field, cutoff, n):
        rows = runs.filter(**{f"{field}__gt": cutoff}).order_by(f"-{field}")
        return rows.values_list(field, flat=True)[n - 1 : n].first()

    period = timedelta(seconds=limits["period_seconds"])
    interval = timedelta(seconds=limits["min_interval_seconds"])
    # If limits have tightened, several reservations may have to expire.
    rolling = nth_latest("reserved_at", now - period, limits["max_requests"])
    latest = nth_latest("reserved_at", now - interval, 1) if interval else None
    slot = nth_latest("occupied_until", now, limits["max_concurrent"])
    return max(
        now, rolling + period if rolling else now, latest + interval if latest else now, slot or now
    )


def budget(job, caps, now):
    source_limits, boundary = caps
    all_runs = Run.objects.filter(
        job__product__source_id=job.product.source_id, reserved_at__isnull=False
    )
    check_at = check_budget(all_runs, source_limits, now)
    if check_at > now:
        raise BudgetExhausted(min(check_at, boundary) if boundary else check_at)


def cell_key(entity_id, observed_at, indicator):
    return f"{entity_id}/{observed_at.isoformat()}/{indicator}"


def expected(job, start, end):
    if cnemc_jobs.managed(job):
        return cnemc_jobs.expected(job, start, end)
    codes = job.expected_codes
    if codes is None:
        return None
    if (
        not job.roster_basis
        or not isinstance(codes, list)
        or len(codes) > 512
        or not all(isinstance(c, str) and 0 < len(c) <= 100 for c in codes)
        or len(codes) != len(set(codes))
    ):
        raise Denied("invalid_roster")
    cells = {}
    p = job.product
    while start < end:
        for code in codes:
            try:
                entity, _ = resolve(p, code, start)
            except Denied:
                # No period in the verified catalogue at this target label.
                continue
            city_id = entity.city_id if p.level == "station" else entity.pk
            if job.city_id and job.city_id != city_id:
                raise Denied("invalid_roster")
            for indicator in INDICATORS[p.shape]:
                cells[cell_key(entity.pk, start, indicator)] = [code, start.isoformat(), indicator]
        start += HOUR
    return cells
