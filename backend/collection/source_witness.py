"""Opt-in, private pre-normalization witnesses for three current source editions."""

import hmac
import json
import logging
import os
import re
import stat
from collections import Counter
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path
from time import perf_counter
from zoneinfo import ZoneInfo

ENV = "AQ_S09_SOURCE_WITNESS_DIR"
SCHEMA = "s09-source-witness-v2"
CANDIDATE_SLOTS = range(1, 4)
POLLUTANTS = ("PM2.5", "PM10", "SO2", "NO2", "CO", "O3")
L = ("AQI", *(f"{name}Level" for name in POLLUTANTS))
CS = ("AQI", *POLLUTANTS)
EDITIONS = {
    "A01": (
        "city-list-hour",
        "L",
        "CNEMC national hourly AQI",
        "local-thesis-facts-v1",
        512,
        2**20,
        L,
    ),
    "A03": (
        "city-live-hour",
        "C",
        "CNEMC city hourly observations",
        "local-thesis-city-v1",
        1,
        2**16,
        CS,
    ),
    "A07": (
        "station-national-hour",
        "S",
        "CNEMC national station hourly observations",
        "local-thesis-stations-v1",
        2048,
        2**21,
        CS,
    ),
}
LOCAL = ZoneInfo("Asia/Shanghai")
HOUR = timedelta(hours=1)
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
DATE = re.compile(r"/Date\((-?\d{1,14})([+-]\d{4})?\)/", re.ASCII)
LABEL = re.compile(r"(\d{4})年(\d{2})月(\d{2})日 (\d{2})时", re.ASCII)
ISO = re.compile(
    r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})?", re.ASCII
)
NUMBER = re.compile(r"-?\d+(?:\.\d+)?", re.ASCII)
CITY = re.compile(r"(?!000000)\d{6}", re.ASCII)
# Separate audit of the application's local screening rules (not regulatory limits).
LOCAL_PEAKS = dict(zip(POLLUTANTS, (1000, 2000, 2000, 2000, 60, 1200), strict=True))
STANDARDS = frozenset(("HJ633-2012", "HJ633-2026"))
STANDARD_BASES = frozenset(("source_stated", "document_inferred"))
MISSING = {"": "missing_empty", "NA": "missing_na", "/": "missing_slash"}
REASONS = {
    "valid_number": {""},
    "valid_zero": {""},
    "suspect_number": {"aqi_outside_range", "source_grade_conflict", "concentration_peak"},
    "suspect_zero": {"aqi_outside_range", "source_grade_conflict"},
    "absent": {"missing_key"},
    "rejected": {"invalid_value", "invalid_grade", "invalid_precision"},
    "missing": {"missing_null", *MISSING.values()},
    "censored": {"left_censored"},
}
MOUNT_ESCAPE = re.compile(r"\\([0-7]{3})")
LOGGER = logging.getLogger(__name__)
INVALID_NUMBER = object()


def eligible(run):
    edition = EDITIONS.get(run.endpoint)
    if (
        not edition
        or run.reason != "scheduled"
        or run.scheduled_for is None
        or run.validation_grant_id
    ):
        return False
    code, shape, dataset, version, *_ = edition
    job, window, ref = run.job, run.window, run.source_reference
    product = job.product
    return (
        not product.synthetic
        and (
            product.source.namespace,
            product.code,
            product.shape,
            product.family,
            product.contract_version,
            product.source_timezone,
        )
        == ("cnemc", code, shape, shape, "cnemc.hour.v1", "Asia/Shanghai")
        and ref is not None
        and (ref.source_id, ref.dataset, ref.version, ref.pk)
        == (product.source_id, dataset, version, product.source_reference_id)
        and not job.validation_grant_id
        and not job.disposed
        and not window.disposed
        and window.selection == {"mode": "all"}
        and window.expected is None
        and window.target_end == window.target_start + HOUR
        and window.target_start <= run.scheduled_for < window.target_end
        and run.fetched_at is not None
        and run.fetched_at >= run.scheduled_for
        and (window.product_id, window.profile) == (product.pk, "cnemc-hour-v1")
        and (job.city_id is not None) == (run.endpoint == "A03")
    )


def utc(value):
    return value.astimezone(UTC).isoformat()


