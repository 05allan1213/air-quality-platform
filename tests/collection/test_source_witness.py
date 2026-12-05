"""Independent source witness privacy, ordering, and first-batch PostgreSQL binding."""

import json
import os
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as Record
from uuid import uuid4

import pytest
from collection import services
from collection import source_witness as witness
from collection.adapters import cnemc
from collection.models import Job, Run
from collection.registration import install
from django.db import transaction
from observations.models import (
    City,
    CityIdentifier,
    Product,
    SiteEpoch,
    Station,
    StationIdentifier,
    StationObservation,
)
from observations.policy import clock
from psycopg.types.range import Range

from scripts.s09_reconcile_source_witness import load, main, reconcile

AT = datetime(2026, 12, 5, 6, tzinfo=UTC)
CITY = "991234"
PRIVATE = "do-not-keep-源站标签"
KEY = b"fixture witness key never output".ljust(32, b"!")


def packet(endpoint, at, **change):
    row = {
        "CityCode": int(CITY),
        "Area": PRIVATE,
        "TimePoint": at.astimezone(witness.LOCAL).isoformat(),
        "Unapproved": PRIVATE,
        "AQI": 41,
    }
    if endpoint == "A01":
        row.update(
            PM2_5Level=1, PM10Level=2, SO2Level="/", NO2Level=0, COLevel=6, O3Level=12, PM2_5=51
        )
    else:
        row.update(PM2_5=12, PM10=None, SO2="0.0000", NO2="<3", CO=0, O3="bad")
    if endpoint == "A07":
        row.update(
            StationCode="F-0001",
            PositionName=PRIVATE,
            TimePoint=f"/Date({int(at.timestamp()) * 1000}+0800)/",
            TimePointStr=at.astimezone(witness.LOCAL).strftime("%Y年%m月%d日 %H时"),
        )
    row.update(change)
    return json.dumps(row if endpoint == "A03" else [row], ensure_ascii=False).encode()


def private(tmp_path):
    path = tmp_path / "witness"
    path.mkdir(mode=0o700)
    (path / "key").write_bytes(KEY)
    (path / "key").chmod(0o600)
    return path


@pytest.mark.parametrize("endpoint", witness.EDITIONS)
def test_independent_wire_values_and_row_order(endpoint):
    body = packet(endpoint, AT)
    cells = list(witness.packet_cells(endpoint, body, AT, CITY))
    summary = witness.summary(endpoint, cells, KEY, "fixture")
    assert summary == witness.summary(endpoint, reversed(cells), KEY, "fixture")
    assert set(summary) == {"cities", "objects", "fields"}
    assert summary["cities"] == summary["objects"] == 1
    assert PRIVATE not in json.dumps(summary) and CITY not in json.dumps(summary)
    kinds = {cell[3]: cell[7:11] for cell in cells}
    assert kinds["AQI"] == ("valid_number", "", "1", "41")
    if endpoint == "A01":
        assert kinds["COLevel"] == ("valid_number", "", "grade", "6")
        assert kinds["SO2Level"] == ("missing", "missing_slash", "grade", "")
        assert kinds["NO2Level"] == kinds["O3Level"] == ("rejected", "invalid_grade", "", "")
        assert "PM2.5" not in kinds
    else:
        assert kinds["CO"] == ("valid_zero", "", "mg/m³", "0")
        assert kinds["NO2"] == ("censored", "left_censored", "µg/m³", "3")
        assert kinds["PM10"] == ("missing", "missing_null", "µg/m³", "")
        assert kinds["O3"] == ("rejected", "invalid_value", "", "")


@pytest.mark.parametrize(
    "case", ["duplicate", "old_hour", "conflict", "wrong_offset", "invalid_city", "large"]
)
def test_witness_refuses_ambiguous_source_input(case):
    body = packet("A07", AT)
    if case == "duplicate":
        body = b"[" + body[1:-1] + b"," + body[1:]
    elif case == "old_hour":
        body = packet("A07", AT - timedelta(hours=1))
    elif case == "conflict":
        body = packet("A07", AT, TimePointStr="2026年12月05日 15时")
    elif case == "wrong_offset":
        body = packet("A07", AT, TimePoint=AT.isoformat())
    elif case == "invalid_city":
        body = packet("A07", AT, CityCode=0)
    else:
        body *= 10000
    with pytest.raises(ValueError):
        list(witness.packet_cells("A07", body, AT))


