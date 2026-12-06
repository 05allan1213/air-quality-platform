"""Private native settings. Values are UTF-8 literals, never shell/dotenv expressions."""

import os
import re
import secrets
import stat
from contextlib import contextmanager
from pathlib import Path


class StartupError(RuntimeError):
    """An operator-facing diagnostic, never containing a DSN or password."""


def require(condition, reason):
    if not condition:
        raise StartupError(reason)


def _windows_private(path=None, *, handle=None):
    import win32api
    import win32con
    import win32security as sec

    token = sec.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    try:
        me = sec.GetTokenInformation(token, sec.TokenUser)[0]
    finally:
        token.Close()
    flags = sec.OWNER_SECURITY_INFORMATION | sec.DACL_SECURITY_INFORMATION
    sd = (
        sec.GetSecurityInfo(handle, sec.SE_FILE_OBJECT, flags)
        if handle is not None
        else sec.GetFileSecurity(str(path), flags)
    )
    trusted = (
        me,
        sec.CreateWellKnownSid(sec.WinLocalSystemSid),
        sec.CreateWellKnownSid(sec.WinBuiltinAdministratorsSid),
    )
    acl = sd.GetSecurityDescriptorDacl()
    require(
        sd.GetSecurityDescriptorOwner() in trusted and acl is not None,
        "unsafe_windows_owner_or_acl",
    )
    # OWNER RIGHTS refers to the verified owner above (Python 3.13 mkdir(0700)).
    readers = (*trusted, sec.ConvertStringSidToSid("S-1-3-4"))
    for i in range(acl.GetAceCount()):
        (kind, flags), mask, *fields = acl.GetAce(i)
        if flags & win32con.INHERIT_ONLY_ACE or kind == sec.ACCESS_DENIED_ACE_TYPE:
            continue
        require(
            kind == sec.ACCESS_ALLOWED_ACE_TYPE and (not mask or fields[-1] in readers),
            "unsafe_windows_acl: use a private directory under your Windows user profile",
        )


def windows_private_attributes():
    import pywintypes
    import win32api
    import win32con
    import win32security as sec

    token = sec.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    try:
        sid = sec.ConvertSidToStringSid(sec.GetTokenInformation(token, sec.TokenUser)[0])
    finally:
        token.Close()
    sa = pywintypes.SECURITY_ATTRIBUTES()
    sa.bInheritHandle = False
    sa.SECURITY_DESCRIPTOR = sec.ConvertStringSecurityDescriptorToSecurityDescriptor(
        f"D:P(A;;GA;;;{sid})(A;;GA;;;SY)(A;;GA;;;BA)", 1
    )
    return sa


def local_path(path):
    path = Path(path).absolute()
    if os.name == "nt":
        import win32file

        # Reject UNC, devices and mapped network drives *before* resolving/statting a path.
        require(
            re.fullmatch(r"[A-Za-z]:", path.drive)
            and win32file.GetDriveType(path.anchor) == win32file.DRIVE_FIXED
            and ".." not in path.parts,
            "local_fixed_drive_required",
        )
        # Never descend through a junction to inspect a child on a remote volume.
        for p in (*reversed(path.parents), path):
            try:
                attrs = p.lstat().st_file_attributes
            except FileNotFoundError:
                break
            require(not (attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT), "redirected_private_path")
    require(path == path.resolve(), "redirected_private_path")
    return path


def private_root(path):
    path = local_path(path)
    require(path.is_dir(), "private_directory_missing: create it with scripts/configure.py")
    if os.name == "nt":
        _windows_private(path)
    else:
        info = path.stat()
        require(
            info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o700,
            "unsafe_private_directory: owner-only 0700 required",
        )
    return path


@contextmanager
def local_binary(path, limit, *, private=False):
    if os.name == "nt":
        import msvcrt

        import win32con
        import win32file
        from windows_files import open_local

        path = Path(path).absolute()
        handle = open_local(path)
        try:
            info = win32file.GetFileInformationByHandle(handle)
            final = win32file.GetFinalPathNameByHandle(handle, 0)
            require(
                Path(final.removeprefix("\\\\?\\")) == path
                and not info[0]
                & (stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_DIRECTORY)
                and info[7] == 1
                and win32file.GetFileType(handle) == win32con.FILE_TYPE_DISK,
                "unsafe_private_file",
            )
            if private:
                _windows_private(handle=handle)
            fd = msvcrt.open_osfhandle(handle.Detach(), os.O_RDONLY | os.O_BINARY)
        finally:
            handle.Close()
    else:
        path = local_path(path)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(source.fileno())
        require(
            stat.S_ISREG(info.st_mode)
            and info.st_nlink == 1
            and info.st_size <= limit
            and (os.name == "nt" or os.path.samestat(info, path.stat())),
            "unsafe_private_file",
        )
        if private and os.name != "nt":
            require(
                info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o600,
                "unsafe_private_file: owner-only 0600 required",
            )
        yield source


def private_binary(path, limit):
    with local_binary(path, limit, private=True) as source:
        data = source.read(limit + 1)
        require(len(data) <= limit, "private_file_too_large")
        return data


def private_text(path):
    path = local_path(path)
    private_root(path.parent)
    try:
        return private_binary(path, 16384).decode("utf-8-sig")
    except (OSError, UnicodeError):
        raise StartupError(
            "private_file_unavailable: check path, encoding and permissions"
        ) from None


def config_file(path, allowed):
    values = {}
    for index, line in enumerate(private_text(path).splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, value = line.partition("=")
        require(
            sep
            and key in allowed
            and key not in values
            and not re.search(r"[\x00-\x1f\x7f]", value),
            f"invalid_config_line_{index}",
        )
        values[key] = value
    return values


def create_private(path, text):
    if os.name == "nt":
        import msvcrt

        from windows_files import open_local

        handle = open_local(path, create=True)
        fd = msvcrt.open_osfhandle(handle.Detach(), os.O_WRONLY | os.O_BINARY)
    else:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())


def instance_id(root, configured="", *, create=False):
    path = root / "instance.id"
    if not path.exists():
        if not create:
            require(configured, "instance_not_initialized: run python main.py init --claim-empty")
            return configured
        try:
            create_private(path, (configured or "aq-" + secrets.token_hex(12)) + "\n")
        except FileExistsError:
            pass
    value = private_text(path).rstrip("\r\n")
    require(
        re.fullmatch(r"[a-z0-9][a-z0-9-]{7,62}", value) and configured in ("", value),
        "instance_identity_mismatch: reuse the original private directory",
    )
    return value
