"""Atomic chunks from a single in-memory response. Recovery never replays its bytes."""

from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import timedelta

from django.db import transaction
from observations import revisions
from observations.catalog import resolve, resolve_city
from observations.models import Batch, City, QualityIssue, Receipt
from observations.policy import Denied, Scope, clock
from observations.quality_events import record_run_issue

from .adapters import WireError
from .admission import cell_key, data_scope
from .current_catalog import register_current_cities
from .current_stations import register_current_stations, uses_current_station_catalog
from .models import RunItem
from .services import LEASE, authorized, fence, guard_update, locked, terminal

CHUNK_SIZE = 128


@dataclass
class Cell:
    key: str
    entity_id: int
    row: object
    values: list


def identify(run, row, *, for_write=False, report_city_id=None):
    p = run.job.product
    t = row.time
    if run.endpoint == "A06":
        from .report_cities import rolling_city

        return rolling_city(run, row)
    if run.endpoint == "A02":
        city = City.objects.filter(pk=report_city_id, source_id=p.source_id, name=row.area).first()
        if city is None:
            raise Denied("city_identity_conflict")
        return city, city.geography
    entity, geo = resolve(
        p,
        row.object_code,
        t.observed_at_utc or t.window_start,
        t.window_start,
        t.window_end,
        for_write=for_write,
    )
    city = entity.city if p.level == "station" else entity
    if (run.job.city_id and city.pk != run.job.city_id) or city.name != row.area:
        raise Denied("city_mismatch")
    if (
        run.endpoint in {"A07", "A10"}
        and row.city_code is not None
        and resolve_city(
            p.source, row.city_code, t.observed_at_utc, t.window_start, t.window_end
        ).pk
        != city.pk
    ):
        raise Denied("city_mismatch")
    if p.level == "station" and entity.name != row.station_name:
        raise Denied("station_mismatch")
    return entity, geo


def batch_for(run):
    if run.batch_id is None:
        run.batch = Batch.objects.create(
            product=run.job.product,
            source_reference_id=run.source_reference_id,
            profile=run.job.profile,
            identity=None,
            acquired_at=run.reserved_at,
            fetched_at=run.fetched_at,
        )
        run.save(update_fields=["batch"])
    return run.batch


@transaction.atomic
def manifest(run_id, owner, parsed):
    run = locked(run_id)
    fence(run, owner)
    if run.reason == "compare_hour":
        raise Denied("comparison_read_only")
    authorized(run)
    if run.request_state != "responded" or run.manifest_count is not None:
        raise Denied("invalid_manifest")
    cells = {}
    problems = set(parsed.issues)
    rejected = defaultdict(list)
    current_station = uses_current_station_catalog(run)
    report_cities = {}
    city_conflicts = (
        register_current_cities(run, parsed.rows)
        if run.job.product.national_publication or (current_station and run.endpoint == "A07")
        else {}
    )
    station_conflicts = (
        register_current_stations(run, parsed.rows, city_conflicts) if current_station else {}
    )
    if run.endpoint == "A02":
        from .report_cities import bind_report_cities

        report_cities, city_conflicts = bind_report_cities(run, parsed.rows)
    for ordinal, reason in parsed.rejected_rows:
        rejected[reason].append(ordinal)
    from observations.national_source import local_sample

    sample_aqi_only = run.endpoint == "A01" and local_sample(run.source_reference)
    for row in parsed.rows:
        try:
            if issue := station_conflicts.get(row.object_code) or city_conflicts.get(row.city_code):
                raise Denied(issue)
            entity, _ = identify(run, row, report_city_id=report_cities.get(row.object_code))
        except Denied as exc:
            if run.job.product.shape == "C":
                raise WireError(exc.code, responded=True) from None
            problems.add(exc.code)
            rejected[exc.code].append(row.ordinal)
            continue
        selected = False
        for value in row.fields:
            if sample_aqi_only and value.indicator != "AQI":
                continue
            key = cell_key(
                entity.pk, row.time.local_report_date or row.time.observed_at_utc, value.indicator
            )
            if run.window.expected is not None and key not in run.window.expected:
                # S03 fixture profiles use the roster as their processing selector. CNEMC
                # already projected the separate, frozen processing selection in parse().
                if not run.endpoint:
                    problems.add("outside_roster")
                    continue
            selected = True
            if key not in cells:
                cells[key] = Cell(key, entity.pk, row, [])
            cells[key].values.append((row, value))
            if len(cells[key].values) > CHUNK_SIZE:
                raise WireError("too_many_duplicates", responded=True)
        if selected and not any(value.present for value in row.fields):
            problems.add("missing_measurements")
    run.manifest_count = len(cells)
    run.save(update_fields=["manifest_count"])
    if problems:
        scope = data_scope(run.job, run.window.target_start, run.window.target_end)
        for code in sorted(problems):
            issue = record_run_issue(run, code, scope, batch=batch_for(run), rule=1)
            if issue and code in rejected:
                issue.scope["source_rows"] = sorted(rejected[code])
                issue.save(update_fields=["scope"])
    authorized(run)
    guard_update(run, owner, lease_until=clock() + LEASE)
    anomaly = bool(problems - {"outside_target", "outside_roster"}) or any(
        measurement.issue for cell in cells.values() for _, measurement in cell.values
    )
    return [cells[key] for key in sorted(cells)], anomaly


