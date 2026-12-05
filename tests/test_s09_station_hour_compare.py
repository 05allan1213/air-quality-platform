import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from scripts.s09_station_hour_compare import A07Cell, A07Snapshot, compare_station_hour

HOUR = datetime(2026, 12, 4, 17, tzinfo=UTC)
LOCAL = ZoneInfo("Asia/Shanghai")
STANDARD = {
    "series": "HJ633-2026",
    "basis": "document_inferred",
    "evidence": "F independently reviewed A10 standard",
    "from": "2026-12-05",
    "until": "2026-12-06",
}
MEASURES = {"AQI": 41, "PM2.5": 22, "PM10": 34, "SO2": 9, "NO2": 0, "CO": "0.3", "O3": 70}
MARKERS = {"NA": "missing_na", "/": "missing_slash", None: "missing_null"}


def station(code, name):
    return dict(
        StationCode=code,
        PositionName=name,
        Area="F City",
        TimePoint=f"/Date({int(HOUR.timestamp()) * 1000})/",
        **{indicator.replace(".", "_"): value for indicator, value in MEASURES.items()},
    )


@pytest.fixture
def sample():
    first = station("0201F", "F Station First")
    first.update(AQI="NA", SO2="/", O3=None, CO="<0.2")
    second = station("0202F", "F Station Second")
    cells = []
    for pk, row in enumerate((first, second), 1):
        for indicator in MEASURES:
            value = row[indicator.replace(".", "_")]
            censored = isinstance(value, str) and value.startswith("<")
            missing = value in MARKERS
            cells.append(
                A07Cell(
                    site_epoch_id=pk,
                    station_code=row["StationCode"],
                    station_name=row["PositionName"],
                    city_id=10,
                    city_code="110000",
                    city_name=row["Area"],
                    observed_at=HOUR,
                    indicator=indicator,
                    value=None if missing or censored else Decimal(value),
                    unit={"AQI": "1", "CO": "mg/m\u00b3"}.get(indicator, "\u00b5g/m\u00b3"),
                    report_kind="hourly",
                    window_definition="hourly_label_unspecified",
                    standard_series=STANDARD["series"] if indicator == "AQI" else "not_applicable",
                    quality="missing" if missing else "censored" if censored else "valid",
                    issue=MARKERS.get(value, "left_censored" if censored else ""),
                    censor_limit=Decimal(value[1:]) if censored else None,
                    censor_direction="<" if censored else "",
                )
            )
    return A07Snapshot(
        batch_id=7,
        hour=HOUR.astimezone(LOCAL),
        manifest_count=len(cells),
        rejected_rows=0,
        rejected_cells=0,
        absent_cells=0,
        cells=tuple(cells),
    ), [first, second]


def compare(snapshot, rows, standard=STANDARD):
    return compare_station_hour(
        json.dumps(rows).encode(),
        snapshot,
        fetched_at=HOUR + timedelta(hours=2),
        a10_standard=standard,
    )


def test_counts_equivalent_original_cells_without_leaking_snapshot_or_response(sample):
    snapshot, rows = sample
    rows[1]["TimePoint"] = HOUR.astimezone(LOCAL).isoformat()
    rows[1]["CityCode"] = 110000
    rows[1]["PM2_5"] = "22.00"
    result = compare(snapshot, list(reversed(rows)))
    assert result["equivalent"] and result["a07_batch"] == 7
    assert result["observed_at"] == HOUR.isoformat()
    assert result["sites"] == dict(a07_only=0, a10_only=0, shared_codes=2, paired=2)
    for key in ("a07", "a10"):
        side = result[key]
        assert side["missing"] == 3 and side["true_zero"] == 2
        assert side["missing_markers"] == {marker: 1 for marker in MARKERS.values()}
        assert side["quality"] == dict(valid=10, missing=3, censored=1)
    assert result["indicators"]["AQI"] == dict(matched=2, valid_matches=1, differences={})
    encoded = json.dumps(result, sort_keys=True)
    assert not any(text in encoded for text in ("F Station", "F City", "0201F", "110000", "22.00"))


def test_disjoint_codes_do_not_join_by_names_and_conflicting_city_rejects_pair(sample):
    snapshot, rows = sample
    rows[0]["StationCode"] = "0203F"
    rows[1]["CityCode"] = "120000"
    result = compare(snapshot, rows)
    assert not result["equivalent"]
    assert result["sites"] == dict(a07_only=1, a10_only=1, shared_codes=1, paired=0)
    assert result["conflicts"]["cross_source_identity"] == 1


