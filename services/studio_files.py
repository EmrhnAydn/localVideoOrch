"""Open a private completed artifact and verify the open handle before delivery."""
import os
from pathlib import Path
import stat


def _windows_path(fd):
    import ctypes
    from ctypes import wintypes
    import msvcrt
    get_path = ctypes.WinDLL("kernel32", use_last_error=True).GetFinalPathNameByHandleW
    get_path.argtypes = (wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD)
    get_path.restype = wintypes.DWORD
    buffer = ctypes.create_unicode_buffer(32768)
    size = get_path(msvcrt.get_osfhandle(fd), buffer, len(buffer), 0)
    if not 0 < size < len(buffer):
        raise OSError("Cannot verify artifact handle")
    return Path(buffer.value.removeprefix("\\\\?\\"))


def private_file(root, path):
    relative = path.relative_to(root)
    if not relative.parts or ".." in relative.parts:
        raise PermissionError("Invalid artifact location")
    if os.name == "nt":
        stream = path.open("rb")
    else:
        flags = os.O_NOFOLLOW | os.O_DIRECTORY | os.O_RDONLY
        directory = os.open(root, flags)
        try:
            for component in relative.parts[:-1]:
                child = os.open(component, flags, dir_fd=directory)
                os.close(directory)
                directory = child
            fd = os.open(relative.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            stream = os.fdopen(fd, "rb")
        finally:
            os.close(directory)
    try:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise PermissionError("Invalid artifact file")
        if os.name == "nt" and _windows_path(stream.fileno()) != path:
            raise PermissionError("Unexpected artifact location")
        return stream
    except BaseException:
        stream.close()
        raise
