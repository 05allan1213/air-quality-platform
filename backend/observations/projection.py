"""Project the receipt that produced a revision. Later deliveries are not its lineage."""

from django.db.models import Exists, F, OuterRef, Q, Subquery, TextField
from django.db.models.functions import Cast

from . import authored_fixture
from .dataset_reads import collection_runs, receipt_credit
from .models import Receipt
from .policy import Denied
from .quality_events import SOURCE_CONFLICTS, source_receipts
from .revisions import tables
from .shenzhen_daily import is_shenzhen_daily, shenzhen_receipt_lineage
from .source_status import collection_status
from .uci_source import is_uci_product, uci_receipt_lineage

PROVENANCE = (
    "source_timezone",
    "timezone_basis",
    "window_start",
    "window_end",
    "label_position",
    "standard_basis",
    "standard_evidence",
    "source_published_at",
    "mapping",
    "grade",
    "color",
    "comparable",
    "issue",
)
OPTIONAL = ("source_time", "source_description", "source_grade", "primary_pollutant")


def publication_receipts(product):
    """The single originating receipt and its fixed source version precede any aggregation."""
    fk = tables(product.level)[4]
    if authored_fixture.is_authored_fixture(product):
        return unique_contributions(product, authored_fixture.receipt_lineage(product)).filter(
            Q(outcome="first", **{fk + "__kind": "initial"})
            | Q(outcome="content_changed", **{fk + "__kind": "source_revision"})
        )
    if is_shenzhen_daily(product):
        return unique_contributions(product, shenzhen_receipt_lineage(product))
    if is_uci_product(product):
        return unique_contributions(product, uci_receipt_lineage(product))
    lineage = Q(
        batch__collection_run__in=collection_runs(product),
        collection_item__status__in=("accepted", "reread"),
        collection_item__run_id=F("batch__collection_run__id"),
        collection_item__window_id=F("batch__collection_run__window_id"),
        collection_item__object_code=F(fk + "__key__object_code"),
        collection_item__observed_at=F(fk + "__key__observed_at_utc"),
        collection_item__indicator=F(fk + "__key__indicator"),
    )
    return unique_contributions(product, lineage)


def unique_contributions(product, lineage):
    fk = tables(product.level)[4]
    originals = Receipt.objects.filter(
        outcome__in=("first", "content_changed"),
        **{fk + "__key__product": product, fk + "__kind__in": ("initial", "source_revision")},
    )
    # Look up siblings by the revision FK, including receipts from a different batch/product.
    # Repeated delivery isn't a second producer and cannot change credit or visibility.
    others = Receipt.objects.filter(
        outcome__in=("first", "content_changed"), **{fk: OuterRef(fk)}
    ).exclude(pk=OuterRef("pk"))
    return originals.filter(lineage, ~Exists(others), batch__product=product)


def authored_mapping_receipts(product, *, conflict=False, proof_time=False):
    """Resolve an F mapping from its unique archived contribution."""
    if not authored_fixture.is_authored_fixture(product):
        return Receipt.objects.none()
    fk = tables(product.level)[4]
    key = f"{fk}__key__"
    kind = "mapping_conflict" if conflict else "local_mapping_fix"
    fixed_dimensions = (
        "indicator",
        "report_kind",
        "window_definition",
        "standard_series",
        "source_local_date",
    )
    parent = (
        publication_receipts(product)
        .annotate(receipt_pointer=Cast("pk", TextField()))
        .filter(
            Q(**{key + "observed_at_utc": OuterRef(key + "observed_at_utc")})
            | Q(**{key + "local_report_date": OuterRef(key + "local_report_date")}),
            receipt_pointer=OuterRef("parent_pointer"),
            batch__source_reference_id=OuterRef("batch__source_reference_id"),
            **{
                fk + "__raw_value": OuterRef(fk + "__raw_value"),
                fk + "__provenance__source_time": OuterRef(fk + "__provenance__source_time"),
                fk + "__rule_version__lt": OuterRef(fk + "__rule_version"),
                **{key + field: OuterRef(key + field) for field in fixed_dimensions},
            },
        )
        .order_by()
    )
    others = Receipt.objects.filter(
        outcome__in=(kind, "first", "content_changed"), **{fk: OuterRef(fk)}
    ).exclude(pk=OuterRef("pk"))
    rows = (
        Receipt.objects.filter(
            authored_fixture.receipt_lineage(product),
            outcome=kind,
            rule_version=F(fk + "__rule_version"),
            **{
                fk + "__kind": kind,
                fk + "__candidate": conflict,
                fk + "__raw_value__isnull": False,
            },
        )
        .annotate(parent_pointer=Cast("collection_metadata__derived_from_receipt", TextField()))
        .filter(Exists(parent), ~Exists(others))
    )
    if proof_time:
        rows = rows.annotate(proof_at=Subquery(parent.values("batch__fetched_at")[:1]))
    return rows


def observation_receipts(product):
    """Contributions that can supply an observation, including verified local mappings."""
    origins = publication_receipts(product)
    if not authored_fixture.is_authored_fixture(product):
        return origins
    mappings = authored_mapping_receipts(product)
    return Receipt.objects.filter(Q(pk__in=origins.values("pk")) | Q(pk__in=mappings.values("pk")))


