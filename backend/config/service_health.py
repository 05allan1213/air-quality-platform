"""Container-private process receipts supplement the database-wide service pulses."""

import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from time import monotonic
from uuid import uuid4

from .host_boot import beat_ready, pg_time, pulse
from .host_config import QUEUES, require

GENERATION = Path("/run/aq-health/generation.json")


def write_receipt(path, fields):
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(fields))
    pending.replace(path)


def start_generation(db, role):
    identity = uuid4().hex
    key = "AQ_WORKER_GENERATION" if role == "worker" else "AQ_BEAT_PUBLISHER_ID"
    os.environ[key] = identity
    write_receipt(GENERATION, [role, identity, pg_time(db).isoformat()])


def record_worker_heartbeat(queues):
    identity = os.environ.get("AQ_WORKER_GENERATION")
    if identity:
        from .posix_processes import process_start

        pid = os.getpid()
        write_receipt(
            GENERATION.with_name("worker.json"),
            [identity, pid, process_start(pid), monotonic(), sorted(queues)],
        )


def check_generation(db, component):
    require(component in {"worker", "beat"} and GENERATION.is_file(), "generation_not_ready")
    role, identity, stamp = json.loads(GENERATION.read_text())
    require(role == component, "wrong_service_generation")
    start = datetime.fromisoformat(stamp)
    fresh = max(start, pg_time(db) - timedelta(seconds=30))
    node = "worker@local" if role == "worker" else identity
    require(pulse(db, role, fresh, node), "heartbeat_not_ready")
    if role == "beat":
        require(beat_ready(db, start, identity), "beat_lock_not_ready")
    else:
        from .posix_processes import process_alive

        receipt = GENERATION.with_name("worker.json")
        require(receipt.is_file(), "worker_generation_not_ready")
        token, pid, started, seen, queues = json.loads(receipt.read_text())
        require(
            token == identity
            and started
            and process_alive(pid, started)
            and 0 <= monotonic() - seen < 30
            and set(queues) == QUEUES,
            "worker_generation_not_ready",
        )
