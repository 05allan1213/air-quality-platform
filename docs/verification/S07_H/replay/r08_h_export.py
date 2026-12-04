"""Verify local CSV delivery using the licensed UCI 501 archive and isolated S06 services."""

import argparse
import csv
import hashlib
import io
import json
import os
import secrets
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.request import Request

import h_case
import verify_s06 as isolated
from s04_checks import Probe, call, check, django_check
from s05_v16 import intent, near
from s05_v16_oracles import (
    DOI,
    HOUR,
    LICENSE,
    METRICS,
    SPAN,
    STARTS,
    STATIONS,
    ZONE,
    csv_oracle,
    sql_rows,
)
from s06_guard import check_database, check_environment, owned_root
from s06_runtime import Runtime
from s06_sandbox import check_network, sandbox_command

ENDPOINT = "/api/v1/me/exports/"
COMPARE = "/api/v1/analysis/compare/"
VERSION = "CC BY 4.0 / R08 local teaching verification v1"
METRIC = "CO"


def permit_exports(owner, product, until):
    from accounts.research_exports import OPTIONAL, export_fields
    from observations.policy import clock, register_grant
    from observations.research_access import INPUT

    fields = {kind: export_fields(kind) for kind in OPTIONAL}
    grants = {}
    for station in STATIONS:
        for start in STARTS:
            for operation, audience, allowed in (
                ("retain_normalized", "platform", INPUT | fields["detail"] | fields["aggregate"]),
                ("export", "local_authenticated", fields["detail"]),
                ("export_aggregate", "local_authenticated", fields["aggregate"]),
            ):
                grants[operation, station, start] = register_grant(
                    owner.pk,
                    product.pk,
                    operation=operation,
                    audience=audience,
                    geography="beijing",
                    object_code=station,
                    indicator=METRIC,
                    data_from=start.date(),
                    data_until=(start + SPAN).date(),
                    fields=sorted(allowed),
                    valid_from=clock(),
                    valid_until=until,
                    expiry_mode="recoverable" if operation == "retain_normalized" else "hard",
                    terms=f"{DOI} | {LICENSE} | local authenticated teaching verification",
                    terms_version=VERSION,
                    attribution=h_case.terms(product),
                )
    return grants


def verify_attachment(client, ticket, kind):
    from accounts.models import ExportTicket
    from accounts.research_exports import columns

    model = ExportTicket.objects.get(pk=ticket["id"])
    with client.http.open(Request(client.base + download_path(ticket)), timeout=15) as result:
        body = result.read()
        check(result.status == 200 and result.headers.get_content_type() == "text/csv", "CSV HTTP")
        check(result.headers.get_content_charset() == "utf-8", "CSV charset")
        check(
            result.headers["Content-Disposition"] == 'attachment; filename="air-quality.csv"',
            "attachment filename",
        )
        directives = set(result.headers["Cache-Control"].replace(" ", "").split(","))
        check({"private", "no-store"} <= directives, "CSV private/no-store")
    csv_reader = csv.DictReader(io.StringIO(body.decode("utf-8"), newline=""))
    rows = list(csv_reader)
    digest = hashlib.sha256(body).hexdigest()
    check(list(columns(kind, ())) == csv_reader.fieldnames == model.fields, "CSV field order")
    check(
        (len(rows), len(body), digest) == (model.row_count, model.byte_count, model.data_sha256),
        "CSV bytes match ticket",
    )
    check(model.kind == kind and model.format_version == "s05.csv.v2", "CSV ticket version")
    return rows, {
        "status": 200,
        "rows": len(rows),
        "bytes": len(body),
        "sha256": digest,
        "format": model.format_version,
    }


def download_path(ticket):
    return ENDPOINT + ticket["id"] + "/download/"


