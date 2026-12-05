"""Authorized workbench discovery and bounded operational trends from the collection ledger."""

from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from accounts.research_session import request_transaction
from django.db.models import Avg, Count, Exists, F, OuterRef, Q, Subquery
from django.db.models.functions import TruncDate
from observations.catalog import resolve
from observations.cnemc_sources import PROFILES
from observations.models import (
    CityIdentifier,
    Product,
    Receipt,
    Source,
    StationIdentifier,
)
from observations.normalization import INDICATORS
from observations.policy import Denied, actor
from observations.quality_governance import product_lock
from observations.queries import pk
from observations.s04_http import decode_cursor, encode_cursor, instant, page_size, params

from . import control
from .admission import is_fixture_product, is_fixture_profile
from .models import Job, RunItem, WorkWindow
from .queries import ledger_runs, tally, uses_publication_ledger, window_attempts, window_permission

TERMINAL = frozenset({"finished", "failed", "paused", "expired", "coalesced"})
BASE_KEYS = {"product", "scope", "page_size", "cursor"}
WINDOW_KEYS = {"job", "object_code", "indicator", "start", "end"}
DAY = timedelta(days=1)
MAX_WINDOWS = 1_440


def link(segment, **query):
    suffix = "?" + urlencode(query) if query else ""
    return f"/api/v1/admin/{segment}/{suffix}"


def selector(request, allowed):
    values = params(request.query_params, allowed)
    if values.get("scope", "formal") not in {"formal", "synthetic"}:
        raise Denied("invalid_request")
    if "object_code" in values and (
        len(values["object_code"]) > 100 or "*" in values["object_code"]
    ):
        raise Denied("invalid_request")
    if "indicator" in values and not any(
        values["indicator"] in fields for fields in INDICATORS.values()
    ):
        raise Denied("invalid_request")
    return values


def days(values, *, required=False):
    if not required and "start" not in values and "end" not in values:
        return None
    try:
        start, end = (date.fromisoformat(values.get(k, "")) for k in ("start", "end"))
        if any(
            d.isoformat() != values[k] or d.year in (1, 9999)
            for d, k in zip((start, end), ("start", "end"), strict=True)
        ):
            raise ValueError
    except ValueError:
        raise Denied("invalid_request") from None
    if start >= end:
        raise Denied("invalid_request")
    if end - start > 30 * DAY:
        raise Denied("query_too_large")
    return start, end


def in_scope(product, values):
    return product.synthetic == (values.get("scope") == "synthetic")


def scope_args(product):
    return {"product": product.pk, "scope": "synthetic" if product.synthetic else "formal"}


def principal(user_id, *, manager=False, diagnose=False):
    user = actor(user_id, "manage_collection" if manager else "review_observation")
    if diagnose and not user.has_perm("accounts.diagnose_operations"):
        raise Denied("permission_denied")
    return user


def projection_page(route, request, values, query, project):
    size = page_size(values)
    binding = {k: v for k, v in values.items() if k != "cursor"} | {"page_size": size}
    cursor = decode_cursor(values.get("cursor"), route, request.user.pk, binding)
    if route == "collection-runs":
        if cursor:
            at = instant(cursor["created"])
            query = query.filter(Q(created_at__lt=at) | Q(created_at=at, pk__lt=cursor["id"]))
        query = query.order_by("-created_at", "-pk")
    else:
        if cursor:
            query = query.filter(pk__lt=cursor["id"])
        query = query.order_by("-pk")
    results = []
    for row in query.iterator(chunk_size=100):
        entry = project(row)
        if entry is not None:
            results.append((row, entry))
            if len(results) > size:
                break
    continuation = None
    if len(results) > size:
        last = results[size - 1][0]
        position = {"id": str(last.pk)}
        if route == "collection-runs":
            position["created"] = last.created_at.isoformat()
        continuation = encode_cursor(route, request.user.pk, binding, position)
    return {
        "results": [entry for _, entry in results[:size]],
        "page": {"page_size": size, "next_cursor": continuation},
    }


