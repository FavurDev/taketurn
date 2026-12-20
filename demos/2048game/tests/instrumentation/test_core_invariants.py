"""Model-invariant tests: reads never mutate, setup keeps run live. Stdlib + pytest only."""

import os

import pytest
from src.instrumentation.core.errors import CoreError, ErrorCode
from src.instrumentation.core.model_port import ModelPort
from src.instrumentation.core.tools import RESOURCES, TOOLS, CoreTools

READ_TOOL_NAMES = sorted(name for name, spec in TOOLS.items() if not spec.mutates)
READ_RESOURCE_URIS = sorted(RESOURCES.keys())

VALID_SEED = 12345
OTHER_SEED = 999


def valid_board():
    """Return a valid 4x4 all-zero board."""
    return [[0] * 4 for _row in range(4)]


def test_reads_never_mutate(seeded_app, seeded_port, snapshot):
    # Arrange
    core = CoreTools(seeded_port)
    before = snapshot(seeded_app)
    assert READ_TOOL_NAMES, "no read tools registered"
    assert READ_RESOURCE_URIS, "no resources registered"
    assert not ({"reset", "load_board", "set_seed", "set_high_score_path"} & set(READ_TOOL_NAMES))
    # Act: read tools
    read_params = {"simulate_move": {"direction": "left"}}
    results = []
    for name in READ_TOOL_NAMES:
        results.append(core.call(name, read_params.get(name)))
    assert results, "no read results recorded"
    # Act: resources
    for uri in READ_RESOURCE_URIS:
        payload = core.read_resource(uri)
        results.append(payload)
        assert payload["uri"] == uri
    # Assert
    after = snapshot(seeded_app)
    assert before == after
    assert before["move_count"] == after["move_count"] == 0
    assert before["grid"] == after["grid"]
    assert before["history_depth"] == after["history_depth"]
    assert before["running"] == after["running"] is True
    assert before["high_score_bytes"] == after["high_score_bytes"]


@pytest.mark.parametrize(
    "sequence_id",
    [
        "reset_with_seed",
        "set_seed_then_reset",
        "load_board_valid",
        "set_high_score_path_existing_file",
    ],
)
def test_setup_keeps_running_and_zero_move_count(
    sequence_id, seeded_app, seeded_port, snapshot, tmp_path
):
    # Arrange
    core = CoreTools(seeded_port)
    before = snapshot(seeded_app)
    assert before["running"] is True
    assert before["move_count"] == 0
    # Act
    if sequence_id == "reset_with_seed":
        core.call("reset", {"seed": OTHER_SEED})
    elif sequence_id == "set_seed_then_reset":
        core.call("set_seed", {"seed": OTHER_SEED})
        core.call("reset")
    elif sequence_id == "load_board_valid":
        core.call("load_board", {"board": valid_board(), "score": 0})
    elif sequence_id == "set_high_score_path_existing_file":
        target = tmp_path / "existing_high_score.json"
        target.write_text("42", encoding="utf-8")
        core.call("set_high_score_path", {"path": os.fspath(target)})
    after = snapshot(seeded_app)
    # Assert
    assert after["running"] is True
    assert after["move_count"] == 0
    assert after["history_depth"] == 0
    if sequence_id == "load_board_valid":
        assert after["game_over"] is False
        assert after["grid"] == valid_board()
        assert after["score"] == 0
    else:
        assert after["game_over"] == before["game_over"]
    if sequence_id in ("reset_with_seed", "set_seed_then_reset"):
        assert after["grid"] != before["grid"] or after["twist_preview"] != before["twist_preview"]
    if sequence_id == "set_high_score_path_existing_file":
        assert after["high_score_path"] == os.fspath(tmp_path / "existing_high_score.json")
        assert after["best"] == 42
        assert after["high_score_bytes"] == b"42"
        assert target.read_bytes() == b"42"


def test_invalid_reset_does_not_consume_pending_seed(
    seeded_app, seeded_port, snapshot, app_factory, tmp_path
):
    # Arrange
    core = CoreTools(seeded_port)
    result = core.call("set_seed", {"seed": VALID_SEED})
    assert result["seed"] == VALID_SEED
    before = snapshot(seeded_app)
    # Act: refused call
    with pytest.raises(CoreError) as exc_info:
        core.call("reset", {"seed": True})
    assert exc_info.value.code is ErrorCode.INVALID_PARAMS
    after_refusal = snapshot(seeded_app)
    assert before == after_refusal
    # Act: valid call proving seed survived
    core.call("reset")
    after_reset = snapshot(seeded_app)
    # Assert invariants
    assert after_reset["running"] is True
    assert after_reset["move_count"] == 0
    assert after_reset["history_depth"] == 0
    # Assert seed survived via independent comparison app
    comparison_app = app_factory(VALID_SEED, tmp_path / "comparison_hs.json")
    comparison_core = CoreTools(ModelPort(comparison_app))
    comparison_core.call("reset", {"seed": VALID_SEED})
    comparison = snapshot(comparison_app)
    assert after_reset["grid"] == comparison["grid"]
    assert after_reset["twist_preview"] == comparison["twist_preview"]
