"""Import the publisher's Shenzhen city AQI report-day projection."""

import json
import os
import stat
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, DecimalException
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
MAX_INPUT_BYTES = 16_384
MAX_ROWS = 50
GEOGRAPHY = "shenzhen"
PROFILE = "shenzhen-opendata-city-daily-v1"
ATTRIBUTION_PARTS = (PROVIDER, PUBLISHER, CATALOGUE, TERMS)
ATTRIBUTION = " · ".join((*ATTRIBUTION_PARTS, "处理：仅投影深圳市地方日 AQI 与来源等级"))
AUDIT_KIND = "observation_batch"
AUDIT_ACTION = "import_shenzhen_daily"

DATASET = "shenzhen-city-aqi-daily"
SOURCE_VERSION = "29200-01003608-2026-12-04"
SOURCE_MATERIAL = {
    "dataset": DATASET,
    "version": SOURCE_VERSION,
    "source_url": CATALOGUE,
    "checked_on": date(2026, 12, 4),
    "credit": ATTRIBUTION,
    "use_basis": f"{TERMS} · 第四项（一）1、3、6及（二）2、6",
    "scope": "无条件开放预览。全市地方日 AQI 和来源等级的最小投影，供本地研究与展示。",
    "restrictions": "注明平台与发布者。禁止转让数据资源和未经许可的镜像。资源下线后停止留存和使用。",
}
ORIGIN = "https://opendata.sz.gov.cn"
TABLE = "SZSHQYKQZLRSJ102035_EXQ"
RESOURCE_TITLE = "深圳市市和区域空气质量日数据"
SAMPLE_METADATA = {
    "publisher": PUBLISHER,
    "source_resource_id": RESOURCE,
    "access_classification": "无条件开放",
    "catalogue_href": CATALOGUE,
    "terms_href": TERMS,
    "source_tz": ZONE.key,
    "aqi_standard_basis": None,
    "http_method": "GET",
    "http_status": 200,
}


def is_shenzhen_daily(product):
    return (
        product.source.namespace == SOURCE
        and product.source.publisher == PUBLISHER
        and product.code == PRODUCT
        and (product.family, product.shape, product.level, product.synthetic)
        == ("D", "D", "city", False)
        and product.source_timezone == ZONE.key
        and product.evidence == CATALOGUE
    )


def shenzhen_references(source):
    from .models import SourceReference

    return SourceReference.objects.filter(source=source, **SOURCE_MATERIAL)


def is_shenzhen_import_batch(product, batch):
    return (
        batch is not None
        and is_shenzhen_daily(product)
        and batch.product_id == product.pk
        and batch.profile == PROFILE
        and not batch.redacted
        and batch.source_reference_id is not None
        and shenzhen_references(product.source).filter(pk=batch.source_reference_id).exists()
    )


def shenzhen_receipt_lineage(product):
    from django.db.models import Q

    return Q(
        batch__redacted=False,
        batch__profile=PROFILE,
        batch__source_reference_id__in=shenzhen_references(product.source).values("pk"),
        batch__collection_run__isnull=True,
        collection_item__isnull=True,
        locator__isnull=True,
        city_revision__raw_value__isnull=True,
        city_revision__raw_unit__isnull=True,
        city_revision__key__city__source_id=product.source_id,
        city_revision__key__object_code=CITY,
        city_revision__key__indicator="AQI",
        city_revision__key__report_kind="daily",
        city_revision__key__window_definition="local_daily",
        city_revision__key__standard_series="unknown",
    )