def chunks(cells):
    current = []
    count = 0
    for cell in cells:
        if current and count + len(cell.values) > CHUNK_SIZE:
            yield current
            current = []
            count = 0
        current.append(cell)
        count += len(cell.values)
    if current or not cells:
        yield current


def metadata(product, data, row):
    from observations.cnemc_sources import beijing_sample, report_statistic
    from observations.national_source import local_sample

    if local_sample(product.source_reference) or beijing_sample(product.source_reference):
        return None  # Canonical times and normalized measurements suffice for these samples.
    values = {"source_time": data.time.source_time}
    if statistic := report_statistic(product, data.indicator):
        values["report_statistic"] = statistic
    if data.indicator == "AQI":
        values.update(
            source_description=data.source_description,
            source_grade=row.source_grade,
            primary_pollutant=row.primary_pollutant,
        )
    return {name: v for name, v in values.items() if v not in (None, "")}


def write_cell(ctx, run, cell, ordinal):
    row = cell.row
    field = cell.values[0][1]
    entity, geo = identify(run, row, for_write=True, report_city_id=cell.entity_id)
    if entity.pk != cell.entity_id:
        raise Denied("identity_changed")
    good = [(r, m.data) for r, m in cell.values if m.data is not None]
    rejected = next((m.issue for _, m in cell.values if m.present and m.data is None), "")
    accepted = bool(good) and not run.window.items.filter(item_key=cell.key, accepted=True).exists()
    status = (
        ("accepted" if accepted else "reread") if good else ("rejected" if rejected else "absent")
    )
    day = row.time.source_local_date
    scope = Scope(geo, row.object_code, field.indicator, day, day + timedelta(days=1))
    item = RunItem.objects.create(
        run=run,
        window=run.window,
        item_key=cell.key,
        object_code=row.object_code,
        indicator=field.indicator,
        observed_at=row.time.observed_at_utc,
        local_report_date=row.time.local_report_date,
        report_city_id=entity.pk if row.time.local_report_date else None,
        owner=run.owner,
        generation=run.generation,
        accepted=accepted,
        status=status,
        reason=rejected or ("" if good else field.issue),
    )
    for code in sorted({m.issue for _, m in cell.values if m.data is None and m.issue}):
        record_run_issue(run, code, scope, item=item, batch=ctx.batch, rule=1)
    for r, data in good:
        if (
            r != row
            and identify(run, r, for_write=True, report_city_id=cell.entity_id)[0].pk
            != cell.entity_id
        ):
            raise Denied("identity_changed")
        details = metadata(ctx.product, data, r)
        # Original representations and optional source text belong to this reading.
        # A change in the original representation alone is not a new revision.
        data = replace(
            data,
            source_description="",
            time=replace(
                data.time,
                source_time=(data.time.local_report_date or data.time.observed_at_utc).isoformat(),
                timezone_basis=(
                    data.time.timezone_basis if run.endpoint else "fixture_source_label"
                ),
            ),
        )
        ordinal += 1
        key, _, outcome = revisions.apply_observation(ctx, revisions.Candidate(data), ordinal)
        receipt = Receipt.objects.get(batch=ctx.batch, ordinal=ordinal, rule_version=1)
        if receipt.collection_item_id is not None:
            raise Denied("invalid_receipt_lineage")
        receipt.collection_item = item
        receipt.collection_metadata = details
        receipt.save(update_fields=["collection_item", "collection_metadata"])
        if data.issue or outcome in {"late", "same_version_conflict", "unordered_conflict"}:
            key_field = revisions.tables(ctx.product.level)[3]
            linked = QualityIssue.objects.filter(
                batch=ctx.batch, run=None, run_item=None, **{key_field: key}
            )
            attributable = linked.filter(receipt=receipt)
            if data.issue and outcome not in {"late", "retired_mapping"}:
                attributable |= linked.filter(code=data.issue, receipt=None)
            if outcome == "late":
                attributable |= linked.filter(code="late", receipt=None)
            attributable.update(run=run, run_item=item, receipt=receipt)
    return ordinal


