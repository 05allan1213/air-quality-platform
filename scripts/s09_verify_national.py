"""Read the S09 business ledger and compare its latest A01 publication to the live SPA."""

import argparse
import json
import subprocess
import sys
from collections import Counter
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from r0810_live_national import FRONTEND, STANDARD, api_snapshot, as_time, browser, verify_hour_grid
from s01_runtime import Client
from s06_guard import require

BASE = "http://127.0.0.1:8099"
SQL = Path(__file__).with_name("s09_a01_snapshot.sql")


def ledger():
    with SQL.open() as sql:
        proc = subprocess.run(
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
            ],
            stdin=sql,
            stdout=subprocess.PIPE,
            text=True,
            timeout=60,
            check=True,
        )
    facts = json.loads(proc.stdout)
    windows = facts["windows"]
    require(windows and facts["rows"] and not facts["raw"], "missing_or_raw_facts")
    for window in windows:
        require(
            facts["counts"].get(window["run"]) == window["accepted"]
            and window["accepted"] + window["rejected"] == window["items"] == window["manifest"],
            "uncounted_manifest",
        )
    rows = [
        (
            as_time(hour),
            city,
            code,
            name,
            rev,
            None if value is None else Decimal(value),
            place,
            as_time(start) if start else None,
            quality,
            comparable,
            grade,
        )
        for hour, city, code, name, rev, value, place, start, quality, comparable, grade in facts[
            "rows"
        ]
    ]
    require(len({(r[0], r[1]) for r in rows}) == len(rows), "duplicate_aqi_identity")
    return windows, rows


def verify(account):
    windows, rows = ledger()
    latest = windows[-1]
    hour = as_time(latest["hour"])
    product = latest["product"]
    reader = Client(BASE).login(account["username"], account["password"])
    visible = [r for r in rows if r[0] == hour and r[8] == "valid"]
    coverage, values, points = api_snapshot(reader, product, hour, visible)
    comparable = sorted((r for r in visible if r[9]), key=lambda r: (-r[5], r[1]))
    distribution = dict(sorted(Counter(str(row[10]) for row in comparable).items()))
    positions = {value: i for i, value in enumerate(dict.fromkeys(r[5] for r in comparable), 1)}
    leaders = [
        dict(city=city, name=name, aqi=str(value), grade=grade, rank=positions[value])
        for _, city, _, name, _, value, _, _, _, _, grade in comparable[:5]
    ]
    grid = [hour - timedelta(hours=h) for h in range(23, -1, -1)]
    hourly = verify_hour_grid(reader, product, rows, grid)
    sample = dict(
        at=hour.isoformat(),
        coverage=coverage,
        pins=list(points),
        aggregate=dict(distribution=distribution, comparable=len(comparable), leaders=leaders),
        rows=[
            [name, str(value) if value is not None else None] for name, _, value in values.values()
        ],
    )
    ui = browser(
        Path("/dev/shm"),
        dict(
            base=BASE,
            username=account["username"],
            password=account["password"],
            product=product,
            standard=STANDARD,
            snapshots=[sample],
            hourly=hourly,
            playwright=str(FRONTEND / "node_modules" / "playwright" / "index.mjs"),
        ),
    )
    return dict(
        windows=windows, coverage=coverage, distribution=distribution, hourly=hourly, browser=ui
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--credentials-stdin",
        required=True,
        action="store_true",
        help="Read existing local USER credentials as JSON; never print them.",
    )
    parser.parse_args()
    print(json.dumps(verify(json.load(sys.stdin)), indent=2))