def evidence_receipts(product):
    """Expand review evidence to the single producer of each reviewable candidate."""
    observations = observation_receipts(product)
    fk = tables(product.level)[4]
    duplicates = Receipt.objects.filter(outcome=OuterRef("outcome"), **{fk: OuterRef(fk)}).exclude(
        pk=OuterRef("pk")
    )
    candidates = source_receipts(
        product,
        Receipt.objects.filter(
            ~Exists(duplicates),
            outcome__in=SOURCE_CONFLICTS,
            outcome=F(fk + "__kind"),
            **{fk + "__candidate": True},
        ),
    )
    states = Q(pk__in=observations.values("pk")) | Q(pk__in=candidates.values("pk"))
    if authored_fixture.is_authored_fixture(product):
        mapping_conflicts = authored_mapping_receipts(product, conflict=True)
        states |= Q(pk__in=mapping_conflicts.values("pk"))
    return Receipt.objects.filter(states)


def originals(product, revisions):
    if not revisions:
        return {}
    fk = tables(product.level)[4]
    by_id = {r.pk: r for r in revisions}
    receipts = (
        publication_receipts(product)
        .filter(**{fk + "_id__in": by_id})
        .select_related("batch__collection_run", "batch__source_reference", "collection_item__run")
        .order_by("pk")
    )
    result = {}
    for receipt in receipts:
        rid = getattr(receipt, fk + "_id")
        r = by_id[rid]
        if r.kind not in ("initial", "source_revision"):
            continue
        item = receipt.collection_item
        run = getattr(receipt.batch, "collection_run", None)
        if run or item or product.source.namespace in ("cnemc", "cnemc.fixture"):
            if not (
                run
                and item
                and item.run_id == run.pk
                and run.batch_id == receipt.batch_id
                and item.window_id == run.window_id
                and item.object_code == r.key.object_code
                and item.indicator == r.key.indicator
                and item.observed_at == r.key.observed_at_utc
            ):
                continue
        # Ambiguous attribution is unknown, even if the two receipt texts happen to match.
        result[rid] = None if rid in result else receipt
    mappings = [r.pk for r in revisions if r.kind == "local_mapping_fix"]
    if mappings and authored_fixture.is_authored_fixture(product):
        for receipt in (
            authored_mapping_receipts(product, proof_time=True)
            .filter(**{fk + "_id__in": mappings})
            .select_related("batch__source_reference")
        ):
            result[getattr(receipt, fk + "_id")] = receipt
    return result


def metadata(revision, receipt, permitted=None):
    prov = {key: revision.provenance.get(key) for key in PROVENANCE}
    source = {}
    if receipt is not None:
        if receipt.collection_item_id is None:
            source.update(
                source_time=revision.provenance.get("source_time"),
                source_description=revision.source_description,
            )
        source.update(receipt.collection_metadata or {})
    for field in OPTIONAL:
        prov[field] = source.get(field) if permitted is None or permitted(field) else None
    return prov


def public_rows(ctx, product, revisions):
    original = originals(product, revisions)
    entity = tables(product.level)[2]
    statuses = collection_status(ctx, product, revisions, entity)
    output = []
    for revision in revisions:
        key = revision.key
        entity_id = getattr(key, entity + "_id")
        if key.product_id != product.pk:
            raise Denied()
        receipt = original.get(revision.pk)
        credit = receipt_credit(product, receipt)
        credits = [credit]
        prov = metadata(revision, receipt)
        disputed = key.disputed
        reliable = not disputed and revision.quality == "valid" and revision.value is not None
        if disputed:
            for label in (
                "issue",
                "grade",
                "color",
                "source_grade",
                "source_description",
                "primary_pollutant",
            ):
                prov[label] = None
        if not reliable or key.standard_series == "unknown":
            prov.update(grade=None, color=None, comparable=False)
        output.append(
            dict(
                **prov,
                **{entity: entity_id},
                source=product.source.namespace,
                product=product.pk,
                synthetic=product.synthetic,
                key=key.pk,
                revision=revision.pk,
                qualification_version=key.qualification_version,
                revision_no=revision.revision_no,
                indicator=key.indicator,
                observed_at=key.observed_at_utc,
                source_local_date=key.source_local_date,
                window_definition=key.window_definition,
                report_kind=key.report_kind,
                standard_series=key.standard_series,
                value=str(revision.value) if not disputed and revision.value is not None else None,
                unit=revision.unit,
                quality="disputed" if disputed else revision.quality,
                censor_limit=None
                if disputed or revision.limit_value is None
                else str(revision.limit_value),
                censor_direction="" if disputed else revision.limit_operator,
                fetched_at=getattr(receipt, "proof_at", None) or receipt.batch.fetched_at,
                fetched_at_basis="contributing_batch" if receipt else "unknown",
                age_seconds=int((ctx.now - key.observed_at_utc).total_seconds()),
                freshness="unknown",
                evaluated_at=ctx.now,
                **(
                    {
                        "source_status": "unknown",
                        "source_event": None,
                        "source_event_at": None,
                        "source_status_until": None,
                        "execution_started_at": None,
                    }
                    | statuses.get(key.pk, {})
                ),
                attribution=credit,
                rights_attributions=credits,
            )
        )
    return output
