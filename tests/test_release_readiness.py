"""A recent pulse from a stopped service must not admit its replacement."""

import os
from datetime import timedelta

import psycopg
import pytest
from accounts.models import ServicePulse
from config import service_health
from config.host_boot import pg_time
from config.host_config import QUEUES, StartupError
from django.db import connection


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("role", ["worker", "beat"])
def test_container_readiness_belongs_to_this_start(tmp_path, monkeypatch, role, request):
    monkeypatch.setattr(service_health, "GENERATION", tmp_path / "generation.json")
    monkeypatch.setenv("AQ_BEAT_PUBLISHER_ID", "0" * 32)
    monkeypatch.setenv("AQ_WORKER_GENERATION", "0" * 32)
    # Match the raw psycopg client used by instance admission (Django's backend
    # installs a different JSONB loader for its own model field conversions).
    cfg = connection.settings_dict
    db = psycopg.connect(
        dbname=cfg["NAME"],
        host=cfg["HOST"],
        port=cfg["PORT"],
        user=cfg["USER"],
        password=cfg["PASSWORD"],
        autocommit=True,
    )
    request.addfinalizer(db.close)
    with pytest.raises(StartupError, match="generation_not_ready"):
        service_health.check_generation(db, role)
    row = ServicePulse.objects.create(
        component=role,
        instance="worker@local" if role == "worker" else "0" * 32,
        observed_at=pg_time(db) - timedelta(seconds=1),
        subscribed_queues=sorted(QUEUES),
    )
    service_health.start_generation(db, role)
    with pytest.raises(StartupError, match="heartbeat_not_ready"):
        service_health.check_generation(db, role)
    if role == "beat":
        row.instance = os.environ["AQ_BEAT_PUBLISHER_ID"]
    row.observed_at = pg_time(db)
    row.save()
    if role == "worker":
        # Even a new DB pulse from the old, same-named worker cannot admit this process.
        with pytest.raises(StartupError, match="worker_generation_not_ready"):
            service_health.check_generation(db, role)
        with monkeypatch.context() as old_worker:
            old_worker.setenv("AQ_WORKER_GENERATION", "0" * 32)
            service_health.record_worker_heartbeat(QUEUES)
        with pytest.raises(StartupError, match="worker_generation_not_ready"):
            service_health.check_generation(db, role)
        service_health.record_worker_heartbeat(QUEUES)
        service_health.check_generation(db, role)
    else:
        with pytest.raises(StartupError, match="beat_lock_not_ready"):
            service_health.check_generation(db, role)
