"""Both observation tables use one ordered, transaction-local revision decision."""

from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from functools import cached_property
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from django.core.signing import BadSignature, Signer
from django.db import transaction
from django.db.models import Max, Q
from django.utils.http import base36_to_int, int_to_base36

from .authored_fixture import is_authored_fixture
from .catalog import resolve
from .models import (
    Batch,
    Change,
    CityObservation,
    CityRevision,
    MappingLink,
    QualityIssue,
    Receipt,
    StagedInput,
    StationObservation,
    StationRevision,
)
from .normalization import INDICATORS, BatchContext, Normalized, ProductProfile, normalize
from .policy import Denied, Scope, actor, clock, locked_product
from .quality_events import (
    MAPPING_CONFLICTS,
    active_candidates,
    add_key_issue,
    advance_key_events,
    clear_event_state,
    keyed_issues,
    severity,
    source_revision,
)


@dataclass(frozen=True)
class Candidate:
    data: Normalized
    token: int | None = None
    scheme: str = ""
    rule: int = 1


@dataclass
class WriteContext:
    product: object
    actor_id: int
    batch: Batch | None
    # Set only after the Writer authorizes a locked Run and source version.
    current_collection_input: bool = False

    @cached_property
    def shenzhen_daily_input(self):
        from .shenzhen_daily import is_shenzhen_import_batch

        return is_shenzhen_import_batch(self.product, self.batch)

    @cached_property
    def normalized_import(self):
        from .uci_source import is_uci_import_batch

        return self.shenzhen_daily_input or is_uci_import_batch(self.product, self.batch)


def tables(level):
    if level == "city":
        return CityObservation, CityRevision, "city", "city_key", "city_revision"
    return StationObservation, StationRevision, "site_epoch", "station_key", "station_revision"


def key_scope(key):
    geography = (
        key.city.geography if isinstance(key, CityObservation) else key.site_epoch.city.geography
    )
    return Scope(
        geography,
        key.object_code,
        key.indicator,
        key.source_local_date,
        key.source_local_date + timedelta(days=1),
    )


def finish(ctx):
    actor(ctx.actor_id, "import_history")
    finish_checks(ctx)


def finish_checks(ctx):
    if not (
        ctx.current_collection_input
        or ctx.normalized_import
        or authored_batch(ctx.product, ctx.batch)
    ):
        raise Denied("source_reference_required")


def authored_batch(product, batch):
    try:
        uid = UUID(batch.identity) if batch else None
    except (AttributeError, TypeError, ValueError):
        return False
    return (
        is_authored_fixture(product)
        and uid is not None
        and uid.version == 4
        and str(uid) == batch.identity
        and batch.product_id == product.pk
        and not batch.redacted
        and batch.profile == product.contract_version
        and batch.source_reference_id == product.source_reference_id
        and not hasattr(batch, "collection_run")
    )


def locate(ctx, candidate, *, for_write=True):
    d, t = candidate.data, candidate.data.time
    p = ctx.product
    if (
        t.source_timezone != p.source_timezone
        or d.indicator not in INDICATORS[p.shape]
        or (p.shape == "D") != (t.report_kind == "daily")
    ):
        raise Denied("product_mismatch")
    if candidate.token is not None and (
        not is_authored_fixture(p)
        or candidate.scheme != "sequence"
        or type(candidate.token) is not int
        or not 0 <= candidate.token <= 2**63 - 1
    ):
        raise Denied("untrusted_version")
    if candidate.rule < 1:
        raise Denied("invalid_rule")
    entity, _ = resolve(
        p,
        d.object_code,
        t.observed_at_utc or t.window_start,
        t.window_start,
        t.window_end,
        for_write=for_write,
    )
    finish_checks(ctx)
    raw = authored_batch(p, ctx.batch)
    obs, _, entity_field, _, _ = tables(p.level)
    identity = dict(
        product=p,
        **{entity_field: entity},
        indicator=d.indicator,
        report_kind=t.report_kind,
        window_definition=t.window_definition,
        standard_series=d.standard_series,
        observed_at_utc=t.observed_at_utc,
        local_report_date=t.local_report_date,
    )
    return obs, identity, raw


def content(d):
    return dict(
        value=d.value,
        unit=d.unit,
        quality=d.quality,
        limit_value=d.censor_limit,
        limit_operator=d.censor_direction,
        source_description=d.source_description,
    )


