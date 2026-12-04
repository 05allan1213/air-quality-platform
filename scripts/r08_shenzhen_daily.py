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
    CATALOGUE,
    CITY,
    DAY,
    PRODUCT,
    PROVIDER,
    PUBLISHER,
    RESOURCE,
    SOURCE,
    TERMS,
    ZONE,
    load_sample,
    read_private_sample,
)

EXACT = "/api/v1/observations/current/"


def local_midnight(day):
    return datetime.combine(day, time.min, tzinfo=ZONE)


def grant(operator, product, code, geography, start, end, op, fields):
    from observations.policy import OPERATIONS, clock, register_grant

    return register_grant(
        operator.pk,
        product.pk,
        operation=op,
        audience=OPERATIONS[op],
        geography=geography,
        object_code=code,
        indicator="AQI",
        data_from=start,
        data_until=end,
        fields=sorted(fields),
        terms=f"Local verification only | {TERMS} | fourth item (I) 1/3/6, (II) 2/5/6",
        terms_version="r08-shenzhen-local-verification",
        attribution=product.attribution,
        valid_from=clock(),
        valid_until=clock() + timedelta(hours=1),
        expiry_mode="recoverable" if op == "retain_normalized" else "hard",
    )


def add_city(source, name, code, geography, start):
    from observations.models import City, CityIdentifier
    from psycopg.types.range import Range

    city = City.objects.create(source=source, name=name, geography=geography)
    CityIdentifier.objects.create(
        source=source,
        city=city,
        code=code,
        evidence="R08 verified catalogue identity" if code == CITY else "R08 test control",
        active_period=Range(local_midnight(start), None, "[)"),
    )
    return city


def add_hourly_control(operator, day):
    from observations.models import Product, Source
    from observations.normalization import BatchContext, ProductProfile, normalize
    from observations.policy import REQUIRED, clock
    from observations.revisions import Candidate, fixture_ticket, ingest_batch

    source = Source.objects.create(namespace="r08.shenzhen.fixture", publisher="R08 F test fixture")
    product = Product.objects.create(
        source=source,
        code="city-hour-control",
        family="F",
        shape="C",
        level="city",
        synthetic=True,
        source_timezone=ZONE.key,
        attribution="R08 F hourly control",
    )
    city = add_city(source, "R08 F city", CITY, "shenzhen-control", day)
    for op in ("process_local", "retain_normalized", "display"):
        grant(operator, product, CITY, "shenzhen-control", day, day + DAY, op, REQUIRED)
    datum = normalize(
        ProductProfile("C", ZONE.key, "R08 F control", "hourly_label_unspecified"),
        {
            "object_code": CITY,
            "source_time": local_midnight(day).isoformat(),
            "indicator": "AQI",
            "raw_value": "11",
            "raw_unit": "1",
        },
        BatchContext(clock()),
    )
    ingest_batch(
        operator.pk,
        product.pk,
        fixture_ticket(product.pk),
        product.contract_version,
        [Candidate(datum)],
    )
    return product, city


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