async def preview_request(method, path, limit, *, payload):
    """The publisher serves JSON as UTF-8 text/plain on both fixed preview endpoints."""
    import asyncio

    import httpx
    from collection.adapters.transport import WireError

    method_arguments = {"data" if method == "POST" else "params": payload}
    try:
        async with (
            asyncio.timeout(15),
            httpx.AsyncClient(
                trust_env=False,
                follow_redirects=False,
                verify=True,
                timeout=httpx.Timeout(connect=3, read=5, write=5, pool=1),
            ) as client,
            client.stream(
                method,
                ORIGIN + path,
                headers={"Accept": "application/json, text/plain", "Accept-Encoding": "identity"},
                **method_arguments,
            ) as response,
        ):
            if response.status_code != 200:
                raise WireError("preview_unavailable", responded=True)
            media_type = response.headers.get("Content-Type", "").partition(";")[0].strip().lower()
            if (
                media_type not in {"application/json", "text/plain"}
                or response.headers.get("Content-Encoding", "identity").strip().lower()
                != "identity"
            ):
                raise WireError("invalid_preview_document", responded=True)
            body = bytearray()
            async for chunk in response.aiter_raw():
                if len(body) + len(chunk) > limit:
                    raise WireError("response_too_large", responded=True)
                body.extend(chunk)
            return bytes(body), datetime.now(UTC)
    except (TimeoutError, httpx.TimeoutException):
        raise WireError("timeout") from None
    except httpx.TransportError:
        raise WireError("preview_transport_unavailable") from None


def fetch_preview():
    """Use the publisher's documented preview flow, keeping the response in memory."""
    import asyncio

    catalogue, _ = asyncio.run(
        preview_request(
            "POST",
            "/data/catalog/selectDataCatalogByResId",
            2**17,
            payload={"resId": RESOURCE},
        )
    )
    expected = {
        "resId": RESOURCE,
        "officeName": PUBLISHER,
        "resTitle": RESOURCE_TITLE,
        "openLevelName": SAMPLE_METADATA["access_classification"],
        "sourceTableName": TABLE,
    }
    try:
        entry = json.loads(catalogue)
    except (ValueError, UnicodeError):
        raise InvalidSnapshot("invalid_source_catalogue") from None
    validation(
        isinstance(entry, dict) and all(entry.get(key) == value for key, value in expected.items()),
        "source_catalogue_changed",
    )
    body, captured = asyncio.run(
        preview_request(
            "GET",
            "/data/dataSet/getPreviewData",
            2**18,
            payload={"resId": RESOURCE, "tableName": TABLE},
        )
    )
    try:
        preview = json.loads(body, parse_float=Decimal)
        validation(isinstance(preview, list) and 0 < len(preview) <= MAX_ROWS, "invalid_preview")
        rows = []
        for row in preview:
            validation(isinstance(row, dict), "invalid_preview")
            code, name = row.get("CDBM"), row.get("CDMC")
            if code != CITY and name != CITY_NAME:
                continue
            validation((code, name) == (CITY, CITY_NAME), "city_scope_mismatch")
            aqi = row["AQI"]
            if isinstance(aqi, str) and aqi.isascii() and 1 <= len(aqi) <= 3 and aqi.isdigit():
                aqi = int(aqi)
            validation(
                (type(aqi) is int and 0 <= aqi <= 500)
                or (
                    isinstance(aqi, Decimal)
                    and aqi.is_finite()
                    and 0 <= aqi <= 500
                    and aqi == aqi.to_integral_value()
                ),
                "invalid_aqi",
            )
            rows.append(
                {
                    "city_source_code": code,
                    "city_source_name": name,
                    "local_report_date": datetime.fromisoformat(row["JCSJ"]).date().isoformat(),
                    "source_monitoring_time": row["JCSJ"],
                    "source_update_time": row["UPDATETIME"],
                    "aqi": int(aqi),
                    "source_quality_text": row["KQDJ"],
                }
            )
        sample = SAMPLE_METADATA | {"obtained_at_utc": captured.isoformat(), "rows": rows}
        return _parse_snapshot(sample)
    except InvalidSnapshot:
        raise
    except (KeyError, ValueError, TypeError, OverflowError, DecimalException):
        raise InvalidSnapshot("invalid_preview") from None


