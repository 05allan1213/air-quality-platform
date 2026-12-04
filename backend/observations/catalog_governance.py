"""Controlled station directory proposals and committed changes."""

from dataclasses import dataclass
from uuid import UUID

from accounts.governance import command, receipt, replay
from accounts.models import GovernanceAction
from accounts.research_session import SessionCheck, request_transaction
from django.core import signing
from django.db.models import Max, Q
from django.utils.crypto import salted_hmac
from django.utils.dateparse import parse_datetime
from psycopg.types.range import Range

from .authored_fixture import is_authored_fixture
from .catalog import DIRECTORY_RULE, boundary_conflicts, covers, directory_span, relocate
from .cnemc_sources import (
    BEIJING_DATASETS,
    BEIJING_VERSION,
    beijing_sample,
    endpoint_for,
    reference_matches,
)
from .dataset_reads import directory_rows
from .models import (
    CatalogChange,
    Change,
    City,
    CityIdentifier,
    Product,
    Receipt,
    SiteEpoch,
    Source,
    Station,
    StationIdentifier,
)
from .policy import Denied, Scope, actor
from .quality_events import add_key_issue, advance_key_events, source_revision
from .quality_governance import user_permission
from .queries import pk
from .s04_http import fingerprint

PROFILE = DIRECTORY_RULE
FORMAL_ALIAS = "cnemc.directory.alias.v1"
REASONS = {"documented_rename", "documented_relocation", "documented_code_reuse"}
ACTIONS = {"rename", "relocate", "reuse_code"}
FIELDS = {key: {"evidence_ref"} for key in ACTIONS}


def timestamp(value):
    try:
        at = parse_datetime(value)
    except (TypeError, ValueError, OverflowError):
        raise Denied("invalid_request") from None
    if at is None or at.utcoffset() is None or not 1900 <= at.year <= 2200:
        raise Denied("invalid_request")
    return at


def propose(data):
    action = data.get("action")
    if action not in ACTIONS or set(data) != {"product", "action", "identifier", "at", "target"}:
        raise Denied("invalid_request")
    return [
        pk(data["product"]),
        action,
        pk(data["identifier"]),
        timestamp(data["at"]).isoformat(),
        data["target"] if action == "rename" else pk(data["target"]),
    ]


@dataclass(frozen=True)
class BoundDirectory:
    product: Product
    epoch: SiteEpoch
    identifier: StationIdentifier
    period: Range
    target: object
    edition: str
    evidence: str = PROFILE

    def spans(self, product):
        geography = self.epoch.city.geography
        target_geography = (
            self.target.geography
            if isinstance(self.target, City)
            else (self.target.city.geography if isinstance(self.target, SiteEpoch) else geography)
        )
        return [
            directory_span(product, self.identifier.code, geo, self.period)
            for geo in sorted({geography, target_geography})
        ]


def supports_formal_alias(product):
    return (
        not product.synthetic
        and endpoint_for(product) in {"A04", "A07"}
        and product.source_reference_id is not None
        and not beijing_sample(product.source_reference)
    )


def formal_alias_evidence(product, ident, epoch, at, target):
    """The published label may become an alias. The observation proves no move or code reuse."""
    if (
        not supports_formal_alias(product)
        or ident.source_reference_id != product.source_reference_id
        or epoch.source_reference_id != product.source_reference_id
        or target != epoch.name
        or not reference_matches(product, endpoint_for(product), product.source_reference)
    ):
        raise Denied("directory_evidence_unavailable")
    endpoint = endpoint_for(product)
    fields = "Area/Job.city" if endpoint == "A04" else "CityCode/Area"
    evidence = f"{endpoint} StationCode/PositionName + {fields}, run "
    if not ident.evidence.startswith(evidence) or ident.evidence != epoch.location_evidence:
        raise Denied("directory_evidence_unavailable")
    try:
        run_id = UUID(ident.evidence.removeprefix(evidence))
    except ValueError:
        raise Denied("directory_evidence_unavailable") from None
    candidates = Receipt.objects.filter(
        batch__product=product,
        batch__source_reference_id=product.source_reference_id,
        batch__collection_run__id=run_id,
        outcome__in=["first", "content_changed"],
        station_revision__key__site_epoch=epoch,
        station_revision__key__object_code=ident.code,
        station_revision__key__indicator="AQI",
    ).select_related("station_revision")
    if at is not None:
        candidates = candidates.filter(station_revision__key__observed_at_utc=at)
    rows = list(candidates[:2])
    if len(rows) != 1:
        raise Denied("directory_evidence_unavailable")
    original = rows[0]
    try:
        source_revision(product, original.station_revision)
    except Denied:
        raise Denied("directory_evidence_unavailable") from None
    return f"{FORMAL_ALIAS} receipt {original.pk}"


