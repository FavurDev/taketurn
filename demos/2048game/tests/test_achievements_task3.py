"""TDD red-phase tests for Achievements registry + once-only evaluate (T01-T15).

Targets src.game.achievements which does not exist yet; tests must FAIL
with ImportError (red phase). Stdlib only, headless, no pygame.
"""

import pathlib

import pytest

from src.game.board import Board


def _empty_grid():
    return [[0] * 5 for _ in range(5)]


def _grid_with(value, r=0, c=0):
    grid = _empty_grid()
    grid[r][c] = value
    return grid


def _dead_grid():
    return [[2 if (r + c) % 2 == 0 else 4 for c in range(5)] for r in range(5)]


def _full_live_grid():
    grid = _dead_grid()
    grid[0][0] = 8
    grid[0][1] = 8
    return grid


def test_t01_first_merge():
    # Arrange
    from src.game.achievements import Achievements

    tracker = Achievements()
    board = Board(grid=_empty_grid())
    tracker.notify_merge(4)
    # Act
    result = tracker.evaluate(board, 0, 1)
    # Assert
    assert result == ["First Merge"]


def test_t02_score_500():
    # Arrange
    from src.game.achievements import Achievements

    tracker = Achievements()
    board = Board(grid=_empty_grid())
    # Act
    result = tracker.evaluate(board, 500, 1)
    neg = Achievements().evaluate(Board(grid=_empty_grid()), 499, 1)
    # Assert
    assert result == ["Score 500"]
    assert neg == []


def test_t03_tile_128():
    # Arrange
    from src.game.achievements import Achievements

    tracker = Achievements()
    board = Board(grid=_grid_with(128))
    # Act
    result = tracker.evaluate(board, 0, 1)
    # Assert
    assert result == ["Tile 128"]


def test_t04_tile_512():
    # Arrange
    from src.game.achievements import Achievements

    tracker = Achievements()
    board = Board(grid=_grid_with(512))
    # Act
    result = tracker.evaluate(board, 0, 1)
    # Assert
    assert result == ["Tile 512"]


def test_t05_tile_1024():
    # Arrange
    from src.game.achievements import Achievements

    tracker = Achievements()
    board = Board(grid=_grid_with(1024))
    # Act
    result = tracker.evaluate(board, 0, 1)
    # Assert
    assert result == ["Tile 1024"]


def test_t06_marathon_100():
    # Arrange
    from src.game.achievements import Achievements

    tracker = Achievements()
    board = Board(grid=_empty_grid())
    # Act
    result = tracker.evaluate(board, 0, 100)
    # Assert
    assert result == ["Marathon 100"]


def test_t07_comeback_pinned():
    # Arrange
    from src.game.achievements import Achievements

    tracker = Achievements()
    board = Board(grid=_empty_grid())
    tracker.notify_undo()
    tracker.notify_move(True)
    tracker.notify_merge(4)
    # Act
    result = tracker.evaluate(board, 0, 1)
    # Assert (SOW-correct co-unlock: any merge also unlocks First Merge)
    assert result == ["First Merge", "Comeback"]
    # Arrange (negative twin: merge after 4 moves)
    neg_tracker = Achievements()
    neg_tracker.notify_undo()
    for _ in range(4):
        neg_tracker.notify_move(True)
    neg_tracker.notify_merge(4)
    # Act
    neg = neg_tracker.evaluate(Board(grid=_empty_grid()), 0, 5)
    # Assert (Comeback window expired, but First Merge still holds)
    assert neg == ["First Merge"]


def test_t08_big_merge():
    # Arrange
    from src.game.achievements import Achievements

    tracker = Achievements()
    board = Board(grid=_empty_grid())
    tracker.notify_merge(64)
    # Act
    result = tracker.evaluate(board, 0, 1)
    # Assert (SOW-correct co-unlock: any merge also unlocks First Merge)
    assert result == ["First Merge", "Big Merge"]
    # Arrange (negative: delta 32)
    neg_tracker = Achievements()
    neg_tracker.notify_merge(32)
    # Act
    neg = neg_tracker.evaluate(Board(grid=_empty_grid()), 0, 1)
    # Assert (delta 32 misses Big Merge, but First Merge still holds)
    assert neg == ["First Merge"]


def test_t09_full_house_pinned():
    # Arrange
    from src.game.achievements import Achievements

    tracker = Achievements()
    board = Board(grid=_full_live_grid())
    # Act
    result = tracker.evaluate(board, 0, 1)
    # Assert
    assert result == ["Full House"]
    # Arrange (negative: dead board)
    dead = Achievements().evaluate(Board(grid=_dead_grid()), 0, 1)
    # Assert
    assert dead == []


def test_t10_survivor_pinned():
    # Arrange
    from src.game.achievements import Achievements

    tracker = Achievements()
    board = Board(grid=_empty_grid())
    for _ in range(20):
        tracker.notify_move(True)
    # Act
    result = tracker.evaluate(board, 0, 20)
    # Assert
    assert result == ["Survivor"]
    # Arrange (negative: 19 moves)
    short = Achievements()
    for _ in range(19):
        short.notify_move(True)
    # Act
    assert short.evaluate(Board(grid=_empty_grid()), 0, 19) == []
    # Arrange (undo-reset twin)
    reset = Achievements()
    for _ in range(10):
        reset.notify_move(True)
    reset.notify_undo()
    for _ in range(10):
        reset.notify_move(True)
    # Act
    assert reset.evaluate(Board(grid=_empty_grid()), 0, 20) == []


def test_t11_no_re_report():
    # Arrange
    from src.game.achievements import Achievements

    tracker = Achievements()
    board = Board(grid=_grid_with(128))
    # Act
    first = tracker.evaluate(board, 0, 1)
    second = tracker.evaluate(board, 0, 1)
    third = tracker.evaluate(board, 0, 1)
    # Assert
    assert first == ["Tile 128"]
    assert second == []
    assert third == []


def test_t12_fresh_run_first_merge():
    # Arrange
    from src.game.achievements import Achievements

    tracker = Achievements()
    grid = _empty_grid()
    grid[0][0] = 2
    grid[0][1] = 2
    board = Board(grid=grid)
    _, delta, changed = board.slide("left")
    assert changed and delta > 0
    tracker.notify_move(changed)
    tracker.notify_merge(delta)
    # Act
    result = tracker.evaluate(board, delta, 1)
    # Assert
    assert result == ["First Merge"]


def test_t13_no_pygame_import():
    # Arrange
    path = pathlib.Path("src/game/achievements.py")
    # Act
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        pytest.skip("achievements.py absent — scan pending (red phase)")
        return
    # Assert
    assert "pygame" not in text


def test_t14_malformed_none_board():
    # Arrange
    from src.game.achievements import Achievements

    tracker = Achievements()
    # Act
    result = tracker.evaluate(None, 9999, 999)
    # Assert
    assert result == []


def test_t15_malformed_ragged_grid():
    # Arrange
    from src.game.achievements import Achievements

    tracker = Achievements()
    board = Board(grid=[[1, 2, 3], ["a", None, 4.5], [0]])
    # Act
    result = tracker.evaluate(board, 9999, 999)
    # Assert
    assert result == []
