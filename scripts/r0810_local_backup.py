#!/usr/bin/env python3
"""Private logical backup and offline restore rehearsal for reviewed project data.

Backup uses POSTGRES_HOST (absolute Unix socket directory), POSTGRES_DB,
POSTGRES_USER and POSTGRES_PASSWORD. Use an existing mode-0700 directory and
retain the reported SHA-256 separately for rehearsal. The bundle contains
reviewed F, UCI 501 H and Shenzhen city D projections and application rows,
including users and password hashes. Sessions, raw archives and SQL are excluded.
Use only a trusted local backup and honor the data source's retention terms.
"""

import argparse
import hashlib
import inspect
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

import psycopg
from django.db import DatabaseError, connection, transaction
from django.db.models import F, Q

ROOT = Path(__file__).resolve().parents[1]
SESSION = "django_session"
RETIRED_BACKUP = ("BackupSegment", "BackupAuthorityEvent", "BackupSubject", "RestoreIntent")
ARCHIVED_MODELS = (*RETIRED_BACKUP, "UseGrant", "DispositionJob")
F_FORMAT = "project-f-pg-copy-v1"
FORMAT = "project-pg-copy-v2"
IMPORT_LEDGER = {"observations_stagedinput", "observations_importattempt"}
EXCLUDED = {
    "samples_fixtureobservation",
    "observations_usegrant",
    "observations_dispositionjob",
}
TRIGGERS = (
    {
        (table, "v4_closed_archive", "v4_closed_archive")
        for table in [
            "samples_fixturegrant",
            *("observations_" + m.lower() for m in ARCHIVED_MODELS),
        ]
    }
    | {
        ("collection_job", name, name)
        for name in ("s03_freeze_job", "s06_collection_job_control_version", "s08_freeze_schedule")
    }
    | {
        ("collection_run", name, name)
        for name in (
            "cnemc_run_contract",
            "s06_collection_run_control_version",
            "v4_run_source_origin",
        )
    }
    | {
        ("collection_runitem", "s03_preserve_acceptance", "s03_preserve_acceptance"),
        ("collection_runitem", "s09_item_time_dimension", "s09_item_time_dimension"),
        ("observations_receipt", "s03_receipt_lineage", "s03_receipt_lineage"),
        ("observations_sourcereference", "v4_reference_version", "v4_reference_immutable"),
        ("observations_usegrant", "cnemc_freeze_validation", "cnemc_freeze_validation"),
        ("observations_batch", "v4_batch_source", "v4_check_source_reference"),
        ("observations_product", "v4_product_source", "v4_check_source_reference"),
        ("observations_cityidentifier", "v4_city_identity_origin", "v4_city_identity_origin"),
        (
            "observations_stationidentifier",
            "v4_station_identifier_origin",
            "v4_station_directory_origin",
        ),
        ("observations_siteepoch", "v4_site_epoch_origin", "v4_station_directory_origin"),
    }
)
# Immediate ledger/source triggers read their parents as rows are inserted.
# Other application FKs are checked at the end of the import transaction.
PARENTS_FIRST = (
    "observations_source",
    "observations_sourcereference",
    "observations_product",
    "observations_city",
    "observations_station",
    "observations_batch",
    "collection_job",
    "collection_workwindow",
    "collection_run",
    "collection_runitem",
    "observations_receipt",
)
COUNTS = (
    "auth_user",
    SESSION,
    "observations_product",
    "observations_batch",
    "observations_cityrevision",
    "observations_stationrevision",
    "observations_receipt",
    "collection_job",
    "collection_workwindow",
    "collection_run",
    "collection_runitem",
    "observations_qualityissue",
)


class BackupDenied(RuntimeError):
    pass


def require(condition, reason):
    if not condition:
        raise BackupDenied(reason)


