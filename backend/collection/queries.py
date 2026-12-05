"""Read coverage from this window's evidence and the current S02 qualification."""

from copy import copy
from datetime import date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import F, Q, TextField, Value
from django.db.models.functions import Concat
from observations.catalog import resolve
from observations.cnemc_sources import city_report, publication_runs
from observations.cnemc_sources import endpoint_for as source_endpoint
from observations.models import CityIdentifier, QualityIssue, Receipt, SiteEpoch, StationIdentifier
from observations.normalization import INDICATORS
from observations.policy import Denied, Scope, actor, clock, locked_product
from observations.quality_events import issue_linkage, source_receipts
from observations.queries import params_once
from observations.revisions import key_scope, tables
from psycopg.types.range import Range

from . import cnemc_jobs, control
from .admission import data_scope, fixture_runs, is_fixture_product, is_fixture_profile
from .models import WorkWindow


def uses_publication_ledger(product):
    # A legacy A03 exact observation does not authorize an operations ledger.
    return product.national_publication or source_endpoint(product) is not None


def ledger_runs(product):
    if is_fixture_product(product):
        return fixture_runs(product)
    return publication_runs(product).filter(
        Q(batch__isnull=True) | Q(batch__profile=F("window__profile")),
        Q(endpoint__in=("A01", "A02", "A07"), job__city__isnull=True, window__scope_key="national")
        | Q(
            endpoint__in=("A03", "A04", "A05", "A06"),
            job__city__source_id=product.source_id,
            window__scope_key=Concat(Value("city:"), F("job__city_id"), output_field=TextField()),
        ),
        job__disposed=False,
        job__validation_grant_id=None,
        job__profile=cnemc_jobs.profile_for(product),
        window__profile=F("job__profile"),
        executor_id=F("job__executor_id"),
    )


