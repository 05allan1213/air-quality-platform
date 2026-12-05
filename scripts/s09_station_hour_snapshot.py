"""Load one original A07 batch for in-memory comparison; no requests or writes.

Call with configured Django/PostgreSQL and without an open outer transaction.
The caller supplies the actual batch ID; this loader never picks a latest batch.
The loaded cells are confidential working inputs, not an evidence file to export.
"""

from collections import defaultdict
from datetime import UTC, timedelta
from zoneinfo import ZoneInfo

from collection.adapters import cnemc
from collection.admission import cell_key
from collection.cnemc_jobs import PROFILE
from collection.models import Run
from django.db import connection, transaction
from django.db.models import Count
from observations.cnemc_sources import directory_sources, reference_matches
from observations.models import CityIdentifier, QualityIssue, Receipt, SiteEpoch, StationIdentifier
from observations.normalization import UNKNOWN_STANDARD, measurement_unit, standard

from scripts.s09_station_hour_compare import INDICATORS_S, MISSING_MARKERS, A07Cell, A07Snapshot

HOUR = timedelta(hours=1)
MAX_ROWS = cnemc.ENDPOINTS["A07"].max_rows
MAX_ITEMS = MAX_ROWS * len(INDICATORS_S)
LOCAL = ZoneInfo(cnemc.TIMEZONE)


def load_a07_snapshot(batch_id: int) -> A07Snapshot:
    """Return normalized first contributions, or raise ValueError on unverifiable evidence."""
    if type(batch_id) is not int or not 0 < batch_id < 2**63:
        raise ValueError("invalid_a07_batch_id")
    if (
        connection.vendor != "postgresql"
        or connection.in_atomic_block
        or not connection.get_autocommit()
    ):
        raise ValueError("a07_snapshot_requires_standalone_postgresql")
    with transaction.atomic(durable=True), connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        cursor.execute("SET LOCAL statement_timeout = '20s'")
        return _load(batch_id)


