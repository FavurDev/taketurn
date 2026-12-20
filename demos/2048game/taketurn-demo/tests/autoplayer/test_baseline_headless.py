"""Headless TDD red-phase unit tests for autoplayer.baseline.RandomLegalPolicy (AC-1)."""

from __future__ import annotations

import random

import pytest

from autoplayer.baseline import RandomLegalPolicy
from autoplayer.engine import CANONICAL_SPEC, NoLegalMove, from_board, legal_moves


def test_random_legal_policy_is_reproducible_for_same_seed_and_states() -> None:
    """Two RandomLegalPolicy instances with the same seed produce identical sequences."""
    # Arrange
    state = from_board(
        [
            [2, 4, 0, 0],
            [0, 0, 0, 0],
            [0, 0, 0, 0],
            [0, 0, 0, 0],
        ]
    )
    policy_one = RandomLegalPolicy(7)
    policy_two = RandomLegalPolicy(7)

    # Act
    seq_one = [policy_one.choose(state, CANONICAL_SPEC) for _ in range(20)]
    seq_two = [policy_two.choose(state, CANONICAL_SPEC) for _ in range(20)]

    # Assert
    assert seq_one == seq_two


def test_random_legal_policy_only_chooses_legal_moves() -> None:
    """Every direction chosen across 10 varied boards is in model.legal_moves."""
    # Arrange
    boards = [
        [[2, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]],
        [[2, 4, 8, 16], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]],
        [[2, 4, 8, 16], [32, 64, 128, 256], [2, 4, 8, 16], [32, 64, 128, 0]],
        [[0, 0, 0, 2], [0, 0, 0, 4], [0, 0, 0, 8], [0, 0, 0, 16]],
        [[2, 2, 4, 8], [16, 32, 64, 128], [2, 4, 8, 16], [32, 64, 128, 256]],
        [[2, 4, 8, 16], [32, 64, 128, 256], [512, 1024, 2, 4], [8, 16, 32, 32]],
        [[2, 4, 2, 4], [4, 2, 4, 2], [2, 4, 2, 4], [4, 2, 0, 2]],
        [[0, 2, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]],
        [[2, 4, 8, 16], [2, 4, 8, 16], [0, 0, 0, 0], [0, 0, 0, 0]],
        [[2, 4, 8, 16], [32, 64, 128, 256], [4, 8, 16, 32], [64, 128, 256, 0]],
    ]
    policy = RandomLegalPolicy(11)

    # Act / Assert
    for board in boards:
        state = from_board(board)
        expected_legal = set(legal_moves(state))
        chosen = policy.choose(state, CANONICAL_SPEC)
        assert chosen in expected_legal, f"Chosen {chosen!r} not in {expected_legal!r}"


def test_random_legal_policy_raises_no_legal_move_on_terminal_board() -> None:
    """Choosing on a full board with no legal moves raises NoLegalMove."""
    # Arrange
    terminal_state = from_board(
        [
            [2, 4, 2, 4],
            [4, 2, 4, 2],
            [2, 4, 2, 4],
            [4, 2, 4, 2],
        ]
    )
    policy = RandomLegalPolicy(3)

    # Act / Assert
    with pytest.raises(NoLegalMove):
        policy.choose(terminal_state, CANONICAL_SPEC)


def test_random_legal_policy_uses_private_rng_without_mutating_module_random() -> None:
    """Calling choose does not touch the module-level random generator state."""
    # Arrange
    state = from_board(
        [
            [2, 4, 0, 0],
            [0, 0, 0, 0],
            [0, 0, 0, 0],
            [0, 0, 0, 0],
        ]
    )
    policy = RandomLegalPolicy(5)
    before_state = random.getstate()

    # Act
    for _ in range(10):
        policy.choose(state, CANONICAL_SPEC)
    after_state = random.getstate()

    # Assert
    assert after_state == before_state
