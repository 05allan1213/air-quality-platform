"""Import the Shenzhen open-data city's AQI day projection from a local private file."""

import json
import os
import stat
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

SOURCE = "opendata.shenzhen"
PRODUCT = "city-aqi-daily"
RESOURCE = "29200/01003608"
CITY = "440300000000"
CITY_NAME = "深圳市"
PUBLISHER = "深圳市生态环境局"
PROVIDER = "深圳市政府数据开放平台"
CATALOGUE = "https://opendata.sz.gov.cn/data/dataSet/toDataDetails/29200_01003608"
TERMS = "https://opendata.sz.gov.cn/maintenance/forward/toTermOfService"
ZONE = ZoneInfo("Asia/Shanghai")
DAY = timedelta(days=1)
METADATA = {"source_time", "source_description"}
MAX_INPUT_BYTES = 16_384
MAX_ROWS = 50
GEOGRAPHY = "shenzhen"
PROFILE = "shenzhen-opendata-city-daily-v1"
ATTRIBUTION_PARTS = (PROVIDER, PUBLISHER, CATALOGUE, TERMS)
ATTRIBUTION = " · ".join((*ATTRIBUTION_PARTS, "处理：仅投影深圳市地方日 AQI 与来源等级"))
AUDIT_KIND = "observation_batch"
AUDIT_ACTION = "import_shenzhen_daily"


