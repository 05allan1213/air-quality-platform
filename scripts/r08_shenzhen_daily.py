#!/usr/bin/env python3
"""Verify a locally held, authorized Shenzhen city AQI snapshot in a disposable database."""

import argparse
import json
import os
import secrets
import shutil
import subprocess
import sys
from contextlib import contextmanager
from datetime import datetime, time, timedelta
from decimal import Decimal
from io import StringIO
from pathlib import Path
from threading import Thread
from unittest.mock import patch
from urllib.parse import urlencode
from wsgiref.simple_server import make_server

from s01_runtime import ROOT, Client
from s06_guard import IsolationError, require
from s06_runtime import QuietHTTP
from s07_host_guard import check_database, check_environment, check_process_network
from verify_s07_host import (
    cluster,
    environment,
    freeze_source,
    inventory,
    make_root,
    sandbox_command,
)

if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from observations.shenzhen_daily import (  # noqa: E402
    AUDIT_ACTION,
    AUDIT_KIND,
    CITY,
    DAY,
    PRODUCT,
    PROFILE,
    PUBLISHER,
    RESOURCE,
    SOURCE,
    SOURCE_VERSION,
    ZONE,
    load_sample,
    read_private_sample,
)

EXACT = "/api/v1/observations/current/"


def local_midnight(day):
    return datetime.combine(day, time.min, tzinfo=ZONE)


@contextmanager
def web_server():
    from django.core.wsgi import get_wsgi_application

    application = get_wsgi_application()
    with make_server("127.0.0.1", 0, application, handler_class=QuietHTTP) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join(3)
            require(not thread.is_alive(), "web_thread_remaining")


