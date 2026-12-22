"""OS-enforced child-tree containment for spawned 2048 game processes (GR-166eeb33.1.5).

Uses Win32 Job Objects with ``JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`` on Windows
and ``start_new_session=True`` with ``os.killpg`` on POSIX. Stdlib only.
"""

from __future__ import annotations

import ctypes
import os
import signal
import sys
import time
from collections.abc import Sequence
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Any

JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
SHIM_FILENAME: str = "_pdeath_shim.py"
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
PROCESS_ALL_ACCESS = 0x001F0FFF


class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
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


class _IO_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_uint64),
        ("WriteOperationCount", ctypes.c_uint64),
        ("OtherOperationCount", ctypes.c_uint64),
        ("ReadTransferCount", ctypes.c_uint64),
        ("WriteTransferCount", ctypes.c_uint64),
        ("OtherTransferCount", ctypes.c_uint64),
    ]


class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", _IO_COUNTERS),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


def _configure_kernel32_job(kernel32: Any) -> None:
    """Apply 64-bit-safe ctypes prototypes for Job Object functions."""
    specs: tuple[tuple[str, list[Any], Any], ...] = (
        ("CreateJobObjectW", [ctypes.c_void_p, ctypes.c_wchar_p], ctypes.c_void_p),
        (
            "SetInformationJobObject",
            [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD],
            wintypes.BOOL,
        ),
        ("OpenProcess", [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], ctypes.c_void_p),
        ("AssignProcessToJobObject", [ctypes.c_void_p, ctypes.c_void_p], wintypes.BOOL),
        ("TerminateJobObject", [ctypes.c_void_p, wintypes.UINT], wintypes.BOOL),
        ("CloseHandle", [ctypes.c_void_p], wintypes.BOOL),
    )
    for name, argtypes, restype in specs:
        try:
            fn = getattr(kernel32, name)
            fn.argtypes = argtypes
            fn.restype = restype
        except (AttributeError, TypeError, OSError):
            continue


@dataclass
class Containment:
    """OS-enforced process-tree containment handle."""

    kind: str  # "job" | "group" | "none"
    _job_handle: Any = None
    _kernel32: Any = None
    _pgid: int | None = None

    def popen_kwargs(self) -> dict[str, object]:
        """Return extra ``subprocess.Popen`` keyword arguments for this containment."""
        if self.kind == "group":
            return {"start_new_session": True}
        return {}

    def assign(self, pid: int) -> bool:
        """Assign *pid* to the active containment boundary. Never raises."""
        if self.kind == "job" and self._job_handle is not None and self._kernel32 is not None:
            try:
                proc_handle = self._kernel32.OpenProcess(PROCESS_ALL_ACCESS, False, pid)
                if not proc_handle:
                    return False
                try:
                    ok = self._kernel32.AssignProcessToJobObject(self._job_handle, proc_handle)
                finally:
                    self._kernel32.CloseHandle(proc_handle)
                return bool(ok)
            except (OSError, AttributeError, TypeError):
                return False
        if self.kind == "group":
            try:
                self._pgid = os.getpgid(pid)  # type: ignore[attr-defined, unused-ignore]
                return True
            except (OSError, AttributeError):
                return False
        return False

    def terminate(self, proc: Any, wait_timeout: float) -> None:
        """Terminate the contained process tree. Never raises."""
        if self.kind == "job" and self._job_handle is not None and self._kernel32 is not None:
            try:
                self._kernel32.TerminateJobObject(self._job_handle, 1)
            except (OSError, AttributeError, TypeError):
                pass
            return
        if self.kind == "group" and self._pgid is not None:
            try:
                os.killpg(self._pgid, signal.SIGTERM)  # type: ignore[attr-defined, unused-ignore]
            except (OSError, AttributeError):
                pass
            deadline = time.monotonic() + max(0.0, wait_timeout)
            while proc.poll() is None and time.monotonic() < deadline:
                time.sleep(min(0.01, max(0.0, deadline - time.monotonic())))
            if proc.poll() is None:
                sigkill = getattr(signal, "SIGKILL", 9)
                try:
                    os.killpg(self._pgid, sigkill)  # type: ignore[attr-defined, unused-ignore]
                except (OSError, AttributeError):
                    pass

    def close(self) -> None:
        """Release any OS handle held by this containment. Idempotent; never raises."""
        if self._job_handle is not None and self._kernel32 is not None:
            try:
                self._kernel32.CloseHandle(self._job_handle)
            except (OSError, AttributeError, TypeError):
                pass
            self._job_handle = None
        self._pgid = None


def create_containment() -> Containment:
    """Create a platform-appropriate ``Containment`` instance; degrades to ``none`` on failure."""
    if sys.platform == "win32":
        try:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined, unused-ignore]
            _configure_kernel32_job(kernel32)
            job = kernel32.CreateJobObjectW(None, None)
            if not job:
                return Containment(kind="none")
            info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            ok = kernel32.SetInformationJobObject(
                job,
                JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                ctypes.byref(info),
                ctypes.sizeof(info),
            )
            if not ok:
                kernel32.CloseHandle(job)
                return Containment(kind="none")
            return Containment(kind="job", _job_handle=job, _kernel32=kernel32)
        except (OSError, AttributeError, TypeError):
            return Containment(kind="none")
    if sys.platform.startswith("linux") or os.name == "posix":
        return Containment(kind="group")
    return Containment(kind="none")


def default_shim_path() -> Path:
    """Return the absolute path of ``_pdeath_shim.py`` next to this module."""
    return Path(__file__).resolve().with_name(SHIM_FILENAME)


def wrap_argv(argv: Sequence[str], *, shim_path: Path | None = None) -> list[str]:
    """Wrap *argv* to launch via the Linux parent-death shim.

    Args:
        argv: Original child command argv (starting with the game interpreter).
        shim_path: Optional override path for the shim script; defaults to
            :func:`default_shim_path`.

    Returns:
        ``[argv[0], str(shim), "--", *argv]``, or ``[]`` when *argv* is empty.

    Raises:
        FileNotFoundError: If the resolved shim path does not refer to a regular file.
    """
    items = list(argv)
    if not items:
        return []
    resolved = shim_path if shim_path is not None else default_shim_path()
    if not resolved.is_file():
        raise FileNotFoundError(f"parent-death shim not found: {resolved}")
    return [items[0], str(resolved), "--", *items]
