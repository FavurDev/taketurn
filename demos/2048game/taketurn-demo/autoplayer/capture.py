"""Atomic game-package capture writer for closed-loop 2048 autoplayer runs.

Owns ``game.json`` (atomic temp+fsync+replace), ``frames.jsonl`` (per-line
flush+fsync), and ``halt.json`` (atomic temp+fsync+replace). Stdlib plus
``harness.errors`` only; never imports ``taketurn``.
"""

from __future__ import annotations

import json
import os
import statistics
import tempfile
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Any

from harness.errors import HarnessError

GAME_SCHEMA_ID = "taketurn-demo/autoplayer-game/1"
FRAME_SCHEMA_ID = "taketurn-demo/autoplayer-frame/1"
HALT_SCHEMA_ID = "taketurn-demo/autoplayer-halt/1"

GAME_NAME = "game.json"
FRAMES_NAME = "frames.jsonl"
HALT_NAME = "halt.json"


class CaptureError(HarnessError):
    """Typed failure during game-package capture initialization or persistence."""

    def __init__(self, message: str, *, reason: str) -> None:
        """Initialise the capture error with message and machine-readable reason.

        Args:
            message: Human-readable failure description.
            reason: Machine-readable reason (e.g. ``game_dir_exists``, ``move_out_of_order``).
        """
        super().__init__(message, reason=reason)


