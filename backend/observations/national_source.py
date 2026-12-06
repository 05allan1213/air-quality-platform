"""Source material for the A01 publication consumed by the national page.

Each entry describes the actual input to this connector. An operator selects a dataset
version; neither a job manifest nor a change of collection mode can supply new terms.
The dated CNEMC study below covers two local factual samples, not an open-ended archive.
"""

import json
import os
import re
import stat
from datetime import UTC, date, datetime, timedelta
from functools import cache
from pathlib import Path

from config.beat_guard import LOCK_NAMESPACE, PG_OVERRIDES, BeatGuardError, lock_identity
from django.db import connection
from django.db.models import BooleanField, F, Q
from django.db.models.expressions import RawSQL

from .models import SourceReference
from .policy import Denied

# The two planned releases in the documented, non-public local comparison.
SAMPLE_DATASET = "CNEMC national hourly AQI"
SAMPLE_VERSION = "local-sample-20261204"
SAMPLE_HOUR = timedelta(hours=1)
SAMPLE_TIMES = (datetime(2026, 12, 4, 7, tzinfo=UTC), datetime(2026, 12, 4, 8, tzinfo=UTC))
SAMPLE_DEADLINE = datetime(2026, 12, 4, 12, tzinfo=UTC)
SAMPLE_INSTANCE = re.compile(r"s07-b-([a-f0-9]{12})")
SAMPLE_LOCK = (LOCK_NAMESPACE, 2)  # Distinct from the Beat publisher lock.


def local_sample(reference):
    return reference is not None and (reference.dataset, reference.version) == (
        SAMPLE_DATASET,
        SAMPLE_VERSION,
    )


def _sample_runtime():
    # The runner owns the verified tmpfs cluster, this systemd unit and teardown.
    # Ordinary Django/Celery processes must not opt in by changing collection mode.
    if os.name != "posix":
        return None
    instance = os.environ.get("AQ_INSTANCE_ID", "")
    if not (match := SAMPLE_INSTANCE.fullmatch(instance)) or PG_OVERRIDES.intersection(os.environ):
        return None
    unit = f"aq-{instance}"
    uid = os.geteuid()
    private = Path("/run/user") / str(uid) / unit
    root = Path(__file__).resolve().parents[2] / "tmp" / "s07-evidence" / instance
    host = root / "pg"
    db, role = f"s07_db_{match[1]}", f"s07_app_{match[1]}"
    cfg = connection.settings_dict
    if (
        os.environ.get("RUNTIME_DIRECTORY") != str(private)
        or os.environ.get("AQ_HOST_ROOT") != str(root)
        or (cfg["NAME"], cfg["USER"], cfg["HOST"], str(cfg["PORT"]))
        != (db, role, str(host), "5432")
    ):
        return None

    def private_path(path, kind, mode):
        info = path.lstat()
        return (
            path.resolve(strict=True) == path
            and kind(info.st_mode)
            and info.st_uid == uid
            and stat.S_IMODE(info.st_mode) == mode
        )

    try:
        group = Path("/proc/self/cgroup").read_text().strip()
        seal = root / "V02" / "beat.lock"
        info = seal.lstat()
        if (
            group != f"0::/user.slice/user-{uid}.slice/user@{uid}.service/app.slice/{unit}.service"
            or not private_path(private, stat.S_ISDIR, 0o700)
            or not private_path(root, stat.S_ISDIR, 0o700)
            or host.resolve(strict=True) != host
            or not stat.S_ISSOCK((host / ".s.PGSQL.5432").lstat().st_mode)
            or seal.resolve(strict=True) != seal
            or not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or info.st_uid == uid
            or os.access(seal, os.W_OK)
            or os.access(seal.parent, os.W_OK)
        ):
            return None
        return db, role, instance, lock_identity(info)
    except (OSError, BeatGuardError):
        return None


