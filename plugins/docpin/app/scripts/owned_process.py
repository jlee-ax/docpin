"""Opt-in process ownership for managed launchers; legacy callers stay unchanged.

POSIX returns a Popen for a session-leading guardian. Standard stdio, cwd, env
and pass_fds reach the real child; shell/preexec/custom process groups are not
supported. Default cleanup is under three seconds; grace_seconds=15 allows a
supervised launcher time to stop its sidecars. Windows retains JobObjects.
"""
from __future__ import annotations

import os
from pathlib import Path
import select
import signal
import stat
import subprocess
import sys
import threading
import time

STOP_GRACE_SECONDS = 2.0
GROUP_DRAIN_SECONDS = 0.05
REAP_SECONDS = 0.5
POLL_SECONDS = 0.02


def _release_owner(process: subprocess.Popen, descriptor: int) -> None:
    try:
        process.wait()
    finally:
        os.close(descriptor)


def start_process(command: list[str], *, grace_seconds: float = STOP_GRACE_SECONDS, **kwargs: object) -> subprocess.Popen:
    if os.name == "nt":
        if __package__:
            from . import windows_process
        else:
            import windows_process
        return windows_process.start_process(command, **kwargs)
    if not isinstance(grace_seconds, (int, float)) or not 0 <= grace_seconds <= 15:
        raise ValueError("Owned process termination grace must be between zero and fifteen seconds")
    if (
        not isinstance(command, list) or not command or kwargs.get("shell")
        or kwargs.get("executable") or kwargs.get("preexec_fn")
        or kwargs.get("process_group") not in (None, -1)
    ):
        raise ValueError("Owned processes require a direct argument list and an isolated session")
    inherited = tuple(kwargs.get("pass_fds", ()))
    read_fd, write_fd = os.pipe()
    try:
        os.set_inheritable(read_fd, False)
        os.set_inheritable(write_fd, False)
        kwargs.update(start_new_session=True, close_fds=True, pass_fds=(*inherited, read_fd))
        process = subprocess.Popen(
            [sys.executable, "-B", str(Path(__file__).resolve()), "_guard", str(read_fd),
             ",".join(str(fd) for fd in inherited), str(float(grace_seconds)), *command], **kwargs,
        )
        # A waiter owns the write end even if the caller drops its Popen handle.
        try:
            threading.Thread(target=_release_owner, args=(process, write_fd), daemon=True).start()
        except BaseException:
            os.close(write_fd)
            write_fd = -1
            process.wait(timeout=grace_seconds + GROUP_DRAIN_SECONDS + REAP_SECONDS + 1)
            raise
    except BaseException:
        if write_fd >= 0:
            os.close(write_fd)
        raise
    finally:
        os.close(read_fd)
    return process


def _owner_closed(descriptor: int, timeout: float) -> bool:
    readable, _, _ = select.select([descriptor], [], [], timeout)
    if not readable:
        return False
    # This is a lease, not a command channel; unexpected bytes fail closed too.
    os.read(descriptor, 1)
    return True


def _exited(process: subprocess.Popen) -> bool:
    # WNOWAIT reserves the leader PID until the last owned-group signal is sent.
    return os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None


def _signal_group(process: subprocess.Popen, signum: int) -> None:
    try:
        os.killpg(process.pid, signum)
    except ProcessLookupError:
        pass
    except PermissionError:
        # Darwin returns EPERM for a group containing only its unreaped leader.
        if sys.platform != "darwin" or not _exited(process):
            raise


def _drain(process: subprocess.Popen, signum: int, grace_seconds: float) -> int:
    try:
        _signal_group(process, signum)
        deadline = time.monotonic() + grace_seconds
        while not _exited(process) and time.monotonic() < deadline:
            time.sleep(POLL_SECONDS)
        time.sleep(GROUP_DRAIN_SECONDS)
    finally:
        # A finished leader may still have live descendants. Reap only afterward.
        _signal_group(process, signal.SIGKILL)
    return process.wait(timeout=REAP_SECONDS)


def _guard(descriptor: int, inherited: tuple[int, ...], command: list[str], grace_seconds: float) -> int:
    import fcntl

    try:
        if (not stat.S_ISFIFO(os.fstat(descriptor).st_mode)
                or fcntl.fcntl(descriptor, fcntl.F_GETFL) & os.O_ACCMODE != os.O_RDONLY):
            raise ValueError("Ownership requires a read-only pipe")
        if not hasattr(os, "waitid") or not hasattr(os, "WNOWAIT"):
            raise RuntimeError("Owned processes require POSIX waitid/WNOWAIT")
        os.set_inheritable(descriptor, False)
        os.set_blocking(descriptor, False)
        requested = None

        def interrupted(signum, _frame):
            nonlocal requested
            requested = requested or signum

        signal.signal(signal.SIGTERM, interrupted)
        signal.signal(signal.SIGINT, interrupted)
        signal.signal(signal.SIGCHLD, signal.SIG_DFL)
        if _owner_closed(descriptor, 0):
            return 125
        if requested:
            return -requested
        try:
            process = subprocess.Popen(command, start_new_session=True, pass_fds=inherited, close_fds=True)
        except OSError:
            print("Could not start the owned DocPin process.", file=sys.stderr, flush=True)
            return 127
        try:
            while not requested and not _exited(process):
                if _owner_closed(descriptor, POLL_SECONDS):
                    requested = signal.SIGTERM
        finally:
            result = _drain(process, requested or signal.SIGTERM, grace_seconds)
        return result
    finally:
        os.close(descriptor)


if __name__ == "__main__":
    if os.name == "nt" or len(sys.argv) < 6 or sys.argv[1] != "_guard":
        raise SystemExit("Internal DocPin POSIX process guardian")
    try:
        result = _guard(int(sys.argv[2]), tuple(int(fd) for fd in sys.argv[3].split(",") if fd), sys.argv[5:], float(sys.argv[4]))
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired):
        print("Owned DocPin process cleanup could not be confirmed.", file=sys.stderr, flush=True)
        result = 127
    if result < 0:
        if -result not in (signal.SIGKILL, signal.SIGSTOP):
            signal.signal(-result, signal.SIG_DFL)
        os.kill(os.getpid(), -result)
    raise SystemExit(result)
