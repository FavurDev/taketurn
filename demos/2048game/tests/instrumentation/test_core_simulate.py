"""Headless TDD red-phase unit tests for simulate_move and get_rules (T1-T7). Stdlib + pytest only."""

from __future__ import annotations

import copy
import math
import random

import pytest
from src.game.board import DIRECTIONS, Board
from src.game.twist import Twist
from src.instrumentation.core.bound import encode_bounded
from src.instrumentation.core.errors import CoreError, ErrorCode
from src.instrumentation.core.model_port import ModelPort
from src.instrumentation.core.schema import build_state
from src.instrumentation.core.tools import CoreTools

_VERTICAL_BOARD = [
    [2, 0, 0, 0],
    [2, 0, 0, 0],
    [4, 0, 0, 0],
    [0, 0, 0, 0],
]

_HORIZONTAL_BOARD = [
    [2, 2, 0, 0],
    [0, 0, 0, 0],
    [4, 0, 4, 0],
    [0, 0, 0, 0],
]

_EXPECTED_SIMULATE_KEYS = [
    "schema",
    "direction",
    "legal",
    "board_after_slide",
    "board",
    "score_delta",
    "score",
    "spawn",
    "game_over",
    "move_count",
]

_EXPECTED_RULES_KEYS = [
    "schema",
    "size",
    "directions",
    "start_tiles",
    "spawn",
    "twist",
    "win_tile",
]


@pytest.mark.parametrize(
    ("direction", "grid", "expected_slide", "expected_delta"),
    [
        (
            "up",
            _VERTICAL_BOARD,
            [
                [4, 0, 0, 0],
                [4, 0, 0, 0],
                [0, 0, 0, 0],
                [0, 0, 0, 0],
            ],
            4,
        ),
        (
            "down",
            _VERTICAL_BOARD,
            [
                [0, 0, 0, 0],
                [0, 0, 0, 0],
                [4, 0, 0, 0],
                [4, 0, 0, 0],
            ],
            4,
        ),
        (
            "left",
            _HORIZONTAL_BOARD,
            [
                [4, 0, 0, 0],
                [0, 0, 0, 0],
                [8, 0, 0, 0],
                [0, 0, 0, 0],
            ],
            12,
        ),
        (
            "right",
            _HORIZONTAL_BOARD,
            [
                [0, 0, 0, 4],
                [0, 0, 0, 0],
                [0, 0, 0, 8],
                [0, 0, 0, 0],
            ],
            12,
        ),
    ],
    ids=["up", "down", "left", "right"],
)
def test_simulate_move_hand_worked_directions(
    seeded_app, direction, grid, expected_slide, expected_delta
):
    """T1: hand-worked board in each direction returns expected slide, delta, and legal."""
    # Arrange
    port = ModelPort(seeded_app)
    tools = CoreTools(port, frame_source=seeded_app, default_seed=12345)
    tools.call("load_board", {"board": [row[:] for row in grid], "score": 0})
    live_score = port.score()
    live_move_count = port.move_count()

    # Act
    result = tools.call("simulate_move", {"direction": direction})

    # Assert
    assert result["legal"] is True
    assert result["board_after_slide"] == expected_slide
    assert result["score_delta"] == expected_delta
    assert result["score"] == live_score + expected_delta
    assert result["move_count"] == live_move_count + 1


def test_simulate_move_illegal_direction(seeded_app):
    """T2: illegal direction returns legal=False, unchanged board, score_delta=0, spawn=None."""
    # Arrange
    input_grid = [
        [2, 4, 8, 16],
        [0, 0, 0, 0],
        [0, 0, 0, 0],
        [0, 0, 0, 0],
    ]
    port = ModelPort(seeded_app)
    tools = CoreTools(port, frame_source=seeded_app, default_seed=12345)
    tools.call("load_board", {"board": [row[:] for row in input_grid], "score": 0})
    live_score = port.score()
    live_move_count = port.move_count()

    # Act
    result = tools.call("simulate_move", {"direction": "up"})

    # Assert
    assert result["legal"] is False
    assert result["board_after_slide"] == input_grid
    assert result["board"] == input_grid
    assert result["score_delta"] == 0
    assert result["spawn"] is None
    assert result["score"] == live_score
    assert result["move_count"] == live_move_count
    assert result["game_over"] is False


def test_simulate_move_spawn_matches_deepcopy_of_live_twist(seeded_app):
    """T3: spawn and board equal applying copy.deepcopy(live_twist) to the slid copy."""
    # Arrange
    port = ModelPort(seeded_app)
    tools = CoreTools(port, frame_source=seeded_app, default_seed=12345)
    tools.call("load_board", {"board": [row[:] for row in _HORIZONTAL_BOARD], "score": 0})
    live_twist = port.twist()
    live_state_before = live_twist._rng.getstate()
    live_peek_before = live_twist.peek()

    twist_copy = copy.deepcopy(live_twist)
    board_copy = Board(grid=copy.deepcopy(port.board()))
    board_copy.slide("left")
    twist_copy.apply(board_copy)
    peeked = twist_copy.peek()
    assert peeked is not None
    board_copy._grid[peeked[1]][peeked[2]] = peeked[0]
    expected_board = [list(row) for row in board_copy._grid]

    # Act
    result = tools.call("simulate_move", {"direction": "left"})

    # Assert
    assert result["spawn"] == {"value": peeked[0], "row": peeked[1], "col": peeked[2]}
    assert result["board"] == expected_board
    assert live_twist.peek() == live_peek_before
    assert live_twist._rng.getstate() == live_state_before


