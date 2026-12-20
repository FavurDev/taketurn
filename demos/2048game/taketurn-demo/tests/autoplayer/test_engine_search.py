"""Headless TDD red-phase unit tests for autoplayer.engine.search and heuristic.

Covers Phase 6 Sprint 2 Task 3:
- Curated positions (obvious corner merge, only legal move, avoidable game over) [AC-1].
- Terminal state raises NoLegalMove carrying state [AC-2].
- Determinism across repeated calls and fresh EngineSettings instances [AC-3].
- EngineSettings validation, depth schedule boundaries, immutability, settings_hash.
- Decision immutability and field contract.
- HeuristicWeights validation, four_spawn_probability, and six-term evaluate().
- Internal search invariants: TIE_ORDER, transposition cache, _max_node terminal_value,
  _chance_node empty outcomes and chance_cutoff.
- AST source scan ensuring perf_counter is used only to fill elapsed_ms [AC-5].
- Package re-exports in autoplayer.engine.__all__ and engine directory file presence.
"""

from __future__ import annotations

import ast
import copy
import dataclasses
import math
from pathlib import Path

import pytest

from autoplayer.engine import (
    CANONICAL_SPEC,
    TIE_ORDER,
    Decision,
    EngineSettings,
    HeuristicWeights,
    NoLegalMove,
    RulesSpec,
    RulesSpecMismatch,
    apply_spawn,
    choose_move,
    evaluate,
    four_spawn_probability,
    from_board,
    legal_moves,
    spawn_outcomes,
)
from autoplayer.engine.rules_spec import CANONICAL_RULES_PAYLOAD

CURATED_CORNER_MERGE_BOARD: list[list[int]] = [
    [4, 2, 2, 0],
    [0, 0, 0, 0],
    [0, 0, 0, 0],
    [0, 0, 0, 0],
]
CURATED_ONLY_LEGAL_BOARD: list[list[int]] = [
    [0, 0, 0, 0],
    [0, 0, 0, 0],
    [0, 0, 0, 0],
    [2, 4, 8, 16],
]
CURATED_AVOID_GAMEOVER_BOARD: list[list[int]] = [
    [2, 4, 8, 16],
    [4, 8, 16, 32],
    [8, 16, 32, 64],
    [32, 64, 128, 0],
]
TERMINAL_BOARD: list[list[int]] = [
    [2, 4, 2, 4],
    [4, 2, 4, 2],
    [2, 4, 2, 4],
    [4, 2, 4, 2],
]
MIDGAME_BOARD: list[list[int]] = [
    [2, 4, 8, 16],
    [4, 8, 16, 32],
    [8, 16, 32, 64],
    [16, 32, 64, 0],
]

_NON_CANONICAL_WEIGHTS = [{"value": 2, "weight": 0.8}, {"value": 4, "weight": 0.2}]


def _non_canonical_spec() -> RulesSpec:
    """Return a structurally valid RulesSpec with non-canonical 0.8/0.2 spawn weights."""
    payload = copy.deepcopy(CANONICAL_RULES_PAYLOAD)
    spawn = payload["spawn"]
    assert isinstance(spawn, dict)
    spawn["values"] = copy.deepcopy(_NON_CANONICAL_WEIGHTS)
    return RulesSpec.from_payload(payload)


# ---------------------------------------------------------------------------
# Curated positions (AC-1) and terminal state (AC-2)
# ---------------------------------------------------------------------------


def test_curated_corner_merge_returns_left() -> None:
    # Arrange
    state = from_board(CURATED_CORNER_MERGE_BOARD)
    settings = EngineSettings()

    # Act
    decision = choose_move(state, CANONICAL_SPEC, settings)

    # Assert
    assert decision.direction == "left"


def test_curated_only_legal_move_returns_up() -> None:
    # Arrange
    state = from_board(CURATED_ONLY_LEGAL_BOARD)
    settings = EngineSettings()

    # Act
    decision = choose_move(state, CANONICAL_SPEC, settings)

    # Assert
    assert legal_moves(state) == ("up",)
    assert decision.direction == "up"


def test_curated_avoidable_game_over_returns_down() -> None:
    # Arrange
    state = from_board(CURATED_AVOID_GAMEOVER_BOARD)
    settings = EngineSettings()

    # Act
    decision = choose_move(state, CANONICAL_SPEC, settings)

    # Assert
    assert decision.direction == "down"


def test_terminal_state_raises_no_legal_move() -> None:
    # Arrange
    state = from_board(TERMINAL_BOARD)
    settings = EngineSettings()

    # Act & Assert
    with pytest.raises(NoLegalMove) as exc_info:
        choose_move(state, CANONICAL_SPEC, settings)
    assert exc_info.value.state == state