@pytest.mark.parametrize("side", ["a07", "a10"])
def test_duplicate_station_cells_are_not_silently_collapsed(sample, side):
    snapshot, rows = sample
    if side == "a07":
        snapshot = replace(snapshot, cells=(*snapshot.cells, snapshot.cells[0]), manifest_count=15)
    else:
        rows.append(rows[0].copy())
    result = compare(snapshot, rows)
    assert not result["equivalent"]
    field = "a07_identity_or_duplicate" if side == "a07" else "a10_duplicate"
    assert result["conflicts"][field] == 1
    assert result["sites"]["paired"] == 1


def test_compares_values_units_boundaries_standard_missing_marks_and_censor_limits(sample):
    snapshot, rows = sample
    rows[0].update(SO2="NA", CO="<0.1")
    rows[1].update(PM10=35, NO2="/")
    cells = tuple(
        replace(cell, unit="mg/m\u00b3", window_definition="hourly_left_label", window_start=HOUR)
        if cell.indicator == "PM2.5" and cell.site_epoch_id == 1
        else cell
        for cell in snapshot.cells
    )
    result = compare(replace(snapshot, cells=cells), rows, STANDARD | {"series": "HJ633-2012"})
    assert not result["equivalent"]
    differences = {k: v["differences"] for k, v in result["indicators"].items()}
    assert differences["PM2.5"] == {"window": 1, "unit": 1}
    assert differences["PM10"] == {"value": 1}
    assert differences["AQI"] == {"standard": 2}
    assert differences["SO2"] == {"quality": 1}
    assert differences["CO"] == {"censoring": 1}
    assert differences["NO2"] == {"quality": 1, "value": 1}


def test_unknown_or_out_of_period_standard_alone_cannot_prove_equivalence(sample):
    snapshot, rows = sample
    assert compare(snapshot, rows, STANDARD | {"until": "2026-12-05", "from": "2026-12-04"})[
        "indicators"
    ]["AQI"]["differences"] == {"standard": 2}
    unknown = tuple(
        replace(cell, standard_series="unknown") if cell.indicator == "AQI" else cell
        for cell in snapshot.cells
    )
    result = compare(replace(snapshot, cells=unknown), rows, None)
    assert not result["equivalent"]
    assert result["indicators"]["AQI"]["differences"] == {"unknown_standard": 2}


def test_count_rejected_fields_separately_from_missing_keys_and_values(sample):
    snapshot, rows = sample
    rows[0]["PM10"] = False
    del rows[0]["NO2"]
    result = compare(replace(snapshot, rejected_rows=1), rows)
    assert not result["equivalent"] and result["a07"]["rejected_rows"] == 1
    assert result["a10"]["rejected_cells"] == result["a10"]["absent_cells"] == 1
    assert result["a10"]["missing"] == 3


def test_equivalence_requires_a_valid_example_of_each_indicator(sample):
    snapshot, rows = sample
    rows[1]["O3"] = "NA"
    cells = tuple(
        replace(cell, value=None, quality="missing", issue="missing_na")
        if cell.indicator == "O3" and cell.site_epoch_id == 2
        else cell
        for cell in snapshot.cells
    )
    result = compare(replace(snapshot, cells=cells), rows)
    assert not result["equivalent"]
    assert result["indicators"]["O3"] == dict(matched=2, valid_matches=0, differences={})


def test_empty_mixed_hour_and_unusable_identity_fail_closed(sample):
    snapshot, rows = sample
    result = compare(snapshot, [])
    assert not result["equivalent"] and result["sites"]["a07_only"] == 2
    cases = (
        (
            rows[1] | {"TimePoint": (HOUR + timedelta(hours=1)).astimezone(LOCAL).isoformat()},
            "exact_target_mismatch",
        ),
        (rows[1] | {"PositionName": None}, "invalid_identity"),
    )
    for bad_row, code in cases:
        result = compare(snapshot, [rows[0], bad_row])
        assert not result["equivalent"] and result["packet_error"] == code
        assert result["a10"] is None


def test_snapshot_must_reconcile_and_must_not_include_another_hour(sample):
    snapshot, rows = sample
    with pytest.raises(ValueError, match="unreconciled_a07_manifest"):
        compare(replace(snapshot, manifest_count=15), rows)
    with pytest.raises(ValueError, match="invalid_a07_cell"):
        compare(replace(snapshot, hour=HOUR - timedelta(hours=1)), rows)
    with pytest.raises(ValueError, match="aware_time_required"):
        compare(replace(snapshot, hour=HOUR.replace(tzinfo=None)), rows)