def check_connection(params):
    host = Path(params.get("host", ""))
    require(not any(k.startswith("PG") for k in os.environ), "ambiguous_libpq_environment")
    require(
        host.is_absolute() and host.resolve(strict=True) == host and host.is_dir(),
        "unix_socket_required",
    )
    for key in ("dbname", "user"):
        require(
            re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]{0,62}", params.get(key, "")), "invalid_pg_identity"
        )
    require(re.fullmatch(r"[0-9]{1,5}", str(params.get("port", "5432"))), "invalid_pg_port")


@contextmanager
def private_directory(path):
    parent = path.parent.absolute()
    require(
        parent.resolve(strict=True) == parent and path.name not in ("", ".", ".."),
        "unsafe_archive_path",
    )
    fd = os.open(parent, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        require(
            info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o700,
            "private_archive_directory_required",
        )
        yield fd, path.name
    finally:
        os.close(fd)


def current_schema(cur):
    from django.db.migrations.loader import MigrationLoader
    from django.db.migrations.recorder import MigrationRecorder

    loader = MigrationLoader(connection)
    recorded = set(MigrationRecorder(connection).applied_migrations())
    require(
        recorded <= loader.disk_migrations.keys()
        and loader.graph.nodes.keys() <= loader.applied_migrations.keys(),
        "unreviewed_migration_history",
    )
    models = loader.project_state().apps.get_models(include_auto_created=True)
    # Archived tables are kept in place without active ORM
    # models. Recognize their exact columns, not arbitrary extras.
    historical = loader.project_state(("observations", "0024_station_identity_source")).apps
    retired = [historical.get_model("observations", name) for name in ARCHIVED_MODELS]
    original = MigrationLoader(connection, replace_migrations=False)
    retired.append(
        original.project_state(("samples", "0002_local_grants")).apps.get_model(
            "samples", "FixtureGrant"
        )
    )
    expected = {
        (model._meta.db_table, field.column)
        for model in (*models, *retired)
        if model._meta.managed and not model._meta.proxy
        for field in model._meta.local_concrete_fields
    }
    expected |= {("django_migrations", f) for f in ("id", "app", "name", "applied")}
    expected |= {
        ("observations_product", "rights_version"),
        ("observations_product", "next_loss_at"),
        ("observations_product", "last_disposed_at"),
        ("observations_change", "rights_version"),
    }
    cur.execute("""SELECT c.relname, a.attname, format_type(a.atttypid,a.atttypmod), a.attnotnull
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
        WHERE n.nspname='public' AND c.relkind='r' AND c.relpersistence='p' ORDER BY 1,2""")
    rows = cur.fetchall()
    require({(table, col) for table, col, _, _ in rows} == expected, "unreviewed_table_or_column")
    cur.execute("""SELECT EXISTS(SELECT FROM pg_largeobject_metadata),
        EXISTS(SELECT FROM pg_extension WHERE extname NOT IN ('plpgsql','btree_gist')),
        EXISTS(SELECT FROM pg_namespace WHERE nspname NOT IN ('public','information_schema') AND nspname !~ '^pg_'),
        EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname='public' AND (c.relkind NOT IN ('r','S','i') OR c.relpersistence<>'p' OR c.relrowsecurity)),
        EXISTS(SELECT FROM pg_publication), EXISTS(SELECT FROM pg_foreign_server)""")
    require(not any(cur.fetchone()), "unreviewed_database_object")
    cur.execute("""SELECT p.proname, pg_get_function_identity_arguments(p.oid)
        FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='public'
        AND NOT EXISTS (SELECT FROM pg_depend d JOIN pg_extension e ON e.oid=d.refobjid
            WHERE d.classid='pg_proc'::regclass AND d.objid=p.oid
            AND d.refclassid='pg_extension'::regclass AND d.deptype='e' AND e.extname='btree_gist')""")
    require(
        set(cur.fetchall()) == {(fn, "") for _, _, fn in TRIGGERS}, "unreviewed_database_function"
    )
    cur.execute("""SELECT r.relname, t.tgname, p.proname, fn.nspname, t.tgenabled
        FROM pg_trigger t JOIN pg_class r ON r.oid=t.tgrelid
        JOIN pg_namespace n ON n.oid=r.relnamespace JOIN pg_proc p ON p.oid=t.tgfoid
        JOIN pg_namespace fn ON fn.oid=p.pronamespace WHERE n.nspname='public' AND NOT t.tgisinternal""")
    require(
        set(cur.fetchall()) == {(*trigger, "public", "O") for trigger in TRIGGERS},
        "unreviewed_database_trigger",
    )
    schema = {}
    for table, col, typ, notnull in rows:
        schema.setdefault(table, []).append([col, typ, notnull])
    retired_tables = {model._meta.db_table for model in retired}
    version = {
        "leaves": sorted([list(leaf) for leaf in loader.graph.leaf_nodes()]),
        "migration_sha256": {
            ".".join(key): migration_digest(migration)
            for key, migration in sorted(loader.disk_migrations.items())
        },
    }
    return schema, retired_tables, version


def migration_digest(migration):
    with Path(inspect.getfile(type(migration))).open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def historical_receipts(product):
    from collection.models import Job
    from observations import import_uci as uci
    from observations import shenzhen_daily as daily
    from observations.models import Batch, Receipt
    from observations.uci_source import is_uci_product, uci_receipt_lineage, uci_references

    batches = Batch.objects.filter(product=product)
    require(not Job.objects.filter(product=product).exists(), "unreviewed_run")
    if is_uci_product(product):
        references = uci_references(product.source)
        receipt_scope = uci_receipt_lineage(product)
        require(
            not batches.exclude(profile=uci.PROFILE, identity=uci.SHA256).exists(),
            "unreviewed_batch",
        )
    else:
        require(daily.is_shenzhen_daily(product), "uncopyable_product")
        references = daily.shenzhen_references(product.source)
        receipt_scope = daily.shenzhen_receipt_lineage(product)
        require(
            all(
                profile == daily.PROFILE and identity == f"capture:{fetched_at.isoformat()}"
                for profile, identity, fetched_at in batches.values_list(
                    "profile", "identity", "fetched_at"
                ).iterator()
            ),
            "unreviewed_batch",
        )
    approved = set(references.values_list("pk", flat=True))
    require(product.source_reference_id in approved, "unreviewed_product_reference")
    require(
        not batches.exclude(
            source_reference_id__in=approved, collection_run__isnull=True, redacted=False
        ).exists(),
        "unreviewed_batch",
    )
    valid = Receipt.objects.filter(
        receipt_scope,
        batch__product=product,
        collection_metadata__isnull=True,
        source_token__isnull=True,
    )
    require(not batches.exclude(pk__in=valid.values("batch_id")).exists(), "unreviewed_batch")
    return approved, valid


def check_completed_imports():
    from observations import import_uci as uci
    from observations.models import StagedInput

    # Keep the terminal UCI import ledger and its ownership. An unresolved stage
    # cannot be replayed on the target because the source file is outside PostgreSQL.
    completed = StagedInput.objects.filter(
        state="cleared",
        product__source__namespace=uci.SOURCE,
        product__family="H",
        source_reference_id=F("product__source_reference_id"),
        importattempt__product_id=F("product_id"),
        importattempt__actor_id=F("owner_id"),
        importattempt__state__in=("succeeded", "duplicate"),
        importattempt__batch__product_id=F("product_id"),
        importattempt__batch__source_reference_id=F("source_reference_id"),
        importattempt__finished_at__isnull=False,
    )
    require(
        not StagedInput.objects.exclude(pk__in=completed.values("pk")).exists(),
        "unreviewed_import_stage",
    )


def check_sources(cur, tables, retired):
    from observations import import_uci as uci
    from observations import shenzhen_daily as daily
    from observations.models import (
        CityObservation,
        Product,
        Receipt,
        Source,
        SourceReference,
        StationObservation,
    )
    from observations.revisions import tables as observation_tables

    # Reject retired content before inspecting individual products in a mixed database.
    for table in sorted(tables.keys() & (EXCLUDED | retired)):
        cur.execute(
            psycopg.sql.SQL("SELECT EXISTS(SELECT FROM public.{})").format(
                psycopg.sql.Identifier(table)
            )
        )
        require(not cur.fetchone()[0], "unreviewed_archive_or_original")
    require(
        not Source.objects.exclude(
            namespace__in=("cnemc.fixture", uci.SOURCE, daily.SOURCE)
        ).exists(),
        "uncopyable_source",
    )
    require(
        not CityObservation.objects.exclude(product__level="city").exists()
        and not StationObservation.objects.exclude(product__level="station").exists(),
        "unreviewed_key_level",
    )
    reviewed = set()
    for product in Product.objects.select_related("source", "source_reference"):
        if product.family in {"H", "D"}:
            approved, valid = historical_receipts(product)
        else:
            approved, valid = fixture_receipts(product)
        reviewed.update(approved)
        obs, rev, _, _, fk = observation_tables(product.level)
        require(
            not rev.objects.filter(key__product=product)
            .filter(Q(raw_value__isnull=False) | Q(raw_unit__isnull=False))
            .exists(),
            "unreviewed_original",
        )
        receipts = Receipt.objects.filter(**{fk + "__key__product": product})
        require(not receipts.exclude(pk__in=valid).exists(), "unreviewed_receipt")
        require(
            not rev.objects.filter(key__product=product).exclude(pk__in=valid.values(fk)).exists(),
            "unreviewed_revision",
        )
        require(
            not obs.objects.filter(product=product)
            .exclude(pk__in=rev.objects.filter(key__product=product).values("key_id"))
            .exists(),
            "unreviewed_key",
        )
    require(not SourceReference.objects.exclude(pk__in=reviewed).exists(), "unreviewed_reference")
    check_completed_imports()


def fixture_receipts(product):
    from collection.cnemc_jobs import PROFILE
    from collection.models import Run
    from observations.cnemc_sources import endpoint_for, publication_runs, source_material
    from observations.models import Batch, Receipt, SourceReference
    from observations.national_source import publication_material

    fk = f"{product.level}_revision"
    endpoint = endpoint_for(product)
    evidence = (
        publication_material().get("cnemc.fixture", ())
        if product.national_publication
        else source_material(product, endpoint)
    )
    require(product.synthetic and product.family == "F" and evidence, "uncopyable_product")
    acceptable = Q(pk__in=[])
    for material in evidence:
        acceptable |= Q(**material)
    references = SourceReference.objects.filter(acceptable, source=product.source)
    approved = set(references.values_list("pk", flat=True))
    require(product.source_reference_id in approved, "unreviewed_product_reference")
    runs = publication_runs(product)
    require(
        not Run.objects.filter(job__product=product).exclude(pk__in=runs).exists(),
        "unreviewed_run",
    )
    require(
        not Batch.objects.filter(product=product)
        .exclude(
            source_reference_id__in=approved,
            collection_run__in=runs,
            profile=PROFILE,
            identity=None,
            redacted=False,
        )
        .exists(),
        "unreviewed_batch",
    )
    valid = Receipt.objects.filter(
        batch__product=product,
        collection_item__run_id=F("batch__collection_run__id"),
        collection_item__window_id=F("batch__collection_run__window_id"),
        collection_item__object_code=F(fk + "__key__object_code"),
        collection_item__observed_at=F(fk + "__key__observed_at_utc"),
        collection_item__indicator=F(fk + "__key__indicator"),
        locator__isnull=True,
    )
    return approved, valid


def relation(table):
    return psycopg.sql.Identifier("public", table)


def rows_sql(table, columns, direction):
    return psycopg.sql.SQL("COPY {} ({}) {} STD{} WITH (ENCODING 'UTF8')").format(
        relation(table),
        psycopg.sql.SQL(", ").join(psycopg.sql.Identifier(col[0]) for col in columns),
        psycopg.sql.SQL(direction),
        psycopg.sql.SQL("OUT" if direction == "TO" else "IN"),
    )


def count(cur, table):
    cur.execute(psycopg.sql.SQL("SELECT count(*) FROM {}").format(relation(table)))
    return cur.fetchone()[0]


def batch_scope(cur):
    cur.execute("""SELECT p.id::text, p.code, p.family, count(b.id),
        min(b.id)::text, max(b.id)::text, min(b.fetched_at)::text, max(b.fetched_at)::text
        FROM observations_product p LEFT JOIN observations_batch b ON b.product_id=p.id
        GROUP BY p.id ORDER BY p.id""")
    return [list(row) for row in cur.fetchall()]


def owned_sequences(cur, tables):
    cur.execute("""SELECT r.relname, a.attname, s.relname
        FROM pg_class s JOIN pg_namespace n ON n.oid=s.relnamespace
        JOIN pg_depend d ON d.classid='pg_class'::regclass AND d.objid=s.oid
          AND d.refclassid='pg_class'::regclass AND d.deptype IN ('a','i')
        JOIN pg_class r ON r.oid=d.refobjid AND r.relnamespace=n.oid
        JOIN pg_attribute a ON a.attrelid=r.oid AND a.attnum=d.refobjsubid
        WHERE n.nspname='public' AND s.relkind='S' ORDER BY 1,2""")
    return [
        (table, column, sequence) for table, column, sequence in cur.fetchall() if table in tables
    ]


def sequences_manifest(cur, tables):
    states = []
    for table, column, sequence in owned_sequences(cur, tables):
        cur.execute(
            psycopg.sql.SQL("SELECT last_value, is_called FROM {}").format(relation(sequence))
        )
        last, called = cur.fetchone()
        states.append([table, column, sequence, last, called])
    return states


def copy_settings(cur):
    cur.execute("SET LOCAL statement_timeout = '15s'")
    cur.execute("SET LOCAL search_path = public, pg_catalog")
    cur.execute("SET LOCAL timezone = 'UTC'")
    cur.execute("SET LOCAL datestyle = 'ISO, YMD'")
    cur.execute("SET LOCAL intervalstyle = 'postgres'")
    cur.execute("SET LOCAL extra_float_digits = 3")


def data_schema(schema, retired, *, legacy=False):
    excluded = EXCLUDED | retired | {SESSION, "django_migrations"}
    if legacy:
        excluded |= IMPORT_LEDGER
    return {table: columns for table, columns in schema.items() if table not in excluded}


def copy_out(cur, table, columns, output):
    digest = hashlib.sha256()
    with cur.copy(rows_sql(table, columns, "TO")) as copy:
        for block in copy:
            digest.update(block)
            output.write(block)
    return {"sha256": digest.hexdigest(), "rows": count(cur, table)}


def publish(fd, filename, cur, schema, retired, version, *, export):
    scope = batch_scope(cur)
    legacy = all(row[2] == "F" for row in scope)
    tables = data_schema(schema, retired, legacy=legacy)
    temporary = ".partial-" + secrets.token_hex(16)
    with os.fdopen(
        os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600, dir_fd=fd), "w+b"
    ) as output:
        try:
            manifest = {
                "format": F_FORMAT if legacy else FORMAT,
                "version": version,
                "schema": schema,
                "scope": scope,
                "sequences": sequences_manifest(cur, tables),
                "tables": {},
            }
            with ZipFile(output, "w", compression=ZIP_DEFLATED) as bundle:
                for table, columns in tables.items():
                    with bundle.open(table + ".copy", "w", force_zip64=True) as entry:
                        manifest["tables"][table] = export(cur, table, columns, entry)
                bundle.writestr("manifest.json", json.dumps(manifest, sort_keys=True))
            output.flush()
            output.seek(0)
            sha256 = hashlib.file_digest(output, "sha256").hexdigest()
            os.fsync(output.fileno())
            # Link rather than replace: a concurrent writer cannot make us clobber its file.
            os.link(temporary, filename, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
            os.fsync(fd)
            return {"bytes": os.fstat(output.fileno()).st_size, "sha256": sha256}
        finally:
            os.unlink(temporary, dir_fd=fd)


def backup(path, *, export=copy_out):
    params = connection.get_connection_params()
    check_connection(params)
    with (
        private_directory(path) as (fd, filename),
        transaction.atomic(durable=True),
        connection.cursor() as cur,
    ):
        try:
            os.stat(filename, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise BackupDenied("archive_already_exists")
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        copy_settings(cur)
        cur.execute("""SELECT current_database(), current_user, inet_server_addr() IS NULL,
                     rolsuper, rolreplication FROM pg_roles WHERE rolname=current_user""")
        require(
            cur.fetchone() == (params["dbname"], params["user"], True, False, False),
            "unexpected_pg_identity",
        )
        schema, retired, version = current_schema(cur)
        check_sources(cur, schema, retired)
        return publish(fd, filename, cur, schema, retired, version, export=export)


def verify_digest(archive, expected):
    info = os.fstat(archive.fileno())
    require(
        stat.S_ISREG(info.st_mode)
        and info.st_uid == os.geteuid()
        and info.st_nlink == 1
        and stat.S_IMODE(info.st_mode) == 0o600,
        "private_backup_bundle_required",
    )
    require(re.fullmatch(r"[0-9a-f]{64}", expected or ""), "expected_sha256_required")
    archive.seek(0)
    require(
        hashlib.file_digest(archive, "sha256").hexdigest() == expected, "archive_digest_mismatch"
    )


def table_names(tables):
    return [*PARENTS_FIRST, *sorted(tables.keys() - set(PARENTS_FIRST))]


def restore_sequences(cur, tables, sequences):
    require(
        [list(item) for item in owned_sequences(cur, tables)] == [entry[:3] for entry in sequences],
        "archive_sequence_structure_mismatch",
    )
    for table, column, sequence, last, called in sequences:
        require(type(last) is int and type(called) is bool, "invalid_sequence_state")
        cur.execute(
            psycopg.sql.SQL("SELECT max({}) FROM {}").format(
                psycopg.sql.Identifier(column), relation(table)
            )
        )
        maximum = cur.fetchone()[0]
        if maximum is not None and maximum >= last:
            last, called = maximum, True
        cur.execute("SELECT setval(%s::regclass, %s, %s)", (f"public.{sequence}", last, called))


def restore_bundle(archive, expected):
    import django
    from django.core.management import call_command
    from s06_guard import check_database

    env = os.environ
    require(not any(k.startswith("PG") for k in env), "ambiguous_libpq_environment")
    check_database(env, expected_marker=env["S06_RUN"], empty=True)
    verify_digest(archive, expected)
    with ZipFile(archive) as bundle:
        with bundle.open("manifest.json") as entry:
            manifest = json.load(entry)
        require(manifest.get("format") in (FORMAT, F_FORMAT), "unsupported_backup_bundle")
        legacy = manifest["format"] == F_FORMAT
        django.setup()
        params = connection.get_connection_params()
        require(
            all(
                params.get(key) == env[var]
                for key, var in (
                    ("host", "POSTGRES_HOST"),
                    ("dbname", "POSTGRES_DB"),
                    ("user", "POSTGRES_USER"),
                    ("password", "POSTGRES_PASSWORD"),
                )
            )
            and str(params.get("port")) == env["POSTGRES_PORT"],
            "restore_connection_mismatch",
        )
        call_command("migrate", verbosity=0, interactive=False)
        with transaction.atomic(durable=True), connection.cursor() as cur:
            copy_settings(cur)
            schema, retired, version = current_schema(cur)
            require(manifest["version"] == version, "archive_migration_version_mismatch")
            require(manifest["schema"] == schema, "archive_schema_mismatch")
            tables = data_schema(schema, retired, legacy=legacy)
            names = ["manifest.json", *(table + ".copy" for table in tables)]
            require(
                sorted(bundle.namelist()) == sorted(names)
                and manifest["tables"].keys() == tables.keys(),
                "archive_table_scope_mismatch",
            )
            # Start from migrated structure and replace all seed rows together;
            # archived tables are empty on this fresh target and must never be mutated.
            for table in sorted(retired):
                require(count(cur, table) == 0, "unexpected_target_archive")
            cur.execute(
                psycopg.sql.SQL("TRUNCATE {}").format(
                    psycopg.sql.SQL(", ").join(
                        relation(table) for table in schema.keys() - retired - {"django_migrations"}
                    )
                )
            )
            for table in table_names(tables):
                digest = hashlib.sha256()
                with (
                    bundle.open(table + ".copy") as entry,
                    cur.copy(rows_sql(table, tables[table], "FROM")) as copy,
                ):
                    while block := entry.read(65536):
                        digest.update(block)
                        copy.write(block)
                require(
                    manifest["tables"][table]
                    == {"sha256": digest.hexdigest(), "rows": count(cur, table)},
                    "archive_data_mismatch",
                )
            cur.execute("SET CONSTRAINTS ALL IMMEDIATE")
            scope = batch_scope(cur)
            require(
                manifest["scope"] == scope and (not legacy or all(row[2] == "F" for row in scope)),
                "archive_batch_scope_mismatch",
            )
            check_sources(cur, schema, retired)
            restore_sequences(cur, tables, manifest["sequences"])
            counts = {table: count(cur, table) for table in COUNTS}
            require(counts[SESSION] == 0, "unexpected_restored_session")
            return counts


def restore_into(env, archive, expected):
    from s06_guard import check_database

    check_database(env, expected_marker=env["S06_RUN"], empty=True)
    receipt = subprocess.run(
        [sys.executable, __file__, "_restore-worker", "-", "--sha256", expected],
        env=env,
        stdin=archive,
        capture_output=True,
        timeout=120,
        check=True,
    )
    return json.loads(receipt.stdout)


def rehearsal(path, expected):
    from s06_guard import owned_root
    from verify_s06 import cluster, environment, make_root

    require(not any(k.startswith("PG") for k in os.environ), "ambiguous_libpq_environment")
    with private_directory(path) as (fd, filename):
        with os.fdopen(
            os.open(filename, os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), "rb", buffering=0
        ) as archive:
            verify_digest(archive, expected)
            run_id = "s06-" + secrets.token_hex(6)
            root = make_root(run_id)
            try:
                env = environment(run_id, root, secrets.token_hex(32))
                with cluster(env, {"rejected": []}):
                    return restore_into(env, archive, expected)
            finally:
                shutil.rmtree(owned_root(run_id))


def main():
    import django
    from s06_guard import IsolationError

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "operation",
        metavar="{backup,rehearse-restore}",
        choices=("backup", "rehearse-restore", "_restore-worker"),
    )
    parser.add_argument("archive", type=Path)
    parser.add_argument("--sha256", help="whole-file SHA-256 printed by backup")
    args = parser.parse_args()
    try:
        if args.operation == "backup":
            check_connection(
                {
                    "host": os.environ.get("POSTGRES_HOST", ""),
                    "dbname": os.environ.get("POSTGRES_DB", ""),
                    "user": os.environ.get("POSTGRES_USER", ""),
                    "port": os.environ.get("POSTGRES_PORT", "5432"),
                }
            )
            sys.path.insert(0, str(ROOT / "backend"))
            os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"
            os.environ["DJANGO_SECRET_KEY"] = secrets.token_hex(48)
            django.setup()
            result = backup(args.archive) | {"sessions_included": False}
        elif args.operation == "_restore-worker":
            with os.fdopen(os.dup(sys.stdin.fileno()), "rb", buffering=0) as archive:
                result = restore_bundle(archive, args.sha256)
        else:
            result = {
                "restored_counts": rehearsal(args.archive, args.sha256),
                "target_discarded": True,
            }
    except BackupDenied as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (
        BadZipFile,
        DatabaseError,
        IsolationError,
        KeyError,
        OSError,
        ValueError,
        psycopg.Error,
        subprocess.SubprocessError,
    ):
        print("local_backup_operation_failed", file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