def _sample_database(runtime, deadline=None):
    return RawSQL(
        """clock_timestamp() < %s AND current_database() = %s AND current_user = %s
        AND inet_server_addr() IS NULL AND inet_client_addr() IS NULL
        AND current_setting('listen_addresses') = ''
        AND current_setting('airquality.s07_instance', true) = %s
        AND current_setting('airquality.beat_lock', true) = %s
        AND current_setting('airquality.beat_mode', true) = 'host'
        AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname = current_user
                    AND NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls))
        AND EXISTS (SELECT 1 FROM pg_locks WHERE locktype = 'advisory'
                    AND database = (SELECT oid FROM pg_database WHERE datname = current_database())
                    AND classid = %s::oid AND objid = %s::oid AND objsubid = 2
                    AND mode = 'ExclusiveLock' AND granted AND pid <> pg_backend_pid())""",
        (deadline or SAMPLE_DEADLINE, *runtime, *SAMPLE_LOCK),
        output_field=BooleanField(),
    )


def check_sample_access(deadline=None):
    runtime = _sample_runtime()
    if runtime:
        condition = _sample_database(runtime, deadline)
        with connection.cursor() as cursor:
            cursor.execute("SELECT " + condition.sql, condition.params)
            if cursor.fetchone() == (True,):
                return
    raise Denied("outside_source_sample")


def supervised_sample_rows(rows, deadline):
    runtime = _sample_runtime()
    return rows.filter(_sample_database(runtime, deadline)) if runtime else rows.none()


def check_sample_window(reference, start, end):
    if local_sample(reference) and (start not in SAMPLE_TIMES or end != start + SAMPLE_HOUR):
        raise Denied("outside_source_sample")


def check_sample_attempt(run):
    from .cnemc_sources import beijing_sample

    if (local_sample(run.source_reference) or beijing_sample(run.source_reference)) and (
        run.reason != "scheduled"
        or run.scheduled_for is None
        or run.window.runs.filter(reserved_at__isnull=False).exists()
    ):
        raise Denied("outside_source_sample")


@cache
def publication_material():
    path = Path(__file__).with_name("data") / "cnemc_a01_sources.json"
    return {
        namespace: [dict(row, checked_on=date.fromisoformat(row["checked_on"])) for row in rows]
        for namespace, rows in json.loads(path.read_bytes()).items()
    }


def is_publication_reference(product):
    ref = product.source_reference
    return (
        ref is not None
        and ref.source_id == product.source_id
        and any(
            all(getattr(ref, field) == value for field, value in material.items())
            for material in publication_material().get(product.source.namespace, ())
        )
    )


def publication_sources(source):
    refs = SourceReference.objects.none()
    for material in publication_material().get(source.namespace, ()):
        candidate = SourceReference.objects.filter(source=source, **material)
        if (material["dataset"], material["version"]) == (SAMPLE_DATASET, SAMPLE_VERSION):
            candidate = supervised_sample_rows(candidate, SAMPLE_DEADLINE)
        refs |= candidate
    return refs


def publication_runs(product):
    """Use the material attached to the request, independent of later product changes."""
    from collection.models import Run

    runs = (
        Run.objects.filter(
            endpoint="A01",
            validation_grant_id=None,
            job__product=product,
            window__product=product,
            window__disposed=False,
            source_reference_id__in=publication_sources(product.source).values("pk"),
        )
        .exclude(request_state="disposed")
        .filter(
            Q(batch__isnull=True)
            | Q(
                batch__product=product,
                batch__redacted=False,
                batch__source_reference_id=F("source_reference_id"),
            )
        )
    )
    if product.source.namespace == "cnemc":
        runs = runs.filter(
            ~Q(source_reference__version=SAMPLE_VERSION)
            | Q(
                window__target_start__in=SAMPLE_TIMES,
                window__target_end=F("window__target_start") + SAMPLE_HOUR,
                reason="scheduled",
                scheduled_for__isnull=False,
            )
        )
    return runs