def review_window(window, job, values):
    # The numeric job filter must denote a job represented by this business window.
    if window.disposed or job is None:
        raise Denied()
    code, indicator = values.get("object_code"), values.get("indicator")
    if indicator is not None and indicator not in INDICATORS[window.product.shape]:
        raise Denied()
    authorization = window_permission(window, job, code, indicator, match_object=True)
    _, allowed_cells, allowed_indicators = authorization
    if (
        indicator is not None
        and allowed_indicators is not None
        and indicator not in allowed_indicators
    ):
        raise Denied()
    # Managed windows already matched their authorized historical projection.
    if code is not None and allowed_cells is None:
        scope = None
        if mode := window.selection.get("mode"):
            if mode == "include":
                selected = window.selection.get("objects", {}).get(code, ())
                if not selected or indicator is not None and indicator not in selected:
                    raise Denied()
            else:
                scope = True
        elif window.expected is not None:
            if not any(
                row[0] == code and (indicator is None or row[2] == indicator)
                for row in window.expected.values()
            ):
                raise Denied()
        elif job.expected_codes is not None:
            if code not in job.expected_codes:
                raise Denied()
        else:
            scope = True
        if scope:
            entity, _ = resolve(window.product, code, window.target_end - timedelta(microseconds=1))
            if job.city_id and job.city_id != (
                entity.city_id if window.product.level == "station" else entity.pk
            ):
                raise Denied()
        if allowed_indicators is not None and not allowed_indicators:
            raise Denied()
    return authorization


def window_candidates(product, values, window_days):
    windows = WorkWindow.objects.filter(product=product, disposed=False)
    attempts = ledger_runs(product).filter(window_id=OuterRef("pk"))
    windows = windows.filter(Exists(attempts))
    if window_days:
        zone = ZoneInfo(product.source_timezone)
        start, end = (datetime.combine(day, time.min, zone) for day in window_days)
        # The local day containing the end-exclusive window's last instant owns it.
        windows = windows.filter(target_end__gt=start, target_end__lte=end)
    if "job" in values:
        windows = windows.filter(Exists(attempts.filter(job_id=pk(values["job"]))))
    return windows.annotate(
        first_job=Subquery(attempts.order_by("created_at", "pk").values("job_id")[:1])
    )


def selects_product(values):
    product = product_lock(pk(values.get("product")))
    if not in_scope(product, values):
        raise Denied()
    return product


def management_products():
    """List candidates before locking. Row-level reviews still check the actual evidence."""
    fixture = Q(
        source__namespace="s03.fixture", synthetic=True, family="F", contract_version="s03.f.v1"
    )
    current = Q(source_reference__isnull=False, code__in=("city-list-hour", *PROFILES))
    return current | fixture


def locked_job_products(values):
    products = Product.objects.filter(synthetic=values.get("scope") == "synthetic")
    if "product" in values:
        products = products.filter(pk=pk(values["product"]))
    products = products.filter(
        Exists(Job.objects.filter(product_id=OuterRef("pk"), disposed=False))
    ).filter(management_products())
    ids = list(products.order_by("pk").values_list("pk", "source_id"))
    # This is the same source/product/principal lock sequence as collection control.
    list(Source.objects.select_for_update().filter(pk__in={s for _, s in ids}).order_by("pk"))
    return (
        Product.objects.select_for_update(of=("self",))
        .select_related("source")
        .filter(pk__in=[i for i, _ in ids])
        .order_by("pk")
    )


def list_jobs(request):
    values = selector(request, BASE_KEYS)
    with request_transaction():
        principal(request.user.pk, manager=True)
        products = {p.pk: p for p in locked_job_products(values)}
        auth = control.lock_principals(request)
        user = principal(request.user.pk, manager=True)
        rows = Job.objects.filter(product_id__in=products, disposed=False).select_related("city")
        checked = []

        def project(job):
            job.product = products[job.product_id]
            try:
                control.review_job(job, auth.now)
            except Denied:
                return None
            checked.append(job)
            links = {"detail": link(f"collection-jobs/{job.pk}")}
            if user.has_perm("observations.review_observation"):
                query = scope_args(job.product) | {"job": job.pk}
                links.update(
                    windows=link("collection-windows", **query),
                    runs=link("collection-runs", **query),
                )
            return {
                "id": job.pk,
                "product": job.product_id,
                "synthetic": job.product.synthetic,
                "profile": job.profile,
                "state": control.state("job", job),
                "links": links,
            }

        result = projection_page("collection-jobs", request, values, rows, project)
        now = auth.finish(())
        for job in checked:
            control.review_job(job, now)
        return result


