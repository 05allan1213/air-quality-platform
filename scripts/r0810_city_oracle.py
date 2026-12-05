"""Independent, memory-only PostgreSQL comparison for the two Beijing releases."""

import json
import os
import subprocess
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal
from urllib.parse import urlencode

from r08_l_chain import HOUR
from r0810_live_national import FRONTEND, ROOT, STANDARD
from s06_guard import IsolationError, require

CREDIT = "中国环境监测总站 · 全国城市空气质量实时发布平台"
INDICATORS = ("AQI", "PM2.5", "PM10", "SO2", "NO2", "CO", "O3")


def postgres(product, level, hours):
    from django.db import connection
    from observations.cnemc_sources import BEIJING_VERSION

    fk, endpoint = {"city": ("city", "A03"), "station": ("site_epoch", "A04")}[level]
    # Table/column names come from the two fixed branches. Values are bound parameters.
    with connection.cursor() as cur:
        cur.execute(
            f"""
            SELECT k.{fk}_id AS entity, k.indicator, k.observed_at_utc AS at, v.value,
                   v.quality, v.limit_value AS censor_limit, v.limit_operator AS censor_direction,
                   v.unit, k.standard_series, k.window_definition, k.report_kind, v.id AS revision
            FROM observations_{level}observation k
            JOIN observations_{level}revision v ON v.key_id=k.id AND v.is_current
            JOIN observations_receipt receipt ON receipt.{level}_revision_id=v.id AND receipt.outcome='first'
            JOIN observations_batch b ON b.id=receipt.batch_id AND b.product_id=k.product_id
            JOIN collection_runitem item ON item.id=receipt.collection_item_id AND item.accepted
                 AND item.object_code=k.object_code AND item.indicator=k.indicator AND item.observed_at=k.observed_at_utc
            JOIN collection_run r ON r.id=item.run_id AND r.batch_id=b.id
            JOIN collection_workwindow w ON w.id=r.window_id AND w.id=item.window_id AND w.product_id=k.product_id
            JOIN observations_sourcereference ref ON ref.id=r.source_reference_id AND ref.id=b.source_reference_id
            WHERE k.product_id=%s AND k.observed_at_utc=ANY(%s) AND k.observed_at_utc=w.target_start
              AND w.expected IS NULL AND ref.version=%s AND ref.credit=%s AND r.endpoint=%s
              AND r.status='finished' AND r.reason='scheduled' AND r.request_state='responded'
              AND NOT k.disputed AND NOT k.retired AND NOT b.redacted
              AND v.raw_value IS NULL AND v.raw_unit IS NULL AND receipt.collection_metadata IS NULL
            ORDER BY k.observed_at_utc,k.{fk}_id,k.indicator
        """,
            [product, list(hours), BEIJING_VERSION, CREDIT, endpoint],
        )
        rows = [
            dict(zip((d[0] for d in cur.description), row, strict=True)) for row in cur.fetchall()
        ]
        cur.execute(
            f"SELECT count(*) FROM observations_{level}observation WHERE product_id=%s AND observed_at_utc=ANY(%s)",
            [product, list(hours)],
        )
        require(
            cur.fetchone() == (len(rows),) and len({r["revision"] for r in rows}) == len(rows),
            level + "_contributing_rows",
        )
        cur.execute(
            "SELECT code,count(*) FROM observations_qualityissue WHERE product_id=%s GROUP BY code ORDER BY code",
            [product],
        )
        issues = dict(cur.fetchall())
    require({r["at"] for r in rows} == set(hours), level + "_hours")
    return rows, issues


def api(client, path, params=None, data=None):
    status, payload = client.call(
        "/api/v1/" + path + ("?" + urlencode(params) if params else ""), data
    )
    code = payload.get("code", "") if isinstance(payload, dict) else ""
    require(
        status == 200,
        "http_"
        + path.strip("/").replace("/", "_")
        + "_"
        + str(status)
        + ("_" + code if code and code.isidentifier() else ""),
    )
    return payload


def decimal(value):
    return None if value is None else Decimal(str(value))


def valid(row):
    return row["quality"] == "valid" and row["value"] is not None


def same_readings(rows, expected, product, entity, stage, *, credit=CREDIT):
    actual = {
        r["revision"]: (
            r[entity],
            r["report_kind"],
            r["indicator"],
            datetime.fromisoformat(r["observed_at"]),
            decimal(r["value"]),
            r["unit"],
            r["quality"],
            r["standard_series"],
            r["window_definition"],
            decimal(r["censor_limit"]),
            r["censor_direction"],
        )
        for r in rows
    }
    target = {
        r["revision"]: (
            r["entity"],
            r["report_kind"],
            r["indicator"],
            r["at"],
            r["value"],
            r["unit"],
            r["quality"],
            r["standard_series"],
            r["window_definition"],
            r["censor_limit"],
            r["censor_direction"],
        )
        for r in expected
    }
    require(
        len(actual) == len(rows)
        and actual == target
        and all(
            r["product"] == product
            and r["attribution"] == credit
            and r["source"] == "cnemc"
            and r["synthetic"] is False
            for r in rows
        ),
        stage,
    )


