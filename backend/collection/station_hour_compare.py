"""Compare one A10 response with an original A07 batch in memory, without I/O.

Supply all original normalized first-receipt cells of one finished, responded,
unredacted A07 batch, not a current-revision query or a city subset. The caller
must prove the Batch/Run/RunItem linkage and resolve its original station code,
site epoch, and city code at the target hour before constructing the snapshot.
Keep the original quality issue (including the missing marker) and window
bounds; use Decimal for stored numeric values and aware datetimes for times.
The three exception counts come from the original Run: rejected rows outside
its manifest, and rejected/absent items inside its manifest, respectively.

Pass the actual A10 receipt time and independently established A10 standard
material in the existing adapter's {series, basis, evidence, from, until}
format. Without a known applicable AQI standard, matching values alone are
not enough. This tool verifies only the normalized hourly contract and the
observed batch pair; it cannot establish use rights, physical co-location,
averaging boundaries that the source does not identify, or a source roster.
"""

from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from observations.normalization import INDICATORS, UNKNOWN_STANDARD

from collection.adapters import cnemc
from collection.adapters.transport import WireError

HOUR = timedelta(hours=1)
INDICATORS_S = INDICATORS["S"]
QUALITIES = {"valid", "missing", "suspect", "censored"}
MISSING_MARKERS = {
    "missing_na",
    "missing_slash",
    "missing_empty",
    "missing_null",
    "missing_reported",
}


@dataclass(frozen=True, kw_only=True)
class A07Cell:
    site_epoch_id: int
    station_code: str
    station_name: str
    city_id: int
    city_code: str
    city_name: str
    observed_at: datetime
    indicator: str
    value: Decimal | None
    unit: str
    report_kind: str
    window_definition: str
    standard_series: str
    quality: str
    issue: str = ""
    censor_limit: Decimal | None = None
    censor_direction: str = ""
    window_start: datetime | None = None
    window_end: datetime | None = None


@dataclass(frozen=True, kw_only=True)
class A07Snapshot:
    batch_id: int
    hour: datetime
    manifest_count: int
    rejected_rows: int
    rejected_cells: int
    absent_cells: int
    cells: Sequence[A07Cell]


def _brief():
    return dict(quality=Counter(), missing=0, missing_markers=Counter(), true_zero=0)


def _count(brief, value, quality, issue):
    brief["quality"][quality if quality in QUALITIES else "other"] += 1
    if quality == "missing":
        brief["missing"] += 1
        brief["missing_markers"][issue if issue in MISSING_MARKERS else "other"] += 1
    elif quality == "valid" and value == 0:
        brief["true_zero"] += 1


def _utc(value):
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("aware_time_required")
    return value.astimezone(UTC)


def _original(snapshot, hour, summary):
    limit = cnemc.ENDPOINTS["A07"].max_rows
    if (
        type(snapshot.batch_id) is not int
        or snapshot.batch_id <= 0
        or any(
            type(count) is not int or count < 0
            for count in (snapshot.rejected_rows, snapshot.rejected_cells, snapshot.absent_cells)
        )
        or snapshot.rejected_rows > limit
        or type(snapshot.manifest_count) is not int
        or not 0 <= snapshot.manifest_count <= limit * len(INDICATORS_S)
        or len(snapshot.cells) + snapshot.rejected_cells + snapshot.absent_cells
        != snapshot.manifest_count
    ):
        raise ValueError("unreconciled_a07_manifest")
    sites = defaultdict(dict)
    identities = defaultdict(set)
    codes_for_epoch = defaultdict(set)
    duplicates = set()
    for cell in snapshot.cells:
        if (
            _utc(cell.observed_at) != hour
            or cell.indicator not in INDICATORS_S
            or type(cell.site_epoch_id) is not int
            or cell.site_epoch_id <= 0
            or type(cell.city_id) is not int
            or cell.city_id <= 0
            or not all(
                isinstance(identity, str) and identity and identity.isprintable()
                for identity in (
                    cell.station_code,
                    cell.station_name,
                    cell.city_code,
                    cell.city_name,
                )
            )
            or not cell.city_code.isascii()
            or not cell.city_code.isdigit()
            or not cell.city_code.strip("0")
            or not all(
                value is None or isinstance(value, Decimal) and value.is_finite()
                for value in (cell.value, cell.censor_limit)
            )
        ):
            raise ValueError("invalid_a07_cell")
        code = cell.station_code
        identities[code].add(
            (cell.site_epoch_id, cell.station_name, cell.city_id, cell.city_code, cell.city_name)
        )
        codes_for_epoch[cell.site_epoch_id].add(code)
        if cell.indicator in sites[code]:
            duplicates.add(code)
        sites[code][cell.indicator] = cell
        _count(summary, cell.value, cell.quality, cell.issue)
    conflicts = duplicates | {code for code, ids in identities.items() if len(ids) != 1}
    conflicts |= {code for codes in codes_for_epoch.values() if len(codes) != 1 for code in codes}
    return sites, identities, conflicts