def summarize(run, response_anomaly):
    from .queries import tally

    w = run.window
    coverage, cells = tally(w)
    receipt_rows = list(
        Receipt.objects.filter(collection_item__run=run).values_list(
            "outcome",
            "collection_item__item_key",
            revisions.tables(w.product.level)[4] + "__quality",
        )
    )
    outcomes = {outcome for outcome, _, _ in receipt_rows}
    item_anomaly = run.items.exclude(reason="").exists()
    if not outcomes:
        return ("quality_only" if response_anomaly or item_anomaly else "no_new"), coverage
    valid_in_run = any(
        quality == "valid" and cells[key]["valid"] for _, key, quality in receipt_rows
    )
    if not valid_in_run:
        return "quality_only", coverage
    if (
        response_anomaly
        or item_anomaly
        or coverage["O"] > coverage["V"]
        or (coverage["E"] is not None and coverage["E"] > coverage["O"])
    ):
        return "partial", coverage
    if "first" in outcomes:
        return "new", coverage
    if outcomes & {"content_changed", "unordered_conflict", "same_version_conflict"}:
        return "changed", coverage
    return "no_new", coverage


@transaction.atomic
def commit_chunk(run_id, owner, cells, ordinal, last, *, response_anomaly):
    run = locked(run_id)
    fence(run, owner)
    if run.reason == "compare_hour":
        raise Denied("comparison_read_only")
    authorized(run)
    if run.request_state != "responded" or run.manifest_count is None:
        raise Denied("invalid_manifest")
    if cells:
        ctx = revisions.WriteContext(
            run.job.product,
            run.executor_id,
            batch_for(run),
            current_collection_input=True,
        )
        revisions.lock_stations(
            ctx.product,
            [revisions.Candidate(m.data) for cell in cells for _, m in cell.values if m.data],
        )
        for cell in cells:
            ordinal = write_cell(ctx, run, cell, ordinal)
    if last:
        if run.items.count() != run.manifest_count:
            raise Denied("incomplete_manifest")
        result, coverage = summarize(run, response_anomaly)
        run.result = result
        run.save(update_fields=["result"])
        w = run.window
        complete = (
            coverage["accepted"] == coverage["E"]
            if coverage["E"] is not None
            else bool(run.manifest_count) and coverage["accepted"] == run.manifest_count
        )
        authorized(run)
        if cells:
            revisions.finish_checks(ctx)
        window_result = result
        if coverage["V"] and w.result == "partial" and result in {"quality_only", "no_new"}:
            window_result = "partial"
        guard_update(
            run,
            owner,
            owner=None,
            lease_until=None,
            result=w.result if w.closed_at else window_result,
            closed_at=w.closed_at or (clock() if complete else None),
        )
        terminal(run, "finished")
    else:
        authorized(run)
        if cells:
            revisions.finish_checks(ctx)
        guard_update(
            run,
            owner,
            lease_until=clock() + LEASE,
            result=run.window.result if run.window.closed_at else "partial",
        )
    return ordinal