def history(client, product, entity, identity, hours, expected, *, credit=CREDIT):
    # These two A03/A04 products publish seven indicators in one hourly window.
    selector = "cities" if entity == "city" else "site_epochs"
    stage = entity + "_all_quality_history"
    result = api(
        client,
        "observations/query/",
        {
            "product": product,
            "source": "cnemc",
            selector: identity,
            "mode": "window",
            "report_kind": "hourly",
            "window_definition": "hourly_label_unspecified",
            "indicators": ",".join(INDICATORS),
            "quality": "all",
            "start": hours[0].isoformat(),
            "end": (hours[-1] + HOUR).isoformat(),
            "page_size": 100,
        },
    )
    require(
        result["page"]["next_cursor"] is None
        and result["selection"]["quality"] == "all"
        and result["selection"][selector] == [identity],
        stage,
    )
    same_readings(result["results"], expected, product, entity, stage, credit=credit)
    return len(result["results"])


def research(client, ids, hours, cities, sites, chosen):
    result = {}
    for key, code, method, entities, data in [
        ("cities", "city-live-hour", "statistics", [ids["city"]], cities),
        ("site_epochs", "station-city-hour", "compare", chosen, sites),
    ]:
        selection = {
            "product": ids["products"][code],
            "source": "cnemc",
            key: entities,
            "indicators": ["PM2.5"],
            "start": hours[0].isoformat(),
            "end": (hours[-1] + HOUR).isoformat(),
        }
        response = api(
            client,
            "analysis/" + method + "/",
            data={"selection": selection, "method": method, "grain": "hour"},
        )
        material = {
            (entities.index(r["entity"]), r["at"]): r
            for r in data
            if r["entity"] in entities
            and r["indicator"] == "PM2.5"
            and r["window_definition"] == "hourly_label_unspecified"
        }
        require(
            response["state"] == "ok" and response["chart"]["resolution"] == "exact",
            "research_available",
        )
        actual = {
            (r["pos"], datetime.fromisoformat(r["at"])): (decimal(r["value"]), r["quality"])
            for r in response["chart"]["points"]
            if r["key_id"] is not None
        }
        require(
            actual == {k: (r["value"], r["quality"]) for k, r in material.items()},
            "research_chart_sql",
        )
        columns = []
        for pos, c in enumerate(response["columns"]):
            column = [r for (i, _), r in material.items() if i == pos]
            valid = sum(r["quality"] == "valid" and r["value"] is not None for r in column)
            require(
                (c["entity"], c["E"], c["O"], c["V"]) == (entities[pos], None, len(column), valid),
                "research_unknown_denominator",
            )
            columns.append({"E": None, "O": len(column), "V": valid})
        result[method] = {"columns": columns, "exact_points": len(actual), "period_ranking": False}
        if method == "compare":
            pairs = {
                h: material[0, h]["value"] - material[1, h]["value"]
                for h in hours
                if all((i, h) in material and material[i, h]["quality"] == "valid" for i in (0, 1))
            }
            require(
                response["E_common"] is None
                and response["P"] is None
                and response["actual_pairs"] == len(pairs)
                and response.get("ranking") in (None, [])
                and pairs
                == {
                    datetime.fromisoformat(r["at"]): decimal(r["difference"])
                    for r in response.get("paired_points", [])
                },
                "research_pairs_sql",
            )
            result[method]["actual_pairs"] = len(pairs)
        else:
            require(response.get("whole_period_mean") is None, "unknown_period_mean")
    return result


def visit_browser(root, payload):
    proc = subprocess.run(
        ["node", str(ROOT / "scripts/r0810_live_city_browser.mjs")],
        input=json.dumps(
            payload, default=lambda v: v.isoformat() if isinstance(v, datetime) else str(v)
        ),
        capture_output=True,
        text=True,
        cwd=FRONTEND,
        env={**os.environ, "TMPDIR": str(root / "stage")},
        timeout=150,
        check=False,
    )
    try:
        receipt = json.loads(proc.stdout)
    except (TypeError, ValueError):
        raise IsolationError("browser_receipt") from None
    stage = receipt.get("stage", "")
    require(proc.returncode == 0, "browser_" + (stage if stage.isidentifier() else "failed"))
    # Only the named stages and counts survive teardown.
    return {
        k: v
        for k, v in receipt.items()
        if (k in {"stage", "status"} and isinstance(v, str) and v.isidentifier()) or type(v) is int
    }


def archived_grants():
    from django.db import connection

    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM observations_usegrant")
        return cursor.fetchone()[0]


