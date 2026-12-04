#!/usr/bin/env python3
"""Reconcile the official UCI inner ZIP with isolated Worker, SQL and Session APIs."""

import argparse
import csv
import json
import os
import secrets
import shutil
import subprocess
import sys
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from io import BytesIO, StringIO
from pathlib import Path
from time import monotonic
from traceback import extract_tb
from urllib.parse import urlencode
from urllib.request import Request

from s01_runtime import ROOT, source_hash, wait_for
from s04_checks import Probe, django_check, sql
from s04_checks import call as request
from s05_v16 import intent, near, window_result
from s05_v16_oracles import (
    DIGEST,
    METRICS,
    PROFILE,
    SIZE,
    SPAN,
    STARTS,
    STATIONS,
    csv_oracle,
    csv_summary,
    sql_rows,
    unit,
)
from s06_guard import IsolationError, check_database, check_environment, owned_root, require
from s06_runtime import Runtime
from s06_sandbox import check_network, sandbox_command
from verify_s06 import LABEL, cluster, docker, freeze_source, make_root
from verify_s06 import environment as sandbox_environment

CATALOG = "/api/v1/catalog/objects/"
HISTORY = "/api/v1/admin/history-imports/"
SAVED = "/api/v1/me/saved-queries/"
EXPORTS = "/api/v1/me/exports/"


class ResearchProbe(Probe):
    def __init__(self, base, result):
        super().__init__(base)
        self.result = result

    def request(self, path, **options):
        if not path.startswith("/api/v1/analysis/"):
            return super().request(path, **options)
        started = monotonic()
        route = path.split("?", 1)[0]
        record = {"route": route}
        try:
            response = super().request(path, **options)
            record["status"] = response[0]
            return response
        except TimeoutError:
            record["database_activity"] = sql(
                """SELECT state, wait_event_type, wait_event,
                          EXTRACT(EPOCH FROM clock_timestamp()-query_start)::int,
                          cardinality(pg_blocking_pids(pid)), query LIKE 'WITH cols AS%'
                   FROM pg_stat_activity WHERE datname=current_database()
                   AND pid<>pg_backend_pid() AND state='active'"""
            )
            raise
        finally:
            elapsed = round(1000 * (monotonic() - started))
            record["elapsed_ms"] = elapsed
            self.result.setdefault("first_analysis_request", record)
            self.result["last_analysis_request"] = record
            routes = self.result.setdefault("analysis_http", {})
            counts = routes.setdefault(route, {"requests": 0, "max_ms": 0})
            counts["requests"] += 1
            counts["max_ms"] = max(elapsed, counts["max_ms"])


def archive(stream):
    raw = stream.read(SIZE + 1)
    require(len(raw) == SIZE and sha256(raw).hexdigest() == DIGEST, "official_archive_identity")
    return raw


def download_csv(web, route, ticket, count):
    from accounts.models import ExportTicket

    # Match the browser API client: JSON errors and CSV success share this endpoint.
    req = Request(web.base + route, headers={"Accept": "application/json, text/plain, */*"})
    with web.http.open(req, timeout=15) as res:
        require(
            res.status == 200
            and res.headers.get("Content-Type") == "text/csv; charset=utf-8"
            and res.headers.get("Content-Disposition") == 'attachment; filename="air-quality.csv"'
            and {"private", "no-store"}
            <= {part.strip() for part in res.headers.get("Cache-Control", "").split(",")},
            "private_csv_attachment",
        )
        body = res.read()
    with web.http.open(req, timeout=15) as res:
        require(res.read() == body, "repeat_download_identical_bytes")
    parsed = csv.DictReader(StringIO(body.decode("utf-8"), newline=""))
    rows = list(parsed)
    saved = ExportTicket.objects.get(pk=ticket["id"])
    checksum = sha256(body).hexdigest()
    require(
        (saved.row_count, saved.byte_count, saved.data_sha256) == (count, len(body), checksum)
        and len(rows) == count
        and 0 < len(body) <= 4 * 1024 * 1024
        and saved.basis == [],
        "csv_ticket_bytes_and_empty_grant_basis",
    )
    require(list(parsed.fieldnames or []) == saved.fields, "csv_ticket_field_order")
    return rows, {"rows": count, "bytes": len(body), "sha256": checksum}


