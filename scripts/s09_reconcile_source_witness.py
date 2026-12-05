"""Verify one explicit source witness candidate against its exact PostgreSQL Run."""

import argparse
import json
import math
import os
import re
import stat
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from uuid import UUID

from collection.source_witness import (
    CANDIDATE_SLOTS,
    EDITIONS,
    LOCAL,
    REASONS,
    SCHEMA,
    STANDARD_BASES,
    STANDARDS,
    as_time,
    decimal,
    eligible,
    no_constant,
    private_directory,
    summary,
    unique,
    unit,
    utc,
)
from psycopg import sql

# Output built only from these closed vocabularies and bounded aggregate counts.
FIELDS = frozenset(
    {
        "schema",
        "endpoint",
        "run",
        "product",
        "source_reference",
        "version",
        "observed_at",
        "scheduled_for",
        "fetched_at",
        "source_zone",
        "input_bytes",
        "compute_ms",
        "cities",
        "objects",
        "fields",
    }
)
UTC_TIME = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{6})?\+00:00"
)
HEX = re.compile(r"[0-9a-f]{64}")
ALLOWED_BASES = {
    ("unknown", "unknown"),
    ("not_applicable", "not_applicable"),
    *((s, b) for s in STANDARDS for b in STANDARD_BASES),
}


def count(value, upper):
    return type(value) is int and 0 < value <= upper


def validate(receipt, endpoint, run_id):
    _, _, _, version, max_rows, max_bytes, fields = EDITIONS[endpoint]
    if (
        type(receipt) is not dict
        or set(receipt) != FIELDS
        or (
            receipt["schema"],
            receipt["endpoint"],
            receipt["run"],
            receipt["version"],
            receipt["source_zone"],
        )
        != (SCHEMA, endpoint, str(run_id), version, str(LOCAL))
        or any(not count(receipt[key], 2**63 - 1) for key in ("product", "source_reference"))
        or not count(receipt["objects"], max_rows)
        or not count(receipt["cities"], receipt["objects"])
        or (endpoint != "A07" and receipt["cities"] != receipt["objects"])
        or not count(receipt["input_bytes"], max_bytes)
        or type(receipt["compute_ms"]) not in (int, float)
        or not 0 <= receipt["compute_ms"] <= 60_000
        or not math.isfinite(receipt["compute_ms"])
        or type(receipt["fields"]) is not dict
        or set(receipt["fields"]) != set(fields)
    ):
        raise ValueError("unsupported_receipt")
    for key in ("observed_at", "scheduled_for", "fetched_at"):
        value = receipt[key]
        if (
            type(value) is not str
            or not UTC_TIME.fullmatch(value)
            or utc(datetime.fromisoformat(value)) != value
        ):
            raise ValueError("unsupported_receipt_time")
    for field in fields:
        fact = receipt["fields"][field]
        if (
            type(fact) is not dict
            or set(fact) != {"counts", "hmac"}
            or type(fact["hmac"]) is not str
            or not HEX.fullmatch(fact["hmac"])
        ):
            raise ValueError("unsupported_receipt_field")
        counts = fact["counts"]
        if (
            type(counts) is not dict
            or not counts
            or not counts.keys() <= REASONS.keys()
            or any(not count(n, receipt["objects"]) for n in counts.values())
            or sum(counts.values()) != receipt["objects"]
        ):
            raise ValueError("unsupported_receipt_counts")
    return receipt


