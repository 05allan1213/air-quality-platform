"""Quality event lineage and versioning shared by ingestion and review."""

from datetime import time, timedelta
from zoneinfo import ZoneInfo

from django.db.models import F, Q, TextField, Value
from django.db.models.functions import Concat

from . import authored_fixture
from .models import CandidateClearance, CityObservation, QualityIssue, Receipt
from .policy import Denied

SOURCE_CONFLICTS = frozenset({"same_version_conflict", "unordered_conflict"})
MAPPING_CONFLICTS = frozenset({"mapping_conflict", "mapping_review_required"})
QUALITY_DETAIL = frozenset({"quality_detail"})
FORMAL_MAPPING = "cnemc.aqi.grade.v2"


def formal_mapping(product):
    from .cnemc_sources import endpoint_for

    return not product.synthetic and endpoint_for(product) in {"A03", "A04", "A07"}


def supports_mapping(product):
    return authored_fixture.is_authored_fixture(product) or formal_mapping(product)


def uses_source_lineage(product):
    # Only the authored fixture adapter supports local raw-evidence corrections.
    return not authored_fixture.is_authored_fixture(product)


def quality_runs(product):
    from collection.admission import fixture_runs, is_fixture_product
    from collection.cnemc_jobs import profile_for

    from .cnemc_sources import publication_runs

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
        job__profile=profile_for(product),
        executor_id=F("job__executor_id"),
        window__profile=F("job__profile"),
        request_state="responded",
        reserved_at__isnull=False,
    )


def source_receipts(product, rows):
    from .shenzhen_daily import is_shenzhen_daily, shenzhen_receipt_lineage
    from .uci_source import is_uci_product, uci_receipt_lineage

    fk = f"{product.level}_revision__key__"
    rows = rows.filter(batch__product=product, batch__redacted=False, **{fk + "product": product})
    if authored_fixture.is_authored_fixture(product):
        return rows.filter(authored_fixture.receipt_lineage(product))
    if is_shenzhen_daily(product):
        return rows.filter(shenzhen_receipt_lineage(product))
    if is_uci_product(product):
        return rows.filter(uci_receipt_lineage(product))
    if product.level == "city":
        rows = rows.filter(
            ~Q(batch__collection_run__endpoint__in=("A03", "A05", "A06"))
            | Q(city_revision__key__city_id=F("batch__collection_run__job__city_id")),
            city_revision__key__city__source_id=product.source_id,
        )
    elif product.level == "station":
        rows = rows.filter(
            ~Q(batch__collection_run__endpoint="A04")
            | Q(
                station_revision__key__site_epoch__city_id=F("batch__collection_run__job__city_id")
            ),
            station_revision__key__site_epoch__city__source_id=product.source_id,
            station_revision__key__site_epoch__station__source_id=product.source_id,
        )
    time_match = (
        Q(
            collection_item__local_report_date=F(fk + "local_report_date"),
            collection_item__report_city_id=F(fk + "city_id"),
        )
        if product.shape == "D"
        else Q(
            collection_item__observed_at__gte=F("batch__collection_run__window__target_start"),
            collection_item__observed_at__lt=F("batch__collection_run__window__target_end"),
            collection_item__observed_at=F(fk + "observed_at_utc"),
        )
    )
    return rows.filter(
        time_match,
        batch__collection_run__in=quality_runs(product),
        collection_item__status__in=("accepted", "reread"),
        collection_item__run_id=F("batch__collection_run__id"),
        collection_item__window_id=F("batch__collection_run__window_id"),
        collection_item__object_code=F(fk + "object_code"),
        collection_item__indicator=F(fk + "indicator"),
    )