def independent_catalog_rows(product, queryset, *, station=False):
    return directory_rows(product, queryset, station=station).exclude(
        source_reference__version=BEIJING_VERSION, source_reference__dataset__in=BEIJING_DATASETS
    )


def registered(product, station, specification, *, material_ref=None, city_code=None):
    _, action, ident_id, stamp, target_id = specification
    at = timestamp(stamp)
    fixture = is_authored_fixture(product)
    if product.level != "station" or (
        not fixture
        and (not supports_formal_alias(product) or (action != "rename" and not material_ref))
    ):
        raise Denied("directory_evidence_unavailable")
    identifier_rows = StationIdentifier.objects.filter(
        pk=ident_id,
        station=station,
        source=product.source,
        kind="code",
        active_period__contains=at,
    )
    epoch_rows = SiteEpoch.objects.filter(station=station, active_period__contains=at)
    if material_ref:
        identifier_rows = independent_catalog_rows(product, identifier_rows, station=True)
        epoch_rows = independent_catalog_rows(product, epoch_rows, station=True)
    ident = identifier_rows.first()
    old = epoch_rows.select_related("city").first()
    if (
        not ident
        or not ident.evidence
        or not old
        or not old.location_evidence
        or old.city.source_id != product.source_id
        or (
            not material_ref
            and any(
                row.source_reference_id not in {None, product.source_reference_id}
                for row in (ident, old)
            )
        )
    ):
        raise Denied("precondition_conflict")
    upper = [x for x in (old.active_period.upper, ident.active_period.upper) if x is not None]
    period = Range(at, min(upper) if upper else None, "[)")
    evidence = material_ref or PROFILE
    if action == "rename":
        target = target_id
        if (
            not isinstance(target, str)
            or not 1 <= len(target) <= 100
            or not target.isprintable()
            or not target.strip()
        ):
            raise Denied("invalid_request")
        aliases = StationIdentifier.objects.filter(station=station, kind="alias")
        if fixture:
            aliases = aliases.filter(evidence=PROFILE)
        else:
            evidence = formal_alias_evidence(product, ident, old, at, target)
            aliases = aliases.filter(evidence__startswith=FORMAL_ALIAS, source=product.source)
        if aliases.filter(active_period__startswith=at).exists():
            raise Denied("precondition_conflict")
        successor = (
            aliases.filter(active_period__startswith__gt=at)
            .order_by("active_period__startswith")
            .first()
        )
        if successor and (period.upper is None or successor.active_period.lower < period.upper):
            period = Range(at, successor.active_period.lower, "[)")
        target_edition = target
    elif action == "relocate":
        # The existing, independently registered city identifies the new reporting location.
        target = City.objects.filter(pk=target_id, source=product.source).first()
        if not target or at <= old.active_period.lower or period.upper != old.active_period.upper:
            raise Denied("precondition_conflict")
        target_codes = CityIdentifier.objects.filter(
            city=target, source=product.source, kind="code", active_period__contains=period
        ).exclude(evidence="")
        if material_ref:
            target_codes = independent_catalog_rows(product, target_codes.filter(code=city_code))
        else:
            target_codes = target_codes.filter(
                Q(source_reference__isnull=True)
                | Q(source_reference_id=product.source_reference_id)
            )
        target_code = target_codes.order_by("pk").first()
        if target_code is None:
            raise Denied("precondition_conflict")
        target_edition = [
            target.pk,
            target.geography,
            target_code.pk,
            target_code.code,
            target_code.evidence,
            str(target_code.active_period),
            target_code.source_reference_id,
        ]
    else:
        target_rows = SiteEpoch.objects.filter(
            pk=target_id,
            station__source=product.source,
            city__source=product.source,
            active_period__contains=at,
        ).exclude(station=station)
        if material_ref:
            target_rows = independent_catalog_rows(product, target_rows, station=True)
        target = target_rows.select_related("city").first()
        if (
            not target
            or not target.location_evidence
            or (
                not material_ref
                and target.source_reference_id not in {None, product.source_reference_id}
            )
            or at <= ident.active_period.lower
            or (period.upper != ident.active_period.upper)
            or (
                target.active_period.upper is not None
                and (period.upper is None or not covers(target.active_period, at, period.upper))
            )
        ):
            raise Denied("precondition_conflict")
        target_edition = [
            target.pk,
            target.city_id,
            target.city.geography,
            str(target.active_period),
            target.location_evidence,
            target.source_reference_id,
        ]
    edition = fingerprint(
        [
            product.pk,
            product.contract_version,
            product.evidence,
            station.pk,
            ident.pk,
            ident.code,
            ident.evidence,
            str(ident.active_period),
            ident.source_reference_id,
            old.pk,
            old.city_id,
            old.city.geography,
            old.location_evidence,
            str(old.active_period),
            old.source_reference_id,
            target_edition,
            *([] if fixture else [evidence]),
        ]
    )
    return BoundDirectory(product, old, ident, period, target, edition, evidence)