def _load(batch_id):
    run = (
        Run.objects.filter(
            batch_id=batch_id,
            endpoint="A07",
            status="finished",
            request_state="responded",
            validation_grant_id=None,
            job__validation_grant_id=None,
            job__disposed=False,
            job__city__isnull=True,
            job__profile=PROFILE,
            window__profile=PROFILE,
            window__scope_key="national",
            window__disposed=False,
            batch__redacted=False,
        )
        .select_related("job__product__source", "window", "batch", "source_reference")
        .first()
    )
    if run is None:
        raise ValueError("unverified_a07_batch")
    job, window, batch = run.job, run.window, run.batch
    product = job.product
    hour = window.target_start.astimezone(UTC)
    if (
        run.executor_id != job.executor_id
        or run.error_code
        or not run.owner
        or not run.generation
        or not run.reserved_at
        or not run.fetched_at
        or not run.finished_at
        or not hour <= run.reserved_at <= run.fetched_at <= run.finished_at
        or batch.acquired_at != run.reserved_at
        or batch.fetched_at != run.fetched_at
        or batch.profile != PROFILE
        or batch.product_id != product.pk
        or window.product_id != product.pk
        or batch.source_reference_id != run.source_reference_id
        or not reference_matches(product, "A07", run.source_reference)
        or window.selection != {"mode": "all"}
        or job.selection != window.selection
        or job.standard != window.standard
        or hour.minute
        or hour.second
        or hour.microsecond
        or window.target_end != hour + HOUR
        or run.manifest_count is None
        or not 0 < run.manifest_count <= MAX_ITEMS
    ):
        raise ValueError("unverified_a07_batch")
    items = list(run.items.order_by("pk")[: MAX_ITEMS + 1])
    codes = {item.object_code for item in items}
    if len(items) != run.manifest_count or len(items) != len(codes) * len(INDICATORS_S):
        raise ValueError("unreconciled_a07_manifest")

    epochs, cities = _directory(product, hour, codes)
    attached = {}
    receipts = list(
        Receipt.objects.filter(batch=batch)
        .select_related("station_revision__key")
        .order_by("ordinal")[: MAX_ITEMS + 1]
    )
    if len(receipts) < sum(item.accepted for item in items):
        raise ValueError("unreconciled_a07_manifest")
    for receipt in receipts:
        if (
            receipt.collection_item_id in attached
            or not receipt.collection_item_id
            or receipt.outcome != "first"
            or receipt.rule_version != 1
            or receipt.source_token is not None
            or not receipt.station_revision_id
            or receipt.ordinal != len(attached) + 1
        ):
            raise ValueError("unverified_a07_receipt")
        attached[receipt.collection_item_id] = receipt.station_revision
    ids = {rev.pk for rev in attached.values()}
    if (
        len(ids) != len(attached)
        or Receipt.objects.filter(
            station_revision_id__in=ids, outcome__in=("first", "content_changed")
        )
        .values("station_revision_id")
        .annotate(n=Count("pk"))
        .filter(n__gt=1)
        .exists()
    ):
        raise ValueError("unverified_a07_receipt")

    profile, period = cnemc.observation_profile("S", product.source_timezone, window.standard)
    day = hour.astimezone(LOCAL).date()
    states = defaultdict(int)
    cells = []
    for item in items:
        epoch = epochs[item.object_code]
        if (
            item.window_id != window.pk
            or item.generation != run.generation
            or item.owner != run.owner
            or item.observed_at != hour
            or item.local_report_date is not None
            or item.report_city_id is not None
            or item.indicator not in INDICATORS_S
            or item.item_key != cell_key(epoch.pk, hour, item.indicator)
        ):
            raise ValueError("unverified_a07_item")
        revision = attached.pop(item.pk, None)
        if item.status in {"absent", "rejected"} and not item.accepted and revision is None:
            states[item.status] += 1
            continue
        if item.status != "accepted" or not item.accepted or revision is None:
            raise ValueError("unreconciled_a07_manifest")
        basis = standard(profile, item.indicator)
        if item.indicator == "AQI" and period and not period[0] <= day < period[1]:
            basis = (UNKNOWN_STANDARD, "unknown", "")
        cells.append(_cell(revision, run, item, epoch, cities[epoch.city_id], hour, day, basis))
    if attached or not cells:
        raise ValueError("unreconciled_a07_manifest")
    rejected_rows = _unitemized_rows(run)
    if len(codes) + rejected_rows > MAX_ROWS:
        raise ValueError("unreconciled_a07_manifest")
    return A07Snapshot(
        batch_id=batch.pk,
        hour=hour,
        manifest_count=run.manifest_count,
        rejected_rows=rejected_rows,
        rejected_cells=states["rejected"],
        absent_cells=states["absent"],
        cells=tuple(cells),
    )


def _directory(product, hour, codes):
    station_refs = directory_sources(product, station=True).values("pk")
    ids = dict(
        StationIdentifier.objects.filter(
            source_id=product.source_id,
            station__source_id=product.source_id,
            kind="code",
            active_period__contains=hour,
            source_reference_id__in=station_refs,
            code__in=codes,
        ).values_list("code", "station_id")
    )
    epochs = {
        epoch.station_id: epoch
        for epoch in SiteEpoch.objects.filter(
            station_id__in=ids.values(),
            city__source_id=product.source_id,
            active_period__contains=hour,
            source_reference_id__in=station_refs,
        ).select_related("city")
    }
    city_codes = defaultdict(list)
    for city, code in CityIdentifier.objects.filter(
        source_id=product.source_id,
        kind="code",
        active_period__contains=hour,
        city_id__in={epoch.city_id for epoch in epochs.values()},
        source_reference_id__in=directory_sources(product, station=False).values("pk"),
    ).values_list("city_id", "code"):
        city_codes[city].append(code)
    if (
        set(ids) != codes
        or len(set(ids.values())) != len(ids)
        or any(
            sid not in epochs or len(city_codes[epochs[sid].city_id]) != 1 for sid in ids.values()
        )
    ):
        raise ValueError("unverified_a07_directory")
    return {code: epochs[sid] for code, sid in ids.items()}, {
        city: codes[0] for city, codes in city_codes.items()
    }