def list_activity(request, kind):
    values = selector(request, BASE_KEYS | WINDOW_KEYS | ({"window"} if kind == "runs" else set()))
    route = f"collection-{kind}"
    span = days(values)
    window_id = pk(values["window"]) if "window" in values else None
    pk(values.get("product"))
    selected_job_id = pk(values["job"]) if "job" in values else None
    with request_transaction():
        principal(request.user.pk)
        try:
            product = selects_product(values)
        except Denied as exc:
            if exc.code != "use_denied":
                raise
            auth = control.lock_principals(request)
            principal(request.user.pk)
            result = projection_page(route, request, values, WorkWindow.objects.none(), None)
            auth.finish(())
            return result
        auth = control.lock_principals(request)
        principal(request.user.pk)
        windows = window_candidates(product, values, span)
        if window_id is not None:
            windows = windows.filter(pk=window_id)
        jobs = {row.pk: row for row in Job.objects.filter(product=product).select_related("city")}
        for job in jobs.values():
            job.product = product
        checked = {}

        def project(row):
            run = row if kind == "runs" else None
            window = run.window if run else row
            window.product = product
            job = jobs.get(run.job_id if run else selected_job_id or window.first_job)
            try:
                authorization = review_window(window, job, values)
            except Denied as error:
                if error.code == "invalid_request":
                    raise
                return None
            full = authorization[0]
            checked[(window.pk, job.pk)] = (window, job, authorization)
            query = scope_args(product)
            links = {"quality_issues": link("quality-issues", **query, window=window.pk)}
            if not run:
                links["detail"] = link(
                    f"collection-windows/{window.pk}",
                    **{key: values[key] for key in ("object_code", "indicator") if key in values},
                )
                links["runs"] = link("collection-runs", **query, window=window.pk)
                return {
                    "id": window.pk,
                    "product": product.pk,
                    "synthetic": product.synthetic,
                    "target_start": window.target_start,
                    "target_end": window.target_end,
                    "full_scope": full,
                    "result": window.result if full else None,
                    "links": links,
                }
            links["detail"] = link(f"collection-runs/{run.pk}")
            links["window"] = link(f"collection-windows/{window.pk}")
            links["quality_issues"] = link("quality-issues", **query, run=run.pk)
            return {
                "id": run.pk,
                "window": window.pk,
                "product": product.pk,
                "synthetic": product.synthetic,
                "created_at": run.created_at,
                "status": run.status,
                "dispatch": run.dispatch,
                "result": run.result if full else None,
                "links": links,
            }

        if kind == "runs":
            rows = (
                ledger_runs(product)
                .filter(window_id__in=windows.values("pk"))
                .select_related("window")
            )
            if selected_job_id is not None:
                rows = rows.filter(job_id=selected_job_id)
        else:
            rows = windows
        result = projection_page(route, request, values, rows, project)
        auth.finish(())
        for window, job, before in checked.values():
            if before != review_window(window, job, values):
                raise Denied()
        return result


def timing(sample_count, known_count, average):
    return {
        "sample_count": sample_count,
        "known_count": known_count,
        "mean_seconds": average.total_seconds()
        if average is not None and sample_count == known_count
        else None,
    }


def ratio(num, den):
    return {"numerator": num, "denominator": den, "ratio": num / den if den else None}