def verify(sample_path, evidence, *, catalog_first):
    from accounts.models import ExportTicket, GovernanceAction
    from django.contrib.auth import get_user_model
    from django.core.management import CommandError, call_command
    from django.db import transaction
    from observations.disposition import reconcile_product
    from observations.models import (
        Batch,
        City,
        CityIdentifier,
        CityObservation,
        CityRevision,
        Product,
        Receipt,
        UseGrant,
    )
    from observations.policy import REQUIRED, Denied, Scope, clock, require_use, revoke_grant

    contents = read_private_sample(sample_path)
    captured, rows = load_sample(contents)
    require(len(rows) == 2, "two_city_days_required")
    first, last = min(rows), max(rows)
    empty = last + DAY
    user_model = get_user_model()
    call_command(
        "createsuperuser",
        username="r08-shenzhen-operator",
        email="",
        interactive=False,
        stdout=StringIO(),
    )
    operator = user_model.objects.get(username="r08-shenzhen-operator")
    password = secrets.token_urlsafe(24)
    reader = user_model.objects.create_user("r08-shenzhen-reader", password=password)
    evidence["phase"] = "register_daily_product"

    def setup(mode, *args, user=operator):
        output = StringIO()
        call_command(
            "register_shenzhen_daily", "--actor", user.username, mode, *args, stdout=output
        )
        return int(output.getvalue().strip())

    span = ("--date-from", first.isoformat(), "--date-until", (empty + DAY).isoformat())
    validity = (clock() + timedelta(hours=1)).isoformat()

    def confirm(use, basis="r08-shenzhen-local-verification"):
        pk = setup(
            "confirm-use",
            *span,
            "--use",
            use,
            "--valid-until",
            validity,
            "--basis",
            basis,
        )
        return UseGrant.objects.get(pk=pk)

    def reject_setup(mode, *args, user=operator, code="use_denied"):
        try:
            setup(mode, *args, user=user)
        except CommandError as exc:
            require(str(exc) == code, "unexpected_registration_error")
        else:
            require(False, "unexpected_registration_success")

    reject_setup("product", user=reader, code="permission_denied")
    product = Product.objects.get(pk=setup("product"))
    require(not product.usegrant_set.exists(), "registration_auto_grant")
    reject_setup("city", *span)
    require(not City.objects.filter(source=product.source).exists(), "unauthorized_directory")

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
        return output.getvalue().strip().split()

    def reject_import(code, **kwargs):
        try:
            run_import(**kwargs)
        except CommandError as exc:
            require(str(exc) == code, "unexpected_command_error")
        else:
            require(False, "unexpected_command_success")

    missing = sample_path.with_name("not-present.json")
    require(not missing.exists(), "invalid_missing_file_control")
    reject_import("permission_denied", user=reader, path=missing)
    reject_import("use_denied", path=missing)
    evidence["phase"] = "confirm_uses_and_register_city"
    for use in ("acquire_file", "process_local", "retain_normalized"):
        confirm(use)
    directory_grant = confirm("retain_catalog")
    display = confirm("display")
    require(confirm("display").pk == display.pk, "duplicate_use_confirmation")
    require(product.usegrant_set.count() == 5, "duplicate_grant_fact")
    city = City.objects.get(pk=setup("city", *span))
    require(setup("city", *span) == city.pk, "directory_replay")
    reject_import("use_denied", path=missing, date_from=first - DAY)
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
        not Batch.objects.filter(product=product).exists()
        and not CityObservation.objects.filter(product=product).exists()
        and not audits.exists(),
        "audit_failure_did_not_rollback",
    )
    evidence["phase"] = "ingest_daily"
    batch_id, outcome = run_import()
    require(outcome == "imported", "batch_create")
    batch = Batch.objects.get(pk=int(batch_id))
    action = audits.get()
    require(
        action.actor_id == operator.pk
        and action.reason_code == "authorized_daily_source_file"
        and action.target == str(batch.pk)
        and (action.before_state, action.after_state) == ("absent", "imported")
        and batch.fetched_at <= action.created_at <= clock()
        and action.parameter == ""
        and action.outcome == "applied",
        "batch_audit",
    )
    evidence["phase"] = "replay_daily"
    require(run_import() == [batch_id, "replayed"], "batch_replay")
    control_path = sample_path.with_name("shenzhen-d-negative.json")
    with control_path.open("xb") as output:
        os.fchmod(output.fileno(), 0o600)
        other = json.loads(contents)
        other["rows"][0]["city_source_code"] = "440305000000"
        output.write(json.dumps(other).encode())
    reject_import("city_scope_mismatch", path=control_path)
    other = json.loads(contents)
    other["rows"][0]["station_code"] = "r08-station-control"
    control_path.write_text(json.dumps(other))
    reject_import("invalid_city_row", path=control_path)
    other = json.loads(contents)
    outside = first - DAY
    other["rows"][0]["local_report_date"] = outside.isoformat()
    other["rows"][0]["source_monitoring_time"] = datetime.combine(outside, time.min).isoformat()
    control_path.write_text(json.dumps(other))
    reject_import("file_outside_declared_dates", path=control_path)
    other = json.loads(contents)
    other["rows"][0]["aqi"] = (other["rows"][0]["aqi"] + 1) % 501
    control_path.write_text(json.dumps(other))
    reject_import("batch_conflict", path=control_path)
    evidence["phase"] = "postgres_reconciliation"
    committed = CityObservation.objects.filter(product=product)
    revisions = CityRevision.objects.filter(key__product=product, is_current=True)
    receipts = Receipt.objects.filter(batch=batch)
    batches = Batch.objects.filter(product=product)
    require(committed.count() == revisions.count() == receipts.count() == len(rows), "pg_counts")
    require(
        batches.count() == 1 and batch.fetched_at == captured and batch.identity is None,
        "pg_capture_lineage",
    )
    require(not receipts.exclude(locator__isnull=True).exists(), "raw_locator_retained")
    require(
        not revisions.exclude(raw_value__isnull=True, raw_unit__isnull=True).exists(),
        "raw_field_retained",
    )
    for revision in revisions.select_related("key"):
        datum = rows[revision.key.local_report_date]
        require(
            revision.value == datum["aqi"]
            and revision.source_description == datum["source_quality_text"]
            and revision.unit == "1"
            and revision.quality == "valid"
            and not revision.candidate
            and revision.provenance.get("source_published_at") is None,
            "pg_daily_projection",
        )
    for key in committed:
        require(
            key.city_id == city.pk
            and key.local_report_date in rows
            and key.observed_at_utc is None
            and key.report_kind == "daily"
            and key.window_definition == "local_daily"
            and key.standard_series == "unknown"
            and key.object_code == CITY
            and not key.disputed,
            "pg_daily_identity",
        )
    evidence["phase"] = "hourly_control"
    control, control_city = add_hourly_control(operator, first)
    common = {
        "product": product.pk,
        "city": city.pk,
        "indicator": "AQI",
        "report_kind": "daily",
        "window_definition": "local_daily",
        "standard_series": "unknown",
    }

    def get(client, day, **kwargs):
        return client.call(
            EXACT + "?" + urlencode(common | {"local_report_date": day.isoformat()} | kwargs)
        )

    evidence["phase"] = "http"
    with web_server() as base:
        anonymous = Client(base)
        require(get(anonymous, first)[0] == 403, "anonymous_visibility")
        web = Client(base)
        web.login(reader.username, password)
        for day, item in rows.items():
            status, body = get(web, day)
            require(status == 200 and body["count"] == 1, "daily_read")
            row = body["results"][0]
            require(
                row["source"] == SOURCE
                and row["product"] == product.pk
                and row["city"] == city.pk
                and row["synthetic"] is False
                and row["local_report_date"] == day.isoformat()
                and row["observed_at"] is None
                and row["standard_series"] == "unknown"
                and row["standard_basis"] == "unknown"
                and row["comparable"] is False
                and row["grade"] is None
                and row["color"] in (None, "")
                and row["source_description"] == item["source_quality_text"]
                and row["source_published_at"] is None
                and Decimal(row["value"]) == item["aqi"]
                and row["unit"] == "1"
                and row["quality"] == "valid"
                and row["attribution"] == product.attribution
                and provider_in(body["attribution"], body["rights_attributions"]),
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
        require(
            get(web, first, city=control_city.pk) == (403, {"code": "use_denied"}),
            "other_source_city_visibility",
        )
        require(
            get(web, first, product=control.pk, city=control_city.pk, scope="synthetic")
            == (400, {"code": "invalid_request"}),
            "hourly_not_a_daily_product",
        )
        control_query = common | {
            "scope": "synthetic",
            "product": control.pk,
            "city": control_city.pk,
            "report_kind": "hourly",
            "window_definition": "hourly_label_unspecified",
            "observed_at": local_midnight(first).isoformat(),
        }
        status, data = web.call(EXACT + "?" + urlencode(control_query))
        require(
            status == 200 and data["count"] == 1 and data["results"][0]["synthetic"],
            "hourly_control_present",
        )
        require(
            web.call(EXACT + "?" + urlencode(control_query | {"product": product.pk}))[0] == 403,
            "synthetic_scope_mismatch",
        )
        evidence["phase"] = "export_and_transfer"
        selection = {
            "product": product.pk,
            "source": SOURCE,
            "cities": [city.pk],
            "indicators": ["AQI"],
            "report_kind": "daily",
            "window_definition": "local_daily",
            "standard_series": {"AQI": "unknown"},
            "start": local_midnight(first).isoformat(),
            "end": local_midnight(last + DAY).isoformat(),
        }
        # Authorization is checked before the frozen parent version can be used.
        group = {"selection": selection, "method": "detail", "input_version": "0" * 64}
        for actor in (reader, operator):
            for mode in ("export", "redistribute"):
                try:
                    with transaction.atomic():
                        require_use(
                            actor.pk,
                            product,
                            mode,
                            Scope("shenzhen", CITY, "AQI", first, first + DAY),
                            REQUIRED,
                        )
                except Denied as exc:
                    require(exc.code == "use_denied", "external_transfer_rights")
                else:
                    require(False, "external_transfer_allowed")
        require(
            web.call("/api/v1/me/exports/", {"kind": "detail", "groups": [group]})
            == (403, {"code": "use_denied"}),
            "export_http_gate",
        )
        require(not ExportTicket.objects.exists(), "export_ticket_issued")
        if catalog_first:
            evidence["phase"] = "catalog_only_withdrawal"
            revoke_grant(operator.pk, directory_grant.pk, "R08 isolated directory-only withdrawal")
            require(revisions.count() == 2, "pre_sweep_observations")
            require(CityIdentifier.objects.filter(city=city, code=CITY).exists(), "pre_sweep_city")
            day_scope = Scope("shenzhen", CITY, "AQI", first, first + DAY)
            with transaction.atomic():
                for operation in ("retain_normalized", "display"):
                    require_use(reader.pk, product, operation, day_scope, REQUIRED)
            for day in (*rows, empty):
                require(get(web, day) == (403, {"code": "use_denied"}), "pre_sweep_catalog_read")
            reject_import("use_denied", path=missing)
            reconcile_product(product.pk)
            require(
                not committed.all().exists()
                and not revisions.exists()
                and not CityIdentifier.objects.filter(city=city).exists()
                and not City.objects.filter(pk=city.pk).exists()
                and audits.get().pk == action.pk,
                "catalog_only_disposition",
            )
            require(get(web, first) == (403, {"code": "use_denied"}), "post_sweep_catalog_read")
            evidence.update(
                source=SOURCE,
                verified_rows=len(rows),
                catalog_only_withdrawal=True,
                aqi_retention_and_display_permitted=True,
                authorized_exact_before=200,
                still_stored_before_sweep=len(rows),
                exact_before_and_after_sweep=403,
                reports_and_directory_disposed=True,
                single_metadata_audit_retained=True,
            )
            return
        evidence["phase"] = "display_withdrawal"
        revoke_grant(
            operator.pk, display.pk, "R08 isolated verification of separate display withdrawal"
        )
        reject_setup(
            "confirm-use",
            *span,
            "--use",
            "display",
            "--valid-until",
            validity,
            "--basis",
            display.terms_version,
            code="registration_conflict",
        )
        require(get(web, first) == (403, {"code": "use_denied"}), "display_withdrawal")
        require(revisions.count() == len(rows), "retention_after_display_withdrawal")

    evidence["phase"] = "withdrawal_blocks_replay"
    for op in ("acquire_file", "process_local", "retain_normalized"):
        right = product.usegrant_set.get(operation=op, indicator="AQI", revoked_at__isnull=True)
        revoke_grant(operator.pk, right.pk, "R08 isolated verification of import-use withdrawal")
        reject_import("use_denied", path=missing)
        reject_import("use_denied")
        if op != "retain_normalized":
            confirm(op, basis="r08-shenzhen-reviewed-renewal")
    require(audits.count() == 1, "audit_duplicated")
    imported_counts = {
        "pg_batches": batches.count(),
        "pg_keys": committed.count(),
        "pg_current_revisions": revisions.count(),
        "pg_receipts": receipts.count(),
    }
    evidence["phase"] = "retention_disposition"
    reconcile_product(product.pk)
    require(not batches.exists(), "disposed_batches_remain")
    require(not committed.all().exists(), "disposed_observations_remain")
    require(not revisions.exists(), "disposed_revisions_remain")
    require(not receipts.exists(), "disposed_receipts_remain")
    require(CityIdentifier.objects.filter(city=city, code=CITY).exists(), "directory_not_retained")
    revoke_grant(
        operator.pk, directory_grant.pk, "R08 isolated verification of directory withdrawal"
    )
    reconcile_product(product.pk)
    require(
        not CityIdentifier.objects.filter(source=product.source, code=CITY).exists()
        and not City.objects.filter(pk=city.pk).exists()
        and audits.get().pk == action.pk,
        "directory_disposition_and_minimal_audit",
    )

    evidence.update(
        {
            "source": SOURCE,
            "product": PRODUCT,
            "data_kind": "D",
            "publisher": PUBLISHER,
            "resource_id": RESOURCE,
            "access_classification": "无条件开放",
            "acquired_at_utc": captured.isoformat(),
            "source_time_zone": ZONE.key,
            "acquisition_http": 200,
            "cnemc_mode": os.environ["CNEMC_MODE"],
            "days": [day.isoformat() for day in sorted(rows)],
            "verified_rows": len(rows),
            **imported_counts,
            "checks": {
                "management_command": "import_shenzhen_daily",
                "registration_command": "register_shenzhen_daily",
                "registration_requires_explicit_use_confirmation": True,
                "registration_replay_returns_original_grant": True,
                "withdrawn_confirmation_cannot_reopen_grant": True,
                "audit_transaction_rollback": True,
                "single_audit_for_successful_batch": True,
                "withdrawn_observations_and_directory_disposed": True,
                "metadata_audit_remains_after_disposition": True,
                "same_batch_replay": True,
                "different_content_same_capture_denied": True,
                "district_file_denied": True,
                "station_file_denied": True,
                "outside_declared_dates_denied": True,
                "unauthorized_range_denied_before_file_open": True,
                "revoked_use_denied_before_file_open": True,
                "withdrawn_acquire_file_blocks_replay": True,
                "withdrawn_process_local_blocks_replay": True,
                "withdrawn_retain_normalized_blocks_replay": True,
                "reader_cannot_import": True,
                "anonymous_http": 403,
                "authenticated_exact_http": 200,
                "source_dates_and_values_match": True,
                "source_attribution": True,
                "unknown_standard_and_no_inferred_grade": True,
                "missing_report_http": 200,
                "missing_report_count": 0,
                "hourly_control_and_daily_scope": True,
                "other_source_city_http": 403,
                "detail_export_http": 403,
                "redistribution_denied": True,
                "raw_fields_absent_from_postgres": True,
                "withdrawn_display_http": 403,
                "normalized_retention_remains": True,
            },
        }
    )


def provider_in(attribution, rights):
    return (
        all(text in attribution for text in (PROVIDER, PUBLISHER, CATALOGUE, TERMS))
        and attribution in rights
    )


def sandbox(catalog_first):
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
            verify(sample_path, evidence, catalog_first=catalog_first)
        except Denied as exc:
            raise IsolationError(exc.code) from None
        evidence.pop("phase", None)
        evidence["status"] = "PASS"
    except Exception as exc:
        # Requirement labels are safe. Omit exception payloads, queries and source content.
        evidence["error"] = str(exc) if isinstance(exc, IsolationError) else type(exc).__name__
    (root / "V01" / "shenzhen-d.json").write_text(json.dumps(evidence, indent=2) + "\n")
    return int(evidence["status"] != "PASS")


def host(input_path, catalog_first):
    contents = read_private_sample(input_path)
    load_sample(contents)
    run = f"s07-b-{secrets.token_hex(6)}"
    root = make_root(run)
    env = environment(run, root)
    evidence = {
        "run": run,
        "scope": "R08 Shenzhen D authorized local AQI verification",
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
            if catalog_first:
                args.append("--catalog-first")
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
    cli.add_argument(
        "--catalog-first", action="store_true", help="Test isolated directory withdrawal"
    )
    options = cli.parse_args()
    if str(options.sample) == "_sandbox":
        raise SystemExit(sandbox(options.catalog_first))
    try:
        raise SystemExit(host(options.sample, options.catalog_first))
    except (OSError, ValueError, KeyError, TypeError, IsolationError) as exc:
        # JSON parsing and coercion errors may embed excerpts of the private sample.
        cli.exit(1, f"R08 Shenzhen D failed ({type(exc).__name__})\n")
