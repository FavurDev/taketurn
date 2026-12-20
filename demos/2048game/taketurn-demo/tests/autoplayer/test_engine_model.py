"""Headless TDD red-phase unit tests for autoplayer.engine.model and rules_spec.

Covers Phase 6 Sprint 2 Task 1 (Groups A-G, 51 cases):
- Group A: slide in all four directions, no double merge, errors, high-exponent fallback.
- Group B: spawn_outcomes distribution/ordering and apply_spawn.
- Group C: from_board validation and to_board roundtrip.
- Group D: RulesSpec parsing, structural ValueError, canonical RulesSpecMismatch.
- Group E: check_against match and first-mismatch diagnostics.
- Group F: legal_moves ordering and is_game_over.
- Group G: stdlib-only AST import scan of autoplayer/engine/.
"""

from __future__ import annotations

import ast
import copy
import dataclasses
import math
import sys
from pathlib import Path

import pytest

from autoplayer.engine.model import (
    apply_spawn,
    check_against,
    from_board,
    is_game_over,
    legal_moves,
    slide,
    spawn_outcomes,
    to_board,
)
from autoplayer.engine.rules_spec import (
    CANONICAL_SPEC,
    RulesSpec,
    RulesSpecMismatch,
    require_canonical,
)

_CANONICAL_PAYLOAD: dict[str, object] = {
    "schema": "favur2048/rules/1",
    "size": 4,
    "directions": ["up", "down", "left", "right"],
    "start_tiles": 2,
    "spawn": {
        "cell": "uniform_empty",
        "values": [{"value": 2, "weight": 0.9}, {"value": 4, "weight": 0.1}],
        "source": "twist",
    },
    "twist": {
        "name": "spawn preview",
        "kind": "spawn_preview",
        "preview_depth": 1,
        "undo_rewinds_preview": True,
    },
    "win_tile": 2048,
}


def _payload_copy() -> dict[str, object]:
    """Return a fresh deep copy of the canonical rules payload."""
    return copy.deepcopy(_CANONICAL_PAYLOAD)


