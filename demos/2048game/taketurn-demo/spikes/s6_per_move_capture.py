# SPIKE — Phase 1, throwaway; remove in Phase 9 cleanup
"""Spike 6 per-move capture runner over the public taketurn facade."""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import psutil

from spikes._common import GameProcess, attach_by_title, board_delta, write_evidence, WINDOW_TITLE

CHUNK_STEPS = 250
RSS_CADENCE = 100
ARROW_CYCLE: tuple[str, ...] = ("Up", "Right", "Down", "Left")
RESTART_KEY = "R"
DEFAULT_MOVES = 1000
METRICS_NAME = "s6_metrics.csv"
FRAMES_NAME = "frames.jsonl"
SUMMARY_NAME = "s6_windows.json"


def plan_chunks(total_moves: int, chunk_steps: int = CHUNK_STEPS) -> list[int]:
    """Split total_moves into chunk sizes of at most chunk_steps.

    Args:
        total_moves: Total number of moves to split.
        chunk_steps: Maximum size of a single chunk.

    Returns:
        List of chunk sizes summing to total_moves.

    Raises:
        ValueError: If chunk_steps is not positive.
    """
    if chunk_steps <= 0:
        raise ValueError(f"chunk_steps must be positive, got {chunk_steps}")
    if total_moves <= 0:
        return []
    full = total_moves // chunk_steps
    remainder = total_moves % chunk_steps
    sizes = [chunk_steps] * full
    if remainder > 0:
        sizes.append(remainder)
    return sizes


def iter_labels(start_index: int, count: int) -> list[str]:
    """Generate contiguous move-{i:05d} labels.

    Args:
        start_index: First 1-based move index.
        count: Number of labels to generate.

    Returns:
        List of labels for i in [start_index, start_index + count).
    """
    if count <= 0:
        return []
    return [f"move-{i:05d}" for i in range(start_index, start_index + count)]


class MeasurementSink:
    """Atomic per-chunk sink for s6_metrics.csv and frames.jsonl."""

    def __init__(self, out_dir: str | Path, *, replace: Callable[..., Any] = os.replace) -> None:
        """Capture the output directory and the replace seam.

        Args:
            out_dir: Directory holding the sink files.
            replace: Atomic replace callable (injectable for tests).
        """
        self._out_dir = Path(out_dir)
        self._replace = replace
        self._metric_rows: list[tuple[int, int, int, int]] = []
        self._frame_rows: list[dict[str, str]] = []
        self._out_dir.mkdir(parents=True, exist_ok=True)

    @property
    def metrics_path(self) -> Path:
        """Path of s6_metrics.csv."""
        return self._out_dir / METRICS_NAME

    @property
    def frames_path(self) -> Path:
        """Path of frames.jsonl."""
        return self._out_dir / FRAMES_NAME

    def add_metric(self, move: int, harness_rss: int, game_rss: int, wall_ms: int) -> None:
        """Append one RSS sample row.

        Args:
            move: 1-based move index.
            harness_rss: Harness RSS in bytes.
            game_rss: Game RSS in bytes.
            wall_ms: Elapsed wall time in milliseconds.
        """
        self._metric_rows.append((move, harness_rss, game_rss, wall_ms))

    def add_frame(self, label: str, path: str) -> None:
        """Append one frame record holding only label and path.

        Args:
            label: Move label (move-{i:05d}).
            path: Frame path on disk.
        """
        self._frame_rows.append({"label": label, "path": path})

    def _atomic_write(self, target: Path, write_fn: Callable[[Any], None], use_injected: bool) -> None:
        """Write content to a temp file in target dir then atomically replace.

        Args:
            target: Destination path.
            write_fn: Callable receiving an open text file handle.
            use_injected: True to use the injected replace, else os.replace.

        Raises:
            OSError: Propagates after removing the temp file.
        """
        replace = self._replace if use_injected else os.replace
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", dir=str(target.parent), delete=False, suffix=".tmp", encoding="utf-8", newline=""
            ) as tmp:
                tmp_path = Path(tmp.name)
                write_fn(tmp)
            replace(tmp_path, target)
        except OSError:
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
            raise

    def flush(self) -> None:
        """Flush buffered rows atomically to both sink files.

        Raises:
            OSError: Chunk files cannot be written.
        """
        self._out_dir.mkdir(parents=True, exist_ok=True)
        rows = list(self._metric_rows)
        frames = list(self._frame_rows)

        def _write_metrics(handle: Any) -> None:
            writer = csv.writer(handle)
            writer.writerow(["move", "harness_rss", "game_rss", "wall_ms"])
            writer.writerows(rows)

        def _write_frames(handle: Any) -> None:
            for rec in frames:
                handle.write(json.dumps(rec) + "\n")

        self._atomic_write(self.metrics_path, _write_metrics, True)
        self._atomic_write(self.frames_path, _write_frames, False)


