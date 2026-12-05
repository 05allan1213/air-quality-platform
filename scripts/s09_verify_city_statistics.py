"""Audit the first 12 Beijing A03 hours against the live, read-only research API.

Run with the ordinary local reader JSON on stdin. Pass --browser to check the
formal workbench instead of calling the analysis API directly. Stdout holds only
the audit summary in either mode.
"""

import argparse
import json
import subprocess
import sys
from collections import Counter
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.request import HTTPRedirectHandler
from zoneinfo import ZoneInfo

from s01_runtime import Client

BASE = "http://127.0.0.1:8099"
SOURCE = "cnemc"
LABEL = "hourly_label_unspecified"
TZ = ZoneInfo("Asia/Shanghai")
HOUR = timedelta(hours=1)
START = datetime.fromisoformat("2026-12-05T02:00:00+08:00")
END = START + 12 * HOUR
METRICS = ("PM2.5", "PM10")
SQL = """
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout = '3s';
SET LOCAL lock_timeout = '400ms';
SET LOCAL TIME ZONE 'UTC';
WITH windows AS (
    SELECT r.id AS run, w.id AS window_id, w.target_start AS hour, p.id AS product,
           i.city_id, i.code, b.id AS batch, b.fetched_at, ref.credit, ref.version
      FROM collection_run r JOIN collection_workwindow w ON w.id=r.window_id AND NOT w.disposed
      JOIN collection_job j ON j.id=r.job_id AND j.product_id=w.product_id
      JOIN observations_batch b ON b.id=r.batch_id AND b.product_id=j.product_id AND NOT b.redacted
      JOIN observations_product p ON p.id=j.product_id AND NOT p.synthetic
      JOIN observations_source src ON src.id=p.source_id AND src.namespace='cnemc'
      JOIN observations_sourcereference ref ON ref.id=r.source_reference_id AND ref.id=b.source_reference_id
           AND ref.source_id=p.source_id AND ref.version='local-thesis-city-v1'
      JOIN observations_cityidentifier i ON i.city_id=j.city_id AND i.source_id=p.source_id AND i.kind='code'
           AND i.code='110000' AND i.active_period @> w.target_start
     WHERE p.id=2 AND p.code='city-live-hour' AND p.shape='C' AND r.endpoint='A03'
       AND r.status='finished' AND r.request_state='responded' AND r.manifest_count=7
       AND w.target_end=w.target_start+interval '1 hour' AND w.expected IS NULL
       AND w.target_start >= :'start'::timestamptz AND w.target_start < :'end'::timestamptz
), facts AS (
    SELECT w.hour AS at, w.batch, w.fetched_at, w.credit, k.id AS key, k.indicator,
           v.id AS revision, v.value::text, v.quality, v.is_current, k.retired, k.disputed
      FROM windows w JOIN observations_receipt receipt ON receipt.batch_id=w.batch AND receipt.outcome='first'
      JOIN collection_runitem i ON i.id=receipt.collection_item_id AND i.accepted
           AND i.run_id=w.run AND i.window_id=w.window_id AND i.observed_at=w.hour AND i.object_code=w.code
      JOIN observations_cityrevision v ON v.id=receipt.city_revision_id
           AND v.kind='initial' AND v.revision_no=1 AND NOT v.candidate
      JOIN observations_cityobservation k ON k.id=v.key_id AND k.product_id=w.product AND k.city_id=w.city_id
           AND k.observed_at_utc=i.observed_at AND k.indicator=i.indicator AND k.object_code=i.object_code
     WHERE k.indicator IN ('PM2.5','PM10') AND k.window_definition='hourly_label_unspecified'
       AND k.report_kind='hourly' AND k.standard_series='not_applicable' AND v.unit='µg/m³'
       AND (SELECT count(*) FROM observations_receipt other WHERE other.city_revision_id=v.id
            AND other.outcome IN ('first','content_changed'))=1
)
SELECT json_build_object(
    'windows', (SELECT json_agg(json_build_object('hour',hour,'batch',batch,'city',city_id,
                         'product',product,'version',version) ORDER BY hour) FROM windows),
    'facts', (SELECT json_agg(f ORDER BY at,indicator) FROM facts f)
);
COMMIT;
"""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def at(value):
    return datetime.fromisoformat(value)


def number(actual, expected):
    if expected is None:
        assert actual is None
    else:
        assert abs(Decimal(str(actual)) - expected) < Decimal("1e-10")


