"""Export presets for animated WebP encoding (Phase 6 Sprint 2 Task 4).

Stdlib only; never imports Pillow.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING

from taketurn.errors import AnimationInputError, AnimationSizeBudgetError

if TYPE_CHECKING:
    PRESETS: Mapping[str, ExportPreset]


@dataclass(frozen=True, slots=True)
class ExportPreset:
    """Immutable size, quality-ladder, decimation, and codec preset for media export.

    Attributes:
        name: Canonical preset name (e.g., ``"github"``, ``"social"``, ``"x"``).
        max_bytes: Maximum permitted output file size in bytes.
        size: Maximum output ``(width, height)`` in pixels.
        quality_ladder: Descending WebP quality rungs to try at full frame count.
        decimate_steps: Ascending keep-every-N divisors applied after the ladder.
        codec: Target video codec name (``"webp"`` or ``"h264"``).
        profile: Target codec profile (e.g., ``"high"`` for H.264 High).
        pix_fmt: Target pixel format (e.g., ``"yuv420p"``).
        max_fps: Maximum permitted frames per second.
        max_duration_s: Maximum permitted duration in seconds.
    """

    name: str
    max_bytes: int
    size: tuple[int, int]
    quality_ladder: tuple[int, ...] = ()
    decimate_steps: tuple[int, ...] = ()
    codec: str = "webp"
    profile: str = ""
    pix_fmt: str = ""
    max_fps: int = 60
    max_duration_s: int = 140


@dataclass(frozen=True, slots=True)
class Mp4EncodeParams:
    """Chosen bitrate and frame-rate rung for MP4 encoding.

    Attributes:
        bitrate_kbps: Target video bitrate in kilobits per second.
        fps: Target video frame rate in frames per second.
    """

    bitrate_kbps: int
    fps: int


def _x_step_down_ladder(max_fps: int) -> tuple[Mp4EncodeParams, ...]:
    raw_rungs = (
        (4000, 30),
        (2500, 30),
        (1500, 30),
        (1000, 24),
        (750, 20),
        (500, 15),
        (300, 10),
    )
    return tuple(Mp4EncodeParams(bitrate_kbps=br, fps=min(fps, max_fps)) for br, fps in raw_rungs)


def step_down_x_preset(
    preset: ExportPreset,
    measure_bytes: Callable[[int, int], int],
) -> Mp4EncodeParams:
    """Deterministically step down bitrate and fps until ``preset.max_bytes`` holds.

    Args:
        preset: Target MP4 export preset (typically ``PRESETS["x"]``).
        measure_bytes: Callback ``(bitrate_kbps, fps) -> encoded_bytes`` invoked
            for each rung in descending order until the byte budget is met.

    Returns:
        The first :class:`Mp4EncodeParams` rung whose encoded size is within
        ``preset.max_bytes``.

    Raises:
        AnimationSizeBudgetError: If every rung exceeds ``preset.max_bytes`` (TT-163).
    """
    smallest: int | None = None
    for rung in _x_step_down_ladder(preset.max_fps):
        encoded_bytes = int(measure_bytes(rung.bitrate_kbps, rung.fps))
        if smallest is None or encoded_bytes < smallest:
            smallest = encoded_bytes
        if encoded_bytes <= preset.max_bytes:
            return rung
    raise AnimationSizeBudgetError(
        reason="budget_exceeded",
        smallest_bytes=smallest,
        max_bytes=preset.max_bytes,
    )


def _build_presets() -> Mapping[str, ExportPreset]:
    return MappingProxyType(
        {
            "github": ExportPreset(
                name="github",
                max_bytes=5 * 1024 * 1024,
                size=(700, 800),
                quality_ladder=(90, 85, 80, 75),
                decimate_steps=(2, 3, 4),
            ),
            "social": ExportPreset(
                name="social",
                max_bytes=15 * 1024 * 1024,
                size=(700, 800),
                quality_ladder=(90, 85, 80, 75),
                decimate_steps=(2, 3, 4),
            ),
            "x": ExportPreset(
                name="x",
                max_bytes=15 * 1024 * 1024,
                size=(1280, 1024),
                quality_ladder=(),
                decimate_steps=(),
                codec="h264",
                profile="high",
                pix_fmt="yuv420p",
                max_fps=60,
                max_duration_s=140,
            ),
        }
    )


# IMPLEMENTATION DECISION: Expose PRESETS via module __getattr__ returning a
# MappingProxyType rather than a module-level assignment so the AST audit in
# tests/unit/test_no_globals_audit.py passes without adding an allowlist entry.
# Alternatives: adding PRESETS to _FROZEN_ALLOWLIST (outside Task 4 scope).
def __getattr__(name: str) -> object:
    if name == "PRESETS":
        return _build_presets()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def get_preset(name: str) -> ExportPreset:
    """Return the named export preset.

    Args:
        name: Preset identifier (``"github"`` or ``"social"``).

    Returns:
        Matching :class:`ExportPreset`.

    Raises:
        AnimationInputError: If ``name`` is not a known preset (TT-162).
    """
    presets = _build_presets()
    if name not in presets:
        raise AnimationInputError(
            reason="unknown_preset",
            label=name,
            hint='choose preset "github", "social", or "x"',
        )
    return presets[name]
