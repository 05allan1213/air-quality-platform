"""Verify live S09 A07 station comparison using original persisted batch receipts.

Run from the backend checkout with the reader account JSON on stdin. The sibling
frontend checkout needs Playwright and Chrome; the live stack stays on port 8099.
Only the summary reaches stdout; the account and per-point oracle travel by pipe.
"""

import json
import subprocess
import sys
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
BATCHES = [9, 12, 15]
START = "2026-12-04T18:00:00+00:00"
END = "2026-12-04T21:00:00+00:00"
SQL = """
BEGIN READ ONLY;
SET LOCAL statement_timeout = '4s';
SET LOCAL lock_timeout = '500ms';
WITH publication AS (
    SELECT r.id AS run, b.id AS batch, w.id AS window_id, w.target_start AS hour,
           p.id AS product, p.source_id, ref.version
    FROM collection_run r
    JOIN collection_workwindow w ON w.id=r.window_id AND NOT w.disposed
    JOIN observations_batch b ON b.id=r.batch_id AND b.product_id=w.product_id AND NOT b.redacted
    JOIN observations_product p ON p.id=w.product_id AND NOT p.synthetic
    JOIN observations_source src ON src.id=p.source_id AND src.namespace='cnemc'
    JOIN observations_sourcereference ref ON ref.id=r.source_reference_id
         AND ref.id=b.source_reference_id AND ref.source_id=p.source_id
    WHERE b.id IN (9,12,15) AND p.id=3 AND p.shape='S' AND p.code='station-national-hour'
      AND r.status='finished' AND r.request_state='responded' AND r.endpoint='A07'
      AND w.expected IS NULL AND ref.version='local-thesis-stations-v1'
), facts AS (
    SELECT p.hour AS at, e.id AS entity, e.station_id, e.city_id, e.name,
           k.id AS key, v.value::text, v.quality, v.is_current, k.retired, k.disputed
    FROM publication p
    JOIN observations_receipt receipt ON receipt.batch_id=p.batch AND receipt.outcome='first'
    JOIN collection_runitem i ON i.id=receipt.collection_item_id AND i.accepted
         AND i.run_id=p.run AND i.window_id=p.window_id AND i.observed_at=p.hour
    JOIN observations_stationrevision v ON v.id=receipt.station_revision_id
         AND v.kind='initial' AND v.revision_no=1
    JOIN observations_stationobservation k ON k.id=v.key_id AND k.product_id=p.product
         AND k.observed_at_utc=i.observed_at AND k.indicator=i.indicator AND k.object_code=i.object_code
    JOIN observations_siteepoch e ON e.id=k.site_epoch_id AND e.active_period @> p.hour
         AND e.certainty IN ('confirmed','documented') AND e.location_evidence <> ''
    JOIN observations_stationidentifier s ON s.station_id=e.station_id AND s.kind='code'
         AND s.source_id=p.source_id AND s.code=k.object_code AND s.active_period @> p.hour
    JOIN observations_cityidentifier c ON c.city_id=e.city_id AND c.kind='code'
         AND c.source_id=p.source_id AND c.code='110000' AND c.active_period @> p.hour
    WHERE k.indicator='AQI' AND v.unit='1' AND k.standard_series='HJ633-2026'
      AND k.window_definition='hourly_label_unspecified' AND k.report_kind='hourly'
), sites AS (
    SELECT entity, station_id, city_id, name, array_agg(value ORDER BY at) AS values
    FROM facts GROUP BY entity,station_id,city_id,name
    HAVING count(*)=(SELECT count(*) FROM publication) AND count(DISTINCT at)=count(*)
       AND bool_and(quality='valid' AND value IS NOT NULL)
), chosen AS (
    SELECT a.entity AS a, b.entity AS b FROM sites a JOIN sites b
      ON a.entity<b.entity AND a.station_id<>b.station_id AND a.city_id=b.city_id
      AND a.name<>b.name AND a.values<>b.values
    ORDER BY a.entity,b.entity LIMIT 1
)
SELECT json_build_object(
    'publication', (SELECT json_agg(p ORDER BY hour) FROM publication p),
    'facts', (SELECT json_agg(f ORDER BY entity,at) FROM facts f JOIN chosen
             ON f.entity IN (chosen.a,chosen.b)));
COMMIT;
"""