def oracle():
    raw = subprocess.run(
        [
            "docker",
            "exec",
            "-i",
            "aq-s09-business-db-1",
            "psql",
            "-XAtq",
            "-v",
            "ON_ERROR_STOP=1",
            "-v",
            f"start={START.isoformat()}",
            "-v",
            f"end={END.isoformat()}",
            "-U",
            "aq_s09_app",
            "-d",
            "aq_s09_business",
        ],
        input=SQL,
        text=True,
        capture_output=True,
        check=True,
        timeout=8,
    )
    data = json.loads(raw.stdout)
    hours = [START + i * HOUR for i in range(12)]
    assert [at(row["hour"]) for row in data["windows"]] == hours
    assert len({row["batch"] for row in data["windows"]}) == len(hours)
    for row in data["facts"]:
        row["at"] = at(row["at"])
        row["value"] = Decimal(row["value"]) if row["value"] is not None else None
    facts = {(row["indicator"], row["at"]): row for row in data["facts"]}
    assert len(facts) == len(data["facts"]) == len(METRICS) * len(hours)
    assert set(facts) == {(metric, instant) for metric in METRICS for instant in hours}
    assert all(r["is_current"] and not r["retired"] and not r["disputed"] for r in facts.values())
    return data["windows"], facts


def effective(rows):
    return [row for row in rows if row["quality"] == "valid" and row["value"] is not None]


def base_payload(metrics, method, grain, *, city, product):
    return {
        "method": method,
        "method_version": "s05.v1",
        "grain": grain,
        "selection": {
            "product": product,
            "source": SOURCE,
            "cities": [city],
            "scope": "formal",
            "indicators": metrics,
            "units": dict.fromkeys(metrics, "µg/m³"),
            "standard_series": dict.fromkeys(metrics, "not_applicable"),
            "start": START.isoformat(),
            "end": END.isoformat(),
            "report_kind": "hourly",
            "window_definition": LABEL,
            "quality": "reliable",
        },
    }


def call(client, action, payload, receipt):
    status, data = client.call(f"/api/v1/analysis/{action}/", payload)
    receipt.setdefault("http", []).append(status)
    if status != 200 and isinstance(data, dict):
        code = data.get("code")
        if code in {
            "database_unavailable",
            "csrf_failed",
            "use_denied",
            "input_changed",
            "invalid_request",
        }:
            receipt["api_error"] = code
    assert status == 200
    return data


def coverage(actual, rows):
    assert (actual["E"], actual["O"], actual["V"]) == (None, len(rows), len(effective(rows)))
    assert actual["denominator_state"] == "denominator_unknown"
    assert actual["received_ratio"] is None and actual["valid_ratio"] is None


def common_checks(result, payload, facts):
    assert result["state"] == "ok" and result["source_timezone"] == TZ.key
    assert result["method"] == payload["method"] and result["grain"] == payload["grain"]
    for k, value in payload["selection"].items():
        assert (
            result["selection"][k] == value
            if k not in {"start", "end"}
            else at(result["selection"][k]) == at(value)
        )
    assert at(result["requested_window"]["start"]) == START
    assert at(result["requested_window"]["end"]) == END
    assert result["conclusion"]["state"] == "denominator_unknown"
    assert result["calendar_versions"] == []
    metrics = payload["selection"]["indicators"]
    assert len(result["columns"]) == len(metrics)
    assert result["chart"]["resolution"] == "exact"
    chart = result["chart"]["points"]
    assert len(chart) == len(facts)
    actual = {(metrics[p["pos"]], at(p["at"])): p for p in chart}
    assert set(actual) == set(facts)
    for coord, source in facts.items():
        row = actual[coord]
        assert row["key_id"] == source["key"] and row["quality"] == source["quality"]
        assert row["expected"] is None
        number(row["value"], source["value"])
    assert set(result["attribution"]) == {row["credit"] for row in facts.values()}
    for pos, (column, metric) in enumerate(zip(result["columns"], metrics, strict=True)):
        assert column["pos"] == pos and column["indicator"] == metric
        assert column["entity"] == payload["selection"]["cities"][0]
        assert (column["unit"], column["standard_series"]) == ("µg/m³", "not_applicable")
        coverage(column, [row for row in facts.values() if row["indicator"] == metric])


def quantile(values, q):
    index = (len(values) - 1) * Decimal(q)
    lo = int(index)
    hi = min(lo + 1, len(values) - 1)
    return values[lo] + (values[hi] - values[lo]) * (index - lo)


