import json
from datetime import UTC, date, datetime
from io import StringIO
from unittest.mock import AsyncMock

import pytest
from django.core.management import CommandError, call_command
from observations import shenzhen_daily as daily
from observations.management.commands.register_shenzhen_daily import Command as RetiredRegistration
from observations.models import Batch, Receipt

CAPTURED = datetime(2026, 12, 4, 6, tzinfo=UTC)
REPORT_DAY = date(2026, 12, 2)
CATALOGUE = {
    "resId": daily.RESOURCE,
    "officeName": daily.PUBLISHER,
    "resTitle": daily.RESOURCE_TITLE,
    "openLevelName": daily.SAMPLE_METADATA["access_classification"],
    "sourceTableName": daily.TABLE,
}
ROW = {
    "CDBM": daily.CITY,
    "CDMC": daily.CITY_NAME,
    "JCSJ": "2026-12-02 00:00:00",
    "UPDATETIME": "2026-12-03 02:00:00",
    "KQDJ": "source-level",
}


def mock_preview(monkeypatch, aqi, *, catalogue=None, rows=(ROW,)):
    body = "[" + ",".join(json.dumps(row)[:-1] + f', "AQI": {aqi}}}' for row in rows) + "]"
    mock = AsyncMock(side_effect=[(json.dumps(catalogue or CATALOGUE), CAPTURED), (body, CAPTURED)])
    monkeypatch.setattr(daily, "preview_request", mock)
    return mock


def test_preview_preserves_city_report_and_accepts_integral_decimal(monkeypatch):
    district = ROW | {"CDBM": "440305000000", "CDMC": "district", "not_a_projection": 1}
    request = mock_preview(monkeypatch, "37.0", rows=(district, ROW))
    captured, rows = daily.fetch_preview()
    assert captured == CAPTURED
    assert rows == {
        REPORT_DAY: {
            "city_source_code": daily.CITY,
            "city_source_name": daily.CITY_NAME,
            "local_report_date": REPORT_DAY.isoformat(),
            "source_monitoring_time": ROW["JCSJ"],
            "source_update_time": ROW["UPDATETIME"],
            "aqi": 37,
            "source_quality_text": ROW["KQDJ"],
        }
    }
    assert request.await_args.args[:2] == ("GET", "/data/dataSet/getPreviewData")
    assert request.await_args.kwargs["payload"] == {
        "resId": daily.RESOURCE,
        "tableName": daily.TABLE,
    }


@pytest.mark.parametrize("aqi", ["501.0", "-1", "1.5", "1e10000000", "true", '"35.0"'])
def test_preview_rejects_out_of_range_and_non_integral_aqi(monkeypatch, aqi):
    mock_preview(monkeypatch, aqi)
    with pytest.raises(daily.InvalidSnapshot, match="^invalid_aqi$"):
        daily.fetch_preview()


def test_preview_fails_before_download_when_source_table_changes(monkeypatch):
    request = mock_preview(monkeypatch, "37", catalogue=CATALOGUE | {"sourceTableName": "other"})
    with pytest.raises(daily.InvalidSnapshot, match="^source_catalogue_changed$"):
        daily.fetch_preview()
    request.assert_awaited_once()


@pytest.mark.django_db(transaction=True)
def test_daily_private_file_command_replays_and_retired_registration_exits(
    django_user_model, tmp_path
):
    operator = django_user_model.objects.create_superuser(username="isolated-daily-import")
    path = tmp_path / "isolated-preview.json"
    sample = daily.SAMPLE_METADATA | {
        "obtained_at_utc": CAPTURED.isoformat(),
        "rows": [
            {
                "city_source_code": daily.CITY,
                "city_source_name": daily.CITY_NAME,
                "local_report_date": REPORT_DAY.isoformat(),
                "source_monitoring_time": ROW["JCSJ"],
                "source_update_time": ROW["UPDATETIME"],
                "aqi": 37,
                "source_quality_text": "fixture",
            }
        ],
    }
    path.write_text(json.dumps(sample))
    path.chmod(0o600)
    args = ["--actor", operator.username, "--file", str(path)]
    with pytest.raises(CommandError, match="file_requires_date_bounds"):
        call_command("import_shenzhen_daily", *args)
    args += ["--date-from", REPORT_DAY.isoformat(), "--date-until", "2026-12-03"]
    for action in ("imported", "replayed"):
        out = StringIO()
        call_command("import_shenzhen_daily", *args, stdout=out)
        assert out.getvalue().strip() == f"{Batch.objects.get().pk} {action}"
    receipt = Receipt.objects.get()
    assert (
        receipt.city_revision.value == 37
        and receipt.city_revision.key.local_report_date == REPORT_DAY
    )
    stderr = StringIO()
    with pytest.raises(SystemExit) as exc:
        RetiredRegistration(stderr=stderr).run_from_argv(["manage.py", "register_shenzhen_daily"])
    assert exc.value.code == 2 and "import_shenzhen_daily" in stderr.getvalue()
