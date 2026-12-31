"""One session at a time on the keyboard and pointer that all windows of the desktop share.

Two sessions can drive two applications on one desktop, from two processes with two private roots.
They still share one keyboard and one pointer. This lock lies next to the desktop's own sockets, so
every session of the desktop finds the same one. The system drops it when its process ends, however
that happens, unless that process has forked a copy of itself meanwhile, which then has the lock too.

Two files keep the order fair. A session first takes its *turn*, then waits for the *seat*, then
gives the turn away. A session that has just let go of the seat has to queue for the turn again, so
it cannot take the seat twice while another one waits.

Stdlib only.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import stat
import sys
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator
from contextvars import ContextVar
from pathlib import Path

from taketurn.errors import SeatBusyError
from taketurn.window.adapters.base import WindowAdapterError

SEAT_DIRECTORY_NAME = "taketurn-seat"
DEFAULT_SEAT_TIMEOUT_S: float = 30.0
_POLL_S: float = 0.002
_TURN_FILE = "turn.lock"
_SEAT_FILE = "seat.lock"


def _try_lock(fd: int) -> bool:
    """Take the lock of an open file, or return False when someone else has it."""
    try:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (BlockingIOError, PermissionError):
        return False
    return True


def _let_go(fd: int) -> None:
    """Unlock and close a file.

    A process that was forked meanwhile has the same open file, so closing alone would not unlock.
    """
    try:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass  # closing is what counts for everyone but such a process
    finally:
        os.close(fd)


def _open_lock_file(directory: Path, name: str) -> int:
    """Open one lock file, and refuse a link, a foreign file and a shared directory."""
    if sys.platform != "win32" and os.stat(directory.parent).st_uid != os.getuid():
        # Root could create the directory here, and lock the desktop's own user out for good.
        raise PermissionError(f"{directory.parent} belongs to another user. Run as that user")
    directory.mkdir(mode=0o700, exist_ok=True)
    if sys.platform != "win32":
        info = os.lstat(directory)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
            raise PermissionError(f"{directory} is not a directory of this user")
        if stat.S_IMODE(info.st_mode) & (stat.S_IWGRP | stat.S_IWOTH):
            raise PermissionError(f"{directory} can be changed by other users")
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    fd = os.open(directory / name, flags, stat.S_IRUSR | stat.S_IWUSR)
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise PermissionError(f"{directory / name} is not a regular file")
    return fd


def _is_current(fd: int, path: Path) -> bool:
    """Return True when ``path`` still names the open file, and nobody has replaced it."""
    try:
        return os.path.samestat(os.fstat(fd), os.stat(path))
    except OSError:
        return False


class SeatLease:
    """The right to use the seat, until :meth:`close`."""

    def __init__(self, fd: int) -> None:
        self._fd: int | None = fd
        self._owner = os.getpid()

    @property
    def is_open(self) -> bool:
        """Return True while the lease lasts."""
        return self._fd is not None

    def close(self) -> None:
        """Give the seat back. Safe to call twice."""
        fd, self._fd = self._fd, None
        if fd is not None:
            # A forked copy of this process must not unlock what the original still uses.
            (_let_go if os.getpid() == self._owner else os.close)(fd)


class _Attempt:
    """One wait for the seat, taken in steps so that a waiting task can let others run."""

    def __init__(self, directory: Path) -> None:
        self._directory = directory
        self._turn: int | None = None

    def _take(self, name: str) -> int | None:
        fd = _open_lock_file(self._directory, name)
        if not _try_lock(fd):
            os.close(fd)
            return None
        if _is_current(fd, self._directory / name):
            return fd
        _let_go(fd)
        return None

    def step(self) -> SeatLease | None:
        """Go as far as possible without waiting.

        Raises:
            WindowAdapterError: If the lock files cannot be used at all.
        """
        try:
            return self._step()
        except OSError as exc:
            raise WindowAdapterError(
                exc, f"The lock of the shared keyboard and pointer cannot be used: {exc}"
            ) from exc

    def _step(self) -> SeatLease | None:
        if self._turn is None:
            self._turn = self._take(_TURN_FILE)
            if self._turn is None:
                return None
        fd = self._take(_SEAT_FILE)
        if fd is None:
            return None
        self.close()
        return SeatLease(fd)

    def close(self) -> None:
        """Give up the place in the queue. Safe to call twice."""
        turn, self._turn = self._turn, None
        if turn is not None:
            _let_go(turn)


# The lease that the running task or thread is under, and the seat object that took it. A task
# started inside a sequence inherits it. It counts only for the same seat object, so such a task
# still has to wait when it works for another session.
_CURRENT: ContextVar[tuple[object, SeatLease] | None] = ContextVar(
    "taketurn_selkies_seat", default=None
)


class Seat:
    """The shared seat, as one adapter uses it.

    Args:
        directory: Directory of the lock files. It must be the same for every session of a desktop.
        holding: Tells whether a key or button is still down. The lease is then kept after the
            action, because a held Shift would change what another session types.
        leave: Called right before the seat is given back.
        timeout_s: Longest wait for the seat.
    """

    def __init__(
        self,
        directory: Path,
        holding: Callable[[], bool],
        leave: Callable[[], None],
        timeout_s: float = DEFAULT_SEAT_TIMEOUT_S,
    ) -> None:
        self.directory = directory
        self._holding = holding
        self._leave = leave
        self._timeout_s = timeout_s
        self._guard = threading.Lock()
        self._kept: SeatLease | None = None

    def current(self) -> SeatLease | None:
        """Return the lease that the caller is already under, if any."""
        found = _CURRENT.get()
        if found is not None and found[0] is self and found[1].is_open:
            return found[1]
        return None

    def _take_kept(self, only: SeatLease | None = None) -> SeatLease | None:
        with self._guard:
            if only is not None and self._kept is not only:
                return None
            lease, self._kept = self._kept, None
            return lease

    def _finish(self, lease: SeatLease) -> None:
        """Give the seat back, or keep it while something is held down."""
        if self._holding():
            with self._guard:
                self._kept = lease
            return
        try:
            self._leave()
        finally:
            lease.close()

    def release_kept(self) -> None:
        """Give back a seat that was kept for a held key, once nothing is held any more."""
        lease = self._take_kept()
        if lease is not None:
            self._finish(lease)

    def _after_nested(self, lease: SeatLease) -> None:
        """Give the seat back when its sequence ended first and had kept it for a held key.

        So it goes when a sequence is cancelled twice: its clean-up still runs, and lets go of the
        key, when the sequence itself is over already.
        """
        kept = self._take_kept(lease)
        if kept is not None:
            self._finish(kept)

    @contextlib.contextmanager
    def action(self) -> Iterator[None]:
        """Hold the seat for one action, waiting in this thread.

        Raises:
            SeatBusyError: If the seat does not come free in time.
        """
        around = self.current()
        if around is not None:
            try:
                yield
            finally:
                self._after_nested(around)
            return
        lease: SeatLease | None = None
        attempt = _Attempt(self.directory)
        started = time.monotonic()
        try:
            while lease is None:
                # Another task of this session may keep it for a held key only now.
                lease = self._take_kept() or attempt.step()
                if lease is None:
                    if time.monotonic() - started >= self._timeout_s:
                        raise SeatBusyError(self._timeout_s)
                    time.sleep(_POLL_S)
        finally:
            attempt.close()
        token = _CURRENT.set((self, lease))
        try:
            yield
        finally:
            _CURRENT.reset(token)
            self._finish(lease)

    @contextlib.asynccontextmanager
    async def sequence(self, timeout_s: float | None = None) -> AsyncIterator[None]:
        """Hold the seat for a whole sequence, letting other tasks run while it waits.

        Raises:
            SeatBusyError: If the seat does not come free in time.
        """
        around = self.current()
        if around is not None:
            try:
                yield
            finally:
                self._after_nested(around)
            return
        limit = self._timeout_s if timeout_s is None else timeout_s
        lease: SeatLease | None = None
        attempt = _Attempt(self.directory)
        started = time.monotonic()
        try:
            while lease is None:
                # Another task of this session may keep it for a held key only now.
                lease = self._take_kept() or attempt.step()
                if lease is None:
                    if time.monotonic() - started >= limit:
                        raise SeatBusyError(limit)
                    await asyncio.sleep(_POLL_S)
        finally:
            attempt.close()
        token = _CURRENT.set((self, lease))
        try:
            yield
        finally:
            _CURRENT.reset(token)
            self._finish(lease)