def verify(sample_path, evidence):
    from accounts.models import ExportTicket, GovernanceAction
    from django.contrib.auth.models import Permission, User
    from django.core.management import CommandError, call_command
    from django.db import connection
    from legacy_receipts import grant_count
    from observations.models import Batch, CityIdentifier, CityObservation, Product
    from observations.projection import publication_receipts

    contents = read_private_sample(sample_path)
    captured, rows = load_sample(contents)
    first, last = min(rows), max(rows)
    empty = last + DAY
    password = secrets.token_urlsafe(24)
    operator = User.objects.create_user("r0810-shenzhen-operator", password=password)
    operator.user_permissions.add(
        Permission.objects.get(content_type__app_label="observations", codename="import_history")
    )
    reader = User.objects.create_user("r0810-shenzhen-reader", password=password)
    require(not Product.objects.exists() and not CityIdentifier.objects.exists(), "empty_catalog")

    def run_import(user=operator, path=sample_path, date_from=first, date_until=empty):
        output = StringIO()
        call_command(
            "import_shenzhen_daily",
            actor=user.username,
            file=path,
            date_from=date_from,
            date_until=date_until,
            stdout=output,
        )
        return output.getvalue().split()

    def reject_import(code, **kwargs):
        try:
            run_import(**kwargs)
        except CommandError as exc:
            require(str(exc) == code, "unexpected_command_error")
        else:
            require(False, "unexpected_command_success")

    missing = sample_path.with_name("not-present.json")
    reject_import("permission_denied", user=reader, path=missing)
    reject_import("private_local_input_required", path=missing)
    audits = GovernanceAction.objects.filter(target_kind=AUDIT_KIND, action=AUDIT_ACTION)
    evidence["phase"] = "audit_rollback"
    with patch("accounts.governance.receipt", side_effect=RuntimeError("injected audit failure")):
        try:
            run_import()
        except RuntimeError as exc:
            require(str(exc) == "injected audit failure", "unexpected_audit_failure")
        else:
            require(False, "audit_failure_did_not_abort")
    require(
        not Product.objects.exists()
        and not CityIdentifier.objects.exists()
        and not Batch.objects.exists()
        and not CityObservation.objects.exists()
        and not audits.exists(),
        "audit_failure_did_not_rollback",
    )

    evidence["phase"] = "import_and_replay"
    batch_id, outcome = run_import()
    require(outcome == "imported", "batch_create")
    batch = Batch.objects.select_related("product", "source_reference").get(pk=batch_id)
    product = batch.product
    require(grant_count() == 0, "unexpected_legacy_uses")
    require(batch.source_reference.version == SOURCE_VERSION, "batch_source_version")
    identity = CityIdentifier.objects.get(source=product.source, kind="code", code=CITY)
    require(identity.source_reference_id == batch.source_reference_id, "catalog_source_version")
    require(run_import() == [batch_id, "replayed"], "batch_replay")
    control_path = sample_path.with_name("shenzhen-d-negative.json")
    control_path.touch(mode=0o600, exist_ok=False)
    for key, value, code in (
        ("city_source_code", "440305000000", "city_scope_mismatch"),
        ("station_code", "r08-station-control", "invalid_city_row"),
        ("aqi", (rows[first]["aqi"] + 1) % 501, "batch_conflict"),
    ):
        sample = json.loads(contents)
        row = next(row for row in sample["rows"] if row["local_report_date"] == first.isoformat())
        row[key] = value
        control_path.write_text(json.dumps(sample))
        reject_import(code, path=control_path)
    reject_import("file_outside_declared_dates", date_from=first + DAY)
    action = audits.get()
    require(
        action.actor_id == operator.pk
        and action.reason_code == "verified_daily_source_file"
        and action.target == str(batch.pk)
        and (action.before_state, action.after_state) == ("absent", "imported"),
        "batch_audit",
    )

    evidence["phase"] = "sql_and_http"
    with connection.cursor() as cursor:
        cursor.execute(
            """SELECT k.local_report_date,k.city_id,k.object_code,k.observed_at_utc,k.report_kind,
                      k.window_definition,k.standard_series,r.value,r.unit,r.source_description,r.quality,
                      r.raw_value,r.raw_unit,rc.locator,b.fetched_at,b.source_reference_id
               FROM observations_cityobservation k
               JOIN observations_cityrevision r ON r.key_id=k.id AND r.is_current AND NOT r.candidate
               JOIN observations_receipt rc ON rc.city_revision_id=r.id AND rc.outcome='first'
               JOIN observations_batch b ON b.id=rc.batch_id AND b.product_id=k.product_id
               WHERE k.product_id=%s AND NOT k.disputed AND NOT k.retired AND NOT b.redacted
               ORDER BY k.local_report_date""",
            [product.pk],
        )
        sql_rows = cursor.fetchall()
    require(len(sql_rows) == len(rows), "postgres_row_count")
    common = {
        "product": product.pk,
        "city": identity.city_id,
        "indicator": "AQI",
        "report_kind": "daily",
        "window_definition": "local_daily",
        "standard_series": "unknown",
    }

    def get(client, day, **kwargs):
        return client.call(
            EXACT + "?" + urlencode(common | {"local_report_date": day.isoformat()} | kwargs)
        )

    with web_server() as base:
        require(get(Client(base), first)[0] == 403, "anonymous_visibility")
        web = Client(base)
        web.login(reader.username, password)
        for day, *attrs in sql_rows:
            source_row = rows[day]
            require(
                attrs
                == [
                    identity.city_id,
                    CITY,
                    None,
                    "daily",
                    "local_daily",
                    "unknown",
                    Decimal(source_row["aqi"]),
                    "1",
                    source_row["source_quality_text"],
                    "valid",
                    None,
                    None,
                    None,
                    captured,
                    batch.source_reference_id,
                ],
                "postgres_data_and_lineage",
            )
            status, body = get(web, day)
            require(status == 200 and body["count"] == 1, "daily_read")
            row = body["results"][0]
            require(
                row["source"] == SOURCE
                and row["product"] == product.pk
                and row["city"] == identity.city_id
                and row["synthetic"] is False
                and row["local_report_date"] == day.isoformat()
                and row["observed_at"] is None
                and row["standard_series"] == "unknown"
                and row["standard_basis"] == "unknown"
                and row["comparable"] is False
                and row["grade"] is None
                and row["color"] in (None, "")
                and row["source_description"] == attrs[8]
                and row["source_published_at"] is None
                and Decimal(row["value"]) == attrs[6]
                and row["unit"] == attrs[7]
                and row["quality"] == attrs[9]
                and row["attribution"] == batch.source_reference.credit
                and row["attribution"] in body["rights_attributions"],
                "daily_projection",
            )
            require(
                datetime.fromisoformat(row["window_start"]) == local_midnight(day)
                and datetime.fromisoformat(row["window_end"]) == local_midnight(day + DAY),
                "local_day_bounds",
            )
        status, body = get(web, empty)
        require(
            (status, body["count"], body["reason"]) == (200, 0, "no_observation_at_time"),
            "legal_empty_day",
        )
        require(get(web, first, city=identity.city_id + 1)[0] == 403, "unknown_city_visibility")
        require(get(web, first, scope="synthetic")[0] == 403, "synthetic_scope_mismatch")
        hourly = {key: value for key, value in common.items() if key != "report_kind"}
        require(
            web.call(
                EXACT
                + "?"
                + urlencode(
                    hourly
                    | {
                        "report_kind": "hourly",
                        "window_definition": "hourly_label_unspecified",
                        "observed_at": local_midnight(first).isoformat(),
                    }
                )
            )[0]
            == 400,
            "hourly_shape_mismatch",
        )
        selection = {
            "product": product.pk,
            "source": SOURCE,
            "cities": [identity.city_id],
            "indicators": ["AQI"],
            "report_kind": "daily",
            "window_definition": "local_daily",
            "standard_series": {"AQI": "unknown"},
            "start": local_midnight(first).isoformat(),
            "end": local_midnight(first + DAY).isoformat(),
        }
        group = {"selection": selection, "method": "detail", "input_version": "0" * 64}
        require(
            web.call("/api/v1/me/exports/", data={"kind": "detail", "groups": [group]})[0] == 403,
            "raw_attachment_must_be_denied",
        )
        require(not ExportTicket.objects.exists(), "denied_request_must_not_sign_ticket")

        evidence["phase"] = "capture_lineage"
        originals = dict(batch.receipts.values_list("ordinal", "city_revision_id"))
        exact = {day: get(web, day) for day in rows}
        tick = timedelta(microseconds=1)

        def duplicate_capture(offset, capture_rows, expected_revisions):
            # Keep the database verifier offline while exercising preview-mode orchestration.
            output = StringIO()
            with patch(
                "observations.shenzhen_daily.fetch_preview",
                return_value=(captured + offset, capture_rows),
            ):
                call_command("import_shenzhen_daily", actor=operator.username, stdout=output)
            new_id, result = output.getvalue().split()
            require(result == "imported" and new_id != batch_id, "duplicate_capture_batch")
            new_batch = Batch.objects.get(pk=new_id)
            require(
                new_batch.source_reference_id == batch.source_reference_id
                and new_batch.fetched_at == captured + offset
                and set(new_batch.receipts.values_list("ordinal", "city_revision_id", "outcome"))
                == {
                    (ordinal, revision, "duplicate")
                    for ordinal, revision in expected_revisions.items()
                },
                "duplicate_capture_receipts",
            )

        duplicate_capture(tick, rows, originals)
        require(
            list(publication_receipts(product).values_list("batch_id", flat=True))
            == [batch.pk] * len(rows)
            and {day: get(web, day) for day in rows} == exact,
            "duplicate_capture_contribution_and_exact_attribution",
        )

        # Model a pre-V4 contribution without weakening database provenance guards.
        legacy = Batch.objects.create(product=product, profile=PROFILE, fetched_at=captured - tick)
        require(batch.receipts.filter(ordinal=1).update(batch=legacy) == 1, "legacy_fixture")
        legacy_sample = json.loads(contents)
        legacy_sample["obtained_at_utc"] = legacy.fetched_at.isoformat()
        legacy_sample["rows"] = [rows[first]]
        control_path.write_text(json.dumps(legacy_sample))
        require(
            run_import(path=control_path) == [str(legacy.pk), "replayed"],
            "legacy_same_capture_replay",
        )
        require(
            Batch.objects.get(pk=legacy.pk).source_reference_id is None,
            "legacy_replay_preserves_source_reference",
        )
        duplicate_capture(2 * tick, {first: rows[first]}, {1: originals[1]})
        require(
            set(publication_receipts(product).values_list("city_revision_id", flat=True))
            == set(originals.values()) - {originals[1]},
            "legacy_batch_lineage_isolation",
        )
        for day in rows:
            status, body = get(web, day)
            if day == first:
                require(
                    (status, body["count"], body["reason"], body["rights_attributions"])
                    == (200, 0, "no_observation_at_time", []),
                    "legacy_duplicate_invisible_to_reader",
                )
            else:
                require((status, body) == exact[day], "current_contribution_stays_visible")

    evidence.update(
        source=SOURCE,
        product=PRODUCT,
        data_kind="D",
        publisher=PUBLISHER,
        resource_id=RESOURCE,
        access_classification="无条件开放",
        acquired_at_utc=captured.isoformat(),
        source_time_zone=ZONE.key,
        days=[day.isoformat() for day in sorted(rows)],
        verified_rows=len(rows),
        pg_receipts=len(sql_rows),
        source_version=batch.source_reference.version,
        legacy_grants=grant_count(),
        checks={
            "file_import_command": True,
            "ordinary_operator_named_permission": True,
            "audit_transaction_rollback": True,
            "same_capture_replay": True,
            "preview_command_with_captured_input": True,
            "duplicate_capture_contribution_and_exact_attribution": True,
            "legacy_replay_preserves_source_reference": True,
            "legacy_duplicate_invisible_to_reader": True,
            "different_content_same_capture_denied": True,
            "district_and_station_denied": True,
            "outside_declared_dates_denied": True,
            "reader_cannot_import": True,
            "anonymous_http": 403,
            "authenticated_exact_http": 200,
            "source_postgres_session_reconciled": True,
            "unknown_standard_and_no_inferred_grade": True,
            "missing_report_http": 200,
            "missing_report_count": 0,
            "hourly_and_synthetic_isolation": True,
            "detail_export_http": 403,
            "raw_fields_absent_from_postgres": True,
        },
    )


