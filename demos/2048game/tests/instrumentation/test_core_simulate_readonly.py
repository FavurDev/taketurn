"""Headless TDD red-phase property test for simulate_move read-only invariant (P1). Stdlib + pytest only."""

from __future__ import annotations

import random

from src.instrumentation.core.bound import encode_bounded
from src.instrumentation.core.model_port import ModelPort
from src.instrumentation.core.schema import build_state
from src.instrumentation.core.tools import CoreTools

_HAND_BOARD = [
    [2, 2, 0, 0],
    [0, 4, 0, 0],
    [0, 0, 8, 0],
    [0, 0, 0, 0],
]


def test_simulate_move_200_random_calls_readonly_and_matches_real_apply_move(seeded_app):
    """P1: 200 random simulate_move calls leave live state byte-identical and match next apply_move."""
    # Arrange
    port = ModelPort(seeded_app)
    tools = CoreTools(port, frame_source=seeded_app, default_seed=12345)
    tools.call("load_board", {"board": [row[:] for row in _HAND_BOARD], "score": 100})

    before = {
        "state_bytes": encode_bounded(build_state(port)),
        "history_depth": port.history_depth(),
        "twist_preview": port.twist_preview(),
        "rng_state": port.twist()._rng.getstate(),
        "board": port.board(),
        "score": port.score(),
        "move_count": port.move_count(),
        "game_over": port.game_over(),
    }

    chooser = random.Random(777)
    directions = ("up", "down", "left", "right")
    first_legal_direction = None

    # Act
    for idx in range(200):
        direction = chooser.choice(directions)
        sim_result = tools.call("simulate_move", {"direction": direction})
        if first_legal_direction is None and sim_result["legal"] is True:
            first_legal_direction = direction
        if (idx + 1) % 10 == 0:
            tools.call("get_rules", None)

    after = {
        "state_bytes": encode_bounded(build_state(port)),
        "history_depth": port.history_depth(),
        "twist_preview": port.twist_preview(),
        "rng_state": port.twist()._rng.getstate(),
        "board": port.board(),
        "score": port.score(),
        "move_count": port.move_count(),
        "game_over": port.game_over(),
    }

    assert first_legal_direction is not None
    predicted = tools.call("simulate_move", {"direction": first_legal_direction})
    seeded_app.apply_move(first_legal_direction)

    # Assert
    assert after == before
    assert port.board() == predicted["board"]
    assert port.score() == predicted["score"]
    assert port.move_count() == predicted["move_count"]
    if predicted["spawn"] is not None:
        assert port.twist_preview() == (
            predicted["spawn"]["value"],
            predicted["spawn"]["row"],
            predicted["spawn"]["col"],
        )