def check_detail_csv(rows, query, epochs, values, indexed, *, excluded=None):
    metric = query["selection"]["indicators"][0]
    start = datetime.fromisoformat(query["selection"]["start"])
    expected = [
        key
        for key in values
        if key != excluded and key[1] == metric and start <= key[2] < start + SPAN
    ]
    expected.sort(key=lambda key: (key[2], STATIONS.index(key[0])))
    by_epoch = {epoch: station for station, epoch in epochs.items()}
    actual = []
    for row in rows:
        key = (
            by_epoch[int(row["entity"])],
            row["indicator"],
            datetime.fromisoformat(row["observed_at"]),
        )
        actual.append(key)
        identifier, revision, qualification, fetched = indexed[key]
        require(
            (row["quality"], Decimal(row["value"]) if row["value"] else None) == values[key]
            and (int(row["key"]), int(row["revision"]), int(row["qualification_version"]))
            == (identifier, revision, qualification)
            and datetime.fromisoformat(row["fetched_at"]) == fetched
            and row["fetched_at_basis"] == "contributing_batch"
            and row["report_kind"] == "hourly"
            and row["censor_direction"] == row["censor_limit"] == "",
            "archive_and_postgres_detail_csv_row",
        )
    require(actual == expected, "csv_detail_exact_members_and_order")


