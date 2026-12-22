"""Headless TDD red-phase unit tests for ClosedLoopPlayer and ExpectimaxPolicy (Task 6).

Stdlib plus pytest and ``autoplayer`` only; never imports ``taketurn``.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping
from pathlib import Path

import pytest

from autoplayer.capture import GameCapture
from autoplayer.engine import CANONICAL_SPEC, EngineSettings, choose_move, model
from autoplayer.engine.rules_spec import CANONICAL_RULES_PAYLOAD
from taketurn.instrument.models import ContentBlock, ToolResult

from autoplayer.player import (
    ClosedLoopPlayer,
    PlayerError,
    _extract_screenshot_path,
    decode_tool_result,
)
from autoplayer.policy import ExpectimaxPolicy
from tests.autoplayer.fake_turn import (
    FakeGame,
    FakeObservation,
    FakeSequenceResult,
    FakeStepResult,
    FakeTurn,
    ScriptedPolicy,
)

_DEMO_ROOT = Path(__file__).resolve().parents[2]
_A_P6_1_PATH = _DEMO_ROOT / "docs" / "evidence" / "phase-6-sprint-2" / "a-p6-1-granularity.json"
_FINDINGS_PATH = _DEMO_ROOT / "docs" / "findings.md"
_PLAYER_SOURCE_PATH = _DEMO_ROOT / "autoplayer" / "player.py"

_ONE_MOVE_TO_GAME_OVER_BOARD = [
    [2, 4, 2, 4],
    [4, 2, 4, 2],
    [2, 4, 2, 4],
    [4, 2, 0, 4],
]
_ONE_MOVE_SPAWN_SCRIPT = [(3, 3, 2)]

_MULTI_MOVE_BOARD = [
    [2, 4, 2, 4],
    [4, 2, 4, 2],
    [2, 4, 0, 4],
    [4, 2, 0, 4],
]
_MULTI_MOVE_SPAWN_SCRIPT = [(2, 3, 2), (3, 3, 2)]

_ALLOWED_TOOLS = frozenset({"reset", "get_state", "simulate_move", "get_rules", "get_ready"})
_DISALLOWED_TOOLS = frozenset(
    {"load_board", "set_seed", "set_high_score_path", "list_achievements"}
)
_ARROW_KEYS = frozenset({"Up", "Down", "Left", "Right"})


def _read_jsonl(path: Path) -> list[dict[str, object]]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


@pytest.fixture
def game_dir(tmp_path: Path) -> Path:
    """Return an isolated per-test game package directory under tmp_path."""
    return tmp_path / "game"


@pytest.fixture
def capture(game_dir: Path) -> GameCapture:
    """Return a GameCapture pointed at the per-test game_dir."""
    return GameCapture(game_dir, policy_name="scripted", settle_ms=120)


def test_a_p6_1_granularity_record_shape() -> None:
    """AC-1: a-p6-1-granularity.json records the verdict and public-API evidence."""
    # Arrange
    path = _A_P6_1_PATH

    # Act
    payload = json.loads(path.read_text(encoding="utf-8"))

    # Assert
    assert payload["schema"] == "taketurn-demo/a-p6-1-granularity/1"
    assert payload["assumption"] == "A-P6-1"
    assert payload["verdict"] in {"per_move", "per_game", "none"}
    evidence = payload["evidence"]
    assert isinstance(evidence, list) and len(evidence) >= 1
    for item in evidence:
        assert isinstance(item.get("source"), str) and item["source"].strip()
        assert isinstance(item.get("fact"), str) and item["fact"].strip()
    assert isinstance(payload["contingency_c_required"], bool)
    if payload["verdict"] == "none":
        assert "A-P6-1" in _FINDINGS_PATH.read_text(encoding="utf-8")


def test_scripted_game_to_game_over_completed_exit_0(game_dir: Path, capture: GameCapture) -> None:
    """AC-2: scripted fake game runs to game-over with only allowed tools and arrow keys, exit 0."""
    # Arrange
    game = FakeGame(_ONE_MOVE_TO_GAME_OVER_BOARD, spawn_script=_ONE_MOVE_SPAWN_SCRIPT)
    turn = FakeTurn(game)
    policy = ScriptedPolicy(["left", "down", "right", "up"])
    player = ClosedLoopPlayer(turn, "sess-fake", policy=policy, capture=capture)

    # Act
    outcome = player.run()

    # Assert
    assert outcome.status == "completed"
    assert outcome.exit_code == 0
    assert outcome.halt is None
    assert outcome.stop_reason == "game_over"

    instrument_calls = [entry for entry in turn.call_log if entry["kind"] == "instrument"]
    instrument_names = [str(entry["name"]) for entry in instrument_calls]
    assert instrument_names[0] == "reset"
    assert instrument_names.count("reset") == 1
    assert set(instrument_names[1:]).issubset(_ALLOWED_TOOLS)
    assert set(instrument_names).isdisjoint(_DISALLOWED_TOOLS)

    key_calls = [entry for entry in turn.call_log if entry["kind"] == "window_key"]
    assert len(key_calls) >= 1
    assert all(entry["key"] in _ARROW_KEYS for entry in key_calls)

    game_index = json.loads((game_dir / "game.json").read_text(encoding="utf-8"))
    assert game_index["status"] == "completed"
    assert game_index["exit_code"] == 0
    assert game_index["stop_reason"] == "game_over"


def test_player_source_has_no_disallowed_tool_names() -> None:
    """AC-2: autoplayer/player.py contains none of the disallowed setup/query tool names."""
    # Arrange
    source = _PLAYER_SOURCE_PATH.read_text(encoding="utf-8")

    # Act & Assert
    for forbidden in _DISALLOWED_TOOLS:
        assert forbidden not in source, f"Disallowed tool name {forbidden!r} found in player.py"


def test_key_dropped_halts_with_halt_json_and_exit_1(game_dir: Path, capture: GameCapture) -> None:
    """AC-3: unchanged move_count after settle + one re-read halts key_dropped with exit 1."""
    # Arrange
    game = FakeGame(_MULTI_MOVE_BOARD, spawn_script=_MULTI_MOVE_SPAWN_SCRIPT)
    game.faults.drop_key_once = True
    turn = FakeTurn(game)
    policy = ScriptedPolicy(["left", "down"])
    player = ClosedLoopPlayer(turn, "sess-fake", policy=policy, capture=capture)

    # Act
    outcome = player.run()

    # Assert
    assert outcome.status == "halted"
    assert outcome.exit_code == 1
    assert outcome.halt is not None
    assert outcome.halt.reason == "key_dropped"

    halt_payload = json.loads((game_dir / "halt.json").read_text(encoding="utf-8"))
    assert halt_payload["reason"] == "key_dropped"
    assert halt_payload["exit_code"] == 1
    assert halt_payload["expected"] == {"move_count": 1}
    assert halt_payload["actual"] == {"move_count": 0}

    observe_labels = [entry["label"] for entry in turn.call_log if entry["kind"] == "observe"]
    assert "halt" in observe_labels

    frames = _read_jsonl(game_dir / "frames.jsonl")
    assert frames[-1]["label"] == "halt"
    assert frames[-1]["run_id"] is not None

    execute_indices = [i for i, entry in enumerate(turn.call_log) if entry["kind"] == "execute"]
    # reset interaction, start screenshot, move-00001 interaction, halt screenshot
    assert len(execute_indices) == 4
    move_exec_idx = execute_indices[2]
    halt_exec_idx = execute_indices[3]
    post_exec_instruments = [
        entry
        for entry in turn.call_log[move_exec_idx + 1 : halt_exec_idx]
        if entry["kind"] == "instrument"
    ]
    post_exec_names = [str(entry["name"]) for entry in post_exec_instruments]
    assert post_exec_names[0] == "get_state"
    assert "get_ready" in post_exec_names
    assert post_exec_names[-1] == "get_state"


def test_prediction_mismatch_halts(game_dir: Path, capture: GameCapture) -> None:
    """AC-4: post-key board differing from pre-key simulate_move prediction halts prediction_mismatch."""
    # Arrange
    game = FakeGame(_MULTI_MOVE_BOARD, spawn_script=_MULTI_MOVE_SPAWN_SCRIPT)
    game.faults.tamper_apply_direction = "left"
    game.faults.tamper_apply_board = [
        [8, 4, 2, 4],
        [4, 2, 4, 2],
        [2, 8, 0, 2],
        [4, 2, 4, 0],
    ]
    turn = FakeTurn(game)
    policy = ScriptedPolicy(["left", "down"])
    player = ClosedLoopPlayer(turn, "sess-fake", policy=policy, capture=capture)

    # Act
    outcome = player.run()

    # Assert
    assert outcome.status == "halted"
    assert outcome.exit_code == 1
    assert outcome.halt is not None
    assert outcome.halt.reason == "prediction_mismatch"

    halt_payload = json.loads((game_dir / "halt.json").read_text(encoding="utf-8"))
    assert halt_payload["expected"]["board"] != halt_payload["actual"]["board"]


def test_rules_mismatch_pre_game_gate(capture: GameCapture) -> None:
    """AC-5 (pre-game): model disagreement in one direction pre-game halts rules_mismatch."""
    # Arrange
    game = FakeGame(_MULTI_MOVE_BOARD, spawn_script=_MULTI_MOVE_SPAWN_SCRIPT)
    game.faults.tamper_simulate_direction = "up"
    turn = FakeTurn(game)
    policy = ScriptedPolicy(["left", "down"])
    player = ClosedLoopPlayer(turn, "sess-fake", policy=policy, capture=capture)

    # Act
    outcome = player.run()

    # Assert
    assert outcome.status == "halted"
    assert outcome.exit_code == 1
    assert outcome.halt is not None
    assert outcome.halt.reason == "rules_mismatch"
    assert outcome.halt.gate == "pre_game"
    assert outcome.moves == 0
    assert not any(entry["kind"] == "window_key" for entry in turn.call_log)


def test_rules_mismatch_post_move_gate(capture: GameCapture) -> None:
    """AC-5 (post-move): model disagreement in one direction post-move halts rules_mismatch."""
    # Arrange
    game = FakeGame(_MULTI_MOVE_BOARD, spawn_script=_MULTI_MOVE_SPAWN_SCRIPT)
    game.faults.tamper_simulate_direction = "up"
    game.faults.tamper_after_move = 1
    turn = FakeTurn(game)
    policy = ScriptedPolicy(["left", "down"])
    player = ClosedLoopPlayer(turn, "sess-fake", policy=policy, capture=capture)

    # Act
    outcome = player.run()

    # Assert
    assert outcome.status == "halted"
    assert outcome.exit_code == 1
    assert outcome.halt is not None
    assert outcome.halt.reason == "rules_mismatch"
    assert outcome.halt.gate == "post_move"
    assert outcome.moves == 1


def test_rules_spec_changed_before_any_move_exit_2(game_dir: Path, capture: GameCapture) -> None:
    """AC-6: changed get_rules payload before any move halts rules_spec_changed with exit 2."""
    # Arrange
    tampered = copy.deepcopy(CANONICAL_RULES_PAYLOAD)
    tampered["size"] = 5
    game = FakeGame(_MULTI_MOVE_BOARD, spawn_script=_MULTI_MOVE_SPAWN_SCRIPT)
    game.faults.rules_payload_after_n_calls = 1
    game.faults.tampered_payload = tampered
    turn = FakeTurn(game)
    policy = ScriptedPolicy(["left", "down"])
    player = ClosedLoopPlayer(turn, "sess-fake", policy=policy, capture=capture)

    # Act
    outcome = player.run()

    # Assert
    assert outcome.status == "halted"
    assert outcome.exit_code == 2
    assert outcome.halt is not None
    assert outcome.halt.reason == "rules_spec_changed"
    assert outcome.moves == 0
    assert not any(entry["kind"] == "window_key" for entry in turn.call_log)

    halt_payload = json.loads((game_dir / "halt.json").read_text(encoding="utf-8"))
    assert halt_payload["exit_code"] == 2


def test_rules_spec_changed_post_move_exit_2(capture: GameCapture) -> None:
    """AC-6 (post-move): changed get_rules payload after move 1 halts rules_spec_changed with exit 2."""
    # Arrange
    tampered = copy.deepcopy(CANONICAL_RULES_PAYLOAD)
    tampered["win_tile"] = 4096
    game = FakeGame(_MULTI_MOVE_BOARD, spawn_script=_MULTI_MOVE_SPAWN_SCRIPT)
    game.faults.rules_payload_after_n_calls = 2
    game.faults.tampered_payload = tampered
    turn = FakeTurn(game)
    policy = ScriptedPolicy(["left", "down"])
    player = ClosedLoopPlayer(turn, "sess-fake", policy=policy, capture=capture)

    # Act
    outcome = player.run()

    # Assert
    assert outcome.status == "halted"
    assert outcome.exit_code == 2
    assert outcome.halt is not None
    assert outcome.halt.reason == "rules_spec_changed"
    assert outcome.moves == 1


def test_completed_game_frame_accounting_and_run_ids(game_dir: Path, capture: GameCapture) -> None:
    """AC-7 (player side): frames.jsonl has moves + 2 lines and run_ids match game.json in order."""
    # Arrange
    game = FakeGame(_ONE_MOVE_TO_GAME_OVER_BOARD, spawn_script=_ONE_MOVE_SPAWN_SCRIPT)
    turn = FakeTurn(game)
    policy = ScriptedPolicy(["left"])
    player = ClosedLoopPlayer(turn, "sess-fake", policy=policy, capture=capture)

    # Act
    outcome = player.run()
    frames = _read_jsonl(game_dir / "frames.jsonl")
    index = json.loads((game_dir / "game.json").read_text(encoding="utf-8"))

    # Assert
    expected_moves = outcome.moves
    assert expected_moves == 1
    assert len(frames) == expected_moves + 2
    assert [f["label"] for f in frames] == ["start", "move-00001", "game-over"]
    assert all(f["run_id"] is not None for f in frames)
    frame_run_ids = [f["run_id"] for f in frames]
    # GR-ace8aea2.3.3: game.json["run_ids"] includes reset and key interaction run_ids
    # in addition to every screenshot frame run_id.
    assert all(rid in index["run_ids"] for rid in frame_run_ids)
    assert len(index["run_ids"]) > len(frame_run_ids)
    assert index["moves"] == expected_moves
    assert index["status"] == "completed"


def test_force_failure_key_drop_hook(capture: GameCapture) -> None:
    """force_failure='key-drop' omits the key op on move 1 and triggers key_dropped exit 1."""
    # Arrange
    game = FakeGame(_MULTI_MOVE_BOARD, spawn_script=_MULTI_MOVE_SPAWN_SCRIPT)
    turn = FakeTurn(game)
    policy = ScriptedPolicy(["left"])
    player = ClosedLoopPlayer(
        turn,
        "sess-fake",
        policy=policy,
        capture=capture,
        force_failure="key-drop",
    )

    # Act
    outcome = player.run()

    # Assert
    assert outcome.status == "halted"
    assert outcome.exit_code == 1
    assert outcome.halt is not None
    assert outcome.halt.reason == "key_dropped"


def test_force_failure_rules_mismatch_hook(capture: GameCapture) -> None:
    """force_failure='rules-mismatch' tampers pre-game up simulate_move and triggers rules_mismatch."""
    # Arrange
    game = FakeGame(_MULTI_MOVE_BOARD, spawn_script=_MULTI_MOVE_SPAWN_SCRIPT)
    turn = FakeTurn(game)
    policy = ScriptedPolicy(["left"])
    player = ClosedLoopPlayer(
        turn,
        "sess-fake",
        policy=policy,
        capture=capture,
        force_failure="rules-mismatch",
    )

    # Act
    outcome = player.run()

    # Assert
    assert outcome.status == "halted"
    assert outcome.exit_code == 1
    assert outcome.halt is not None
    assert outcome.halt.reason == "rules_mismatch"


def test_settle_timeout_halts(capture: GameCapture) -> None:
    """get_ready error halts with reason settle_timeout and exit 1."""
    # Arrange
    game = FakeGame(_MULTI_MOVE_BOARD, spawn_script=_MULTI_MOVE_SPAWN_SCRIPT)
    game.faults.settle_timeout = True
    turn = FakeTurn(game)
    policy = ScriptedPolicy(["left"])
    player = ClosedLoopPlayer(turn, "sess-fake", policy=policy, capture=capture)

    # Act
    outcome = player.run()

    # Assert
    assert outcome.status == "halted"
    assert outcome.exit_code == 1
    assert outcome.halt is not None
    assert outcome.halt.reason == "settle_timeout"


def test_error_halt_on_tool_error(capture: GameCapture) -> None:
    """Unexpected simulate_move tool error halts with reason error and exit 1."""
    # Arrange
    game = FakeGame(_MULTI_MOVE_BOARD, spawn_script=_MULTI_MOVE_SPAWN_SCRIPT)
    turn = FakeTurn(game)
    original_call = turn.instrument.call

    def _failing_call(
        session_id: str,
        name: str,
        arguments: Mapping[str, object] | None = None,
        *,
        instrument: str | None = None,
        timeout_ms: int = 5000,
        timing: object = None,
        raise_on_error: bool = False,
    ) -> object:
        if name == "simulate_move":
            raise RuntimeError("injected simulate_move failure")
        return original_call(
            session_id,
            name,
            arguments,
            instrument=instrument,
            timeout_ms=timeout_ms,
            timing=timing,
            raise_on_error=raise_on_error,
        )

    turn.instrument.call = _failing_call  # type: ignore[method-assign]
    policy = ScriptedPolicy(["left"])
    player = ClosedLoopPlayer(turn, "sess-fake", policy=policy, capture=capture)

    # Act
    outcome = player.run()

    # Assert
    assert outcome.status == "halted"
    assert outcome.exit_code == 1
    assert outcome.halt is not None
    assert outcome.halt.reason == "error"


def test_expectimax_policy_wraps_choose_move() -> None:
    """ExpectimaxPolicy delegates choose(state, spec) to choose_move(state, spec, settings)."""
    # Arrange
    state = model.from_board(_MULTI_MOVE_BOARD)
    spec = CANONICAL_SPEC
    policy = ExpectimaxPolicy()

    # Act
    direction = policy.choose(state, spec)

    # Assert
    expected = choose_move(state, spec, EngineSettings()).direction
    assert direction == expected
    assert direction in {"up", "down", "left", "right"}
    assert callable(getattr(policy, "choose", None))


def test_decode_real_taketurn_tool_result() -> None:
    """HIGH-1: decode_tool_result decodes real TakeTurn ToolResult (.structured and ContentBlock.text)."""
    # Arrange
    payload = {"schema": "favur2048/rules/1", "size": 4}
    structured_result = ToolResult(
        content=(ContentBlock(text=json.dumps(payload)),),
        structured=payload,
        is_error=False,
    )
    text_only_result = ToolResult(
        content=(ContentBlock(text=json.dumps(payload)),),
        structured=None,
        is_error=False,
    )
    error_result = ToolResult(
        content=(ContentBlock(text="boom: invalid direction"),),
        structured={"error": "invalid_direction"},
        is_error=True,
    )

    # Act & Assert
    assert decode_tool_result(structured_result) == payload
    assert decode_tool_result(text_only_result) == payload
    with pytest.raises(PlayerError) as exc_info:
        decode_tool_result(error_result)
    assert exc_info.value.reason == "tool_error"
    assert "invalid_direction" in str(exc_info.value) or "boom" in str(exc_info.value)


def test_prediction_mismatch_on_different_spawn_cell(game_dir: Path, capture: GameCapture) -> None:
    """MEDIUM-1: post-key spawn at a different cell than simulate_move predicted halts prediction_mismatch."""
    # Arrange: board with two empty cells; simulate_move predicts spawn at (2, 3), actual spawns at (3, 3)
    game = FakeGame(_MULTI_MOVE_BOARD, spawn_script=[(2, 3, 2)])
    predicted = game.simulate("left")
    board_after_slide = copy.deepcopy(predicted["board_after_slide"])
    assert isinstance(board_after_slide, list)
    # Place spawn at (3, 3) instead of predicted (2, 3) — still 1 spawn diff from board_after_slide
    alt_board = copy.deepcopy(board_after_slide)
    assert alt_board[3][3] == 0
    alt_board[3][3] = 2
    assert alt_board != predicted["board"]
    game.faults.tamper_apply_direction = "left"
    game.faults.tamper_apply_board = alt_board
    turn = FakeTurn(game)
    policy = ScriptedPolicy(["left", "down"])
    player = ClosedLoopPlayer(turn, "sess-fake", policy=policy, capture=capture)

    # Act
    outcome = player.run()

    # Assert
    assert outcome.status == "halted"
    assert outcome.exit_code == 1
    assert outcome.halt is not None
    assert outcome.halt.reason == "prediction_mismatch"


def test_prediction_mismatch_on_score_difference(game_dir: Path, capture: GameCapture) -> None:
    """MEDIUM-1: post-key score differing from simulate_move prediction halts prediction_mismatch."""
    # Arrange
    game = FakeGame(_MULTI_MOVE_BOARD, spawn_script=_MULTI_MOVE_SPAWN_SCRIPT)
    predicted = game.simulate("left")
    game.faults.tamper_apply_direction = "left"
    game.faults.tamper_apply_board = copy.deepcopy(predicted["board"])  # type: ignore[arg-type]
    game.faults.tamper_apply_score = int(predicted["score"]) + 999  # type: ignore[arg-type]
    turn = FakeTurn(game)
    policy = ScriptedPolicy(["left", "down"])
    player = ClosedLoopPlayer(turn, "sess-fake", policy=policy, capture=capture)

    # Act
    outcome = player.run()

    # Assert
    assert outcome.status == "halted"
    assert outcome.exit_code == 1
    assert outcome.halt is not None
    assert outcome.halt.reason == "prediction_mismatch"


def test_default_settle_ms_is_60(capture: GameCapture) -> None:
    """LOW (A-P6-3): ClosedLoopPlayer defaults settle_ms to 60."""
    game = FakeGame(_ONE_MOVE_TO_GAME_OVER_BOARD, spawn_script=_ONE_MOVE_SPAWN_SCRIPT)
    turn = FakeTurn(game)
    player = ClosedLoopPlayer(turn, "sess-fake", policy=ScriptedPolicy(["left"]), capture=capture)
    assert player._settle_ms == 60


def test_extract_screenshot_path_reads_real_image_ref_and_step_artifact_ref() -> None:
    """LOW: _extract_screenshot_path reads Observation.image_ref and SequenceResult.steps[-1].artifact_ref."""
    obs = FakeObservation(
        observation_id="obs_1",
        label="start",
        image_bytes=b"",
        image_ref="runs/r1/observations/start.png",
    )
    seq = FakeSequenceResult(
        run_id="r1",
        interaction_id="i1",
        steps=[
            FakeStepResult(operation_id="op_0", index=0, family="window", verb="key"),
            FakeStepResult(
                operation_id="op_1",
                index=1,
                family="observe",
                verb="screenshot",
                artifact_ref="runs/r1/observations/move-00001.png",
            ),
        ],
    )
    assert _extract_screenshot_path(obs, "start") == "runs/r1/observations/start.png"
    assert _extract_screenshot_path(seq, "move-00001") == "runs/r1/observations/move-00001.png"


def test_seeded_player_passes_seed_to_reset(capture: GameCapture) -> None:
    """TEST R1 (AC-8, review Fix 1): seeded ClosedLoopPlayer passes {'seed': N} to reset."""
    # Arrange
    game = FakeGame(_ONE_MOVE_TO_GAME_OVER_BOARD, spawn_script=_ONE_MOVE_SPAWN_SCRIPT)
    turn = FakeTurn(game)
    policy = ScriptedPolicy(["left", "down", "right", "up"])
    player = ClosedLoopPlayer(turn, "sess-fake", policy=policy, capture=capture, seed=7)

    # Act
    outcome = player.run()

    # Assert
    instrument_calls = [entry for entry in turn.call_log if entry["kind"] == "instrument"]
    reset_calls = [entry for entry in instrument_calls if entry["name"] == "reset"]
    assert len(reset_calls) == 1
    assert reset_calls[0]["arguments"] == {"seed": 7}
    assert outcome.status == "completed"


def test_unseeded_player_calls_reset_with_empty_arguments(capture: GameCapture) -> None:
    """TEST R2 (AC-8 regression): unseeded ClosedLoopPlayer calls reset with empty arguments."""
    # Arrange
    game = FakeGame(_ONE_MOVE_TO_GAME_OVER_BOARD, spawn_script=_ONE_MOVE_SPAWN_SCRIPT)
    turn = FakeTurn(game)
    policy = ScriptedPolicy(["left", "down", "right", "up"])
    player = ClosedLoopPlayer(turn, "sess-fake", policy=policy, capture=capture)

    # Act
    outcome = player.run()

    # Assert
    instrument_calls = [entry for entry in turn.call_log if entry["kind"] == "instrument"]
    reset_calls = [entry for entry in instrument_calls if entry["name"] == "reset"]
    assert len(reset_calls) == 1
    assert reset_calls[0]["arguments"] == {}
    assert outcome.status == "completed"


@pytest.mark.parametrize("seed", [3, 0])
def test_seeded_player_play_direct_passes_seed_to_reset(
    seed: int,
    capture: GameCapture,
) -> None:
    """RF-d1230dd29c12554da61a: ClosedLoopPlayer.play() passes {'seed': N} (including 0) to reset."""
    # Arrange
    game = FakeGame(_ONE_MOVE_TO_GAME_OVER_BOARD, spawn_script=_ONE_MOVE_SPAWN_SCRIPT)
    turn = FakeTurn(game)
    policy = ScriptedPolicy(["left", "down", "right", "up"])
    player = ClosedLoopPlayer(turn, "sess-fake", policy=policy, capture=capture, seed=seed)

    # Act
    outcome = player.play()

    # Assert
    instrument_calls = [entry for entry in turn.call_log if entry["kind"] == "instrument"]
    reset_calls = [entry for entry in instrument_calls if entry["name"] == "reset"]
    assert len(reset_calls) == 1
    assert reset_calls[0]["arguments"] == {"seed": seed}
    assert outcome.status == "completed"


@pytest.mark.parametrize(
    ("entry_method", "extra_kwargs", "expected_status"),
    [
        ("play", {"force_failure": "rules-mismatch"}, "halted"),
        ("run", {"force_failure": "rules-mismatch"}, "halted"),
        ("play", {"max_moves": 0}, "completed"),
        ("run", {"max_moves": 0}, "completed"),
    ],
)
def test_seeded_player_passes_seed_to_reset_across_all_play_paths(
    entry_method: str,
    extra_kwargs: dict[str, object],
    expected_status: str,
    capture: GameCapture,
) -> None:
    """RF-d1230dd29c12554da61a: ClosedLoopPlayer passes {'seed': 3} to reset on halted and capped paths."""
    # Arrange
    game = FakeGame(_MULTI_MOVE_BOARD, spawn_script=_MULTI_MOVE_SPAWN_SCRIPT)
    turn = FakeTurn(game)
    policy = ScriptedPolicy(["left", "down"])
    player = ClosedLoopPlayer(
        turn,
        "sess-fake",
        policy=policy,
        capture=capture,
        seed=3,
        **extra_kwargs,  # type: ignore[arg-type]
    )

    # Act
    outcome = getattr(player, entry_method)()

    # Assert
    instrument_calls = [entry for entry in turn.call_log if entry["kind"] == "instrument"]
    reset_calls = [entry for entry in instrument_calls if entry["name"] == "reset"]
    assert len(reset_calls) == 1
    assert reset_calls[0]["arguments"] == {"seed": 3}
    assert outcome.status == expected_status


def test_move_screenshot_captured_after_move_count_advancement(
    game_dir: Path,
    capture: GameCapture,
) -> None:
    """GR-ace8aea2.2.1 (T1): move screenshot is captured strictly after move_count advancement."""
    # Arrange
    game = FakeGame(_ONE_MOVE_TO_GAME_OVER_BOARD, spawn_script=_ONE_MOVE_SPAWN_SCRIPT)
    turn = FakeTurn(game)
    policy = ScriptedPolicy(["left", "down", "right", "up"])
    player = ClosedLoopPlayer(turn, "sess-fake", policy=policy, capture=capture)

    # Act
    outcome = player.run()

    # Assert
    assert outcome.status == "completed"
    # For each move n >= 1, the observe("move-0000n") call must happen AFTER a
    # post-key get_state call (not inside the same execute as window_key).
    key_indices = [i for i, e in enumerate(turn.call_log) if e["kind"] == "window_key"]
    assert len(key_indices) >= 1
    for move_num, key_idx in enumerate(key_indices, start=1):
        label = f"move-{move_num:05d}"
        observe_indices = [
            i
            for i, e in enumerate(turn.call_log)
            if e["kind"] == "observe" and e.get("label") == label
        ]
        assert len(observe_indices) == 1, f"Expected exactly one observe for {label}"
        obs_idx = observe_indices[0]
        between = turn.call_log[key_idx + 1 : obs_idx]
        confirming_states = [
            e for e in between if e["kind"] == "instrument" and e.get("name") == "get_state"
        ]
        assert len(confirming_states) >= 1, (
            f"Observe {label!r} at log index {obs_idx} occurred before post-key get_state "
            f"(key_idx={key_idx}, between={between!r})"
        )


def test_player_source_has_no_time_sleep() -> None:
    """GR-ace8aea2.2.1 (T2): autoplayer/player.py has zero wall-clock time.sleep calls."""
    # Arrange
    import ast

    source = _PLAYER_SOURCE_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(_PLAYER_SOURCE_PATH))

    # Act
    sleep_calls: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr == "sleep":
                sleep_calls.append(node.lineno)
            elif isinstance(func, ast.Name) and func.id == "sleep":
                sleep_calls.append(node.lineno)

    # Assert
    assert (
        sleep_calls == []
    ), f"autoplayer/player.py must not use wall-clock sleep retries; found at lines {sleep_calls}"


def test_move_screenshot_not_captured_on_key_drop(
    game_dir: Path,
    capture: GameCapture,
) -> None:
    """GR-ace8aea2.2.1 (T7): key-drop halt captures start and halt screenshots only, never move-00001."""
    # Arrange
    game = FakeGame(_MULTI_MOVE_BOARD, spawn_script=_MULTI_MOVE_SPAWN_SCRIPT)
    game.faults.drop_key_once = True
    turn = FakeTurn(game)
    policy = ScriptedPolicy(["left", "down"])
    player = ClosedLoopPlayer(turn, "sess-fake", policy=policy, capture=capture)

    # Act
    outcome = player.run()

    # Assert
    assert outcome.status == "halted"
    assert outcome.halt is not None
    assert outcome.halt.reason == "key_dropped"
    observe_labels = [e["label"] for e in turn.call_log if e["kind"] == "observe"]
    assert observe_labels == [
        "start",
        "halt",
    ], f"Expected only ['start', 'halt'] observe calls on key drop, got {observe_labels!r}"