def provenance(d):
    t = d.time
    return dict(
        source_time=t.source_time,
        source_timezone=t.source_timezone,
        timezone_basis=t.timezone_basis,
        label_position=t.label_position,
        window_start=t.window_start.isoformat() if t.window_start else None,
        window_end=t.window_end.isoformat() if t.window_end else None,
        standard_basis=d.standard_basis,
        standard_evidence=d.standard_evidence,
        grade=d.grade,
        color=d.color,
        comparable=d.comparable,
        issue=d.issue,
        mapping=d.rule_version,
        source_published_at=d.source_published_at.isoformat() if d.source_published_at else None,
    )


def same(rev, d):
    return all(getattr(rev, k) == v for k, v in content(d).items()) and all(
        rev.provenance.get(k) == v
        for k, v in provenance(d).items()
        if k not in {"source_time", "source_published_at", "mapping"}
    )


def append(ctx, key, candidate, raw, kind, *, disputed=False, reason=""):
    d = candidate.data
    rev_model = tables(ctx.product.level)[1]
    number = (key.revisions.aggregate(n=Max("revision_no"))["n"] or 0) + 1
    if not disputed:
        key.revisions.filter(is_current=True).update(is_current=False)
    return rev_model.objects.create(
        key=key,
        revision_no=number,
        is_current=not disputed,
        candidate=disputed,
        kind=kind,
        actor_id=ctx.actor_id,
        reason=reason,
        rule_version=candidate.rule,
        source_token=candidate.token,
        raw_value=d.raw_value if raw else None,
        raw_unit=d.raw_unit if raw else None,
        provenance=provenance(d),
        **content(d),
    )


def emit(product, key, kind):
    return Change.objects.create(
        product=product,
        kind=kind,
        qualification_version=key.qualification_version,
        **{tables(product.level)[3]: key},
    )


def issue(ctx, key, code, *, receipt=None):
    return add_key_issue(
        key,
        code,
        batch=receipt.batch if receipt else ctx.batch,
        receipt=receipt,
        rule=key.rule_floor,
    )


def decide(ctx, key, c, current, raw):
    # Compare order first. Same bytes at an older token are still a late receipt.
    if key.retired or c.rule < key.rule_floor:
        return current, "retired_mapping"
    ordered = c.token is not None and key.watermark is not None and c.scheme == key.trusted_scheme
    if ordered and c.token < key.watermark:
        issue(ctx, key, "late")
        return current, "late"
    newer = ordered and c.token > key.watermark
    if current is None or same(current, c.data):
        if current is None:
            current = append(ctx, key, c, raw, "initial")
            emit(ctx.product, key, "first")
            outcome = "first"
        else:
            outcome = "duplicate"
        if c.token is not None and (key.watermark is None or newer):
            key.watermark, key.trusted_scheme = c.token, c.scheme
            if outcome == "duplicate":
                outcome = "watermark_advanced"
        return current, outcome
    if newer:
        rev = append(ctx, key, c, raw, "source_revision")
        key.watermark = c.token
        emit(ctx.product, key, "content_changed")
        return rev, "content_changed"
    kind = "same_version_conflict" if ordered else "unordered_conflict"
    other = next(
        (
            r
            for r in active_candidates(key).filter(
                source_token=c.token, kind=kind, rule_version=c.rule
            )
            if same(r, c.data)
        ),
        None,
    )
    if other is None:
        other = append(ctx, key, c, raw, kind, disputed=True)
        issue(ctx, key, kind)
    elif raw:
        # A reread of the same candidate cannot be its second producer.
        return other, "duplicate"
    if not key.disputed:
        key.disputed = True
        key.qualification_version += 1
        emit(ctx.product, key, "qualification_changed")
    return other, kind