def private_research(web, other, product, epochs, values, indexed, credit, result):
    from accounts.models import ExportTicket, SavedQuery
    from observations.models import Batch, Receipt

    result["phase"] = "private_saved_and_exports"
    metric, start = "CO", STARTS[1]
    query = intent(product.pk, [epochs[s] for s in STATIONS], metric, start)
    body = query | {"title": "UCI 501 paired CO"}
    request(web, SAVED, method="POST", body=body, csrf=False, status=403, code="csrf_failed")
    saved = request(web, SAVED, method="POST", body=body, status=201, uncached=True)
    saved_route = SAVED + saved["id"] + "/"
    run = saved_route + "run/"

    def rerun():
        return request(web, run, method="POST", body={}, uncached=True)

    require(request(web, saved_route, uncached=True) == saved, "owned_saved_intent")
    require(request(web, SAVED, uncached=True)["results"] == [saved], "owned_saved_list")
    require(request(other, SAVED, uncached=True)["results"] == [], "other_saved_list")
    request(other, saved_route, status=404, code="not_found", uncached=True)
    request(other, run, method="POST", body={}, status=404, code="not_found", uncached=True)
    request(web, run, method="POST", body={}, csrf=False, status=403, code="csrf_failed")
    report = rerun()
    require(
        report["state"] == "current" and report["result"]["attribution"] == [credit],
        "uci_saved_baseline",
    )
    item = SavedQuery.objects.get(pk=saved["id"])
    require(item.baseline and item.baseline_basis == [], "saved_without_legacy_basis")
    comparison = report["result"]
    version = comparison["input_version"]
    other_result = request(other, "/api/v1/analysis/compare/", method="POST", body=query)
    require(other_result["input_version"] == version, "second_account_can_read_dataset")

    fields = {
        "detail": ["qualification_version", "report_kind", "fetched_at_basis"],
        "aggregate": ["mean_difference", "rank"],
    }

    def payload(kind, v):
        return {"kind": kind, "groups": [query | {"input_version": v}], "fields": fields[kind]}

    def issue(kind, v, count):
        ticket = request(
            web, EXPORTS, method="POST", body=payload(kind, v), status=201, uncached=True
        )
        route = EXPORTS + ticket["id"] + "/"
        require(request(web, route, uncached=True) == ticket, "owned_ticket_metadata")
        request(other, route, status=404, code="not_found", uncached=True)
        request(other, route, method="DELETE", status=404, code="not_found", uncached=True)
        status, response, headers = other.request(route + "download/")
        require(
            status == 404
            and response == {"code": "not_found"}
            and "Content-Disposition" not in headers,
            "foreign_download_no_attachment",
        )
        rows, evidence = download_csv(web, route + "download/", ticket, count)
        require(
            all(
                row["attribution"] == credit
                and row["source"] == "uci.501"
                and row["product"] == str(product.pk)
                and row["data_scope"] == "formal"
                and row["standard_series"] == "not_applicable"
                and row["input_version"] == v
                and row["method"] == "compare"
                and row["method_version"] == query["method_version"]
                and row["indicator"] == metric
                and row["unit"] == unit(metric)
                for row in rows
            ),
            "csv_source_credit_processing_and_version",
        )
        return route + "download/", rows, evidence

    request(
        web,
        EXPORTS,
        method="POST",
        body=payload("detail", version),
        csrf=False,
        status=403,
        code="csrf_failed",
    )
    request(
        web,
        EXPORTS,
        method="POST",
        status=400,
        code="invalid_request",
        body=payload("detail", version) | {"fields": ["raw_value"]},
    )
    detail_route, detail, detail_evidence = issue("detail", version, 96)
    aggregate_route, aggregate, aggregate_evidence = issue("aggregate", version, 6)
    check_detail_csv(detail, query, epochs, values, indexed)
    _, pair, differences = csv_summary(values, start, metric)
    require((comparison["E_common"], comparison["P"]) == pair[:2], "csv_pair_counts")

    def check_aggregate(rows, expected_samples, expected_mean):
        paired = [row for row in rows if row["P"]]
        require(
            len(paired) == 2
            and {row["entity"] for row in paired} == {str(epoch) for epoch in epochs.values()}
            and all(row["E_common"] == "48" and int(row["P"]) == expected_samples for row in paired)
            and all("key" not in row and "value" not in row for row in rows),
            "aggregate_csv_pairs_and_no_detail_fields",
        )
        for row in paired:
            near(row["mean_difference"], expected_mean, "aggregate_csv_paired_difference")

    check_aggregate(aggregate, pair[1], pair[2])
    require(
        len(request(web, EXPORTS, uncached=True)["results"]) == 2
        and request(other, EXPORTS, uncached=True)["results"] == []
        and ExportTicket.objects.count() == 2,
        "account_lists_and_rejected_requests_create_nothing",
    )
    result["private_h"] = {"detail_csv": detail_evidence, "aggregate_csv": aggregate_evidence}

    # Keep the canonical value but add a competing original receipt with no source evidence.
    result["phase"] = "private_restricted_contribution"
    at = min(differences)
    excluded = (STATIONS[0], metric, at)
    unverified = Batch.objects.create(product=product, profile="injected-unverified-origin")
    Receipt.objects.create(
        batch=unverified,
        station_revision_id=indexed[excluded][1],
        ordinal=1,
        rule_version=1,
        outcome="first",
    )
    for route in (detail_route, aggregate_route):
        status, response, headers = web.request(route)
        require(
            status == 409
            and response == {"code": "input_changed"}
            and "Content-Disposition" not in headers,
            "old_ticket_does_not_download_restricted_bytes",
        )
    changed = rerun()
    fresh = changed["result"]
    current_version = fresh["input_version"]
    require(
        changed["state"] == "data_changed" and current_version != version,
        "saved_rechecks_current_contributions",
    )
    _, fresh_detail, reduced_evidence = issue("detail", current_version, 95)
    check_detail_csv(fresh_detail, query, epochs, values, indexed, excluded=excluded)
    _, fresh_aggregate, reduced_aggregate = issue("aggregate", current_version, 6)
    check_aggregate(
        fresh_aggregate, pair[1] - 1, (sum(differences.values()) - differences[at]) / (pair[1] - 1)
    )
    result["private_h"].update(
        two_sessions=True,
        csrf=True,
        foreign_resources_hidden=True,
        stale_tickets_rejected=True,
        excluded_contributions=1,
        reduced_detail_csv=reduced_evidence,
        reduced_aggregate_csv=reduced_aggregate,
    )