def as_time(text):
    if not isinstance(text, str) or len(text) > 48:
        raise ValueError("unsupported_time")
    if match := DATE.fullmatch(text):
        value = EPOCH + timedelta(milliseconds=int(match[1]))
        if match[2] and value.astimezone(LOCAL).strftime("%z") != match[2]:
            raise ValueError("offset_mismatch")
        return value
    if match := LABEL.fullmatch(text):
        return datetime(*map(int, match.groups()), tzinfo=LOCAL).astimezone(UTC)
    if ISO.fullmatch(text):
        value = datetime.fromisoformat(text)
        if value.tzinfo is None:
            value = value.replace(tzinfo=LOCAL)
        if value.utcoffset() != value.astimezone(LOCAL).utcoffset():
            raise ValueError("offset_mismatch")
        return value.astimezone(UTC)
    raise ValueError("unsupported_time")


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate_keys")
    return result


def json_number(conversion):
    def bounded(text):
        if len(text) <= 32:
            try:
                return conversion(text)
            except InvalidOperation:
                pass
        return INVALID_NUMBER

    return bounded


def no_constant(_):
    raise ValueError("non_json_number")


def identifier(value, shape):
    if type(value) is int:
        value = str(value)
    if (shape is None and (not label_at_source(value) or value.startswith("-"))) or (
        shape is not None and (not isinstance(value, str) or not shape.fullmatch(value))
    ):
        raise ValueError("unverifiable_identity")
    return value


def label_at_source(value):
    return (
        isinstance(value, str)
        and 0 < len(value) <= 100
        and value == value.strip()
        and value.isprintable()
    )


def decimal(value):
    # Canonicalize bounded Decimals without relying on process/global Decimal context.
    digits = value.as_tuple().digits
    exponent = value.as_tuple().exponent
    used = len(digits)
    while used > 1 and not digits[used - 1]:
        used -= 1
    scale = exponent + len(digits) - used
    if value.is_zero():
        return "0"
    if scale < -6 or value.adjusted() > 11:
        raise ValueError("invalid_precision")
    if value < 0:
        raise ValueError("invalid_value")
    return format(Decimal((0, digits[:used], scale)), "f")


def unit(indicator):
    return (
        "1"
        if indicator == "AQI"
        else "grade"
        if indicator.endswith("Level")
        else "mg/m³"
        if indicator == "CO"
        else "µg/m³"
    )


def assessment(config, local_date):
    """Use only the frozen, time-scoped Job assertion; never infer a source standard."""
    if config == {}:
        return "unknown", "unknown"
    if (
        not isinstance(config, dict)
        or set(config) != {"series", "basis", "evidence", "from", "until"}
        or config["series"] not in STANDARDS
        or config["basis"] not in STANDARD_BASES
        or not isinstance(config["evidence"], str)
        or not config["evidence"].strip()
    ):
        raise ValueError("unverifiable_window_standard")
    start, end = date.fromisoformat(config["from"]), date.fromisoformat(config["until"])
    if start >= end:
        raise ValueError("unverifiable_window_standard")
    return (
        (config["series"], config["basis"]) if start <= local_date < end else ("unknown", "unknown")
    )


def grade(value):
    if type(value) in (int, Decimal) and 1 <= value <= 6 and value == int(value):
        return int(value)
    if isinstance(value, str) and value in ("1", "2", "3", "4", "5", "6"):
        return int(value)
    return None


