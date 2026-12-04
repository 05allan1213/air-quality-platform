"""Run the PG-backed V15 window and V12 file cases in the private process namespace."""

import os
from datetime import timedelta
from uuid import uuid4

from s01_runtime import wait_for
from s06_guard import require

COLLECTION_RUNS = "/api/v1/admin/collection-runs/"
HEALTH = "/api/v1/admin/operations/health/"


def verify_window_wait(runtime, web, user, checks):
    from collection.models import Job, Run
    from django.conf import settings
    from django.contrib.auth.models import Permission
    from django.utils.dateparse import parse_datetime
    from observations.models import City, CityIdentifier, Source
    from observations.policy import clock
    from psycopg.types.range import TimestamptzRange
    from s02_support import BOUNDARY, START, create_product
    from s03_runtime import LIMITS

    user.user_permissions.add(
        *Permission.objects.filter(
            content_type__app_label="observations",
            codename__in=("run_collection", "review_observation"),
        )
    )
    limits = LIMITS | {"max_requests": 1, "period_seconds": 600}
    source = Source.objects.create(
        namespace="s03.fixture", publisher="S06 F quota", collection_limits=limits
    )
    product = create_product("C", "C", source)
    product.contract_version = "s03.f.v1"
    product.save(update_fields=["contract_version"])
    city = City.objects.create(source=source, name="S06 Wait F", geography="fixture-wait")
    CityIdentifier.objects.create(
        source=source,
        city=city,
        code="801",
        evidence="F",
        active_period=TimestamptzRange(START, None),
    )
    job = Job.objects.create(
        product=product,
        city=city,
        executor=user,
        enabled=True,
        profile="f-exact-v1",
        expected_codes=["801"],
        roster_basis="F",
    )
    result = checks["window_wait"] = {}

    def submit(at):
        status, body = web.call(
            COLLECTION_RUNS,
            {
                "job": job.pk,
                "reason": "manual",
                "request_id": str(uuid4()),
                "target": at.isoformat(),
            },
        )
        require(status == 202, "wait_run_submission")
        return Run.objects.get(pk=body["run_id"])

    def state(run, attribute):
        run.refresh_from_db()
        return getattr(run, attribute)

    runtime.stop("beat")
    # No origin runs in this case. One admitted loopback transport failure spends quota.
    first = submit(BOUNDARY)
    wait_for("quota setup reservation", lambda: state(first, "status") == "failed", seconds=8)
    require(first.reserved_at and first.error_code == "upstream_transient", "quota_setup_run")
    target = BOUNDARY + timedelta(hours=1)
    quota = submit(target)
    wait_for(
        "Worker quota decision", lambda: state(quota, "error_code") == "budget_exhausted", seconds=8
    )
    require(
        quota.status == "pending"
        and quota.request_state == "unsent"
        and quota.next_retry_at > clock(),
        "quota_wait_state",
    )
    runtime.stop("worker")
    waiting = submit(target)
    require(
        waiting.window_id == quota.window_id
        and waiting.dispatch == "sent"
        and waiting.started_at is None,
        "dispatch_wait_state",
    )
    status, payload = web.call(f"{HEALTH}?window={quota.window_id}")
    require(status == 200, "window_wait_http")
    window = payload["window"]
    require(
        window["visible_quota_wait"] == 1
        and window["visible_sent_not_started"] == 1
        and window["visible_pending"] == 2
        and window["visible_unconfirmed_dispatch"] == 0
        and parse_datetime(window["next_visible_quota_check_at"]) == quota.next_retry_at
        and window["oldest_visible_pending_age_seconds"] >= 0,
        "window_wait_projection",
    )
    queue = settings.CELERY_TASK_ROUTES["collection.execute_run"]["queue"]
    with runtime.broker() as broker:
        messages = broker.llen(queue)
    require(messages == 1, "window_wait_broker_count")
    result["with_worker_stopped"] = window | {"http": status, "redis_ready_messages": messages}
    runtime.worker()
    wait_for(
        "Worker to evaluate accumulated Run",
        lambda: state(waiting, "error_code") == "budget_exhausted",
        seconds=8,
    )
    status, payload = web.call(f"{HEALTH}?window={quota.window_id}")
    require(status == 200, "window_wait_recovered_http")
    window = payload["window"]
    require(
        window["visible_quota_wait"] == 2 and window["visible_sent_not_started"] == 0,
        "window_wait_worker_recovered",
    )
    result["with_worker_restored"] = window | {"http": status}
    runtime.beat()


def verify_file_expiry(runtime, user, checks):
    import fcntl

    from accounts.models import ServicePulse
    from django.conf import settings
    from observations.controlled_storage import register_volume
    from observations.models import StagedInput
    from observations.policy import clock
    from observations.stage_storage import private_dir
    from observations.tasks import expire_import_stages, expire_research
    from s02_support import create_product, observe_db, reject_observation_write

    root = private_dir()
    content = b"F storage recovery"
    product = create_product("v12-file-expiry")

    def stage(expires):
        row = StagedInput.objects.create(
            product=product,
            owner=user,
            state="ready",
            expires_at=expires,
            volume_generation=register_volume(root),
        )
        path = root / str(row.pk)
        with os.fdopen(
            os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb"
        ) as stream:
            stream.write(content)
        return row, path

    def state(row):
        with observe_db() as sql:
            return sql.execute(
                "SELECT state FROM observations_stagedinput WHERE id=%s", [row.pk]
            ).fetchone()[0]

    runtime.stop("beat")
    expiring, path = stage(clock())
    independent, keep = stage(clock() + timedelta(minutes=10))
    history = settings.CELERY_TASK_ROUTES["observations.expire_stages"]["queue"]

    def sweep():
        after = clock()
        expire_import_stages.apply_async(retry=False)
        # A failed sweep does not record a SUCCESS pulse. The solo Worker handles
        # this trailing job on the same FIFO history queue after the sweep returns.
        expire_research.apply_async(queue=history, retry=False)
        wait_for(
            "history Worker to consume cleanup",
            lambda: ServicePulse.objects.filter(
                component="worker", queue=history, consumed_at__gte=after
            ).exists(),
            seconds=10,
        )

    with path.open("rb") as reader:
        fcntl.flock(reader.fileno(), fcntl.LOCK_SH)
        sweep()
        require(
            state(expiring) == "cleanup_pending" and os.fstat(reader.fileno()).st_nlink == 1,
            "reader_file_lost",
        )
    with reject_observation_write(StagedInput, "UPDATE", "NEW.state = 'cleared'"):
        sweep()
        require(
            not path.exists() and state(expiring) == "cleanup_pending", "rollback_lost_obligation"
        )
    sweep()
    require(state(expiring) == "cleared" and not path.exists(), "worker_stage_expiry_incomplete")
    sweep()
    require(
        state(expiring) == "cleared"
        and state(independent) == "ready"
        and keep.read_bytes() == content,
        "independent_or_replayed_expiry",
    )
    checks["worker_stage_expiry"] = {
        "open_reader_preserved": True,
        "unlink_then_pg_rollback_recovered": True,
        "independent_preserved": True,
        "idempotent": True,
    }
    runtime.beat()
