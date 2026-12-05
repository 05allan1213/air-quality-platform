"""Exact, authorization-scoped projections. The product lock includes serialization."""

import json
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import F, Q
from django.utils.crypto import salted_hmac
from samples.normalization import Rejected, parse_time

from .catalog import catalog_change_span
from .cnemc_sources import city_report
from .dataset_reads import directory_rows, is_authored_fixture, receipt_credit, uses_batch_source
from .models import (
    Change,
    CityIdentifier,
    QualityIssue,
    SiteEpoch,
    StationIdentifier,
)
from .normalization import DAY, WINDOWS, valid_selector
from .policy import (
    Denied,
    actor,
    locked_product,
)
from .projection import evidence_receipts, metadata, observation_receipts, unique_contributions
from .revisions import key_scope, tables

BEIJING_BATCH_HOUR = datetime(2026, 11, 22, 9, tzinfo=UTC)


def params_once(params):
    if hasattr(params, "getlist") and any(len(params.getlist(k)) != 1 for k in params):
        raise Denied("invalid_request")
    if any(
        not isinstance(value, str) or not value or len(value) > 100 or "*" in value
        for value in params.values()
    ):
        raise Denied("invalid_request")
    return {k: params[k] for k in params}


def pk(value):
    if not value or not value.isascii() or not value.isdecimal() or not 0 < int(value) < 2**63:
        raise Denied("invalid_request")
    return int(value)


def product_space(params):
    product = locked_product(pk(params.pop("product", None)))
    scope = params.pop("scope", None)
    if scope not in {None, "synthetic"}:
        raise Denied("invalid_request")
    if product.synthetic != (scope == "synthetic"):
        raise Denied()
    return product


def exact_version(actor_id, purpose, key, current, fields):
    """Bind an exact public projection to its final, local authorization basis."""
    payload = [
        actor_id,
        purpose,
        key.product_id,
        key.pk,
        current.pk,
        key.qualification_version,
        fields,
    ]
    return salted_hmac(
        "observations.exact.v1", json.dumps(payload, separators=(",", ":")), algorithm="sha256"
    ).hexdigest()


def project_revision(r):
    return dict(
        revision_id=r.pk,
        revision_no=r.revision_no,
        value=str(r.value) if r.value is not None else None,
        unit=r.unit,
        quality=r.quality,
        censor_limit=str(r.limit_value) if r.limit_value is not None else None,
        censor_direction=r.limit_operator,
        source_description=r.source_description,
        **r.provenance,
    )


def historical_beijing_receipt(product, key):
    """The documented 2026-11-22 batch permits only an authenticated exact read."""
    hour = BEIJING_BATCH_HOUR
    if (
        (product.source.namespace, product.code, product.shape, product.synthetic)
        != ("cnemc", "city-live-hour", "C", False)
        or key.object_code != "110000"
        or key.observed_at_utc != hour
        or key.window_definition != "hourly_label_unspecified"
        or key.report_kind != "hourly"
    ):
        return None
    origin = Q(
        batch__source_reference__isnull=True,
        batch__redacted=False,
        batch__fetched_at=F("batch__collection_run__fetched_at"),
        batch__collection_run__id="4592102d-dcf2-4fe0-b8a6-1399c154c2d9",
        batch__collection_run__endpoint="A03",
        batch__collection_run__source_reference__isnull=True,
        batch__collection_run__job__product=product,
        batch__collection_run__job__city_id=key.city_id,
        batch__collection_run__window__product=product,
        batch__collection_run__window__target_start=hour,
        batch__collection_run__window__target_end=hour + timedelta(hours=1),
        batch__collection_run__window__disposed=False,
        batch__collection_run__status="finished",
        batch__collection_run__request_state="responded",
        batch__collection_run__fetched_at=datetime(2026, 11, 22, 9, 30, 19, 647191, UTC),
        collection_item__run_id=F("batch__collection_run__id"),
        collection_item__window_id=F("batch__collection_run__window_id"),
        collection_item__status="accepted",
        collection_item__object_code=key.object_code,
        collection_item__observed_at=hour,
        collection_item__indicator=key.indicator,
        city_revision__kind="initial",
        city_revision__revision_no=1,
        city_revision__raw_value__isnull=True,
        city_revision__raw_unit__isnull=True,
    )
    return (
        unique_contributions(product, origin)
        .filter(
            outcome="first",
            city_revision__key=key,
            city_revision__is_current=True,
            city_revision__candidate=False,
        )
        .select_related("city_revision", "batch")
        .first()
    )


