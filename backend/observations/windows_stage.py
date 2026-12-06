"""Windows Worker-owned volatile H storage. No archive bytes in files, PG or Redis.

The local named pipe accepts only bounded upload/delete operations (never pickle or
read-back). A persistent DPAPI-protected volume identity binds receipts to this machine
AND Windows account. The first pipe instance admits a single owner across logon sessions.
"""

import _winapi
import base64
import io
import os
import secrets
from contextlib import contextmanager
from hashlib import sha256
from multiprocessing import AuthenticationError
from multiprocessing.connection import (
    PipeConnection,
    PipeListener,
    answer_challenge,
    deliver_challenge,
)
from pathlib import Path
from threading import Lock, Thread
from time import monotonic
from uuid import UUID, uuid4

import pywintypes
import win32con
import win32crypt
import win32file
import win32pipe
from runtime_files import create_private, private_root, private_text, windows_private_attributes

from .import_uci import MAX_ARCHIVE_BYTES

_CAPACITY = 32 * 1024**2
_owner = None


def identity(*, create=False):
    root = private_root(Path(os.environ["AQ_HOST_ROOT"]))
    instance = os.environ["AQ_INSTANCE_ID"].encode("ascii")
    address = r"\\.\pipe\airquality-history-" + sha256(instance).hexdigest()
    marker = root / "history.volume"
    try:
        if create and not marker.exists():
            value = uuid4().bytes + secrets.token_bytes(32)
            # UI_FORBIDDEN (1); inner LOCAL_MACHINE (4) also prevents roaming-profile copies.
            inner = win32crypt.CryptProtectData(value, "air-quality", instance, None, None, 5)
            outer = win32crypt.CryptProtectData(inner, "air-quality", instance, None, None, 1)
            try:
                create_private(marker, base64.b64encode(outer).decode("ascii"))
            except FileExistsError:
                pass
        outer = base64.b64decode(private_text(marker), validate=True)
        inner = win32crypt.CryptUnprotectData(outer, instance, None, None, 1)[1]
        value = win32crypt.CryptUnprotectData(inner, instance, None, None, 1)[1]
        if len(value) != 48:
            raise ValueError
        return address, UUID(bytes=value[:16]), value[16:]
    except (ValueError, pywintypes.error, RuntimeError) as exc:
        raise OSError(
            "history_volume_unavailable: use the original private directory and Windows account"
        ) from exc


class LocalListener(PipeListener):
    """Use CPython 3.13's overlapped message-pipe framing, with a restricted Win32 endpoint."""

    def _new_handle(self, first=False):
        # REJECT_REMOTE_CLIENTS=8; FIRST_PIPE_INSTANCE=0x80000. No routable upload service.
        return win32pipe.CreateNamedPipe(
            self._address,
            win32pipe.PIPE_ACCESS_DUPLEX
            | win32file.FILE_FLAG_OVERLAPPED
            | (0x80000 if first else 0),
            win32pipe.PIPE_TYPE_MESSAGE | win32pipe.PIPE_READMODE_MESSAGE | 8,
            2,
            65536,
            65536,
            5000,
            windows_private_attributes(),
        ).Detach()


_PIPE_TIMEOUT = 10


class Exchange:
    """One deadline for the challenge, command, complete message and response."""

    def __init__(self, pipe, deadline):
        self.pipe, self.deadline = pipe, deadline

    def remaining(self):
        seconds = self.deadline - monotonic()
        if seconds <= 0:
            raise TimeoutError("history_pipe_timeout")
        return seconds

    def recv_bytes(self, limit):
        if not self.pipe.poll(self.remaining()):
            raise TimeoutError("history_pipe_timeout")
        # On message-mode pipes one WriteFile is one message; the reader validates
        # its full size before allocating any continuation buffer.
        return self.pipe.recv_bytes(limit)

    def send_bytes(self, data):
        millis = max(1, int(self.remaining() * 1000))
        op, err = _winapi.WriteFile(self.pipe.fileno(), data, overlapped=True)
        try:
            if (
                err == _winapi.ERROR_IO_PENDING
                and _winapi.WaitForSingleObject(op.event, millis) != _winapi.WAIT_OBJECT_0
            ):
                raise TimeoutError("history_pipe_timeout")
        finally:
            op.cancel()
            size, err = op.GetOverlappedResult(True)
        if err or size != len(data):
            raise OSError("history_pipe_write_failed")


