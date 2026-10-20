# SPIKE — Phase 1, throwaway; remove in Phase 9 cleanup
"""Spike 6 per-move capture runner over the public taketurn facade."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import psutil
from PIL import Image

from spikes._common import (
    STORAGE_ROOT,
    GameProcess,
    attach_by_title,
    board_delta,
    WINDOW_TITLE,
    write_evidence,
)
from spikes._metrics import MIN_SAMPLES_FOR_FIT, check_labels, classify_rss
from spikes.webp_assembler import DEFAULT_MAX_BYTES, QUALITY_LADDER, WebpAssembler

CHUNK_STEPS = 250
RSS_CADENCE = 100
ARROW_CYCLE: tuple[str, ...] = ("Up", "Right", "Down", "Left")
RESTART_KEY = "R"
# N1 settle: executor sleep (ms) after each key dispatch before the paired
# screenshot op runs, so the game (forked grandchild renderer) processes the
# key and paints before the screenshot op runs. 120ms bounds the settle while
# keeping a 1000-move run tractable.
_SETTLE_MS = 120
DEFAULT_MOVES = 1000
METRICS_NAME = "s6_metrics.csv"
FRAMES_NAME = "frames.jsonl"
SUMMARY_NAME = "s6_windows.json"
FRAMES_DIR_NAME = "s6_frames"
MISSING_INDEX_CAP = 50

_GUARD_ERRORS = (OSError, RuntimeError, AttributeError, TypeError, ValueError)


def build_interpreter_popen(interpreter: Path) -> Callable[..., Any]:
    """Return a popen wrapper substituting the .venv-spike interpreter."""

    def interpreter_popen(argv: Any, *args: Any, **kwargs: Any) -> Any:
        new_argv = argv
        try:
            if argv and argv[0] == sys.executable:
                new_argv = [str(interpreter)] + list(argv[1:])
        except _GUARD_ERRORS:
            new_argv = argv
        return subprocess.Popen(new_argv, *args, **kwargs)

    return interpreter_popen


def _resolve_interpreter(demo_root: Path) -> Path | None:
    """Resolve the .venv-spike interpreter; None when absent (use default)."""
    if sys.platform == "win32":
        cand = demo_root / ".." / ".venv-spike" / "Scripts" / "python.exe"
    else:
        cand = demo_root / ".." / ".venv-spike" / "bin" / "python"
    try:
        interp = cand.resolve()
    except _GUARD_ERRORS:
        return None
    return interp if interp.exists() else None


def _window_ready_probe(demo_root: Path) -> Callable[[float], bool]:
    """Return a readiness probe polling the real window list (best-effort)."""
    from taketurn import TakeTurn

    probe_turn: Any = None

    def _probe(_timeout_s: float) -> bool:
        nonlocal probe_turn
        try:
            if probe_turn is None:
                probe_turn = TakeTurn(storage_root=str(demo_root / STORAGE_ROOT))
            matches = probe_turn.window.find_windows(title_contains=WINDOW_TITLE)
            return bool(matches)
        except _GUARD_ERRORS:
            return False
        except Exception:
            return False

    return _probe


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

    def _atomic_write(
        self, target: Path, write_fn: Callable[[Any], None], use_injected: bool
    ) -> None:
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
                mode="w",
                dir=str(target.parent),
                delete=False,
                suffix=".tmp",
                encoding="utf-8",
                newline="",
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


def _default_image_loader(path: str) -> Any:
    """Open a frame path, falling back to the raw path when it cannot be read.

    Args:
        path: Frame path to open.

    Returns:
        PIL image on success, else the original path string so the caller's
        board-delta predicate still decides (preserves T4-era headless runs
        whose synthetic paths exist only as labels).
    """
    try:
        return Image.open(path)
    except OSError:
        return path


@dataclass(frozen=True)
class CaptureSummary:
    """Summary record shape written to s6_windows.json."""

    move_count: int
    chunk_run_ids: list[str] = field(default_factory=list)
    restarts: int = 0
    frame_count: int = 0
    metrics_path: str = ""
    frames_path: str = ""
    rss_verdict: Any = None
    label_verdict: Any = None
    frames_missing: int = 0
    missing_frame_indices: list[int] = field(default_factory=list)
    rss_samples: list[int] = field(default_factory=list)
    window_observe_observation_id: str = ""
    webp_frame_count: int = 0

    def to_record(self) -> dict[str, Any]:
        """Return a JSON-serialisable mapping with paths as strings.

        Returns:
            Mapping with move_count, chunk run ids, restarts, frame counts,
            paths, plain-dict rss_verdict/label_verdict (None when absent),
            plus frames_missing, missing_frame_indices, rss_samples,
            window_observe_observation_id, and webp_frame_count.
        """
        if self.rss_verdict is not None:
            rss_record: dict[str, Any] | None = {
                "verdict": getattr(self.rss_verdict, "verdict", None),
                "slope_bytes_per_100_moves": getattr(
                    self.rss_verdict, "slope_bytes_per_100_moves", 0.0
                ),
                "first_ref": getattr(self.rss_verdict, "first_ref", 0),
                "last": getattr(self.rss_verdict, "last", 0),
                "sample_count": getattr(self.rss_verdict, "sample_count", 0),
            }
        else:
            rss_record = None
        if self.label_verdict is not None:
            label_record: dict[str, Any] | None = {
                "valid": getattr(self.label_verdict, "valid", False),
                "first_offending_index": getattr(self.label_verdict, "first_offending_index", None),
                "reason": getattr(self.label_verdict, "reason", None),
            }
        else:
            label_record = None
        return {
            "move_count": self.move_count,
            "chunk_run_ids": list(self.chunk_run_ids),
            "restarts": self.restarts,
            "frame_count": self.frame_count,
            "metrics_path": str(self.metrics_path),
            "frames_path": str(self.frames_path),
            "rss_verdict": rss_record,
            "label_verdict": label_record,
            "frames_missing": int(self.frames_missing),
            "missing_frame_indices": list(self.missing_frame_indices),
            "rss_samples": list(self.rss_samples),
            "window_observe_observation_id": str(self.window_observe_observation_id),
            "webp_frame_count": int(self.webp_frame_count),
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
        game_pid: Callable[[], int] | None = None,
        image_loader: Callable[[str], Any] | None = None,
        session_id: str = "",
        recording_policy: Any = None,
        frame_capturer: Callable[[str], bytes | None] | None = None,
        storage_root: str | Path | None = None,
    ) -> None:
        """Capture the injection seams with production defaults.

        Args:
            turn: TakeTurn facade instance exposing interact(session_id, ...)/execute.
            moves: Total moves to drive.
            out_dir: Sink output directory.
            chunk_steps: Maximum moves per chunk.
            rss_cadence: Sample RSS every N moves.
            sink: Injected sink or a new MeasurementSink.
            proc_factory: Factory returning a psutil-like process for a pid.
            clock: Monotonic clock callable.
            board_delta_fn: Board-change predicate.
            game_pid: Zero-arg callable supplying the game child pid (M1 seam).
            image_loader: One-arg callable loading a frame path to a PIL image (M2 seam).
            session_id: Attached session id from attach_by_title (threaded by main).
            recording_policy: Optional recording policy passed to turn.interact.
            frame_capturer: One-arg callable taking a move label and returning raw
                PNG bytes for that move (or None when unavailable). None (default)
                derives a capturer from turn.observe.capture at call time; stub
                facades without .observe degrade to None (loader fallback path).
        """
        self._turn = turn
        self._moves = moves
        self._out_dir = Path(out_dir)
        self._chunk_steps = chunk_steps
        self._rss_cadence = rss_cadence
        self._sink = sink if sink is not None else MeasurementSink(self._out_dir)
        self._proc_factory = (
            proc_factory if proc_factory is not None else (lambda pid: psutil.Process(pid))
        )
        self._clock = clock
        self._board_delta_fn = board_delta_fn
        self._game_pid = game_pid if game_pid is not None else (lambda: 0)
        self._image_loader = image_loader if image_loader is not None else _default_image_loader
        self._frame_capturer = frame_capturer
        self._storage_root = Path(storage_root) if storage_root is not None else None
        self._session_id = session_id
        self._recording_policy = recording_policy
        self._chunk_frame_bytes: dict[str, bytes | None] = {}
        self._completed = 0
        self._restarts = 0
        self._frames = 0
        self._chunk_run_ids: list[str] = []

    def _game_tree_rss(self, game_pid: int) -> int:
        """Return the RSS of the game process tree rooted at game_pid.

        The game entry process forks the real renderer as a child of the
        directly spawned process, so sampling the root pid alone yields a
        constant launcher RSS. Summing the root plus all recursive
        descendants captures the live game. Doubles without a children()
        method degrade to the root RSS.

        Args:
            game_pid: Pid of the directly spawned game child.

        Returns:
            Total tree RSS in bytes, or 0 when the process is gone.
        """
        try:
            root = self._proc_factory(game_pid)
        except _GUARD_ERRORS:
            return 0
        except Exception:  # noqa: BLE001
            return 0
        try:
            total = int(root.memory_info().rss)
        except _GUARD_ERRORS:
            return 0
        except Exception:  # noqa: BLE001
            return 0
        children_fn = getattr(root, "children", None)
        if not callable(children_fn):
            return total
        try:
            descendants = children_fn(recursive=True)
        except _GUARD_ERRORS:
            return total
        except Exception:  # noqa: BLE001
            return total
        for child in descendants or []:
            try:
                total += int(child.memory_info().rss)
            except _GUARD_ERRORS:
                continue
            except Exception:  # noqa: BLE001
                continue
        return total

    def _sample_rss(self, start_wall: float) -> None:
        """Sample harness and game RSS and record one metric row.

        Args:
            start_wall: Clock value at run start.
        """
        harness_rss = int(self._proc_factory(os.getpid()).memory_info().rss)
        game_pid = self._game_pid()
        if not game_pid:
            game_pid = 0
        game_rss = self._game_tree_rss(game_pid)
        wall_ms = int((self._clock() - start_wall) * 1000)
        self._sink.add_metric(self._completed, harness_rss, game_rss, wall_ms)

    @staticmethod
    def _ref_path(ref: Any) -> Any:
        """Resolve a frame reference to its path.

        Args:
            ref: Either a (label, path) tuple/list or a bare path string.

        Returns:
            The path element of a 2-tuple/list, else the reference itself.
        """
        if isinstance(ref, (tuple, list)) and len(ref) == 2:
            return ref[1]
        return ref

    def _board_unchanged(self, before: Any, after: Any) -> bool:
        """Return True when board_delta reports no change, False on any error.

        Args:
            before: Before-move frame reference ((label, path) or bare path).
            after: After-move frame reference ((label, path) or bare path).

        Returns:
            True when unchanged, False when changed or undeterminable.
        """
        try:
            before_img = self._image_loader(self._ref_path(before))
            after_img = self._image_loader(self._ref_path(after))
        except Exception:  # noqa: BLE001
            return False
        try:
            delta = self._board_delta_fn(before_img, after_img)
        except Exception:  # noqa: BLE001
            return False
        return not bool(getattr(delta, "changed", False))

    def _collect_series(self) -> tuple[list[int], list[str]]:
        """Build the game-RSS sample list and label list from sink buffers.

        Returns:
            Tuple of (game_rss_samples, labels) in insertion order.
        """
        game_rss = [int(row[2]) for row in self._sink._metric_rows]
        labels = [str(row["label"]) for row in self._sink._frame_rows]
        return game_rss, labels

    def _open_builder(self, max_steps: int | None = None) -> Any:
        """Open one interaction builder for the attached session.

        Args:
            max_steps: Raised SequenceLimits cap for this chunk. Each move
                records 2 ops (key + screenshot), so a 250-move chunk needs
                max_steps=500 > the facade default of 256. Passed via the
                public interact(session_id, max_steps=...) API; stub doubles
                absorb it as **kw. Falls back to a plain interact() call when
                the facade rejects the kwarg.

        Returns:
            Fresh InteractionBuilder bound to the session id.
        """
        kwargs: dict[str, Any] = {}
        if self._recording_policy is not None:
            # N1 retention: an EvidencePolicy (has 'retention') must travel as
            # the facade's evidence= kwarg; the default on_failure policy
            # purges successful chunks' observation PNGs (frames_missing=1000).
            # RecordingPolicy-like values keep the legacy recording= kwarg.
            # Stub doubles absorb either as **kw.
            if hasattr(self._recording_policy, "retention"):
                kwargs["evidence"] = self._recording_policy
            else:
                kwargs["recording"] = self._recording_policy
        if max_steps is not None:
            kwargs["max_steps"] = max_steps
        try:
            return self._turn.interact(self._session_id, **kwargs)
        except TypeError:
            if "max_steps" in kwargs:
                del kwargs["max_steps"]
                return self._turn.interact(self._session_id, **kwargs)
            raise

    @staticmethod
    def _finalize(builder: Any) -> Any:
        """Finalize a builder to an Interaction (run() when present, else builder)."""
        run_fn = getattr(builder, "run", None)
        if callable(run_fn):
            return run_fn()
        return builder

    def _drive_chunk(self, labels: list[str], keys: list[str]) -> Any:
        """Record one chunk's key+screenshot ops on a builder and execute it.

        Args:
            labels: Per-move labels for this chunk.
            keys: Arrow-key direction per move.

        Returns:
            The SequenceResult from turn.execute.
        """
        # IMPLEMENTATION DECISION: per-chunk builder+execute (s5 _do_interaction pattern).
        # Rationale: the installed facade exposes interact(session_id)->builder with
        # builder.window.key / builder.observe.screenshot / builder.run() + turn.execute;
        # per-move turn.interact(dict, dict) does not exist. Alternatives: one builder
        # per move — rejected, chunk granularity matches run-id/chunk contract.
        builder = self._open_builder(max_steps=2 * len(labels))
        win = getattr(builder, "window", None)
        obs = getattr(builder, "observe", None)
        for key, label in zip(keys, labels):
            if win is not None and callable(getattr(win, "key", None)):
                # N1 settle: after_ms makes the executor sleep after key
                # dispatch (timing.apply wait-execute-wait) so the game
                # processes the key and renders before the screenshot op
                # runs. No extra op is recorded, so max_steps stays 2/move.
                # Stub recorders without the kwarg fall back to a plain key.
                try:
                    win.key(key, after_ms=_SETTLE_MS)
                except TypeError:
                    win.key(key)
            if obs is not None and callable(getattr(obs, "screenshot", None)):
                obs.screenshot(label=label)
            # N1 interleaving: capture this move's frame immediately after its
            # key press so bytes reflect this move's board state, not a later
            # post-chunk state. Cached for run() to persist; never recaptured.
            # Seam-gated: only the injected frame_capturer (headless ordering
            # path) may capture here. The live default capturer calls
            # turn.observe.capture BEFORE turn.execute dispatches anything, so
            # it would snapshot the pre-chunk board 250x per chunk (the
            # webp_frame_count=13 collapse). Live frames resolve post-execute
            # from per-op screenshot artifacts in run().
            if self._frame_capturer is not None:
                self._chunk_frame_bytes[label] = self._capture_move_frame(label)
        return self._turn.execute(self._finalize(builder))

    def _restart_board(self) -> None:
        """Send a single R restart key through a one-op builder chunk."""
        try:
            builder = self._open_builder()
            win = getattr(builder, "window", None)
            if win is not None and callable(getattr(win, "key", None)):
                win.key(RESTART_KEY)
            self._turn.execute(self._finalize(builder))
        except Exception:  # noqa: BLE001, S110
            pass

    def _capture_move_frame(self, label: str) -> bytes | None:
        """Capture one move's real frame PNG bytes via the public observe seam.

        Args:
            label: Move label (move-{i:05d}) passed to observe.capture.

        Returns:
            Raw PNG bytes on success, else None (honest missing — the caller
            falls back to the image_loader path and _assemble_webp records it).
        """
        capturer = self._frame_capturer
        if capturer is None:
            observe = getattr(self._turn, "observe", None)
            capture_fn = getattr(observe, "capture", None) if observe is not None else None
            if not callable(capture_fn):
                return None

            def _default_capturer(move_label: str) -> bytes | None:
                try:
                    obs = capture_fn(self._session_id, move_label)
                except _GUARD_ERRORS:
                    return None
                except Exception:  # noqa: BLE001
                    return None
                payload = getattr(obs, "image_bytes", None)
                if payload is None and isinstance(obs, dict):
                    payload = obs.get("image_bytes")
                if isinstance(payload, (bytes, bytearray)) and len(payload) > 0:
                    return bytes(payload)
                return None

            capturer = _default_capturer
        try:
            payload = capturer(label)
        except _GUARD_ERRORS:
            return None
        except Exception:  # noqa: BLE001
            return None
        if isinstance(payload, (bytes, bytearray)) and len(payload) > 0:
            return bytes(payload)
        return None

    def _resolve_artifact_path(self, path: str) -> str:
        """Resolve a screenshot artifact_ref to a loadable filesystem path.

        Args:
            path: Artifact ref from the execute result (may be relative to
                the TakeTurn storage root).

        Returns:
            First existing candidate, else the original path unchanged.
        """
        candidates = [Path(path)]
        if self._storage_root is not None and not Path(path).is_absolute():
            candidates.append(self._storage_root / path)
        for cand in candidates:
            try:
                if cand.exists():
                    return str(cand)
            except OSError:
                continue
        return path

    @staticmethod
    def _frame_paths(result: Any, labels: list[str]) -> list[str]:
        """Map execute-result screenshot artifact_refs onto chunk labels.

        Args:
            result: SequenceResult (or stub) from turn.execute.
            labels: Per-move labels recorded on the builder.

        Returns:
            One frame path per label, preferring step artifact_refs in order.
        """
        refs: list[str] = []
        try:
            steps = getattr(result, "steps", None) or []
            for step in steps:
                ref = getattr(step, "artifact_ref", None)
                if ref:
                    refs.append(str(ref))
        except Exception:  # noqa: BLE001
            refs = []
        paths: list[str] = []
        for i, label in enumerate(labels):
            if i < len(refs):
                paths.append(refs[i])
            else:
                paths.append(f"frames/{label}.png")
        return paths

    def run(self) -> CaptureSummary:
        """Execute the chunked per-move capture and return the summary.

        Returns:
            CaptureSummary with counts, chunk run IDs, restarts, sink paths, and verdicts.
        """
        sizes = plan_chunks(self._moves, self._chunk_steps)
        start_wall = self._clock()
        stale_streak = 0
        last_restart_at = -len(ARROW_CYCLE) - 1
        prev_ref: Any = None
        for chunk_size in sizes:
            gen_labels = iter_labels(self._completed + 1, chunk_size)
            keys = [
                ARROW_CYCLE[(self._completed + i) % len(ARROW_CYCLE)] for i in range(chunk_size)
            ]
            try:
                result = self._drive_chunk(gen_labels, keys)
            except Exception:  # noqa: BLE001
                break
            # Prefer facade-reported per-move labels when the result carries them
            # (stub doubles exercise the label-verdict path this way); the real
            # SequenceResult carries none, so generated contiguous labels stand.
            reported = getattr(result, "move_labels", None)
            labels = list(reported) if reported else gen_labels
            paths = self._frame_paths(result, labels)
            for label, path in zip(labels, paths):
                persisted_path = path
                # N1: use bytes captured interleaved during _drive_chunk; a
                # missing entry is recorded honestly, never recaptured live.
                png_bytes = self._chunk_frame_bytes.pop(label, None)
                if png_bytes is not None:
                    try:
                        persisted_path = _persist_move_frame_bytes(self._out_dir, label, png_bytes)
                    except OSError:
                        persisted_path = path
                else:
                    # Live path: screenshot-op artifact_refs are storage-root
                    # relative (runs/<run_id>/observations/<op>.png); resolve
                    # against storage_root with fallback candidates so the
                    # post-render artifact bytes are persisted per move.
                    resolved = self._resolve_artifact_path(path)
                    try:
                        captured = self._image_loader(resolved)
                    except Exception:  # noqa: BLE001
                        captured = path
                    if not isinstance(captured, str) and hasattr(captured, "save"):
                        try:
                            persisted_path = _persist_move_frame(self._out_dir, label, captured)
                        except OSError:
                            persisted_path = path
                    else:
                        persisted_path = resolved if resolved != path else path
                self._sink.add_frame(label, persisted_path)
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
                if stale_streak >= len(ARROW_CYCLE) and (self._completed - last_restart_at) > len(
                    ARROW_CYCLE
                ):
                    self._restart_board()
                    self._restarts += 1
                    last_restart_at = self._completed
                    stale_streak = 0
            run_id = getattr(result, "run_id", None)
            if run_id:
                self._chunk_run_ids.append(str(run_id))
            else:
                self._chunk_run_ids.append(f"chunk-{len(self._chunk_run_ids) + 1}")
            self._sink.flush()
        game_rss, labels = self._collect_series()
        rss_verdict = classify_rss(game_rss) if len(game_rss) >= MIN_SAMPLES_FOR_FIT else None
        label_verdict = check_labels(labels)
        return CaptureSummary(
            move_count=self._completed,
            chunk_run_ids=list(self._chunk_run_ids),
            restarts=self._restarts,
            frame_count=self._frames,
            metrics_path=str(self._sink.metrics_path),
            frames_path=str(self._sink.frames_path),
            rss_verdict=rss_verdict,
            label_verdict=label_verdict,
            rss_samples=list(game_rss),
        )


def _persist_move_frame_bytes(out_dir: str | Path, label: str, png_bytes: bytes | bytearray) -> str:
    """Persist one move's raw captured PNG bytes under <out_dir>/s6_frames/.

    Args:
        out_dir: Run output directory.
        label: Move label (move-{i:05d}).
        png_bytes: Raw PNG bytes captured harness-side via observe.capture.

    Returns:
        Path string of the persisted PNG.
    """
    frame_dir = Path(out_dir) / FRAMES_DIR_NAME
    frame_dir.mkdir(parents=True, exist_ok=True)
    frame_path = frame_dir / (label + ".png")
    # R5.3: sibling temp + fsync + replace so a crash never leaves a
    # truncated destination (same-filesystem replace stays atomic).
    # IMPLEMENTATION DECISION: sibling temp keeps a PNG-suffixed name so image
    # backends that dispatch on file extension accept the temp path; the
    # ".tmp-" prefix keeps it distinct from real frame files. Rationale:
    # atomic durability without breaking format-sniffing savers. Alternatives:
    # extensionless temp (rejected: breaks extension-sniffing savers).
    fd, tmp_name = tempfile.mkstemp(
        dir=str(frame_path.parent), prefix=frame_path.name + ".tmp-", suffix=".png"
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(bytes(png_bytes))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, frame_path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return str(frame_path)


def _persist_move_frame(out_dir: str | Path, label: str, image: Any) -> str:
    """Persist one real captured frame PNG under <out_dir>/s6_frames/.

    Args:
        out_dir: Run output directory.
        label: Move label (move-{i:05d}).
        image: Real captured PIL image with a save method.

    Returns:
        Path string of the persisted PNG.
    """
    frame_dir = Path(out_dir) / FRAMES_DIR_NAME
    frame_dir.mkdir(parents=True, exist_ok=True)
    frame_path = frame_dir / (label + ".png")
    # R5.3: save to a sibling temp (the encoder needs a path), fsync, replace.
    fd, tmp_name = tempfile.mkstemp(
        dir=str(frame_path.parent), prefix=frame_path.name + ".tmp-", suffix=".png"
    )
    os.close(fd)
    try:
        image.save(tmp_name)
        # IMPLEMENTATION DECISION: reopen read-write ("r+b") because
        # os.fsync on Windows requires a writable handle; "rb" raises
        # EBADF. Rationale: fsync durability on both platforms.
        # Alternatives: skip fsync (rejected: loses crash durability).
        with open(tmp_name, "r+b") as handle:
            os.fsync(handle.fileno())
        os.replace(tmp_name, frame_path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return str(frame_path)


def _record_missing_frame(state: dict[str, Any], index: int, path: str) -> None:
    """Record one missing/unloadable frame in the assembly state.

    Args:
        state: Mutable assembly state with frames_missing/missing_frame_indices.
        index: Frame index that could not be loaded.
        path: Frame path that could not be loaded.
    """
    state["frames_missing"] = int(state.get("frames_missing", 0)) + 1
    indices = state.setdefault("missing_frame_indices", [])
    if len(indices) < MISSING_INDEX_CAP:
        indices.append(index)


def _empty_missing_state() -> dict[str, Any]:
    """Return an empty missing-frame assembly state."""
    return {"frames_missing": 0, "missing_frame_indices": []}


def _report_to_record(report: Any) -> dict[str, Any]:
    """Convert an AssemblyReport to a JSON-serialisable mapping.

    Args:
        report: AssemblyReport (or test double) with path, frame_count,
            quality_used, bytes, within_cap, and attempts fields.

    Returns:
        Plain mapping safe for json.dumps.
    """
    attempts = getattr(report, "attempts", ())
    return {
        "path": str(getattr(report, "path", "")),
        "frame_count": int(getattr(report, "frame_count", 0)),
        "quality_used": int(getattr(report, "quality_used", 0)),
        "bytes": int(getattr(report, "bytes", 0)),
        "within_cap": bool(getattr(report, "within_cap", False)),
        "attempts": [list(a) for a in attempts],
    }


def webp_frame_count(webp_path: str | Path | None) -> int:
    """Return PIL n_frames for a WebP file, or 0 on any failure.

    Args:
        webp_path: Path to the assembled .webp file.

    Returns:
        Frame count reported by PIL, or 0 when missing/corrupt.
    """
    if not webp_path:
        return 0
    try:
        path = Path(webp_path)
    except (OSError, TypeError, ValueError):
        return 0
    if not path.exists():
        return 0
    try:
        with Image.open(str(path)) as img:
            n_frames = getattr(img, "n_frames", 0)
            if isinstance(n_frames, bool) or not isinstance(n_frames, int):
                return 0
            return int(n_frames)
    except Exception:  # noqa: BLE001 - any PIL failure degrades to 0
        return 0


def _webp_count_for_record(report: Any) -> int:
    """Return PIL frame count for an assembly report, or 0 when no file."""
    if report is None:
        return 0
    return webp_frame_count(getattr(report, "path", None))


@dataclass
class AssertResult:
    """Result of the distinct-frame-hash gate over persisted per-move PNGs.

    Attributes:
        passed: True when distinct_hash_count meets min_distinct.
        total_frames: Number of per-move PNGs hashed.
        distinct_hash_count: Number of distinct SHA-256 digests observed.
        min_distinct: Minimum distinct hashes required to pass.
        duplicate_label_groups: Sorted label groups sharing one digest.
        report: Human-readable PASS/FAIL summary line.
    """

    passed: bool
    total_frames: int
    distinct_hash_count: int
    min_distinct: int
    duplicate_label_groups: list[list[str]] = field(default_factory=list)
    report: str = ""


def assert_distinct_frame_hashes(frames_dir: str | Path, min_distinct: int) -> AssertResult:
    """Hash every persisted per-move PNG and gate on distinct-hash count.

    Args:
        frames_dir: Directory holding persisted per-move PNGs.
        min_distinct: Minimum distinct hashes required to pass.

    Returns:
        AssertResult with passed flag, counts, duplicate groups, and report.
    """
    frames_path = Path(frames_dir)
    try:
        pngs = sorted(frames_path.glob("*.png"))
    except OSError as exc:
        return AssertResult(
            False, 0, 0, int(min_distinct), [], f"unreadable frames dir {frames_path}: {exc}"
        )
    if not pngs:
        return AssertResult(False, 0, 0, int(min_distinct), [], "no per-move frames found")
    hash_to_labels: dict[str, list[str]] = {}
    for png in pngs:
        try:
            digest = hashlib.sha256(png.read_bytes()).hexdigest()
        except OSError:
            return AssertResult(
                False, len(pngs), 0, int(min_distinct), [], f"unreadable frame file {png}"
            )
        hash_to_labels.setdefault(digest, []).append(png.stem)
    distinct = len(hash_to_labels)
    dupes = [sorted(v) for v in hash_to_labels.values() if len(v) > 1]
    if distinct < int(min_distinct):
        note = "may be a genuine no-op run (board did not change) or an ordering defect"
        if distinct == 1:
            note = "genuine no-op run suspected (all frames identical): " + note
        report = (
            f"distinct-frame-hash FAILED: {distinct} < {min_distinct} ({len(pngs)} frames; {note})"
        )
        return AssertResult(False, len(pngs), distinct, int(min_distinct), dupes, report)
    report = f"distinct-frame-hash PASSED: {distinct} >= {min_distinct} ({len(pngs)} frames)"
    return AssertResult(True, len(pngs), distinct, int(min_distinct), dupes, report)


def _assemble_webp(out_dir: Path, summary: CaptureSummary) -> tuple[Any, dict[str, Any]]:
    """Build the animated WebP from real persisted frames only.

    Args:
        out_dir: Directory receiving s6-windows.webp.
        summary: Completed run summary carrying the frames path.

    Returns:
        Tuple of (AssemblyReport or None, missing-frame state).
    """
    import logging as _logging

    _log = _logging.getLogger(__name__)
    try:
        lines = Path(summary.frames_path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return None, _empty_missing_state()
    paths: list[str] = []
    for line in lines:
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        frame_path = rec.get("path")
        if frame_path:
            paths.append(str(frame_path))
    if not paths:
        return None, _empty_missing_state()
    state = _empty_missing_state()
    images: list[Any] = []
    for index, frame_path in enumerate(paths):
        try:
            images.append(Image.open(frame_path))
        except OSError:
            _record_missing_frame(state, index, frame_path)
            _log.error("s6 missing frame %d: %s", index, frame_path)
            continue
    out_path = Path(out_dir) / "s6-windows.webp"
    try:
        return WebpAssembler().assemble(
            images, out_path, ladder=QUALITY_LADDER, max_bytes=DEFAULT_MAX_BYTES
        ), state
    except ValueError:
        return None, state


def build_parser() -> argparse.ArgumentParser:
    """Build the s6_per_move_capture argument parser.

    Returns:
        Configured parser with prog "s6_per_move_capture".
    """
    parser = argparse.ArgumentParser(prog="s6_per_move_capture")
    parser.add_argument("--moves", type=int, default=DEFAULT_MOVES)
    parser.add_argument("--out-dir", default="spikes/out")
    parser.add_argument("--assert", dest="check", action="store_true")
    parser.add_argument("--webp", action="store_true")
    parser.add_argument(
        "--window-observe-observation-id",
        dest="window_observe_observation_id",
        type=str,
        default="",
    )
    return parser


def main(argv: list[str] | None = None, turn: Any = None) -> int:
    """CLI composition root: parse args, launch, run, write summary.

    Args:
        argv: Argument list (defaults to sys.argv[1:]).
        turn: Injected facade handle (skips game launch when given).

    Returns:
        Process exit code (0 on success).
    """
    args = build_parser().parse_args(argv if argv is not None else sys.argv[1:])
    out_dir = Path(args.out_dir)
    total = int(args.moves)

    def _assert_failed(
        summary: CaptureSummary, missing_state: dict[str, Any] | None = None
    ) -> bool:
        label_ok = bool(getattr(summary.label_verdict, "valid", False))
        missing = int((missing_state or {}).get("frames_missing", 0))
        return summary.move_count < total or summary.frame_count == 0 or not label_ok or missing > 0

    if turn is not None:
        run = PerMoveCaptureRun(turn, moves=total, out_dir=out_dir)
        summary = run.run()
        record = summary.to_record()
        if args.webp:
            report, missing_state = _assemble_webp(out_dir, summary)
            record["assembly_report"] = _report_to_record(report) if report is not None else None
            record["frames_missing"] = int(missing_state.get("frames_missing", 0))
            record["missing_frame_indices"] = list(missing_state.get("missing_frame_indices", []))
        else:
            missing_state = _empty_missing_state()
            record["assembly_report"] = None
            record["frames_missing"] = 0
            record["missing_frame_indices"] = []
        record["window_observe_observation_id"] = str(args.window_observe_observation_id or "")
        record["webp_frame_count"] = _webp_count_for_record(report if args.webp else None)
        write_evidence(out_dir / SUMMARY_NAME, record)
        if args.check and _assert_failed(summary, missing_state):
            return 1
        if args.check:
            _frames_dir = out_dir / FRAMES_DIR_NAME
            try:
                _has_pngs = any(_frames_dir.glob("*.png"))
            except OSError:
                _has_pngs = False
            if _has_pngs and total >= 100:
                _gate = assert_distinct_frame_hashes(_frames_dir, min_distinct=max(1, total // 2))
                record["distinct_frame_hashes"] = int(_gate.distinct_hash_count)
                if not _gate.passed:
                    print(_gate.report)
                    return 1
        try:
            turn.shutdown(timeout_s=5)
        except Exception:  # noqa: BLE001, S110
            pass
        return 0

    demo_root = Path(__file__).resolve().parents[1]
    # IMPLEMENTATION DECISION: real readiness probe + interpreter popen (s5 pattern).
    # Rationale: default probe always returns False so start() always raised SP-E01,
    # and cwd=demo_root hid the game entry module. Alternatives: ready=lambda — rejected.
    _probe = _window_ready_probe(demo_root)
    _interp = _resolve_interpreter(demo_root)
    _popen_kw: dict[str, Any] = {}
    if _interp is not None:
        _popen_kw["popen"] = build_interpreter_popen(_interp)
    game = GameProcess(
        spike_name="s6", cwd=str(demo_root.parent), probe=_probe, out_dir=out_dir, **_popen_kw
    )
    live_turn: Any = None
    try:
        game.start()
        game_pid_value = game.pid
        from taketurn import TakeTurn

        # IMPLEMENTATION DECISION: TakeTurn instance + attach session id (s5 pattern).
        # Rationale: attach_by_title needs a TakeTurn whose .window.find_windows exists;
        # the old sessions.create/module fallback built the wrong object. Alternatives:
        # keep fallback — rejected, it produced AttributeError find_windows.
        live_turn = TakeTurn(storage_root=str(demo_root / STORAGE_ROOT))
        session_id = str(attach_by_title(live_turn, WINDOW_TITLE))
        # N1: probe one real window_observe observation so s6_windows.json
        # records a genuine observation id (mutates the args field; the H2
        # wiring lines below are untouched and pick it up naturally).
        if not args.window_observe_observation_id:
            try:
                _probe_obs = live_turn.observe.capture(session_id, "s6-obs-probe")
                _probe_id = getattr(_probe_obs, "observation_id", None)
                if isinstance(_probe_id, str) and _probe_id:
                    args.window_observe_observation_id = _probe_id
            except Exception:  # noqa: BLE001, S110
                pass
        # N1: live chunks capped at 100 moves (200 ops) so each execute stays
        # well under the facade 60s runtime limit with the 120ms settle
        # (a 250-move chunk trips TT-123 at ~op_0482). Tests use the default
        # CHUNK_STEPS and are unaffected.
        # N1 retention: keep per-chunk observation PNGs. The facade default
        # EvidencePolicy is retention='on_failure', which purges successful
        # chunks' runs/<run_id>/observations/ artifacts (the frames_missing
        # =1000 collapse); 'always' keeps them so run() can persist per-move
        # frames from the post-execute screenshot artifacts.
        from taketurn.sequence.model import EvidencePolicy

        run = PerMoveCaptureRun(
            live_turn,
            moves=total,
            out_dir=out_dir,
            chunk_steps=100,
            game_pid=(lambda: game_pid_value),
            image_loader=Image.open,
            session_id=session_id,
            storage_root=str(demo_root / STORAGE_ROOT),
            recording_policy=EvidencePolicy(retention="always"),
        )
        summary = run.run()
        record = summary.to_record()
        if args.webp:
            report, missing_state = _assemble_webp(out_dir, summary)
            record["assembly_report"] = _report_to_record(report) if report is not None else None
            record["frames_missing"] = int(missing_state.get("frames_missing", 0))
            record["missing_frame_indices"] = list(missing_state.get("missing_frame_indices", []))
        else:
            missing_state = _empty_missing_state()
            record["assembly_report"] = None
            record["frames_missing"] = 0
            record["missing_frame_indices"] = []
        record["window_observe_observation_id"] = str(args.window_observe_observation_id or "")
        record["webp_frame_count"] = _webp_count_for_record(report if args.webp else None)
        write_evidence(out_dir / SUMMARY_NAME, record)
        if args.check and _assert_failed(summary, missing_state):
            return 1
        if args.check:
            _frames_dir = out_dir / FRAMES_DIR_NAME
            try:
                _has_pngs = any(_frames_dir.glob("*.png"))
            except OSError:
                _has_pngs = False
            if _has_pngs and total >= 100:
                _gate = assert_distinct_frame_hashes(_frames_dir, min_distinct=max(1, total // 2))
                record["distinct_frame_hashes"] = int(_gate.distinct_hash_count)
                if not _gate.passed:
                    print(_gate.report)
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