def verify_rows(detail, aggregate, values, indexed, epochs, groups, product):
    from decimal import Decimal

    batches = {index: group["input_version"] for index, group in enumerate(groups, 1)}
    names = {str(epoch): name for name, epoch in epochs.items()}
    for row in detail + aggregate:
        group = int(row["group"])
        check(
            row["input_version"] == batches[group] and row["method"] == "compare", "parent identity"
        )
        check(
            row["method_version"] == "s05.v1"
            and row["window_definition"] == "hourly_label_unspecified",
            "parent method and window",
        )
        check(
            row["source"] == "uci.501"
            and row["data_scope"] == "formal"
            and row["product"] == str(product.pk),
            "UCI H domain",
        )
        check(
            row["source_timezone"] == ZONE.key
            and row["indicator"] == METRIC
            and row["unit"] == "mg/m³"
            and row["standard_series"] == "not_applicable",
            "H column semantics",
        )
        check(
            all(
                value in row["attribution"]
                for value in (product.attribution, DOI, LICENSE, "Selected two 48-hour windows")
            ),
            "license, source and modification attribution",
        )
        check(
            datetime.fromisoformat(row["generated_at"]).utcoffset() is not None,
            "generated timestamp",
        )

    detail_keys = set()
    for row in detail:
        station = names[row["entity"]]
        at = datetime.fromisoformat(row["observed_at"])
        start = STARTS[int(row["group"]) - 1]
        key = station, METRIC, at
        check(
            start <= at < start + SPAN and key not in detail_keys,
            "detail source-local slot and uniqueness",
        )
        detail_keys.add(key)
        quality, value = values[key]
        stored_key, revision, _, fetched = indexed[key]
        actual = Decimal(row["value"]) if row["value"] else None
        check((row["quality"], actual) == (quality, value), "detail CSV equality to source")
        check(
            (int(row["key"]), int(row["revision"]), datetime.fromisoformat(row["fetched_at"]))
            == (stored_key, revision, fetched),
            "detail CSV PostgreSQL lineage",
        )
        check(row["censor_direction"] == row["censor_limit"] == "", "uncensored source")
    check(detail_keys == {key for key in values if key[1] == METRIC}, "exact detail CSV slot set")

    aggregate_keys = set()
    paired_counts = []
    for group, start in enumerate(STARTS, 1):
        whole = tuple(start + i * HOUR for i in range(48))
        paired = [
            stamp
            for stamp in whole
            if all(values[station, METRIC, stamp][0] == "valid" for station in STATIONS)
        ]
        paired_counts.append(len(paired))
        for row in (item for item in aggregate if int(item["group"]) == group):
            station = names[row["entity"]]
            left, right = (
                datetime.fromisoformat(row[name]).astimezone(ZONE) for name in ("start", "end")
            )
            actual = [values[station, METRIC, stamp] for stamp in whole if left <= stamp < right]
            valid = [value for quality, value in actual if quality == "valid"]
            key = group, station, left, right
            check(key not in aggregate_keys, "aggregate uniqueness")
            aggregate_keys.add(key)
            if row["E_common"]:
                check((left, right) == (start, start + SPAN), "comparison cumulative interval")
                check(
                    (int(row["E_common"]), int(row["P"])) == (48, len(paired)),
                    "comparison E_common/P",
                )
                expected = [values[station, METRIC, stamp][1] for stamp in paired]
            else:
                check(
                    left in (start, start + timedelta(days=1))
                    and right == left + timedelta(days=1),
                    "local day aggregation interval",
                )
                check(not row["P"], "single object daily P absent")
                expected = valid
            check(
                (int(row["E"]), int(row["O"]), int(row["V"]))
                == (len(actual), len(actual), len(valid)),
                "aggregate E/O/V",
            )
            near(
                row["mean"],
                sum(expected) / len(expected),
                "aggregate mean independently recomputed",
            )
    check(
        len(aggregate_keys) == len(STARTS) * len(STATIONS) * 3,
        "aggregate bucket and comparison set",
    )
    return paired_counts


def verify(raw, runtime, report):
    from accounts.models import ExportTicket
    from django.contrib.auth.models import User
    from observations.policy import revoke_grant

    password = secrets.token_urlsafe(24)
    product, owner, until = h_case.register(password)
    report["grant_valid_until_utc"] = until.isoformat()
    runtime.redis()
    runtime.worker()
    server = runtime.web().base
    report["import"] = h_case.stage(raw, owner)
    client = Probe(server).login(h_case.READER, password)
    second = Probe(server).login(h_case.READER, password)
    other = User.objects.create_user("r08-h-unrelated", password=password)
    unrelated = Probe(server).login(other.username, password)
    directory = h_case.discover(client)
    epochs = {row["name"]: row["site_epoch"] for row in directory}
    values = csv_oracle(raw)
    indexed = sql_rows(product.pk, epochs, values)
    report["raw_csv_postgres_matched_keys"] = len(indexed)
    report["station_reporting_names"] = list(STATIONS)
    report["matched_source_indicators"] = list(METRICS)
    report["csv_indicator"] = METRIC
    report["source_local_windows"] = [
        [start.isoformat(), (start + SPAN).isoformat()] for start in STARTS
    ]
    groups = []
    for start in STARTS:
        query = intent(product.pk, [epochs[name] for name in STATIONS], METRIC, start)
        parent = call(client, COMPARE, method="POST", body=query)
        groups.append(query | {"input_version": parent["input_version"]})
    requests = {kind: {"kind": kind, "groups": groups} for kind in ("detail", "aggregate")}

    for payload in requests.values():
        call(client, ENDPOINT, method="POST", body=payload, status=403, code="use_denied")
    check(not ExportTicket.objects.exists(), "ungranted export must not create ticket")
    grants = permit_exports(owner, product, until)
    report["export_and_retention_grants"] = len(grants)
    report["grant_first_valid_from_utc"] = min(
        grant.valid_from for grant in grants.values()
    ).isoformat()
    report["grant_audience"] = "local_authenticated"
    report["grant_terms_version"] = VERSION
    call(
        client,
        ENDPOINT,
        method="POST",
        body=requests["detail"] | {"fields": ["report_kind"]},
        status=403,
        code="use_denied",
    )
    tickets = {
        kind: call(client, ENDPOINT, method="POST", body=payload, status=201)
        for kind, payload in requests.items()
    }
    detail, report["detail_download"] = verify_attachment(client, tickets["detail"], "detail")
    aggregate, report["aggregate_download"] = verify_attachment(
        client, tickets["aggregate"], "aggregate"
    )
    report["paired_counts"] = verify_rows(
        detail, aggregate, values, indexed, epochs, groups, product
    )
    for kind, ticket in tickets.items():
        check(
            verify_attachment(second, ticket, kind)[1] == report[f"{kind}_download"],
            "stable download in an independent Session",
        )
        call(unrelated, download_path(ticket), status=404, code="not_found")
    for kind, operation in (("detail", "export"), ("aggregate", "export_aggregate")):
        grant = grants[operation, STATIONS[0], STARTS[1]]
        revoke_grant(owner.pk, grant.pk, "R08 local teaching attachment scope withdrawal")
        old = tickets[kind]
        check(
            ExportTicket.objects.get(pk=old["id"]).invalidated_at is not None,
            "old dependent ticket invalidated",
        )
        call(second, download_path(old), status=403, code="use_denied", uncached=True)
        call(second, ENDPOINT, method="POST", body=requests[kind], status=403, code="use_denied")
        sibling = call(
            second,
            ENDPOINT,
            method="POST",
            body=requests[kind] | {"groups": groups[:1]},
            status=201,
        )
        check(
            verify_attachment(second, sibling, kind)[1]["rows"] * 2
            == report[f"{kind}_download"]["rows"],
            "authorized sibling window remains exportable",
        )
        if kind == "detail":
            check(
                verify_attachment(second, tickets["aggregate"], "aggregate")[1]
                == report["aggregate_download"],
                "detail withdrawal leaves aggregate ticket usable",
            )
    report["http"] = {
        "sign_without_export_grant": 403,
        "sign_optional_unauthorized_field": 403,
        "sign_with_export_grant": 201,
        "second_session_same_account": 200,
        "another_account": 404,
        "download_old_ticket_after_revoke": 403,
        "sign_revoked_scope": 403,
        "sign_unaffected_window": 201,
        "download_unaffected_window": 200,
    }


