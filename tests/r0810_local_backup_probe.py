"""Run with .venv/bin/python; creates only guarded, disposable PostgreSQL containers."""

import argparse
import json
import os
import secrets
import shutil
import stat
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "backend")]

import psycopg  # noqa: E402
from r0810_local_backup import (  # noqa: E402
    ARCHIVED_MODELS,
    F_FORMAT,
    FORMAT,
    RETIRED_BACKUP,
    BackupDenied,
    backup,
    copy_out,
    rehearsal,
    restore_into,
)
from s06_guard import IsolationError, check_database, owned_root  # noqa: E402
from verify_s06 import cluster, environment, make_root  # noqa: E402


def seed(*, historical=None):
    from django.apps import apps
    from django.contrib.auth.hashers import make_password
    from django.contrib.sessions.backends.db import SessionStore

    model = (historical or apps).get_model
    Job, Run, RunItem, WorkWindow = (
        model("collection", name) for name in ("Job", "Run", "RunItem", "WorkWindow")
    )
    Batch, City, CityObservation, CityRevision, QualityIssue, Receipt = (
        model("observations", name)
        for name in ("Batch", "City", "CityObservation", "CityRevision", "QualityIssue", "Receipt")
    )
    at = datetime(2026, 12, 4, 10, tzinfo=UTC)
    if historical:
        user = model("auth", "User").objects.create(
            username="archived-probe-witness", password=make_password(None)
        )
        source = model("observations", "Source").objects.create(
            namespace="cnemc.fixture", publisher="Authored F upgrades"
        )
        product = model("observations", "Product").objects.create(
            source=source,
            family="F",
            shape="L",
            level="city",
            code="city-list-hour",
            synthetic=True,
        )
        job = Job.objects.create(product=product, executor=user, profile="cnemc-hour-v1")
        source_fields = {}
    else:
        from backup_fixture import seed as register_fixture

        product, job_id, _ = register_fixture(at, at + timedelta(hours=1))
        job = Job.objects.get(pk=job_id)
        source_fields = {"source_reference": product.source_reference}
    city = City.objects.create(source=product.source, geography="110000", name="Authored F City")
    batch = Batch.objects.create(product=product, profile=job.profile, **source_fields)
    window = WorkWindow.objects.create(
        product=product,
        scope_key="nation",
        profile=job.profile,
        selection=job.selection,
        target_start=at,
        target_end=at + timedelta(hours=1),
    )
    run = Run.objects.create(
        window=window,
        job=job,
        actor=job.executor,
        executor=job.executor,
        reason="manual",
        status="finished",
        endpoint="A01",
        request_state="responded",
        reserved_at=at,
        fetched_at=at,
        finished_at=at,
        batch=batch,
        **source_fields,
    )
    item = RunItem.objects.create(
        run=run,
        window=window,
        item_key="110000/AQI",
        object_code="110000",
        indicator="AQI",
        generation=1,
        owner=uuid4(),
        observed_at=at,
        accepted=True,
        status="accepted",
    )
    key = CityObservation.objects.create(
        product=product,
        city=city,
        indicator="AQI",
        object_code=item.object_code,
        report_kind="hourly",
        window_definition="hourly_label_unspecified",
        standard_series="2012",
        observed_at_utc=at,
        source_local_date=at.date(),
    )
    rev = CityRevision.objects.create(
        key=key,
        revision_no=1,
        is_current=True,
        value=42,
        unit="1",
        quality="valid",
        kind="initial",
        actor=job.executor,
    )
    receipt = Receipt.objects.create(
        batch=batch,
        city_revision=rev,
        collection_item=item,
        ordinal=1,
        rule_version=1,
        outcome="first",
    )
    QualityIssue.objects.create(
        product=product,
        city_key=key,
        batch=batch,
        run=run,
        run_item=item,
        receipt=receipt,
        code="authored_probe_issue",
    )
    session = SessionStore()
    session["probe"] = True
    session.create()
    return product, rev, session.session_key


def rejected(function, typ, reason=None):
    try:
        function()
    except typ as exc:
        if reason is not None:
            assert str(exc) == reason
    else:
        raise AssertionError("operation should have been rejected")


PROBE_PASSWORD = "authored-F-password-0810!"
FAVORITES = "/api/v1/me/favorites/"


def login(username):
    from django.test import Client

    web = Client(enforce_csrf_checks=True)
    token = web.get("/api/v1/auth/csrf/").json()["csrf_token"]
    response = web.post(
        "/api/v1/auth/login/",
        {"username": username, "password": PROBE_PASSWORD},
        content_type="application/json",
        headers={"X-CSRFToken": token},
    )
    assert response.status_code == 200
    assert web.get("/api/v1/me/").status_code == 200
    return web


def assert_private_resources(witness):
    from django.test import Client

    old = Client()
    old.cookies["sessionid"] = witness["session"]
    assert old.get("/api/v1/me/").status_code == 403
    args = {} if "daily" in witness or witness.get("formal") else {"scope": "synthetic"}
    assert Client().get(FAVORITES, args).status_code == 403
    if daily := witness.get("daily"):
        route = "/api/v1/observations/current/"
        assert Client().get(route, daily).status_code == 403
        for username, _ in witness["owners"]:
            web = login(username)
            result = web.get(route, daily)
            assert result.status_code == 200 and result.json()["count"] == 1
            assert web.cookies["sessionid"].value != witness["session"]
        return
    for own, peer in (witness["owners"], witness["owners"][::-1]):
        web = login(own[0])
        assert web.cookies["sessionid"].value != witness["session"]
        listing = web.get(FAVORITES, args)
        assert listing.status_code == 200
        assert [x["id"] for x in listing.json()["results"]] == [own[1]]
        assert web.get(f"{FAVORITES}{own[1]}/", args).status_code == 200
        assert web.get(f"{FAVORITES}{peer[1]}/", args).status_code == 404