def reading(row, field, series="unknown"):
    wire = field.replace(".", "_")
    if wire not in row:
        return "absent", "missing_key", "", ""
    value = row[wire]
    measure_unit = unit(field)
    if value is None or (isinstance(value, str) and value in MISSING):
        return "missing", "missing_null" if value is None else MISSING[value], measure_unit, ""
    is_text = isinstance(value, str)
    censored = is_text and value.startswith("<") and field not in L
    raw = value[1:] if censored else value
    if is_text and (len(value) > 32 or not NUMBER.fullmatch(raw)):
        return "rejected", "invalid_value", "", ""
    if type(raw) not in (int, Decimal) and not is_text:
        return "rejected", "invalid_value", "", ""
    try:
        if type(raw) is Decimal and raw.is_zero() and raw.adjusted() > 11:
            raise ValueError("invalid_precision")
        n = decimal(Decimal(raw))
        if field == "AQI" and "." in n:
            raise ValueError("invalid_value")
        if field.endswith("Level") and n not in ("1", "2", "3", "4", "5", "6"):
            raise ValueError("invalid_grade")
    except ValueError as exc:
        return "rejected", str(exc), "", ""
    if censored:
        return "censored", "left_censored", measure_unit, n
    reason = ""
    if field == "AQI":
        number = int(n)
        if series == "HJ633-2026" and not 1 <= number <= 500:
            reason = "aqi_outside_range"
        elif series in STANDARDS:
            wire_grade = row.get("AqiLevel")
            qualifier = 1 + sum(number > threshold for threshold in (50, 100, 150, 200, 300))
            if wire_grade not in (None, "") and grade(wire_grade) != qualifier:
                reason = "source_grade_conflict"
    elif field in LOCAL_PEAKS and Decimal(n) > LOCAL_PEAKS[field]:
        reason = "concentration_peak"
    quality = "suspect" if reason else "valid"
    return f"{quality}_{'zero' if n == '0' else 'number'}", reason, measure_unit, n


def packet_cells(endpoint, body, start, target_city="", standard=None):
    *_, max_rows, max_bytes, fields = EDITIONS[endpoint]
    if not 0 < len(body) <= max_bytes:
        raise ValueError("body_size")
    data = json.loads(
        body.decode("utf-8"),
        parse_int=json_number(int),
        parse_float=json_number(Decimal),
        parse_constant=no_constant,
        object_pairs_hook=unique,
    )
    if endpoint == "A03":
        if not isinstance(data, dict):
            raise ValueError("packet_shape")
        data = [data]
    if not isinstance(data, list) or not 0 < len(data) <= max_rows:
        raise ValueError("packet_shape")
    seen = set()
    local_date = start.astimezone(LOCAL).date()
    series, basis = assessment({} if standard is None else standard, local_date)
    for row in data:
        if not isinstance(row, dict) or (
            endpoint != "A07" and {"StationCode", "PositionName"} & row.keys()
        ):
            raise ValueError("row_shape")
        city = identifier(row.get("CityCode"), CITY)
        area = row.get("Area")
        station = row.get("PositionName") if endpoint == "A07" else ""
        if not label_at_source(area) or (endpoint == "A07" and not label_at_source(station)):
            raise ValueError("unsupported_name")
        code = identifier(row.get("StationCode"), None) if endpoint == "A07" else city
        stamp = as_time(row.get("TimePoint"))
        label = row.get("TimePointStr")
        if (
            isinstance(label, str)
            and (ISO.fullmatch(label) or DATE.fullmatch(label) or LABEL.fullmatch(label))
            and as_time(label) != stamp
        ):
            raise ValueError("conflicting_time")
        if code in seen or stamp != start or (endpoint == "A03" and city != target_city):
            raise ValueError("duplicate_or_outside_window")
        seen.add(code)
        for field in fields:
            kind, issue, measure, value = reading(row, field, series)
            accepted = kind not in {"absent", "rejected"}
            field_standard = (series, basis) if field in L else ("not_applicable", "not_applicable")
            label = (city, code, utc(stamp), field, area, station, local_date.isoformat())
            yield (
                *label,
                kind,
                issue,
                measure,
                value,
                *(field_standard if accepted else ("", "")),
                (grade(row.get("AqiLevel")) or 0) if accepted and field == "AQI" else 0,
            )


def summary(endpoint, cells, key, run_id):
    """One HMAC per indicator over sorted cell tuples; store neither tuples nor per-row hashes."""
    fields = EDITIONS[endpoint][-1]
    bins = {field: Counter() for field in fields}
    hashes = {
        field: hmac.new(key, f"{SCHEMA}\0{run_id}\0{endpoint}\0{field}\0".encode(), sha256)
        for field in fields
    }
    sites, cities, seen = set(), set(), set()
    for (
        city,
        code,
        time,
        field,
        area,
        station,
        day,
        kind,
        issue,
        measure_unit,
        value,
        series,
        basis,
        source_grade,
    ) in sorted(cells):
        if (code, time, field) in seen:
            raise ValueError("duplicate_cell")
        seen.add((code, time, field))
        cities.add(city)
        sites.add(code)
        bins[field][kind] += 1
        hashes[field].update(
            json.dumps(
                [
                    city,
                    code,
                    time,
                    area,
                    station,
                    day,
                    kind,
                    issue,
                    measure_unit,
                    value,
                    series,
                    basis,
                    source_grade,
                ],
                ensure_ascii=True,
                separators=(",", ":"),
            ).encode()
            + b"\n"
        )
    return {
        "cities": len(cities),
        "objects": len(sites),
        "fields": {
            field: {"counts": dict(bins[field]), "hmac": hashes[field].hexdigest()}
            for field in fields
        },
    }