def tally(
    window,
    object_code=None,
    indicator=None,
    *,
    allowed=None,
    full=True,
    indicators=None,
):
    runs, mixed = window_attempts(window)
    publication = uses_publication_ledger(window.product)
    expected = None if mixed else window.expected
    time_field = "local_report_date" if window.product.shape == "D" else "observed_at"

    def included(code, ind):
        return (not object_code or code == object_code) and (not indicator or ind == indicator)

    cells = {
        k: dict(
            object_code=code,
            **{time_field: at},
            indicator=ind,
            received=False,
            accepted=False,
            valid=False,
            reason="insufficient_evidence",
        )
        for k, (code, at, ind) in (expected or {}).items()
        if included(code, ind) and (allowed is None or k in allowed)
    }
    items = window.items.filter(run__in=runs)
    if object_code:
        items = items.filter(object_code=object_code)
    if indicator:
        items = items.filter(indicator=indicator)
    if allowed is not None:
        items = items.filter(item_key__in=allowed)
    attempts = 0
    slots = set()
    for i in items.values(
        "item_key", "object_code", time_field, "indicator", "accepted", "status", "reason"
    ).iterator():
        attempts += 1
        k = i["item_key"]
        at = i[time_field].isoformat()
        if expected is None or k in expected:
            slots.add(k.rsplit("/", 1)[0])
        cell = cells.setdefault(
            k,
            dict(
                object_code=i["object_code"],
                **{time_field: at},
                indicator=i["indicator"],
                received=False,
                accepted=False,
                valid=False,
                reason="insufficient_evidence",
            ),
        )
        if i["status"] == "rejected":
            cell.update(received=True, reason=i["reason"] or "invalid_field")
        elif i["status"] == "absent" and not cell["received"]:
            cell["reason"] = "missing_key"
    obs, rev, _, _, rf = tables(window.product.level)
    fields = ("collection_item__item_key", rf + "__key_id")
    contributing_items = (
        items.filter(status__in=("accepted", "reread")) if mixed else items.filter(accepted=True)
    )
    receipts = Receipt.objects.filter(
        collection_item__in=contributing_items, **{rf + "__isnull": False}
    )
    receipts = receipts.filter(
        batch_id=F("collection_item__run__batch_id"), batch__product_id=window.product_id
    )
    exact_station_hour = source_endpoint(window.product) == "A07"
    if window.profile == cnemc_jobs.DAY_PROFILE or exact_station_hour:
        receipts = source_receipts(window.product, receipts)
    if exact_station_hour:
        receipts = receipts.filter(collection_item__observed_at=window.target_start)
    links = dict(receipts.values_list(*fields))
    keys = obs.objects.filter(
        product_id=window.product_id, pk__in=set(links.values()), revisions__is_current=True
    )
    if publication:
        from observations.projection import mapping_receipts, publication_receipts
        from observations.quality_events import formal_mapping

        origins = publication_receipts(window.product)
        if (
            formal_mapping(window.product)
            and keys.filter(revisions__kind="local_mapping_fix").exists()
        ):
            origins |= mapping_receipts(window.product)
        if exact_station_hour:
            # First bind the revision and its proof to the same exact hour. Otherwise PG
            # may scan every historical source receipt once for each of 11k station keys.
            proofs = origins.filter(station_revision__key__observed_at_utc=window.target_start)
            states = rev.objects.filter(
                is_current=True,
                key__product_id=window.product_id,
                key_id__in=set(links.values()),
                pk__in=proofs.values(rf),
            ).values_list("key_id", "key__disputed", "key__retired", "quality")
        else:
            keys = keys.filter(
                revisions__pk__in=origins.filter(**{rf + "__is_current": True}).values(rf)
            )
    if not exact_station_hour:
        states = keys.values_list("pk", "disputed", "retired", "revisions__quality")
    current = {pk: (disputed, retired, quality) for pk, disputed, retired, quality in states}
    for k, pk in links.items():
        # A receipt is evidence of arrival even if the current revision cannot be attributed.
        if publication:
            cells[k].update(received=True, accepted=True, reason="insufficient_evidence")
        if pk not in current:
            continue
        disputed, retired, quality = current[pk]
        valid = not disputed and not retired and quality == "valid"
        cells[k].update(
            received=True,
            accepted=True,
            valid=valid,
            reason=(
                "disputed"
                if disputed
                else "retired"
                if retired
                else ""
                if valid
                else "upstream_not_reported"
                if quality == "missing"
                else quality
            ),
        )
    # A permitted observation outside the independent monitoring schedule still has
    # receipts and an exact key. It cannot enlarge E or fill a different expected slot.
    covered = cells if expected is None else {k: c for k, c in cells.items() if k in expected}
    if expected is not None and window.profile in (cnemc_jobs.PROFILE, cnemc_jobs.DAY_PROFILE):
        for k, cell in cells.items():
            cell["expected"] = k in expected
    total = len(covered) if expected is not None else None
    received = sum(c["received"] for c in covered.values())
    valid = sum(c["valid"] for c in covered.values())
    causes = (
        set(runs.exclude(error_code="").values_list("error_code", flat=True)) if full else set()
    )
    for c in cells.values():
        if c["reason"] == "insufficient_evidence" and causes.intersection(
            {"database_error", "timeout", "upstream_transient", "lease_expired"}
        ):
            c["reason"] = "not_acquired"

    def last(field):
        return max((c[time_field] for c in cells.values() if c[field]), default=None)

    latest = last("received")
    latest_valid = last("valid")
    now = clock()
    by_indicator = {}
    for ind in INDICATORS[window.product.shape]:
        if indicator and indicator != ind or indicators is not None and ind not in indicators:
            continue
        subset = [c for c in covered.values() if c["indicator"] == ind]
        by_indicator[ind] = dict(
            E=len(subset) if expected is not None else None,
            O=sum(c["received"] for c in subset),
            V=sum(c["valid"] for c in subset),
        )
    return dict(
        E=total,
        O=received,
        V=valid,
        accepted=sum(c["accepted"] for c in covered.values()),
        object_slots={
            "E": len({k.rsplit("/", 1)[0] for k in covered}) if expected is not None else None,
            "O": len(slots),
        },
        not_received=total - received if total is not None else None,
        not_valid=received - valid,
        received_ratio=received / total if total else None,
        valid_ratio=valid / total if total else None,
        by_indicator=by_indicator,
        attempted_cells=attempts,
        latest_observed_at=latest if time_field == "observed_at" else None,
        latest_valid_at=latest_valid if time_field == "observed_at" else None,
        **(
            {"latest_report_date": latest, "latest_valid_report_date": latest_valid}
            if time_field == "local_report_date"
            else {}
        ),
        observation_age_seconds=(now - datetime.fromisoformat(latest)).total_seconds()
        if latest and time_field == "observed_at"
        else None,
    ), cells


