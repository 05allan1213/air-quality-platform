"""Disposable PostgreSQL, fake local entities; no external source or persisted service."""

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from collection.admission import cell_key
from collection.models import Job, Run, RunItem, WorkWindow
from django.db import connection, transaction
from observations.cnemc_sources import source_material
from observations.models import (
    Batch,
    City,
    CityIdentifier,
    CityObservation,
    CityRevision,
    Product,
    Receipt,
    SiteEpoch,
    Source,
    SourceReference,
    Station,
    StationIdentifier,
    StationObservation,
    StationRevision,
)
from observations.national_source import publication_material
from psycopg.types.range import Range
from s05_http import loopback

from scripts import s09_verify_source_witness_ui as probe

LOCAL = "2026-12-05T00:00:00+08:00"
NOW = datetime(2026, 12, 5, 1, tzinfo=UTC)


@pytest.mark.parametrize(
    "bad, now, reason",
    [
        ("2026-12-05T00:00:00", NOW, "expected_beijing_whole_hour_with_offset"),
        ("2026-12-05T00:00:00Z", NOW, "expected_beijing_whole_hour_with_offset"),
        ("2026-12-05T00:00:00+09:00", NOW, "expected_beijing_whole_hour_with_offset"),
        ("2026-12-05T00:01:00+08:00", NOW, "expected_beijing_whole_hour_with_offset"),
        ("2026-12-05T00:00:00.1+08:00", NOW, "expected_beijing_whole_hour_with_offset"),
        ("2026-02-31T00:00:00+08:00", NOW, "invalid_beijing_calendar_time"),
        ("2026-12-06T00:00:00+08:00", NOW, "future_observation_hour"),
        (
            LOCAL,
            datetime(2026, 12, 4, 16, 10, tzinfo=UTC),
            "scheduled_slot_still_future",
        ),
    ],
)
def test_local_hour_rejects_bad_time(bad, now, reason):
    with pytest.raises(probe.Stop, match=reason):
        probe.requested_window("A03", bad, now=now)


@pytest.mark.parametrize("endpoint,due", [("A01", 40), ("A03", 30), ("A07", 49)])
def test_local_hour_and_receipt_cross_midnight(endpoint, due, tmp_path):
    target = probe.requested_window(endpoint, LOCAL, now=NOW)
    assert target.start == datetime(2026, 12, 4, 16, tzinfo=UTC)
    assert target.end == target.start + timedelta(hours=1)
    assert target.due == datetime(2026, 12, 4, 16, due, tzinfo=UTC)
    summary = tmp_path / "receipt.json"
    run = str(uuid4())
    objects = 338 if endpoint == "A01" else 1
    receipt = {
        "result": "PASS",
        "endpoint": endpoint,
        "run": run,
        "batch": 123,
        "observed_at": target.start.isoformat(),
        "source_local_date": target.local.date().isoformat(),
        "fetched_at": (target.due + timedelta(seconds=1)).isoformat(),
        "items": objects * 7,
        "objects": objects,
        "cities": objects,
        "receipts": objects * 7,
        "outcomes": {"first": objects * 7},
        "mismatched_fields": [],
    }
    summary.write_text(json.dumps(receipt))
    assert probe.witnesses(summary, endpoint, run, 123, target, now=NOW)[0] == receipt
    for edit in (
        {"run": str(uuid4())},
        {"batch": 456},
        {"observed_at": target.end.isoformat()},
        {"source_local_date": "2026-12-04"},
        {"mismatched_fields": ["AQI"]},
        {"result": "FAIL"},
        {"outcomes": {"first": objects * 7, "duplicate": 1}},
        {"fetched_at": target.start.isoformat()},
    ):
        summary.write_text(json.dumps(receipt | edit))
        with pytest.raises(probe.Stop):
            probe.witnesses(summary, endpoint, run, 123, target, now=NOW)
    summary.write_text(json.dumps(receipt)[:-1] + ',"result":"PASS"}')
    with pytest.raises(probe.Stop, match="duplicate_reconciler_fields"):
        probe.witnesses(summary, endpoint, run, 123, target, now=NOW)


