#!/usr/bin/env python3
"""Verify history command delivery and one F task in the guarded S06 runtime."""

import json
import os
import secrets
import shutil
import subprocess
import sys
from base64 import b64decode
from datetime import timedelta
from pathlib import Path
from traceback import extract_tb
from uuid import UUID

from s01_runtime import FIXTURE_POST, OBS, ROOT, RUNS, Client, source_hash, wait_for
from s06_guard import IsolationError, check_database, check_environment, owned_root, require
from s06_runtime import Runtime
from s06_sandbox import check_network, sandbox_command
from verify_s06 import LABEL, cluster, docker, evidence_only, freeze_source, make_root, probe
from verify_s06 import environment as sandbox_environment

HISTORY = "/api/v1/admin/history-imports/"
SUBSTITUTE = b"S09 isolated rejection fixture, not a UCI archive\n"


def command(name, *args, data=b"", status=0):
    result = subprocess.run(
        [sys.executable, "backend/manage.py", name, *args],
        input=data,
        capture_output=True,
        check=False,
        timeout=15,
    )
    require(result.returncode == status, f"unexpected_{name}_exit")
    return (result.stdout if status == 0 else result.stderr).decode().strip()


def check_envelope(message, attempt):
    require(message is not None, "no_history_envelope")
    packet = json.loads(message)
    headers = packet["headers"]
    require(
        headers["task"] == "observations.import_history" and headers["id"] == attempt,
        "history_envelope_task_id",
    )
    args, kwargs, _ = json.loads(b64decode(packet["body"], validate=True))
    require(args == [attempt] and not kwargs, "history_envelope_only_uuid")