def source_revision(product, revision):
    derived = revision.kind in {"local_mapping_fix", "mapping_conflict"}
    if revision.kind in {"initial", "source_revision"}:
        outcomes = ("first", "content_changed")
        expected = "first" if revision.kind == "initial" else "content_changed"
    elif revision.candidate and revision.kind in SOURCE_CONFLICTS:
        expected = revision.kind
        outcomes = (expected,)
    elif derived and supports_mapping(product):
        expected = revision.kind
        outcomes = (expected, "first", "content_changed")
    else:
        raise Denied()
    # Count contenders before filtering by source; an incompatible contender is ambiguous too.
    rows = Receipt.objects.filter(
        outcome__in=outcomes, **{f"{product.level}_revision_id": revision.pk}
    )
    originals = list(rows[:2])
    if (
        len(originals) != 1
        or originals[0].outcome != expected
        or not _revision_receipts(product, revision, rows).filter(pk=originals[0].pk).exists()
    ):
        raise Denied()
    original = originals[0]
    if derived and authored_fixture.is_authored_fixture(product):
        metadata = original.collection_metadata
        parent = metadata.get("derived_from_receipt") if isinstance(metadata, dict) else None
        fk = f"{product.level}_revision"
        if type(parent) is not int:
            raise Denied()
        proof = (
            Receipt.objects.filter(pk=parent, outcome__in=("first", "content_changed"))
            .select_related(fk + "__key", "batch")
            .first()
        )
        base = getattr(proof, fk, None)
        if (
            base is None
            or base.kind not in {"initial", "source_revision"}
            or source_revision(product, base).pk != parent
            or proof.batch.source_reference_id != original.batch.source_reference_id
            or base.raw_value is None
            or base.raw_value != revision.raw_value
            or base.provenance.get("source_time") != revision.provenance.get("source_time")
            or base.rule_version >= revision.rule_version
            or original.rule_version != revision.rule_version
            or revision.candidate != (revision.kind == "mapping_conflict")
        ):
            raise Denied()
        # A mapping can change the reporting entity, but must keep the original measure and slot.
        fields = (
            "indicator",
            "report_kind",
            "window_definition",
            "standard_series",
            "observed_at_utc",
            "local_report_date",
            "source_local_date",
        )
        if any(getattr(base.key, field) != getattr(revision.key, field) for field in fields):
            raise Denied()
    return original


def _revision_receipts(product, revision, rows):
    if revision.kind == "local_mapping_fix" and formal_mapping(product):
        from .projection import mapping_receipts

        return mapping_receipts(product).filter(pk__in=rows.values("pk"))
    return source_receipts(product, rows)


def source_issue(product, event, key, scope):
    """An event does not acquire authority from its Product's current reference."""
    run = event.run or getattr(event.batch, "collection_run", None)
    if run is not None:
        if not quality_runs(product).filter(pk=run.pk).exists():
            raise Denied()
    elif key is None and not authored_fixture.is_authored_fixture(product):
        # An import error without a safely attributable record is not review evidence.
        raise Denied()
    if key is not None:
        if event.batch_id is None:
            raise Denied()
        rows = Receipt.objects.filter(
            batch_id=event.batch_id, **{f"{product.level}_revision__key": key}
        )
        if event.receipt_id is not None:
            rows = rows.filter(pk=event.receipt_id)
        ids = list(rows.values_list("pk", flat=True)[:2])
        if len(ids) != 1 or not source_receipts(product, rows).filter(pk=ids[0]).exists():
            raise Denied()
        revisions = key.revisions.filter(
            Q(is_current=True) | Q(pk__in=active_candidates(key).values("pk"))
        )
        for revision in revisions:
            source_revision(product, revision)
    elif run is None:
        from .revisions import authored_batch

        if not authored_batch(product, event.batch):
            raise Denied()
    elif event.run_item_id:
        item = event.run_item
        if product.shape == "D":
            day = item.local_report_date
            start = run.window.target_start.astimezone(ZoneInfo(product.source_timezone))
            rolling = run.endpoint == "A06"
            days = 14 if rolling else 1
            if (
                start.time() != time.min
                or day is None
                or not start.date() <= day < start.date() + timedelta(days=days)
                or start + timedelta(days=days) != run.window.target_end
                or rolling
                and item.report_city_id != run.job.city_id
            ):
                raise Denied()
        else:
            if (
                item.observed_at is None
                or not run.window.target_start <= item.observed_at < run.window.target_end
            ):
                raise Denied()
            day = item.observed_at.astimezone(ZoneInfo(product.source_timezone)).date()
        if (scope.object_code, scope.indicator) != (item.object_code, item.indicator) or (
            scope.start,
            scope.end,
        ) != (day, day + timedelta(days=1)):
            raise Denied()
    else:
        from collection.admission import data_scope

        if scope != data_scope(run.job, run.window.target_start, run.window.target_end):
            raise Denied()