def load(directory, endpoint, run_id):
    if endpoint not in EDITIONS or not isinstance(run_id, UUID):
        raise ValueError("explicit_endpoint_and_run_required")
    selected = None
    with private_directory(directory) as (root, key):
        for slot in CANDIDATE_SLOTS:
            try:
                fd = os.open(
                    f"{endpoint}-{slot}.json",
                    os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW,
                    dir_fd=root,
                )
                with os.fdopen(fd, "rb") as file:
                    state = os.fstat(file.fileno())
                    if (
                        not stat.S_ISREG(state.st_mode)
                        or state.st_uid != os.geteuid()
                        or state.st_nlink != 1
                        or stat.S_IMODE(state.st_mode) != 0o600
                        or not count(state.st_size, 8192)
                    ):
                        continue
                    data = file.read(8193)
                if len(data) != state.st_size:
                    continue
                raw = json.loads(data, parse_constant=no_constant, object_pairs_hook=unique)
            except (OSError, ValueError, RecursionError):
                continue
            if type(raw) is not dict or raw.get("run") != str(run_id):
                continue
            if selected is not None:
                raise ValueError("duplicate_run_witness")
            selected = validate(raw, endpoint, run_id)
    if selected is None:
        raise ValueError("explicit_run_witness_not_found")
    return selected, key


def rows(cursor, run):
    station = run.endpoint == "A07"
    if station:
        directory = sql.SQL("""
             JOIN observations_stationidentifier si ON si.source_id = %s AND si.kind = 'code'
                 AND si.code = i.object_code AND si.active_period @> i.observed_at
             JOIN observations_station s ON s.id = si.station_id AND s.source_id = si.source_id
             JOIN observations_siteepoch ep ON ep.station_id = s.id AND ep.active_period @> i.observed_at
                 AND ep.name = s.name
             JOIN observations_city c ON c.id = ep.city_id AND c.source_id = si.source_id
             JOIN observations_cityidentifier ci ON ci.city_id = c.id AND ci.source_id = si.source_id
                 AND ci.kind = 'code' AND ci.active_period @> i.observed_at
        """)
        identity, name = sql.SQL("ep.id"), sql.SQL("ep.name")
    else:
        directory = sql.SQL("""
             JOIN observations_cityidentifier ci ON ci.source_id = %s AND ci.kind = 'code'
                 AND ci.code = i.object_code AND ci.active_period @> i.observed_at
             JOIN observations_city c ON c.id = ci.city_id AND c.source_id = ci.source_id
        """)
        identity, name = sql.SQL("c.id"), sql.Literal("")
    side = "station" if station else "city"
    cursor.execute(
        sql.SQL("""
        SELECT i.id, ci.code, i.object_code, i.observed_at, i.indicator, i.status, i.accepted,
               i.reason, r.id, v.quality, v.value, v.unit, v.limit_value, v.limit_operator,
               k.standard_series, k.product_id, k.{entity}, {identity}, k.object_code,
               k.observed_at_utc, k.indicator, k.report_kind, k.window_definition, c.id, r.outcome,
               c.name, {name}, k.source_local_date, k.local_report_date,
               v.provenance->>'source_timezone', v.provenance->>'timezone_basis',
               v.provenance->>'issue', v.provenance->>'standard_basis',
               r.collection_metadata->>'source_time',
               CASE WHEN NOT (r.collection_metadata ? 'source_grade') THEN NULL
                    WHEN jsonb_typeof(r.collection_metadata->'source_grade') = 'number'
                         AND r.collection_metadata->>'source_grade' ~ '^[1-6]$'
                    THEN (r.collection_metadata->>'source_grade')::integer
                    WHEN r.collection_metadata IS NULL THEN NULL
                    ELSE -1 END AS source_grade,
               CASE WHEN COALESCE(v.provenance->>'issue', i.reason) <> '' THEN EXISTS(
                   SELECT FROM observations_qualityissue q WHERE q.run_item_id = i.id
                       AND q.run_id = i.run_id AND q.batch_id = %s AND q.product_id = %s
                       AND q.code = COALESCE(v.provenance->>'issue', i.reason)
                       AND q.receipt_id IS NOT DISTINCT FROM r.id
               ) END AS linked_issue
          FROM collection_runitem i
          {directory}
          LEFT JOIN observations_receipt r ON r.collection_item_id = i.id AND r.batch_id = %s
               AND r.rule_version = 1
          LEFT JOIN {revision} v ON v.id = r.{revision_fk}
          LEFT JOIN {observation} k ON k.id = v.key_id
         WHERE i.run_id = %s AND i.window_id = %s AND i.observed_at = %s
           AND i.generation = %s AND i.owner = %s AND i.local_report_date IS NULL
         LIMIT %s
    """).format(
            directory=directory,
            revision=sql.Identifier(f"observations_{side}revision"),
            revision_fk=sql.Identifier(f"{side}_revision_id"),
            observation=sql.Identifier(f"observations_{side}observation"),
            entity=sql.Identifier("site_epoch_id" if station else "city_id"),
            identity=identity,
            name=name,
        ),
        [
            run.batch_id,
            run.window.product_id,
            run.job.product.source_id,
            run.batch_id,
            run.pk,
            run.window_id,
            run.window.target_start,
            run.generation,
            run.owner,
            run.manifest_count + 1,
        ],
    )
    return cursor.fetchall()


