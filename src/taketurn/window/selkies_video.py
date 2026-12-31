"""Records a sequence on the Selkies desktop as an H.264 video, with nobody watching the desktop.

The desktop has its own recorder. It writes an MP4 file and needs no viewer. Up to Selkies 2.2 it
writes to any path. From 2.3 on it takes only the name of a file in its own folder, which the setting
PIXELFLUX_RECORD_DIR names. The film is moved from there into the folder of the run. It films the whole
desktop, not one window, so every application on it can be in the picture. That is why a recording
needs a lease: a program outside TakeTurn decides who may film, and when.

:class:`RecordingLease` is a proposal. Its form is not agreed yet with the programs that would hand
out such leases, so TakeTurn brings no lease of its own and records nothing without one.
"""

from __future__ import annotations

import contextlib
import os
import secrets
import shutil
import stat
import sys
import threading
import time
from pathlib import Path
from typing import Protocol

from taketurn.sequence.recording import VideoAvailability
from taketurn.sequence.results import VideoOutcome
from taketurn.window.adapters.selkies_cu import CuClient
from taketurn.window.adapters.selkies_ipc import desktop_settings
from taketurn.window.adapters.selkies_wayland import desktop_has_labwc

BACKEND_NAME = "selkies-h264"
VIDEO_FILE_NAME = "video.mp4"
DEFAULT_LEASE_TIMEOUT_S: float = 5.0
_STOP_TRIES = 3
_STOP_PAUSE_S: float = 0.1
_WATCH_S: float = 0.1
_RETRY_S: float = 1.0
_ANSWER_TIMEOUT_S: float = 5.0
_FOLDER_SETTING = "PIXELFLUX_RECORD_DIR"


class RecordingLease(Protocol):
    """Permission to film the desktop, from whoever is in charge of it."""

    def acquire(self, timeout_s: float) -> None:
        """Get the permission, or raise when it is refused or does not come in time."""

    def held(self) -> bool:
        """Return True while the permission lasts. An exception counts as its end."""

    def release(self) -> None:
        """Give the permission back. Safe to call twice; never raises."""