def exact_codes(product, entity_id, stamp, start=None, end=None):
    """Use a documented directory edition for the whole reporting window."""
    if city_report(product) and start and end:
        from collection.report_cities import report_day_items

        daily = (
            report_day_items(product, start, end)
            .filter(report_city_id=entity_id)
            .annotate(code=F("object_code"))
            .values("code")
        )
        if daily.exists():
            return daily
    period_filters = {"active_period__contains": stamp}
    if start is not None and end is not None:
        from psycopg.types.range import Range

        period_filters["active_period__contains"] = Range(start, end, "[)")
    if product.level == "station":
        epochs = SiteEpoch.objects.filter(
            pk=entity_id,
            station__source=product.source,
            city__source=product.source,
            **period_filters,
        )
        codes = StationIdentifier.objects.filter(
            source=product.source,
            station_id__in=directory_rows(product, epochs, station=True).values("station_id"),
            kind="code",
            **period_filters,
        )
        return directory_rows(product, codes, station=True).values("code")
    codes = CityIdentifier.objects.filter(
        source=product.source,
        city_id=entity_id,
        city__source=product.source,
        kind="code",
        **period_filters,
    )
    return directory_rows(product, codes).values("code")


@transaction.atomic
def read_current(actor_id, params, purpose="display"):
    params = params_once(params)
    product = product_space(params)
    if purpose not in {"display", "analyze"}:
        raise Denied()
    actor(actor_id, "review_observation" if purpose == "analyze" else None)
    obs, _, entity, _, _ = tables(product.level)
    anchor = "local_report_date" if params.get("report_kind") == "daily" else "observed_at"
    if set(params) != {
        entity,
        "indicator",
        "report_kind",
        "window_definition",
        "standard_series",
        anchor,
    }:
        raise Denied("invalid_request")
    ident = pk(params[entity])
    ind = params["indicator"]
    window = params["window_definition"]
    if not valid_selector(
        product.shape, ind, window, params["report_kind"], params["standard_series"]
    ):
        raise Denied("invalid_request")
    try:
        if anchor == "observed_at":
            stamp = parse_time(params[anchor])
            condition = {"observed_at_utc": stamp}
            day = stamp.astimezone(ZoneInfo(product.source_timezone)).date()
        else:
            if not DAY.fullmatch(params[anchor]):
                raise Denied("invalid_request")
            day = date.fromisoformat(params[anchor])
            stamp = datetime.combine(day, time.min, ZoneInfo(product.source_timezone)).astimezone(
                UTC
            )
            condition = {anchor: day}
        next_day = day + timedelta(days=1)
        hours, position = WINDOWS[window]
        width = timedelta(hours=hours)
        directory_at = stamp - timedelta(microseconds=1) if position == "right" else stamp
        start, end = None, None
        if position == "right":
            start, end = stamp - width, stamp
        elif position == "left":
            start, end = stamp, stamp + width
        elif position == "date":
            start, end = (
                stamp,
                datetime.combine(next_day, time.min, ZoneInfo(product.source_timezone)).astimezone(
                    UTC
                ),
            )
    except (ValueError, OverflowError, Rejected):
        raise Denied("invalid_request") from None
    if not uses_batch_source(product):
        raise Denied()
    codes = exact_codes(product, ident, directory_at, start, end)
    keys = obs.objects.filter(
        product=product,
        **{entity + "_id": ident},
        source_local_date=day,
        indicator=ind,
        report_kind=params["report_kind"],
        window_definition=window,
        standard_series=params["standard_series"],
        **condition,
    )
    legacy_directory = False
    if not codes.exists():
        # This one old directory predates source editions. It can identify a key,
        # never qualify an ordinary receipt or expose it through another reader.
        if not (
            product.source.namespace == "cnemc"
            and product.code == "city-live-hour"
            and product.shape == "C"
            and product.level == "city"
            and not product.synthetic
            and stamp == BEIJING_BATCH_HOUR
            and CityIdentifier.objects.filter(
                source=product.source,
                city_id=ident,
                city__source=product.source,
                code="110000",
                kind="code",
                source_reference=None,
                active_period__contains=directory_at,
            ).exists()
        ):
            raise Denied()
        legacy_directory = True
        key = keys.filter(object_code="110000").first()
    else:
        key = keys.filter(object_code__in=codes).first()
    results = []
    reason = "no_observation_at_time"
    credit = product.attribution
    receipt = None
    historical_exact = False
    if key:
        revision_fk = tables(product.level)[4]
        if not legacy_directory:
            receipt = (
                observation_receipts(product)
                .filter(
                    **{
                        revision_fk + "__key": key,
                        revision_fk + "__is_current": True,
                        revision_fk + "__candidate": False,
                    }
                )
                .select_related(revision_fk, "batch__source_reference")
                .first()
            )
        if receipt is None:
            if purpose == "display":
                receipt = historical_beijing_receipt(product, key)
                historical_exact = receipt is not None
        if receipt is None:
            key = None
        elif not historical_exact:
            credit = receipt_credit(product, receipt)
    if key and not key.retired:
        current = getattr(receipt, revision_fk)
        if key.disputed:
            reason = "unresolved_dispute"
        elif current and current.quality == "valid" and current.value is not None:
            permitted_metadata = (lambda _: False) if historical_exact else None
            fields = metadata(product, current, receipt, permitted_metadata)
            projected = project_revision(current)
            projected = {
                k: projected[k]
                for k in (
                    "revision_id",
                    "revision_no",
                    "value",
                    "unit",
                    "quality",
                    "censor_limit",
                    "censor_direction",
                )
            }
            projected.update(fields)
            projected["source_time"] = fields["source_time"] or ""
            projected["source_description"] = fields["source_description"] or ""
            results.append(
                dict(
                    **projected,
                    source=product.source.namespace,
                    product=product.pk,
                    synthetic=product.synthetic,
                    indicator=ind,
                    **{entity: ident},
                    observed_at=key.observed_at_utc,
                    local_report_date=key.local_report_date,
                    standard_series=key.standard_series,
                    window_definition=window,
                    attribution=credit,
                )
            )
            reason = None
        elif current:
            reason = current.quality
    if results:
        lineage = [receipt.pk, receipt.batch.source_reference_id, credit]
        if receipt.outcome == "local_mapping_fix":
            lineage.append(receipt.collection_metadata["derived_from_receipt"])
        results[0]["input_version"] = exact_version(actor_id, purpose, key, current, lineage)
    if (
        receipt
        and not historical_exact
        and (
            not observation_receipts(product).filter(pk=receipt.pk).exists()
            or not codes.filter(code=key.object_code).exists()
        )
    ):
        raise Denied()
    actor(actor_id, "review_observation" if purpose == "analyze" else None)
    return dict(
        count=len(results),
        results=results,
        reason=reason,
        attribution=credit,
        rights_attributions=[credit] if receipt else [],
        synthetic=product.synthetic,
    )