def historical_snapshot():
    from django.core.serializers.json import DjangoJSONEncoder
    from observations.models import (
        Batch,
        CityObservation,
        CityRevision,
        ImportAttempt,
        QualityIssue,
        Receipt,
        SourceReference,
        StagedInput,
        StationObservation,
        StationRevision,
    )

    return json.loads(
        json.dumps(
            {
                "batch": list(
                    Batch.objects.order_by("pk").values_list(
                        "pk",
                        "profile",
                        "identity",
                        "fetched_at",
                        "source_reference_id",
                        "product_id",
                        "product__source_reference_id",
                        "source_reference__credit",
                        "source_reference__use_basis",
                        "source_reference__version",
                    )
                ),
                "receipt": list(Receipt.objects.order_by("pk").values()),
                "reference": list(SourceReference.objects.order_by("pk").values()),
                "city_key": list(CityObservation.objects.order_by("pk").values()),
                "city": list(CityRevision.objects.order_by("pk").values()),
                "station_key": list(StationObservation.objects.order_by("pk").values()),
                "station": list(StationRevision.objects.order_by("pk").values()),
                "quality": list(QualityIssue.objects.order_by("pk").values()),
                "stage": list(StagedInput.objects.order_by("pk").values()),
                "import": list(ImportAttempt.objects.order_by("pk").values()),
            },
            cls=DjangoJSONEncoder,
        )
    )


def historical_probe(root, sample, family):
    import django

    django.setup()
    from unittest.mock import patch

    from accounts.models import Favorite
    from django.contrib.auth.models import Permission, User
    from django.core.management import call_command
    from observations import history
    from observations import import_uci as uci
    from observations import shenzhen_daily as daily
    from observations.models import Batch, Product, Receipt, Source, StagedInput
    from observations.uci_catalog import register_uci

    call_command("migrate", verbosity=0, interactive=False)
    owners = [User.objects.create_user(name, password=PROBE_PASSWORD) for name in ("alice", "bob")]
    operator = owners[0]
    for app, permission in (("accounts", "manage_catalog"), ("observations", "import_history")):
        operator.user_permissions.add(
            Permission.objects.get(content_type__app_label=app, codename=permission)
        )
    path = root / "V01" / "historical.zip"

    def blocked(reason):
        rejected(lambda: backup(path, export=should_not_execute), BackupDenied, reason)
        assert not path.exists()

    if family == "H":
        product = register_uci(operator.pk)
        with sample.open("rb") as source:
            stage = history.stage_uci(operator.pk, source)
        blocked("unreviewed_import_stage")
        with patch.object(history, "publish", side_effect=lambda run: (run.pk, "pending")):
            attempt_id, _ = history.submit(
                operator.pk,
                {
                    "stage_id": str(stage),
                    "profile": uci.PROFILE,
                    "reason": "historical_verification",
                },
            )
        assert history.consume(attempt_id) == "succeeded"
        assert StagedInput.objects.get(pk=stage).state == "cleared"
        assert not (root / "stage" / str(stage)).exists()
        batch = Batch.objects.get(product=product)
        assert batch.identity == uci.SHA256
        assert batch.receipts.count() == 1152
        favorite_kind = {
            "kind": "station",
            "station_id": batch.receipts.first().station_revision.key.site_epoch.station_id,
        }
    else:
        _, rows = daily.load_sample(daily.read_private_sample(sample))
        batch, created = daily.import_file(
            operator.pk, sample, date_from=min(rows), date_until=max(rows) + daily.DAY
        )
        assert created and batch.receipts.count() == len(rows)
        product = batch.product
    witness = {"formal": True, "owners": []}
    if family == "D":
        first = batch.receipts.first().city_revision.key
        witness["daily"] = {
            "product": product.pk,
            "city": first.city_id,
            "indicator": first.indicator,
            "report_kind": first.report_kind,
            "window_definition": first.window_definition,
            "standard_series": first.standard_series,
            "local_report_date": first.local_report_date.isoformat(),
        }
    for owner in owners:
        favorite_id = None
        if family == "H":
            favorite_id = Favorite.objects.create(
                owner=owner, preferred_product=product, synthetic_scope=False, **favorite_kind
            ).pk
        witness["owners"].append([owner.username, favorite_id])
    witness["session"] = login(operator.username).cookies["sessionid"].value
    assert_private_resources(witness | {"session": "invalid-before-restore"})

    rc = batch.receipts.order_by("pk").first()
    Receipt.objects.filter(pk=rc.pk).update(locator="unreviewed-original-locator")
    blocked("unreviewed_receipt")
    Receipt.objects.filter(pk=rc.pk).update(locator=None)
    cnemc = Source.objects.create(namespace="cnemc", publisher="F restricted source witness")
    historical = Product.objects.create(
        source=cnemc, family="C", shape="C", level="city", code="city-live-hour"
    )
    Batch.objects.create(product=historical, profile="restricted-beijing-fixture")
    blocked("uncopyable_source")
    Batch.objects.filter(product=historical).delete()
    historical.delete()
    cnemc.delete()

    witness["historical"] = historical_snapshot()
    archive = backup(path)
    with ZipFile(path) as bundle:
        manifest = json.loads(bundle.read("manifest.json"))
        assert manifest["format"] == FORMAT
        assert sorted(row[2] for row in manifest["scope"]) == [family]
        assert "django_session.copy" not in bundle.namelist()
    target_id = "s06-" + secrets.token_hex(6)
    target = make_root(target_id)
    try:
        env = environment(target_id, target, secrets.token_hex(32))
        with cluster(env, {"rejected": []}), path.open("rb") as source:
            counts = restore_into(env, source, archive["sha256"])
            assert counts["auth_user"] == 2 and counts["django_session"] == 0
            assert counts["observations_receipt"] == batch.receipts.count()
            subprocess.run(
                [sys.executable, __file__, "--restored-resource-probe"],
                env=env,
                input=json.dumps(witness),
                text=True,
                timeout=60,
                check=True,
            )
    finally:
        shutil.rmtree(owned_root(target_id))
    return {
        "family": family,
        "counts": counts,
        "verified": [
            "source_batch_and_receipts",
            "normalized_keys_revisions_and_quality",
            "completed_uci_import_ledger" if family == "H" else "authenticated_daily_exact_read",
            "new_login_and_ownership" if family == "H" else "new_login_and_session_exclusion",
            "original_locator_rejected",
            "mixed_restricted_beijing_rejected",
        ],
    }


