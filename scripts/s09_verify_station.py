"""Compare a new S09 A04/A07 first publication to authenticated station reads (no source call)."""

import argparse
import json
import subprocess
import sys
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from r0810_city_oracle import INDICATORS, api, history, same_readings, valid
from s01_runtime import Client
from s06_guard import require
from s09_verify_national import BASE, FRONTEND


def ledger(batch, city_code):
    with Path(__file__).with_name("s09_station_first.sql").open() as sql:
        result = subprocess.run(
            [
                "docker",
                "exec",
                "-i",
                "aq-s09-business-db-1",
                "psql",
                "-XqAt",
                "-v",
                "ON_ERROR_STOP=1",
                "-U",
                "aq_s09_app",
                "-d",
                "aq_s09_business",
                "-v",
                f"batch={batch}",
                "-v",
                f"city_code={city_code}",
            ],
            stdin=sql,
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        )
    data = json.loads(result.stdout)
    pub = data["publication"]
    require(pub and not data["earlier"] and data["rows"], "need_first_publication_and_city")
    require(
        data["revisions"] == sum(data["counts"].values()) == pub["manifest_count"], "first_receipts"
    )
    for row in data["rows"]:
        row["at"] = datetime.fromisoformat(row["at"])
        for field in ("value", "censor_limit"):
            if row[field] is not None:
                row[field] = Decimal(row[field])
    return data


def verify(data, reader):
    pub = data["publication"]
    product, hour, credit = pub["product"], datetime.fromisoformat(pub["hour"]), pub["credit"]
    rows = data["rows"]
    city_ids = {row["city_id"] for row in rows}
    require(len(city_ids) == 1, "city_identity")
    city = city_ids.pop()
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["entity"]].append(row)
    directory = api(
        reader, f"cities/{city}/stations/", dict(product=product, at=pub["hour"], page_size=100)
    )
    require(
        directory["page"]["next_cursor"] is None and directory["synthetic"] is False,
        "city_directory",
    )
    expected = {(r["entity"], r["station_id"], r["name"]) for r in rows}
    require(
        {(s["site_epoch"], s["station"], s["site_name"]) for s in directory["results"]} == expected,
        "city_directory_identities",
    )
    latest = historical = 0
    for epoch, series in grouped.items():
        require(
            {r["indicator"] for r in series} == set(INDICATORS) and len(series) == 7, "indicators"
        )
        station = series[0]["station_id"]
        current = api(
            reader,
            f"stations/{station}/",
            dict(product=product, site_epoch=epoch, as_of=pub["hour"]),
        )
        values = [r for r in series if valid(r)]
        require(
            current["identity"]["city"] == city
            and current["state"] == ("ok" if values else "no_data"),
            "station_identity",
        )
        same_readings(current["results"], values, product, "site_epoch", "latest", credit=credit)
        latest += len(values)
        historical += history(reader, product, "site_epoch", epoch, [hour], series, credit=credit)
    return dict(
        publication=pub,
        cities=data["cities"],
        sites=data["sites"],
        quality=data["counts"],
        city_id=city,
        directory=len(grouped),
        latest_rows=latest,
        all_quality_rows=historical,
    )


def browser(data, account, directory=False):
    groups = defaultdict(list)
    for row in data["rows"]:
        groups[row["entity"]].append(row)
    complete = next((rows for rows in groups.values() if all(valid(r) for r in rows)), None)
    require(complete is not None, "no_complete_station_for_browser")
    missing = next(
        (rows for rows in groups.values() if all(r["quality"] == "missing" for r in rows)), None
    )
    payload = dict(
        account=account,
        publication=data["publication"],
        sites=list(groups.values()) if directory else [complete] + ([missing] if missing else []),
    )
    proc = subprocess.run(
        [
            "node",
            "scripts/verify-live-station-directory.mjs"
            if directory
            else "scripts/verify-live-station.mjs",
        ],
        cwd=FRONTEND,
        input=json.dumps(payload, default=str),
        text=True,
        stdout=subprocess.PIPE,
        timeout=100,
        check=True,
    )
    return json.loads(proc.stdout)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", required=True, type=int)
    parser.add_argument("--city-code", required=True)
    parser.add_argument("--credentials-stdin", required=True, action="store_true")
    view = parser.add_mutually_exclusive_group()
    view.add_argument("--browser", action="store_true")
    view.add_argument("--directory-browser", action="store_true")
    args = parser.parse_args()
    account = json.load(sys.stdin)
    data = ledger(args.batch, args.city_code)
    report = verify(data, Client(BASE).login(**account))
    if args.browser or args.directory_browser:
        report["browser"] = browser(data, account, args.directory_browser)
    print(json.dumps(report, ensure_ascii=False))