class SelkiesVideoBackend:
    """Video backend for :class:`~taketurn.TakeTurn` on a Selkies desktop.

    The lease is taken right before the recorder starts. It is given back only when the recorder
    has said that it is off. If the lease ends first, the recorder is stopped at once and the film
    is deleted. If the recorder cannot be reached, the lease is kept, the film is given up, and a
    thread goes on trying to stop the recorder. One backend makes one film at a time.

    Args:
        storage_root: Storage root of the TakeTurn instance that uses this backend.
        lease: Permission to film the desktop. ``held`` is called from another thread too.
        computer_use: Client of the desktop's Computer Use API.
        lease_timeout_s: Longest wait for the lease.
    """

    name = BACKEND_NAME

    def __init__(
        self,
        storage_root: Path | str,
        lease: RecordingLease,
        computer_use: CuClient | None = None,
        lease_timeout_s: float = DEFAULT_LEASE_TIMEOUT_S,
    ) -> None:
        self._root = Path(storage_root).resolve()
        self._lease = lease
        self._cu = computer_use if computer_use is not None else CuClient(timeout=_ANSWER_TIMEOUT_S)
        self._lease_timeout_s = lease_timeout_s
        # Where the recorder writes, on a desktop that takes only names of files there.
        self._names_only = not desktop_has_labwc()
        self._folder = desktop_settings().get(_FOLDER_SETTING, "") if self._names_only else ""
        self._final: Path | None = None
        self._target: Path | None = None
        self._guard = threading.Lock()
        self._over = threading.Event()
        self._watcher: threading.Thread | None = None
        self._lease_ended = False
        self._given_up = False

    def probe(self) -> VideoAvailability:
        """Return whether the recorder is there and free."""
        if self._names_only and not self._folder:
            return VideoAvailability(
                available=False, reason=f"the desktop was started without {_FOLDER_SETTING}"
            )
        try:
            target = self._target
            if target is not None:
                if not self._given_up:
                    return VideoAvailability(
                        available=False, reason="another sequence is being recorded already"
                    )
                self._give_up(target)
            status = self._cu.record_status()
        except Exception as exc:
            return VideoAvailability(available=False, reason=str(exc) or type(exc).__name__)
        if status.get("active"):
            return VideoAvailability(
                available=False, reason="someone else is recording this desktop"
            )
        return VideoAvailability(available=True, backend=self.name)

    def start(self, run_dir: str) -> None:
        """Take the lease and start filming into the folder of the run.

        Raises:
            Exception: Whatever the lease or the recorder raised. The lease is given back then,
                unless the recorder may still be running.
        """
        if self._target is not None:
            raise RuntimeError("another sequence is being recorded already")
        self._end_watch()  # an earlier one may only just have finished its work
        folder = (self._root / run_dir).resolve()
        if not folder.is_relative_to(self._root):
            raise ValueError("the folder of the run lies outside the storage root")
        folder.mkdir(mode=stat.S_IRWXU, parents=True, exist_ok=True)
        final = target = folder / VIDEO_FILE_NAME
        if final.exists() or final.is_symlink():
            raise FileExistsError(f"{VIDEO_FILE_NAME} exists already in this run")
        if self._names_only:
            if not self._folder:
                raise RuntimeError(f"the desktop was started without {_FOLDER_SETTING}")
            target = Path(self._folder) / f"taketurn-{secrets.token_hex(16)}.mp4"
            target.parent.mkdir(mode=stat.S_IRWXU, parents=True, exist_ok=True)
        self._lease.acquire(self._lease_timeout_s)
        # From here on the recorder may be running, even when its answer gets lost.
        self._target, self._lease_ended, self._given_up = target, False, False
        self._final = final
        try:
            with self._guard:  # a lease that ends now has the recorder stopped right after it
                self._start_watch(target)
                self._cu.record_start(target.name if self._names_only else str(target))
            self._make_private(target)
        except BaseException:
            self._give_up(target)
            raise

    def stop(self) -> VideoOutcome:
        """Stop filming, give the lease back, and return the checked file.

        Raises:
            Exception: If the recorder cannot be stopped. The film is given up then. The lease is
                kept until the recorder is off, and a thread goes on trying.
        """
        target = self._target
        if target is None or self._given_up:
            return self._unavailable("no recording was started")
        self._end_watch()
        allowed = self._may_film()
        try:
            result = self._stop_recorder(target)
        except BaseException:
            self._leave_to_watch(target)
            raise
        allowed = allowed and self._may_film()
        self._forget()
        if self._lease_ended or not allowed:
            return self._discard(target, "the permission to record ended too early")
        if result is None:
            return self._discard(target, "the recording ended before the sequence did")
        if not result:
            return self._discard(target, "the recorder's answer about the finished film was lost")
        self._make_private(target)
        problem = _check_video(target, result)
        if problem is not None:
            return self._discard(target, problem)
        final = self._final
        assert final is not None
        if final != target:
            try:
                shutil.move(target, final)
            except OSError as exc:
                final.unlink(missing_ok=True)
                return self._discard(target, f"the film could not be moved to the run: {exc}")
        return VideoOutcome(
            status="recorded",
            backend=self.name,
            reason="",
            path=str(final),
        )

    def _may_film(self) -> bool:
        try:
            return self._lease.held()
        except Exception:  # whoever cannot say yes has not said yes
            return False

    def _stop_recorder(self, target: Path, tries: int = _STOP_TRIES) -> dict[str, object] | None:
        """Return once the recorder does not write ``target`` any more.

        Returns:
            What the recorder said about the finished film, nothing when that answer was lost, or
            None when it was not filming.

        Raises:
            Exception: What the last of several tries raised.
        """
        with self._guard:
            result: dict[str, object] | None = None
            for left in reversed(range(tries)):
                try:
                    status = self._cu.record_status()
                    if not status.get("active") or not self._is_film(status.get("path"), target):
                        return result
                    result = {}
                    return self._cu.record_stop()
                except Exception:
                    # An answer that was lost does not say whether it worked. So ask again.
                    if not left:
                        raise
                    time.sleep(_STOP_PAUSE_S)
            return result

    def _is_film(self, path: object, target: Path) -> bool:
        """Return True when the recorder means this film. Its random name is enough for that."""
        if self._names_only:
            return isinstance(path, str) and Path(path).name == target.name
        return path == str(target)

    def _watch(self, target: Path) -> None:
        """Stop the recorder as soon as the lease is gone, or the film was given up."""
        while not self._over.wait(_RETRY_S if self._given_up else _WATCH_S):
            if not self._given_up:
                if self._may_film():
                    continue
                self._lease_ended = True
            try:
                self._stop_recorder(target, 1)
            except Exception:
                continue  # and try again
            if self._given_up:
                self._forget(target)
            return

    def _start_watch(self, target: Path) -> None:
        self._over.clear()
        watcher = threading.Thread(
            target=self._watch, args=(target,), name="taketurn-lease", daemon=True
        )
        watcher.start()
        self._watcher = watcher

    def _end_watch(self) -> None:
        self._over.set()
        watcher, self._watcher = self._watcher, None
        if watcher is not None:
            watcher.join()

    def _leave_to_watch(self, target: Path) -> None:
        self._given_up = True
        self._start_watch(target)

    def _give_up(self, target: Path) -> None:
        """Stop a recording that nobody will use, and delete its file."""
        self._end_watch()
        try:
            self._stop_recorder(target)
        except BaseException:
            self._leave_to_watch(target)
            raise
        if self._target is not None:  # else the thread was faster
            self._forget(target)

    def _forget(self, unwanted: Path | None = None) -> None:
        if unwanted is not None:
            with contextlib.suppress(OSError):
                unwanted.unlink(missing_ok=True)
        self._lease.release()
        self._target = None

    def _unavailable(self, reason: str) -> VideoOutcome:
        return VideoOutcome(status="unavailable", backend=self.name, reason=reason, path=None)

    def _discard(self, target: Path, reason: str) -> VideoOutcome:
        target.unlink(missing_ok=True)
        return self._unavailable(reason)

    @staticmethod
    def _make_private(target: Path) -> None:
        if sys.platform != "win32" and target.exists():
            os.chmod(target, stat.S_IRUSR | stat.S_IWUSR)


def _check_video(target: Path, result: dict[str, object]) -> str | None:
    """Return what is wrong with a finished video, or None."""
    frames = result.get("frames")
    if not isinstance(frames, int) or frames < 1:
        return "the recorder caught no picture"
    try:
        data = target.read_bytes()
    except OSError as exc:
        return f"the video cannot be read: {exc}"
    if data[4:8] != b"ftyp" or b"moov" not in data:
        return "the file is not a finished MP4 video"
    if b"avc1" not in data and b"avc3" not in data:
        return "the video is not H.264"
    return None


__all__ = ["RecordingLease", "SelkiesVideoBackend"]
