from __future__ import annotations

import errno
import os
from pathlib import Path
import stat
from typing import Final

_LOCKFILE_EXCLUSIVE_LOCK: Final = 2
_LOCKFILE_FAIL_IMMEDIATELY: Final = 1
_ERROR_LOCK_VIOLATION: Final = 33

if os.name == "nt":
    import ctypes
    from ctypes import wintypes
    import msvcrt

    class _Overlapped(ctypes.Structure):
        _fields_ = [
            ("Internal", ctypes.c_size_t),
            ("InternalHigh", ctypes.c_size_t),
            ("Offset", wintypes.DWORD),
            ("OffsetHigh", wintypes.DWORD),
            ("hEvent", wintypes.HANDLE),
        ]

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _lock_file = _kernel32.LockFileEx
    _lock_file.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
        wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(_Overlapped),
    ]
    _lock_file.restype = wintypes.BOOL
    _unlock_file = _kernel32.UnlockFileEx
    _unlock_file.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
        wintypes.DWORD, ctypes.POINTER(_Overlapped),
    ]
    _unlock_file.restype = wintypes.BOOL
else:
    import fcntl


def open_lock_file(path: Path) -> int:
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags, 0o600)
    accepted = False
    try:
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(opened, path.lstat()):
            raise OSError(errno.EINVAL, "Lock path must identify the opened regular file")
        accepted = True
        return descriptor
    finally:
        if not accepted:
            os.close(descriptor)


def lock_exclusive(descriptor: int, *, blocking: bool = True) -> None:
    if os.name == "nt":
        position = _Overlapped()
        flags = _LOCKFILE_EXCLUSIVE_LOCK | (0 if blocking else _LOCKFILE_FAIL_IMMEDIATELY)
        if not _lock_file(msvcrt.get_osfhandle(descriptor), flags, 0, 1, 0, ctypes.byref(position)):
            code = ctypes.get_last_error()
            if not blocking and code == _ERROR_LOCK_VIOLATION:
                raise BlockingIOError(errno.EAGAIN, "File lock is held by another owner")
            raise ctypes.WinError(code)
    else:
        fcntl.flock(descriptor, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))


def unlock(descriptor: int) -> None:
    if os.name == "nt":
        position = _Overlapped()
        if not _unlock_file(msvcrt.get_osfhandle(descriptor), 0, 1, 0, ctypes.byref(position)):
            raise ctypes.WinError(ctypes.get_last_error())
    else:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
