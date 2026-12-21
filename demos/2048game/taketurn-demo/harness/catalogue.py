"""Pure-data 12-clip catalogue spec for the Phase 7 catalogue pipeline.

This module contains only frozen dataclasses, immutable constants, and pure
lookup helpers. It performs no I/O, does not import ``taketurn``, and imports
no project-local module other than :mod:`harness.errors`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Literal

from harness.errors import CatalogueError

CLIP_MIN_SECONDS: Final[int] = 30
CLIP_MAX_SECONDS: Final[int] = 90
CLIP11_MAX_SECONDS: Final[int] = 180
CUT_PRESET: Final[str] = "social"


@dataclass(frozen=True, slots=True)
class ClipSpec:
    """Immutable specification for one entry in the 12-clip showcase catalogue."""

    clip_id: str
    title: str
    script_module: str
    command: str
    expected_exit: int
    min_seconds: int
    max_seconds: int
    preset: str
    source_policy: Literal["fresh", "retained"]
    run_count: int
    subject: Literal["gameplay", "package_tour"]
    hand_edits: str
    known_limitations: tuple[str, ...]


CLIP_SPECS: Final[tuple[ClipSpec, ...]] = (
    ClipSpec(
        clip_id="01",
        title="Uninstrumented black-box play",
        script_module="scripts.clip_01_blackbox",
        command=(
            "cd demos/2048game/taketurn-demo\n"
            "poetry run python -m scripts.clip_01_blackbox --platform windows"
        ),
        expected_exit=0,
        min_seconds=CLIP_MIN_SECONDS,
        max_seconds=CLIP_MAX_SECONDS,
        preset=CUT_PRESET,
        source_policy="fresh",
        run_count=1,
        subject="gameplay",
        hand_edits="none",
        known_limitations=(),
    ),
    ClipSpec(
        clip_id="02",
        title="TTIC seeded setup",
        script_module="scripts.clip_02_ttic_setup",
        command=(
            "cd demos/2048game/taketurn-demo\n"
            "poetry run python -m scripts.clip_02_ttic_setup --platform windows"
        ),
        expected_exit=0,
        min_seconds=CLIP_MIN_SECONDS,
        max_seconds=CLIP_MAX_SECONDS,
        preset=CUT_PRESET,
        source_policy="fresh",
        run_count=1,
        subject="gameplay",
        hand_edits="none",
        known_limitations=("F-P6-01",),
    ),
    ClipSpec(
        clip_id="03",
        title="MCP seeded setup",
        script_module="scripts.clip_03_mcp_setup",
        command=(
            "cd demos/2048game/taketurn-demo\n"
            "poetry run python -m scripts.clip_03_mcp_setup --platform windows"
        ),
        expected_exit=0,
        min_seconds=CLIP_MIN_SECONDS,
        max_seconds=CLIP_MAX_SECONDS,
        preset=CUT_PRESET,
        source_policy="fresh",
        run_count=1,
        subject="gameplay",
        hand_edits="none",
        known_limitations=(),
    ),
    ClipSpec(
        clip_id="04",
        title="Achievement unlock",
        script_module="scripts.clip_04_achievement",
        command=(
            "cd demos/2048game/taketurn-demo\n"
            "poetry run python -m scripts.clip_04_achievement --platform windows"
        ),
        expected_exit=0,
        min_seconds=CLIP_MIN_SECONDS,
        max_seconds=CLIP_MAX_SECONDS,
        preset=CUT_PRESET,
        source_policy="fresh",
        run_count=1,
        subject="gameplay",
        hand_edits="none",
        known_limitations=(),
    ),
    ClipSpec(
        clip_id="05",
        title="Twist in action",
        script_module="scripts.clip_05_twist",
        command=(
            "cd demos/2048game/taketurn-demo\n"
            "poetry run python -m scripts.clip_05_twist --platform windows"
        ),
        expected_exit=0,
        min_seconds=CLIP_MIN_SECONDS,
        max_seconds=CLIP_MAX_SECONDS,
        preset=CUT_PRESET,
        source_policy="fresh",
        run_count=1,
        subject="gameplay",
        hand_edits="none",
        known_limitations=("F-P6-01",),
    ),
    ClipSpec(
        clip_id="06",
        title="Undo and game-over",
        script_module="scripts.clip_06_undo_gameover",
        command=(
            "cd demos/2048game/taketurn-demo\n"
            "poetry run python -m scripts.clip_06_undo_gameover --platform windows"
        ),
        expected_exit=0,
        min_seconds=CLIP_MIN_SECONDS,
        max_seconds=CLIP_MAX_SECONDS,
        preset=CUT_PRESET,
        source_policy="fresh",
        run_count=1,
        subject="gameplay",
        hand_edits="none",
        known_limitations=(),
    ),
    ClipSpec(
        clip_id="07",
        title="Run-package tour",
        script_module="scripts.clip_07_package_tour",
        command=(
            "cd demos/2048game/taketurn-demo\n"
            "poetry run python -m scripts.clip_07_package_tour --platform windows"
        ),
        expected_exit=0,
        min_seconds=CLIP_MIN_SECONDS,
        max_seconds=CLIP_MAX_SECONDS,
        preset=CUT_PRESET,
        source_policy="fresh",
        run_count=1,
        subject="package_tour",
        hand_edits="none",
        known_limitations=(),
    ),
    ClipSpec(
        clip_id="08",
        title="Green-then-red double-merge regression",
        script_module="scripts.clip_08_regression",
        command=(
            "cd demos/2048game/taketurn-demo\n"
            "poetry run python -m scripts.clip_08_regression --platform windows"
        ),
        expected_exit=0,
        min_seconds=CLIP_MIN_SECONDS,
        max_seconds=CLIP_MAX_SECONDS,
        preset=CUT_PRESET,
        source_policy="fresh",
        run_count=2,
        subject="gameplay",
        hand_edits="E1, E2, E3, E4 (tests/generated/EDITS.md)",
        known_limitations=(),
    ),
    ClipSpec(
        clip_id="09",
        title="Replay pass-then-drift",
        script_module="scripts.clip_09_replay_drift",
        command=(
            "cd demos/2048game/taketurn-demo\n"
            "poetry run python -m scripts.clip_09_replay_drift --platform windows"
        ),
        expected_exit=0,
        min_seconds=CLIP_MIN_SECONDS,
        max_seconds=CLIP_MAX_SECONDS,
        preset=CUT_PRESET,
        source_policy="fresh",
        run_count=2,
        subject="gameplay",
        hand_edits="none",
        known_limitations=(),
    ),
    ClipSpec(
        clip_id="10",
        title="Concurrency and safe cleanup",
        script_module="scripts.clip_10_concurrency",
        command=(
            "cd demos/2048game/taketurn-demo\n"
            "poetry run python -m scripts.clip_10_concurrency --platform windows"
        ),
        expected_exit=0,
        min_seconds=CLIP_MIN_SECONDS,
        max_seconds=CLIP_MAX_SECONDS,
        preset=CUT_PRESET,
        source_policy="fresh",
        run_count=2,
        subject="gameplay",
        hand_edits="none",
        known_limitations=(),
    ),
    ClipSpec(
        clip_id="11",
        title="Seeded expectimax autoplayer game and replay",
        script_module="scripts.clip_11_autoplayer",
        command=(
            "cd demos/2048game/taketurn-demo\n"
            "poetry run python -m scripts.clip_11_autoplayer --platform windows\n"
            "# NOT_EXECUTED: uncapped live autoplayer game exceeds the 120 s live cap"
        ),
        expected_exit=0,
        min_seconds=CLIP_MIN_SECONDS,
        max_seconds=CLIP11_MAX_SECONDS,
        preset=CUT_PRESET,
        source_policy="retained",
        run_count=1,
        subject="gameplay",
        hand_edits="none",
        known_limitations=("F-P6-02", "60-move cap"),
    ),
    ClipSpec(
        clip_id="12",
        title="Expectimax vs baseline head-to-head",
        script_module="scripts.clip_12_head_to_head",
        command=(
            "cd demos/2048game/taketurn-demo\n"
            "poetry run python -m scripts.clip_12_head_to_head --platform windows\n"
            "# NOT_EXECUTED: uncapped live head-to-head comparison exceeds the 120 s live cap"
        ),
        expected_exit=0,
        min_seconds=CLIP_MIN_SECONDS,
        max_seconds=CLIP_MAX_SECONDS,
        preset=CUT_PRESET,
        source_policy="retained",
        run_count=2,
        subject="gameplay",
        hand_edits="none",
        known_limitations=("F-P6-02", "60-move cap"),
    ),
)

RETAINED_CANDIDATES: Final[tuple[tuple[str, str], ...]] = (
    ("02", "run_4396864306fe37f8"),
    ("05", "run_eaba208273ff9f93"),
)


def get_spec(clip_id: str) -> ClipSpec:
    """Resolve a two-digit clip identifier to its :class:`ClipSpec`.

    Args:
        clip_id: Two-digit clip identifier (``"01"`` through ``"12"``).

    Returns:
        The matching :class:`ClipSpec` from :data:`CLIP_SPECS`.

    Raises:
        CatalogueError: With ``reason="unknown_clip"`` if ``clip_id`` is not
            present in :data:`CLIP_SPECS`.
    """
    for spec in CLIP_SPECS:
        if spec.clip_id == clip_id:
            return spec
    raise CatalogueError(
        f"unknown clip id: {clip_id}",
        reason="unknown_clip",
        clip_id=clip_id,
    )