def severity(code):
    if code in SOURCE_CONFLICTS | MAPPING_CONFLICTS | {
        "structure_drift",
        "invalid_structure",
        "invalid_payload",
        "identity_window_crossing",
        "identity_unresolved",
    }:
        return "blocking"
    if code in {"late", "duplicate", "outside_target", "outside_roster"}:
        return "info"
    return "warning"


def keyed_issues(key):
    fk = "city_key" if isinstance(key, CityObservation) else "station_key"
    return QualityIssue.objects.filter(product_id=key.product_id, **{fk: key})


def active_candidates(key):
    fk = "city_revision" if isinstance(key, CityObservation) else "station_revision"
    cleared = CandidateClearance.objects.filter(**{f"{fk}__key": key})
    return key.revisions.filter(candidate=True).exclude(pk__in=cleared.values(f"{fk}_id"))


def advance_key_events(key):
    # Retained closed events must also reject stale snapshots and replay with new evidence.
    keyed_issues(key).update(event_version=F("event_version") + 1)


def add_key_issue(key, code, *, batch=None, receipt=None, rule=None):
    fk = "city_key" if isinstance(key, CityObservation) else "station_key"
    issue, _ = QualityIssue.objects.get_or_create(
        product_id=key.product_id,
        **{fk: key},
        code=code,
        resolved_at__isnull=True,
        defaults={
            "batch": batch,
            "receipt": receipt,
            "rule_version": rule,
            "severity": severity(code),
        },
    )
    return issue


def record_run_issue(run, code, scope, *, item=None, batch=None, receipt=None, rule=None):
    """Link only ledger objects from the same actual Run and product."""
    product = run.job.product
    if (
        run.window.product_id != product.pk
        or (item is not None and (item.run_id != run.pk or item.window_id != run.window_id))
        or (batch is not None and (run.batch_id != batch.pk or batch.product_id != product.pk))
        or (
            receipt is not None
            and (
                item is None
                or batch is None
                or receipt.collection_item_id != item.pk
                or receipt.batch_id != batch.pk
            )
        )
    ):
        raise Denied("invalid_issue_lineage")
    if not quality_runs(product).filter(pk=run.pk).exists():
        return None
    row, _ = QualityIssue.objects.get_or_create(
        run=run,
        run_item=item,
        code=code,
        defaults={
            "product": product,
            "scope": scope.serialize(),
            "batch": batch,
            "receipt": receipt,
            "rule_version": rule,
            "severity": severity(code),
        },
    )
    return row


def issue_linkage(event):
    """Fail closed for new cross-table links if an old or inconsistent row is encountered."""
    if event.batch_id and event.batch.product_id != event.product_id:
        raise Denied("use_denied")
    if event.run_id and (
        event.run.job.product_id != event.product_id
        or event.run.window.product_id != event.product_id
        or (event.batch_id and event.run.batch_id != event.batch_id)
    ):
        raise Denied("use_denied")
    if event.run_item_id and (
        event.run_id != event.run_item.run_id or event.run.window_id != event.run_item.window_id
    ):
        raise Denied("use_denied")
    if event.receipt_id:
        revision = event.receipt.city_revision or event.receipt.station_revision
        expected_key = event.city_key_id if event.receipt.city_revision_id else event.station_key_id
        if (
            event.receipt.batch_id != event.batch_id
            or revision.key.product_id != event.product_id
            or (
                event.run_item_id is not None
                and event.receipt.collection_item_id != event.run_item_id
            )
            or (expected_key and revision.key_id != expected_key)
            or (event.city_key_id and not event.receipt.city_revision_id)
            or (event.station_key_id and not event.receipt.station_revision_id)
        ):
            raise Denied("use_denied")


def clear_event_state(key, codes, now):
    keyed_issues(key).filter(code__in=codes).filter(
        Q(resolved_at__isnull=True) | ~Q(status="resolved"),
    ).update(status="resolved", resolved_at=now)
