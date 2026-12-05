"""A process and everything it starts, stopped as one, on every OS.

POSIX: the process leads a new session, so its group is signalled (SIGTERM, then SIGKILL)
and anything left in the group is killed even after a normal exit. Windows: the process
starts suspended, joins a Job Object, then resumes, so every descendant is in the job
from its first instruction and ``TerminateJobObject`` stops them all, including a child
left behind by a parent that already exited, which ``taskkill /T`` misses. If the job
can't be set up, ``taskkill /T /F`` is the fallback.
"""

import os
import signal
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import IO, Any

STOP_WAIT_S = 5.0


class ProcessTree:
    """``Popen(argv)`` in its own group (POSIX) or job (Windows); ``stop`` ends them all."""

    def __init__(
        self,
        argv: Sequence[str],
        *,
        cwd: Path,
        env: Mapping[str, str],
        stdout: int | IO[Any],
        stderr: int | IO[Any],
    ) -> None:
        options: dict[str, Any] = {}
        if sys.platform != "win32":
            options["start_new_session"] = True
        else:
            options["creationflags"] = _CREATE_SUSPENDED
        self.proc = subprocess.Popen(  # noqa: S603 - argument list, no shell
            list(argv),
            cwd=cwd,
            env=dict(env),
            stdin=subprocess.DEVNULL,
            stdout=stdout,
            stderr=stderr,
            **options,
        )
        self._job: int | None = None
        if sys.platform == "win32":
            self._job = _join_job_and_resume(self.proc.pid)

    def stop(self) -> None:
        """Stop the process and every descendant; returns once the process is reaped."""
        if sys.platform != "win32":
            _signal_group(self.proc.pid, signal.SIGTERM)
            try:
                self.proc.wait(timeout=STOP_WAIT_S)
            except subprocess.TimeoutExpired:
                pass
            _signal_group(self.proc.pid, signal.SIGKILL)  # anything left in the group
        else:
            _stop_windows(self.proc.pid, self._job)
            self._job = None
        self.proc.wait()


if sys.platform != "win32":
    _CREATE_SUSPENDED = 0

    def _signal_group(pid: int, sig: int) -> None:
        try:
            os.killpg(pid, sig)
        except (ProcessLookupError, PermissionError):
            pass

    def _join_job_and_resume(pid: int) -> int | None:  # pragma: no cover - Windows only
        raise NotImplementedError

    def _stop_windows(pid: int, job: int | None) -> None:  # pragma: no cover - Windows only
        raise NotImplementedError

else:  # pragma: no cover - covered by the Windows CI job
    import ctypes
    from ctypes import wintypes

    _CREATE_SUSPENDED = 0x00000004
    _ACCESS = 0x0001 | 0x0100 | 0x0800  # TERMINATE | SET_QUOTA | SUSPEND_RESUME
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _ntdll = ctypes.WinDLL("ntdll")
    _kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    _kernel32.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _kernel32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    _kernel32.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
    _kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    _ntdll.NtResumeProcess.argtypes = (wintypes.HANDLE,)

    def _signal_group(pid: int, sig: int) -> None:
        raise NotImplementedError("process groups are POSIX only")

    def _join_job_and_resume(pid: int) -> int | None:
        """Put the suspended process in a new job and resume it; the job's handle, or
        ``None`` if the job couldn't be made (the process is resumed either way)."""
        process = _kernel32.OpenProcess(_ACCESS, False, pid)
        job = _kernel32.CreateJobObjectW(None, None)
        joined = bool(process and job and _kernel32.AssignProcessToJobObject(job, process))
        if process:
            _ntdll.NtResumeProcess(process)
            _kernel32.CloseHandle(process)
        if joined:
            return int(job)
        if job:
            _kernel32.CloseHandle(job)
        return None

    def _stop_windows(pid: int, job: int | None) -> None:
        if job is not None:
            _kernel32.TerminateJobObject(job, 1)
            _kernel32.CloseHandle(job)
            return
        subprocess.run(  # noqa: S603 - fixed argument list, no shell
            ["taskkill", "/T", "/F", "/PID", str(pid)],  # noqa: S607 - a Windows system tool
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