def apply_observation(ctx, candidate, ordinal):
    """Caller holds the product lock and commits its receipt in this transaction."""
    d = candidate.data
    obs, identity, raw = locate(ctx, candidate)
    key, created = obs.objects.select_for_update().get_or_create(
        **identity,
        defaults={"object_code": d.object_code, "source_local_date": d.time.source_local_date},
    )
    if key.object_code != d.object_code or key.source_local_date != d.time.source_local_date:
        raise Denied("identity_code_conflict")
    current = key.revisions.filter(is_current=True).first()
    if raw and not created:
        if current is None:
            raise Denied("unverified_historical_batch")
        source_revision(ctx.product, current)
        for contender in active_candidates(key):
            source_revision(ctx.product, contender)
    new, outcome = decide(ctx, key, candidate, current, raw)
    key.save(update_fields=["trusted_scheme", "watermark", "disputed", "qualification_version"])
    evidence = Receipt.objects.create(
        batch=ctx.batch,
        ordinal=ordinal,
        rule_version=candidate.rule,
        locator=d.row_locator if raw else None,
        outcome=outcome,
        source_token=candidate.token,
        **{tables(ctx.product.level)[4]: new},
    )
    if d.issue and outcome not in {"late", "retired_mapping"}:
        issue(ctx, key, d.issue, receipt=evidence)
    if outcome in {"first", "content_changed", "watermark_advanced"} or (
        new.candidate
        and outcome in {"same_version_conflict", "unordered_conflict"}
        and not Receipt.objects.filter(**{tables(ctx.product.level)[4]: new})
        .exclude(pk=evidence.pk)
        .exists()
    ):
        advance_key_events(key)
    if key.disputed and outcome in {"content_changed", "watermark_advanced"}:
        # A manually closed work item does not resolve the underlying dispute. A new
        # trusted head provides meaningful evidence even when it introduces no candidate.
        if active_candidates(key).filter(kind="same_version_conflict").exists():
            issues = keyed_issues(key).filter(code="same_version_conflict")
            if not issues.filter(resolved_at__isnull=True).exists():
                closed = issues.order_by("-pk").first()
                if closed is not None:
                    closed.status, closed.resolved_at, closed.handler_id = "open", None, None
                    closed.save(update_fields=["status", "resolved_at", "handler"])
    if new.candidate and outcome in {"same_version_conflict", "unordered_conflict"}:
        event = QualityIssue.objects.filter(
            product=ctx.product,
            code=outcome,
            resolved_at__isnull=True,
            **{tables(ctx.product.level)[3]: key},
        ).first()
        if event and event.receipt_id is None and event.batch_id == evidence.batch_id:
            event.receipt = evidence
            event.save(update_fields=["receipt"])
    return key, new, outcome


def fixture_ticket(product_id):
    """Opaque request identity. No source value, digest or user label is signed or retained."""
    issued = int_to_base36(int(clock().timestamp() * 1_000_000))
    return Signer(salt="observations.synthetic.batch").sign(f"{product_id}:{uuid4().hex}:{issued}")


def fixture_identity(product, ticket, profile):
    try:
        scope, key, *issued = Signer(salt="observations.synthetic.batch").unsign(ticket).split(":")
        if len(issued) > 1:
            raise ValueError
        if issued:
            datetime.fromtimestamp(base36_to_int(issued[0]) / 1_000_000, UTC)
        if (
            int(scope) != product.pk
            or UUID(key).version != 4
            or profile != product.contract_version
        ):
            raise ValueError
        return str(UUID(key))
    except (BadSignature, TypeError, ValueError, AttributeError, OverflowError, OSError):
        raise Denied("invalid_batch") from None


def lock_stations(product, candidates, *, additional=()):
    if product.level == "station":
        # Products can share stations. Every writer takes station locks in PK order.
        from .models import Station

        codes = {candidate.data.object_code for candidate in candidates}
        station_ids = Station.objects.filter(
            source=product.source, stationidentifier__kind="code", stationidentifier__code__in=codes
        ).values_list("pk", flat=True)
        list(
            Station.objects.select_for_update()
            .filter(Q(pk__in=station_ids) | Q(pk__in=additional))
            .order_by("pk")
            .values_list("pk", flat=True)
        )