@dataclass(frozen=True)
class CaptureSummary:
    """Summary record shape written to s6_windows.json."""

    move_count: int
    chunk_run_ids: list[str] = field(default_factory=list)
    restarts: int = 0
    frame_count: int = 0
    metrics_path: str = ""
    frames_path: str = ""

    def to_record(self) -> dict[str, Any]:
        """Return a JSON-serialisable mapping with paths as strings.

        Returns:
            Mapping with move_count, chunk_run_ids, restarts, frame_count, metrics_path, frames_path.
        """
        return {
            "move_count": self.move_count,
            "chunk_run_ids": list(self.chunk_run_ids),
            "restarts": self.restarts,
            "frame_count": self.frame_count,
            "metrics_path": str(self.metrics_path),
            "frames_path": str(self.frames_path),
        }


class PerMoveCaptureRun:
    """Chunked per-move capture runner over the public taketurn facade."""

    def __init__(
        self,
        turn: Any,
        *,
        moves: int = DEFAULT_MOVES,
        out_dir: str | Path = "spikes/out",
        chunk_steps: int = CHUNK_STEPS,
        rss_cadence: int = RSS_CADENCE,
        sink: MeasurementSink | None = None,
        proc_factory: Callable[[int], Any] | None = None,
        clock: Callable[[], float] = time.monotonic,
        board_delta_fn: Callable[..., Any] = board_delta,
    ) -> None:
        """Capture the injection seams with production defaults.

        Args:
            turn: Facade handle exposing interact/shutdown.
            moves: Total moves to drive.
            out_dir: Sink output directory.
            chunk_steps: Maximum moves per chunk.
            rss_cadence: Sample RSS every N moves.
            sink: Injected sink or a new MeasurementSink.
            proc_factory: Factory returning a psutil-like process for a pid.
            clock: Monotonic clock callable.
            board_delta_fn: Board-change predicate.
        """
        self._turn = turn
        self._moves = moves
        self._out_dir = Path(out_dir)
        self._chunk_steps = chunk_steps
        self._rss_cadence = rss_cadence
        self._sink = sink if sink is not None else MeasurementSink(self._out_dir)
        self._proc_factory = proc_factory if proc_factory is not None else (lambda pid: psutil.Process(pid))
        self._clock = clock
        self._board_delta_fn = board_delta_fn
        self._completed = 0
        self._restarts = 0
        self._frames = 0
        self._chunk_run_ids: list[str] = []

    def _sample_rss(self, start_wall: float) -> None:
        """Sample harness and game RSS and record one metric row.

        Args:
            start_wall: Clock value at run start.
        """
        harness_rss = int(self._proc_factory(os.getpid()).memory_info().rss)
        game_rss = int(self._proc_factory(0).memory_info().rss)
        wall_ms = int((self._clock() - start_wall) * 1000)
        self._sink.add_metric(self._completed, harness_rss, game_rss, wall_ms)

    def _board_unchanged(self, before: Any, after: Any) -> bool:
        """Return True when board_delta reports no change, False on any error.

        Args:
            before: Before-move frame reference.
            after: After-move frame reference.

        Returns:
            True when unchanged, False when changed or undeterminable.
        """
        try:
            delta = self._board_delta_fn(before, after)
        except Exception:  # noqa: BLE001
            return False
        return not bool(getattr(delta, "changed", False))

    def run(self) -> CaptureSummary:
        """Execute the chunked per-move capture and return the summary.

        Returns:
            CaptureSummary with counts, chunk run IDs, restarts, and sink paths.
        """
        sizes = plan_chunks(self._moves, self._chunk_steps)
        start_wall = self._clock()
        stale_streak = 0
        last_restart_at = -len(ARROW_CYCLE) - 1
        prev_ref: Any = None
        for chunk_size in sizes:
            last_result: Any = None
            for _ in range(chunk_size):
                direction = ARROW_CYCLE[self._completed % len(ARROW_CYCLE)]
                label = iter_labels(self._completed + 1, 1)[0]
                result = self._turn.interact({"key": direction}, {"screenshot": label})
                if isinstance(result, dict):
                    path = str(result.get("path", f"frames/{label}.png"))
                else:
                    path = f"frames/{label}.png"
                last_result = result
                self._sink.add_frame(label, path)
                self._completed += 1
                self._frames += 1
                if self._rss_cadence > 0 and self._completed % self._rss_cadence == 0:
                    self._sample_rss(start_wall)
                cur_ref: Any = (label, path)
                if prev_ref is None:
                    stale_streak = 0
                elif self._board_unchanged(prev_ref, cur_ref):
                    stale_streak += 1
                else:
                    stale_streak = 0
                prev_ref = cur_ref
                if stale_streak >= len(ARROW_CYCLE) and (self._completed - last_restart_at) > len(ARROW_CYCLE):
                    try:
                        self._turn.interact({"key": RESTART_KEY})
                    except Exception:  # noqa: BLE001, S110
                        pass
                    self._restarts += 1
                    last_restart_at = self._completed
                    stale_streak = 0
            if isinstance(last_result, dict) and last_result.get("run_id"):
                self._chunk_run_ids.append(str(last_result["run_id"]))
            else:
                self._chunk_run_ids.append(f"chunk-{len(self._chunk_run_ids) + 1}")
            self._sink.flush()
        return CaptureSummary(
            move_count=self._completed,
            chunk_run_ids=list(self._chunk_run_ids),
            restarts=self._restarts,
            frame_count=self._frames,
            metrics_path=str(self._sink.metrics_path),
            frames_path=str(self._sink.frames_path),
        )