# ---------------------------------------------------------------------------
# Determinism (AC-3)
# ---------------------------------------------------------------------------


def test_determinism_same_state_and_settings() -> None:
    # Arrange
    state = from_board(MIDGAME_BOARD)
    settings = EngineSettings()

    # Act
    first = choose_move(state, CANONICAL_SPEC, settings)
    second = choose_move(state, CANONICAL_SPEC, settings)

    # Assert
    assert first.direction == second.direction
    assert first.depth == second.depth
    assert first.nodes == second.nodes
    assert first.expected_value == second.expected_value
    assert first.cache_hits == second.cache_hits


def test_determinism_across_fresh_settings_instances() -> None:
    # Arrange
    state = from_board(MIDGAME_BOARD)
    settings_a = EngineSettings()
    settings_b = EngineSettings()

    # Act
    first = choose_move(state, CANONICAL_SPEC, settings_a)
    second = choose_move(state, CANONICAL_SPEC, settings_b)

    # Assert
    assert settings_a.settings_hash == settings_b.settings_hash
    assert first.direction == second.direction
    assert first.depth == second.depth
    assert first.nodes == second.nodes


# ---------------------------------------------------------------------------
# Decision and EngineSettings contracts
# ---------------------------------------------------------------------------


def test_decision_fields() -> None:
    # Arrange
    state = from_board(CURATED_CORNER_MERGE_BOARD)
    settings = EngineSettings()

    # Act
    decision = choose_move(state, CANONICAL_SPEC, settings)

    # Assert
    assert decision.direction in TIE_ORDER
    assert isinstance(decision.expected_value, float)
    assert isinstance(decision.depth, int)
    assert decision.depth == 2
    assert decision.nodes > 0
    assert isinstance(decision.elapsed_ms, float)
    assert decision.elapsed_ms >= 0.0
    assert decision.cache_hits >= 0
    assert tuple(f.name for f in dataclasses.fields(Decision)) == (
        "direction",
        "expected_value",
        "depth",
        "nodes",
        "elapsed_ms",
        "cache_hits",
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        decision.direction = "down"  # type: ignore[misc]


def test_settings_is_frozen() -> None:
    # Arrange
    settings = EngineSettings()

    # Act & Assert
    with pytest.raises(dataclasses.FrozenInstanceError):
        settings.chance_cutoff = 0.5  # type: ignore[misc]


def test_settings_depth_schedule_boundaries() -> None:
    # Arrange
    settings = EngineSettings()

    # Act
    depths = {e: settings.depth_for(e) for e in (16, 7, 6, 4, 3, 0)}

    # Assert
    assert depths == {16: 2, 7: 2, 6: 2, 4: 2, 3: 3, 0: 3}


def test_settings_validation_rejects_bad_values() -> None:
    # Arrange
    bad_cases: list[dict[str, object]] = [
        {"chance_cutoff": 0.0},
        {"chance_cutoff": 1.5},
        {"chance_cutoff": float("nan")},
        {"terminal_value": float("inf")},
        {"terminal_value": float("nan")},
        {"depth_schedule": ()},
        {"depth_schedule": ((4, 2), (7, 3))},
        {"depth_schedule": ((7, -1),)},
        {"depth_schedule": ((7, 2), (7, 3))},
        {"weights": "x"},
    ]

    # Act & Assert
    for kwargs in bad_cases:
        with pytest.raises(ValueError):
            EngineSettings(**kwargs)  # type: ignore[arg-type]


def test_settings_hash_stable_and_sensitive() -> None:
    # Arrange
    base = EngineSettings()

    # Act
    hash_1 = base.settings_hash
    hash_2 = EngineSettings().settings_hash
    variants = [
        EngineSettings(chance_cutoff=1e-5).settings_hash,
        EngineSettings(depth_schedule=((7, 2), (4, 3), (0, 3))).settings_hash,
        EngineSettings(weights=HeuristicWeights(empty_weight=1.0)).settings_hash,
        EngineSettings(terminal_value=-500_000.0).settings_hash,
    ]

    # Assert
    assert hash_1 == hash_2
    assert len(hash_1) == 64
    assert all(ch in "0123456789abcdef" for ch in hash_1)
    for variant_hash in variants:
        assert variant_hash != hash_1


def test_choose_move_rejects_non_canonical_spec() -> None:
    # Arrange
    spec = _non_canonical_spec()
    state = from_board(CURATED_CORNER_MERGE_BOARD)
    settings = EngineSettings()

    # Act & Assert
    with pytest.raises(RulesSpecMismatch):
        choose_move(state, spec, settings)


def test_choose_move_rejects_malformed_state() -> None:
    # Arrange
    settings = EngineSettings()

    # Act & Assert
    with pytest.raises(ValueError):
        choose_move((1, 2, 3), CANONICAL_SPEC, settings)


# ---------------------------------------------------------------------------
# Tie order, transposition cache, and internal search nodes
# ---------------------------------------------------------------------------


def test_tie_order_is_up_left_right_down() -> None:
    # Arrange
    state = from_board([[2, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]])
    settings = EngineSettings()

    # Act
    decision = choose_move(state, CANONICAL_SPEC, settings)

    # Assert
    assert TIE_ORDER == ("up", "left", "right", "down")
    assert legal_moves(state) == ("down", "right")
    assert decision.direction == "right"


def test_transposition_cache_is_per_decision_and_deterministic() -> None:
    # Arrange
    state = from_board(MIDGAME_BOARD)
    settings = EngineSettings()

    # Act
    first = choose_move(state, CANONICAL_SPEC, settings)
    second = choose_move(state, CANONICAL_SPEC, settings)

    # Assert
    assert first.cache_hits == second.cache_hits
    assert first.nodes == second.nodes


def test_max_node_terminal_state_returns_terminal_value() -> None:
    # Arrange
    from autoplayer.engine.search import _max_node, _SearchContext

    settings = EngineSettings()
    state = from_board(TERMINAL_BOARD)
    ctx = _SearchContext(
        spec=CANONICAL_SPEC,
        weights=settings.weights,
        p4=0.1,
        chance_cutoff=settings.chance_cutoff,
        terminal_value=settings.terminal_value,
    )

    # Act
    value = _max_node(state, 2, ctx)

    # Assert
    assert value == settings.terminal_value


def test_chance_node_no_spawn_outcomes_returns_heuristic() -> None:
    # Arrange
    from autoplayer.engine.search import _chance_node, _SearchContext

    settings = EngineSettings()
    post = from_board(TERMINAL_BOARD)
    ctx = _SearchContext(
        spec=CANONICAL_SPEC,
        weights=settings.weights,
        p4=0.1,
        chance_cutoff=settings.chance_cutoff,
        terminal_value=settings.terminal_value,
    )

    # Act
    value = _chance_node(post, 1, ctx)

    # Assert
    assert spawn_outcomes(post, CANONICAL_SPEC) == []
    assert value == evaluate(post, ctx.weights, ctx.p4)


def test_chance_node_applies_cutoff() -> None:
    # Arrange
    from autoplayer.engine.search import _chance_node, _max_node, _SearchContext

    post = from_board([[2, 4, 2, 4], [4, 2, 4, 2], [2, 4, 2, 4], [4, 2, 4, 0]])
    settings_hi = EngineSettings(chance_cutoff=0.5)
    settings_lo = EngineSettings(chance_cutoff=1e-4)
    child2 = apply_spawn(post, 15, 2)
    child4 = apply_spawn(post, 15, 4)

    ctx_hi = _SearchContext(
        spec=CANONICAL_SPEC,
        weights=settings_hi.weights,
        p4=0.1,
        chance_cutoff=settings_hi.chance_cutoff,
        terminal_value=settings_hi.terminal_value,
    )
    ctx_lo = _SearchContext(
        spec=CANONICAL_SPEC,
        weights=settings_lo.weights,
        p4=0.1,
        chance_cutoff=settings_lo.chance_cutoff,
        terminal_value=settings_lo.terminal_value,
    )
    ref_ctx_2 = _SearchContext(
        spec=CANONICAL_SPEC,
        weights=settings_lo.weights,
        p4=0.1,
        chance_cutoff=settings_lo.chance_cutoff,
        terminal_value=settings_lo.terminal_value,
    )
    ref_ctx_4 = _SearchContext(
        spec=CANONICAL_SPEC,
        weights=settings_lo.weights,
        p4=0.1,
        chance_cutoff=settings_lo.chance_cutoff,
        terminal_value=settings_lo.terminal_value,
    )

    # Act
    v_hi = _chance_node(post, 1, ctx_hi)
    v_lo = _chance_node(post, 1, ctx_lo)
    r2 = _max_node(child2, 1, ref_ctx_2)
    r4 = _max_node(child4, 1, ref_ctx_4)

    # Assert
    assert v_hi == pytest.approx(0.9 * r2 + 0.1 * evaluate(child4, settings_hi.weights, 0.1))
    assert v_lo == pytest.approx(0.9 * r2 + 0.1 * r4)
    assert ctx_hi.nodes < ctx_lo.nodes


# ---------------------------------------------------------------------------
# Heuristic unit tests
# ---------------------------------------------------------------------------


def test_heuristic_weights_defaults_and_frozen() -> None:
    # Arrange & Act
    weights = HeuristicWeights()

    # Assert
    assert weights.empty_weight == 2.7
    assert weights.monotonicity_weight == 1.0
    assert weights.smoothness_weight == 0.1
    assert weights.merge_weight == 0.5
    assert weights.corner_weight == 1.0
    assert weights.twist_weight == 2.0
    with pytest.raises(dataclasses.FrozenInstanceError):
        weights.empty_weight = 1.0  # type: ignore[misc]


def test_heuristic_weights_rejects_bad_values() -> None:
    # Arrange
    bad_values: list[object] = [float("nan"), float("inf"), float("-inf"), "x", True]

    # Act & Assert
    for bad in bad_values:
        with pytest.raises(ValueError, match="empty_weight"):
            HeuristicWeights(empty_weight=bad)  # type: ignore[arg-type]


def test_four_spawn_probability_canonical() -> None:
    # Arrange
    bad_spec = _non_canonical_spec()

    # Act
    p4 = four_spawn_probability(CANONICAL_SPEC)

    # Assert
    assert p4 == pytest.approx(0.1)
    with pytest.raises(RulesSpecMismatch):
        four_spawn_probability(bad_spec)


def test_evaluate_all_zero_returns_zero() -> None:
    # Arrange
    state = (0,) * 16
    weights = HeuristicWeights()

    # Act
    score = evaluate(state, weights, 0.1)

    # Assert
    assert score == 0.0


def test_heuristic_empty_cells_preferred() -> None:
    # Arrange
    sparse = from_board([[2, 4, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]])
    full = from_board([[2, 4, 8, 16], [4, 8, 16, 32], [8, 16, 32, 64], [16, 32, 64, 128]])
    weights = HeuristicWeights()

    # Act
    sparse_score = evaluate(sparse, weights, 0.1)
    full_score = evaluate(full, weights, 0.1)

    # Assert
    assert sparse_score > full_score


def test_heuristic_corner_preferred() -> None:
    # Arrange
    corner = from_board([[16, 4, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]])
    edge = from_board([[0, 16, 4, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]])
    weights = HeuristicWeights()

    # Act
    corner_score = evaluate(corner, weights, 0.0)
    edge_score = evaluate(edge, weights, 0.0)

    # Assert
    assert corner_score > edge_score


def test_heuristic_twist_term_penalises_corner_lane_empties() -> None:
    # Arrange
    with_lane_empty = from_board([[16, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]])
    without_lane_empty = from_board([[16, 2, 4, 8], [2, 0, 0, 0], [4, 0, 0, 0], [8, 0, 0, 0]])
    weights = HeuristicWeights()

    # Act
    s1 = evaluate(with_lane_empty, weights, 0.1)
    s0 = evaluate(with_lane_empty, weights, 0.0)
    t1 = evaluate(without_lane_empty, weights, 0.1)
    t0 = evaluate(without_lane_empty, weights, 0.0)

    # Assert
    assert math.isclose(s0 - s1, weights.twist_weight * 6 * 0.1, abs_tol=1e-12)
    assert t1 == t0


def test_heuristic_monotonicity_and_merge_potential() -> None:
    # Arrange
    monotone = from_board([[2, 4, 8, 16], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]])
    zigzag = from_board([[16, 2, 16, 2], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]])
    mergeable = from_board([[8, 8, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]])
    non_mergeable = from_board([[8, 4, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]])
    weights = HeuristicWeights()

    # Act
    monotone_score = evaluate(monotone, weights, 0.0)
    zigzag_score = evaluate(zigzag, weights, 0.0)
    mergeable_score = evaluate(mergeable, weights, 0.0)
    non_mergeable_score = evaluate(non_mergeable, weights, 0.0)

    # Assert
    assert monotone_score > zigzag_score
    assert mergeable_score > non_mergeable_score