def verified_label(encoded, at):
    try:
        # The receipt retains a permitted time label, not a second request or packet.
        return as_time(encoded) == at
    except (ValueError, OverflowError):
        return False


def check_rows(cursor, run, checkpoint, key):
    facts = rows(cursor, run)
    if len(facts) != run.manifest_count or len({row[0] for row in facts}) != len(facts):
        raise ValueError("incomplete_or_ambiguous_lineage")
    quality_counts, standards, outcomes = Counter(), Counter(), Counter()
    cells = []
    receipts = 0
    for (
        _,
        city,
        code,
        at,
        indicator,
        status,
        accepted,
        reason,
        receipt,
        quality,
        value,
        measure,
        limit,
        op,
        standard,
        product,
        entity,
        identity,
        k_code,
        k_at,
        k_indicator,
        kind,
        window,
        city_id,
        outcome,
        area,
        station,
        local_date,
        report_date,
        zone,
        zone_basis,
        pg_issue,
        basis,
        source_label,
        declared_grade,
        linked_issue,
    ) in facts:
        if indicator not in EDITIONS[run.endpoint][-1] or (
            run.job.city_id and run.job.city_id != city_id
        ):
            raise ValueError("unverifiable_observation_identity")
        day = at.astimezone(LOCAL).date()
        if receipt is None:
            if accepted or status not in {"absent", "rejected"}:
                raise ValueError("observation_missing_receipt")
            before, issue, measure, value, standard, basis, declared_grade = (
                status,
                reason,
                "",
                "",
                "",
                "",
                0,
            )
        else:
            if (
                (product, entity, k_code, k_at, k_indicator, kind, window)
                != (
                    run.window.product_id,
                    identity,
                    code,
                    at,
                    indicator,
                    "hourly",
                    "hourly_label_unspecified",
                )
                or not accepted
                or status != "accepted"
                or outcome != "first"
                or measure != unit(indicator)
                or local_date != day
                or report_date is not None
                or (zone, zone_basis) != (str(LOCAL), "cnemc_source_local_label")
                or not verified_label(source_label, at)
                or (
                    declared_grade is not None
                    and (indicator != "AQI" or not count(declared_grade, 6))
                )
                or (standard, basis) not in ALLOWED_BASES
            ):
                raise ValueError("not_a_verified_first_observation")
            issue = pg_issue
            receipts += 1
            declared_grade = declared_grade or 0
            if quality == "missing" and value is None and limit is None and op == "":
                before, value = "missing", ""
            elif quality == "censored" and value is None and limit is not None and op == "<":
                before, value = "censored", decimal(limit)
            elif (
                quality in {"valid", "suspect"} and value is not None and limit is None and op == ""
            ):
                before, value = f"{quality}_{'zero' if value == 0 else 'number'}", decimal(value)
                if before == "valid_zero":
                    quality_counts[f"{indicator}:valid_zero"] += 1
            else:
                raise ValueError("unverifiable_observation_quality")
            quality_counts[f"{indicator}:{quality}"] += 1
            standards[f"{indicator}:{standard}"] += 1
            outcomes[outcome] += 1
        if issue not in REASONS[before] or (issue and linked_issue is not True):
            raise ValueError("unverified_quality_reason")
        cells.append(
            (
                city,
                code,
                utc(at),
                indicator,
                area,
                station,
                day.isoformat(),
                before,
                issue,
                measure,
                value,
                standard,
                basis,
                declared_grade,
            )
        )
    cursor.execute("SELECT count(*) FROM observations_receipt WHERE batch_id=%s", [run.batch_id])
    if not receipts or cursor.fetchone() != (receipts,):
        raise ValueError("unbound_batch_receipts")
    comparison = summary(run.endpoint, cells, key, run.pk)
    differences = [
        field
        for field, value in comparison["fields"].items()
        if checkpoint["fields"][field] != value
    ]
    equal = (
        comparison["cities"] == checkpoint["cities"]
        and comparison["objects"] == checkpoint["objects"]
        and not differences
    )
    return {
        "result": "PASS" if equal else "FAIL",
        "batch": run.batch_id,
        "items": len(facts),
        "receipts": receipts,
        "observed_at": utc(run.window.target_start),
        "source_local_date": run.window.target_start.astimezone(LOCAL).date().isoformat(),
        "fetched_at": utc(run.fetched_at),
        "origin_compute_ms": round(checkpoint["compute_ms"], 3),
        "cities": comparison["cities"],
        "objects": comparison["objects"],
        "mismatched_fields": differences,
        "source_counts": {
            field: {
                state: checkpoint["fields"][field]["counts"][state]
                for state in REASONS
                if state in checkpoint["fields"][field]["counts"]
            }
            for field in EDITIONS[run.endpoint][-1]
        },
        "quality": dict(quality_counts),
        "standards": dict(standards),
        "outcomes": dict(outcomes),
    }


