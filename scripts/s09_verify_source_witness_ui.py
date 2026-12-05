#!/usr/bin/env python3
"""One witness PASS JSON + one private account on stdin; no witness source input."""

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import monotonic
from uuid import UUID
from zoneinfo import ZoneInfo

CHINA = ZoneInfo("Asia/Shanghai")
HOUR = timedelta(hours=1)
LOCAL_LITERAL = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:00(?::00(?:\.0{1,6})?)?\+08:00")
UI_SCRIPT = Path(__file__).resolve().with_suffix(".mjs")
PRODUCT = {
    "A01": (
        "city",
        "city-list-hour",
        "L",
        "CNEMC national hourly AQI",
        "local-thesis-facts-v1",
        40,
    ),
    "A03": (
        "city",
        "city-live-hour",
        "C",
        "CNEMC city hourly observations",
        "local-thesis-city-v1",
        30,
    ),
    "A07": (
        "station",
        "station-national-hour",
        "S",
        "CNEMC national station hourly observations",
        "local-thesis-stations-v1",
        49,
    ),
}
INDICATORS = {"AQI", "PM2.5", "PM10", "SO2", "NO2", "CO", "O3"}
DB = [
    "docker",
    "exec",
    "-i",
    "aq-s09-business-db-1",
    "psql",
    "-XAtq",
    "-v",
    "ON_ERROR_STOP=1",
    "-U",
    "aq_s09_app",
    "-d",
    "aq_s09_business",
]
SQL_SETUP = "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY; SET LOCAL statement_timeout='7s'; SET LOCAL lock_timeout='1s'; SET LOCAL TIME ZONE 'UTC';"


class Stop(Exception):
    pass


def need(ok, tag):
    if not ok:
        raise Stop(tag)


def stamp(value):
    time = datetime.fromisoformat(value)
    need(time.tzinfo is not None, "timezone_offset_required")
    return time.astimezone(UTC)


@dataclass(frozen=True)
class Window:
    local: datetime
    start: datetime
    end: datetime
    due: datetime


def requested_window(endpoint, literal, *, now=None):
    need(LOCAL_LITERAL.fullmatch(literal), "expected_beijing_whole_hour_with_offset")
    try:
        local = datetime.fromisoformat(literal)
    except ValueError:
        raise Stop("invalid_beijing_calendar_time") from None
    zoned = local.astimezone(CHINA)
    need(
        zoned.replace(tzinfo=None) == local.replace(tzinfo=None),
        "offset_not_beijing_local",
    )
    now = datetime.now(UTC) if now is None else now
    start = local.astimezone(UTC)
    due = (local + timedelta(minutes=PRODUCT[endpoint][-1])).astimezone(UTC)
    need(start <= now, "future_observation_hour")
    need(due <= now, "scheduled_slot_still_future")
    return Window(local, start, start + HOUR, due)


def unique(items):
    fields = dict(items)
    if len(fields) != len(items):
        raise Stop("duplicate_reconciler_fields")
    return fields


def frontend_root(candidate):
    if candidate is None:
        # The default works if the paired Python/JS files are archived in the
        # backend repo's scripts/ directory, with independent sibling repos.
        candidate = Path(__file__).resolve().parents[2] / "air-quality-frontend"
    candidate = candidate.resolve()
    need(
        (candidate / "package.json").is_file()
        and (candidate / "node_modules" / "@playwright" / "test" / "package.json").is_file(),
        "frontend_root_or_playwright_missing",
    )
    need(UI_SCRIPT.is_file(), "paired_browser_probe_missing")
    return candidate