def verify_bucket(bucket, start, end, rows):
    assert at(bucket["start"]) == start and at(bucket["end"]) == end
    assert bucket["conclusion"]["state"] == "denominator_unknown"
    coverage(bucket, rows)
    valid = effective(rows)
    values = sorted(row["value"] for row in valid)
    assert values, "selected real-data bucket requires an effective sample"
    q1, median, q3 = [quantile(values, q) for q in ("0.25", "0.5", "0.75")]
    fence = Decimal("1.5") * (q3 - q1)
    for key, value in {
        "mean": sum(values) / len(values),
        "median": median,
        "minimum": values[0],
        "maximum": values[-1],
    }.items():
        number(bucket[key], value)
    for key, value in {
        "q1": q1,
        "median": median,
        "q3": q3,
        "lower_whisker": min(v for v in values if v >= q1 - fence),
        "upper_whisker": max(v for v in values if v <= q3 + fence),
    }.items():
        number(bucket["box"][key], value)
    assert bucket["box"]["n"] == len(valid)
    for key, value in (("minimum", values[0]), ("maximum", values[-1])):
        times = [r["at"] for r in valid if r["value"] == value]
        assert at(bucket[key + "_at"]) == min(times) and bucket[key + "_ties"] == len(times)


def verify_details(client, payload, report, result, facts, drilldown):
    found = []
    cursor = None
    metrics = payload["selection"]["indicators"]
    expected_order = sorted(facts, key=lambda coord: (coord[1], metrics.index(coord[0])))
    request = payload | {"input_version": result["input_version"], "page_size": 7} | drilldown
    # Bound page reads by the SQL cardinality. A server cursor cannot prolong this audit.
    for _ in range((len(facts) + 6) // 7):
        page = call(client, "details", request | ({"cursor": cursor} if cursor else {}), report)
        assert page["state"] == "ok" and page["page"]["page_size"] == 7
        for row in page["results"]:
            coord = (row["indicator"], at(row["observed_at"]))
            source = facts[coord]
            assert row["pos"] == metrics.index(coord[0])
            assert (row["key"], row["revision"], row["quality"]) == (
                source["key"],
                source["revision"],
                source["quality"],
            )
            assert row["entity"] == payload["selection"]["cities"][0]
            assert row["source"] == SOURCE and row["product"] == payload["selection"]["product"]
            assert row["unit"] == "µg/m³" and row["standard_series"] == "not_applicable"
            assert row["window_definition"] == LABEL and not row["synthetic"]
            assert (
                row["attribution"] == source["credit"]
                and row["fetched_at_basis"] == "contributing_batch"
            )
            assert at(row["fetched_at"]) == at(source["fetched_at"])
            number(row["value"], source["value"])
            found.append(coord)
        cursor = page["page"]["next_cursor"]
        if cursor is None:
            break
    assert cursor is None and found == expected_order
    report.update(state="PASS", rows=len(found), pages=len(report["http"]))


def browser_check(account, city, product, facts):
    frontend = Path(__file__).resolve().parents[2] / "air-quality-frontend"
    payload = {
        "account": account,
        "oracle": {
            "city": city,
            "product": product,
            "start": START.isoformat(),
            "end": END.isoformat(),
            "facts": [
                {
                    **{
                        key: row[key]
                        for key in ("indicator", "key", "quality", "revision", "credit")
                    },
                    "at": row["at"].isoformat(),
                    "value": str(row["value"]) if row["value"] is not None else None,
                }
                for row in facts.values()
            ],
        },
    }
    output = subprocess.run(
        ["node", "scripts/verify-live-city-statistics.mjs"],
        cwd=frontend,
        input=json.dumps(payload, ensure_ascii=False),
        text=True,
        capture_output=True,
        timeout=120,
    )
    return output.returncode, json.loads(output.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", action="store_true", help="verify the browser instead of API")
    args = parser.parse_args()
    stages = {
        name: {"state": "NOT RUN"}
        for name in (
            "original_sql",
            "reader_session",
            "statistics_hour",
            "statistics_day",
            "statistics_effective_details",
            "pearson",
            "pearson_paired_details",
        )
    }
    summary = {"checks": stages, "frontend": "NOT RUN"}
    phase = "original_sql"
    try:
        windows, facts = oracle()
        stages[phase].update(state="PASS", first_receipts=len(facts))
        city, product = windows[0]["city"], windows[0]["product"]
        assert all(w["city"] == city and w["product"] == product for w in windows)
        summary.update(
            endpoint="A03",
            product=product,
            city_source_code="110000",
            batches=[w["batch"] for w in windows],
            source_version=windows[0]["version"],
            interval_half_open_asia_shanghai=[START.isoformat(), END.isoformat()],
            hours=len(windows),
        )

        if args.browser:
            phase = "frontend"
            status, browser = browser_check(json.load(sys.stdin), city, product, facts)
            summary.update(frontend="PASS" if status == 0 else "FAIL", browser=browser)
            return status

        phase = "reader_session"
        client = Client(BASE)
        client.http.add_handler(NoRedirect())
        account = json.load(sys.stdin)
        client.login(**account)
        status, user = client.call("/api/v1/me/")
        assert status == 200 and user["username"] == account["username"]
        caps_http, capabilities = client.call("/api/v1/me/capabilities/")
        assert caps_http == 200 and capabilities == {"workspaces": ["user"], "actions": []}
        stages[phase].update(state="PASS", http=[status, caps_http])

        selected = {k: row for k, row in facts.items() if k[0] == METRICS[0]}
        rows = list(selected.values())
        for grain in ("hour", "day"):
            phase = f"statistics_{grain}"
            request = base_payload([METRICS[0]], "statistics", grain, city=city, product=product)
            result = call(client, "statistics", request, stages[phase])
            common_checks(result, request, selected)
            assert result["whole_period_mean"] is None and result["partial_mean"] is None
            assert result["anomalies"]["state"] == "insufficient_samples"
            buckets = result["buckets"]
            if grain == "hour":
                assert len(buckets) == len(rows)
                for bucket, row in zip(buckets, rows, strict=True):
                    verify_bucket(bucket, row["at"], row["at"] + HOUR, [row])
            else:
                assert len({r["at"].astimezone(TZ).date() for r in rows}) == len(buckets) == 1
                verify_bucket(buckets[0], START, END, rows)
            edges = (0, 10, 25, 50, 100, 200, 500)
            histogram = Counter(sum(r["value"] >= edge for edge in edges) for r in effective(rows))
            assert result["distribution"] == [
                {"lower": lo, "upper": hi, "n": histogram[i]}
                for i, (lo, hi) in enumerate(zip((None, *edges), (*edges, None), strict=True))
            ]
            stages[phase].update(
                state="PASS",
                indicator=METRICS[0],
                buckets=len(buckets),
                exact_points=len(rows),
                distribution_bins=len(edges) + 1,
                E=None,
                O=len(rows),
                V=len(effective(rows)),
                whole_period_mean=None,
            )
        phase = "statistics_effective_details"
        verify_details(
            client,
            request,
            stages[phase],
            result,
            {k: row for k, row in selected.items() if effective([row])},
            result["buckets"][0]["drilldown"],
        )

        phase = "pearson"
        request = base_payload(list(METRICS), "pearson", "hour", city=city, product=product)
        result = call(client, "statistics", request, stages[phase])
        common_checks(result, request, facts)
        hours = [at(w["hour"]) for w in windows]
        paired = [h for h in hours if len(effective([facts[metric, h] for metric in METRICS])) == 2]
        assert 0 < len(paired) < 30 and result["actual_pairs"] == len(paired)
        assert result["E_common"] is None and result["P"] is None and result["paired_ratio"] is None
        assert result["expected_common_windows"] == []
        assert result["pearson"] is None and result.get("pearson_pairs") is None
        assert (
            result["interpretation"]
            == "exploratory_pearson_seasonality_autocorrelation_missingness"
        )
        stages[phase].update(
            state="PASS",
            indicators=METRICS,
            actual_pairs=len(paired),
            threshold=30,
            threshold_branch="NOT RUN: unknown denominator takes precedence",
            conclusion="denominator_unknown",
            E_common=None,
            P=None,
            coefficient=None,
            scatter_points_disclosed=0,
            exact_points=len(facts),
        )

        phase = "pearson_paired_details"
        drilldown = result["paired_drilldown"]
        assert drilldown["support"] == "paired"
        assert at(drilldown["bucket"]["start"]) == START and at(drilldown["bucket"]["end"]) == END
        verify_details(
            client,
            request,
            stages[phase],
            result,
            {(metric, h): facts[metric, h] for metric in METRICS for h in paired},
            drilldown,
        )
        return 0
    except Exception as exc:
        if phase == "frontend":
            summary["frontend"] = "FAIL"
            summary["browser"] = {}
        failure = summary["browser"] if phase == "frontend" else stages[phase]
        failure.update(state="FAIL", failure_type=type(exc).__name__)
        # A local source line identifies assertion failures without exposing payloads.
        trace = exc.__traceback__
        while trace.tb_next is not None:
            trace = trace.tb_next
        if trace.tb_frame.f_code.co_filename == __file__:
            failure["assertion_line"] = trace.tb_lineno
        return 1
    finally:
        print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    raise SystemExit(main())
