"""Invalid-input matrix proving the validate-then-apply contract. Stdlib + pytest only."""

import os

import pytest
from src.instrumentation.core.errors import CoreError, ErrorCode
from src.instrumentation.core.tools import TOOLS, CoreTools

VALID_SCORE = 0

_SENTINEL = "sentinel-9f3c1a7e-do-not-echo"


def valid_board():
    """Return a valid 4x4 all-zero board."""
    return [[0] * 4 for _row in range(4)]


def _board_with(cell):
    board = valid_board()
    board[0][0] = cell
    return board


def _params_load_board_wrong_row_count(tmp_path):
    return {"board": [[0] * 4 for _r in range(3)], "score": VALID_SCORE}


def _params_load_board_wrong_col_count(tmp_path):
    return {"board": [[0] * 3 for _r in range(4)], "score": VALID_SCORE}


def _params_load_board_non_int_cell(tmp_path):
    return {"board": _board_with("2"), "score": VALID_SCORE}


def _params_load_board_bool_cell(tmp_path):
    return {"board": _board_with(True), "score": VALID_SCORE}


def _params_load_board_negative_cell(tmp_path):
    return {"board": _board_with(-2), "score": VALID_SCORE}


def _params_load_board_cell_three(tmp_path):
    return {"board": _board_with(3), "score": VALID_SCORE}


def _params_load_board_cell_262144(tmp_path):
    return {"board": _board_with(262144), "score": VALID_SCORE}


def _params_load_board_non_list_board(tmp_path):
    return {"board": "0000", "score": VALID_SCORE}


def _params_load_board_non_list_row(tmp_path):
    return {"board": [0, 0, 0, 0], "score": VALID_SCORE}


def _params_reset_seed_true(tmp_path):
    return {"seed": True}


def _params_reset_seed_negative(tmp_path):
    return {"seed": -1}


def _params_reset_seed_too_large(tmp_path):
    return {"seed": 2**63}


def _params_reset_seed_string(tmp_path):
    return {"seed": "1"}


def _params_reset_seed_float(tmp_path):
    return {"seed": 1.5}


def _params_set_seed_true(tmp_path):
    return {"seed": True}


def _params_set_seed_negative(tmp_path):
    return {"seed": -1}


def _params_set_seed_too_large(tmp_path):
    return {"seed": 2**63}


def _params_set_seed_string(tmp_path):
    return {"seed": "1"}


def _params_set_seed_float(tmp_path):
    return {"seed": 1.5}


def _params_set_seed_missing(tmp_path):
    return {}


def _params_path_relative(tmp_path):
    return {"path": "high_score.json"}


def _params_path_directory(tmp_path):
    return {"path": os.fspath(tmp_path)}


def _params_path_missing_parent(tmp_path):
    return {"path": os.fspath(tmp_path / "absent_dir" / "hs.json")}


def _params_path_empty_string(tmp_path):
    return {"path": ""}


def _params_path_embedded_nul(tmp_path):
    return {"path": os.fspath(tmp_path / ("a" + chr(0) + "b.json"))}


def _params_path_corrupt_existing_file(tmp_path):
    target = tmp_path / "corrupt.json"
    target.write_bytes(b"not-a-number")
    return {"path": os.fspath(target)}


_CASES = [
    ("load_board:wrong_row_count", _params_load_board_wrong_row_count),
    ("load_board:wrong_col_count", _params_load_board_wrong_col_count),
    ("load_board:non_int_cell", _params_load_board_non_int_cell),
    ("load_board:bool_cell", _params_load_board_bool_cell),
    ("load_board:negative_cell", _params_load_board_negative_cell),
    ("load_board:cell_three", _params_load_board_cell_three),
    ("load_board:cell_262144", _params_load_board_cell_262144),
    ("load_board:non_list_board", _params_load_board_non_list_board),
    ("load_board:non_list_row", _params_load_board_non_list_row),
    ("reset:seed_true", _params_reset_seed_true),
    ("reset:seed_negative", _params_reset_seed_negative),
    ("reset:seed_too_large", _params_reset_seed_too_large),
    ("reset:seed_string", _params_reset_seed_string),
    ("reset:seed_float", _params_reset_seed_float),
    ("set_seed:seed_true", _params_set_seed_true),
    ("set_seed:seed_negative", _params_set_seed_negative),
    ("set_seed:seed_too_large", _params_set_seed_too_large),
    ("set_seed:seed_string", _params_set_seed_string),
    ("set_seed:seed_float", _params_set_seed_float),
    ("set_seed:seed_missing", _params_set_seed_missing),
    ("set_high_score_path:relative", _params_path_relative),
    ("set_high_score_path:directory", _params_path_directory),
    ("set_high_score_path:missing_parent", _params_path_missing_parent),
    ("set_high_score_path:empty_string", _params_path_empty_string),
    ("set_high_score_path:embedded_nul", _params_path_embedded_nul),
    ("set_high_score_path:corrupt_existing_file", _params_path_corrupt_existing_file),
]