def witnesses(path, endpoint, run, batch, target, *, now=None):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as stream:
        status = os.fstat(stream.fileno())
        need(
            stat.S_ISREG(status.st_mode) and status.st_nlink == 1 and 0 < status.st_size < 32768,
            "reconciler_receipt_size_or_type",
        )
        b = stream.read(32769)
    need(len(b) == status.st_size, "reconciler_receipt_changed")
    w = json.loads(b, object_pairs_hook=unique)
    need(type(w) is dict, "reconciler_receipt_shape")
    need(
        w.get("result") == "PASS"
        and w.get("endpoint") == endpoint
        and w.get("run") == run
        and w.get("batch") == batch
        and w.get("mismatched_fields") == []
        and w.get("observed_at")
        and stamp(w["observed_at"]) == target.start
        and w.get("source_local_date") == target.local.date().isoformat(),
        "reconciler_fixed_identity",
    )
    need(
        target.due <= stamp(w["fetched_at"]) <= (datetime.now(UTC) if now is None else now),
        "reconciler_wrong_fetch_time",
    )
    need(
        type(w["items"]) is int
        and 0 < w["items"] <= 14336
        and type(w["objects"]) is int
        and 0 < w["objects"] <= 2048
        and type(w["receipts"]) is int
        and 0 < w["receipts"] <= w["items"],
        "reconciler_count_bounds",
    )
    need(w["outcomes"] == {"first": w["receipts"]}, "reconciler_not_all_first_receipts")
    if endpoint == "A01":
        need(w["objects"] == w["cities"] == 338, "reconciler_national_338")
    if endpoint == "A03":
        need(w["objects"] == w["cities"] == 1, "reconciler_single_city")
    return w, hashlib.sha256(b).hexdigest()