def scheduled_candidate():
    source = Record(namespace="cnemc")
    product = Record(
        pk=2,
        synthetic=False,
        source=source,
        source_id=1,
        code="city-list-hour",
        shape="L",
        family="L",
        contract_version="cnemc.hour.v1",
        source_timezone="Asia/Shanghai",
        source_reference_id=3,
    )
    source_reference = Record(
        pk=3, source_id=1, dataset="CNEMC national hourly AQI", version="local-thesis-facts-v1"
    )
    job = Record(product=product, validation_grant_id=None, disposed=False, city_id=None)
    window = Record(
        product_id=2,
        disposed=False,
        expected=None,
        standard={},
        selection={"mode": "all"},
        target_start=AT,
        target_end=AT + timedelta(hours=1),
        profile="cnemc-hour-v1",
    )
    return Record(
        pk=uuid4(),
        job=job,
        source_reference=source_reference,
        source_reference_id=3,
        window=window,
        reason="scheduled",
        scheduled_for=AT + timedelta(minutes=40),
        fetched_at=AT + timedelta(minutes=41),
        endpoint="A01",
        validation_grant_id=None,
        status="running",
        request_state="responded",
    )


@pytest.mark.parametrize(
    ("part", "change"),
    [
        ("product", {"synthetic": True}),
        ("source_reference", {"version": "local-sample-20261204"}),
        ("source_reference", {"version": "beijing-local-20261204"}),
        ("source_reference", {"dataset": "another product"}),
        ("source_reference", {"pk": 4}),
        ("window", {"selection": {"mode": "include", "objects": {}}}),
        ("window", {"expected": []}),
        ("run", {"endpoint": "A10"}),
        ("run", {"reason": "retry"}),
        ("run", {"validation_grant_id": 1}),
        ("run", {"scheduled_for": AT + timedelta(hours=1)}),
    ],
)
def test_only_current_natural_whole_packet_can_create_a_witness(tmp_path, part, change):
    run = scheduled_candidate()
    product, source_reference, window = run.job.product, run.source_reference, run.window
    assert witness.eligible(run)
    vars(
        {"run": run, "product": product, "source_reference": source_reference, "window": window}[
            part
        ]
    ).update(change)
    root = private(tmp_path)
    assert not witness.eligible(run)
    witness.capture(root, run, packet("A01", AT), "")
    assert [file.name for file in root.iterdir()] == ["key"]


def test_three_candidate_slots_are_bounded_and_never_overwritten(tmp_path):
    root = private(tmp_path)
    payload = packet("A01", AT)
    runs = [scheduled_candidate() for _ in range(5)]
    for run in runs[:3]:
        witness.capture(root, run, payload, "")
    before = {path.name: path.read_bytes() for path in root.glob("A01-*.json")}
    assert len(before) == 3
    for run in runs[3:]:
        witness.capture(root, run, payload, "")
        with pytest.raises(ValueError, match="explicit_run_witness_not_found"):
            load(root, "A01", run.pk)
    for run in runs[:3]:
        receipt, _ = load(root, "A01", run.pk)
        assert receipt["run"] == str(run.pk)
    assert {path.name: path.read_bytes() for path in root.glob("A01-*.json")} == before
    assert len(list(root.iterdir())) == 4


def test_witness_private_sink_rejects_bad_modes_and_links(tmp_path):
    root = private(tmp_path)
    with witness.private_directory(root) as (_, key):
        assert key == KEY
    root.chmod(0o755)
    with pytest.raises(ValueError, match="unsafe_directory"), witness.private_directory(root):
        pass
    root.chmod(0o700)
    (root / "key").chmod(0o644)
    with pytest.raises(ValueError, match="unsafe_key"), witness.private_directory(root):
        pass
    (root / "key").chmod(0o600)
    linked = root.parent / "link"
    linked.symlink_to(root, target_is_directory=True)
    with pytest.raises(OSError), witness.private_directory(linked):
        pass
    (root / "key").rename(root / "private-key")
    (root / "key").symlink_to(root / "private-key")
    with pytest.raises(OSError), witness.private_directory(root):
        pass