def sourced_evidence(product, params, after):
    """Review verified source or mapping evidence and its normalized revision."""
    _, _, _, key_field, revision_field = tables(product.level)
    receipts = evidence_receipts(product).select_related(
        revision_field + "__key", "batch__source_reference"
    )
    by_batch = set(params) == {"batch"}
    if by_batch:
        receipts = receipts.filter(batch_id=pk(params["batch"]))
        order = "pk"
    elif set(params) == {key_field}:
        receipts = receipts.filter(**{revision_field + "__key_id": pk(params[key_field])})
        order = revision_field + "_id"
    else:
        raise Denied("invalid_request")
    first = receipts.order_by("pk").first()
    if first is None:
        raise Denied()
    fetched = list(receipts.filter(**{order + "__gt": after}).order_by(order)[:101])
    page = fetched[:100]

    def normalized(receipt):
        rev = getattr(receipt, revision_field)
        return {
            "revision_id": rev.pk,
            "revision_no": rev.revision_no,
            "value": str(rev.value) if rev.value is not None else None,
            "unit": rev.unit,
            "quality": rev.quality,
            "censor_limit": str(rev.limit_value) if rev.limit_value is not None else None,
            "censor_direction": rev.limit_operator,
            "current": rev.is_current,
            "candidate": rev.candidate,
            "kind": rev.kind,
            "rule": rev.rule_version,
            **metadata(product, rev, receipt),
        }

    # A receipt is not enough if the issue contradicts its batch, key or collection run.
    issues = QualityIssue.objects.filter(
        Q(batch__isnull=True) | Q(batch_id=F("receipt__batch_id")),
        Q(**{key_field + "__isnull": True})
        | Q(**{key_field + "_id": F(f"receipt__{revision_field}__key_id")}),
        Q(run__isnull=True) | Q(run_id=F("receipt__batch__collection_run__id")),
        Q(run_item__isnull=True) | Q(run_item_id=F("receipt__collection_item_id")),
        product=product,
        receipt__in=receipts.values("pk"),
        **{"station_key__isnull" if product.level == "city" else "city_key__isnull": True},
    )
    result = {
        "issues": list(issues.order_by("pk").values_list("code", flat=True)[:100]),
        "attribution": receipt_credit(product, first),
        "synthetic": product.synthetic,
        "next_after": getattr(page[-1], order) if len(fetched) > 100 else None,
    }
    if by_batch:
        result.update(
            receipts=[
                {
                    "receipt_id": row.pk,
                    "key_id": getattr(row, revision_field).key_id,
                    "outcome": row.outcome,
                    "revision": normalized(row),
                }
                for row in page
            ],
            fetched_at=first.batch.fetched_at,
            profile=first.batch.profile,
        )
    else:
        result.update(
            revisions=[normalized(row) for row in page],
            receipts=[
                {
                    "batch_id": row.batch_id,
                    "outcome": row.outcome,
                    revision_field + "_id": getattr(row, revision_field + "_id"),
                }
                for row in page
            ],
            disputed=getattr(first, revision_field).key.disputed,
        )
    # A study deadline can pass between SELECTs. Never release a stale page.
    ids = {first.pk, *(row.pk for row in page)}
    if receipts.filter(pk__in=ids).count() != len(ids):
        raise Denied()
    return result