@pytest.mark.parametrize("case_id,make_params", _CASES, ids=[c[0] for c in _CASES])
def test_invalid_setup_call_leaves_model_unchanged(
    case_id, make_params, seeded_app, seeded_port, snapshot, tmp_path
):
    # Arrange
    params = make_params(tmp_path)
    tool_name = case_id.split(":")[0]
    core = CoreTools(seeded_port)
    before = snapshot(seeded_app)
    # Act
    with pytest.raises(CoreError) as exc_info:
        core.call(tool_name, params)
    after = snapshot(seeded_app)
    # Assert
    assert exc_info.value.code is ErrorCode.INVALID_PARAMS
    diff = [k for k in before if before[k] != after[k]]
    assert before == after, f"case {case_id} mutated keys: {diff}"
    assert before["move_count"] == after["move_count"]
    assert before["grid"] == after["grid"]
    assert before["history_depth"] == after["history_depth"]
    assert before["running"] == after["running"]
    assert before["high_score_bytes"] == after["high_score_bytes"]


@pytest.mark.parametrize("tool_name", sorted(TOOLS.keys()))
def test_unknown_key_message_never_echoes_value(tool_name, seeded_app, seeded_port, snapshot):
    # Arrange
    params = {"unknown_sentinel_key": _SENTINEL}
    core = CoreTools(seeded_port)
    before = snapshot(seeded_app)
    # Act
    with pytest.raises(CoreError) as exc_info:
        core.call(tool_name, params)
    after = snapshot(seeded_app)
    # Assert
    assert exc_info.value.code is ErrorCode.INVALID_PARAMS
    assert _SENTINEL not in exc_info.value.message
    assert _SENTINEL not in str(exc_info.value)
    assert before == after


@pytest.mark.parametrize(
    "name", ["move", "undo", "quit", "simulate_move", "get_rules", "definitely-not-a-tool"]
)
def test_forbidden_tools_unknown(name, seeded_app, seeded_port, snapshot):
    # Arrange
    core = CoreTools(seeded_port)
    before = snapshot(seeded_app)
    # Act
    with pytest.raises(CoreError) as exc_info:
        core.call(name)
    after = snapshot(seeded_app)
    # Assert
    assert exc_info.value.code is ErrorCode.UNKNOWN_TOOL
    assert exc_info.value.code is not ErrorCode.INVALID_PARAMS
    assert before == after
    assert before["move_count"] == after["move_count"]
    assert before["grid"] == after["grid"]
    assert before["history_depth"] == after["history_depth"]
    assert before["running"] == after["running"]
    assert before["high_score_bytes"] == after["high_score_bytes"]


@pytest.mark.parametrize(
    "uri", ["game://nonexistent", "game://state/extra", "http://example.invalid/state", ""]
)
def test_unknown_resource_uri(uri, seeded_app, seeded_port, snapshot):
    # Arrange
    core = CoreTools(seeded_port)
    before = snapshot(seeded_app)
    # Act
    with pytest.raises(CoreError) as exc_info:
        core.read_resource(uri)
    after = snapshot(seeded_app)
    # Assert
    assert exc_info.value.code is ErrorCode.UNKNOWN_RESOURCE
    assert before == after
    assert before["move_count"] == after["move_count"]
    assert before["grid"] == after["grid"]
    assert before["history_depth"] == after["history_depth"]
    assert before["running"] == after["running"]
    assert before["high_score_bytes"] == after["high_score_bytes"]
