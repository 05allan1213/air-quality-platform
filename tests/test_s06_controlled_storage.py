"""V12: verify file disposition against the recorded private storage generation."""

import errno
import fcntl
import os
from datetime import timedelta

import pytest
from observations import controlled_storage, history
from observations.models import StagedInput
from observations.policy import clock
from s02_support import create_product, observe_db

pytestmark = pytest.mark.django_db(transaction=True)
PAYLOAD = b"self-authored F file for disposition"


@pytest.fixture
def staged_file(django_user_model, tmp_path, settings):
    root = tmp_path / "stage"
    root.mkdir(mode=0o700)
    settings.S02_STAGE_DIR = str(root)
    user = django_user_model.objects.create_user("F-file-owner")
    product = create_product("F-controlled-file")
    now = clock()
    stage = StagedInput.objects.create(
        owner=user,
        product=product,
        created_at=now - timedelta(minutes=1),
        expires_at=now + timedelta(minutes=1),
        state="claimed",
        volume_generation=controlled_storage.register_volume(root),
    )
    path = root / str(stage.pk)
    path.write_bytes(PAYLOAD)
    path.chmod(0o600)
    return stage, path


def stage_state(stage):
    with observe_db() as db:
        return db.execute(
            "SELECT state FROM observations_stagedinput WHERE id=%s", [stage.pk]
        ).fetchone()[0]


def expire(stage):
    StagedInput.objects.filter(pk=stage.pk).update(expires_at=clock())


def test_swapped_private_root_never_proves_absence(staged_file, tmp_path):
    stage, path = staged_file
    root = path.parent
    detached = root.rename(tmp_path / "detached")
    root.mkdir(mode=0o700)
    assert controlled_storage.register_volume(root) != stage.volume_generation
    # A valid-looking file with the same name on the replacement root is not the input.
    path.write_bytes(b"independent F fixture")
    path.chmod(0o600)
    with pytest.raises(OSError, match="storage_generation_mismatch"):
        history.inspect_input(stage)
    path.unlink()
    expire(stage)
    with pytest.raises(OSError, match="stage_cleanup_pending"):
        history.expire_stages()
    assert stage_state(stage) == "cleanup_pending"
    assert (detached / path.name).read_bytes() == PAYLOAD
    root.rmdir()
    detached.rename(root)
    history.expire_stages()
    assert stage_state(stage) == "cleared"
    assert not path.exists()


def test_unlink_sync_failure_requires_directory_sync_on_missing_retry(staged_file, monkeypatch):
    stage, path = staged_file
    expire(stage)
    sync = os.fsync
    synced_absence = []

    def fail_sync(fd):
        assert os.path.samestat(os.fstat(fd), path.parent.stat())
        assert not path.exists()
        assert stage_state(stage) == "cleanup_pending"
        raise OSError(errno.EIO, "injected directory fsync failure")

    monkeypatch.setattr(controlled_storage.os, "fsync", fail_sync)
    for _ in range(2):
        with pytest.raises(OSError, match="stage_cleanup_pending"):
            history.expire_stages()
        assert stage_state(stage) == "cleanup_pending"
        assert not path.exists()

    def audit_sync(fd):
        assert os.path.samestat(os.fstat(fd), path.parent.stat())
        synced_absence.append(not path.exists())
        sync(fd)

    monkeypatch.setattr(controlled_storage.os, "fsync", audit_sync)
    history.expire_stages()
    completed = stage_state(stage)
    assert synced_absence == [True]
    assert completed == "cleared"
    history.expire_stages()
    assert stage_state(stage) == completed
    assert synced_absence == [True]


def test_legacy_unbound_file_stays_pending(staged_file):
    stage, path = staged_file
    expire(stage)
    StagedInput.objects.filter(pk=stage.pk).update(volume_generation=None)
    with pytest.raises(OSError, match="stage_cleanup_pending"):
        history.expire_stages()
    assert stage_state(stage) == "cleanup_pending"
    assert path.read_bytes() == PAYLOAD


def test_stage_expiry_runs_without_reconciling_observations(staged_file):
    stage, path = staged_file
    history.expire_stages()
    assert path.is_file()
    expire(stage)
    history.expire_stages()
    stage.refresh_from_db()
    assert stage.state == "cleared" and not path.exists()


def test_one_unavailable_file_does_not_starve_later_expirations(staged_file):
    stage, path = staged_file
    expire(stage)
    StagedInput.objects.filter(pk=stage.pk).update(volume_generation=None)
    later = StagedInput.objects.create(
        owner=stage.owner,
        product=stage.product,
        created_at=stage.created_at,
        expires_at=clock(),
        state="ready",
        volume_generation=stage.volume_generation,
    )
    later_path = path.parent / str(later.pk)
    later_path.write_bytes(PAYLOAD)
    later_path.chmod(0o600)
    with pytest.raises(OSError, match="stage_cleanup_pending"):
        history.expire_stages(batch_size=1)
    later.refresh_from_db()
    assert later.state == "cleared" and not later_path.exists()
    assert path.is_file() and stage_state(stage) == "cleanup_pending"


def test_expired_stage_waits_for_open_reader(staged_file):
    stage, path = staged_file
    expire(stage)
    independent = path.parent / "independent-F"
    independent.write_bytes(b"F control")
    with path.open("rb") as reader:
        fcntl.flock(reader.fileno(), fcntl.LOCK_SH)
        with pytest.raises(OSError, match="stage_cleanup_pending"):
            history.expire_stages()
        assert stage_state(stage) == "cleanup_pending"
        assert path.exists() and os.fstat(reader.fileno()).st_nlink == 1
    history.expire_stages()
    history.expire_stages()
    assert stage_state(stage) == "cleared" and not path.exists()
    assert independent.read_bytes() == b"F control"