@transaction.atomic
def read_evidence(actor_id, params):
    actor(actor_id, "review_observation")
    params = params_once(params)
    if params.get("scope") == "formal":
        params.pop("scope")
    product = product_space(params)
    after = pk(params.pop("after")) if "after" in params else 0
    if uses_batch_source(product):
        result = sourced_evidence(product, params, after)
        actor(actor_id, "review_observation")
        return result
    raise Denied()


@transaction.atomic
def changes_since(cursor, product_id, scope, actor_id):
    product = locked_product(product_id)
    actor(actor_id, "review_observation")
    if not uses_batch_source(product):
        raise Denied()
    events = []
    rows = (
        Change.objects.filter(product=product, pk__gt=cursor)
        .select_related(
            "catalogchange__identifier",
            "catalogchange__label",
            "catalogchange__epoch__city",
            "catalogchange__epoch__station",
            "city_key__city",
            "station_key__site_epoch__city",
        )
        .order_by("pk")
    )
    for event in rows.iterator():
        key = event.station_key or event.city_key
        directory = None
        if event.kind == "catalog_changed":
            detail = getattr(event, "catalogchange", None)
            if detail is None or scope.indicator != "*":
                continue
            if not is_authored_fixture(product):
                from .catalog_governance import verified_formal_alias_change

                if not verified_formal_alias_change(product, detail):
                    continue
            try:
                cell = catalog_change_span(product, detail)
                if (
                    scope.geography not in ("*", cell.geography)
                    or scope.object_code not in ("*", cell.object_code)
                    or max(scope.start, cell.start) >= min(scope.end, cell.end)
                ):
                    continue
            except Denied:
                continue
            period = detail.label.active_period if detail.label_id else detail.active_period
            directory = {
                "station": detail.epoch.station_id,
                "site_epoch": detail.epoch_id,
                "start": period.lower,
                "end": period.upper,
                "scope": cell.serialize(),
            }
        if key:
            cell = key_scope(key)
            if not (
                scope.geography in ("*", cell.geography)
                and scope.object_code in ("*", cell.object_code)
                and scope.indicator in ("*", cell.indicator)
                and scope.start <= cell.start
                and cell.end <= scope.end
            ):
                continue
            if (
                not observation_receipts(product)
                .filter(**{tables(product.level)[4] + "__key": key})
                .exists()
            ):
                continue
        elif directory is None:
            continue
        events.append(
            dict(
                id=event.pk,
                kind=event.kind,
                key_id=key.pk if key else None,
                qualification=event.qualification_version,
                **({"directory": directory} if directory else {}),
            )
        )
        if len(events) == 100:
            break
    return events
