"""Bounded local IPC for the product worker. Payloads are always byte strings."""
from multiprocessing.connection import answer_challenge, deliver_challenge
import os
from pathlib import Path
import re
import select
import socket
import stat
import struct
import time


class _Deadline:
    def __init__(self, conn):
        self.conn = conn
        self.expires = time.monotonic() + 5

    def send_bytes(self, data):
        self.conn.send_bytes(data)

    def recv_bytes(self, limit):
        if not self.conn.poll(max(0, self.expires - time.monotonic())):
            raise TimeoutError("Worker authentication timed out")
        return self.conn.recv_bytes(limit)


def authenticate(conn, key, *, server):
    timed = _Deadline(conn)
    if server:
        deliver_challenge(timed, key)
        answer_challenge(timed, key)
    else:
        answer_challenge(timed, key)
        deliver_challenge(timed, key)


class SocketConnection:
    """The short-frame multiprocessing byte protocol with a deadline for partial frames."""
    def __init__(self, sock):
        self.socket = sock

    def close(self):
        self.socket.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def poll(self, timeout):
        return bool(select.select([self.socket], [], [], timeout)[0])

    def send_bytes(self, data):
        self.socket.settimeout(5)
        self.socket.sendall(struct.pack("!I", len(data)) + data)

    def recv_bytes(self, limit):
        # A render can take minutes. Once a frame starts it must finish promptly.
        if not self.poll(24 * 3600):
            raise TimeoutError("Worker result expired")
        deadline = time.monotonic() + 5

        def read(size):
            data = bytearray()
            while len(data) < size:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Incomplete worker message")
                self.socket.settimeout(remaining)
                chunk = self.socket.recv(size - len(data))
                if not chunk:
                    raise EOFError
                data.extend(chunk)
            return data

        size, = struct.unpack("!I", read(4))
        if size > limit:
            raise ValueError("Worker message exceeds the size limit")
        return bytes(read(size))


class UnixListener:
    def __init__(self, address):
        import fcntl
        path = Path(address)
        parent = path.parent.stat()
        if parent.st_uid != os.geteuid() or parent.st_mode & 0o022:
            raise ValueError("Use a service-owned worker socket directory without group or public write access")
        self.guard = path.with_suffix(".broker-lock").open("a+b")
        self.socket = socket.socket(socket.AF_UNIX)
        try:
            fcntl.flock(self.guard.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            if path.is_symlink() or (path.exists() and not stat.S_ISSOCK(path.stat().st_mode)):
                raise ValueError("Unexpected file at the worker socket address")
            path.unlink(missing_ok=True)
            self.socket.bind(address)
            os.chmod(address, 0o660)
            self.socket.listen(16)
        except BaseException:
            self.socket.close()
            self.guard.close()
            raise
        self.path = path

    def accept(self):
        conn, _ = self.socket.accept()
        return SocketConnection(conn)

    def close(self):
        if not self.guard.closed:
            self.socket.close()
            self.path.unlink(missing_ok=True)
            self.guard.close()


if os.name == "nt":
    import _winapi
    import ctypes
    from ctypes import wintypes
    from multiprocessing.connection import PipeListener, PipeConnection

    class SecurityAttributes(ctypes.Structure):
        _fields_ = [("length", wintypes.DWORD), ("descriptor", wintypes.LPVOID), ("inherit", wintypes.BOOL)]

    # Read/write file and attribute rights, excluding FILE_CREATE_PIPE_INSTANCE (0x4).
    WORKER_ACCESS = 0x0012019B

    class WindowsListener(PipeListener):
        def _new_handle(self, first=False):
            worker_sid = os.environ.get("STUDIO_WORKER_SID")
            descriptor = "D:P(A;;GA;;;OW)(A;;GA;;;SY)(A;;GA;;;BA)"
            if worker_sid:
                if not re.fullmatch(r"S-1-(?:[0-9]+-){0,14}[0-9]+", worker_sid):
                    raise ValueError("STUDIO_WORKER_SID must be a Windows SID")
                descriptor += f"(A;;0x{WORKER_ACCESS:x};;;{worker_sid})"
            advapi = ctypes.WinDLL("advapi32", use_last_error=True)
            convert = advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW
            convert.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(wintypes.LPVOID),
                                ctypes.POINTER(wintypes.DWORD)]
            raw = wintypes.LPVOID()
            if not convert(descriptor, 1, ctypes.byref(raw), None):
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                attrs = SecurityAttributes(ctypes.sizeof(SecurityAttributes), raw, False)
                flags = _winapi.PIPE_ACCESS_DUPLEX | _winapi.FILE_FLAG_OVERLAPPED
                if first:
                    flags |= _winapi.FILE_FLAG_FIRST_PIPE_INSTANCE
                # PIPE_REJECT_REMOTE_CLIENTS restricts all callers to this machine.
                return _winapi.CreateNamedPipe(self._address, flags, _winapi.PIPE_TYPE_MESSAGE |
                    _winapi.PIPE_READMODE_MESSAGE | 0x8, _winapi.PIPE_UNLIMITED_INSTANCES,
                    65536, 65536, 5000, ctypes.addressof(attrs))
            finally:
                ctypes.windll.kernel32.LocalFree(raw)

    def windows_client(address):
        _winapi.WaitNamedPipe(address, 5000)
        # Identification level prevents a pipe server from impersonating the worker.
        handle = _winapi.CreateFile(address, WORKER_ACCESS, 0, 0, _winapi.OPEN_EXISTING,
                                    _winapi.FILE_FLAG_OVERLAPPED | 0x00110000, 0)
        try:
            _winapi.SetNamedPipeHandleState(handle, _winapi.PIPE_READMODE_MESSAGE, None, None)
            return PipeConnection(handle)
        except BaseException:
            _winapi.CloseHandle(handle)
            raise


def listener(address):
    if os.name == "nt":
        return WindowsListener(address)
    return UnixListener(address)


def connection(address, key):
    if os.name == "nt":
        conn = windows_client(address)
    else:
        sock = socket.socket(socket.AF_UNIX)
        try:
            sock.settimeout(5)
            sock.connect(address)
        except BaseException:
            sock.close()
            raise
        conn = SocketConnection(sock)
    try:
        authenticate(conn, key, server=False)
        return conn
    except BaseException:
        conn.close()
        raise