def load_oracle():
    raw = subprocess.run(
        [
            "docker",
            "exec",
            "aq-s09-business-db-1",
            "psql",
            "-XAtq",
            "-v",
            "ON_ERROR_STOP=1",
            "-U",
            "aq_s09_app",
            "-d",
            "aq_s09_business",
            "-c",
            SQL,
        ],
        check=True,
        capture_output=True,
        timeout=10,
    )
    data = json.loads(raw.stdout)
    hours = [(datetime.fromisoformat(START) + timedelta(hours=i)).isoformat() for i in range(3)]
    assert [row["batch"] for row in data["publication"]] == BATCHES
    assert [row["hour"] for row in data["publication"]] == hours
    assert len({row["run"] for row in data["publication"]}) == len(hours)
    sites = {}
    for row in data["facts"]:
        site = sites.setdefault(row["entity"], dict(name=row["name"], points=[]))
        site["points"].append({k: row[k] for k in ("at", "key", "quality", "value")})
    assert len(sites) == 2
    assert len({row["city_id"] for row in data["facts"]}) == 1
    for site in sites.values():
        assert [p["at"] for p in site["points"]] == hours
        site.update(
            E=None, O=len(site["points"]), V=sum(p["quality"] == "valid" for p in site["points"])
        )

    pairs = []
    for left, right in zip(*(site["points"] for site in sites.values()), strict=True):
        a, b = Decimal(left["value"]), Decimal(right["value"])
        pairs.append(
            dict(
                at=left["at"], difference=str(a - b), percent=str(100 * (a - b) / b) if b else None
            )
        )
    assert any(Decimal(row["difference"]) != 0 for row in pairs)
    return dict(
        product=3,
        city=data["facts"][0]["city_id"],
        start=START,
        end=END,
        sites=sites,
        pairs=pairs,
        initial_revisions_still_current=all(
            row["is_current"] and not row["disputed"] and not row["retired"]
            for row in data["facts"]
        ),
    )


def main():
    summary = {"sql": "FAIL", "batch_ids": BATCHES}
    phase = "sql"
    try:
        oracle = load_oracle()
        summary.update(
            sql="PASS",
            product=oracle["product"],
            city_source_code="110000",
            city_id=oracle["city"],
            utc_half_open=[START, END],
            local_half_open=[
                datetime.fromisoformat(value).astimezone(ZoneInfo("Asia/Shanghai")).isoformat()
                for value in (START, END)
            ],
            source_reference="local-thesis-stations-v1",
            endpoint="A07",
            indicator="AQI",
            standard_series="HJ633-2026",
            window_definition="hourly_label_unspecified",
            sites={
                entity: {k: site[k] for k in ("E", "O", "V")}
                for entity, site in oracle["sites"].items()
            },
            actual_pairs=len(oracle["pairs"]),
            initial_revisions_still_current=oracle["initial_revisions_still_current"],
        )
        phase = "browser runner"
        output = subprocess.run(
            ["node", "scripts/verify-live-station-comparison.mjs"],
            cwd=ROOT / "air-quality-frontend",
            input=json.dumps({"account": json.load(sys.stdin), "oracle": oracle}),
            capture_output=True,
            text=True,
            timeout=90,
        )
        summary.update(json.loads(output.stdout))
        return output.returncode
    except Exception as exc:
        summary.update(failure_phase=phase, failure_type=type(exc).__name__)
        return 1
    finally:
        print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    raise SystemExit(main())