def catalogue_scopes(product, entries):
    """Build exact scopes for the window cells using a bounded number of directory reads."""
    by_hour = {}
    for key, (code, at, indicator) in entries.items():
        if isinstance(at, str):
            at = date.fromisoformat(at) if product.shape == "D" else datetime.fromisoformat(at)
        by_hour.setdefault(at, []).append((key, code, indicator))
    zone = ZoneInfo(product.source_timezone)
    result = {}
    for at, cells in by_hour.items():
        if product.shape == "D":
            local = at
            period = Range(
                datetime.combine(at, time.min, tzinfo=zone),
                datetime.combine(at + timedelta(days=1), time.min, tzinfo=zone),
                "[)",
            )
        else:
            local = at.astimezone(zone).date()
            period = at
        filters = dict(
            source_id=product.source_id,
            code__in={code for _, code, _ in cells},
            kind="code",
            active_period__contains=period,
        )
        if product.level == "city":
            locations = {
                code: (city, geography)
                for code, city, geography in CityIdentifier.objects.filter(
                    city__source_id=product.source_id, **filters
                ).values_list("code", "city_id", "city__geography")
            }
            if city_report(product):
                from .report_cities import report_items

                dates = report_items(product).filter(
                    local_report_date=at, object_code__in=filters["code__in"]
                )
                locations.update(
                    {
                        code: (city, geo)
                        for code, city, geo in dates.values_list(
                            "object_code", "report_city_id", "report_city__geography"
                        ).distinct()
                    }
                )
        else:
            identifiers = dict(
                StationIdentifier.objects.filter(
                    station__source_id=product.source_id, **filters
                ).values_list("code", "station_id")
            )
            cities = {
                station: (epoch, geography)
                for station, epoch, geography in SiteEpoch.objects.filter(
                    station_id__in=identifiers.values(),
                    city__source_id=product.source_id,
                    active_period__contains=at,
                ).values_list("station_id", "pk", "city__geography")
            }
            locations = {code: cities[sid] for code, sid in identifiers.items() if sid in cities}
        for key, code, indicator in cells:
            if code in locations and key.split("/", 1)[0] == str(locations[code][0]):
                result[key] = Scope(
                    locations[code][1], code, indicator, local, local + timedelta(days=1)
                )
    return result


def selection_covers_code(window, job, code):
    """The all-selector also covers directory cells outside the E roster."""
    at = window.target_start
    while at < window.target_end:
        try:
            cnemc_jobs.resolved(job, [code], at)
        except Denied as exc:
            if exc.code != "identity_unresolved":
                raise
        else:
            return True
        at += cnemc_jobs.HOUR
    return False


def window_attempts(window):
    """A business window can straddle two materials; its stored totals span both."""
    runs = ledger_runs(window.product).filter(window=window)
    return runs, window.runs.exclude(pk__in=runs).exists()


def project_window(window, job, requested_code, indicator, *, match_object):
    """Project only verified runs and cells in the frozen processing selection."""
    selection = window.selection
    objects = selection.get("objects", {})
    mode = selection.get("mode")
    runs, mixed = window_attempts(window)
    if not runs.exists():
        raise Denied()
    entries = {} if mixed else dict(window.expected or {})
    if mode == "include":
        entries = {
            k: value for k, value in entries.items() if value[2] in objects.get(value[0], ())
        }
    elif mode != "all":
        raise Denied()
    items = window.items.filter(run__in=runs)
    for k, code, at, ind in items.values_list(
        "item_key",
        "object_code",
        "local_report_date" if window.product.shape == "D" else "observed_at",
        "indicator",
    ):
        if mode == "all" or ind in objects.get(code, ()):
            entries[k] = (code, at, ind)
    scopes = catalogue_scopes(window.product, entries)

    allowed = set(scopes)

    indicators = set(INDICATORS[window.product.shape])
    full = False
    if not window.disposed:
        try:
            if mode == "all":
                data_scope(job, window.target_start, window.target_end)
            else:
                frozen = copy(job)
                frozen.selection = selection
                cnemc_jobs.scopes(frozen, window.target_start, window.target_end)
            full = len(allowed) == len(entries)
        except Denied:
            pass

    if mode == "include":
        indicators = {
            ind
            for code, inds in objects.items()
            if not requested_code or code == requested_code
            for ind in inds
        }
    if not full:
        indicators &= {
            scope.indicator
            for key, scope in scopes.items()
            if key in allowed and (not requested_code or scope.object_code == requested_code)
        }
        if not indicators or indicator and indicator not in indicators:
            raise Denied()
    elif requested_code and mode == "include" and not indicators:
        raise Denied()
    elif (
        match_object
        and requested_code
        and mode == "all"
        and not any(
            scope.object_code == requested_code
            and (indicator is None or scope.indicator == indicator)
            for scope in scopes.values()
        )
        and not selection_covers_code(window, job, requested_code)
    ):
        raise Denied()
    return full and not mixed, allowed, indicators