def test_simulate_move_result_key_order_and_schema(seeded_app):
    """T4: result keys follow schema order and schema == favur2048/simulate-move/1."""
    # Arrange
    port = ModelPort(seeded_app)
    tools = CoreTools(port, frame_source=seeded_app, default_seed=12345)
    tools.call("load_board", {"board": [row[:] for row in _HORIZONTAL_BOARD], "score": 0})

    # Act
    result = tools.call("simulate_move", {"direction": "left"})

    # Assert
    assert list(result.keys()) == _EXPECTED_SIMULATE_KEYS
    assert result["schema"] == "favur2048/simulate-move/1"
    assert result["direction"] == "left"


def test_simulate_move_invalid_params_leave_state_unchanged(seeded_app):
    """T5: invalid params for simulate_move raise INVALID_PARAMS and leave state unchanged."""
    # Arrange
    port = ModelPort(seeded_app)
    tools = CoreTools(port, frame_source=seeded_app, default_seed=12345)
    tools.call("load_board", {"board": [row[:] for row in _HORIZONTAL_BOARD], "score": 0})
    before = encode_bounded(build_state(port))
    cases = [
        (None, "simulate_move: direction required"),
        ({}, "simulate_move: direction required"),
        (
            {"direction": "diagonal"},
            "simulate_move: direction: expected one of up, down, left, right",
        ),
        ({"direction": 5}, "simulate_move: direction: expected string"),
        ({"direction": "up", "extra": 1}, "simulate_move: unknown parameter: extra"),
        ([1], "simulate_move: params: expected object"),
    ]

    # Act + Assert
    for bad_params, expected_message in cases:
        with pytest.raises(CoreError) as exc_info:
            tools.call("simulate_move", bad_params)
        assert exc_info.value.code == ErrorCode.INVALID_PARAMS
        assert exc_info.value.message == expected_message

    assert encode_bounded(build_state(port)) == before


def test_get_rules_shape_key_order_and_invalid_params(seeded_app):
    """T6: get_rules returns static constants in schema order and rejects non-empty params."""
    # Arrange
    port = ModelPort(seeded_app)
    tools = CoreTools(port, frame_source=seeded_app, default_seed=12345)

    # Act
    rules_none = tools.call("get_rules", None)
    rules_empty = tools.call("get_rules", {})

    # Assert
    assert rules_none == rules_empty
    assert list(rules_none.keys()) == _EXPECTED_RULES_KEYS
    assert rules_none["schema"] == "favur2048/rules/1"
    assert rules_none["size"] == 4
    assert rules_none["directions"] == ["up", "down", "left", "right"]
    assert rules_none["start_tiles"] == 2
    assert rules_none["spawn"] == {
        "cell": "uniform_empty",
        "values": [{"value": 2, "weight": 0.9}, {"value": 4, "weight": 0.1}],
        "source": "twist",
    }
    assert rules_none["twist"] == {
        "name": "spawn preview",
        "kind": "spawn_preview",
        "preview_depth": 1,
        "undo_rewinds_preview": True,
    }
    assert rules_none["win_tile"] == 2048

    with pytest.raises(CoreError) as exc_info:
        tools.call("get_rules", {"x": 1})
    assert exc_info.value.code == ErrorCode.INVALID_PARAMS
    assert exc_info.value.message == "get_rules: unknown parameter: x"

    with pytest.raises(CoreError) as exc_info:
        tools.call("get_rules", [1])
    assert exc_info.value.code == ErrorCode.INVALID_PARAMS
    assert exc_info.value.message == "get_rules: params: expected object"


def test_get_rules_constants_match_seeded_game_behaviour(seeded_app):
    """T7: get_rules constants agree with 10,000 seeded spawns within 4-sigma binomial tolerance."""
    # Arrange
    port = ModelPort(seeded_app)
    tools = CoreTools(port, frame_source=seeded_app, default_seed=12345)
    rules_payload = tools.call("get_rules", None)
    trials = 10_000
    rng = random.Random(20261219)
    twist = Twist(rng=rng)
    board = Board(grid=[[0] * 4 for _ in range(4)])
    value_counts: dict[int, int] = {}
    cell_counts: dict[tuple[int, int], int] = {(r, c): 0 for r in range(4) for c in range(4)}

    # Act
    for _ in range(trials):
        twist.apply(board)
        peeked = twist.peek()
        assert peeked is not None
        value, row, col = peeked
        value_counts[value] = value_counts.get(value, 0) + 1
        cell_counts[(row, col)] += 1

    # Assert
    assert set(value_counts.keys()) <= {2, 4}
    val_tol = 4.0 * math.sqrt(0.9 * 0.1 / trials)
    assert abs(value_counts.get(2, 0) / trials - 0.9) <= val_tol
    assert abs(value_counts.get(4, 0) / trials - 0.1) <= val_tol

    cell_p = 1.0 / 16.0
    cell_tol = 4.0 * math.sqrt(cell_p * (1.0 - cell_p) / trials)
    for cell, count in cell_counts.items():
        assert abs(count / trials - cell_p) <= cell_tol, f"cell {cell} out of tolerance"

    assert rules_payload["twist"]["name"] == twist.describe()
    assert rules_payload["directions"] == list(DIRECTIONS)

    port.install_run(12345, None, None)
    non_zero_tiles = sum(1 for row in port.board() for cell in row if cell != 0)
    assert rules_payload["start_tiles"] == non_zero_tiles == 2
    assert rules_payload["win_tile"] == 2048