def verify(raw, runtime, result):
    from django.conf import settings
    from django.contrib.auth.models import Permission, User
    from legacy_receipts import grant_count
    from observations.history import stage_uci
    from observations.models import Batch, ImportAttempt, Product
    from observations.uci_catalog import register_uci
    from observations.uci_source import SOURCE_VERSION

    require(not Product.objects.exists(), "empty_product_catalog")
    password = secrets.token_urlsafe(24)

    def account(name, app=None, permission=None):
        user = User.objects.create_user(name, password=password)
        if permission:
            user.user_permissions.add(
                Permission.objects.get(content_type__app_label=app, codename=permission)
            )
        return user

    curator = account("v4-h-curator", "accounts", "manage_catalog")
    operator = account("v4-h-operator", "observations", "import_history")
    other = account("v4-h-other", "observations", "import_history")
    reader = account("v4-h-reader")
    second_reader = account("v4-h-second-reader")
    product = register_uci(curator.pk)
    ref = product.source_reference
    require(register_uci(curator.pk).pk == product.pk, "catalog_idempotence")
    require(ref.version == SOURCE_VERSION and grant_count() == 0, "source_card_only")

    runtime.redis()
    runtime.worker()
    base = runtime.web().base
    web = ResearchProbe(base, result).login(reader.username, password)
    owner = Probe(base).login(operator.username, password)
    nonowner = Probe(base).login(other.username, password)
    outsider = Probe(base).login(second_reader.username, password)

    def enqueue(expected):
        stage_id = stage_uci(operator.pk, BytesIO(raw))
        payload = {
            "stage_id": str(stage_id),
            "profile": PROFILE,
            "reason": "historical_verification",
        }
        src_path = Path(settings.S02_STAGE_DIR) / str(stage_id)
        require(src_path.is_file() and src_path.stat().st_mode & 0o777 == 0o600, "private_stage")
        request(nonowner, HISTORY, method="POST", body=payload, status=403)
        reply = request(owner, HISTORY, method="POST", body=payload, status=202)
        attempt = reply["attempt_id"]
        wait_for(
            "isolated H worker and stage cleanup",
            lambda: ImportAttempt.objects.filter(pk=attempt, stage__state="cleared").exists(),
            seconds=90,
        )
        row = ImportAttempt.objects.select_related("stage", "batch").get(pk=attempt)
        require(row.state == expected, "history_worker_" + (row.error_code or row.state))
        require(
            row.deliveries == 1
            and row.dispatch == "sent"
            and row.stage.source_reference_id == ref.pk
            and row.batch.source_reference_id == ref.pk
            and row.batch.identity == DIGEST
            and not src_path.exists(),
            "worker_source_and_cleanup",
        )
        status = request(owner, f"{HISTORY}{attempt}/", uncached=True)
        require(status["state"] == expected and "stage_id" not in status, "private_status")
        request(nonowner, f"{HISTORY}{attempt}/", status=403)
        request(web, f"{HISTORY}{attempt}/", status=403)
        return row.batch_id

    result["phase"] = "worker"
    batch = enqueue("succeeded")
    require(enqueue("duplicate") == batch and Batch.objects.count() == 1, "repeat_archive")
    actual = sql(
        """SELECT count(*), count(rc.locator), count(rv.raw_value), count(rv.raw_unit)
           FROM observations_receipt rc
           JOIN observations_stationrevision rv ON rv.id=rc.station_revision_id
           WHERE rc.batch_id=%s AND rc.outcome='first'""",
        batch,
    )
    require(actual == [(1152, 0, 0, 0)], "origin_receipts_without_raw_fields")
    result.update(
        source="uci.501",
        source_version=ref.version,
        dataset=ref.dataset,
        attribution=ref.credit,
        legacy_grants=grant_count(),
        worker_outcomes=["succeeded", "duplicate"],
        private_stage_and_status=True,
        pg_receipts=actual[0][0],
    )
    result["phase"] = "catalog_and_csv"
    request(Probe(base), CATALOG, status=403)
    directory = request(web, CATALOG, uncached=True)["results"]
    epochs = {row["name"]: row["site_epoch"] for row in directory}
    require(len(directory) == len(STATIONS) and set(epochs) == set(STATIONS), "two_uci_sites")
    for row in directory:
        require(
            row["source"] == "uci.501" and row["shape"] == "H" and row["attribution"] == ref.credit,
            "dataset_catalog_attribution",
        )
        for key in ("link", "history_link"):
            rows = request(web, row[key], uncached=True)["results"]
            require(
                rows and all(value["site_epoch"] == row["site_epoch"] for value in rows),
                "dataset_catalog_links",
            )
    values = csv_oracle(raw)
    indexed = sql_rows(product.pk, epochs, values)
    result["csv_postgres_keys"] = len(indexed)
    result["phase"] = "exact_and_analysis"
    route = "/api/v1/observations/current/?" + urlencode(
        dict(
            product=product.pk,
            site_epoch=epochs[STATIONS[0]],
            indicator="PM2.5",
            observed_at=STARTS[0].isoformat(),
            report_kind="hourly",
            window_definition="hourly_label_unspecified",
            standard_series="not_applicable",
        )
    )
    current = request(web, route, uncached=True)
    require(
        current["count"] == 1
        and current["results"][0]["revision_id"] == indexed[STATIONS[0], "PM2.5", STARTS[0]][1]
        and current["results"][0]["attribution"] == ref.credit,
        "exact_read_contributing_batch",
    )
    result["studies"] = studies = []
    for start in STARTS:
        for metric in METRICS:
            measure = window_result(
                web, product.pk, epochs, start, metric, values, indexed, [ref.credit]
            )
            studies.append(
                {
                    key: measure[key]
                    for key in (
                        "window_start",
                        "window_end",
                        "indicator",
                        "E_common",
                        "P",
                        "support_pages",
                    )
                }
            )
    private_research(web, outsider, product, epochs, values, indexed, ref.credit, result)
    require(grant_count() == 0, "no_legacy_grants_after_analysis_and_exports")