def window_permission(window, job, code=None, indicator=None, *, match_object=False):
    """Use the same evidence authorization for a window and every aggregate of it."""
    if window.disposed or job.disposed or job.product_id != window.product_id:
        raise Denied()
    if not ledger_runs(window.product).filter(window=window, job=job).exists():
        raise Denied()
    if uses_publication_ledger(window.product) and cnemc_jobs.managed(job):
        return project_window(window, job, code, indicator, match_object=match_object)
    if not is_fixture_profile(job):
        raise Denied()
    runs, mixed = window_attempts(window)
    if code and not window.items.filter(run__in=runs, object_code=code).exists():
        if window.expected is None:
            entity, _ = resolve(window.product, code, window.target_end - timedelta(microseconds=1))
            if job.city_id and job.city_id != (
                entity.city_id if window.product.level == "station" else entity.pk
            ):
                raise Denied()
        elif not any(code == row[0] for row in window.expected.values()):
            raise Denied()
    if mixed:
        return (
            False,
            set(window.items.filter(run__in=runs).values_list("item_key", flat=True)),
            None,
        )
    return True, None, None


@transaction.atomic
def read_window(actor_id, window_id, params=None, *, rechecks=None):
    actor(actor_id, "review_observation")
    params = params_once(params or {})
    if set(params) - {"after", "object_code", "indicator", "run", "run_after"}:
        raise Denied("invalid_request")
    try:
        offset = int(params.get("after", "0"))
        run_offset = int(params.get("run_after", "0"))
        if not 0 <= offset <= 1000000 or not 0 <= run_offset <= 1000000:
            raise ValueError
        run_id = UUID(params["run"]) if "run" in params else None
    except ValueError:
        raise Denied("invalid_request") from None
    pid = WorkWindow.objects.filter(pk=window_id).values_list("product_id", flat=True).first()
    product = locked_product(pid)
    window = WorkWindow.objects.get(pk=window_id)
    window.product = product
    if (
        window.disposed
        and fixture_runs(product, include_disposed=True).filter(window=window).exists()
    ):
        # A disposed fixture can report its terminal state, never its former scope or rows.
        return dict(window_id=window.pk, state="disposed", coverage=None)
    visible_runs, mixed = window_attempts(window)
    if run_id and not visible_runs.filter(pk=run_id).exists():
        raise Denied()
    first = visible_runs.select_related("job__city", "job__product").order_by("created_at").first()
    if first is None:
        raise Denied()

    indicator = params.get("indicator")
    requested_code = params.get("object_code")
    if requested_code is not None and not 0 < len(requested_code) <= 100:
        raise Denied("invalid_request")

    def permit(now):
        actor(actor_id, "review_observation")
        return window_permission(window, first.job, requested_code, indicator)

    projection = permit(clock())
    full, allowed, indicators = projection

    def confirm_projection(now):
        if permit(now) != projection:
            raise Denied()

    # A composed read must recheck the exact page it used, under the same product lock.
    if rechecks is not None:
        rechecks.append(confirm_projection)
    if indicator and indicator not in INDICATORS[product.shape]:
        return dict(window_id=window.pk, state="not_applicable", coverage=None)
    coverage, cells = tally(
        window,
        requested_code,
        indicator,
        allowed=allowed,
        full=full,
        indicators=indicators,
    )
    # A mixed batch may survive partial erasure. Never project its original counts or
    # fetch history to a caller who may only see a subset of its item lineage.
    runs = visible_runs.order_by("created_at", "pk")
    runs = runs.filter(pk=run_id) if run_id else runs
    entries = list(
        runs.values(
            "id",
            "reason",
            "predecessor_id",
            "status",
            "attempt",
            "result",
            "error_code",
            "dispatch",
            "deliveries",
            "request_state",
            "created_at",
            "reserved_at",
            "started_at",
            "finished_at",
            "fetched_at",
            "generation",
            "batch_id",
            "manifest_count",
            "next_retry_at",
            *(["endpoint"] if cnemc_jobs.managed(first.job) else []),
        )[run_offset : run_offset + 51]
    )
    keys = sorted(cells)[offset : offset + 51]
    subset = window.items.filter(item_key__in=keys[:50], run__in=visible_runs).order_by("id")
    if mixed:
        for entry in entries:
            # The predecessor and stored result may reflect attempts outside this material.
            entry.update(predecessor_id=None, result="")
    if run_id:
        subset = subset.filter(run_id=run_id)
    details = list(
        subset.values(
            "id",
            "run_id",
            "item_key",
            "object_code",
            "observed_at",
            "indicator",
            "status",
            "accepted",
            "reason",
            batch_id=F("run__batch_id"),
        )[:101]
    )
    for row in details:
        for field in ("object_code", "observed_at", "indicator"):
            del row[field]
    page_items = [item["id"] for item in details[:100]]
    receipts = []
    page_receipts = Receipt.objects.filter(
        collection_item_id__in=page_items, batch_id=F("collection_item__run__batch_id")
    )
    if window.profile == cnemc_jobs.DAY_PROFILE:
        page_receipts = source_receipts(product, page_receipts)
    for receipt in page_receipts.select_related("collection_item").order_by("pk")[:101]:
        entry = dict(
            id=receipt.pk,
            item_id=receipt.collection_item_id,
            batch_id=receipt.batch_id,
            outcome=receipt.outcome,
            revision={
                "type": "city" if receipt.city_revision_id else "station",
                "id": receipt.city_revision_id or receipt.station_revision_id,
            },
        )
        if receipt.collection_metadata:
            from observations.projection import OPTIONAL

            if metadata := {
                name: receipt.collection_metadata[name]
                for name in OPTIONAL
                if name in receipt.collection_metadata
            }:
                entry["metadata"] = metadata
        receipts.append(entry)
    confirm_projection(clock())
    return dict(
        window_id=window.pk,
        product=product.pk,
        synthetic=product.synthetic,
        target_start=window.target_start,
        target_end=window.target_end,
        scope=window.scope_key if full else None,
        profile=window.profile if full else None,
        roster_basis=window.roster_basis if full else "",
        state="disposed"
        if window.disposed
        else "partially_authorized"
        if not full
        else "closed"
        if window.closed_at
        else "active"
        if window.owner
        else "open",
        closed_at=window.closed_at if full else None,
        result=window.result if full else None,
        coverage=coverage,
        cells=[dict(item_key=k, **cells[k]) for k in keys[:50]],
        next_after=offset + 50 if len(keys) > 50 else None,
        runs=entries[:50],
        next_run_after=run_offset + 50 if len(entries) > 50 else None,
        items=details[:100],
        items_truncated=len(details) > 100,
        receipts=receipts[:100],
        receipts_truncated=len(receipts) > 100,
    )