def allowed(product, scopes, now):
    if product.level != "station" or not (
        is_authored_fixture(product) or supports_formal_alias(product)
    ):
        raise Denied("directory_evidence_unavailable")


def decode(token, user_id, station_id):
    if not isinstance(token, str) or len(token) > 2048:
        raise Denied("invalid_request")
    try:
        payload = signing.loads(token, salt=PROFILE, max_age=1800)
    except signing.BadSignature:
        raise Denied("directory_evidence_unavailable") from None
    if payload[:2] != [user_id, station_id]:
        raise Denied("directory_evidence_unavailable")
    return payload


def verified_formal_alias_change(product, detail):
    if not supports_formal_alias(product) or not detail.label_id:
        return False
    label = detail.label
    if label.source_reference_id != product.source_reference_id:
        return False
    try:
        proof = formal_alias_evidence(
            product, detail.identifier, detail.epoch, label.active_period.lower, label.code
        )
    except Denied:
        return False
    return label.kind == "alias" and label.evidence == proof


def impact(record, siblings, bound, before_ident, new_epoch, new_ident, label, now):
    for product in siblings:
        if bound.evidence.startswith(FORMAL_ALIAS) and product.pk != bound.product.pk:
            continue
        try:
            allowed(product, bound.spans(product), now)
        except Denied:
            continue
        for epoch, ident in {(bound.epoch, before_ident), (new_epoch, new_ident)}:
            change = Change.objects.create(product=product, kind="catalog_changed")
            CatalogChange.objects.create(
                change=change,
                action=record,
                epoch=epoch,
                identifier=ident,
                label=label,
                active_period=bound.period,
            )


def edit_directory(bound, action):
    old, ident, period, target = bound.epoch, bound.identifier, bound.period, bound.target
    if action == "rename":
        aliases = StationIdentifier.objects.filter(
            station=old.station, kind="alias", active_period__contains=period.lower
        )
        if bound.evidence == PROFILE:
            aliases = aliases.filter(evidence=PROFILE)
        else:
            aliases = aliases.filter(evidence__startswith=FORMAL_ALIAS, source=ident.source)
        previous = aliases.first()
        if previous:
            previous.active_period = Range(previous.active_period.lower, period.lower, "[)")
            previous.save(update_fields=["active_period"])
        label = StationIdentifier.objects.create(
            station=old.station,
            source=ident.source,
            kind="alias",
            code=target,
            evidence=bound.evidence,
            active_period=period,
            source_reference=bound.product.source_reference,
        )
        return old, ident, label
    if action == "relocate":
        return (
            relocate(
                old.station,
                period.lower,
                city=target,
                name=old.name,
                certainty="confirmed",
                location_evidence=bound.evidence,
                source_reference=bound.product.source_reference,
            ),
            ident,
            None,
        )
    ident.active_period = Range(ident.active_period.lower, period.lower, "[)")
    ident.save(update_fields=["active_period"])
    return (
        target,
        StationIdentifier.objects.create(
            station=target.station,
            source=ident.source,
            kind="code",
            code=ident.code,
            evidence=bound.evidence,
            active_period=period,
            source_reference=bound.product.source_reference,
        ),
        None,
    )