def test_witness_rejects_non_tmpfs_without_opening_it(tmp_path, monkeypatch):
    info = tmp_path / "mountinfo"
    info.write_text("1 1 1:1 / / rw - ext4 /dev/not-real rw\n")
    read = witness.Path.read_text

    def read_mounts(path, *args, **kwargs):
        return read(info if str(path) == "/proc/self/mountinfo" else path, *args, **kwargs)

    monkeypatch.setattr(witness.Path, "read_text", read_mounts)
    with pytest.raises(ValueError, match="not_private_tmpfs"):
        witness.open_ram_directory(tmp_path)


def test_fifo_key_and_candidate_are_nonblocking(tmp_path):
    root = private(tmp_path)
    os.mkfifo(root / "A07-1.json", 0o600)
    with pytest.raises(ValueError, match="explicit_run_witness_not_found"):
        load(root, "A07", uuid4())
    (root / "key").unlink()
    os.mkfifo(root / "key", 0o600)
    with pytest.raises(ValueError, match="unsafe_key"), witness.private_directory(root):
        pass


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(
    ("endpoint", "mode"),
    [
        ("A01", "enabled"),
        ("A03", "enabled"),
        ("A07", "enabled"),
        ("A07", "changed"),
        ("A07", "absent"),
        ("A07", "missing_reason"),
        ("A07", "source_grade_conflict"),
        ("A07", "real_suspect"),
        ("A07", "concentration_peak"),
        ("A07", "valid_zero"),
        ("A07", "rejected_reason"),
        ("A07", "local_date"),
        ("A07", "historical_name"),
        ("A07", "changed_name"),
        ("A07", "advance_failed"),
        ("A07", "tampered"),
        ("A07", "disabled"),
        ("A07", "unsafe_sink"),
        ("A07", "manual"),
    ],
)
def test_source_before_real_normalization_to_pg(
    django_user_model, settings, monkeypatch, tmp_path, capsys, endpoint, mode
):
    settings.CNEMC_MODE = "periodic"
    monkeypatch.setattr(services, "publish", lambda *_: None)
    monkeypatch.setattr(services, "wake_scanner", lambda *_: None)
    root = private(tmp_path)
    if mode == "unsafe_sink":
        root.chmod(0o755)
    if mode != "disabled":
        monkeypatch.setenv(witness.ENV, str(root))
    else:
        monkeypatch.delenv(witness.ENV, raising=False)
    owner = django_user_model.objects.create_superuser(username="witness-test")
    code, _, dataset, version, *_ = witness.EDITIONS[endpoint]
    manifest = {
        "namespace": "cnemc",
        "collection_limits": {
            "min_interval_seconds": 0,
            "max_concurrent": 1,
            "period_seconds": 1,
            "max_requests": 10,
        },
        "products": [
            {
                "code": code,
                "evidence": "F isolated",
                "attribution": "F isolated",
                "source_reference": {"dataset": dataset, "version": version},
            }
        ],
    }
    result = install(owner.pk, manifest)
    at = clock().replace(minute=0, second=0, microsecond=0)
    if mode in {"local_date", "historical_name", "advance_failed"}:
        # Use the known synthetic local midnight (previous UTC day) for output and period checks.
        at = AT.replace(hour=16) if mode != "advance_failed" else at - timedelta(hours=1)
        monkeypatch.setattr(services, "can_fetch", lambda *_: True)
    product = Product.objects.get(pk=result["products"][code])
    if endpoint == "A03":
        city = City.objects.create(source=product.source, name=PRIVATE, geography=CITY)
        CityIdentifier.objects.create(
            source=product.source,
            city=city,
            code=CITY,
            active_period=Range(at, None),
            evidence="isolated fixture",
            source_reference=product.source_reference,
        )
    spec = {
        "product": code,
        "executor": owner.pk,
        "selection": {"mode": "all"},
        **({"city_code": CITY} if endpoint == "A03" else {}),
    }
    if mode in {"source_grade_conflict", "real_suspect", "valid_zero"}:
        spec["standard"] = {
            "series": "HJ633-2026",
            "basis": "document_inferred",
            "evidence": "F isolated",
            "from": "2000-01-01",
            "until": "2100-01-01",
        }
    job = Job.objects.get(pk=install(owner.pk, manifest | {"jobs": [spec]})["jobs"][0])
    services.change_job(owner.pk, job.pk, "resume")
    job.refresh_from_db()
    body = packet(endpoint, at)
    if mode in {"source_grade_conflict", "real_suspect"}:
        body = packet(endpoint, at, AqiLevel=6)
    elif mode == "valid_zero":
        body = packet(endpoint, at, AQI=0)
    elif mode == "concentration_peak":
        body = packet(endpoint, at, CO=61)
    if mode == "absent":
        rows = json.loads(body)
        del rows[0]["PM2_5"]
        body = json.dumps(rows).encode()
    requests = []

    def fetch(*args, **kwargs):
        requests.append((args, kwargs))
        return body, max(clock(), at + timedelta(minutes=1))

    monkeypatch.setattr(cnemc, "fetch", fetch)
    parse = cnemc.parse
    drift = {
        "changed": {"CO": 9},
        "missing_reason": {"PM10": "/"},
        "source_grade_conflict": {"AqiLevel": 1},
        "rejected_reason": {"O3": "9999999999999"},
    }
    if mode in drift or mode in {"concentration_peak", "valid_zero"}:

        def incorrect_mapping(name, received, fetched, **kwargs):
            assert received is body
            assert (root / f"{name}-1.json").is_file(), "must witness input before business mapping"
            decoded = parse(
                name,
                packet(name, at, **drift[mode]) if mode in drift else received,
                fetched,
                **kwargs,
            )
            if mode not in {"concentration_peak", "valid_zero"}:
                return decoded
            # Preserve the numeric fact while discarding its expected quality reason.
            (row,) = decoded.rows
            modified = "CO" if mode == "concentration_peak" else "AQI"
            fields = tuple(
                replace(field, issue="", data=replace(field.data, quality="valid", issue=""))
                if field.indicator == modified
                else field
                for field in row.fields
            )
            return replace(decoded, rows=(replace(row, fields=fields),))

        monkeypatch.setattr(cnemc, "parse", incorrect_mapping)
    with transaction.atomic():
        run = services.register(
            job,
            owner.pk,
            at,
            "manual" if mode == "manual" else "scheduled",
            request_id=uuid4(),
            scheduled_for=None if mode == "manual" else at,
        )
    if mode == "advance_failed":

        def bad_parse(*args, **kwargs):
            raise cnemc.WireError("report_not_published", responded=True)

        monkeypatch.setattr(cnemc, "parse", bad_parse)
        services.execute(run.pk)
        run.refresh_from_db()
        assert run.status == "failed" and run.batch_id is None
        assert (root / f"{endpoint}-1.json").is_file()
        with pytest.raises(ValueError, match="unverified_run"):
            reconcile(root, endpoint, run.pk)
        at += timedelta(hours=1)
        body = packet(endpoint, at)
        monkeypatch.setattr(cnemc, "parse", parse)
        with transaction.atomic():
            run = services.register(job, owner.pk, at, "scheduled", scheduled_for=at)
    services.execute(run.pk)
    services.execute(run.pk)
    run.refresh_from_db()
    assert len(requests) == (2 if mode == "advance_failed" else 1)
    assert run.status == "finished", run.error_code
    assert run.manifest_count == 7
    receipt = root / f"{endpoint}-{2 if mode == 'advance_failed' else 1}.json"
    if mode in {"unsafe_sink", "disabled", "manual"}:
        assert not receipt.exists()
        return
    payload = receipt.read_bytes()
    assert len(payload) < 2000 and receipt.stat().st_mode & 0o777 == 0o600
    for protected in (KEY, PRIVATE.encode(), CITY.encode(), b"F-0001", b"PM2_5", b"Unapproved"):
        assert protected not in payload
    before = json.loads(payload)
    assert before["run"] == str(run.pk)
    witness.capture(root, Run.objects.get(pk=run.pk), packet(endpoint, at, AQI=49), CITY)
    assert receipt.read_bytes() == payload
    if mode == "tampered":
        original = json.loads(payload)
        bad = {
            "extra_root": {"Redacted": PRIVATE},
            "compute_ms": {"compute_ms": PRIVATE},
            "compute_huge": {"compute_ms": 1e1000},
            "compute_negative": {"compute_ms": -1},
            "cities_bool": {"cities": True},
            "extra_field": {"fields": original["fields"] | {PRIVATE: {"counts": {"missing": 1}}}},
            "extra_counter": {
                "fields": original["fields"]
                | {"AQI": original["fields"]["AQI"] | {"counts": {PRIVATE: 1}}}
            },
            "invalid_counter": {
                "fields": original["fields"]
                | {"AQI": original["fields"]["AQI"] | {"counts": {"valid_number": 2}}}
            },
        }
        for name, changes in bad.items():
            receipt.write_text(json.dumps(original | changes, ensure_ascii=False))
            assert main([str(root), endpoint, "--run", str(run.pk)]) == 1, name
            output = capsys.readouterr().out
            assert json.loads(output) == {"result": "FAIL", "error": "witness_or_batch_unverified"}
            assert PRIVATE not in output
        receipt.write_bytes(payload)
    elif mode == "local_date":
        good = reconcile(root, endpoint, run.pk)
        assert good["result"] == "PASS" and good["source_local_date"] == "2026-12-06"
        StationObservation.objects.update(source_local_date=at.date())
        with pytest.raises(ValueError, match="not_a_verified_first_observation"):
            reconcile(root, endpoint, run.pk)
        return
    elif mode == "changed_name":
        City.objects.update(name="F another source label")
    elif mode == "historical_name":
        # Retain the old station identity and add a renamed epoch on the same station code.
        old = StationIdentifier.objects.get(code="F-0001")
        epoch = SiteEpoch.objects.get(station=old.station)
        later = at + timedelta(hours=1)
        old.active_period = epoch.active_period = Range(at, later)
        old.save(update_fields=["active_period"])
        epoch.save(update_fields=["active_period"])
        later_station = Station.objects.create(source_id=old.source_id, name="F renamed later")
        StationIdentifier.objects.create(
            source_id=old.source_id,
            station=later_station,
            code=old.code,
            source_reference_id=old.source_reference_id,
            evidence="F rename",
            active_period=Range(later, None),
        )
        SiteEpoch.objects.create(
            station=later_station,
            city_id=epoch.city_id,
            name=later_station.name,
            source_reference_id=epoch.source_reference_id,
            location_evidence="F rename",
            certainty="documented",
            active_period=Range(later, None),
        )
    result = reconcile(root, endpoint, run.pk)
    assert result["receipts"] == (5 if endpoint == "A01" or mode == "absent" else 6)
    assert result["items"] == 7
    affected = {
        "changed": ["CO"],
        "missing_reason": ["PM10"],
        "source_grade_conflict": ["AQI"],
        "rejected_reason": ["O3"],
        "concentration_peak": ["CO"],
        "valid_zero": ["AQI"],
        "changed_name": list(witness.EDITIONS[endpoint][-1]),
    }
    if mode in affected:
        assert result["result"] == "FAIL" and result["mismatched_fields"] == affected[mode]
    else:
        assert result["result"] == "PASS", result
        if mode == "absent":
            assert result["source_counts"]["PM2.5"] == {"absent": 1}
        if mode == "real_suspect":
            assert result["source_counts"]["AQI"] == {"suspect_number": 1}
            assert result["quality"]["AQI:suspect"] == 1