def verify(runtime, result):
    from django.conf import settings
    from django.contrib.auth.models import Permission, User
    from observations.controlled_storage import register_volume
    from observations.import_uci import PROFILE, SELECTED_STATIONS
    from observations.models import Batch, ImportAttempt, Product, Receipt, SiteEpoch, StagedInput
    from observations.policy import clock
    from observations.uci_source import SOURCE_VERSION
    from samples.models import FixtureRun

    password = secrets.token_urlsafe(24)
    operator = User.objects.create_user("s09-cli-worker", password=password)
    reader = User.objects.create_user("s09-cli-reader", password=password)
    for app, permission in (
        ("accounts", "manage_catalog"),
        ("observations", "import_history"),
        ("samples", "run_fixture"),
    ):
        operator.user_permissions.add(
            Permission.objects.get(content_type__app_label=app, codename=permission)
        )
    denied = command("s02_register_uci", "--actor", reader.username, status=1)
    require(
        denied.endswith("permission_denied") and not Product.objects.exists(), "register_denied"
    )
    registered = command("s02_register_uci", "--actor", operator.username)
    require(
        command("s02_register_uci", "--actor", operator.username) == registered, "register_repeat"
    )
    product = Product.objects.get(pk=registered)
    epochs = SiteEpoch.objects.filter(station__source_id=product.source_id)
    require(
        product.shape == "H"
        and not product.synthetic
        and product.source_reference.version == SOURCE_VERSION
        and tuple(epochs.order_by("name").values_list("name", flat=True)) == SELECTED_STATIONS
        and not Batch.objects.exists(),
        "register_catalog_only",
    )
    result["register"] = {"idempotent": True, "sites": epochs.count(), "batches": 0}

    rejected = command("s02_stage_uci", "--actor", operator.username, data=SUBSTITUTE, status=1)
    stage_failed = StagedInput.objects.get(product=product)
    require(
        rejected.endswith("archive_fingerprint_mismatch")
        and stage_failed.state == "cleared"
        and not (runtime.stage / str(stage_failed.pk)).exists()
        and not ImportAttempt.objects.exists(),
        "stdin_refusal_and_cleanup",
    )
    result["stage"] = {"state": "cleared", "code": "archive_fingerprint_mismatch"}

    # Seed only this disposable ledger past staging. The unmodified Worker must still reject the bytes.
    now = clock()
    stage = StagedInput.objects.create(
        product=product,
        source_reference=product.source_reference,
        owner=operator,
        state="ready",
        created_at=now,
        expires_at=now + timedelta(minutes=5),
        volume_generation=register_volume(runtime.stage),
    )
    stage_path = runtime.stage / str(stage.pk)
    with os.fdopen(
        os.open(stage_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb"
    ) as stream:
        stream.write(SUBSTITUTE)

    runtime.redis()
    base = runtime.web().base
    owner = Client(base).login(operator.username, password)
    outsider = Client(base).login(reader.username, password)
    body = {"stage_id": str(stage.pk), "profile": PROFILE, "reason": "historical_verification"}
    status, payload = owner.call(HISTORY, body)
    require(status == 202, "submit_history_http")
    attempt = str(UUID(payload["attempt_id"]))
    queue = settings.CELERY_TASK_ROUTES["observations.import_history"]["queue"]
    with runtime.broker() as broker:
        require(broker.llen(queue) == 1, "history_initial_queue")
        check_envelope(broker.lpop(queue), attempt)
        require(not broker.llen(queue), "lost_envelope_not_removed")
        require(
            command("s02_redeliver", "--actor", operator.username, "--attempt", attempt)
            == f"{attempt} sent",
            "history_redelivery_command",
        )
        require(broker.llen(queue) == 1, "history_redelivery_queue")
        check_envelope(broker.lindex(queue, 0), attempt)
    require(
        ImportAttempt.objects.filter(
            pk=attempt, state="pending", dispatch="sent", deliveries=0
        ).exists()
        and ImportAttempt.objects.count() == 1,
        "history_same_pending_attempt",
    )
    runtime.worker(queues=[queue, runtime.queue])
    wait_for(
        "isolated history Worker rejection",
        lambda: ImportAttempt.objects.filter(pk=attempt, stage__state="cleared").exists(),
        seconds=12,
    )
    row = ImportAttempt.objects.get(pk=attempt)
    status, payload = owner.call(f"{HISTORY}{attempt}/")
    require(
        status == 200
        and payload["state"] == "rejected"
        and row.state == "rejected"
        and row.error_code == "archive_fingerprint_mismatch"
        and row.deliveries == 1
        and not stage_path.exists()
        and not Batch.objects.exists()
        and not Receipt.objects.exists(),
        "history_rejected_and_cleaned",
    )
    require(
        command("s02_redeliver", "--actor", operator.username, "--attempt", attempt)
        == f"{attempt} rejected",
        "history_terminal_command",
    )
    with runtime.broker() as broker:
        require(not broker.llen(queue), "terminal_history_queued")
    result["history"] = {
        "attempt": attempt,
        "queue": queue,
        "sent": True,
        "deliveries": 1,
        "state": row.state,
        "code": row.error_code,
        "batches": 0,
        "receipts": 0,
    }

    require(outsider.call(RUNS, FIXTURE_POST)[0] == 403, "fixture_permission")
    status, payload = owner.call(RUNS, FIXTURE_POST)
    require(status == 202, "fixture_accepted")
    fixture_id = payload["run_id"]
    wait_for(
        "isolated F Worker commit",
        lambda: FixtureRun.objects.filter(pk=fixture_id, state="succeeded").exists(),
        seconds=12,
    )
    status, payload = outsider.call(OBS)
    require(
        status == 200 and payload["count"] == 1 and payload["results"][0]["synthetic"],
        "fixture_synthetic_observation",
    )
    result["fixture"] = {
        "run_id": fixture_id,
        "queue": runtime.queue,
        "state": "succeeded",
        "rows": 1,
    }


def sandbox():
    env = os.environ
    root = check_environment(env)
    result = {"status": "FAIL", "source": source_hash(), "network": check_network()}
    check_database(env, expected_marker=env["S06_RUN"], empty=True)
    (root / "stage").chmod(0o700)
    runtime = Runtime(root)
    try:
        import django
        from django.core.management import call_command

        django.setup()
        call_command("migrate", verbosity=0, interactive=False)
        with runtime.managed():
            verify(runtime, result)
        result["status"] = "PASS"
    except Exception as exc:
        result["error"] = type(exc).__name__
        if isinstance(exc, IsolationError):
            result["check"] = str(exc)
        result["frames"] = [
            f"{Path(f.filename).name}:{f.lineno}" for f in extract_tb(exc.__traceback__)[-5:]
        ]
    result["runtime"] = runtime.lifecycle
    result["remaining_processes"] = len(runtime.children)
    print(json.dumps(result))
    return int(result["status"] != "PASS")


def host():
    run = "s06-" + secrets.token_hex(6)
    root = make_root(run)
    env = sandbox_environment(run, root, secrets.token_hex(32))
    receipt = {"run": run, "status": "FAIL", "origin": "F/I", "rejected": []}
    print(root.relative_to(ROOT), flush=True)
    try:
        with freeze_source(root) as (snapshot, digest), cluster(env, receipt):
            receipt["source_before"] = digest
            probe(env, receipt, snapshot)
            command_line = sandbox_command(env, snapshot, "s09_cli_worker")
            separator = command_line.index("--")
            command_line[separator:separator] = ["--tmpfs", str(root / "stage")]
            command_line[-2:] = [str(ROOT / "scripts/s09_cli_worker_closures.py"), "--sandbox"]
            child = subprocess.run(
                command_line, env=env, cwd=ROOT, capture_output=True, timeout=100, check=False
            )
            receipt["sandbox_exit"] = child.returncode
            if child.stdout:
                receipt["verification"] = json.loads(child.stdout)
    except (IsolationError, OSError, ValueError, subprocess.SubprocessError) as exc:
        receipt["error"] = str(exc) if isinstance(exc, IsolationError) else type(exc).__name__
    finally:
        receipt["remaining_containers"] = int(
            bool(docker("ps", "-aq", "--filter", f"label={LABEL}={run}"))
        )
        owned_root(run)
        for name in ("pg", "broker", "stage"):
            path = root / name
            require(path.resolve(strict=True) == path and path.is_dir(), "cleanup_path")
            shutil.rmtree(path)
        receipt["cleanup"] = not receipt["remaining_containers"] and evidence_only(root)
        verified = receipt.get("verification", {})
        if (
            receipt["cleanup"]
            and receipt.get("sandbox_exit") == 0
            and verified.get("source") == receipt["source_before"]
            and verified.get("remaining_processes") == 0
        ):
            receipt["status"] = "PASS"
        (root / "V01" / "cli-worker-closures.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print("S09 CLI/Worker", receipt["status"], run, flush=True)
    return int(receipt["status"] != "PASS")


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--sandbox"]):
        sys.exit("Only the guarded host run is supported")
    sys.exit(sandbox() if sys.argv[1:] else host())