def restore_probe(path, sha256, expect, witness):
    run_id = "s06-" + secrets.token_hex(6)
    root = make_root(run_id)
    try:
        env = environment(run_id, root, secrets.token_hex(32))
        with cluster(env, {"rejected": []}), path.open("rb") as archive:
            assert restore_into(env, archive, sha256) == expect
            archive.seek(0)
            rejected(
                lambda: restore_into(env, archive, sha256),
                IsolationError,
                "database_not_empty",
            )
            with psycopg.connect(
                host=env["POSTGRES_HOST"],
                dbname=env["POSTGRES_DB"],
                user=env["POSTGRES_USER"],
                password=env["POSTGRES_PASSWORD"],
            ) as db:
                assert (
                    db.execute("""SELECT rv.value, count(*) FROM observations_cityrevision rv
                     JOIN observations_receipt rc ON rc.city_revision_id=rv.id
                     JOIN observations_batch b ON b.id=rc.batch_id
                     JOIN collection_run r ON r.batch_id=b.id AND r.source_reference_id=b.source_reference_id
                     JOIN collection_runitem i ON i.id=rc.collection_item_id AND i.run_id=r.id AND i.window_id=r.window_id
                     JOIN observations_qualityissue q ON q.receipt_id=rc.id AND q.run_item_id=i.id
                     JOIN auth_user u ON u.id=rv.actor_id AND u.id=r.actor_id GROUP BY rv.value""").fetchall()
                    == [(42, 1)]
                )
            subprocess.run(
                [sys.executable, __file__, "--restored-resource-probe"],
                env=env,
                input=json.dumps(witness),
                text=True,
                timeout=60,
                check=True,
            )
    finally:
        shutil.rmtree(owned_root(run_id))


def should_not_execute(*_args, **_kwargs):
    raise AssertionError("export was invoked before admission")


