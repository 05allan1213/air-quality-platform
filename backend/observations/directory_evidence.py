"""Maintain code and site periods from an operator-checked independent catalogue document."""

import re
from datetime import UTC, datetime, time, timedelta
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from accounts.governance import receipt, replay
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import Q
from psycopg.types.range import Range

from .authored_fixture import is_authored_fixture
from .catalog import boundary_conflicts
from .catalog_governance import (
    edit_directory,
    impact,
    independent_catalog_rows,
    registered,
    supports_formal_alias,
    timestamp,
)
from .cnemc_sources import beijing_sample
from .models import (
    CityIdentifier,
    CityRevision,
    DirectoryEvidence,
    Product,
    SiteEpoch,
    Source,
    Station,
    StationIdentifier,
)
from .policy import Denied, clock
from .quality_governance import user_permission
from .s04_http import fingerprint

KIND = "directory_evidence"
REASONS = {
    "city_code_change": "documented_city_code_change",
    "relocate": "documented_relocation",
    "reuse_code": "documented_code_reuse",
}
FIELDS = {
    "city_code_change": {"new_code"},
    "relocate": {"epoch", "target", "target_city_code"},
    "reuse_code": {"epoch", "target"},
}


def number(value):
    if type(value) is not int or not 0 < value < 2**63:
        raise Denied("invalid_request")
    return value


def text(value, limit):
    if (
        not isinstance(value, str)
        or not 0 < len(value) <= limit
        or not value.isprintable()
        or value != value.strip()
    ):
        raise Denied("invalid_request")
    return value


def code(value, *, city=False):
    value = text(value, 100)
    if value.startswith("-") or (city and not value.strip("0")):
        raise Denied("invalid_request")
    return value


def normalized(spec):
    base = {"action", "request_id", "product", "identifier", "code", "at", "evidence"}
    if not isinstance(spec, dict) or not isinstance(action := spec.get("action"), str):
        raise Denied("invalid_request")
    if action not in FIELDS or set(spec) != base | FIELDS[action]:
        raise Denied("invalid_request")
    request_id = text(spec["request_id"], 36)
    try:
        if str(UUID(request_id)) != request_id:
            raise ValueError
    except ValueError:
        raise Denied("invalid_request") from None
    if (material := spec["evidence"]) is not None:
        limits = {"publisher": 200, "citation": 500, "statement": 1200}
        if not isinstance(material, dict) or set(material) != set(limits):
            raise Denied("invalid_request")
        material = {key: text(material[key], limit) for key, limit in limits.items()}
    result = dict(
        action=action,
        request_id=request_id,
        product=number(spec["product"]),
        identifier=number(spec["identifier"]),
        code=code(spec["code"], city=action == "city_code_change"),
        at=timestamp(spec["at"]).astimezone(UTC).isoformat(),
        evidence=material,
    )
    if action == "city_code_change":
        result["new_code"] = code(spec["new_code"], city=True)
        if result["code"] == result["new_code"]:
            raise Denied("invalid_request")
    else:
        result.update(epoch=number(spec["epoch"]), target=number(spec["target"]))
        if action == "relocate":
            result["target_city_code"] = code(spec["target_city_code"], city=True)
    return result


def lock_actor(actor_id):
    if not get_user_model().objects.select_for_update().filter(pk=actor_id).first():
        raise Denied("permission_denied")
    user_permission(actor_id, "accounts.manage_catalog")


def supports(product, action):
    if action != "city_code_change":
        return product.level == "station" and (
            is_authored_fixture(product)
            or (supports_formal_alias(product) and product.current_publication)
        )
    return product.level == "city" and (
        is_authored_fixture(product)
        or (
            product.current_publication
            and product.source.namespace == "cnemc"
            and not beijing_sample(product.source_reference)
        )
    )


def city_observation_crosses(old, at):
    lower = at - timedelta(days=2)
    candidates = CityRevision.objects.filter(key__city=old.city, key__object_code=old.code).filter(
        Q(key__observed_at_utc__gte=lower) | Q(key__local_report_date__gte=lower.date())
    )
    for row in candidates.select_related("key__product").iterator():
        if end := row.provenance.get("window_end"):
            boundary = datetime.fromisoformat(end)
            if boundary > at:
                return True
        elif row.key.observed_at_utc is not None:
            if row.key.observed_at_utc >= at:
                return True
        else:
            day_end = datetime.combine(
                row.key.local_report_date + timedelta(days=1),
                time.min,
                ZoneInfo(row.key.product.source_timezone),
            )
            if day_end > at:
                return True
    return False


def edit_city(product, spec, at, marker):
    rows = CityIdentifier.objects.filter(source=product.source, kind="code")
    old = (
        independent_catalog_rows(product, rows)
        .filter(
            pk=spec["identifier"],
            code=spec["code"],
            active_period__contains=at,
            city__source=product.source,
            active_period__startswith__lt=at,
        )
        .exclude(evidence="")
        .first()
    )
    if old is None:
        raise Denied("precondition_conflict")
    period = Range(at, old.active_period.upper, "[)")
    if rows.filter(code=spec["new_code"], active_period__overlap=period).exists():
        raise Denied("catalog_conflict")
    if city_observation_crosses(old, at):
        raise Denied("observation_boundary_conflict")
    old.active_period = Range(old.active_period.lower, at, "[)")
    old.save(update_fields=["active_period"])
    new = CityIdentifier.objects.create(
        source=old.source,
        source_reference=old.source_reference,
        city=old.city,
        code=spec["new_code"],
        active_period=period,
        evidence=marker,
    )
    return dict(
        city=old.city_id,
        old_identifier=old.pk,
        new_identifier=new.pk,
        old_from=old.active_period.lower.isoformat(),
        until=new.active_period.upper.isoformat() if new.active_period.upper else None,
    )


