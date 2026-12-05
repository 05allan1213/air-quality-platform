"""The reviewed CNEMC request contracts and local field projections."""

import re
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from types import MappingProxyType
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from django.conf import settings
from observations.normalization import (
    INDICATORS,
    ProductProfile,
    Rejected,
    normalize_time,
)
from observations.normalization import (
    standard as check_standard,
)
from samples.normalization import parse_time

from . import transport, wire
from .contract import Contract
from .transport import WireError

VERSION = "cnemc.hour.v1"
DAILY_VERSION = "cnemc.day.v1"
ORIGIN = "https://air.cnemc.cn:18007"
TIMEZONE = "Asia/Shanghai"
MAX_CODES = 2048
RECENT_REPORT_DAYS = 14
DAY_COLUMNS = {
    "AQI": "AQI",
    "PM2.5": "PM2_5_24h",
    "PM10": "PM10_24h",
    "SO2": "SO2_24h",
    "NO2": "NO2_24h",
    "CO": "CO_24h",
    "O3": "O3_8h_24h",
}
PRODUCTS = MappingProxyType(
    {
        "city-list-hour": "A01",
        "city-list-day": "A02",
        "city-trend-day": "A06",
        "city-live-hour": "A03",
        "station-city-hour": "A04",
        "city-trend-hour": "A05",
        "station-national-hour": "A07",
    }
)


@dataclass(frozen=True)
class Endpoint(Contract):
    shape: str
    nationwide: bool
    exact: bool = False


def _endpoint(
    shape, method, path, parameter, max_bytes, max_rows, *, nationwide=False, exact=False
):
    return Endpoint(
        method, path, parameter, max_bytes, max_rows, INDICATORS[shape], shape, nationwide, exact
    )


ENDPOINTS = MappingProxyType(
    {
        "A01": _endpoint(
            "L", "GET", "/CityData/GetAllCityRealTimeAQIModels", None, 2**20, 512, nationwide=True
        ),
        "A02": Endpoint(
            "GET", "/CityData/GetAllCityDayAQIModels", None, 2**20, 512, ("AQI",), "D", True
        ),
        "A03": _endpoint("C", "POST", "/CityData/GetAQIDataPublishLiveInfo", "cityCode", 2**16, 1),
        "A04": _endpoint("S", "GET", "/CityData/GetAQIDataPublishLive", "cityName", 2**19, 256),
        "A05": _endpoint(
            "T",
            "POST",
            "/HourChangesPublish/GetCityRealTimeAqiHistoryByCondition",
            "citycode",
            2**17,
            48,
        ),
        "A07": _endpoint(
            "S",
            "POST",
            "/HourChangesPublish/GetAllAQIPublishLive",
            None,
            2**21,
            2048,
            nationwide=True,
        ),
        "A06": _endpoint(
            "D",
            "POST",
            "/HourChangesPublish/GetCityDayAqiHistoryByCondition",
            "citycode",
            2**17,
            48,
        ),
        "A10": _endpoint(
            "S",
            "POST",
            "/HourChangesPublish/GetAQIHistoryByConditionHis",
            "date",
            2**21,
            2048,
            nationwide=True,
            exact=True,
        ),
    }
)