def sandbox():
    root = check_environment(os.environ)
    report = {"origin": "H", "cnemc_mode": os.environ["CNEMC_MODE"], "network": check_network()}
    report["database_before"] = check_database(
        os.environ, expected_marker=os.environ["S06_RUN"], empty=True
    )
    raw = h_case.load_inner(sys.stdin.buffer)
    report["input_sha256"] = hashlib.sha256(raw).hexdigest()
    report["source_sha256"] = isolated.source_hash()
    report["replay_sha256"] = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in (Path(__file__), Path(h_case.__file__))
    }
    (root / "stage").chmod(0o700)
    import django

    django.setup()
    django_check("migrate", interactive=False)
    runtime = Runtime(root)
    with runtime.managed():
        verify(raw, runtime, report)
    report["remaining_processes"] = len(runtime.children)
    return report


def main(archive):
    check(archive.is_file() and not archive.is_symlink(), "regular UCI archive")
    with archive.open("rb") as source:
        raw = h_case.load_inner(source)
    run = "s06-" + secrets.token_hex(6)
    root = isolated.make_root(run)
    env = isolated.environment(run, root, secrets.token_hex(32))
    receipt = {
        "run": run,
        "status": "FAIL",
        "started_utc": datetime.now(UTC).isoformat(),
        "rejected": [],
    }
    try:
        with isolated.freeze_source(root) as (snapshot, digest), isolated.cluster(env, receipt):
            replay = Path(__file__).parent
            target = snapshot / replay.relative_to(isolated.ROOT)
            target.mkdir(parents=True)
            for path in (replay / "h_case.py", Path(__file__)):
                shutil.copyfile(path, target / path.name)
            command = sandbox_command(env, snapshot, "r08_h_export")
            position = command.index("--")
            command[position:position] = ["--tmpfs", str(root / "stage")]
            command[-2:] = [str(Path(__file__)), "--sandbox"]
            result = subprocess.run(
                command, env=env, input=raw, stdout=subprocess.PIPE, timeout=220, check=True
            )
            receipt["result"] = json.loads(result.stdout)
            check(receipt["result"]["source_sha256"] == digest, "snapshot source digest")
    finally:
        try:
            check(
                not isolated.docker("ps", "-aq", "--filter", f"label={isolated.LABEL}={run}"),
                "owned container cleanup",
            )
            owned_root(run)
            shutil.rmtree(root)
        finally:
            receipt["finished_utc"] = datetime.now(UTC).isoformat()
            receipt["cleanup"] = not root.exists()
            if receipt["cleanup"] and "result" in receipt and sys.exc_info()[0] is None:
                receipt["status"] = "PASS"
            print(json.dumps(receipt, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--sandbox", action="store_true", help=argparse.SUPPRESS)
    options = parser.parse_args()
    if options.sandbox:
        print(json.dumps(sandbox()))
    elif options.archive is not None:
        main(options.archive)
    else:
        parser.error("--archive is required")