@transaction.atomic
def ingest_batch(actor_id, product_id, identity, profile, candidates, *, stage_id=None):
    product = locked_product(product_id)
    actor(actor_id, "import_history")
    candidates = list(candidates)
    if (
        not candidates
        or len(candidates) > 1152
        or not identity
        or not isinstance(identity, str)
        or len(identity) > 150
        or not profile
        or len(profile) > 100
    ):
        raise Denied("invalid_batch")
    if not is_authored_fixture(product) and not (
        product.family == "H" and product.source.namespace == "uci.501" and product.code == "uci501"
    ):
        raise Denied()
    if product.family == "H":
        from .history import check_import
        from .import_uci import PROFILE, SHA256

        if (profile, identity) != (PROFILE, SHA256):
            raise Denied("invalid_batch")
        now = clock()
        stage = StagedInput.objects.filter(
            pk=stage_id,
            product=product,
            owner_id=actor_id,
            state="claimed",
            created_at__lte=now,
            expires_at__gt=now,
        ).first()
        if stage is None:
            raise Denied("invalid_stage")
        check_import(product, actor_id, stage=stage)
    else:
        if stage_id is not None:
            raise Denied("invalid_stage")
        identity = fixture_identity(product, identity, profile)
    ctx = WriteContext(product, actor_id, None)
    lock_stations(product, candidates)
    batch, created = Batch.objects.get_or_create(
        product=product,
        identity=identity,
        profile=profile,
        defaults={
            "fetched_at": candidates[0].data.fetched_at,
            "source_reference_id": (
                stage.source_reference_id if product.family == "H" else product.source_reference_id
            ),
        },
    )
    ctx.batch = batch
    if product.family == "H" and not ctx.normalized_import:
        # A checksum replay cannot silently change the original batch's provenance.
        raise Denied("unverified_historical_batch")
    finish_checks(ctx)
    for i, c in enumerate(candidates, 1):
        try:
            if created:
                apply_observation(ctx, c, i)
            else:
                locate(ctx, c)
        except Denied as exc:
            if exc.code not in {"identity_unresolved", "identity_window_crossing"}:
                raise
            # Keep only the scoped identifier failure; no observation or raw value is written.
            d = c.data
            scope = Scope(
                "*",
                d.object_code,
                d.indicator,
                d.time.source_local_date,
                d.time.source_local_date + timedelta(days=1),
            )
            QualityIssue.objects.get_or_create(
                product=product,
                batch=batch,
                code=exc.code,
                scope=scope.serialize(),
                severity=severity(exc.code),
                rule_version=c.rule,
            )
    finish(ctx)
    return batch, created


def mapping_time(current):
    """A retained source label, or the unambiguous authorized logical key time."""
    label = current.provenance.get("source_time")
    if label:
        return label
    key = current.key
    if key.local_report_date:
        return key.local_report_date.isoformat()
    return key.observed_at_utc.astimezone(
        ZoneInfo(current.provenance["source_timezone"])
    ).isoformat()