def reconcile(directory, endpoint, run_id):
    from collection.models import Run
    from django.db import connection, transaction

    receipt, key = load(directory, endpoint, run_id)
    if (
        connection.vendor != "postgresql"
        or connection.in_atomic_block
        or not connection.get_autocommit()
    ):
        raise ValueError("standalone_postgresql_required")
    with transaction.atomic(durable=True), connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        cursor.execute("SET LOCAL statement_timeout = '20s'")
        run = Run.objects.select_related(
            "job__product__source", "window", "batch", "source_reference"
        ).get(pk=run_id)
        if (
            run.endpoint != endpoint
            or not eligible(run)
            or run.status != "finished"
            or run.request_state != "responded"
            or not run.owner
            or not run.batch_id
            or run.batch.redacted
            or (run.batch.product_id, run.batch.profile)
            != (run.window.product_id, run.window.profile)
            or (run.window.product_id, run.source_reference_id)
            != (receipt["product"], receipt["source_reference"])
            or run.batch.source_reference_id != run.source_reference_id
            or run.batch.fetched_at != run.fetched_at
            or run.batch.acquired_at != run.reserved_at
            or not 0 < run.manifest_count <= EDITIONS[endpoint][4] * len(EDITIONS[endpoint][-1])
            or (utc(run.window.target_start), utc(run.scheduled_for), utc(run.fetched_at))
            != (receipt["observed_at"], receipt["scheduled_for"], receipt["fetched_at"])
        ):
            raise ValueError("unverified_run")
        return {"endpoint": endpoint, "run": str(run.pk), **check_rows(cursor, run, receipt, key)}


def main(argv=None):
    import django

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("witness_directory", type=Path)
    parser.add_argument("endpoint", choices=EDITIONS)
    parser.add_argument("--run", required=True, type=UUID)
    args = parser.parse_args(argv)
    try:
        django.setup()
        result = reconcile(args.witness_directory, args.endpoint, args.run)
    except Exception:
        # No exception text, receipt contents, parameters, rows, or credentials in output.
        result = {"result": "FAIL", "error": "witness_or_batch_unverified"}
    print(json.dumps(result, sort_keys=True, allow_nan=False))
    return int(result["result"] != "PASS")


if __name__ == "__main__":
    sys.exit(main())