# ---------------------------------------------------------------------------
# Source constraint (AC-5) and package surface
# ---------------------------------------------------------------------------


def test_perf_counter_only_measures() -> None:
    # Arrange
    search_path = Path(__file__).resolve().parents[2] / "autoplayer" / "engine" / "search.py"
    source = search_path.read_text(encoding="utf-8")
    tree = ast.parse(source)

    # Act
    perf_calls: list[ast.Call] = []
    perf_refs: list[ast.AST] = []
    forbidden_refs: list[str] = []
    functions: dict[str, ast.FunctionDef] = {}

    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            functions[node.name] = node
        elif isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in {"datetime", "random"}:
                    forbidden_refs.append(f"import {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".")[0]
            if root in {"datetime", "random"}:
                forbidden_refs.append(f"from {node.module} import ...")
            if root == "time":
                for alias in node.names:
                    if alias.name in {"time", "monotonic", "sleep"}:
                        forbidden_refs.append(f"from time import {alias.name}")
        elif isinstance(node, ast.Attribute):
            if node.attr == "perf_counter":
                perf_refs.append(node)
            elif node.attr in {"time", "monotonic", "sleep"} and isinstance(node.value, ast.Name):
                if node.value.id == "time":
                    forbidden_refs.append(f"time.{node.attr}")
        elif isinstance(node, ast.Name):
            if node.id == "perf_counter":
                perf_refs.append(node)
            elif node.id in {"datetime", "random"}:
                forbidden_refs.append(node.id)
        elif isinstance(node, ast.Call):
            fn = node.func
            if (isinstance(fn, ast.Name) and fn.id == "perf_counter") or (
                isinstance(fn, ast.Attribute) and fn.attr == "perf_counter"
            ):
                perf_calls.append(node)

    choose_move_fn = functions["choose_move"]
    choose_move_calls = [
        n
        for n in ast.walk(choose_move_fn)
        if isinstance(n, ast.Call)
        and (
            (isinstance(n.func, ast.Name) and n.func.id == "perf_counter")
            or (isinstance(n.func, ast.Attribute) and n.func.attr == "perf_counter")
        )
    ]

    assigned_clock_vars: list[str] = []
    for stmt in ast.walk(choose_move_fn):
        if isinstance(stmt, ast.Assign) and isinstance(stmt.value, ast.Call):
            if stmt.value in choose_move_calls:
                for target in stmt.targets:
                    if isinstance(target, ast.Name):
                        assigned_clock_vars.append(target.id)

    clock_var_set = set(assigned_clock_vars)
    sub_targets: list[str] = []
    for stmt in ast.walk(choose_move_fn):
        if isinstance(stmt, ast.Assign):
            for sub in ast.walk(stmt.value):
                if (
                    isinstance(sub, ast.BinOp)
                    and isinstance(sub.op, ast.Sub)
                    and isinstance(sub.left, ast.Name)
                    and isinstance(sub.right, ast.Name)
                    and {sub.left.id, sub.right.id} == clock_var_set
                ):
                    for target in stmt.targets:
                        if isinstance(target, ast.Name):
                            sub_targets.append(target.id)

    forbidden_param_names = {"elapsed", "elapsed_ms", "deadline", "time", "budget", "clock"}
    max_params = {arg.arg for arg in functions["_max_node"].args.args}
    chance_params = {arg.arg for arg in functions["_chance_node"].args.args}

    # Assert
    assert len(perf_calls) == 2
    assert len(choose_move_calls) == 2
    assert len(perf_refs) == 2
    assert forbidden_refs == []
    assert max_params.isdisjoint(forbidden_param_names)
    assert chance_params.isdisjoint(forbidden_param_names)
    assert len(clock_var_set) == 2
    assert sub_targets == ["elapsed_ms"]


def test_engine_exports() -> None:
    # Arrange
    import autoplayer.engine as engine

    expected_exports = {
        "CANONICAL_SPEC",
        "Decision",
        "EngineSettings",
        "HeuristicWeights",
        "NoLegalMove",
        "ROW_TABLE",
        "RulesCheck",
        "RulesSpec",
        "RulesSpecMismatch",
        "TIE_ORDER",
        "apply_spawn",
        "check_against",
        "choose_move",
        "evaluate",
        "four_spawn_probability",
        "from_board",
        "is_game_over",
        "legal_moves",
        "require_canonical",
        "slide",
        "spawn_outcomes",
        "to_board",
    }

    # Act
    actual_exports = set(engine.__all__)

    # Assert
    assert expected_exports <= actual_exports


def test_engine_files_include_search_and_heuristic() -> None:
    # Arrange
    engine_root = Path(__file__).resolve().parents[2] / "autoplayer" / "engine"

    # Act
    names = {path.name for path in engine_root.glob("*.py")}

    # Assert
    assert {"search.py", "heuristic.py", "model.py", "rules_spec.py"} <= names
