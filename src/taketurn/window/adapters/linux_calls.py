"""Linux system calls that some builds of Python leave out.

A Python that was built against old system headers has no ``os.memfd_create``, ``os.pidfd_open`` or
``signal.pidfd_send_signal``, also when the system it runs on has all three. Some versions that
``uv`` installs are built like that. So these functions ask the system itself in that case.
"""

from __future__ import annotations

import ctypes
import os
import signal
import sys

# These numbers are the same on every processor.
_PIDFD_SEND_SIGNAL = 424
_PIDFD_OPEN = 434
_CLOSE_ON_EXEC = 1


def _checked(result: int) -> int:
    if result < 0:
        number = ctypes.get_errno()
        raise OSError(number, os.strerror(number))
    return result


def memory_file(name: str) -> int:
    """Return a new file that lives in memory only and is closed in child programs.

    Raises:
        OSError: If the system has no such files.
    """
    if sys.platform != "linux":
        raise OSError("this system has no files that live in memory only")
    if hasattr(os, "memfd_create"):
        return os.memfd_create(name, os.MFD_CLOEXEC)
    create = getattr(ctypes.CDLL(None, use_errno=True), "memfd_create", None)
    if create is None:
        raise OSError("this system has no files that live in memory only")
    return _checked(create(name.encode(), ctypes.c_uint(_CLOSE_ON_EXEC)))


def open_process(pid: int) -> int:
    """Return a handle that names this one process for good.

    Raises:
        OSError: If there is no such process.
    """
    if sys.platform != "linux":
        raise OSError("this system has no process handles")
    if hasattr(os, "pidfd_open"):
        return os.pidfd_open(pid)
    system = ctypes.CDLL(None, use_errno=True).syscall
    return _checked(system(ctypes.c_long(_PIDFD_OPEN), ctypes.c_int(pid), ctypes.c_uint(0)))


def signal_process(handle: int, number: int) -> None:
    """Send a signal to the process that a handle names.

    Raises:
        OSError: If the process has ended.
    """
    if sys.platform != "linux":
        raise OSError("this system has no process handles")
    if hasattr(signal, "pidfd_send_signal"):
        signal.pidfd_send_signal(handle, number)
        return
    system = ctypes.CDLL(None, use_errno=True).syscall
    _checked(
        system(
            ctypes.c_long(_PIDFD_SEND_SIGNAL),
            ctypes.c_int(handle),
            ctypes.c_int(number),
            None,
            ctypes.c_uint(0),
        )
    )


__all__ = ["memory_file", "open_process", "signal_process"]
