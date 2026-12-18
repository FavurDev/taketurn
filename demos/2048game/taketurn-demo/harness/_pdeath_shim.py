"""Stdlib-only Linux parent-death exec shim (ADR-502).

Executed by the game interpreter as a bare script path on Linux: sets
``PR_SET_PDEATHSIG`` to ``SIGKILL`` through an injectable ``libc`` handle,
exits with status ``70`` without exec on any failure, and otherwise replaces
this process image via ``execv`` with the original game argv. Must not import
``harness``, game code, or ``taketurn``.
"""

from __future__ import annotations

import ctypes
import os
import sys
from collections.abc import Callable, Sequence
from typing import Any, TextIO

PR_SET_PDEATHSIG: int = 1
SIGKILL: int = 9
EXIT_PRCTL_FAILED: int = 70
SEPARATOR: str = "--"


def load_libc() -> Any:
    """Return the process libc handle used for ``prctl``."""
    return ctypes.CDLL(None, use_errno=True)


def main(
    argv: Sequence[str],
    *,
    libc: Any = None,
    execv: Callable[[str, Sequence[str]], Any] | None = None,
    stderr: TextIO | None = None,
) -> int:
    """Set ``PR_SET_PDEATHSIG`` to ``SIGKILL`` and ``execv`` the command after ``--``.

    Args:
        argv: Arguments passed after the shim script path (expects ``--`` then command).
        libc: Optional injectable libc handle providing ``prctl``; defaults to :func:`load_libc`.
        execv: Optional injectable exec function; defaults to :func:`os.execv`.
        stderr: Optional error stream; defaults to :data:`sys.stderr`.

    Returns:
        :data:`EXIT_PRCTL_FAILED` (``70``) on any failure or if ``execv`` returns
        without replacing the process.
    """
    sink = stderr if stderr is not None else sys.stderr
    exec_fn = execv if execv is not None else os.execv
    handle = libc if libc is not None else load_libc()

    if SEPARATOR not in argv:
        sink.write("pdeath_shim: missing '--' separator\n")
        return EXIT_PRCTL_FAILED

    sep_index = list(argv).index(SEPARATOR)
    command = list(argv[sep_index + 1 :])
    if not command:
        sink.write("pdeath_shim: no command after '--'\n")
        return EXIT_PRCTL_FAILED

    try:
        rc = handle.prctl(PR_SET_PDEATHSIG, SIGKILL, 0, 0, 0)
    except (OSError, AttributeError, TypeError) as exc:
        sink.write(f"pdeath_shim: prctl failed errno={ctypes.get_errno()} ({exc})\n")
        return EXIT_PRCTL_FAILED

    if rc != 0:
        sink.write(f"pdeath_shim: prctl failed errno={ctypes.get_errno()}\n")
        return EXIT_PRCTL_FAILED

    try:
        exec_fn(command[0], command)
    except OSError as exc:
        sink.write(f"pdeath_shim: execv failed: {exc}\n")
        return EXIT_PRCTL_FAILED

    return EXIT_PRCTL_FAILED


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