def client_pipe(address, deadline):
    while True:
        millis = int((deadline - monotonic()) * 1000)
        if millis <= 0:
            raise TimeoutError("history_pipe_busy")
        try:
            _winapi.WaitNamedPipe(address, min(millis, 250))
            # SECURITY_SQOS_PRESENT alone selects SecurityAnonymous: even an
            # unauthenticated first pipe owner cannot impersonate this client.
            handle = _winapi.CreateFile(
                address,
                _winapi.GENERIC_READ | _winapi.GENERIC_WRITE,
                0,
                0,
                _winapi.OPEN_EXISTING,
                _winapi.FILE_FLAG_OVERLAPPED | win32con.SECURITY_SQOS_PRESENT,
                0,
            )
        except OSError as exc:
            if exc.winerror not in {_winapi.ERROR_SEM_TIMEOUT, _winapi.ERROR_PIPE_BUSY}:
                raise
        else:
            pipe = PipeConnection(handle)
            try:
                _winapi.SetNamedPipeHandleState(handle, _winapi.PIPE_READMODE_MESSAGE, None, None)
            except BaseException:
                pipe.close()
                raise
            return pipe


class Store:
    def __init__(self):
        addr, self.volume, self.key = identity(create=True)
        self.listener = LocalListener(addr)
        self.data = {}
        self.reading = set()
        self.lock = Lock()

    def alter(self, op, volume, name, data=None):
        with self.lock:
            if volume != self.volume or name in self.reading:
                raise OSError("storage_generation_changed_or_busy")
            if op == b"C":
                # Explicit reply from the sole live custodian. Losing contact is NOT proof
                # of absence. A crashed predecessor cannot retain process-local archive bytes.
                self.data.pop(name, None)
            elif (
                op == b"P"
                and data
                and len(data) <= MAX_ARCHIVE_BYTES
                and name not in self.data
                and sum(map(len, self.data.values())) + len(data) <= _CAPACITY
            ):
                self.data[name] = data
            else:
                raise OSError("stage_exists_or_capacity_exceeded")

    def serve(self):
        while True:
            try:
                peer = self.listener.accept()
            except Exception:
                # A live Worker without its sole volatile custodian is not ready.
                os._exit(78)
            with peer:
                conn = Exchange(peer, monotonic() + _PIPE_TIMEOUT)
                try:
                    deliver_challenge(conn, self.key)
                    answer_challenge(conn, self.key)
                    command = conn.recv_bytes(33)
                    if command == b"G":
                        conn.send_bytes(self.volume.bytes)
                    elif len(command) == 33 and command[:1] in (b"C", b"P"):
                        self.alter(
                            command[:1],
                            UUID(bytes=command[1:17]),
                            UUID(bytes=command[17:]),
                            conn.recv_bytes(MAX_ARCHIVE_BYTES) if command[:1] == b"P" else None,
                        )
                        conn.send_bytes(b"OK")
                    else:
                        raise OSError("invalid_stage_operation")
                except (AuthenticationError, EOFError, OSError, ValueError):
                    try:
                        conn.send_bytes(b"NO")
                    except (EOFError, OSError):
                        pass


def start():
    global _owner
    _owner = Store()
    Thread(target=_owner.serve, name="private-H-stage", daemon=True).start()


def request(op, stage=None, data=None):
    address, volume, key = identity()
    if stage is not None and stage.volume_generation != volume:
        raise OSError("storage_generation_mismatch")
    if _owner is not None:
        if op != b"G":
            _owner.alter(op, volume, stage.pk, data)
        return volume
    try:
        deadline = monotonic() + _PIPE_TIMEOUT
        with client_pipe(address, deadline) as pipe:
            conn = Exchange(pipe, deadline)
            answer_challenge(conn, key)
            deliver_challenge(conn, key)
            conn.send_bytes(op if stage is None else op + volume.bytes + stage.pk.bytes)
            if op == b"P":
                conn.send_bytes(data)
            if conn.recv_bytes(16) != (volume.bytes if op == b"G" else b"OK"):
                raise OSError("stage_request_refused")
        return volume
    except (AuthenticationError, EOFError, OSError) as exc:
        raise OSError("private_history_worker_unavailable_or_refused") from exc


@contextmanager
def read(stage):
    owner = _owner
    if owner is None or owner.volume != stage.volume_generation:
        raise OSError("storage_generation_mismatch")
    with owner.lock:
        if stage.pk not in owner.data or stage.pk in owner.reading:
            raise OSError("stage_missing_or_busy")
        owner.reading.add(stage.pk)
        data = owner.data[stage.pk]
    try:
        with io.BytesIO(data) as stream:
            yield stream
    finally:
        with owner.lock:
            owner.reading.remove(stage.pk)
