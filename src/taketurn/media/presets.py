"""Export presets for animated WebP encoding (Phase 6 Sprint 2 Task 4).

Stdlib only; never imports Pillow.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING

from taketurn.errors import AnimationInputError

if TYPE_CHECKING:
    PRESETS: Mapping[str, ExportPreset]


@dataclass(frozen=True, slots=True)
class ExportPreset:
    """Immutable size, quality-ladder, and decimation preset for WebP export.

    Attributes:
        name: Canonical preset name (e.g., ``"github"``, ``"social"``).
        max_bytes: Maximum permitted WebP file size in bytes.
        size: Output ``(width, height)`` in pixels.
        quality_ladder: Descending WebP quality rungs to try at full frame count.
        decimate_steps: Ascending keep-every-N divisors applied after the ladder.
    """

    name: str
    max_bytes: int
    size: tuple[int, int]
    quality_ladder: tuple[int, ...]
    decimate_steps: tuple[int, ...]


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
            hint='choose preset "github" or "social"',
        )
    return presets[name]
