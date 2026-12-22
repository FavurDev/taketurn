"""Data-only regression scenario catalogue for Phase 5 Sprint 2 (ADR-505).

Defines the three deterministic 2048 regression scenarios and their target
patches:

- ``double_merge`` (``test_regress_double_merge``) -> ``patch-1``:
  Uses ``DOUBLE_MERGE_BOARD`` with top row ``[2, 2, 4, 0]`` instead of
  ``SEEDED_BOARD`` (whose row ``[2, 2, 0, 0]`` has no adjacent ``4``, so an
  unconsumed-merge bug would not change the result). Sliding left merges the
  first pair once to ``[4, 4, 0, 0]``; patch-1 yields ``[8, 0, 0, 0]``.
  Because a physical move spawns a tile, row sub-pointers ``/board/0/0`` and
  ``/board/0/1`` are asserted rather than exact full-board equality.
- ``undo_score`` (``test_regress_undo_score``) -> ``patch-2``:
  Slides left on ``SEEDED_BOARD`` then presses physical undo ``u``. Shipped
  code restores both board and score; patch-2 restores the board but leaves
  the post-move score.
- ``achievement`` (``test_regress_achievement``) -> ``patch-3``:
  Slides left on ``NEAR_UNLOCK_BOARD`` (``[64, 64, 0, 0]``) to unlock
  ``"Tile 128"``; patch-3's predicate never fires.

No assertion in this catalogue may select ``/high_score`` (host-persisted and
nondeterministic).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from scripts._clip_common import DEFAULT_SEED, MOVE_AFTER_MS, SEEDED_BOARD, load_board_args
from scripts.clip_04_achievement import NEAR_UNLOCK_BOARD, TARGET_ACHIEVEMENT
from scripts.clip_06_undo_gameover import UNDO_KEY

DOUBLE_MERGE_BOARD: tuple[tuple[int, ...], ...] = (
    (2, 2, 4, 0),
    (0, 0, 0, 0),
    (0, 0, 0, 0),
    (0, 0, 0, 0),
)

SCENARIO_NAMES: tuple[str, ...] = ("double_merge", "undo_score", "achievement")

_VALID_STEP_KINDS: tuple[str, ...] = ("instrument_call", "window_key", "screenshot")
_VALID_PATCH_TARGETS: tuple[str, ...] = ("patch-1", "patch-2", "patch-3")
_UNSET: Any = object()


def _to_board_tuples(
    board: list[list[int]] | tuple[tuple[int, ...], ...],
) -> tuple[tuple[int, ...], ...]:
    """Convert a 4x4 board grid into an immutable tuple-of-tuples."""
    return tuple(tuple(int(cell) for cell in row) for row in board)


@dataclass(frozen=True, slots=True)
class ScenarioStep:
    """Declarative descriptor for one interaction step in a regression scenario."""

    kind: str
    name: str
    label: str
    arguments: Mapping[str, Any] = field(default_factory=dict)
    after_ms: int = 0

    def __post_init__(self) -> None:
        if self.kind not in _VALID_STEP_KINDS:
            raise ValueError(f"Unsupported step kind: {self.kind!r}")
        if not isinstance(self.label, str) or not self.label:
            raise ValueError("ScenarioStep.label must be a non-empty string")
        if (
            isinstance(self.after_ms, bool)
            or not isinstance(self.after_ms, int)
            or self.after_ms < 0
        ):
            raise ValueError("ScenarioStep.after_ms must be a non-negative int")
        if self.kind == "instrument_call":
            if not isinstance(self.name, str) or not self.name:
                raise ValueError("instrument_call step requires a non-empty tool name")
            if not isinstance(self.arguments, Mapping):
                raise ValueError("instrument_call step arguments must be a mapping")
        elif self.kind == "window_key":
            if not isinstance(self.name, str) or not self.name:
                raise ValueError("window_key step requires a non-empty key name")


@dataclass(frozen=True, slots=True)
class ScenarioAssertion:
    """Declarative RFC 6901 pointer assertion against a recorded get_state step."""

    step_index: int
    pointer: str
    equals: Any = _UNSET
    contains: Any = _UNSET

    def __post_init__(self) -> None:
        if (
            isinstance(self.step_index, bool)
            or not isinstance(self.step_index, int)
            or self.step_index < 0
        ):
            raise ValueError("ScenarioAssertion.step_index must be a non-negative int")
        if not isinstance(self.pointer, str) or not self.pointer.startswith("/"):
            raise ValueError(f"ScenarioAssertion.pointer must start with '/': {self.pointer!r}")
        if self.pointer == "/high_score" or self.pointer.startswith("/high_score/"):
            raise ValueError(f"Assertion pointer must not select /high_score: {self.pointer!r}")
        has_equals = self.equals is not _UNSET
        has_contains = self.contains is not _UNSET
        if has_equals == has_contains:
            raise ValueError("ScenarioAssertion requires exactly one of 'equals' or 'contains'")


@dataclass(frozen=True, slots=True)
class RegressionScenario:
    """Immutable specification of one 2048 regression scenario."""

    name: str
    module: str
    catches: str
    game_seed: int
    board: tuple[tuple[int, ...], ...]
    steps: tuple[ScenarioStep, ...]
    assertions: tuple[ScenarioAssertion, ...]
    description: str

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name:
            raise ValueError("RegressionScenario.name must be a non-empty string")
        if not isinstance(self.module, str) or not self.module.startswith("test_regress_"):
            raise ValueError(
                f"RegressionScenario.module must start with 'test_regress_': {self.module!r}"
            )
        if self.catches not in _VALID_PATCH_TARGETS:
            raise ValueError(
                f"RegressionScenario.catches must be one of {_VALID_PATCH_TARGETS}: {self.catches!r}"
            )
        if len(self.board) != 4 or any(
            len(row) != 4
            or any(isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in row)
            for row in self.board
        ):
            raise ValueError("RegressionScenario.board must be a 4x4 grid of non-negative ints")
        if not self.steps or not all(isinstance(s, ScenarioStep) for s in self.steps):
            raise ValueError("RegressionScenario.steps must be a non-empty tuple of ScenarioStep")
        if not self.assertions or not all(
            isinstance(a, ScenarioAssertion) for a in self.assertions
        ):
            raise ValueError(
                "RegressionScenario.assertions must be a non-empty tuple of ScenarioAssertion"
            )
        if not isinstance(self.description, str) or not self.description:
            raise ValueError("RegressionScenario.description must be a non-empty string")


_DOUBLE_MERGE_SCENARIO = RegressionScenario(
    name="double_merge",
    module="test_regress_double_merge",
    catches="patch-1",
    game_seed=DEFAULT_SEED,
    board=DOUBLE_MERGE_BOARD,
    steps=(
        ScenarioStep(
            kind="instrument_call",
            name="load_board",
            label="setup",
            arguments=load_board_args([list(row) for row in DOUBLE_MERGE_BOARD], score=0),
        ),
        ScenarioStep(
            kind="instrument_call",
            name="get_state",
            label="state-pre",
            arguments={},
        ),
        ScenarioStep(
            kind="window_key",
            name="left",
            label="move-00001",
            after_ms=MOVE_AFTER_MS,
        ),
        ScenarioStep(
            kind="instrument_call",
            name="get_state",
            label="state-post",
            arguments={},
        ),
        ScenarioStep(
            kind="screenshot",
            name="",
            label="final",
        ),
    ),
    assertions=(
        ScenarioAssertion(step_index=1, pointer="/move_count", equals=0),
        ScenarioAssertion(step_index=3, pointer="/board/0/0", equals=4),
        ScenarioAssertion(step_index=3, pointer="/board/0/1", equals=4),
        ScenarioAssertion(step_index=3, pointer="/score", equals=4),
        ScenarioAssertion(step_index=3, pointer="/move_count", equals=1),
    ),
    description=(
        "Row [2,2,4,0] slid left: shipped merges the first pair once to [4,4,0,0]; "
        "patch-1 (unconsumed merged tile) yields [8,0,0,0]. Score 4 and move_count 0->1."
    ),
)

_UNDO_SCORE_SCENARIO = RegressionScenario(
    name="undo_score",
    module="test_regress_undo_score",
    catches="patch-2",
    game_seed=DEFAULT_SEED,
    board=_to_board_tuples(SEEDED_BOARD),
    steps=(
        ScenarioStep(
            kind="instrument_call",
            name="load_board",
            label="setup",
            arguments=load_board_args([list(row) for row in SEEDED_BOARD], score=0),
        ),
        ScenarioStep(
            kind="instrument_call",
            name="get_state",
            label="state-pre",
            arguments={},
        ),
        ScenarioStep(
            kind="window_key",
            name="left",
            label="move-00001",
            after_ms=MOVE_AFTER_MS,
        ),
        ScenarioStep(
            kind="window_key",
            name=UNDO_KEY,
            label="undo-00001",
            after_ms=MOVE_AFTER_MS,
        ),
        ScenarioStep(
            kind="instrument_call",
            name="get_state",
            label="state-post",
            arguments={},
        ),
        ScenarioStep(
            kind="screenshot",
            name="",
            label="final",
        ),
    ),
    assertions=(
        ScenarioAssertion(step_index=4, pointer="/score", equals=0),
        ScenarioAssertion(
            step_index=4, pointer="/board", equals=[list(row) for row in SEEDED_BOARD]
        ),
        ScenarioAssertion(step_index=4, pointer="/history_depth", equals=0),
    ),
    description=(
        "Left move then physical undo 'u': shipped restores grid and score to the "
        "loaded state; patch-2 restores the grid but leaves the post-move score."
    ),
)

_ACHIEVEMENT_SCENARIO = RegressionScenario(
    name="achievement",
    module="test_regress_achievement",
    catches="patch-3",
    game_seed=DEFAULT_SEED,
    board=_to_board_tuples(NEAR_UNLOCK_BOARD),
    steps=(
        ScenarioStep(
            kind="instrument_call",
            name="load_board",
            label="setup",
            arguments=load_board_args([list(row) for row in NEAR_UNLOCK_BOARD], score=0),
        ),
        ScenarioStep(
            kind="instrument_call",
            name="get_state",
            label="state-pre",
            arguments={},
        ),
        ScenarioStep(
            kind="window_key",
            name="left",
            label="move-00001",
            after_ms=MOVE_AFTER_MS,
        ),
        ScenarioStep(
            kind="instrument_call",
            name="get_state",
            label="state-post",
            arguments={},
        ),
        ScenarioStep(
            kind="screenshot",
            name="",
            label="final",
        ),
    ),
    assertions=(
        ScenarioAssertion(
            step_index=3, pointer="/achievements_unlocked", contains=TARGET_ACHIEVEMENT
        ),
    ),
    description=(
        "Clip-04 near-unlock board [64,64,0,0] slid left unlocks 'Tile 128'; "
        "patch-3's predicate never fires."
    ),
)

SCENARIOS: tuple[RegressionScenario, ...] = (
    _DOUBLE_MERGE_SCENARIO,
    _UNDO_SCORE_SCENARIO,
    _ACHIEVEMENT_SCENARIO,
)

_SCENARIOS_BY_NAME: dict[str, RegressionScenario] = {s.name: s for s in SCENARIOS}


def scenario_for(name: str) -> RegressionScenario:
    """Return the :class:`RegressionScenario` matching ``name``.

    Args:
        name: Scenario identifier (``double_merge``, ``undo_score``, or ``achievement``).

    Returns:
        The matching :class:`RegressionScenario`.

    Raises:
        KeyError: If ``name`` is not in :data:`SCENARIO_NAMES`.
    """
    if name not in _SCENARIOS_BY_NAME:
        raise KeyError(name)
    return _SCENARIOS_BY_NAME[name]


def select_scenarios(selector: str) -> tuple[RegressionScenario, ...]:
    """Select one scenario by name or all scenarios when ``selector == 'all'``.

    Args:
        selector: ``"all"`` or a scenario name from :data:`SCENARIO_NAMES`.

    Returns:
        Tuple of selected :class:`RegressionScenario` entries in canonical order.

    Raises:
        KeyError: If ``selector`` is neither ``"all"`` nor a known scenario name.
    """
    if selector == "all":
        return SCENARIOS
    return (scenario_for(selector),)