@transaction.atomic
def read_run(request, run_id):
    from .services import locked

    params = params_once(request.query_params)
    if set(params) - {"object_code", "indicator", "after"}:
        raise Denied("invalid_request")
    run = locked(run_id)
    session = control.lock_principals(request)
    projection = read_window(request.user.pk, run.window_id, params | {"run": str(run.pk)})
    if projection.get("coverage") is not None:
        projection["quality_issues"] = read_run_issues(run, projection)
    if projection.get("runs") and actor(request.user.pk).has_perm("observations.manage_collection"):
        projection["target"] = dict(
            type="run",
            id=run.pk,
            control_version=run.control_version,
            state=run.status,
            dispatch=run.dispatch,
            request_state=run.request_state,
            owner_present=run.owner is not None,
            reason=run.error_code,
        )
    session.finish(())
    return projection


def management_issue_scope(event, product, key):
    from observations.quality_governance import checks

    if not source_endpoint(product):
        return checks(event, product, key)
    issue_linkage(event)
    if event.product_id != product.pk or (key is not None and key.product_id != product.pk):
        raise Denied()
    run = event.run or getattr(event.batch, "collection_run", None)
    if not (
        run
        and (event.batch_id is None or event.batch_id == run.batch_id)
        and ledger_runs(product).filter(pk=run.pk).exists()
    ):
        raise Denied()
    return key_scope(key) if key else Scope.from_issue(event.scope)


def read_run_issues(run, projection):
    from observations.quality_governance import event_result

    product = run.job.product
    items = {entry["id"] for entry in projection["items"]}
    issues = QualityIssue.objects.filter(run=run, run_item_id__in=items)
    if projection["runs"]:
        issues |= QualityIssue.objects.filter(run=run, run_item__isnull=True)
    result = []
    for issue in issues.select_related("city_key", "station_key").order_by("pk")[:50]:
        key = issue.city_key or issue.station_key
        try:
            scope = management_issue_scope(issue, product, key)
        except Denied:
            continue
        result.append(event_result(issue, product, key, scope))
    return result