def terminal_attempts(product, window_ids, job_id):
    rows = ledger_runs(product).filter(window_id__in=window_ids, status__in=TERMINAL)
    if job_id is not None:
        rows = rows.filter(job_id=job_id)
    queue_valid = Q(started_at__gte=F("created_at"))
    execution_valid = Q(finished_at__gte=F("started_at"))
    scheduled = Q(scheduled_for__isnull=False)
    schedule_valid = scheduled & Q(started_at__isnull=False)
    stats = rows.aggregate(
        total=Count("pk"),
        responded=Count("pk", filter=Q(request_state="responded")),
        queue_known=Count("pk", filter=queue_valid),
        queue_mean=Avg(F("started_at") - F("created_at"), filter=queue_valid),
        execution_known=Count("pk", filter=execution_valid),
        execution_mean=Avg(F("finished_at") - F("started_at"), filter=execution_valid),
        scheduled=Count("pk", filter=scheduled),
        schedule_known=Count("pk", filter=schedule_valid),
        schedule_mean=Avg(F("started_at") - F("scheduled_for"), filter=schedule_valid),
    )
    total = stats["total"]
    return {
        "terminal_attempt_states": dict(
            rows.order_by()
            .values("status")
            .annotate(total=Count("pk"))
            .values_list("status", "total")
        ),
        "response_attempt_rate": ratio(stats["responded"], total),
        "queue_wait": timing(total, stats["queue_known"], stats["queue_mean"]),
        "execution": timing(total, stats["execution_known"], stats["execution_mean"]),
        "schedule_delay": timing(
            stats["scheduled"], stats["schedule_known"], stats["schedule_mean"]
        ),
    }


def bucket(product, day, windows, job_id):
    totals = Counter()
    states = Counter()
    full_windows = []
    for window_id, result, coverage, first in windows:
        if coverage["E"] is None:
            totals["unknown_E_windows"] += 1
        else:
            totals["E"] += coverage["E"]
        totals["O"] += coverage["O"]
        totals["V"] += coverage["V"]
        totals["windows_with_first_observation"] += first
        if result is not None:
            states[result] += 1
            full_windows.append(window_id)
    expected = None if totals["unknown_E_windows"] else totals["E"]
    return {
        "date": day,
        "window_count": len(windows),
        "partially_authorized_windows": len(windows) - len(full_windows),
        "window_results": dict(states),
        "coverage": {
            "E": expected,
            "O": totals["O"],
            "V": totals["V"],
            "unknown_E_windows": totals["unknown_E_windows"],
            "received": ratio(totals["O"], expected),
            "valid": ratio(totals["V"], expected),
        },
        "first_observation_window_rate": ratio(
            totals["windows_with_first_observation"], len(windows)
        ),
        # The collection ledger records fetch time. It does not record trusted publication time.
        "source_publication_delay": None,
        **terminal_attempts(product, full_windows, job_id),
    }


def day_identities(product, day, code, job):
    """Codes whose directory identity and city/epoch overlap this source-local day."""
    zone = ZoneInfo(product.source_timezone)
    period = tuple(datetime.combine(d, time.min, zone) for d in (day, day + DAY))
    common = {"kind": "code", "source_id": product.source_id, "active_period__overlap": period}
    if code is not None:
        common["code"] = code
    if job is not None:
        if job.selection.get("mode") == "include":
            common["code__in"] = list(job.selection["objects"])
        elif not job.selection and job.expected_codes is not None:
            common["code__in"] = job.expected_codes
    if product.level == "city":
        city = "city"
        query = CityIdentifier.objects.all()
        identity = Q()
    else:
        city = "station__siteepoch__city"
        query = StationIdentifier.objects.all()
        # Pairwise overlap of the three half-open intervals proves a common instant.
        identity = Q(
            station__source_id=product.source_id,
            station__siteepoch__active_period__overlap=period,
            active_period__overlap=F("station__siteepoch__active_period"),
        )
    common[city + "__source_id"] = product.source_id
    if job is not None and job.city_id is not None:
        common[city + "_id"] = job.city_id
    rows = query.filter(identity, **common)
    return rows.values_list("code", city + "__geography").distinct().iterator(chunk_size=100)


def permitted_empty_day(product, values, day, job=None):
    fixture = is_fixture_product(product)
    if product.national_publication:
        from observations.national_source import publication_sources

        if not publication_sources(product.source).filter(pk=product.source_reference_id).exists():
            return False
    elif not (fixture or product.current_publication):
        return False
    if job is not None and (
        job.disposed or job.validation_grant_id or fixture and not is_fixture_profile(job)
    ):
        return False
    code, indicator = values.get("object_code"), values.get("indicator")
    fields = INDICATORS[product.shape]
    if indicator is not None:
        if indicator not in fields:
            return False
        fields = (indicator,)

    if job is None and code is None:
        return True
    objects = (
        job.selection.get("objects") if job and job.selection.get("mode") == "include" else None
    )
    for object_code, _ in day_identities(product, day, code, job):
        if objects is None or any(field in objects.get(object_code, ()) for field in fields):
            return True
    return False