def _cell(rev, run, item, epoch, city_code, hour, day, basis):
    key, p = rev.key, rev.provenance
    if (
        rev.kind != "initial"
        or rev.revision_no != 1
        or rev.candidate
        or rev.rule_version != 1
        or rev.source_token is not None
        or rev.actor_id != run.executor_id
        or rev.raw_value is not None
        or rev.raw_unit is not None
        or key.product_id != run.window.product_id
        or key.site_epoch_id != epoch.pk
        or key.object_code != item.object_code
        or key.indicator != item.indicator
        or key.observed_at_utc != hour
        or key.local_report_date is not None
        or key.source_local_date != day
        or key.report_kind != "hourly"
        or key.window_definition != "hourly_label_unspecified"
        or not isinstance(p, dict)
        or p.get("source_time") != hour.isoformat()
        or p.get("source_timezone") != cnemc.TIMEZONE
        or p.get("mapping") != cnemc.VERSION
        or p.get("label_position") != "unspecified"
        or "window_start" not in p
        or "window_end" not in p
        or p["window_start"] is not None
        or p["window_end"] is not None
        or (key.standard_series, p.get("standard_basis"), p.get("standard_evidence")) != basis
    ):
        raise ValueError("unverified_a07_revision")
    unit = {"AQI": "1", "CO": "mg/m\u00b3"}.get(key.indicator, "\u00b5g/m\u00b3")
    issue = p.get("issue")
    good_issue = (
        rev.quality == "valid"
        and issue == ""
        or rev.quality == "missing"
        and issue in MISSING_MARKERS
        or rev.quality == "censored"
        and issue == "left_censored"
        and key.indicator != "AQI"
        or rev.quality == "suspect"
        and issue in {"aqi_outside_range", "concentration_peak", "source_grade_conflict"}
    )
    if (
        rev.unit != measurement_unit(key.indicator, unit)[0]
        or not good_issue
        or any(
            value is not None and (not value.is_finite() or value < 0)
            for value in (rev.value, rev.limit_value)
        )
        or rev.limit_operator != ("<" if rev.quality == "censored" else "")
    ):
        raise ValueError("unverified_a07_quality")
    return A07Cell(
        site_epoch_id=epoch.pk,
        station_code=item.object_code,
        station_name=epoch.name,
        city_id=epoch.city_id,
        city_code=city_code,
        city_name=epoch.city.name,
        observed_at=hour,
        indicator=item.indicator,
        value=rev.value,
        unit=rev.unit,
        report_kind=key.report_kind,
        window_definition=key.window_definition,
        standard_series=key.standard_series,
        quality=rev.quality,
        issue=issue,
        censor_limit=rev.limit_value,
        censor_direction=rev.limit_operator,
    )


def _unitemized_rows(run):
    # Source ordinals may recur under different issues; never count a row twice.
    rows = set()
    issues = QualityIssue.objects.filter(run=run, run_item__isnull=True)
    for event in issues.order_by("pk")[: MAX_ROWS + 1]:
        if event.batch_id != run.batch_id or event.product_id != run.window.product_id:
            raise ValueError("unverified_a07_issues")
        if not isinstance(event.scope, dict):
            raise ValueError("unverified_a07_issues")
        positions = event.scope.get("source_rows")
        if positions is None and event.code == "missing_measurements":
            continue  # These rows are represented by absent RunItems.
        if (
            not isinstance(positions, list)
            or not positions
            or any(
                type(position) is not int or not 1 <= position <= MAX_ROWS for position in positions
            )
        ):
            raise ValueError("unaccounted_a07_rows")
        rows.update(positions)
    return len(rows)
