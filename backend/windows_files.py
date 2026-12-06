"""Open a file on a fixed local Windows volume without traversing reparse points.

CreateFile's OPEN_REPARSE_POINT covers only the leaf. NtCreateFile with
OBJ_DONT_REPARSE covers every component in one kernel name lookup.
"""

import ctypes as C
import re
from ctypes import wintypes as W
from pathlib import Path

import pywintypes
import win32con
import win32file
from runtime_files import StartupError, require, windows_private_attributes


class UnicodeString(C.Structure):
    _fields_ = [("length", W.USHORT), ("maximum", W.USHORT), ("buffer", W.LPWSTR)]


class ObjectAttributes(C.Structure):
    _fields_ = [
        ("length", W.ULONG),
        ("root", W.HANDLE),
        ("name", C.POINTER(UnicodeString)),
        ("flags", W.ULONG),
        ("security", C.c_void_p),
        ("quality", C.c_void_p),
    ]


class IoStatus(C.Structure):
    _fields_ = [("status", C.c_void_p), ("information", C.c_size_t)]


_nt = C.WinDLL("ntdll")
_create = _nt.NtCreateFile
_create.argtypes = [
    C.POINTER(W.HANDLE),
    W.DWORD,
    C.POINTER(ObjectAttributes),
    C.POINTER(IoStatus),
    C.c_void_p,
    W.ULONG,
    W.ULONG,
    W.ULONG,
    W.ULONG,
    C.c_void_p,
    W.ULONG,
]
_create.restype = W.LONG
_nt.RtlNtStatusToDosError.argtypes = [W.LONG]
_nt.RtlNtStatusToDosError.restype = W.ULONG


def open_local(path, *, create=False):
    path = Path(path).absolute()
    require(
        re.fullmatch(r"[A-Za-z]:", path.drive)
        and path.root
        and len(path.parts) > 1
        and all(
            part not in {".", ".."} and ":" not in part and "\x00" not in part
            for part in path.parts[1:]
        ),
        "local_fixed_drive_required",
    )
    # Use the verified NT device directly: a DOS drive remap cannot redirect this open.
    device = win32file.QueryDosDevice(path.drive).split("\x00", 1)[0]
    require(
        re.fullmatch(r"\\Device\\HarddiskVolume[0-9]+", device, re.I)
        and win32file.GetDriveType(path.anchor) == win32file.DRIVE_FIXED,
        "local_fixed_drive_required",
    )
    name = device + "\\" + "\\".join(path.parts[1:])
    length = len(name.encode("utf-16-le"))
    require(length <= 65532, "local_path_too_long")
    buffer = C.create_unicode_buffer(name)
    text = UnicodeString(length, length + 2, C.cast(buffer, W.LPWSTR))
    sd = (
        C.create_string_buffer(bytes(windows_private_attributes().SECURITY_DESCRIPTOR))
        if create
        else None
    )
    attrs = ObjectAttributes(
        C.sizeof(ObjectAttributes),
        None,
        C.pointer(text),
        0x40 | 0x1000,
        C.cast(sd, C.c_void_p),
        None,
    )  # CASE_INSENSITIVE | DONT_REPARSE
    handle, ios = W.HANDLE(), IoStatus()
    status = _create(
        C.byref(handle),
        (win32con.GENERIC_WRITE if create else win32con.GENERIC_READ) | win32con.SYNCHRONIZE,
        C.byref(attrs),
        C.byref(ios),
        None,
        win32con.FILE_ATTRIBUTE_NORMAL,
        0 if create else win32con.FILE_SHARE_READ,
        2 if create else 1,  # FILE_CREATE / FILE_OPEN
        0x20 | 0x40,
        None,
        0,
    )  # SYNCHRONOUS_IO_NONALERT | NON_DIRECTORY_FILE
    if status < 0:
        if status & 0xFFFFFFFF == 0xC000050B:  # STATUS_REPARSE_POINT_ENCOUNTERED
            raise StartupError("redirected_private_path")
        error = _nt.RtlNtStatusToDosError(status)
        if create and error in (80, 183):
            raise FileExistsError
        raise C.WinError(error)
    return pywintypes.HANDLE(handle.value)