def read_private_sample(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(source.fileno())
        validation(
            stat.S_ISREG(info.st_mode)
            and info.st_uid == os.geteuid()
            and not info.st_mode & 0o077
            and 0 < info.st_size <= MAX_INPUT_BYTES,
            "private_local_input_required",
        )
        contents = source.read(MAX_INPUT_BYTES + 1)
    validation(0 < len(contents) <= MAX_INPUT_BYTES, "invalid_input_size")
    return contents


def validation(condition, code):
    if not condition:
        raise InvalidSnapshot(code)


class InvalidSnapshot(ValueError):
    pass


def load_sample(contents):
    try:
        return _parse_snapshot(contents)
    except InvalidSnapshot:
        raise
    except (ValueError, KeyError, TypeError, OverflowError):
        raise InvalidSnapshot("invalid_shenzhen_snapshot") from None


def _parse_snapshot(contents):
    sample = json.loads(contents)
    validation(isinstance(sample, dict), "invalid_input")
    validation(
        {
            key: sample.get(key)
            for key in (
                "publisher",
                "source_resource_id",
                "access_classification",
                "catalogue_href",
                "terms_href",
                "source_tz",
                "aqi_standard_basis",
                "http_method",
                "http_status",
            )
        }
        == {
            "publisher": PUBLISHER,
            "source_resource_id": RESOURCE,
            "access_classification": "无条件开放",
            "catalogue_href": CATALOGUE,
            "terms_href": TERMS,
            "source_tz": ZONE.key,
            "aqi_standard_basis": None,
            "http_method": "GET",
            "http_status": 200,
        },
        "unknown_provenance",
    )
    obtained_at = datetime.fromisoformat(sample["obtained_at_utc"])
    validation(
        obtained_at.utcoffset() == timedelta(0) and obtained_at <= datetime.now(UTC),
        "invalid_acquisition_time",
    )
    validation(
        isinstance(sample.get("rows"), list) and 0 < len(sample["rows"]) <= MAX_ROWS,
        "invalid_shenzhen_row_count",
    )
    rows = {}
    for row in sample["rows"]:
        required_fields = {
            "city_source_code",
            "city_source_name",
            "local_report_date",
            "source_monitoring_time",
            "source_update_time",
            "aqi",
            "source_quality_text",
        }
        validation(
            isinstance(row, dict)
            and required_fields <= row.keys() <= required_fields | {"source_primary_pollutant"},
            "invalid_city_row",
        )
        validation(
            (row.get("city_source_code"), row.get("city_source_name")) == (CITY, CITY_NAME),
            "city_scope_mismatch",
        )
        day = date.fromisoformat(row["local_report_date"])
        source_time = datetime.fromisoformat(row["source_monitoring_time"])
        validation(
            row["local_report_date"] == day.isoformat()
            and source_time == datetime.combine(day, time.min)
            and day < obtained_at.astimezone(ZONE).date()
            and day not in rows,
            "invalid_report_day",
        )
        update = datetime.fromisoformat(row["source_update_time"])
        validation(
            update.tzinfo is None
            and source_time <= update <= obtained_at.astimezone(ZONE).replace(tzinfo=None),
            "invalid_source_update_time",
        )
        validation(type(row.get("aqi")) is int and 0 <= row["aqi"] <= 500, "invalid_aqi")
        desc = row.get("source_quality_text")
        validation(
            isinstance(desc, str) and len(desc) <= 200 and (not desc or desc.isprintable()),
            "invalid_source_description",
        )
        rows[day] = row
    return obtained_at, rows


def product_id():
    from observations.models import Product

    return (
        Product.objects.filter(source__namespace=SOURCE, code=PRODUCT)
        .values_list("pk", flat=True)
        .first()
    )


def require_daily_product(product):
    from observations.policy import Denied

    if (
        (product.family, product.shape, product.level, product.synthetic)
        != ("D", "D", "city", False)
        or product.source_timezone != ZONE.key
        or product.source.publisher != PUBLISHER
        or product.evidence != CATALOGUE
        or not all(text in product.attribution for text in ATTRIBUTION_PARTS)
    ):
        raise Denied("product_mismatch")


def import_file(operator_id, path, *, date_from, date_until):
    """Import an authorized city AQI projection through the locked revision service."""
    from accounts.governance import receipt
    from django.db import transaction

    from observations.catalog import resolve
    from observations.models import Batch
    from observations.normalization import BatchContext, ProductProfile, normalize
    from observations.policy import REQUIRED, Denied, Scope, actor, clock, locked_product
    from observations.revisions import (
        Candidate,
        WriteContext,
        apply_observation,
        check,
        finish,
        locate,
    )

    with transaction.atomic():
        actor(operator_id, "import_history")
        if type(date_from) is not date or type(date_until) is not date or date_from >= date_until:
            raise Denied("invalid_declared_dates")
        product = locked_product(product_id())
        require_daily_product(product)
        ctx = WriteContext(
            product,
            operator_id,
            None,
            list(product.usegrant_set.filter(revoked_at__isnull=True)),
            set(),
            issued_at=clock(),
        )
        required_uses = (
            ("acquire_file", {"normalized"}),
            ("process_local", {"normalized"}),
            ("retain_normalized", REQUIRED | METADATA),
        )
        declared = Scope(GEOGRAPHY, CITY, "AQI", date_from, date_until)
        for operation, fields in required_uses:
            check(ctx, operation, declared, fields)
        check(ctx, "retain_normalized", replace(declared, indicator="*"), {"catalog"})
        captured, rows = load_sample(read_private_sample(path))
        if any(not date_from <= day < date_until for day in rows):
            raise Denied("file_outside_declared_dates")
        profile = ProductProfile(
            "D", ZONE.key, "Shenzhen catalogue daily civil date", "local_daily"
        )
        if captured > ctx.issued_at:
            raise Denied("invalid_acquisition_time")
        candidates = []
        for day, row in sorted(rows.items()):
            scope = Scope(GEOGRAPHY, CITY, "AQI", day, day + DAY)
            for operation, fields in required_uses:
                check(ctx, operation, scope, fields)
            datum = normalize(
                profile,
                {
                    "object_code": CITY,
                    "source_time": day.isoformat(),
                    "indicator": "AQI",
                    "raw_value": str(row["aqi"]),
                    "raw_unit": "1",
                    "source_description": row["source_quality_text"],
                },
                BatchContext(captured),
            )
            city, geography = resolve(
                product,
                CITY,
                datum.time.window_start,
                datum.time.window_start,
                datum.time.window_end,
            )
            if (city.name, geography) != (CITY_NAME, GEOGRAPHY):
                raise Denied("city_scope_mismatch")
            # The input has normalized AQI only. Its derived parser fields are not originals.
            datum = replace(datum, raw_value=None, raw_unit=None, row_locator=None)
            candidates.append(Candidate(datum))
        # The product lock serializes captures. Reuse acquisition provenance as the batch key.
        batch, created = Batch.objects.get_or_create(
            product=product,
            profile=PROFILE,
            fetched_at=captured,
            redacted=False,
            defaults={"source_reference_id": product.source_reference_id},
        )
        ctx.batch = batch
        if created:
            for i, candidate in enumerate(candidates, 1):
                apply_observation(ctx, candidate, i)
        else:
            receipts = list(batch.receipts.select_related("city_revision__key").order_by("ordinal"))
            if len(receipts) != len(candidates):
                raise Denied("batch_conflict")
            for candidate, batch_row in zip(candidates, receipts, strict=True):
                _, identity, _ = locate(ctx, candidate)
                datum = candidate.data
                revision = batch_row.city_revision
                if revision is None or (
                    revision.key.city_id,
                    revision.key.local_report_date,
                    revision.value,
                    revision.source_description,
                ) != (
                    identity["city"].pk,
                    datum.time.local_report_date,
                    datum.value,
                    datum.source_description,
                ):
                    raise Denied("batch_conflict")
        finish(ctx)
        if created:
            receipt(
                operator_id,
                {
                    "action": AUDIT_ACTION,
                    "reason_code": "authorized_daily_source_file",
                    "request_id": None,
                },
                AUDIT_KIND,
                batch.pk,
                "absent",
                "imported",
                0,
                1,
                origin="local_management_command",
            )
        return batch, created
