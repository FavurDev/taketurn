"""Starts a program for a session, and takes everything it started down again.

TakeTurn never ends a program that it only attached to. This module is for the other case: a program
that TakeTurn itself starts. Then the window, the process and the end of both belong together.

Settings such as the ones for accessibility are read by a program once, while it starts. So they are
given here, and there is no way to change them later.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from taketurn.errors import CapabilityUnavailableError
from taketurn.models import SessionId
from taketurn.window.adapters.linux_calls import open_process, signal_process
from taketurn.window.adapters.selkies_desktop import read_process_start

MARKER_VARIABLE = "TAKETURN_MANAGED"
DEFAULT_WINDOW_TIMEOUT_S: float = 30.0
DEFAULT_CLOSE_TIMEOUT_S: float = 5.0
_POLL_S: float = 0.02
_SIGKILL = 9  # not named on Windows, where this module is imported but never used

# The settings that the Selkies desktop itself gives to its programs.
_ACCESSIBILITY_SETTINGS: tuple[tuple[str, str], ...] = (
    ("QT_ACCESSIBILITY", "1"),
    ("QT_LINUX_ACCESSIBILITY_ALWAYS_ON", "1"),
    ("GTK_MODULES", "gail:atk-bridge"),
)


def a11y_env() -> dict[str, str]:
    """Return the settings that make a program offer its accessibility tree.

    They work only for a program that starts with them. TakeTurn does not read the tree itself;
    they are for a tool next to it that does.
    """
    return dict(_ACCESSIBILITY_SETTINGS)


@dataclass(frozen=True)
class AppCloseReport:
    """What became of a program and of everything it had started.

    Args:
        ended: Process ids that were running when the close began, and are gone now.
        killed: Those of them that had to be killed, because they did not end when asked.
        left: Process ids that are still there. Empty after a complete teardown.
        exit_code: Exit code of the program itself, if it is known.
    """

    ended: tuple[int, ...]
    killed: tuple[int, ...]
    left: tuple[int, ...]
    exit_code: int | None

    @property
    def complete(self) -> bool:
        """Return True when nothing is left."""
        return not self.left


@dataclass(frozen=True)
class _Process:
    pid: int
    parent: int
    group_leader: int
    started: int


def _read_processes() -> dict[int, _Process]:
    """Return every process that has not ended, by its id."""
    found: dict[int, _Process] = {}
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            text = Path(f"/proc/{entry}/stat").read_text(encoding="utf-8", errors="replace")
            fields = text.rpartition(")")[2].split()
            if fields[0] in ("Z", "X"):
                continue
            found[int(entry)] = _Process(
                pid=int(entry),
                parent=int(fields[1]),
                group_leader=int(fields[3]),
                started=int(fields[19]),
            )
        except (OSError, IndexError, ValueError):
            continue
    return found


def _has_marker(pid: int, marker: bytes) -> bool:
    try:
        return marker in Path(f"/proc/{pid}/environ").read_bytes().split(b"\0")
    except OSError:
        return False


class ManagedApp:
    """A program that TakeTurn started, together with everything that the program started.

    A process belongs to it when it carries the mark that the program got in its environment, when
    it is in the program's own process session, or when its parent belongs to it. Once it was seen,
    it stays a member until it ends. A helper is lost only when it drops its environment, leaves the
    process session and outlives its parent, all of that before anybody looked.

    The program is not reaped before all of this is over. Until then the system gives its process id
    to nobody else, so the process session with that id is surely the program's own.
    """

    _process: subprocess.Popen[bytes]
    _mark: bytes
    _report: AppCloseReport | None

    def __init__(
        self, argv: Sequence[str], env: Mapping[str, str], cwd: Path | str | None = None
    ) -> None:
        if sys.platform != "linux":
            raise CapabilityUnavailableError(
                "managed_launch",
                sys.platform,
                "any",
                "launch",
                "UNAVAILABLE",
                "Only Linux lets TakeTurn find everything that a program has started",
            )
        if not argv or not all(isinstance(part, str) for part in argv):
            raise ValueError("argv must be a non-empty sequence of strings")
        self.marker = uuid.uuid4().hex
        self._mark = f"{MARKER_VARIABLE}={self.marker}".encode("ascii")
        self._process = subprocess.Popen(
            list(argv),
            env={**env, MARKER_VARIABLE: self.marker},
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
        )
        self._report = None
        self._known: dict[int, int] = {}

    @property
    def process_id(self) -> int:
        """Return the process id of the program itself."""
        return self._process.pid

    @property
    def exit_code(self) -> int | None:
        """Return the exit code of the program, or None while it runs."""
        if sys.platform != "linux" or self._process.returncode is not None:
            return self._process.returncode
        try:
            ended = os.waitid(os.P_PID, self._process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
        except ChildProcessError:  # someone else in this Python has reaped it
            return self._process.poll()
        if ended is None:
            return None
        return ended.si_status if ended.si_code == os.CLD_EXITED else -ended.si_status

    def members(self) -> dict[int, int]:
        """Return the running processes of the program with the start time of each."""
        _ = self.exit_code  # notices when the program was reaped by someone else
        own_session = self._process.returncode is None
        everything = _read_processes()
        ours = {
            pid
            for pid, one in everything.items()
            if (own_session and one.group_leader == self._process.pid)
            or self._known.get(pid) == one.started
            or _has_marker(pid, self._mark)
        }
        grew = True
        while grew:
            more = {pid for pid, one in everything.items() if one.parent in ours} - ours
            ours |= more
            grew = bool(more)
        self._known = {pid: everything[pid].started for pid in ours}
        return dict(self._known)

    def close(self, timeout_s: float = DEFAULT_CLOSE_TIMEOUT_S) -> AppCloseReport:
        """End the program and everything it started, and wait until all of it is gone.

        They are asked first, and killed after ``timeout_s``. Safe to call twice.
        """
        if self._report is not None and self._report.complete:
            return self._report
        seen: set[int] = set()
        killed: set[int] = set()
        ask_until = time.monotonic() + timeout_s
        give_up = ask_until + max(timeout_s, 1.0)
        asked: set[tuple[int, int]] = set()
        while True:
            members = self.members()
            seen |= set(members)
            now = time.monotonic()
            if not members or now >= give_up:
                break
            for pid, started in members.items():
                if now >= ask_until:
                    if _signal(pid, started, _SIGKILL):
                        killed.add(pid)
                elif (pid, started) not in asked:
                    asked.add((pid, started))
                    _signal(pid, started, signal.SIGTERM)
            time.sleep(_POLL_S)
        left = tuple(sorted(members))
        if not left:
            self._process.poll()  # reaps the program. Its process id is free from now on
        self._report = AppCloseReport(
            ended=tuple(sorted(seen - set(left))),
            killed=tuple(sorted(killed)),
            left=left,
            exit_code=self.exit_code,
        )
        return self._report


def _signal(pid: int, started: int, number: int) -> bool:
    """Send a signal to exactly this process, never to a later one with the same id."""
    if sys.platform != "linux":
        return False
    try:
        handle = open_process(pid)
    except OSError:
        return False
    try:
        # The handle names one process for good. Compare its start time before using it.
        now = read_process_start(pid)
        if now is None or now != started:
            return False
        signal_process(handle, number)
    except OSError:
        return False
    finally:
        os.close(handle)
    return True


@dataclass
class LaunchedApp:
    """A session and the program that TakeTurn started for it."""

    session_id: SessionId
    app: ManagedApp
    window_process_id: int
    _end_session: Callable[[], None] = field(repr=False)

    @property
    def process_id(self) -> int:
        """Return the process id of the program itself."""
        return self.app.process_id

    def close(self, timeout_s: float = DEFAULT_CLOSE_TIMEOUT_S) -> AppCloseReport:
        """Close the session, then end the program and everything it started."""
        try:
            self._end_session()
        finally:
            report = self.app.close(timeout_s)
        return report


__all__ = [
    "AppCloseReport",
    "LaunchedApp",
    "ManagedApp",
    "a11y_env",
]