def open_ram_directory(path):
    """Select a local tmpfs before opening any candidate; never traverse symlinks."""
    path = Path(path)
    if not path.is_absolute() or ".." in path.parts or path.anchor != "/":
        raise ValueError("unsafe_directory")
    mounts = {}
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        left, right = line.split(" - ", 1)
        point = MOUNT_ESCAPE.sub(lambda match: chr(int(match[1], 8)), left.split()[4])
        mounts.setdefault(Path(point), set()).add(right.split()[0])
    matching = [point for point in mounts if path.is_relative_to(point)]
    if not matching or any(point != path and point.is_relative_to(path) for point in mounts):
        raise ValueError("unsafe_directory")
    root = max(matching, key=lambda point: len(point.parts))
    if mounts[root] != {"tmpfs"}:
        raise ValueError("not_private_tmpfs")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK
    directory = os.open(root, flags)
    try:
        for part in path.relative_to(root).parts:
            child = os.open(part, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        return directory
    except BaseException:
        os.close(directory)
        raise


@contextmanager
def private_directory(path):
    directory = open_ram_directory(path)
    try:
        info = os.fstat(directory)
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError("unsafe_directory")
        fd = os.open("key", os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=directory)
        with os.fdopen(fd, "rb") as source:
            info = os.fstat(source.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.geteuid()
                or info.st_nlink != 1
                or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_size != 32
            ):
                raise ValueError("unsafe_key")
            key = source.read(33)
        if len(key) != 32:
            raise ValueError("invalid_key")
        yield directory, key
    finally:
        os.close(directory)


def capture(path, run, body, target_city):
    """Receipt failure is optional and cannot fail, reschedule, or change a collection Run."""
    try:
        if run.status != "running" or run.request_state != "responded" or not eligible(run):
            return
        with private_directory(path) as (root, key):
            names = []
            for slot in CANDIDATE_SLOTS:
                name = f"{run.endpoint}-{slot}.json"
                try:
                    os.stat(name, dir_fd=root, follow_symlinks=False)
                except FileNotFoundError:
                    names.append(name)
            if not names:
                return
            start = perf_counter()
            seal = summary(
                run.endpoint,
                packet_cells(
                    run.endpoint, body, run.window.target_start, target_city, run.window.standard
                ),
                key,
                run.pk,
            )
            payload = {
                "schema": SCHEMA,
                "endpoint": run.endpoint,
                "run": str(run.pk),
                "product": run.window.product_id,
                "source_reference": run.source_reference_id,
                "version": EDITIONS[run.endpoint][3],
                "observed_at": utc(run.window.target_start),
                "scheduled_for": utc(run.scheduled_for),
                "fetched_at": utc(run.fetched_at),
                "source_zone": str(LOCAL),
                "input_bytes": len(body),
                "compute_ms": round(1000 * (perf_counter() - start), 3),
                **seal,
            }
            for filename in names:
                temporary = f".{filename}.tmp"
                try:
                    fd = os.open(
                        temporary,
                        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                        0o600,
                        dir_fd=root,
                    )
                except FileExistsError:
                    continue
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as out:
                        json.dump(payload, out, sort_keys=True, separators=(",", ":"))
                        out.write("\n")
                    try:
                        os.link(
                            temporary,
                            filename,
                            src_dir_fd=root,
                            dst_dir_fd=root,
                            follow_symlinks=False,
                        )
                        break
                    except FileExistsError:
                        continue
                finally:
                    os.unlink(temporary, dir_fd=root)
    except Exception:
        # Never include exceptions, request bytes, paths, or credentials in logs.
        LOGGER.warning("Private S09 source witness unavailable")