def _correct_sim_result(state: tuple[int, ...], direction: str) -> dict[str, object]:
    """Build a simulate_move result dict that matches the model by construction."""
    post_slide, delta, changed = slide(state, direction)
    board_after = to_board(post_slide)
    if not changed:
        return {
            "direction": direction,
            "legal": False,
            "board_after_slide": board_after,
            "score_delta": 0,
            "spawn": None,
            "board": to_board(state),
        }
    outcomes = spawn_outcomes(post_slide, CANONICAL_SPEC)
    if not outcomes:
        spawn: dict[str, int] | None = None
        final_board = board_after
    else:
        cell, value, _prob = outcomes[0]
        spawn = {"value": value, "row": cell // 4, "col": cell % 4}
        final_board = to_board(apply_spawn(post_slide, cell, value))
    return {
        "direction": direction,
        "legal": True,
        "board_after_slide": board_after,
        "score_delta": delta,
        "spawn": spawn,
        "board": final_board,
    }


def _scan_import_roots(source: str) -> list[tuple[str, int, int]]:
    """Return (root_module, level, lineno) for every import node in source."""
    tree = ast.parse(source)
    findings: list[tuple[str, int, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                findings.append((alias.name.split(".")[0], 0, node.lineno))
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                findings.append(("", node.level, node.lineno))
            elif node.module:
                findings.append((node.module.split(".")[0], 0, node.lineno))
    return findings


def _engine_files() -> list[Path]:
    """Return sorted Python files under autoplayer/engine/."""
    engine_root = Path(__file__).resolve().parents[2] / "autoplayer" / "engine"
    return sorted(engine_root.rglob("*.py"))


# ---------------------------------------------------------------------------
# Group A — slide hand-worked rows in all four directions (AC-1)
# ---------------------------------------------------------------------------


def test_slide_left_double_merge() -> None:
    # Arrange
    state = from_board([[2, 2, 2, 2], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]])

    # Act
    new_state, delta, changed = slide(state, "left")

    # Assert
    assert to_board(new_state) == [[4, 4, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]
    assert delta == 8
    assert changed is True


def test_slide_left_no_double_merge() -> None:
    # Arrange
    state = from_board([[2, 2, 4, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]])

    # Act
    new_state, delta, changed = slide(state, "left")

    # Assert
    assert to_board(new_state) == [[4, 4, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]
    assert delta == 4
    assert changed is True


def test_slide_right_double_merge() -> None:
    # Arrange
    state = from_board([[2, 2, 2, 2], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]])

    # Act
    new_state, delta, changed = slide(state, "right")

    # Assert
    assert to_board(new_state) == [[0, 0, 4, 4], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]
    assert delta == 8
    assert changed is True


def test_slide_right_no_double_merge() -> None:
    # Arrange
    state = from_board([[0, 4, 2, 2], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]])

    # Act
    new_state, delta, changed = slide(state, "right")

    # Assert
    assert to_board(new_state) == [[0, 0, 4, 4], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]
    assert delta == 4
    assert changed is True


def test_slide_up_double_merge() -> None:
    # Arrange
    state = from_board([[2, 0, 0, 0], [2, 0, 0, 0], [2, 0, 0, 0], [2, 0, 0, 0]])

    # Act
    new_state, delta, changed = slide(state, "up")

    # Assert
    assert to_board(new_state) == [[4, 0, 0, 0], [4, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]
    assert delta == 8
    assert changed is True


def test_slide_up_no_double_merge() -> None:
    # Arrange
    state = from_board([[2, 0, 0, 0], [2, 0, 0, 0], [4, 0, 0, 0], [0, 0, 0, 0]])

    # Act
    new_state, delta, changed = slide(state, "up")

    # Assert
    assert to_board(new_state) == [[4, 0, 0, 0], [4, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]
    assert delta == 4
    assert changed is True


def test_slide_down_double_merge() -> None:
    # Arrange
    state = from_board([[2, 0, 0, 0], [2, 0, 0, 0], [2, 0, 0, 0], [2, 0, 0, 0]])

    # Act
    new_state, delta, changed = slide(state, "down")

    # Assert
    assert to_board(new_state) == [[0, 0, 0, 0], [0, 0, 0, 0], [4, 0, 0, 0], [4, 0, 0, 0]]
    assert delta == 8
    assert changed is True


def test_slide_down_no_double_merge() -> None:
    # Arrange
    state = from_board([[2, 0, 0, 0], [2, 0, 0, 0], [4, 0, 0, 0], [0, 0, 0, 0]])

    # Act
    new_state, delta, changed = slide(state, "down")

    # Assert
    assert to_board(new_state) == [[0, 0, 0, 0], [0, 0, 0, 0], [4, 0, 0, 0], [4, 0, 0, 0]]
    assert delta == 4
    assert changed is True


def test_slide_illegal_move_unchanged() -> None:
    # Arrange
    state = from_board([[2, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]])

    # Act
    new_state, delta, changed = slide(state, "left")

    # Assert
    assert new_state == state
    assert delta == 0
    assert changed is False


def test_slide_unknown_direction_raises() -> None:
    # Arrange
    state = (0,) * 16

    # Act & Assert
    with pytest.raises(ValueError):
        slide(state, "diagonal")


def test_slide_malformed_state_raises() -> None:
    # Arrange
    bad_state = (0,) * 15

    # Act & Assert
    with pytest.raises(ValueError):
        slide(bad_state, "left")


def test_slide_high_exponent_fallback() -> None:
    # Arrange
    state = (16, 16, 0, 0) + (0,) * 12

    # Act
    new_state, delta, changed = slide(state, "left")

    # Assert
    assert new_state[:4] == (17, 0, 0, 0)
    assert delta == 131072
    assert changed is True


def test_slide_idempotent_all_directions() -> None:
    # Arrange
    state = from_board([[2, 2, 4, 4], [4, 4, 0, 0], [0, 0, 0, 0], [2, 0, 2, 0]])

    # Act & Assert
    for direction in ("up", "down", "left", "right"):
        s1, _d1, c1 = slide(state, direction)
        s2, d2, c2 = slide(s1, direction)
        assert len(s1) == 16
        assert c1 is True
        assert s2 == s1
        assert d2 == 0
        assert c2 is False


# ---------------------------------------------------------------------------
# Group B — spawn_outcomes and apply_spawn (AC-2)
# ---------------------------------------------------------------------------


def test_spawn_outcomes_count_weights_sum() -> None:
    # Arrange
    state = from_board([[2, 4, 8, 16], [32, 64, 128, 256], [512, 1024, 0, 0], [2, 4, 8, 0]])
    empty_indices = [i for i, e in enumerate(state) if e == 0]
    assert len(empty_indices) == 3

    # Act
    outcomes = spawn_outcomes(state, CANONICAL_SPEC)

    # Assert
    assert len(outcomes) == 6
    for cell in empty_indices:
        cell_entries = [(c, v, p) for c, v, p in outcomes if c == cell]
        assert len(cell_entries) == 2
        assert cell_entries[0][1] == 2
        assert math.isclose(cell_entries[0][2], 0.9 / 3, abs_tol=1e-12)
        assert cell_entries[1][1] == 4
        assert math.isclose(cell_entries[1][2], 0.1 / 3, abs_tol=1e-12)
    assert math.isclose(sum(p for _, _, p in outcomes), 1.0, abs_tol=1e-12)


def test_spawn_outcomes_full_board_empty() -> None:
    # Arrange
    state = from_board([[2, 4, 8, 16], [32, 64, 128, 256], [512, 1024, 2048, 2], [4, 8, 16, 32]])

    # Act
    outcomes = spawn_outcomes(state, CANONICAL_SPEC)

    # Assert
    assert outcomes == []


def test_spawn_outcomes_order() -> None:
    # Arrange
    state = (1, 1, 1, 0, 1, 1, 1, 1, 1, 1, 1, 1, 0, 1, 1, 1)

    # Act
    outcomes = spawn_outcomes(state, CANONICAL_SPEC)

    # Assert
    expected = [(3, 2, 0.45), (3, 4, 0.05), (12, 2, 0.45), (12, 4, 0.05)]
    assert len(outcomes) == len(expected)
    for actual_item, exp_item in zip(outcomes, expected, strict=True):
        assert actual_item[0] == exp_item[0]
        assert actual_item[1] == exp_item[1]
        assert math.isclose(actual_item[2], exp_item[2], abs_tol=1e-12)


def test_apply_spawn_writes_tile() -> None:
    # Arrange
    state = (1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
    before = tuple(state)

    # Act
    new_state = apply_spawn(state, 5, 4)

    # Assert
    assert new_state[5] == 2
    assert state == before
    assert all(new_state[i] == state[i] for i in range(16) if i != 5)


def test_apply_spawn_occupied_cell_raises() -> None:
    # Arrange
    state = (1,) + (0,) * 15

    # Act & Assert
    with pytest.raises(ValueError):
        apply_spawn(state, 0, 2)


def test_apply_spawn_bad_value_and_cell_raise() -> None:
    # Arrange
    state = (0,) * 16

    # Act & Assert
    with pytest.raises(ValueError):
        apply_spawn(state, 5, 3)
    with pytest.raises(ValueError):
        apply_spawn(state, 16, 2)


# ---------------------------------------------------------------------------
# Group C — from_board / to_board (AC-3)
# ---------------------------------------------------------------------------


def test_from_board_value_three_raises() -> None:
    # Arrange
    board = [[3, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]

    # Act & Assert
    with pytest.raises(ValueError):
        from_board(board)


def test_from_board_malformed_shape_raises() -> None:
    # Arrange
    three_rows = [[0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]
    five_cols = [[0, 0, 0, 0], [0, 0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]

    # Act & Assert
    with pytest.raises(ValueError):
        from_board(three_rows)
    with pytest.raises(ValueError):
        from_board(five_cols)


def test_from_board_bad_values_raise() -> None:
    # Arrange
    float_board = [[2.0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]
    neg_board = [[-2, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]
    bool_board = [[True, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]

    # Act & Assert
    with pytest.raises(ValueError):
        from_board(float_board)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        from_board(neg_board)
    with pytest.raises(ValueError):
        from_board(bool_board)


def test_board_roundtrip() -> None:
    # Arrange
    board = [[2, 4, 8, 16], [32, 64, 128, 256], [512, 1024, 2048, 0], [0, 0, 2, 4]]

    # Act
    roundtripped = to_board(from_board(board))

    # Assert
    assert roundtripped == board


# ---------------------------------------------------------------------------
# Group D — RulesSpec and RulesSpecMismatch (AC-4)
# ---------------------------------------------------------------------------


def test_rules_spec_parses_canonical_payload() -> None:
    # Arrange
    payload = _payload_copy()

    # Act
    spec = RulesSpec.from_payload(payload)

    # Assert
    assert spec.schema == "favur2048/rules/1"
    assert spec.size == 4
    assert spec.directions == ("up", "down", "left", "right")
    assert spec.spawn_values == ((2, 0.9), (4, 0.1))
    assert spec.twist_kind == "spawn_preview"
    assert spec.twist_preview_depth == 1
    assert spec.win_tile == 2048


def test_rules_spec_wrong_schema_raises() -> None:
    # Arrange
    payload = _payload_copy()
    payload["schema"] = "favur2048/rules/2"

    # Act & Assert
    with pytest.raises(ValueError):
        RulesSpec.from_payload(payload)


def test_rules_spec_missing_key_raises() -> None:
    # Arrange
    payload = _payload_copy()
    del payload["twist"]

    # Act & Assert
    with pytest.raises(ValueError):
        RulesSpec.from_payload(payload)


def test_rules_spec_bad_weight_sum_raises() -> None:
    # Arrange
    payload = _payload_copy()
    spawn = payload["spawn"]
    assert isinstance(spawn, dict)
    spawn["values"] = [{"value": 2, "weight": 0.9}, {"value": 4, "weight": 0.2}]

    # Act & Assert
    with pytest.raises(ValueError):
        RulesSpec.from_payload(payload)


def test_model_refuses_modified_spawn_weights() -> None:
    # Arrange
    payload = _payload_copy()
    spawn = payload["spawn"]
    assert isinstance(spawn, dict)
    spawn["values"] = [{"value": 2, "weight": 0.8}, {"value": 4, "weight": 0.2}]
    spec = RulesSpec.from_payload(payload)
    state = (1,) + (0,) * 15

    # Act & Assert
    with pytest.raises(RulesSpecMismatch):
        spawn_outcomes(state, spec)


def test_model_refuses_modified_preview_depth() -> None:
    # Arrange
    payload = _payload_copy()
    twist = payload["twist"]
    assert isinstance(twist, dict)
    twist["preview_depth"] = 2
    spec = RulesSpec.from_payload(payload)
    state = (1,) + (0,) * 15

    # Act & Assert
    with pytest.raises(RulesSpecMismatch) as exc_info:
        spawn_outcomes(state, spec)
    assert exc_info.value.field == "twist_preview_depth"


def test_model_refuses_modified_size() -> None:
    # Arrange
    payload = _payload_copy()
    payload["size"] = 5
    spec = RulesSpec.from_payload(payload)
    state = (1,) + (0,) * 15

    # Act & Assert
    with pytest.raises(RulesSpecMismatch) as exc_info:
        spawn_outcomes(state, spec)
    assert exc_info.value.field == "size"


def test_model_refuses_modified_directions() -> None:
    # Arrange
    payload = _payload_copy()
    payload["directions"] = ["left", "right", "up", "down"]
    spec = RulesSpec.from_payload(payload)
    state = (1,) + (0,) * 15

    # Act & Assert
    with pytest.raises(RulesSpecMismatch) as exc_info:
        spawn_outcomes(state, spec)
    assert exc_info.value.field == "directions"


def test_check_against_refuses_modified_spec() -> None:
    # Arrange
    payload = _payload_copy()
    spawn = payload["spawn"]
    assert isinstance(spawn, dict)
    spawn["values"] = [{"value": 2, "weight": 0.8}, {"value": 4, "weight": 0.2}]
    spec = RulesSpec.from_payload(payload)
    state = from_board([[2, 2, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]])
    sim_result = _correct_sim_result(state, "left")

    # Act & Assert
    with pytest.raises(RulesSpecMismatch):
        check_against(sim_result, state, spec)


def test_rules_spec_mismatch_carries_field_and_values() -> None:
    # Arrange
    payload = _payload_copy()
    spawn = payload["spawn"]
    assert isinstance(spawn, dict)
    spawn["values"] = [{"value": 2, "weight": 0.8}, {"value": 4, "weight": 0.2}]
    spec = RulesSpec.from_payload(payload)
    state = (1,) + (0,) * 15

    # Act & Assert
    with pytest.raises(RulesSpecMismatch) as exc_info:
        spawn_outcomes(state, spec)
    exc = exc_info.value
    assert exc.field == "spawn_values"
    assert exc.expected == ((2, 0.9), (4, 0.1))
    assert exc.actual == ((2, 0.8), (4, 0.2))
    assert "spawn_values" in str(exc)


def test_rules_spec_is_frozen() -> None:
    # Arrange
    spec = CANONICAL_SPEC

    # Act & Assert
    with pytest.raises(dataclasses.FrozenInstanceError):
        spec.size = 8  # type: ignore[misc]


def test_require_canonical_accepts_canonical_spec() -> None:
    # Arrange
    spec = CANONICAL_SPEC

    # Act
    result = require_canonical(spec)

    # Assert
    assert result is None


# ---------------------------------------------------------------------------
# Group E — check_against (AC-6)
# ---------------------------------------------------------------------------


def test_check_against_match_for_correct_result() -> None:
    # Arrange
    state = from_board([[2, 2, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]])
    sim_result = _correct_sim_result(state, "left")

    # Act
    check = check_against(sim_result, state, CANONICAL_SPEC)

    # Assert
    assert check.match is True
    assert check.field is None
    assert check.expected is None
    assert check.actual is None
    assert check.direction == "left"


def test_check_against_names_legal_mismatch() -> None:
    # Arrange
    state = from_board([[2, 2, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]])
    sim_result = _correct_sim_result(state, "left")
    sim_result["legal"] = False

    # Act
    check = check_against(sim_result, state, CANONICAL_SPEC)

    # Assert
    assert check.match is False
    assert check.field == "legal"
    assert check.expected is True
    assert check.actual is False


def test_check_against_names_board_after_slide_mismatch() -> None:
    # Arrange
    state = from_board([[2, 2, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]])
    sim_result = _correct_sim_result(state, "left")
    altered = copy.deepcopy(sim_result["board_after_slide"])
    assert isinstance(altered, list)
    altered[0][0] = 8
    sim_result["board_after_slide"] = altered

    # Act
    check = check_against(sim_result, state, CANONICAL_SPEC)

    # Assert
    assert check.match is False
    assert check.field == "board_after_slide"


def test_check_against_names_score_delta_mismatch() -> None:
    # Arrange
    state = from_board([[2, 2, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]])
    sim_result = _correct_sim_result(state, "left")
    delta = sim_result["score_delta"]
    assert isinstance(delta, int)
    sim_result["score_delta"] = delta + 1

    # Act
    check = check_against(sim_result, state, CANONICAL_SPEC)

    # Assert
    assert check.match is False
    assert check.field == "score_delta"


def test_check_against_names_spawn_mismatch() -> None:
    # Arrange
    state = from_board([[2, 2, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]])
    sim_result = _correct_sim_result(state, "left")
    tampered_spawn = {"value": 8, "row": 0, "col": 0}
    sim_result["spawn"] = tampered_spawn

    # Act
    check = check_against(sim_result, state, CANONICAL_SPEC)

    # Assert
    assert check.match is False
    assert check.field == "spawn"
    assert check.actual == tampered_spawn


def test_check_against_names_board_mismatch() -> None:
    # Arrange
    state = from_board([[2, 2, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]])
    sim_result = _correct_sim_result(state, "left")
    altered = copy.deepcopy(sim_result["board"])
    assert isinstance(altered, list)
    altered[3][3] = 16
    sim_result["board"] = altered

    # Act
    check = check_against(sim_result, state, CANONICAL_SPEC)

    # Assert
    assert check.match is False
    assert check.field == "board"


def test_check_against_illegal_direction_expects_no_spawn() -> None:
    # Arrange
    state = from_board([[2, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]])
    grid = to_board(state)
    valid_illegal = {
        "direction": "left",
        "legal": False,
        "board_after_slide": copy.deepcopy(grid),
        "score_delta": 0,
        "spawn": None,
        "board": copy.deepcopy(grid),
    }
    tampered_illegal = copy.deepcopy(valid_illegal)
    tampered_illegal["spawn"] = {"value": 2, "row": 0, "col": 0}

    # Act
    ok_check = check_against(valid_illegal, state, CANONICAL_SPEC)
    bad_check = check_against(tampered_illegal, state, CANONICAL_SPEC)

    # Assert
    assert ok_check.match is True
    assert bad_check.match is False
    assert bad_check.field == "spawn"


def test_check_against_first_mismatch_wins() -> None:
    # Arrange
    state = from_board([[2, 2, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]])
    sim_result = _correct_sim_result(state, "left")
    sim_result["legal"] = False
    altered = copy.deepcopy(sim_result["board_after_slide"])
    assert isinstance(altered, list)
    altered[0][0] = 8
    sim_result["board_after_slide"] = altered

    # Act
    check = check_against(sim_result, state, CANONICAL_SPEC)

    # Assert
    assert check.match is False
    assert check.field == "legal"


def test_check_against_missing_key_raises() -> None:
    # Arrange
    state = from_board([[2, 2, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]])
    sim_result = _correct_sim_result(state, "left")
    del sim_result["board"]

    # Act & Assert
    with pytest.raises(ValueError, match="board"):
        check_against(sim_result, state, CANONICAL_SPEC)


def test_check_against_unknown_direction_raises() -> None:
    # Arrange
    state = from_board([[2, 2, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]])
    sim_result = _correct_sim_result(state, "left")
    sim_result["direction"] = "sideways"

    # Act & Assert
    with pytest.raises(ValueError):
        check_against(sim_result, state, CANONICAL_SPEC)


# ---------------------------------------------------------------------------
# Group F — legal_moves and is_game_over
# ---------------------------------------------------------------------------


def test_legal_moves_order() -> None:
    # Arrange
    state = from_board([[2, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]])

    # Act
    moves = legal_moves(state)

    # Assert
    assert moves == ("down", "right")


def test_is_game_over_full_no_merges() -> None:
    # Arrange
    state = from_board([[2, 4, 2, 4], [4, 2, 4, 2], [2, 4, 2, 4], [4, 2, 4, 2]])

    # Act
    over = is_game_over(state)
    moves = legal_moves(state)

    # Assert
    assert over is True
    assert moves == ()


def test_not_game_over_with_merge_or_empty() -> None:
    # Arrange
    full_with_merge = from_board([[2, 2, 4, 8], [4, 8, 16, 32], [8, 16, 32, 64], [16, 32, 64, 128]])
    with_empty = from_board([[2, 4, 2, 4], [4, 2, 4, 2], [2, 4, 2, 4], [4, 2, 4, 0]])

    # Act & Assert
    assert is_game_over(full_with_merge) is False
    assert is_game_over(with_empty) is False


# ---------------------------------------------------------------------------
# Group G — stdlib-only AST scan (AC-5)
# ---------------------------------------------------------------------------


def test_engine_imports_are_stdlib_only() -> None:
    # Arrange
    files = _engine_files()
    assert len(files) >= 2
    assert {"model.py", "rules_spec.py"} <= {f.name for f in files}

    # Act
    violations: list[str] = []
    for path in files:
        text = path.read_text(encoding="utf-8")
        for root, level, lineno in _scan_import_roots(text):
            is_stdlib = level == 0 and root in sys.stdlib_module_names
            is_level1_relative = level == 1 and root == ""
            if not (is_stdlib or is_level1_relative):
                violations.append(f"{path.name}:{lineno}: root={root!r} level={level}")

    # Assert
    assert violations == [], f"Non-stdlib imports in autoplayer/engine/: {violations}"


def test_scan_import_roots_self_test() -> None:
    # Arrange
    forbidden_sources = [
        ("import taketurn\n", "taketurn", 0),
        ("from harness import launch\n", "harness", 0),
        ("from src.game import rules\n", "src", 0),
    ]
    deep_relative = "from ...harness import x\n"
    allowed_relative = "from .rules_spec import RulesSpec\n"

    # Act & Assert
    for src, expected_root, expected_level in forbidden_sources:
        findings = _scan_import_roots(src)
        assert len(findings) == 1
        root, level, _lineno = findings[0]
        assert root == expected_root
        assert level == expected_level
        assert root not in sys.stdlib_module_names

    deep_findings = _scan_import_roots(deep_relative)
    assert len(deep_findings) == 1
    assert deep_findings[0][1] == 3

    allowed_findings = _scan_import_roots(allowed_relative)
    assert allowed_findings == [("", 1, 1)]


def test_no_forbidden_import_roots() -> None:
    # Arrange
    files = _engine_files()
    assert len(files) >= 2

    # Act
    roots: set[str] = set()
    for path in files:
        text = path.read_text(encoding="utf-8")
        for root, _level, _lineno in _scan_import_roots(text):
            if root:
                roots.add(root)

    # Assert
    for forbidden in ("taketurn", "harness", "src", "pytest"):
        assert forbidden not in roots