def test_frontend_path_is_explicit_and_needs_local_playwright(tmp_path):
    with pytest.raises(probe.Stop, match="frontend_root_or_playwright_missing"):
        probe.frontend_root(tmp_path)
    (tmp_path / "package.json").write_text("{}")
    modules = tmp_path / "node_modules" / "@playwright" / "test"
    modules.mkdir(parents=True)
    (modules / "package.json").write_text("{}")
    assert probe.frontend_root(tmp_path) == tmp_path


def run_sql(endpoint, process, batch, target):
    with transaction.atomic(), connection.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        cur.execute("SET LOCAL statement_timeout='5s'")
        cur.execute(probe.sql_for(endpoint, str(process.pk), batch.pk, target))
        data = cur.fetchone()[0]
        if isinstance(data, str):
            data = json.loads(data)
        transaction.set_rollback(True)
    return data


def isolated_publication(endpoint, actor, *, all_missing=False):
    target = probe.requested_window(endpoint, LOCAL, now=NOW)
    side, code, shape, *_ = probe.PRODUCT[endpoint]
    source = Source.objects.create(namespace="cnemc", publisher="isolated source")
    product = Product.objects.create(
        source=source,
        code=code,
        shape=shape,
        family=shape,
        level=side,
        contract_version="cnemc.hour.v1",
        source_timezone="Asia/Shanghai",
    )
    materials = (
        publication_material()["cnemc"] if endpoint == "A01" else source_material(product, endpoint)
    )
    (material,) = [
        m for m in materials if (m["dataset"], m["version"]) == tuple(probe.PRODUCT[endpoint][3:5])
    ]
    ref = SourceReference.objects.create(source=source, **material)
    product.source_reference = ref
    product.save(update_fields=["source_reference"])
    period = Range(target.start - timedelta(hours=2), target.end + timedelta(days=1), "[)")
    city = City.objects.create(source=source, name="北京测试城", geography="110000")
    CityIdentifier.objects.create(
        source=source,
        city=city,
        code="110000",
        kind="code",
        active_period=period,
        evidence="isolated",
        source_reference=ref,
    )
    job = Job.objects.create(
        product=product,
        city=city if endpoint == "A03" else None,
        executor=actor,
        selection={"mode": "all"},
        profile="cnemc-hour-v1",
    )
    scope = f"city:{city.pk}" if endpoint == "A03" else "national"
    window = WorkWindow.objects.create(
        product=product,
        profile=job.profile,
        scope_key=scope,
        target_start=target.start,
        target_end=target.end,
        selection={"mode": "all"},
    )
    stored = target.due + timedelta(seconds=1)
    batch = Batch.objects.create(
        product=product,
        source_reference=ref,
        profile=job.profile,
        fetched_at=stored,
        acquired_at=stored,
    )
    original = Run.objects.create(
        job=job,
        window=window,
        actor=actor,
        executor=actor,
        endpoint=endpoint,
        reason="scheduled",
        scheduled_for=target.due,
        status="finished",
        request_state="responded",
        reserved_at=stored,
        fetched_at=stored,
        batch=batch,
        source_reference=ref,
        generation=1,
        owner=uuid4(),
        manifest_count=7,
    )
    second = stored + timedelta(seconds=2)
    retry_batch = Batch.objects.create(
        product=product,
        source_reference=ref,
        profile=job.profile,
        fetched_at=second,
        acquired_at=second,
    )
    retry = Run.objects.create(
        job=job,
        window=window,
        actor=actor,
        executor=actor,
        endpoint=endpoint,
        reason="retry",
        predecessor=original,
        attempt=2,
        status="finished",
        request_state="responded",
        reserved_at=second,
        fetched_at=second,
        batch=retry_batch,
        source_reference=ref,
        generation=2,
        owner=uuid4(),
        manifest_count=0,
    )
    station = None
    if side == "station":
        station = Station.objects.create(source=source, name="北京隔离站")
        StationIdentifier.objects.create(
            station=station,
            source=source,
            kind="code",
            code="1001A",
            evidence="isolated",
            source_reference=ref,
            active_period=period,
        )
        entity = SiteEpoch.objects.create(
            station=station,
            city=city,
            name=station.name,
            location_evidence="isolated",
            certainty="confirmed",
            active_period=period,
            source_reference=ref,
        )
        key_model, rev_model, entity_name, obj = (
            StationObservation,
            StationRevision,
            "site_epoch",
            "1001A",
        )
    else:
        entity = city
        key_model, rev_model, entity_name, obj = (
            CityObservation,
            CityRevision,
            "city",
            "110000",
        )
    indicators = (
        ("AQI", "PM2.5Level", "PM10Level", "SO2Level", "NO2Level", "COLevel", "O3Level")
        if endpoint == "A01"
        else ("AQI", "PM2.5", "PM10", "SO2", "NO2", "CO", "O3")
    )
    for ordinal, indicator in enumerate(indicators, 1):
        missing = all_missing or indicator in {"NO2", "NO2Level"}
        item = RunItem.objects.create(
            run=original,
            window=window,
            item_key=cell_key(entity.pk, target.start, indicator),
            object_code=obj,
            indicator=indicator,
            observed_at=target.start,
            generation=original.generation,
            owner=original.owner,
            accepted=True,
            status="accepted",
        )
        key = key_model.objects.create(
            product=product,
            **{entity_name: entity},
            indicator=indicator,
            object_code=obj,
            report_kind="hourly",
            window_definition="hourly_label_unspecified",
            standard_series="HJ633-2026" if indicator == "AQI" else "not_applicable",
            observed_at_utc=target.start,
            source_local_date=target.local.date(),
        )
        unit = (
            "1"
            if indicator == "AQI"
            else "grade"
            if indicator.endswith("Level")
            else "mg/m³"
            if indicator == "CO"
            else "µg/m³"
        )
        rev = rev_model.objects.create(
            key=key,
            actor=actor,
            revision_no=1,
            kind="initial",
            is_current=True,
            value=None if missing else 0 if indicator == "CO" else 11,
            quality="missing" if missing else "valid",
            unit=unit,
            provenance={
                "source_timezone": "Asia/Shanghai",
                "timezone_basis": "cnemc_source_local_label",
                "issue": "missing_null" if missing else "",
                "standard_basis": "document_inferred" if indicator == "AQI" else "not_applicable",
            },
        )
        Receipt.objects.create(
            batch=batch,
            collection_item=item,
            **{f"{side}_revision": rev},
            outcome="first",
            ordinal=ordinal,
            rule_version=1,
            collection_metadata={"source_time": "2026年12月05日 00时"},
        )
    return target, product, entity, station, original, batch, retry, retry_batch


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("endpoint", ["A01", "A03", "A07"])
def test_exact_sql_requires_original_identity_and_keeps_real_local_date(
    endpoint, django_user_model
):
    actor = django_user_model.objects.create_user(username="isolated-operator")
    target, product, _entity, _station, original, batch, retry, retry_batch = isolated_publication(
        endpoint, actor
    )
    data = run_sql(endpoint, original, batch, target)
    assert data["run"]["id"] == str(original.pk) and data["run"]["product"] == product.pk
    assert data["accepted"] == data["firsts"] == data["first_revisions"] == 7
    assert len(data["rows"]) == (1 if endpoint == "A01" else 7)
    assert all(
        row["source_local_date"] == "2026-12-05" and probe.stamp(row["at"]) == target.start
        for row in data["rows"]
    )
    assert run_sql(endpoint, retry, retry_batch, target)["run"] is None
    assert run_sql(endpoint, original, retry_batch, target)["run"] is None
    different = probe.requested_window(endpoint, "2026-12-05T01:00:00+08:00", now=NOW)
    assert run_sql(endpoint, original, batch, different)["run"] is None
    Run.objects.filter(pk=original.pk).update(status="expired")
    assert run_sql(endpoint, original, batch, target)["run"] is None
    Run.objects.filter(pk=original.pk).update(status="finished")
    Batch.objects.filter(pk=batch.pk).update(redacted=True)
    assert run_sql(endpoint, original, batch, target)["run"] is None


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("all_missing", [False, True])
def test_a07_real_http_keeps_missing_in_all_quality_and_zero_in_latest(
    django_user_model, all_missing
):
    actor = django_user_model.objects.create_user(username="isolated-a07-operator")
    target, product, entity, station, original, batch, *_ = isolated_publication(
        "A07", actor, all_missing=all_missing
    )
    reader = django_user_model.objects.create_user(
        username="isolated-a07-reader", password="s05-test-only"
    )
    data = run_sql("A07", original, batch, target)
    with loopback(reader) as (web, _):
        exact = web.get(
            "/api/v1/observations/query/",
            params={
                "product": product.pk,
                "site_epochs": entity.pk,
                "source": "cnemc",
                "mode": "window",
                "quality": "all",
                "window_definition": "hourly_label_unspecified",
                "report_kind": "hourly",
                "indicators": ",".join(sorted(probe.INDICATORS)),
                "start": target.start.isoformat(),
                "end": target.end.isoformat(),
                "page_size": 100,
            },
        )
        assert exact.status_code == 200
        by_indicator = {r["indicator"]: r for r in exact.json()["results"]}
        assert {
            k: (
                by_indicator[k]["revision"],
                by_indicator[k]["quality"],
                by_indicator[k]["value"],
            )
            for k in by_indicator
        } == {r["indicator"]: (r["revision"], r["quality"], r["value"]) for r in data["rows"]}
        assert by_indicator["NO2"]["quality"] == "missing" and by_indicator["NO2"]["value"] is None
        detail = web.get(
            f"/api/v1/stations/{station.pk}/",
            params={
                "product": product.pk,
                "site_epoch": entity.pk,
                "as_of": target.start.isoformat(),
            },
        )
        assert detail.status_code == 200
        latest = {r["indicator"]: r for r in detail.json()["results"]}
        if all_missing:
            assert all(
                x["quality"] == "missing" and x["value"] is None for x in by_indicator.values()
            )
            assert detail.json()["state"] == "no_data" and latest == {}
        else:
            assert set(latest) == probe.INDICATORS - {"NO2"}
            assert latest["CO"]["value"] == "0.000000" and latest["CO"]["quality"] == "valid"
        Batch.objects.filter(pk=batch.pk).update(redacted=True)
        withheld = web.get("/api/v1/observations/query/", params=exact.request.url.params)
        state = withheld.json()
        receipt = {
            "http": withheld.status_code,
            "state": state.get("state"),
            "rows": len(state.get("results", ())),
            "all_missing": all_missing,
        }
        if work_root := os.environ.get("S06_WORK_ROOT"):
            evidence = Path(work_root) / "V01" / f"a07-redaction-{all_missing}.json"
            evidence.write_text(json.dumps(receipt))
        assert (
            withheld.status_code == 200 and state["state"] == "no_data" and state["results"] == []
        )


@pytest.mark.parametrize(
    ("stdout", "expected"),
    [
        ('{"rows":[{"n":1},\n {"n":2}]}\n', {"rows": [{"n": 1}, {"n": 2}]}),
        ('{"rows":[]}\n{"rows":[]}\n', None),
        ('{"rows":[],"rows":[]}\n', None),
        ("[1,2]\n", None),
    ],
)
def test_psql_requires_one_json_object_not_one_display_line(monkeypatch, stdout, expected):
    from subprocess import CompletedProcess

    monkeypatch.setattr(
        probe.subprocess, "run", lambda *a, **k: CompletedProcess([], 0, stdout, "")
    )
    if expected is None:
        with pytest.raises(probe.Stop):
            probe.psql("SELECT 1;", "test", probe.monotonic() + 2)
    else:
        assert probe.psql("SELECT 1;", "test", probe.monotonic() + 2) == expected