def read_private_sample(path):
    if os.name == "nt":
        from runtime_files import StartupError, private_binary

        try:
            contents = private_binary(path, MAX_INPUT_BYTES)
        except (OSError, StartupError):
            raise InvalidSnapshot("private_local_input_required") from None
        validation(contents, "invalid_input_size")
        return contents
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
        return _parse_snapshot(json.loads(contents))
    except InvalidSnapshot:
        raise
    except (ValueError, KeyError, TypeError, OverflowError):
        raise InvalidSnapshot("invalid_shenzhen_snapshot") from None


def _parse_snapshot(sample):
    validation(isinstance(sample, dict), "invalid_input")
    validation(
        all(key in sample and sample[key] == value for key, value in SAMPLE_METADATA.items()),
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


def import_file(operator_id, path, *, date_from, date_until):
    """Import a checked, private copy of the publisher's AQI preview projection."""
    from .policy import Denied, actor

    actor(operator_id, "import_history")
    if type(date_from) is not date or type(date_until) is not date or date_from >= date_until:
        raise Denied("invalid_declared_dates")
    captured, rows = load_sample(read_private_sample(path))
    if any(not date_from <= day < date_until for day in rows):
        raise Denied("file_outside_declared_dates")
    return import_rows(operator_id, captured, rows, reason="verified_daily_source_file")


def import_preview(operator_id):
    from .policy import actor

    actor(operator_id, "import_history")
    captured, rows = fetch_preview()
    return import_rows(operator_id, captured, rows, reason="daily_source_preview")


def import_rows(operator_id, captured, rows, *, reason):
    from accounts.governance import receipt
    from django.db import transaction

    from .models import Batch
    from .normalization import BatchContext, ProductProfile, normalize
    from .policy import Denied, actor, clock
    from .revisions import Candidate, WriteContext, apply_observation, finish
    from .shenzhen_catalog import ensure_city, register_product

    with transaction.atomic():
        actor(operator_id, "import_history")
        issued = clock()
        if captured > issued:
            raise Denied("invalid_acquisition_time")
        product = register_product()
        city = ensure_city(product, sorted(rows))
        profile = ProductProfile(
            "D", ZONE.key, "Shenzhen catalogue daily civil date", "local_daily"
        )
        candidates = []
        for day, row in sorted(rows.items()):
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
            datum = replace(datum, raw_value=None, raw_unit=None, row_locator=None)
            candidates.append(Candidate(datum))
        # The source lock serializes captures. Retain the identity of pre-V4 imports on replay.
        previous = list(
            Batch.objects.filter(
                product=product, profile=PROFILE, fetched_at=captured, redacted=False
            )[:2]
        )
        if len(previous) > 1:
            raise Denied("batch_conflict")
        created = not previous
        batch = (
            previous[0]
            if previous
            else Batch.objects.create(
                product=product,
                profile=PROFILE,
                fetched_at=captured,
                identity=f"capture:{captured.isoformat()}",
                source_reference_id=product.source_reference_id,
            )
        )
        ctx = WriteContext(product, operator_id, batch)
        if created:
            for i, candidate in enumerate(candidates, 1):
                apply_observation(ctx, candidate, i)
        else:
            verify_replay(batch, city, candidates)
        finish(ctx)
        if created:
            receipt(
                operator_id,
                {"action": AUDIT_ACTION, "reason_code": reason, "request_id": None},
                AUDIT_KIND,
                batch.pk,
                "absent",
                "imported",
                0,
                1,
                origin="local_management_command",
            )
        return batch, created


def verify_replay(batch, city, candidates):
    from .policy import Denied

    receipts = list(batch.receipts.select_related("city_revision__key").order_by("ordinal"))
    if len(receipts) != len(candidates):
        raise Denied("batch_conflict")
    for ordinal, (candidate, entry) in enumerate(zip(candidates, receipts, strict=True), 1):
        datum = candidate.data
        revision = entry.city_revision
        if revision is None or (
            entry.ordinal,
            revision.key.city_id,
            revision.key.product_id,
            revision.key.local_report_date,
            revision.value,
            revision.source_description,
        ) != (
            ordinal,
            city.pk,
            batch.product_id,
            datum.time.local_report_date,
            datum.value,
            datum.source_description,
        ):
            raise Denied("batch_conflict")