def fetch(endpoint, city_code, city_name, target, *, synthetic, reserved_until=None):
    contract = ENDPOINTS.get(endpoint)
    if contract is None:
        raise WireError("unregistered_profile")
    if synthetic is True and settings.CNEMC_FIXTURE_HTTP:
        origin = transport.ORIGIN
    elif synthetic is False and settings.CNEMC_MODE == "periodic":
        origin = ORIGIN
    else:
        raise WireError("unregistered_profile")
    params = {}
    content = b""
    headers = {"Accept": "application/json", "Accept-Encoding": "identity"}
    try:
        if contract.exact:
            if not isinstance(target, datetime) or target.utcoffset() is None:
                raise Rejected("invalid_target")
            local = target.astimezone(ZoneInfo(TIMEZONE))
            if local.minute or local.second or local.microsecond or not 2 <= local.year <= 9998:
                raise Rejected("invalid_target")
            label = local.replace(tzinfo=None).isoformat(sep=" ", timespec="seconds")
            content = urlencode({"date": label}).encode("ascii")
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        elif contract.parameter == "cityName":
            params["cityName"] = wire._text(city_name)
        elif contract.parameter:
            code = wire._city_code(city_code)
            # Official city codes are six digits. The test origin also accepts synthetic codes.
            if not synthetic and re.fullmatch(r"[0-9]{6}", code) is None:
                raise Rejected("invalid_target")
            params[contract.parameter] = code
    except (ValueError, OverflowError):
        raise WireError("invalid_target") from None
    return transport.request(
        contract, origin, params, content, headers, reserved_until=reserved_until
    )


def observation_profile(shape, source_timezone, standard):
    """Validate the product profile and its optional source-local standard period."""
    if source_timezone != TIMEZONE:
        raise WireError("unregistered_profile")
    standard = {} if standard is None else standard
    series = basis = "unknown"
    evidence = ""
    period = None
    if standard != {}:
        if not isinstance(standard, dict) or set(standard) != {
            "series",
            "basis",
            "evidence",
            "from",
            "until",
        }:
            raise WireError("invalid_standard_evidence")
        series, basis, evidence = standard["series"], standard["basis"], standard["evidence"]
        try:
            period = date.fromisoformat(standard["from"]), date.fromisoformat(standard["until"])
        except (TypeError, ValueError):
            raise WireError("invalid_standard_evidence") from None
        if (
            not isinstance(series, str)
            or series == "unknown"
            or not isinstance(basis, str)
            or not isinstance(evidence, str)
            or not 0 < len(evidence.strip()) <= 240
            or not evidence.isprintable()
            or period[0] >= period[1]
        ):
            raise WireError("invalid_standard_evidence")

    profile = ProductProfile(
        shape,
        source_timezone,
        "cnemc_source_local_label",
        "local_daily" if shape == "D" else "hourly_label_unspecified",
        rule_version=DAILY_VERSION if shape == "D" else VERSION,
        standard_series=series,
        standard_basis=basis,
        standard_evidence=evidence,
        missing_markers=("", "NA", "/", wire.NULL_SENTINEL),
        allow_naive_label=True,
    )
    try:
        check_standard(profile, "AQI")
    except Rejected as exc:
        raise WireError(exc.code) from None
    return profile, period


def _time(profile, raw, *, epoch_day=False):
    if profile.shape == "D":
        label = raw.get("TimePoint")
        stamp = _daily_label(wire._source_time(profile, label)[0] if epoch_day else label)
        display = raw.get("TimePointStr")
        if isinstance(display, str):
            if epoch_day and wire.DOTNET.fullmatch(display):
                other = _daily_label(wire._source_time(profile, display)[0])
            elif wire.ISO_LABEL.match(display):
                other = _daily_label(display)
            elif re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", display):
                other = display
            else:
                other = stamp  # Short presentation labels do not identify a report day.
            if other != stamp:
                raise Rejected("source_time_conflict")
        return stamp, replace(normalize_time(profile, stamp), source_time=label)
    stamp, observed, _ = wire._time(profile, raw)
    # Some arrays provide a full local label in addition to epoch milliseconds.
    display = raw.get("TimePointStr")
    if isinstance(display, str) and (
        match := re.fullmatch(r"([0-9]{4})年([0-9]{2})月([0-9]{2})日 ([0-9]{2})时", display)
    ):
        year, month, day, hour = match.groups()
        label = f"{year}-{month}-{day}T{hour}:00:00"
        if wire.normalize_time(profile, label).observed_at_utc != observed.observed_at_utc:
            raise Rejected("source_time_conflict")
    return stamp, observed


