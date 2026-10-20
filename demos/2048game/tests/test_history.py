"""Canonical headless tests for History exact-undo stack plus pipeline integration."""

import copy
import pathlib

from src.game.board import Board

GAME_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _grid(tag):
    base = [[0] * 5 for _ in range(5)]
    base[0][0] = tag
    base[1][1] = tag + 1
    return base


def test_push_three_undo_one_restores_move_two():
    # Arrange
    from src.game.history import History

    h = History()
    g0, g1, g2 = _grid(2), _grid(4), _grid(8)
    # Act
    h.push(Board(grid=g0), 0)
    h.push(g1, 4)
    h.push(Board(grid=g2), 12)
    result = h.undo()
    # Assert
    assert result[0] == g2
    assert result[1] == 12
    assert h.depth() == 2


def test_mutation_after_push_isolation():
    # Arrange
    from src.game.history import History

    h = History()
    live = _grid(2)
    # Act
    h.push(live, 0)
    live[0][0] = 9999
    result = h.undo()
    # Assert
    assert result[0] == _grid(2)


def test_mutated_return_does_not_corrupt_stack():
    # Arrange
    from src.game.history import History

    h = History()
    g0, g1 = _grid(2), _grid(4)
    h.push(g0, 0)
    h.push(g1, 4)
    # Act
    first = h.undo()
    first[0][0][0] = 9999
    second = h.undo()
    # Assert
    assert second[0] == g0
    assert second[1] == 0


def test_empty_undo_returns_none_unchanged():
    # Arrange
    from src.game.history import History

    h = History()
    # Act
    result = h.undo()
    # Assert
    assert result is None
    assert h.depth() == 0


def test_undo_past_exhaustion_returns_none():
    # Arrange
    from src.game.history import History

    h = History()
    h.push(_grid(2), 0)
    h.undo()
    # Act
    result = h.undo()
    # Assert
    assert result is None
    assert h.depth() == 0


def test_depth_counts_pushes_exactly():
    # Arrange
    from src.game.history import History

    h = History()
    # Act
    h.push(_grid(2), 0)
    h.push(_grid(4), 4)
    h.push(_grid(8), 12)
    # Assert
    assert h.depth() == 3


def test_depth_decrements_on_undo():
    # Arrange
    from src.game.history import History

    h = History()
    h.push(_grid(2), 0)
    h.push(_grid(4), 4)
    h.push(_grid(8), 12)
    # Act
    h.undo()
    # Assert
    assert h.depth() == 2
    second = h.undo()
    assert second[0] == _grid(4)
    assert second[1] == 4


def test_purity_no_pygame_import():
    # Arrange
    path = GAME_ROOT / "src" / "game" / "history.py"
    # Act
    text = path.read_text(encoding="utf-8")
    # Assert
    assert "pygame" not in text
    assert "SystemRandom" not in text


def test_pipeline_three_moves_then_undo_restores_exact_triple():
    # Arrange
    from src.game.history import History
    from src.game.score import Score

    patterns = [
        [[2, 2, 0, 0, 0], [0] * 5, [0] * 5, [0] * 5, [0] * 5],
        [[4, 4, 8, 0, 0], [2, 0, 0, 0, 0], [0] * 5, [0] * 5, [0] * 5],
        [[2, 0, 2, 0, 0], [4, 4, 0, 0, 0], [0] * 5, [0] * 5, [0] * 5],
    ]
    board = Board(grid=patterns[0], rng=7)
    score = Score()
    hist = History()
    # Act: three push-slide-score cycles on guaranteed-changing moves
    for i, pattern in enumerate(patterns):
        board._grid = copy.deepcopy(pattern)
        if i == 2:
            pre_grid = copy.deepcopy(board._grid)
            pre_score = score.value
            pre_depth = hist.depth() + 1
        hist.push(board, score.value)
        _, delta, changed = board.slide("left")
        assert changed
        score.add(delta)
    restored = hist.undo()
    # Assert
    assert restored[0] == pre_grid
    assert restored[1] == pre_score
    assert hist.depth() == pre_depth - 1