def _utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _atomic_write_json(target: Path, payload: dict[str, Any]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    fd = -1
    try:
        fd, raw_tmp = tempfile.mkstemp(
            dir=str(target.parent), prefix=f".{target.name}.", suffix=".tmp"
        )
        tmp_path = Path(raw_tmp)
        encoded = json.dumps(payload, separators=(",", ":"), ensure_ascii=True) + "\n"
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            fd = -1
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
        tmp_path = None
    finally:
        if fd >= 0:
            os.close(fd)
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


class GameCapture:
    """Durable on-disk writer for one closed-loop autoplayer game package."""

    def __init__(
        self,
        game_dir: Path | str,
        *,
        clock: Callable[[], float] = time.monotonic,
        policy_name: str = "",
        settle_ms: int = 60,
        seed: int | None = None,
        game_id: str | None = None,
        force_failure: str | None = None,
    ) -> None:
        """Initialise a game-package capture writer.

        Args:
            game_dir: Directory where ``game.json``, ``frames.jsonl``, and ``halt.json`` live.
            clock: Injectable monotonic clock for deterministic timing.
            policy_name: Policy label recorded in ``game.json``.
            settle_ms: Per-move settle delay in milliseconds recorded in ``game.json``.
            seed: Optional RNG seed recorded in ``game.json``.
            game_id: Optional game identifier recorded in ``game.json`` (defaults to directory name).
            force_failure: Optional forced-failure hook name recorded in ``game.json``.
        """
        self._game_dir = Path(game_dir)
        self._clock = clock
        self._policy_name = policy_name
        self._settle_ms = settle_ms
        self._seed = seed
        self._game_id = game_id or self._game_dir.name
        self._force_failure = force_failure
        self._frames_handle: IO[str] | None = None
        self._run_ids: list[str] = []
        self._moves = 0
        self._score = 0
        self._max_tile = 0
        self._decision_ms: list[float] = []
        self._frame_index = 0
        self._started = False
        self._finished = False
        self._started_utc = ""

    @property
    def game_dir(self) -> Path:
        """Return the game package directory path."""
        return self._game_dir

    @property
    def moves(self) -> int:
        """Return the number of recorded moves."""
        return self._moves

    @property
    def run_ids(self) -> tuple[str, ...]:
        """Return the ordered tuple of recorded TakeTurn run IDs."""
        return tuple(self._run_ids)

    def start(self) -> None:
        """Create the game directory, open ``frames.jsonl``, and write initial ``game.json``.

        Raises:
            CaptureError: With ``reason="game_dir_exists"`` if ``game_dir`` is an existing
                file or non-empty directory, or ``reason="capture_io"`` if already started.
        """
        if self._started:
            raise CaptureError("capture already started", reason="capture_io")
        if self._game_dir.exists():
            if self._game_dir.is_file():
                raise CaptureError(
                    f"game dir path is a file: {self._game_dir}",
                    reason="game_dir_exists",
                )
            if self._game_dir.is_dir() and any(self._game_dir.iterdir()):
                raise CaptureError(
                    f"game directory already exists and is not empty: {self._game_dir}",
                    reason="game_dir_exists",
                )
        self._game_dir.mkdir(parents=True, exist_ok=True)
        self._frames_handle = (self._game_dir / FRAMES_NAME).open(
            "w", encoding="utf-8", newline="\n"
        )
        self._started_utc = _utc_now()
        try:
            _atomic_write_json(
                self._game_dir / GAME_NAME,
                self._build_index(
                    status="running",
                    finished_utc=None,
                    exit_code=None,
                    halt_reason=None,
                    stop_reason=None,
                ),
            )
        except BaseException:
            self._frames_handle.close()
            self._frames_handle = None
            raise
        self._started = True

    def _build_index(
        self,
        *,
        status: str,
        finished_utc: str | None,
        exit_code: int | None,
        halt_reason: str | None,
        stop_reason: str | None,
        score: int | None = None,
        max_tile: int | None = None,
    ) -> dict[str, Any]:
        median_ms = statistics.median(self._decision_ms) if self._decision_ms else 0.0
        max_ms = max(self._decision_ms) if self._decision_ms else 0.0
        return {
            "schema": GAME_SCHEMA_ID,
            "seed": self._seed,
            "policy": self._policy_name,
            "game_id": self._game_id,
            "status": status,
            "stop_reason": stop_reason,
            "score": self._score if score is None else score,
            "max_tile": self._max_tile if max_tile is None else max_tile,
            "moves": self._moves,
            "achievements": [],
            "decisions": {"median_ms": median_ms, "max_ms": max_ms},
            "frames": FRAMES_NAME,
            "replay": None,
            "run_ids": list(self._run_ids),
            "started_utc": self._started_utc,
            "finished_utc": finished_utc,
            "exit_code": exit_code,
            "halt_reason": halt_reason,
            "settle_ms": self._settle_ms,
            "force_failure": self._force_failure,
        }

    def _append_frame_line(self, record: dict[str, Any]) -> int:
        if self._frames_handle is None:
            raise CaptureError("capture not started", reason="capture_io")
        line = json.dumps(record, separators=(",", ":"), ensure_ascii=True) + "\n"
        self._frames_handle.write(line)
        self._frames_handle.flush()
        os.fsync(self._frames_handle.fileno())
        index = self._frame_index
        self._frame_index += 1
        return index

    def record_run_id(self, run_id: str | None) -> None:
        """Record *run_id* in ``game.json['run_ids']`` without writing a frame line.

        Consecutive duplicates are skipped so callers may pass the same run_id
        from both an interaction and a frame record without duplication.
        """
        if run_id is None:
            return
        if not self._run_ids or self._run_ids[-1] != run_id:
            self._run_ids.append(run_id)

    def close(self) -> None:
        """Flush, fsync, and close ``frames.jsonl`` deterministically.

        Idempotent: calling ``close()`` when already closed or never started is a no-op.
        """
        if self._frames_handle is None:
            return
        try:
            self._frames_handle.flush()
            os.fsync(self._frames_handle.fileno())
        finally:
            self._frames_handle.close()
            self._frames_handle = None

    def __enter__(self) -> GameCapture:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        del exc_type, exc, tb
        self.close()

    def record_frame(
        self,
        label: str,
        *,
        run_id: str | None = None,
        step: int | None = None,
        path: str | None = None,
        move: int | None = None,
        direction: str | None = None,
        board: list[list[int]] | None = None,
        score: int | None = None,
        max_tile: int | None = None,
        decision_ms: float | None = None,
        rules_check: bool | dict[str, Any] | None = None,
        move_count: int | None = None,
    ) -> int:
        """Append one frame record to ``frames.jsonl`` with immediate flush and fsync.

        Returns:
            0-based frame line index.

        Raises:
            CaptureError: If capture is not started or already finished.
        """
        if self._finished:
            raise CaptureError("capture already finished", reason="capture_io")
        self.record_run_id(run_id)
        if score is not None:
            self._score = score
        if max_tile is not None:
            self._max_tile = max(self._max_tile, max_tile)
        return self._append_frame_line(
            {
                "schema": FRAME_SCHEMA_ID,
                "label": label,
                "index": self._frame_index,
                "run_id": run_id,
                "step": step,
                "move": move,
                "direction": direction,
                "score": score,
                "max_tile": max_tile,
                "decision_ms": decision_ms,
                "rules_check": rules_check,
                "ts": _utc_now(),
                "path": path,
                "board": board,
                "move_count": move_count,
            }
        )

    def record_move(
        self,
        move_index: int,
        *,
        run_id: str,
        label: str,
        step: int | None = None,
        path: str | None = None,
        direction: str | None = None,
        board: list[list[int]] | None = None,
        score: int | None = None,
        max_tile: int | None = None,
        decision_ms: float | None = None,
        rules_check: bool | dict[str, Any] | None = None,
        move_count: int | None = None,
    ) -> int:
        """Record one completed move in order and append its frame line.

        Raises:
            CaptureError: With ``reason="move_out_of_order"`` if ``move_index != moves + 1``.
        """
        expected = self._moves + 1
        if move_index != expected:
            raise CaptureError(
                f"move index out of order: expected {expected}, got {move_index}",
                reason="move_out_of_order",
            )
        if decision_ms is not None:
            self._decision_ms.append(decision_ms)
        index = self.record_frame(
            label,
            run_id=run_id,
            step=step,
            path=path,
            move=move_index,
            direction=direction,
            board=board,
            score=score,
            max_tile=max_tile,
            decision_ms=decision_ms,
            rules_check=rules_check,
            move_count=move_count,
        )
        self._moves += 1
        return index

    def write_halt(self, diagnostic: Any) -> None:
        """Persist ``halt.json`` atomically from a ``HaltDiagnostic`` object."""
        payload = {
            "schema": HALT_SCHEMA_ID,
            "reason": diagnostic.reason,
            "exit_code": diagnostic.exit_code,
            "message": diagnostic.message,
            "move_index": diagnostic.move_index,
            "gate": diagnostic.gate,
            "direction": diagnostic.direction,
            "expected": diagnostic.expected,
            "actual": diagnostic.actual,
            "recorded_utc": _utc_now(),
        }
        _atomic_write_json(self._game_dir / HALT_NAME, payload)

    def finish(self, outcome: Any) -> None:
        """Write the terminal frame, close ``frames.jsonl``, and finalize ``game.json``.

        Idempotent: a second call is a no-op.
        """
        if self._finished:
            return
        terminal_move = outcome.moves if outcome.status == "completed" else self._moves
        terminal_run_id = getattr(outcome, "terminal_run_id", None)
        self.record_frame(
            outcome.terminal_label,
            run_id=terminal_run_id,
            path=outcome.terminal_path,
            move=terminal_move,
            direction=None,
            board=None,
            score=outcome.final_score,
            max_tile=outcome.max_tile,
            move_count=None,
        )
        self.close()
        halt_reason = outcome.halt.reason if outcome.halt is not None else None
        _atomic_write_json(
            self._game_dir / GAME_NAME,
            self._build_index(
                status=outcome.status,
                finished_utc=_utc_now(),
                exit_code=outcome.exit_code,
                halt_reason=halt_reason,
                stop_reason=outcome.stop_reason,
                score=outcome.final_score,
                max_tile=outcome.max_tile,
            ),
        )
        self._finished = True


__all__ = [
    "FRAMES_NAME",
    "FRAME_SCHEMA_ID",
    "GAME_NAME",
    "GAME_SCHEMA_ID",
    "HALT_NAME",
    "HALT_SCHEMA_ID",
    "CaptureError",
    "GameCapture",
]