@transaction.atomic
def correct_mapping(
    actor_id, product_id, level, key_id, base_revision, base_watermark, candidate, reason
):
    product = locked_product(product_id)
    actor(actor_id, "review_observation")
    if not is_authored_fixture(product):
        raise Denied("mapping_evidence_mismatch")
    if product.level != level or not reason or len(reason) > 100:
        raise Denied("invalid_correction")
    obs, _, _, _, _ = tables(level)
    # Lock the registered source and target Station set before either logical key.
    # Product lock already serializes observation writes for this product.
    preflight = obs.objects.get(product=product, pk=key_id)
    if level == "station":
        lock_stations(product, [candidate], additional=[preflight.site_epoch.station_id])
    key = obs.objects.select_for_update().get(pk=preflight.pk)
    current = key.revisions.get(is_current=True)
    source = source_revision(product, current)
    ctx = WriteContext(product, actor_id, source.batch)
    if (
        current.pk != base_revision
        or key.watermark != base_watermark
        or key.retired
        or current.raw_value is None
        or candidate.rule <= key.rule_floor
        or candidate.data.raw_value != current.raw_value
    ):
        issue(ctx, key, "mapping_review_required", receipt=source)
        return "mapping_review_required"
    if (
        not product.synthetic
        or candidate.rule != 2
        or candidate.data.indicator != "CO"
        or current.raw_unit is None
    ):
        raise Denied("mapping_evidence_mismatch")
    # Registered F-v2 mapping: the archived source CO field is in µg/m³.
    # The same evidence can be remapped to the operator-identified correct entity.
    data = candidate.data
    profile = ProductProfile(
        product.shape,
        current.provenance["source_timezone"],
        current.provenance["timezone_basis"],
        data.time.window_definition,
        rule_version="f.co.v2",
        allow_naive_label=True,
    )
    recomputed = normalize(
        profile,
        dict(
            object_code=data.object_code,
            source_time=mapping_time(current),
            indicator="CO",
            raw_value=current.raw_value,
            raw_unit="µg/m³",
            source_description=current.source_description,
            row_locator=data.row_locator,
        ),
        BatchContext(data.fetched_at),
    )
    if (
        content(recomputed) != content(data)
        or recomputed.time != data.time
        or candidate.token not in {None, base_watermark}
    ):
        raise Denied("mapping_evidence_mismatch")
    candidate = Candidate(recomputed, base_watermark, key.trusted_scheme, 2)
    _, identity, raw = locate(ctx, candidate)
    target, _ = obs.objects.select_for_update().get_or_create(
        **identity,
        defaults={
            "object_code": candidate.data.object_code,
            "source_local_date": candidate.data.time.source_local_date,
        },
    )
    if target.object_code != candidate.data.object_code:
        raise Denied("identity_code_conflict")
    # A logical time reconstructed from the key is never an original source label.
    corrected = replace(
        recomputed,
        time=replace(
            recomputed.time,
            source_time=current.provenance.get("source_time"),
        ),
    )
    candidate = replace(candidate, data=corrected)
    # A local mapping rule cannot retire or clear an independent upstream conflict.
    source_conflict = active_candidates(key).exclude(kind="mapping_conflict").exists()
    if source_conflict and target.pk != key.pk:
        raise Denied("mapping_evidence_mismatch")
    if target.pk != key.pk:
        existing = target.revisions.filter(is_current=True).first()
        if existing:
            source_revision(product, existing)
        for contender in active_candidates(target):
            source_revision(product, contender)
        if target.disputed or target.retired or target.rule_floor > candidate.rule:
            issue(ctx, key, "mapping_review_required", receipt=source)
            finish_correction(ctx)
            return "mapping_review_required"
        MappingLink.objects.create(
            product=product,
            rule=candidate.rule,
            actor_id=actor_id,
            reason=reason,
            **{level + "_old": key, level + "_new": target},
        )
        if existing and not same(existing, candidate.data):
            mapped = append(
                ctx, target, candidate, raw, "mapping_conflict", disputed=True, reason=reason
            )
            derived = mapping_receipt(ctx, source, mapped, candidate)
            for affected in (target, key):
                if not affected.disputed:
                    affected.disputed = True
                    affected.qualification_version += 1
                    affected.save(update_fields=["disputed", "qualification_version"])
                    emit(product, affected, "qualification_changed")
                issue(
                    ctx,
                    affected,
                    "mapping_conflict",
                    receipt=derived if affected == target else source,
                )
                advance_key_events(affected)
            finish_correction(ctx)
            return "mapping_conflict"
        key.retired = True
        key.qualification_version += 1
        key.save(update_fields=["retired", "qualification_version"])
        emit(product, key, "mapping_retired")
        advance_key_events(key)
        if existing is None:
            target.watermark, target.trusted_scheme = key.watermark, key.trusted_scheme
    mapped = append(ctx, target, candidate, raw, "local_mapping_fix", reason=reason)
    mapping_receipt(ctx, source, mapped, candidate)
    if not source_conflict and not active_candidates(target).exists():
        if target.disputed:
            target.disputed = False
            target.qualification_version += 1
            emit(product, target, "qualification_changed")
        clear_event_state(target, MAPPING_CONFLICTS, clock())
    target.rule_floor = candidate.rule
    target.save()
    advance_key_events(target)
    emit(product, target, "local_mapping_fix")
    finish_correction(ctx)
    return "local_mapping_fix"


def mapping_receipt(ctx, original, revision, candidate):
    # A local rule does not turn a correction into an upstream producer.
    batch = Batch.objects.create(
        product=ctx.product,
        profile=ctx.product.contract_version,
        identity=str(uuid4()),
        fetched_at=candidate.data.fetched_at,
        source_reference_id=original.batch.source_reference_id,
    )
    return Receipt.objects.create(
        batch=batch,
        ordinal=1,
        rule_version=candidate.rule,
        source_token=candidate.token,
        outcome=revision.kind,
        collection_metadata={"derived_from_receipt": original.pk},
        **{tables(ctx.product.level)[4]: revision},
    )


def finish_correction(ctx):
    actor(ctx.actor_id, "review_observation")
    finish_checks(ctx)