def sql_for(endpoint, run, batch, target):
    side, code, shape, dataset, edition, _phase = PRODUCT[endpoint]
    run = str(UUID(run))
    need(type(batch) is int and 0 < batch < 2**53, "batch_safe_range")
    at, due = target.start.isoformat(), target.due.isoformat()
    local_date = target.local.date().isoformat()
    station = side == "station"
    city_condition = {
        "A01": "TRUE",
        "A03": "ci.code='110000' AND j.city_id=city.id AND w.scope_key='city:' || city.id::text",
        "A07": "TRUE",
    }[endpoint]
    if endpoint != "A03":
        city_condition += " AND j.city_id IS NULL AND w.scope_key='national'"
    dims = (
        "e.id AS entity, st.id AS station, e.name AS station_name, si.code AS station_code,"
        if station
        else "city.id AS entity, NULL::bigint AS station, NULL::text AS station_name, NULL::text AS station_code,"
    )
    owner = (
        """JOIN observations_siteepoch e ON e.id=k.site_epoch_id AND e.active_period @> run.observed_at
            JOIN observations_station st ON st.id=e.station_id AND st.source_id=run.source_id
            JOIN observations_stationidentifier si ON si.station_id=st.id AND si.source_id=run.source_id
               AND si.active_period @> run.observed_at AND si.code=i.object_code AND si.kind='code'
            JOIN observations_city city ON city.id=e.city_id AND city.source_id=run.source_id"""
        if station
        else "JOIN observations_city city ON city.id=k.city_id AND city.source_id=run.source_id"
    )
    return f"""WITH run AS MATERIALIZED (
      SELECT r.id,r.job_id,r.window_id,b.id AS batch,p.id AS product,p.source_id,w.target_start AS observed_at,
             r.scheduled_for, r.manifest_count, r.fetched_at, ref.credit, ref.version, r.generation,r.owner
      FROM collection_run r JOIN collection_job j ON j.id=r.job_id AND NOT j.disposed AND j.validation_grant_id IS NULL
      JOIN collection_workwindow w ON w.id=r.window_id AND NOT w.disposed AND w.product_id=j.product_id AND w.profile=j.profile
      JOIN observations_product p ON p.id=w.product_id AND NOT p.synthetic
      JOIN observations_source s ON s.id=p.source_id AND s.namespace='cnemc'
      JOIN observations_batch b ON b.id=r.batch_id AND b.profile=w.profile AND b.product_id=p.id AND NOT b.redacted
      JOIN observations_sourcereference ref ON ref.id=r.source_reference_id AND ref.id=b.source_reference_id AND ref.source_id=p.source_id
      WHERE r.id='{run}'::uuid AND b.id={batch} AND r.endpoint='{endpoint}' AND r.reason='scheduled'
        AND r.status='finished' AND r.request_state='responded' AND r.validation_grant_id IS NULL
        AND r.predecessor_id IS NULL AND r.attempt=1 AND r.request_id IS NULL
        AND r.fetched_at=b.fetched_at AND r.fetched_at>=r.scheduled_for
        AND r.reserved_at=b.acquired_at AND r.executor_id=j.executor_id
        AND p.code='{code}' AND p.shape='{shape}' AND p.contract_version='cnemc.hour.v1'
        AND p.family='{shape}' AND p.level='{side}' AND p.source_timezone='Asia/Shanghai' AND w.expected IS NULL
        AND w.profile='cnemc-hour-v1' AND w.selection='{{"mode":"all"}}'::jsonb AND r.owner IS NOT NULL
        AND ref.dataset='{dataset}' AND ref.version='{edition}' AND w.target_start='{at}'::timestamptz
        AND w.target_end=w.target_start+interval '1 hour' AND r.scheduled_for='{due}'::timestamptz
    ), items AS MATERIALIZED (
      SELECT i.* FROM run JOIN collection_runitem i ON i.run_id=run.id AND i.window_id=run.window_id AND i.observed_at=run.observed_at
        AND i.generation=run.generation AND i.owner=run.owner AND i.local_report_date IS NULL
    ), facts AS MATERIALIZED (
      SELECT i.id AS item, r.id AS receipt, k.id AS key, v.id AS revision, {dims}
             city.id AS city, ci.code AS city_code, city.name AS city_name,
             ci.map_place_id AS place, ci.map_valid_from AS place_from,
             k.observed_at_utc AS at, run.fetched_at, run.product, run.credit, k.indicator,
             k.report_kind,k.window_definition,k.standard_series,k.source_local_date,
             v.quality,v.value::text AS value,v.unit, v.limit_value::text AS censor_limit,v.limit_operator AS censor_direction,
             v.provenance->>'source_timezone' AS source_timezone,v.provenance->>'timezone_basis' AS timezone_basis,
             v.provenance->>'standard_basis' AS standard_basis,v.provenance->>'issue' AS issue,
             r.collection_metadata->>'source_time' AS source_time
      FROM run JOIN items i ON i.accepted AND i.status='accepted'
      JOIN observations_receipt r ON r.batch_id=run.batch AND r.collection_item_id=i.id AND r.outcome='first'
      JOIN observations_{side}revision v ON v.id=r.{side}_revision_id AND v.kind='initial' AND v.revision_no=1
          AND v.is_current AND NOT v.candidate AND v.raw_value IS NULL AND v.raw_unit IS NULL
      JOIN observations_{side}observation k ON k.id=v.key_id AND k.product_id=run.product AND NOT k.disputed AND NOT k.retired
          AND k.indicator=i.indicator AND k.object_code=i.object_code AND k.observed_at_utc=i.observed_at
          AND k.source_local_date='{local_date}'::date AND k.local_report_date IS NULL
      {owner}
      JOIN observations_cityidentifier ci ON ci.city_id=city.id AND ci.source_id=run.source_id AND ci.kind='code' AND ci.active_period @> run.observed_at
        {"" if station else "AND ci.code=i.object_code"}
      JOIN collection_job j ON j.id=run.job_id JOIN collection_workwindow w ON w.id=run.window_id
      WHERE {city_condition}
        AND r.city_revision_id IS {"NULL" if station else "NOT NULL"}
        AND r.station_revision_id IS {"NOT NULL" if station else "NULL"}
    ), representative AS (
      SELECT entity, count(*) n, count(DISTINCT indicator) ind, count(*) FILTER(WHERE quality='valid' AND value IS NOT NULL) valid_n,
             count(*) FILTER(WHERE quality='valid' AND value::numeric=0) true_zeros
      FROM facts WHERE city_code='110000' GROUP BY entity
      ORDER BY n DESC, ind DESC, valid_n DESC, true_zeros DESC, entity LIMIT 1
    ), selected AS (
      SELECT f.* FROM facts f WHERE
      {"f.indicator = 'AQI'" if endpoint == "A01" else "f.city_code='110000'" if endpoint == "A03" else "f.entity=(SELECT entity FROM representative)"}
    )
    SELECT json_build_object('run',(SELECT row_to_json(safe) FROM (SELECT id,batch,product,observed_at,scheduled_for,manifest_count,fetched_at,credit,version FROM run) safe),'items',(SELECT count(*) FROM items),
      'object_count',(SELECT count(DISTINCT object_code) FROM items),'accepted',(SELECT count(*) FROM items WHERE accepted),
      'firsts',(SELECT count(*) FROM facts),'first_items',(SELECT count(DISTINCT item) FROM facts),
      'first_revisions',(SELECT count(DISTINCT revision) FROM facts),
      'rows',coalesce((SELECT json_agg(selected ORDER BY city,indicator) FROM selected),'[]'::json));"""


