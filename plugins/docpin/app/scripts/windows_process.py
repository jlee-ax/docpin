from __future__ import annotations

import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import threading
import weakref

_PROCESSES: weakref.WeakValueDictionary[int, subprocess.Popen] = weakref.WeakValueDictionary()
_LOCK = threading.Lock()

if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    class _BasicLimits(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _ExtendedLimits(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _BasicLimits),
            ("IoInfo", ctypes.c_uint64 * 6),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    for _name, _args, _result in (
        ("CreateJobObjectW", [ctypes.c_void_p, wintypes.LPCWSTR], wintypes.HANDLE),
        ("SetInformationJobObject", [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD], wintypes.BOOL),
        ("AssignProcessToJobObject", [wintypes.HANDLE, wintypes.HANDLE], wintypes.BOOL),
        ("GetCurrentProcess", [], wintypes.HANDLE),
        ("OpenProcess", [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE),
        ("CloseHandle", [wintypes.HANDLE], wintypes.BOOL),
        ("WaitForSingleObject", [wintypes.HANDLE, wintypes.DWORD], wintypes.DWORD),
        ("ExitProcess", [wintypes.UINT], None),
    ):
        _function = getattr(_kernel, _name)
        _function.argtypes = _args
        _function.restype = _result


def start_process(command: list[str], **kwargs: object) -> subprocess.Popen:
    if os.name != "nt":
        return subprocess.Popen(command, **kwargs)
    if not isinstance(command, list) or not command or kwargs.get("shell") or kwargs.get("executable"):
        raise ValueError("Managed processes require a direct argument list")
    environment = dict(os.environ if kwargs.get("env") is None else kwargs["env"])
    environment["PYTHONUTF8"] = "1"
    environment["PYTHONIOENCODING"] = "utf-8"
    kwargs["env"] = environment
    if kwargs.get("text") or kwargs.get("universal_newlines"):
        kwargs.setdefault("encoding", "utf-8")
    kwargs.pop("start_new_session", None)
    # An explicit handle allowlist otherwise drops redirected stdio in detached launches.
    for stream, descriptor in (("stdin", 0), ("stdout", 1), ("stderr", 2)):
        if kwargs.get(stream) is None:
            try:
                os.fstat(descriptor)
            except OSError:
                kwargs[stream] = subprocess.DEVNULL
            else:
                kwargs[stream] = descriptor
    startup = kwargs.pop("startupinfo", None) or subprocess.STARTUPINFO()
    # The inherited handle identifies this exact owner, not a reusable PID.
    parent = _kernel.OpenProcess(0x00100000, True, os.getpid())  # SYNCHRONIZE only
    if not parent:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        attributes = dict(startup.lpAttributeList or {})
        attributes["handle_list"] = [*attributes.get("handle_list", []), parent]
        startup.lpAttributeList = attributes
        kwargs["startupinfo"] = startup
        kwargs["close_fds"] = True
        kwargs["creationflags"] = int(kwargs.get("creationflags", 0)) | subprocess.CREATE_NEW_PROCESS_GROUP
        process = subprocess.Popen(
            [sys.executable, "-B", str(Path(__file__).resolve()), str(parent), *command], **kwargs,
        )
    finally:
        _kernel.CloseHandle(parent)
    with _LOCK:
        _PROCESSES[process.pid] = process
    return process


def process_exists(pid: int) -> bool:
    with _LOCK:
        process = _PROCESSES.get(pid)
    return process is not None and process.poll() is None


def request_stop(pid: int) -> None:
    with _LOCK:
        process = _PROCESSES.get(pid)
    if process is not None and process.poll() is None:
        try:
            process.send_signal(signal.CTRL_BREAK_EVENT)
        except OSError:
            pass  # The bounded stop path still kills the owned supervisor.


def stop_process(process: subprocess.Popen, grace_seconds: float, reap_seconds: float) -> bool:
    if grace_seconds > 0:
        request_stop(process.pid)
        try:
            process.wait(timeout=grace_seconds)
            return True
        except subprocess.TimeoutExpired:
            pass
    if process.poll() is None:
        try:
            process.kill()
        except OSError:
            if process.poll() is None:
                return False
    try:
        process.wait(timeout=reap_seconds)
        return True
    except subprocess.TimeoutExpired:
        return False


def _direct_command(command: list[str]) -> list[str]:
    if Path(command[0]).name.lower() not in {"npm", "npm.cmd", "npx", "npx.cmd"}:
        return command
    executable = shutil.which(command[0])
    if not executable:
        raise FileNotFoundError("Node.js npm executable is unavailable")
    if Path(executable).suffix.lower() == ".exe":
        return [executable, *command[1:]]
    directory = Path(executable).resolve().parent
    name = Path(command[0]).stem.lower()
    entry = directory / "node_modules" / "npm" / "bin" / f"{name}-cli.js"
    node = str(directory / "node.exe") if (directory / "node.exe").is_file() else shutil.which("node")
    if not entry.is_file() or not node:
        raise FileNotFoundError("Node.js npm CLI entrypoint is unavailable")
    # Do not send user questions through cmd.exe / shell quoting.
    return [node, str(entry), *command[1:]]


def join_kill_on_close_job() -> int:
    job = _kernel.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    limits = _ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not _kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
        error = ctypes.WinError(ctypes.get_last_error())
        _kernel.CloseHandle(job)
        raise error
    if not _kernel.AssignProcessToJobObject(job, _kernel.GetCurrentProcess()):
        error = ctypes.WinError(ctypes.get_last_error())
        _kernel.CloseHandle(job)
        raise error
    return job


def _supervise(parent: int, command: list[str]) -> None:
    join_kill_on_close_job()

    def owner_exit() -> None:
        _kernel.WaitForSingleObject(parent, 0xFFFFFFFF)
        os._exit(125)

    # No real child may start before membership and owner observation exist.
    threading.Thread(target=owner_exit, daemon=True).start()
    signal.signal(signal.SIGBREAK, lambda *_: None)
    try:
        process = subprocess.Popen(_direct_command(command))
        result = process.wait()
    except OSError:
        print("Could not start the managed DocPin process.", file=sys.stderr, flush=True)
        result = 127
    # ExitProcess closes this non-inherited job handle, including on forced exit.
    # Explicit CloseHandle here would kill this supervisor before its exit code.
    # Windows child exit codes are unsigned DWORDs, not Python's signed C int.
    _kernel.ExitProcess(result)


if __name__ == "__main__":
    if os.name != "nt" or len(sys.argv) < 3:
        raise SystemExit("Internal Windows process supervisor")
    _supervise(int(sys.argv[1]), sys.argv[2:])