def main(argv: list[str] | None = None, turn: Any = None) -> int:
    """CLI composition root: parse args, launch, run, write summary.

    Args:
        argv: Argument list (defaults to sys.argv[1:]).
        turn: Injected facade handle (skips game launch when given).

    Returns:
        Process exit code (0 on success).
    """
    parser = argparse.ArgumentParser(prog="s6_per_move_capture")
    parser.add_argument("--moves", type=int, default=DEFAULT_MOVES)
    parser.add_argument("--out-dir", default="spikes/out")
    parser.add_argument("--assert", dest="check", action="store_true")
    parser.add_argument("--webp", action="store_true")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])
    out_dir = Path(args.out_dir)
    total = int(args.moves)

    if turn is not None:
        run = PerMoveCaptureRun(turn, moves=total, out_dir=out_dir)
        summary = run.run()
        write_evidence(out_dir / SUMMARY_NAME, summary.to_record())
        if args.check and (summary.move_count < total or summary.frame_count == 0):
            return 1
        try:
            turn.shutdown(timeout_s=5)
        except Exception:  # noqa: BLE001, S110
            pass
        return 0

    demo_root = Path(__file__).resolve().parents[1]
    game = GameProcess(spike_name="s6", cwd=demo_root, out_dir=out_dir)
    live_turn: Any = None
    try:
        game.start()
        import taketurn as _tt

        if hasattr(_tt, "sessions") and hasattr(_tt.sessions, "create"):
            live_turn = _tt.sessions.create()
        else:
            live_turn = _tt
        attach_by_title(live_turn, WINDOW_TITLE)
        run = PerMoveCaptureRun(live_turn, moves=total, out_dir=out_dir)
        summary = run.run()
        write_evidence(out_dir / SUMMARY_NAME, summary.to_record())
        if args.check and (summary.move_count < total or summary.frame_count == 0):
            return 1
        return 0
    finally:
        if live_turn is not None:
            try:
                live_turn.shutdown(timeout_s=5)
            except Exception:  # noqa: BLE001, S110
                pass
        try:
            game.stop()
        except Exception:  # noqa: BLE001, S110
            pass