def sandbox():
    env = os.environ
    root = check_environment(env)
    result = {
        "status": "FAIL",
        "network": check_network(),
        "database": check_database(env, expected_marker=env["S06_RUN"], empty=True),
        "source_sha256": source_hash(),
    }
    (root / "stage").chmod(0o700)
    runtime = Runtime(root)
    try:
        import django

        django.setup()
        django_check("migrate", interactive=False)
        with runtime.managed():
            verify(archive(sys.stdin.buffer), runtime, result)
    except Exception as exc:
        result["error"] = type(exc).__name__
        if isinstance(exc, (AssertionError, IsolationError)):
            result["check"] = str(exc)
        result["frames"] = [
            f"{Path(f.filename).name}:{f.lineno}:{f.name}"
            for f in extract_tb(exc.__traceback__)[-8:]
        ]
    else:
        result.pop("phase", None)
        result["status"] = "PASS"
    result.update(runtime=runtime.lifecycle, remaining_processes=len(runtime.children))
    print(json.dumps(result))
    return int(result["status"] != "PASS")


def host():
    raw = archive(sys.stdin.buffer)
    run = "s06-" + secrets.token_hex(6)
    root = make_root(run)
    env = sandbox_environment(run, root, secrets.token_hex(32))
    result = {"run": run, "status": "FAIL", "archive_sha256": DIGEST, "rejected": []}
    print(root.relative_to(ROOT), flush=True)
    try:
        with freeze_source(root) as (snapshot, digest), cluster(env, result):
            result["source_sha256"] = digest
            command = sandbox_command(env, snapshot, "r0810_uci")
            index = command.index("--")
            command[index:index] = ["--tmpfs", env["S06_WORK_ROOT"] + "/stage"]
            command[-2:] = [str(ROOT / "scripts/r0810_uci_history.py"), "--sandbox"]
            process = subprocess.run(
                command, cwd=ROOT, env=env, input=raw, capture_output=True, timeout=220
            )
            result["sandbox_exit"] = process.returncode
            if process.stdout:
                result["sandbox"] = json.loads(process.stdout)
    except (IsolationError, OSError, ValueError, subprocess.SubprocessError) as exc:
        result["error"] = str(exc) if isinstance(exc, IsolationError) else type(exc).__name__
    finally:
        result["remaining_containers"] = bool(
            docker("ps", "-aq", "--filter", f"label={LABEL}={run}")
        )
        owned_root(run)
        for path in (root / "pg", root / "broker", root / "stage"):
            require(path.resolve(strict=True) == path and path.is_dir(), "cleanup_path")
            shutil.rmtree(path)
        result["cleanup"] = not result["remaining_containers"]
        if (
            result.get("sandbox_exit") == 0
            and result["cleanup"]
            and result["sandbox"]["source_sha256"] == result["source_sha256"]
        ):
            result["status"] = "PASS"
        (root / "V01" / "uci-history.json").write_text(json.dumps(result, indent=2) + "\n")
    print("V4 UCI H", result["status"], run, flush=True)
    return int(result["status"] != "PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sandbox", action="store_true", help=argparse.SUPPRESS)
    sys.exit(sandbox() if parser.parse_args().sandbox else host())