def compare(root, client, base, username, password, ids, hours):
    from django.db import connection

    city_product = ids["products"]["city-live-hour"]
    station_product = ids["products"]["station-city-hour"]
    city, city_issues = postgres(city_product, "city", hours)
    sites, station_issues = postgres(station_product, "station", hours)
    at = hours[-1]
    city_data = api(
        client,
        f"cities/{ids['city']}/",
        {"product": city_product, "at": at.isoformat(), "standard_series": STANDARD},
    )
    city_snapshot = [r for r in city if r["at"] == at and valid(r)]
    available = {r["indicator"] for r in city_snapshot}
    require(
        city_data["state"] == ("ok" if city_snapshot else "no_data")
        and city_data["city_name"] == "北京市"
        and datetime.fromisoformat(city_data["snapshot_at"]) == at
        and sorted(s["indicator"] for s in city_data["slots"]) == sorted(INDICATORS)
        and all(
            s["state"] == ("ok" if s["indicator"] in available else "unavailable")
            and all(r["indicator"] == s["indicator"] for r in s["results"])
            for s in city_data["slots"]
        ),
        "city_snapshot",
    )
    same_readings(
        [r for slot in city_data["slots"] for r in slot["results"]],
        city_snapshot,
        city_product,
        "city",
        "city_snapshot_readings",
    )
    city_history = history(client, city_product, "city", ids["city"], hours, city)
    with connection.cursor() as cur:
        cur.execute(
            "SELECT station_id,id,name FROM observations_siteepoch WHERE city_id=%s AND active_period @> %s ORDER BY station_id,id",
            [ids["city"], at],
        )
        directory = [dict(station=s, site_epoch=e, name=n) for s, e, n in cur.fetchall()]
    require(len(directory) >= 2 and archived_grants() == 0, "station_catalog")
    selected = api(
        client,
        f"cities/{ids['city']}/stations/",
        {"product": station_product, "at": at.isoformat(), "page_size": 100},
    )
    require(
        selected["page"]["next_cursor"] is None
        and {(r["station"], r["site_epoch"], r["site_name"]) for r in selected["results"]}
        == {(r["station"], r["site_epoch"], r["name"]) for r in directory},
        "station_directory_sql",
    )
    indexed = defaultdict(list)
    for row in sites:
        indexed[row["entity"]].append(row)
    candidates = []
    station_history = 0
    prior_valid = 0
    for site in directory:
        epoch = site["site_epoch"]
        detail = api(
            client,
            f"stations/{site['station']}/",
            {"product": station_product, "site_epoch": epoch, "as_of": at.isoformat()},
        )
        # The SQL rows are time-ordered. A later missing or censored cell cannot
        # displace the last valid value in M03, but it must appear in history.
        latest = {}
        for r in indexed[epoch]:
            if valid(r):
                latest[
                    (r["indicator"], r["standard_series"], r["window_definition"], r["unit"])
                ] = r
        same_readings(
            detail["results"],
            latest.values(),
            station_product,
            "site_epoch",
            "station_latest_readings",
        )
        prior_valid += sum(r["at"] < at for r in latest.values())
        station_history += history(
            client, station_product, "site_epoch", epoch, hours, indexed[epoch]
        )
        count = sum(
            r["indicator"] == "PM2.5"
            and r["quality"] == "valid"
            and r["window_definition"] == "hourly_label_unspecified"
            for r in indexed[epoch]
        )
        if count == len(hours):
            candidates.append(site)
    require(station_history == len(sites), "station_history_coverage")
    require(len(candidates) >= 2, "paired_station_observations")
    study = research(client, ids, hours, city, sites, [r["site_epoch"] for r in candidates[:2]])
    evidence = {
        "hours": [h.isoformat() for h in hours],
        "city_keys": len(city),
        "station_keys": len(sites),
        "raw_fields": 0,
        "contributing_receipts": len(city) + len(sites),
        "city_quality": dict(Counter(r["quality"] for r in city)),
        "station_quality": dict(Counter(r["quality"] for r in sites)),
        "city_issues": city_issues,
        "station_issues": station_issues,
        "station_directory": len(directory),
        "active_station_details": len(directory),
        "city_snapshot_valid": len(city_snapshot),
        "city_history_all": city_history,
        "station_history_all": station_history,
        "station_latest_from_prior_hour": prior_valid,
        "coverage": [
            {
                "hour": h.isoformat(),
                "cities": len({r["entity"] for r in city if r["at"] == h}),
                "stations": len({r["entity"] for r in sites if r["at"] == h}),
                "city_keys": sum(r["at"] == h for r in city),
                "station_keys": sum(r["at"] == h for r in sites),
            }
            for h in hours
        ],
        "research": study,
    }
    if len(hours) == 2:
        site = candidates[0]
        evidence["browser"] = visit_browser(
            root,
            dict(
                base=base,
                username=username,
                password=password,
                playwright=str(FRONTEND / "node_modules/playwright/index.mjs"),
                city=dict(
                    product=city_product,
                    id=ids["city"],
                    name="北京市",
                    source="cnemc",
                    at=at,
                    standard=STANDARD,
                    rows=city,
                ),
                station=dict(
                    product=station_product,
                    source="cnemc",
                    at=at,
                    directory=directory,
                    check={**site, "rows": indexed[site["site_epoch"]]},
                ),
            ),
        )
    return evidence