def permitted_days(product, values, start, end):
    return any(
        permitted_empty_day(product, values, start + offset * DAY)
        for offset in range((end - start).days)
    )


def write_receipts(product, values, start, end, zone, job):
    from observations.projection import publication_receipts
    from observations.revisions import tables

    fk = tables(product.level)[4]
    stamp = fk + "__created_at"
    attempts = ledger_runs(product)
    if job is not None:
        attempts = attempts.filter(job=job)
    origins = publication_receipts(product).filter(
        Q(outcome="first", **{fk + "__kind": "initial"})
        | Q(outcome="content_changed", **{fk + "__kind": "source_revision"}),
        collection_item__run__in=attempts,
        batch__redacted=False,
        **{
            stamp + "__gte": datetime.combine(start, time.min, zone),
            stamp + "__lt": datetime.combine(end, time.min, zone),
            fk + "__candidate": False,
        },
    )
    for selector in ("object_code", "indicator"):
        if selector in values:
            origins = origins.filter(**{"collection_item__" + selector: values[selector]})
    return origins.annotate(write_day=TruncDate(stamp, tzinfo=zone))


def write_trend(product, values, start, end, selected_job, jobs, auth):
    from .station_write_days import station_write_days

    zone = ZoneInfo(product.source_timezone)

    def bulk_proof():
        return station_write_days(product, values, start, end, zone, MAX_WINDOWS)

    bulk = bulk_proof()
    if bulk is not None and not bulk.review_windows:
        return render_write_days(
            product,
            values,
            start,
            end,
            selected_job,
            auth,
            bulk.totals,
            lambda: bulk_proof() == bulk,
        )
    writes = write_receipts(product, values, start, end, zone, selected_job)
    # Aggregate contributions once; only partial projections need to look back into their cells.
    full_windows = []
    totals = defaultdict(Counter)
    checked = []
    windows = window_candidates(product, values, None)
    if bulk is not None:
        windows = windows.filter(pk__in=bulk.review_windows)
        writes = writes.filter(collection_item__window_id__in=bulk.review_windows)
        for day, counts in bulk.totals.items():
            totals[day].update(counts)
    else:
        windows = windows.filter(pk__in=writes.order_by().values("collection_item__window_id"))

    def accumulate(selected):
        for row in selected.order_by().values("write_day", "outcome").annotate(n=Count("pk")):
            totals[row["write_day"]][row["outcome"]] += row["n"]

    for window in windows.order_by("pk").iterator(chunk_size=100):
        window.product = product
        job = selected_job or jobs.get(window.first_job)
        try:
            authorization = review_window(window, job, values)
        except Denied as exc:
            if exc.code == "invalid_request":
                raise
            continue
        checked.append((window, job, authorization))
        if len(checked) + (len(bulk.proven_windows) if bulk is not None else 0) > MAX_WINDOWS:
            raise Denied("query_too_large")
        full, allowed, indicators = authorization
        if full and (allowed is None or window.selection.get("mode") == "all"):
            full_windows.append(window.pk)
        else:
            visible = writes.filter(collection_item__window=window)
            if allowed is not None:
                visible = visible.filter(collection_item__item_key__in=allowed)
            if indicators is not None:
                visible = visible.filter(collection_item__indicator__in=indicators)
            accumulate(visible)
    accumulate(writes.filter(collection_item__window_id__in=full_windows))
    return render_write_days(
        product,
        values,
        start,
        end,
        selected_job,
        auth,
        totals,
        lambda: (
            (bulk is None or bulk_proof() == bulk)
            and all(before == review_window(window, job, values) for window, job, before in checked)
        ),
    )