def timeout_left(deadline, ceiling):
    left = deadline - monotonic()
    need(left > 0, "quiet_slot_wall_budget")
    return min(left, ceiling)


def psql(query, tag, deadline):
    try:
        proc = subprocess.run(
            DB,
            input=f"{SQL_SETUP}\n{query}\nROLLBACK;\n",
            text=True,
            capture_output=True,
            timeout=timeout_left(deadline, 10),
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise Stop(tag + "_transport") from None
    if proc.returncode:
        kind = (
            "statement_timeout"
            if "statement timeout" in proc.stderr
            else "lock_timeout"
            if "lock timeout" in proc.stderr
            else "error"
        )
        raise Stop(tag + "_" + kind)
    # psql emits the whitespace inside json_agg(composite) verbatim, including newlines.
    # Decode exactly one JSON document, not one display line. Never echo its contents.
    need(0 < len(proc.stdout) <= 4 * 1024 * 1024, tag + "_no_result")
    try:
        data = json.loads(proc.stdout, object_pairs_hook=unique)
    except (ValueError, RecursionError):
        raise Stop(tag + "_invalid_json") from None
    need(isinstance(data, dict), tag + "_not_object")
    return data


def facts_for(endpoint, w, target, deadline):
    facts = psql(sql_for(endpoint, w["run"], w["batch"], target), "fixed_batch_sql", deadline)
    run, rows = facts["run"], facts["rows"]
    need(
        run
        and run["id"] == w["run"]
        and run["batch"] == w["batch"]
        and stamp(run["observed_at"]) == target.start
        and stamp(run["scheduled_for"]) == target.due
        and stamp(run["fetched_at"]) == stamp(w["fetched_at"]),
        "sql_fixed_run_batch_stamp",
    )
    need(
        facts["items"] == w["items"] == run["manifest_count"]
        and facts["object_count"] == w["objects"],
        "sql_witness_coverage",
    )
    need(
        facts["accepted"]
        == facts["firsts"]
        == facts["first_items"]
        == facts["first_revisions"]
        == w["receipts"],
        "sql_witness_first_lineage",
    )
    need(
        len({r["revision"] for r in rows}) == len(rows)
        and all(
            stamp(r["at"]) == target.start
            and r["source_local_date"] == target.local.date().isoformat()
            for r in rows
        ),
        "sql_unique_same_time_rows",
    )
    if endpoint == "A01":
        need(
            len(rows) == 338
            and len({r["city"] for r in rows}) == 338
            and all(r["standard_series"] == "HJ633-2026" for r in rows),
            "sql_national_aqi_identity",
        )
        need(sum(r["city_code"] == "110000" for r in rows) == 1, "sql_beijing_identity")
    else:
        need(
            len(rows) == 7
            and {r["indicator"] for r in rows} == INDICATORS
            and len({r["entity"] for r in rows}) == 1
            and {r["window_definition"] for r in rows} == {"hourly_label_unspecified"},
            "sql_representative_seven_first_rows",
        )
    return facts


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--endpoint", choices=PRODUCT, required=True)
    p.add_argument("--run", type=UUID, required=True)
    p.add_argument(
        "--local-hour",
        required=True,
        help="Beijing whole hour, e.g. 2026-12-05T20:00:00+08:00",
    )
    p.add_argument(
        "--frontend-root",
        type=Path,
        help="Frontend checkout; auto-detected beside archived backend repo",
    )
    p.add_argument("--batch", type=int, required=True)
    p.add_argument("--witness-pass", type=Path, required=True)
    p.add_argument("--live", action="store_true")
    args = p.parse_args()
    rec = {
        "status": "FAIL",
        "endpoint": args.endpoint,
        "run": str(args.run),
        "batch": args.batch,
        "sql": "repeatable read/read only/rollback (7s statement, 1s lock)",
        "business_writes": 0,
        "source_requests": 0,
    }
    try:
        need(0 < args.batch < 2**53, "batch_safe_range")
        target = requested_window(args.endpoint, args.local_hour)
        rec.update(
            local_hour=target.local.isoformat(),
            observed_at=target.start.isoformat(),
            scheduled_for=target.due.isoformat(),
        )
        w, receipt_digest = witnesses(
            args.witness_pass, args.endpoint, str(args.run), args.batch, target
        )
        rec["witness_pass_sha256"] = receipt_digest
        if not args.live:
            rec["status"] = "NOT RUN"
            rec["preflight"] = "PASS"
            print(json.dumps(rec, ensure_ascii=False))
            return 0
        front = frontend_root(args.frontend_root)
        entered = monotonic()
        s = psql(
            "SELECT json_build_object('inflight',(SELECT count(*) FROM collection_run WHERE status IN ('pending','running')), 'next_due',(SELECT min(next_due_at) FROM collection_job WHERE enabled AND NOT disposed AND plan_state='active'), 'clock',clock_timestamp(),'read_only',current_setting('transaction_read_only'));",
            "quiet_slot_sql",
            entered + 10,
        )
        rec["guard"] = s
        need(
            s["read_only"] == "on"
            and s["inflight"] == 0
            and s["next_due"]
            and (stamp(s["next_due"]) - stamp(s["clock"])).total_seconds() >= 75,
            "guard_no_quiet_slot",
        )
        deadline = entered + 70
        image = subprocess.run(
            ["docker", "inspect", "--format", "{{.Image}}", "aq-s09-business-web-1"],
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout_left(deadline, 3),
        )
        need(
            image.returncode == 0 and re.fullmatch("sha256:[0-9a-f]{64}", image.stdout.strip()),
            "web_image",
        )
        rec["web_image"] = image.stdout.strip()
        facts = facts_for(args.endpoint, w, target, deadline)
        credentials = json.loads(sys.stdin.read(4096))
        need(
            type(credentials) is dict
            and set(credentials) == {"username", "password"}
            and all(isinstance(v, str) and v for v in credentials.values()),
            "credential_shape",
        )
        proc = subprocess.run(
            ["node", str(UI_SCRIPT)],
            cwd=front,
            input=json.dumps(
                {"account": credentials, "endpoint": args.endpoint, "facts": facts},
                ensure_ascii=False,
            ),
            text=True,
            capture_output=True,
            check=False,
            timeout=timeout_left(deadline, 53),
        )
        b = json.loads(proc.stdout)
        rec["browser"] = b
        need(proc.returncode == 0 and b["status"] == "PASS", "authenticated_ui")
        after = facts_for(args.endpoint, w, target, deadline)
        need(after == facts, "fixed_batch_oracle_changed")
        rec["sql_before_after_equal"] = True
        rec["sql_counts"] = {
            k: facts[k] for k in ("items", "object_count", "accepted", "firsts", "first_revisions")
        }
        rec["probe_sha256"] = {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in (Path(__file__), UI_SCRIPT)
        }
        rec["status"] = "PASS"
    except Stop as exc:
        rec["failure"] = str(exc)
    except (
        ValueError,
        TypeError,
        KeyError,
        OSError,
        subprocess.SubprocessError,
    ) as exc:
        rec["failure"] = "verification_" + type(exc).__name__
    print(json.dumps(rec, ensure_ascii=False, indent=2))
    return 0 if rec["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