def _diff(cell, data):
    when = data.time
    if (cell.report_kind, cell.window_definition, cell.window_start, cell.window_end) != (
        when.report_kind,
        when.window_definition,
        when.window_start,
        when.window_end,
    ) or cell.observed_at != when.observed_at_utc:
        yield "window"
    if cell.unit != data.unit:
        yield "unit"
    if cell.standard_series != data.standard_series:
        yield "standard"
    elif cell.indicator == "AQI" and cell.standard_series == UNKNOWN_STANDARD:
        yield "unknown_standard"
    if cell.value != data.value:
        yield "value"
    if (cell.quality, cell.issue) != (data.quality, data.issue):
        yield "quality"
    if (cell.censor_limit, cell.censor_direction) != (data.censor_limit, data.censor_direction):
        yield "censoring"


def compare_station_hour(
    body: bytes,
    snapshot: A07Snapshot,
    *,
    fetched_at: datetime,
    a10_standard: dict[str, str] | None = None,
) -> dict:
    """Return a JSON-ready count summary; invalid snapshot contracts raise ValueError.

    Equivalence requires the same nonempty station set, unambiguous original
    identities, all seven matching cells at each site, known AQI standard and
    at least one valid matching value per indicator. A10 without CityCode can
    only corroborate a uniquely known code with the same station and city name.
    """
    if not isinstance(body, bytes):
        raise TypeError("a10_body_must_be_bytes")
    hour, received = _utc(snapshot.hour), _utc(fetched_at)
    if hour.replace(minute=0, second=0, microsecond=0) != hour or received < hour:
        raise ValueError("invalid_comparison_hour")
    earlier = _brief() | dict(
        rejected_rows=snapshot.rejected_rows,
        rejected_cells=snapshot.rejected_cells,
        absent_cells=snapshot.absent_cells,
    )
    sites, identities, original_conflicts = _original(snapshot, hour, earlier)
    earlier.update(sites=len(sites), cells=len(snapshot.cells))
    report = dict(
        a07_batch=snapshot.batch_id,
        observed_at=hour.isoformat(),
        a10_fetched_at=received.isoformat(),
        a07=earlier,
        a10=None,
        equivalent=False,
        packet_error=None,
        sites=None,
        conflicts=dict(a07_identity_or_duplicate=len(original_conflicts)),
        indicators={},
    )
    try:
        packet = cnemc.parse(
            "A10",
            body,
            received,
            start=hour,
            end=hour + HOUR,
            selection={"mode": "all"},
            standard=a10_standard,
        )
    except WireError as exc:
        return report | {"packet_error": exc.code}

    later = _brief() | dict(
        rows=len(packet.rows),
        rejected_rows=len(packet.rejected_rows),
        rejected_cells=0,
        absent_cells=0,
        issues=sorted(packet.issues),
    )
    a10 = defaultdict(list)
    for row in packet.rows:
        a10[row.object_code].append(row)
        for field in row.fields:
            if field.data is not None:
                _count(later, field.data.value, field.data.quality, field.data.issue)
            else:
                later["rejected_cells" if field.present else "absent_cells"] += 1
    later["sites"] = len(a10)
    a10_duplicates = {code for code, rows in a10.items() if len(rows) != 1}
    overlapping = sites.keys() & a10.keys()
    paired = 0
    identity_conflicts = 0
    by_indicator = {
        indicator: dict(matched=0, valid_matches=0, differences=Counter())
        for indicator in INDICATORS_S
    }
    incomplete = not sites or len(overlapping) != len(sites) or len(overlapping) != len(a10)
    for code in overlapping - original_conflicts - a10_duplicates:
        row = a10[code][0]
        _, station_name, _, city_code, city_name = next(iter(identities[code]))
        if (
            row.station_name != station_name
            or row.area != city_name
            or row.city_code is not None
            and row.city_code != city_code
        ):
            identity_conflicts += 1
            continue
        paired += 1
        for field in row.fields:
            stat = by_indicator[field.indicator]
            cell = sites[code].get(field.indicator)
            if cell is None or field.data is None:
                stat["differences"]["unpaired_cell"] += 1
            elif differences := tuple(_diff(cell, field.data)):
                stat["differences"].update(differences)
            else:
                stat["matched"] += 1
                stat["valid_matches"] += cell.quality == "valid" and cell.value is not None
    report.update(
        a10=later,
        sites=dict(
            a07_only=len(sites.keys() - a10.keys()),
            a10_only=len(a10.keys() - sites.keys()),
            shared_codes=len(overlapping),
            paired=paired,
        ),
        indicators=by_indicator,
    )
    report["conflicts"].update(
        a10_duplicate=len(a10_duplicates), cross_source_identity=identity_conflicts
    )
    report["equivalent"] = (
        not incomplete
        and paired == len(sites)
        and not a10_duplicates
        and not packet.issues
        and not any(report["conflicts"].values())
        and not any(
            side[field]
            for side in (earlier, later)
            for field in ("rejected_rows", "rejected_cells", "absent_cells")
        )
        and all(
            stat["matched"] == paired and stat["valid_matches"] > 0
            for stat in by_indicator.values()
        )
    )
    return report
