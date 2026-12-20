"""Pure frame selection, pacing schedule, and decimation planning.

Stdlib only; never imports Pillow or performs I/O.
"""

from __future__ import annotations

import fnmatch
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from taketurn.errors import AnimationInputError


@dataclass(frozen=True, slots=True)
class FrameRef:
    """Neutral descriptor for a recorded screenshot frame.

    Attributes:
        label: Frame label (e.g., ``"start"``, ``"move-00001"``, ``"game-over"``).
        path: Filesystem path to the frame image.
        run_id: Optional run identifier that produced this frame.
        index: Zero-based frame index within the run.
    """

    label: str
    path: str | Path
    run_id: str | None = None
    index: int = 0


@dataclass(frozen=True, slots=True)
class PacingPolicy:
    """Per-frame duration schedule with start/end holds and linear speed ramps.

    Attributes:
        start_hold_ms: Duration of the first frame in milliseconds.
        base_ms: Slowest move frame duration in milliseconds.
        fast_ms: Fastest mid-game move frame duration in milliseconds.
        ramp_moves: Number of moves in the opening acceleration ramp.
        end_hold_ms: Duration of the final frame in milliseconds.
        slow_tail_moves: Number of moves in the closing deceleration tail.
    """

    start_hold_ms: int = 1500
    base_ms: int = 120
    fast_ms: int = 40
    ramp_moves: int = 20
    end_hold_ms: int = 3000
    slow_tail_moves: int = 10

    def durations(self, frame_count: int) -> tuple[int, ...]:
        """Compute per-frame durations in milliseconds for ``frame_count`` frames.

        Args:
            frame_count: Total number of frames to schedule.

        Returns:
            Tuple of integer durations in milliseconds of length ``max(0, frame_count)``.
        """
        if frame_count <= 0:
            return ()
        if frame_count == 1:
            return (self.start_hold_ms,)
        moves = frame_count - 2
        return (self.start_hold_ms, *self._move_durations(moves), self.end_hold_ms)

    def plan(self, frame_count: int) -> tuple[int, ...]:
        """Alias for :meth:`durations`."""
        return self.durations(frame_count)

    def _move_durations(self, moves: int) -> tuple[int, ...]:
        if moves <= 0:
            return ()
        full = self.ramp_moves + self.slow_tail_moves
        if moves >= full:
            ramp_len = self.ramp_moves
            tail_len = self.slow_tail_moves
            mid_len = moves - full
        else:
            scale = moves / full
            ramp_len = max(1, round(self.ramp_moves * scale))
            tail_len = moves - ramp_len
            mid_len = 0

        ramp: list[int] = []
        for k in range(ramp_len):
            if ramp_len == 1:
                value = self.base_ms
            else:
                value = round(self.base_ms + (self.fast_ms - self.base_ms) * k / (ramp_len - 1))
            ramp.append(int(value))

        middle = [self.fast_ms] * mid_len

        tail: list[int] = []
        for k in range(tail_len):
            if tail_len == 1:
                value = self.fast_ms
            else:
                value = round(self.fast_ms + (self.base_ms - self.fast_ms) * k / (tail_len - 1))
            tail.append(int(value))

        return tuple(ramp + middle + tail)


def select_frames(
    frames_by_run: Sequence[tuple[str, Sequence[FrameRef]]],
    labels: str | None = None,
) -> tuple[FrameRef, ...]:
    """Select frames across ordered runs, optionally filtering by a label glob.

    Run order and intra-run frame order are preserved verbatim (never re-sorted).

    Args:
        frames_by_run: Ordered sequence of ``(run_id, frames)`` pairs.
        labels: Optional case-sensitive ``fnmatch`` glob pattern; ``None`` selects all.

    Returns:
        Tuple of selected :class:`FrameRef` items in input order.

    Raises:
        AnimationInputError: If ``frames_by_run`` is empty, any run has zero frames,
            or the label glob matches zero frames (TT-162).
    """
    if not frames_by_run:
        raise AnimationInputError(
            reason="no_frames",
            hint="pass at least one run id with screenshots",
        )
    selected: list[FrameRef] = []
    for run_id, frames in frames_by_run:
        if not frames:
            raise AnimationInputError(
                reason="run_has_no_screenshots",
                run_id=run_id,
                hint="pass at least one run id with screenshots",
            )
        for frame in frames:
            if labels is None or fnmatch.fnmatchcase(frame.label, labels):
                selected.append(frame)
    if not selected:
        raise AnimationInputError(
            reason="empty_selection",
            label=labels or "",
            hint="check the label glob against the recorded screenshot labels",
        )
    return tuple(selected)


def decimate_indices(frame_count: int, step: int) -> tuple[int, ...]:
    """Return frame indices keeping the first, final, and every ``step``-th mid-game frame.

    Args:
        frame_count: Total number of frames.
        step: Keep-every-N divisor for mid-game frames (indices ``1..frame_count - 2``).

    Returns:
        Sorted tuple of retained zero-based frame indices.
    """
    if frame_count <= 2 or step <= 1:
        return tuple(range(max(0, frame_count)))
    keep = [0]
    for i in range(1, frame_count - 1):
        if (i - 1) % step == 0:
            keep.append(i)
    keep.append(frame_count - 1)
    return tuple(keep)
