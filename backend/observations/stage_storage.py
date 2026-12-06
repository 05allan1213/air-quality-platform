"""Private, generation-bound storage for incoming history archives."""

import os
import stat
from contextlib import contextmanager
from pathlib import Path

from django.conf import settings

from .controlled_storage import bound_directory, directory, register_volume, unlink_from
from .import_uci import MAX_ARCHIVE_BYTES


def private_dir():
    path = Path(settings.S02_STAGE_DIR)
    st = path.lstat()
    if (
        path.resolve(strict=True) != path
        or not stat.S_ISDIR(st.st_mode)
        or st.st_uid != os.geteuid()
        or st.st_mode & 0o077
    ):
        raise OSError("stage_directory_unavailable")
    if str(path) == "/run/s02-history" or getattr(settings, "S02_STAGE_REQUIRE_VOLATILE", False):
        with directory(path) as fd:
            mounts = Path("/proc/self/mountinfo").read_text().splitlines()
            mount_id = next(
                line.split()[1]
                for line in Path(f"/proc/self/fdinfo/{fd}").read_text().splitlines()
                if line.startswith("mnt_id:")
            )
            mount = next((line.split() for line in mounts if line.split()[0] == mount_id), [])
            escaped = str(path).replace("\\", "\\134").replace(" ", "\\040")
            flags = set(mount[5].split(",")) if mount else set()
            if (
                not mount
                or mount[3] != "/"
                or mount[4] != escaped
                or mount[mount.index("-") + 1] != "tmpfs"
                or not {"rw", "nosuid", "nodev", "noexec"} <= flags
            ):
                raise OSError("stage_mount_unavailable")
            fs = os.fstatvfs(fd)
            capacity = fs.f_blocks * fs.f_frsize
            if not MAX_ARCHIVE_BYTES <= capacity <= 32 * 1024**2:
                raise OSError("stage_capacity_unavailable")
    return path


def generation():
    if os.name == "nt":
        from .windows_stage import request

        return request(b"G")
    return register_volume(private_dir())


def put(stage, data):
    if os.name == "nt":
        from .windows_stage import request

        request(b"P", stage, data)
        return
    with bound_directory(private_dir(), stage.volume_generation) as directory_fd:
        fd = os.open(
            str(stage.pk),
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
            dir_fd=directory_fd,
        )
        with os.fdopen(fd, "wb") as out:
            out.write(data)


@contextmanager
def staged_stream(stage):
    if os.name == "nt":
        from .windows_stage import read

        with read(stage) as stream:
            yield stream
        return
    import fcntl

    from .policy import Denied

    with bound_directory(private_dir(), stage.volume_generation) as directory_fd:
        fd = os.open(
            str(stage.pk), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd
        )
        with os.fdopen(fd, "rb") as stream:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            st = os.fstat(fd)
            if (
                not stat.S_ISREG(st.st_mode)
                or st.st_nlink != 1
                or st.st_uid != os.geteuid()
                or st.st_mode & 0o077
            ):
                raise Denied("invalid_stage")
            yield stream


def clear_stage(stage):
    if os.name == "nt":
        from .windows_stage import request

        request(b"C", stage)
    else:
        with bound_directory(private_dir(), stage.volume_generation) as fd:
            unlink_from(fd, str(stage.pk))
    stage.state = "cleared"
    stage.save(update_fields=["state"])