def edit_station(product, spec, at, marker):
    old = (
        independent_catalog_rows(
            product,
            StationIdentifier.objects.filter(
                source=product.source, station__source=product.source, kind="code"
            ),
            station=True,
        )
        .filter(pk=spec["identifier"], code=spec["code"])
        .first()
    )
    if old is None:
        raise Denied("precondition_conflict")
    station_ids = {old.station_id}
    if spec["action"] == "reuse_code":
        target = (
            independent_catalog_rows(
                product, SiteEpoch.objects.filter(station__source=product.source), station=True
            )
            .filter(pk=spec["target"])
            .first()
        )
        if target is None:
            raise Denied("precondition_conflict")
        station_ids.add(target.station_id)
    stations = {
        row.pk: row
        for row in Station.objects.select_for_update().filter(pk__in=station_ids).order_by("pk")
    }
    bound = registered(
        product,
        stations[old.station_id],
        [product.pk, spec["action"], old.pk, spec["at"], spec["target"]],
        material_ref=marker,
        city_code=spec.get("target_city_code"),
    )
    if bound.epoch.pk != spec["epoch"]:
        raise Denied("precondition_conflict")
    if (
        next(
            boundary_conflicts(
                bound.epoch, at, code=old.code if spec["action"] == "reuse_code" else None
            ),
            None,
        )
        is not None
    ):
        raise Denied("observation_boundary_conflict")
    old_period = old.active_period if spec["action"] == "reuse_code" else bound.epoch.active_period
    epoch, identifier, label = edit_directory(bound, spec["action"])
    return dict(
        old_epoch=bound.epoch.pk,
        new_epoch=epoch.pk,
        old_identifier=old.pk,
        new_identifier=identifier.pk,
        old_from=old_period.lower.isoformat(),
        until=bound.period.upper.isoformat() if bound.period.upper else None,
    ), (bound, old, epoch, identifier, label)


def projection(item):
    return {
        "action_id": str(item.action_id),
        "status": item.action.after_state,
        "source": item.product.source.namespace,
        "specification": item.specification,
        "result": item.result,
    }


@transaction.atomic
def record(actor_id, material):
    spec = normalized(material)
    action = spec["action"]
    source_id = (
        Product.objects.filter(pk=spec["product"]).values_list("source_id", flat=True).first()
    )
    source = Source.objects.select_for_update().filter(pk=source_id).first()
    if source is None:
        raise Denied("not_found")
    siblings = list(Product.objects.select_for_update().filter(source=source).order_by("pk"))
    product = next((p for p in siblings if p.pk == spec["product"]), None)
    lock_actor(actor_id)
    if product is None or not supports(product, action):
        raise Denied("directory_evidence_unavailable")
    city_codes = (
        [spec["code"], spec["new_code"]]
        if action == "city_code_change"
        else [spec["target_city_code"]]
        if action == "relocate"
        else []
    )
    if source.namespace == "cnemc" and any(
        re.fullmatch(r"[0-9]{6}", value) is None for value in city_codes
    ):
        raise Denied("invalid_request")
    data = {
        "action": action,
        "request_id": spec["request_id"],
        "reason_code": REASONS[action],
        "expected_version": 0,
    }
    signed = fingerprint(spec)
    if prior := replay(actor_id, data, KIND, spec["identifier"], parameter=signed):
        return projection(prior.directoryevidence)
    # UUID is reserved so the new directory rows can point at their evidence. The
    # receipt and period edits commit together even when exclusion checks fire.
    action_id = uuid4()
    at = datetime.fromisoformat(spec["at"])
    marker = f"catalogue evidence {action_id}"
    station_effect = None
    reason = "directory_evidence_unavailable" if spec["evidence"] is None else None
    if reason is None:
        try:
            with transaction.atomic():
                if action == "city_code_change":
                    result = edit_city(product, spec, at, marker)
                else:
                    result, station_effect = edit_station(product, spec, at, marker)
        except Denied as exc:
            reason = exc.code
        except IntegrityError as exc:
            if getattr(exc.__cause__, "sqlstate", None) != "23P01":
                raise
            reason = "catalog_conflict"
    status = "applied" if reason is None else "mapping_review_required"
    if reason is not None:
        result = {"reason": reason}
    entry = receipt(
        actor_id,
        data,
        KIND,
        spec["identifier"],
        "registered",
        status,
        0,
        1,
        parameter=signed,
        action_id=action_id,
    )
    item = DirectoryEvidence.objects.create(
        action=entry, product=product, specification=spec, result=result
    )
    if station_effect:
        impact(entry, [product], *station_effect, clock())
    return projection(item)


@transaction.atomic
def show(actor_id, action_id):
    lock_actor(actor_id)
    detail = (
        DirectoryEvidence.objects.select_related("action", "product__source")
        .filter(
            action_id=action_id,
            action__actor_id=actor_id,
            action__target_kind=KIND,
        )
        .first()
    )
    if detail is None or not supports(detail.product, detail.action.action):
        raise Denied("not_found")
    return projection(detail)