def station_change(request, station_id, *, values=None, data=None):
    actor(request.user.pk, "review_observation")
    if data is None:
        spec = propose(values)
        proof = None
    else:
        data = command(data, ACTIONS, REASONS, extra=FIELDS)
        proof = decode(data["evidence_ref"], request.user.pk, station_id)
        spec = proof[3]
        if data["action"] != spec[1] or data["expected_version"] != proof[2]:
            raise Denied("precondition_conflict")
    with request_transaction():
        source_id = (
            Station.objects.filter(pk=station_id).values_list("source_id", flat=True).first()
        )
        if source_id is None:
            raise Denied("not_found")
        Source.objects.select_for_update().get(pk=source_id)
        siblings = list(
            Product.objects.select_for_update()
            .filter(source_id=source_id, level="station")
            .order_by("pk")
        )
        product = next((p for p in siblings if p.pk == spec[0]), None)
        if product is None:
            raise Denied()
        target_station = (
            SiteEpoch.objects.filter(pk=spec[4], station__source_id=source_id)
            .values_list("station_id", flat=True)
            .first()
            if spec[1] == "reuse_code"
            else None
        )
        stations = {
            s.pk: s
            for s in Station.objects.select_for_update()
            .filter(
                pk__in=[station_id, target_station],
                source_id=source_id,
            )
            .order_by("pk")
        }
        station = stations.get(station_id)
        if station is None:
            raise Denied("not_found")
        auth = SessionCheck(request)
        user_permission(auth.user_id, "accounts.manage_catalog")
        version = (
            GovernanceAction.objects.filter(
                target_kind="station", target=str(station_id)
            ).aggregate(edition=Max("after_version"))["edition"]
            or 0
        )
        if data is not None:
            parameter = salted_hmac(PROFILE, fingerprint(proof), algorithm="sha256").hexdigest()
            previous = replay(auth.user_id, data, "station", station_id, parameter=parameter)
            if previous:
                allowed(product, [Scope.from_issue(s) for s in proof[5]], auth.finish(()))
                if not is_authored_fixture(product):
                    detail = CatalogChange.objects.filter(
                        action=previous, change__product=product
                    ).first()
                    if not detail or not verified_formal_alias_change(product, detail):
                        raise Denied("directory_evidence_unavailable")
                return {
                    "action_id": str(previous.pk),
                    "status": previous.after_state,
                    "version": previous.after_version,
                }
            if version != proof[2]:
                raise Denied("precondition_conflict")
        bound = registered(product, station, spec)
        spans = bound.spans(product)
        allowed(product, spans, auth.now)
        affected = {
            "product": product.pk,
            "synthetic": product.synthetic,
            "scope": [s.serialize() for s in spans],
            "start": bound.period.lower,
            "end": bound.period.upper,
            "query_types": ["observation_detail", "analysis", "analysis_details", "export"],
        }
        if data is None:
            allowed(product, spans, auth.finish(()))
            return {
                "version": version,
                "affected": affected,
                "evidence_ref": signing.dumps(
                    [
                        auth.user_id,
                        station_id,
                        version,
                        spec,
                        bound.edition,
                        [s.serialize() for s in spans],
                    ],
                    salt=PROFILE,
                ),
            }
        if proof[4] != bound.edition:
            raise Denied("precondition_conflict")
        before_ident = bound.identifier
        verb = spec[1]
        conflicts = (
            []
            if verb == "rename"
            else list(
                boundary_conflicts(
                    bound.epoch,
                    bound.period.lower,
                    code=before_ident.code if verb == "reuse_code" else None,
                )
            )
        )
        # A blocked directory edit leaves all historical keys on their original epochs.
        status = "mapping_review_required" if conflicts else "applied"
        if not conflicts:
            new_epoch, new_ident, label = edit_directory(bound, verb)
        record = receipt(
            auth.user_id,
            data,
            "station",
            station_id,
            "registered",
            status,
            version,
            version + 1,
            parameter=parameter,
        )
        now = auth.finish(())
        allowed(product, spans, now)
        if conflicts:
            by_id = {p.pk: p for p in siblings}
            for key in {row.pk: row for row in conflicts}.values():
                owner = by_id[key.product_id]
                if not is_authored_fixture(owner):
                    continue
                try:
                    original = source_revision(owner, key.revisions.get(is_current=True))
                except Denied:
                    continue
                issue = add_key_issue(
                    key,
                    "mapping_review_required",
                    batch=original.batch,
                    receipt=original,
                    rule=key.rule_floor,
                )
                issue.last_action = record
                issue.save(update_fields=["last_action"])
                advance_key_events(key)
        else:
            impact(record, siblings, bound, before_ident, new_epoch, new_ident, label, now)
            affected.update(old_epoch=bound.epoch.pk, new_epoch=new_epoch.pk)
        return {
            "action_id": str(record.pk),
            "status": status,
            "version": version + 1,
            "affected": affected,
        }