def sandbox():
    env = os.environ
    root = check_environment(env)
    evidence = {"status": "FAIL", "network": check_process_network(env["S06_HOST_NET_NS"])}
    evidence["database"] = check_database(env, empty=True)
    try:
        sample_path = root / "stage" / "shenzhen-d.json"
        require(env["CNEMC_MODE"] == "off", "cnemc_not_off")
        os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"
        import django
        from django.core.management import call_command

        django.setup()
        from observations.policy import Denied

        call_command("migrate", verbosity=0, interactive=False)
        try:
            verify(sample_path, evidence)
        except Denied as exc:
            raise IsolationError(exc.code) from None
        evidence.pop("phase", None)
        evidence["status"] = "PASS"
    except Exception as exc:
        # Requirement labels are safe. Omit exception payloads, queries and source content.
        evidence["error"] = str(exc) if isinstance(exc, IsolationError) else type(exc).__name__
    (root / "V01" / "shenzhen-d.json").write_text(json.dumps(evidence, indent=2) + "\n")
    return int(evidence["status"] != "PASS")


def host(input_path):
    contents = read_private_sample(input_path)
    load_sample(contents)
    run = f"s07-b-{secrets.token_hex(6)}"
    root = make_root(run)
    env = environment(run, root)
    evidence = {
        "run": run,
        "scope": "08.10 Shenzhen D local AQI verification",
        "status": "FAIL",
        "rejections": [],
    }
    print(root.relative_to(ROOT), flush=True)
    try:
        require(not any(inventory(run).values()), "run_exists")
        protected = root / "stage" / "shenzhen-d.json"
        with protected.open("xb") as output:
            os.fchmod(output.fileno(), 0o600)
            output.write(contents)
        with freeze_source(root) as (snapshot, digest), cluster(env, evidence):
            evidence["source_sha256"] = digest
            args = sandbox_command(env, snapshot, "guard")[:-3] + [__file__, "_sandbox"]
            evidence["sandbox_exit"] = subprocess.run(
                args,
                cwd=ROOT,
                env=env,
                check=False,
                timeout=100,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            ).returncode
            receipt = root / "V01" / "shenzhen-d.json"
            if receipt.exists():
                evidence["sandbox"] = json.loads(receipt.read_text())
    except Exception as exc:
        evidence["error"] = str(exc) if isinstance(exc, IsolationError) else type(exc).__name__
    finally:
        evidence["remaining_resources"] = inventory(run)
        for name in ("stage", "pg", "broker"):
            path = root / name
            require(path.resolve(strict=True) == path and path.is_dir(), "cleanup_path")
            shutil.rmtree(path)
        evidence["cleanup"] = not any(evidence["remaining_resources"].values())
        if (
            evidence.get("sandbox_exit") == 0
            and evidence.get("sandbox", {}).get("status") == "PASS"
            and evidence["cleanup"]
        ):
            evidence["status"] = "PASS"
        (root / "V01" / "result.json").write_text(json.dumps(evidence, indent=2) + "\n")
    print(f"R08 Shenzhen D {evidence['status']} {run}")
    return int(evidence["status"] != "PASS")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("sample", type=Path, help="owner-only normalized local Shenzhen snapshot")
    options = cli.parse_args()
    if str(options.sample) == "_sandbox":
        raise SystemExit(sandbox())
    try:
        raise SystemExit(host(options.sample))
    except (OSError, ValueError, KeyError, TypeError, IsolationError) as exc:
        # JSON parsing and coercion errors may embed excerpts of the private sample.
        cli.exit(1, f"R08 Shenzhen D failed ({type(exc).__name__})\n")