def run_probe(root):
    import django

    django.setup()
    from accounts.models import Favorite
    from django.contrib.auth.models import Permission, User
    from django.core.management import call_command
    from django.db import connection
    from observations.models import (
        Batch,
        Product,
        Source,
        SourceReference,
    )
    from observations.national_source import publication_material

    call_command("migrate", verbosity=0, interactive=False)
    assert not Permission.objects.filter(
        content_type__app_label="accounts",
        content_type__model="accountstate",
        codename__in=("manage_backups", "restore_backup"),
    ).exists()
    product, revision, _ = seed()
    owners = list(User.objects.order_by("pk"))
    assert len(owners) == 2
    witness = {"owners": []}
    for owner in owners:
        owner.set_password(PROBE_PASSWORD)
        owner.save(update_fields=["password"])
        favorite = Favorite.objects.create(
            owner=owner,
            kind="city",
            city_id=revision.key.city_id,
            preferred_product=product,
            synthetic_scope=True,
        )
        witness["owners"].append([owner.username, favorite.pk])
    witness["session"] = login(owners[0].username).cookies["sessionid"].value
    path = root / "V01" / "private.zip"
    passed = []

    def blocked(reason):
        rejected(lambda: backup(path, export=should_not_execute), BackupDenied, reason)
        assert not list(path.parent.iterdir())
        passed.append(reason)

    Batch.objects.create(product=product, profile="no-source")
    blocked("unreviewed_batch")
    Batch.objects.filter(profile="no-source").delete()
    type(revision).objects.filter(pk=revision.pk).update(raw_value="42")
    blocked("unreviewed_original")
    type(revision).objects.filter(pk=revision.pk).update(raw_value=None)
    with connection.cursor() as cur:
        cur.execute("CREATE TABLE private_unknown (id int)")
    blocked("unreviewed_table_or_column")
    with connection.cursor() as cur:
        cur.execute("DROP TABLE private_unknown")
        cur.execute("CREATE FUNCTION probe_unknown() RETURNS integer LANGUAGE sql AS 'SELECT 1'")
    blocked("unreviewed_database_function")
    with connection.cursor() as cur:
        cur.execute("DROP FUNCTION probe_unknown()")
        cur.execute("""CREATE TRIGGER probe_unknown BEFORE UPDATE ON collection_runitem
            FOR EACH ROW EXECUTE FUNCTION s03_preserve_acceptance()""")
    blocked("unreviewed_database_trigger")
    with connection.cursor() as cur:
        cur.execute("DROP TRIGGER probe_unknown ON collection_runitem")
        cur.execute("ALTER TABLE collection_runitem DISABLE TRIGGER s09_item_time_dimension")
    blocked("unreviewed_database_trigger")
    passed[-1] = "disabled_daily_time_trigger_rejected"
    with connection.cursor() as cur:
        cur.execute("ALTER TABLE collection_runitem ENABLE TRIGGER s09_item_time_dimension")
    from django.apps import apps
    from django.db import DatabaseError, transaction

    for namespace, model in [
        *(("observations", name) for name in ARCHIVED_MODELS),
        ("samples", "FixtureGrant"),
    ]:
        try:
            apps.get_model(namespace, model)
        except LookupError:
            pass
        else:
            raise AssertionError("retired model is still registered")
        historical_table = f"{namespace}_{model.lower()}"
        try:
            with transaction.atomic(), connection.cursor() as cur:
                cur.execute(f'DELETE FROM "{historical_table}" WHERE false')
        except DatabaseError as exc:
            assert exc.__cause__.sqlstate == "55000"
        else:
            raise AssertionError("historical archive accepts mutations")
    passed.append("seven_archives_database_read_only")
    assert not Permission.objects.filter(
        codename="manage_grants", content_type__app_label="observations"
    ).exists()
    cn = Source.objects.create(
        namespace="cnemc", publisher="Synthetic metadata for restricted case"
    )
    p = Product.objects.create(
        source=cn, code="city-live-hour", family="C", shape="C", level="city"
    )
    Batch.objects.create(product=p, profile="restricted-beijing-fact-pattern")
    blocked("uncopyable_source")
    Batch.objects.filter(product=p).delete()
    p.delete()

    sample = SourceReference.objects.create(source=cn, **publication_material()["cnemc"][0])
    p = Product.objects.create(
        source=cn,
        source_reference=sample,
        code="city-list-hour",
        family="L",
        shape="L",
        level="city",
    )
    Batch.objects.create(product=p, profile="temporary-a01", source_reference=sample)
    blocked("uncopyable_source")
    passed[-2:] = ["mixed_with_restricted_history", "mixed_with_temporary_national_sample"]
    Batch.objects.filter(product=p).delete()
    p.delete()
    sample.delete()
    current = next(
        material
        for material in publication_material()["cnemc"]
        if material["version"] == "local-thesis-facts-v1"
    )
    reference = SourceReference.objects.create(source=cn, **current)
    p = Product.objects.create(
        source=cn,
        source_reference=reference,
        code="city-list-hour",
        family="L",
        shape="L",
        level="city",
        contract_version="cnemc.hour.v1",
        source_timezone="Asia/Shanghai",
    )
    Batch.objects.create(product=p, profile="cnemc-hour-v1", source_reference=reference)
    blocked("uncopyable_source")
    passed[-1] = "mixed_with_current_cnemc_rejected"
    Batch.objects.filter(product=p).delete()
    p.delete()
    reference.delete()
    cn.delete()

    def fail(cur, table, columns, output):
        copy_out(cur, table, columns, output)
        raise OSError("authored interrupted export")

    rejected(lambda: backup(path, export=fail), OSError)
    assert not list(path.parent.iterdir())
    passed.append("dump_failure_cleanup")

    def concurrently_restricted(cur, table, columns, output):
        if table == "observations_batch":
            with psycopg.connect(**connection.get_connection_params()) as db:
                db.execute(
                    "INSERT INTO observations_batch (product_id, profile, fetched_at, redacted) VALUES (%s, 'later-unreviewed', now(), false)",
                    [product.pk],
                )
        return copy_out(cur, table, columns, output)

    other = path.with_name("other.zip")
    created = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "r0810_local_backup.py"), "backup", str(other)],
        check=True,
        capture_output=True,
        timeout=60,
    )
    other_receipt = json.loads(created.stdout)
    assert other_receipt["sha256"] and not other_receipt["sessions_included"]
    assert other_receipt["bytes"] == other.stat().st_size
    # Change an admitted row so the substituted bundle is distinct even when ZIP
    # timestamps and all deterministic COPY entries match.
    owners[1].first_name = "Different F capture"
    owners[1].save(update_fields=["first_name"])
    receipt = backup(path, export=concurrently_restricted)
    size, sha256 = receipt["bytes"], receipt["sha256"]
    assert size == path.stat().st_size and stat.S_IMODE(path.stat().st_mode) == 0o600
    assert Batch.objects.count() == 2
    rejected(
        lambda: backup(path, export=should_not_execute), BackupDenied, "archive_already_exists"
    )
    assert size == path.stat().st_size
    with ZipFile(path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["format"] == F_FORMAT
        assert manifest["scope"][0][3] == 1
        assert "django_session.copy" not in archive.namelist()
        assert all(not name.endswith(".sql") for name in archive.namelist())
    expect = dict(
        auth_user=2,
        django_session=0,
        observations_product=1,
        observations_batch=1,
        observations_cityrevision=1,
        observations_stationrevision=0,
        observations_receipt=1,
        collection_job=1,
        collection_workwindow=1,
        collection_run=1,
        collection_runitem=1,
        observations_qualityissue=1,
    )
    restore_probe(path, sha256, expect, witness)
    restored = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "r0810_local_backup.py"),
            "rehearse-restore",
            str(path),
            "--sha256",
            sha256,
        ],
        capture_output=True,
        check=True,
        timeout=100,
    )
    assert json.loads(restored.stdout) == {"restored_counts": expect, "target_discarded": True}
    passed.extend(
        [
            "snapshot_excludes_concurrent_unreviewed_batch",
            "nonempty_restore_refused",
            "frozen_lineage",
            "sessions_excluded",
            "restored_new_login_and_private_ownership",
        ]
    )
    unsafe = path.with_name("unsafe.dump")
    unsafe.symlink_to(path)
    rejected(lambda: rehearsal(unsafe, sha256), OSError)
    unsafe.unlink()
    path.chmod(0o644)
    rejected(lambda: rehearsal(path, sha256), BackupDenied, "private_backup_bundle_required")
    rejected(lambda: rehearsal(other, sha256), BackupDenied, "archive_digest_mismatch")
    corrupt = path.with_name("corrupt.dump")
    fd = os.open(corrupt, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(path.read_bytes()[:-1])
    rejected(lambda: rehearsal(corrupt, sha256), BackupDenied, "archive_digest_mismatch")
    passed.extend(
        [
            "existing_archive_refused",
            "symlink_refused",
            "nonprivate_archive_refused",
            "corrupt_archive_fails",
            "substituted_archive_fails",
        ]
    )
    return {"counts": expect, "archive_bytes": size, "verified": passed}


PRE_RETIREMENT = ("observations", "0024_station_identity_source")
ORIGINAL = (
    ("observations", "0019_product_schedule_permission"),
    ("collection", "0010_schedule_plans"),
    ("accounts", "0007_alter_accountstate_options"),
    ("samples", "0002_local_grants"),
)
INVENTORY_HEADS = (
    ("observations", "0010_online_endpoint_grants"),
    ("collection", "0008_skipped_schedule_range"),
    ("samples", "0002_local_grants"),
    ("sessions", "0001_initial"),
)
AUTHORED_HOUR = datetime(2026, 11, 22, 9, tzinfo=UTC)
AUTHORED_FETCH = datetime(2026, 11, 22, 9, 30, 19, 647191, UTC)


def seed_inventory(old):
    from django.contrib.auth.hashers import make_password
    from psycopg.types.range import Range

    def create(app, model_name, **fields):
        return old.get_model(app, model_name).objects.create(**fields)

    actor = create(
        "auth",
        "User",
        username="F-inventory-operator",
        password=make_password(PROBE_PASSWORD),
        is_superuser=True,
    )
    reader = create(
        "auth", "User", username="F-inventory-reader", password=make_password(PROBE_PASSWORD)
    )
    hour, fetched = AUTHORED_HOUR, AUTHORED_FETCH
    source = create(
        "observations", "Source", namespace="cnemc", publisher="Authored F inventory shape"
    )
    product = create(
        "observations",
        "Product",
        source=source,
        family="C",
        shape="C",
        level="city",
        code="city-live-hour",
        contract_version="cnemc.hour.v1",
        source_timezone="Asia/Shanghai",
    )
    city = create("observations", "City", source=source, name="Authored F city", geography="110000")
    create(
        "observations",
        "CityIdentifier",
        source=source,
        city=city,
        code="110000",
        active_period=Range(hour - timedelta(days=1), None),
        evidence="Authored F inventory identity",
    )
    grant = create(
        "observations",
        "UseGrant",
        product=product,
        operation="acquire_online",
        audience="platform",
        geography="110000",
        object_code="110000",
        endpoints=["A03"],
        fields=["*"],
        terms="Authored F legacy terms",
        terms_version="F",
        confirmed_by=actor,
        data_from=hour.date(),
        data_until=hour.date() + timedelta(days=1),
        validation_disabled=True,
        max_total_requests=1,
    )
    batch = create(
        "observations", "Batch", product=product, profile="cnemc-hour-v1", fetched_at=fetched
    )
    job = create(
        "collection",
        "Job",
        product=product,
        city=city,
        executor=actor,
        profile=batch.profile,
        validation_grant=grant,
        enabled=False,
    )
    window = create(
        "collection",
        "WorkWindow",
        product=product,
        profile=batch.profile,
        scope_key=f"city:{city.pk}",
        target_start=hour,
        target_end=hour + timedelta(hours=1),
        closed_at=fetched,
        result="complete",
    )
    owner = uuid4()
    run = create(
        "collection",
        "Run",
        pk="4592102d-dcf2-4fe0-b8a6-1399c154c2d9",
        job=job,
        window=window,
        actor=actor,
        executor=actor,
        endpoint="A03",
        validation_grant=grant,
        request_state="responded",
        reserved_at=fetched,
        fetched_at=fetched,
        finished_at=fetched,
        status="finished",
        result="complete",
        reason="manual",
        manifest_count=7,
        batch=batch,
        owner=owner,
        generation=1,
    )
    indicators = (
        ("AQI", "1"),
        ("PM2.5", "µg/m³"),
        ("PM10", "µg/m³"),
        ("SO2", "µg/m³"),
        ("NO2", "µg/m³"),
        ("CO", "mg/m³"),
        ("O3", "µg/m³"),
    )
    for ordinal, (indicator, unit) in enumerate(indicators, 1):
        key = create(
            "observations",
            "CityObservation",
            product=product,
            city=city,
            indicator=indicator,
            report_kind="hourly",
            window_definition="hourly_label_unspecified",
            standard_series="not_applicable",
            object_code="110000",
            observed_at_utc=hour,
            source_local_date=hour.date(),
            watermark=ordinal,
            trusted_scheme="F-inventory",
        )
        revision = create(
            "observations",
            "CityRevision",
            key=key,
            revision_no=1,
            is_current=True,
            value=ordinal + 10,
            unit=unit,
            quality="valid",
            kind="initial",
            actor=actor,
            source_token=ordinal,
            source_description="Authored F private witness",
        )
        item = create(
            "collection",
            "RunItem",
            run=run,
            window=window,
            item_key=f"110000/{indicator}",
            object_code="110000",
            indicator=indicator,
            generation=1,
            owner=owner,
            observed_at=hour,
            accepted=True,
            status="accepted",
        )
        create(
            "observations",
            "Receipt",
            batch=batch,
            city_revision=revision,
            collection_item=item,
            ordinal=ordinal,
            rule_version=1,
            outcome="first",
            source_token=ordinal,
        )
    create(
        "observations",
        "QualityIssue",
        product=product,
        city_key=key,
        batch=batch,
        code="F_inventory_issue",
    )
    pending_job = create(
        "collection",
        "Job",
        product=product,
        city=city,
        executor=actor,
        profile=batch.profile,
        enabled=False,
    )
    pending = create(
        "collection",
        "WorkWindow",
        product=product,
        profile=batch.profile,
        scope_key=f"city:{city.pk}",
        target_start=window.target_end,
        target_end=window.target_end + timedelta(hours=1),
    )
    create(
        "collection",
        "Run",
        job=pending_job,
        window=pending,
        actor=actor,
        executor=actor,
        endpoint="A03",
        dispatch_due=pending.target_start,
        status="pending",
        reason="manual",
    )
    return actor, reader, product, city


def inventory_upgrade_probe():
    from accounts.models import Favorite
    from django.core.management import call_command
    from django.db import IntegrityError, connection, transaction
    from django.db.migrations.executor import MigrationExecutor
    from django.db.migrations.loader import MigrationLoader
    from django.test import Client
    from observations.queries import read_current

    executor = MigrationExecutor(connection)
    executor.loader = MigrationLoader(connection, replace_migrations=False)
    old = executor.migrate(INVENTORY_HEADS).apps
    actor, reader, product, city = seed_inventory(old)
    tables = [
        old.get_model(app, name)._meta
        for app, names in (
            (
                "observations",
                (
                    "Source",
                    "Product",
                    "City",
                    "CityIdentifier",
                    "UseGrant",
                    "Batch",
                    "CityObservation",
                    "CityRevision",
                    "Receipt",
                    "QualityIssue",
                ),
            ),
            ("collection", ("Job", "WorkWindow", "Run", "RunItem")),
            ("auth", ("User",)),
        )
        for name in names
    ]

    def snapshot():
        rows = {}
        with connection.cursor() as cur:
            for meta in tables:
                columns = ",".join(
                    connection.ops.quote_name(f.column) for f in meta.local_concrete_fields
                )
                cur.execute(
                    f"SELECT {columns} FROM {connection.ops.quote_name(meta.db_table)} ORDER BY 1"
                )
                rows[meta.db_table] = cur.fetchall()
            cur.execute(
                """SELECT conrelid::regclass::text, confrelid::regclass::text, pg_get_constraintdef(oid)
                FROM pg_constraint WHERE contype IN ('p','f') AND connamespace='public'::regnamespace
                AND conrelid::regclass::text = ANY(%s) ORDER BY 1,2,3""",
                [list(rows)],
            )
            constraints = set(cur.fetchall())
            cur.execute(
                """SELECT tgrelid::regclass::text, tgname, tgenabled FROM pg_trigger
                WHERE NOT tgisinternal AND tgrelid::regclass::text = ANY(%s) ORDER BY 1,2""",
                [list(rows)],
            )
            triggers = set(cur.fetchall())
            cur.execute("""SELECT k.id, r.id, c.id, k.watermark, r.source_token, c.source_token
                FROM observations_cityobservation k
                JOIN observations_cityrevision r ON r.key_id=k.id AND r.is_current
                JOIN observations_receipt c ON c.city_revision_id=r.id
                JOIN collection_runitem i ON i.id=c.collection_item_id AND i.accepted
                JOIN collection_run u ON u.id=i.run_id AND u.window_id=i.window_id AND u.batch_id=c.batch_id
                JOIN collection_workwindow w ON w.id=u.window_id AND w.product_id=k.product_id
                JOIN collection_job j ON j.id=u.job_id AND j.product_id=k.product_id AND j.city_id=k.city_id
                JOIN observations_batch b ON b.id=c.batch_id AND b.product_id=k.product_id
                WHERE k.indicator=i.indicator AND k.observed_at_utc=i.observed_at
                ORDER BY k.id""")
            lineage = cur.fetchall()
        return rows, constraints, triggers, lineage

    with connection.cursor() as cur:
        cur.execute(
            "SELECT app, max(name) FROM django_migrations WHERE app IN ('collection','observations','accounts') GROUP BY app ORDER BY app"
        )
        assert cur.fetchall() == [
            ("collection", INVENTORY_HEADS[1][1]),
            ("observations", INVENTORY_HEADS[0][1]),
        ]
    before = snapshot()
    assert all(before[0].values())
    call_command("migrate", verbosity=0, interactive=False)
    after = snapshot()
    assert before[0] == after[0]
    # These are the only old FKs intentionally detached from active accounts,
    # products and ledgers. Every archived ID was compared in the row snapshot.
    detached = {
        (table, definition.split("(", 1)[1].split(")")[0])
        for table, _, definition in before[1] - after[1]
    }
    assert detached == {
        ("observations_usegrant", "confirmed_by_id"),
        ("observations_usegrant", "revoked_by_id"),
        ("observations_usegrant", "product_id"),
        ("collection_job", "validation_grant_id"),
        ("collection_run", "validation_grant_id"),
    }, detached
    assert before[2] <= after[2]
    assert len(after[2] - before[2]) >= 3
    assert before[3] == after[3] and len(after[3]) == 7
    assert all(
        watermark == rev_token == receipt_token
        for _, _, _, watermark, rev_token, receipt_token in after[3]
    )
    assert not MigrationExecutor(connection).migration_plan(
        MigrationLoader(connection).graph.leaf_nodes()
    )
    call_command("migrate", verbosity=0, interactive=False)
    assert snapshot() == after
    try:
        with transaction.atomic(), connection.cursor() as cur:
            cur.execute("UPDATE collection_runitem SET reason = 'must be rejected' WHERE accepted")
    except IntegrityError as exc:
        assert exc.__cause__.sqlstate == "23514"
    else:
        raise AssertionError("accepted items lost their immutability guard")
    exact = "/api/v1/observations/current/"
    selector = dict(
        product=str(product.pk),
        city=str(city.pk),
        indicator="CO",
        report_kind="hourly",
        window_definition="hourly_label_unspecified",
        standard_series="not_applicable",
        observed_at=AUTHORED_HOUR.isoformat(),
    )
    assert Client().get(exact, selector).status_code == 403
    web = login(reader.username)
    result = web.get(exact, selector)
    assert result.status_code == 200 and result.json()["count"] == 1
    assert result.json()["results"][0]["value"] == "16.000000"
    assert result.json()["results"][0]["source_description"] == ""
    assert not read_current(actor.pk, selector, purpose="analyze")["results"]
    Favorite.objects.create(owner_id=actor.pk, kind="city", city_id=city.pk, synthetic_scope=False)
    mine = Favorite.objects.create(
        owner_id=reader.pk, kind="city", city_id=city.pk, synthetic_scope=False
    )
    assert [row["id"] for row in web.get(FAVORITES).json()["results"]] == [mine.pk]
    return {
        "start": "inventory",
        "from": dict(INVENTORY_HEADS),
        "final_leaves": MigrationLoader(connection).graph.leaf_nodes(),
        "preserved_table_counts": {table: len(rows) for table, rows in after[0].items()},
        "preserved_pk_fk": len(before[1]),
        "preserved_triggers": sorted(before[2]),
        "checked_joined_lineage_and_watermarks": len(after[3]),
        "accepted_item_mutation_rejected": True,
        "migrate_rerun_unchanged": True,
        "authenticated_exact_beijing_read_only": True,
        "two_user_private_favorites": True,
    }


def seed_old_permissions(old, actor_id, now):
    from accounts.governance import Denied, subordinate
    from django.contrib.auth.models import User

    model = old.get_model
    state_type, _ = model("contenttypes", "ContentType").objects.get_or_create(
        app_label="accounts", model="accountstate"
    )
    permission = model("auth", "Permission")
    retired, group_retired, manage, valid = [
        permission.objects.get_or_create(
            content_type=state_type, codename=code, defaults={"name": code}
        )[0]
        for code in ("manage_backups", "restore_backup", "manage_accounts", "diagnose_operations")
    ]
    other_type, _ = model("contenttypes", "ContentType").objects.get_or_create(
        app_label="auth", model="group"
    )
    other_code, _ = permission.objects.get_or_create(
        content_type=other_type,
        codename="manage_backups",
        defaults={"name": "F unrelated permission"},
    )
    user = User.objects.get(pk=actor_id)
    user.set_password(PROBE_PASSWORD)
    user.save(update_fields=["password"])
    operator = User.objects.create_user(username="F-legacy-operator")
    operator.user_permissions.add(manage.pk, valid.pk, other_code.pk)
    user.user_permissions.add(retired.pk, other_code.pk)
    group = model("auth", "Group").objects.create(name="F legacy backup grants")
    group.permissions.add(group_retired, valid)
    user.groups.add(group.pk)
    governance = model("accounts", "GovernanceAction").objects.create(
        actor_id=operator.pk,
        action="grant_permission",
        target_kind="account",
        target=str(user.pk),
        parameter="accounts.manage_backups",
        before_state="absent",
        after_state="present",
        before_version=0,
        after_version=1,
        created_at=now,
    )
    # Login against the current request implementation while the old grants exist.
    web = login(user.username)
    rejected(lambda: subordinate(operator, user), Denied, "permission_denied")
    return (
        user,
        operator,
        group.pk,
        governance.pk,
        (retired.pk, group_retired.pk),
        valid.pk,
        other_code.pk,
        web,
    )


def assert_retired_permissions(witness):
    from accounts.governance import Denied, subordinate
    from accounts.models import GovernanceAction
    from django.contrib.auth.models import Group, Permission

    user, operator, group_id, action_id, retired_ids, valid_id, other_id, web = witness
    assert not Permission.objects.filter(pk__in=retired_ids).exists()
    assert set(user.user_permissions.values_list("pk", flat=True)) == {other_id}
    assert set(Group.objects.get(pk=group_id).permissions.values_list("pk", flat=True)) == {
        valid_id
    }
    assert user.groups.filter(pk=group_id).exists()
    assert GovernanceAction.objects.get(pk=action_id).parameter == "accounts.manage_backups"
    assert web.get("/api/v1/me/").status_code == 200
    subordinate(operator, user)
    rejected(lambda: subordinate(user, operator), Denied, "permission_denied")


def upgrade_probe(start, root):
    import django

    django.setup()
    if start == "inventory":
        return inventory_upgrade_probe()
    from django.apps import apps
    from django.contrib.sessions.backends.db import SessionStore
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor
    from django.db.migrations.loader import MigrationLoader

    executor = MigrationExecutor(connection)
    leaves = executor.loader.graph.leaf_nodes()
    if start == "original":
        # Apply the actual legacy migration, not the V4 replacement that skips fixture grants.
        executor.loader = MigrationLoader(connection, replace_migrations=False)
        targets = ORIGINAL
    else:
        targets = (
            PRE_RETIREMENT,
            ("collection", "0012_pin_run_source_reference"),
            ORIGINAL[2],
            ("samples", "0003_retire_fixture_grant"),
        )
    old = executor.migrate(targets).apps
    product, revision, session_key = seed(historical=old)
    segment, authority, subject, intent = (
        old.get_model("observations", name) for name in RETIRED_BACKUP
    )
    at = datetime(2026, 12, 4, 10, tzinfo=UTC)
    permission_witness = seed_old_permissions(old, revision.actor_id, at)
    archived = segment.objects.create(
        product=product,
        actor_id=revision.actor_id,
        fields=["aqi"],
        scope={"probe": True},
        snapshot_at=at,
        snapshot_version=1,
        expires_at=at + timedelta(hours=1),
        state="available",
        manifest={"probe": "history"},
    )
    authority.objects.create(
        product=product, version=1, kind="authored_probe", effective_at=at, rights={}
    )
    subject.objects.create(user_id=revision.actor_id)
    intent.objects.create(
        segment=archived,
        actor_id=revision.actor_id,
        session_id=session_key,
        target=uuid4(),
        expires_at=at + timedelta(hours=1),
    )
    observed_tables = {
        ("observations", name)
        for name in (
            *RETIRED_BACKUP,
            "Batch",
            "CityObservation",
            "CityRevision",
            "Receipt",
            "QualityIssue",
        )
    } | {
        ("auth", "User"),
        ("sessions", "Session"),
        *(("collection", name) for name in ("Job", "WorkWindow", "Run", "RunItem")),
    }

    def snapshot(include_session=True):
        result = {}
        with connection.cursor() as cur:
            for label, name in sorted(observed_tables):
                if label == "sessions" and not include_session:
                    continue
                meta = old.get_model(label, name)._meta
                # The original columns must survive unchanged. Fresh source columns are not backfilled for F.
                columns = ",".join(
                    connection.ops.quote_name(f.column) for f in meta.local_concrete_fields
                )
                table = connection.ops.quote_name(meta.db_table)
                cur.execute(f"SELECT {columns} FROM {table} ORDER BY 1")
                result[meta.db_table] = cur.fetchall()
        assert all(result.values())
        return result

    before = snapshot()
    final = MigrationExecutor(connection)
    migrated = final.migrate(leaves).apps
    after = snapshot()
    assert before == after
    assert_retired_permissions(permission_witness)
    with connection.cursor() as cur:
        cur.execute(
            """SELECT conrelid::regclass::text, confrelid::regclass::text
                 FROM pg_constraint WHERE contype = 'f' AND conrelid IN (
                     'observations_backupsegment'::regclass,
                     'observations_backupauthorityevent'::regclass,
                     'observations_backupsubject'::regclass,
                     'observations_restoreintent'::regclass
                 )"""
        )
        assert cur.fetchall() == [("observations_restoreintent", "observations_backupsegment")]
    for label in RETIRED_BACKUP:
        assert all(
            label not in {model.__name__ for model in registry.get_models()}
            for registry in (apps, migrated)
        )
    SessionStore(session_key=session_key).delete()
    assert not old.get_model("sessions", "Session").objects.filter(session_key=session_key).exists()
    assert snapshot(include_session=False) == {
        k: v for k, v in before.items() if k != "django_session"
    }
    assert not MigrationExecutor(connection).migration_plan(leaves)
    rejected(
        lambda: backup(root / "V01" / "archived.zip", export=should_not_execute),
        BackupDenied,
        "unreviewed_archive_or_original",
    )
    assert not list((root / "V01").iterdir())
    return {
        "start": start,
        "preserved_table_counts": {k: len(v) for k, v in before.items()},
        "historical_segment_foreign_key_preserved": True,
        "preexisting_archived_rows_excluded_from_backup": True,
        "retired_permissions_deleted_with_unrelated_grants_and_session_preserved": True,
        "sessions_deletable_without_mutating_restore_history": True,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--upgrade-from", choices=["original", "pre-retirement", "inventory"])
    inputs.add_argument("--restored-resource-probe", action="store_true", help=argparse.SUPPRESS)
    inputs.add_argument("--uci-archive", type=Path)
    inputs.add_argument("--shenzhen-sample", type=Path)
    args = parser.parse_args()
    if args.restored_resource_probe:
        import django

        check_database(os.environ, expected_marker=os.environ["S06_RUN"], empty=False)
        django.setup()
        witness = json.load(sys.stdin)
        assert_private_resources(witness)
        if "historical" in witness:
            assert historical_snapshot() == witness["historical"]
        return
    run_id = "s06-" + secrets.token_hex(6)
    root = make_root(run_id)
    try:
        env = environment(run_id, root, secrets.token_hex(32))
        with cluster(env, {"rejected": []}):
            check_database(env, expected_marker=run_id, empty=True)
            os.environ.update(env)
            if args.uci_archive:
                result = historical_probe(root, args.uci_archive, "H")
            elif args.shenzhen_sample:
                result = historical_probe(root, args.shenzhen_sample, "D")
            elif args.upgrade_from:
                result = upgrade_probe(args.upgrade_from, root)
            else:
                result = run_probe(root)
            print(json.dumps(result, sort_keys=True))
    finally:
        shutil.rmtree(owned_root(run_id))


if __name__ == "__main__":
    main()