def render_write_days(product, values, start, end, selected_job, auth, totals, recheck):
    dates = [start + offset * DAY for offset in range((end - start).days)]
    empty_days = {
        d
        for d in dates
        if d not in totals and permitted_empty_day(product, values, d, selected_job)
    }
    if not totals and not empty_days:
        raise Denied()
    now = auth.finish(())
    if not recheck():
        raise Denied()
    if any(not permitted_empty_day(product, values, d, selected_job) for d in empty_days):
        raise Denied()
    return {
        "product": product.pk,
        "synthetic": product.synthetic,
        "start": start,
        "end": end,
        "bucket_timezone": product.source_timezone,
        "evaluated_at": now,
        "write_anchor": "revision_created_at",
        "write_buckets": [
            {
                "date": d,
                "new_keys": totals.get(d, {}).get("first", 0),
                "source_revisions": totals.get(d, {}).get("content_changed", 0),
            }
            for d in dates
            if d in totals or d in empty_days
        ],
    }


def trends(request):
    values = selector(request, {"product", "scope", "metric"} | WINDOW_KEYS)
    if "metric" in values and values["metric"] != "writes":
        raise Denied("invalid_request")
    start, end = days(values, required=True)
    with request_transaction():
        principal(request.user.pk, diagnose=True)
        product = selects_product(values)
        auth = control.lock_principals(request)
        principal(request.user.pk, diagnose=True)
        zone = ZoneInfo(product.source_timezone)
        jobs = {row.pk: row for row in Job.objects.filter(product=product).select_related("city")}
        for job in jobs.values():
            job.product = product
        selected_job = jobs.get(pk(values["job"])) if "job" in values else None
        if "job" in values and (selected_job is None or selected_job.disposed):
            raise Denied()
        if values.get("metric") == "writes":
            return write_trend(product, values, start, end, selected_job, jobs, auth)
        candidates = window_candidates(product, values, (start, end)).order_by("pk")
        buckets = defaultdict(list)
        checked = []
        supported_code, indicator = values.get("object_code"), values.get("indicator")
        for window in candidates.iterator(chunk_size=100):
            window.product = product
            job = selected_job or jobs.get(window.first_job)
            try:
                authorization = review_window(window, job, values)
            except Denied as error:
                if error.code == "invalid_request":
                    raise
                continue
            checked.append((window, job, authorization))
            if len(checked) > MAX_WINDOWS:
                raise Denied("query_too_large")
            full, allowed, indicators = authorization
            # A full all-mode projection has admitted every item. Passing the entire
            # manifest back as an IN list can add 11k redundant keys per A07 window.
            if full and window.selection.get("mode") == "all":
                allowed = None
            coverage, _ = tally(
                window,
                supported_code,
                indicator,
                allowed=allowed,
                full=False,
                indicators=indicators,
            )
            items = RunItem.objects.filter(
                window=window, accepted=True, run__in=window_attempts(window)[0]
            )
            if supported_code:
                items = items.filter(object_code=supported_code)
            if indicator:
                items = items.filter(indicator=indicator)
            if allowed is not None:
                items = items.filter(item_key__in=allowed)
            origins = Receipt.objects.all()
            if uses_publication_ledger(product):
                from observations.projection import publication_receipts

                origins = publication_receipts(product)
            first = origins.filter(
                collection_item_id__in=items.values("pk"),
                outcome="first",
                batch_id=F("collection_item__run__batch_id"),
            ).exists()
            day = (window.target_end - timedelta(microseconds=1)).astimezone(zone).date()
            buckets[day].append((window.pk, window.result if full else None, coverage, first))
        # An authorized window proves access to its projection. An empty day needs
        # its own right to distinguish a genuine visible zero from an unreadable day.
        dates = [start + offset * DAY for offset in range((end - start).days)]
        empty_days = [
            day
            for day in dates
            if day not in buckets and permitted_empty_day(product, values, day, selected_job)
        ]
        visible_days = buckets.keys() | set(empty_days)
        if not visible_days:
            raise Denied()
        job_id = selected_job.pk if selected_job else None
        rendered = [
            bucket(product, day, buckets.get(day, ()), job_id)
            for day in dates
            if day in visible_days
        ]
        now = auth.finish(())
        for window, job, before in checked:
            if before != review_window(window, job, values):
                raise Denied()
        if any(not permitted_empty_day(product, values, day, selected_job) for day in empty_days):
            raise Denied()
        return {
            "product": product.pk,
            "synthetic": product.synthetic,
            "start": start,
            "end": end,
            "bucket_timezone": product.source_timezone,
            "window_anchor": "target_end_exclusive",
            "write_metric": "writes",
            "evaluated_at": now,
            "buckets": rendered,
        }