def _daily_label(raw):
    if not isinstance(raw, str):
        raise Rejected("invalid_time")
    try:
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T00:00:00", raw):
            return date.fromisoformat(raw[:10]).isoformat()
        local = parse_time(raw).astimezone(ZoneInfo(TIMEZONE))
    except (ValueError, OverflowError):
        raise Rejected("invalid_time") from None
    if local.hour or local.minute or local.second or local.microsecond:
        raise Rejected("invalid_time")
    return local.date().isoformat()


def _included(selection, contract):
    if selection == {"mode": "all"}:
        return None
    if (
        not isinstance(selection, dict)
        or set(selection) != {"mode", "objects"}
        or selection["mode"] != "include"
        or not isinstance(selection["objects"], dict)
        or len(selection["objects"]) > MAX_CODES
    ):
        raise WireError("invalid_selection")
    for indicators in selection["objects"].values():
        if not isinstance(indicators, list) or any(
            i not in contract.indicators for i in indicators
        ):
            raise WireError("invalid_selection")
    return selection["objects"]


def parse(
    endpoint,
    body,
    fetched_at,
    *,
    start,
    end,
    city_code="",
    city_name="",
    source_timezone=TIMEZONE,
    selection=None,
    standard=None,
    single_release=False,
):
    """Decode a bounded packet, then normalize only the admitted field projection."""
    contract = ENDPOINTS.get(endpoint)
    if contract is None:
        raise WireError("unregistered_profile")
    profile, standard_period = observation_profile(contract.shape, source_timezone, standard)
    included = _included(
        {"mode": "include", "objects": {}} if selection is None else selection, contract
    )
    payload = wire._decode(body, contract.max_bytes)
    if contract.shape == "C":
        if not isinstance(payload, dict):
            raise WireError("invalid_shape", responded=True)
        payload = [payload]
    elif not isinstance(payload, list):
        raise WireError("invalid_shape", responded=True)
    if len(payload) > contract.max_rows:
        raise WireError("response_too_many_rows", responded=True)
    daily = contract.shape == "D"
    rolling_day = endpoint == "A06"
    check_all_times = contract.exact or single_release or daily
    if (single_release or daily and not rolling_day) and not payload:
        raise WireError("exact_target_mismatch", responded=True)
    if daily:
        day = normalize_time(profile, start.astimezone(ZoneInfo(TIMEZONE)).date().isoformat())
        until = (
            day.window_start + timedelta(days=RECENT_REPORT_DAYS) if rolling_day else day.window_end
        )
        if (start, end) != (day.window_start, until) or end > fetched_at:
            raise WireError("invalid_target", responded=True)
        if rolling_day and (not city_code or not city_name):
            raise WireError("invalid_target", responded=True)
    elif check_all_times and end != start + timedelta(hours=1):
        raise WireError("invalid_target", responded=True)

    selected = []
    issues = set()
    trend_slots = set()
    release_start = None
    rejected = []
    for ordinal, raw in enumerate(payload, 1):
        if not isinstance(raw, dict):
            if check_all_times or contract.shape == "C":
                raise WireError("invalid_row", responded=True)
            issues.add("invalid_row")
            rejected.append((ordinal, "invalid_row"))
            continue
        # Check every exact-response timestamp, including rows outside our local process right.
        # Finish validation before handing any observation to the writer.
        if check_all_times:
            try:
                stamp, observed = _time(profile, raw, epoch_day=rolling_day)
            except Rejected as exc:
                raise WireError(exc.code, responded=True) from None
            if rolling_day:
                try:
                    packet_city, _, _, _ = wire._identity("D", raw, city_code, city_name)
                except Rejected as exc:
                    raise WireError(exc.code, responded=True) from None
                if packet_city != city_code:
                    raise WireError("city_mismatch", responded=True)
                if observed.window_end > end:
                    raise WireError("exact_target_mismatch", responded=True)
            elif daily:
                if release_start is None:
                    release_start = observed.window_start
                if observed.window_start != release_start or release_start > start:
                    raise WireError("exact_target_mismatch", responded=True)
                if release_start < start:
                    # A stale release is just a gap only if the whole packet is a city report.
                    try:
                        wire._identity(contract.shape, raw, city_code, city_name)
                    except Rejected as exc:
                        raise WireError(exc.code, responded=True) from None
                    continue
            elif observed.observed_at_utc != start:
                raise WireError("exact_target_mismatch", responded=True)
        wire_code = raw.get("StationCode" if contract.shape == "S" else "CityCode")
        try:
            code = wire._code(wire_code)
        except Rejected as exc:
            if contract.shape == "C" or contract.exact:
                raise WireError(exc.code, responded=True) from None
            if included is None:
                issues.add(exc.code)
                rejected.append((ordinal, exc.code))
            continue
        indicators = contract.indicators if included is None else included.get(code, ())
        if not indicators and contract.shape not in {"C", "T"}:
            continue
        try:
            identity = wire._identity(
                contract.shape,
                raw,
                city_code,
                city_name,
                require_station_city=endpoint == "A07",
                nationwide=contract.nationwide,
            )
            if not check_all_times:
                stamp, observed = _time(profile, raw)
        except Rejected as exc:
            if contract.shape == "C" or contract.exact:
                raise WireError(exc.code, responded=True) from None
            issues.add(exc.code)
            rejected.append((ordinal, exc.code))
            continue
        at = observed.window_start if daily else observed.observed_at_utc
        if contract.shape == "T":
            trend_slots.add(at)
            if len(trend_slots) > 24:
                raise WireError("response_too_many_hours", responded=True)
        if not start <= at < end:
            issues.add("outside_target")
            continue
        if indicators:
            selected.append((ordinal, identity, stamp, observed, raw, indicators))

    if endpoint == "A02" and release_start < start:
        raise WireError("report_not_published", responded=True)
    rows = []
    unverified = replace(
        profile, standard_series="unknown", standard_basis="unknown", standard_evidence=""
    )
    for ordinal, identity, stamp, observed, raw, indicators in selected:
        row_profile = profile
        if (
            standard_period
            and not standard_period[0] <= observed.source_local_date < standard_period[1]
        ):
            row_profile = unverified
        description = grade = declared_grade = pollutant = None
        if "AQI" in indicators:
            description = wire._description(raw.get("Quality"), 200)
            supplied_grade = raw.get("AqiLevel")
            grade = wire._grade(supplied_grade)
            # An explicit invalid grade can invalidate an otherwise comparable AQI.
            # Only an actual grade may be retained as optional metadata.
            declared_grade = grade if supplied_grade in (None, "") or grade else "invalid_grade"
            pollutant = wire._description(raw.get("PrimaryPollutant"), 100)
        fields = []
        for indicator in contract.indicators:
            if indicator not in indicators:
                continue
            key = indicator.replace(".", "_")
            column = DAY_COLUMNS[indicator] if rolling_day else key
            reading = {key: raw[column]} if column in raw else {}
            if indicator == "AQI" and description:
                reading["Quality"] = description
            fields.append(
                wire._measurement(
                    indicator,
                    reading,
                    identity[0],
                    row_profile,
                    stamp,
                    observed,
                    fetched_at,
                    source_grade=declared_grade if indicator == "AQI" else None,
                )
            )
        rows.append(
            wire.Row(
                *identity,
                observed,
                tuple(fields),
                description or "",
                grade,
                pollutant or "",
                ordinal,
            )
        )
    rows.sort(
        key=lambda row: (
            row.time.local_report_date if daily else row.time.observed_at_utc,
            row.object_code,
        )
    )
    return wire.Parsed(tuple(rows), tuple(sorted(issues)), tuple(rejected))
