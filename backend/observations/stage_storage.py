"""Private, generation-bound storage for incoming history archives."""

import os
import stat
from pathlib import Path

from django.conf import settings

from .controlled_storage import bound_directory, directory, unlink_from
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


def clear_stage(stage):
    with bound_directory(private_dir(), stage.volume_generation) as fd:
        unlink_from(fd, str(stage.pk))
    stage.state = "cleared"
    stage.save(update_fields=["state"])
