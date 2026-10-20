"""Task-scoped TDD red-phase tests for Rules predicates (T1-T10).

Targets src/game/rules.py which does not exist yet; collection must fail
with ImportError (red phase). Stdlib only, headless, no pygame.
"""

import copy
import pathlib

import pytest

from src.game.board import DIRECTIONS, Board


def _dead_grid():
    # Arrange helper: full 4x4 checkerboard of 2/4 with zero merges.
    return [[2 if (r + c) % 2 == 0 else 4 for c in range(4)] for r in range(4)]


def _live_grid():
    # Arrange helper: live grid with empty cells and merges available.
    grid = _dead_grid()
    grid[0][0] = 0
    grid[0][1] = 2
    grid[1][0] = 2
    return grid


def test_t1_empty_cell_not_over():
    # Arrange
    from src.game.rules import is_game_over

    board = Board(grid=_live_grid())
    # Act
    result = is_game_over(board)
    # Assert
    assert result is False


def test_t2_full_with_pair_not_over():
    # Arrange
    from src.game.rules import is_game_over

    grid = _dead_grid()
    grid[0][0] = 8
    grid[0][1] = 8
    board = Board(grid=grid)
    # Act
    result = is_game_over(board)
    # Assert
    assert result is False


def test_t3_full_zero_merges_over():
    # Arrange
    from src.game.rules import is_game_over, legal_directions

    board = Board(grid=_dead_grid())
    # Act
    over = is_game_over(board)
    legal = legal_directions(board)
    # Assert
    assert over is True
    assert legal == []


def test_t4_dead_board_illegal_every_direction():
    # Arrange
    from src.game.rules import is_legal_move

    board = Board(grid=_dead_grid())
    # Act
    results = [is_legal_move(board, d) for d in DIRECTIONS]
    # Assert
    assert results == [False, False, False, False]


def test_t5_live_enumeration_matches():
    # Arrange
    from src.game.rules import is_legal_move, legal_directions

    board = Board(grid=_live_grid())
    # Act
    expected = [d for d in DIRECTIONS if is_legal_move(board, d)]
    actual = legal_directions(board)
    # Assert
    assert actual == expected
    assert len(actual) > 0


def test_t6_illegal_leaves_bit_identical():
    # Arrange
    from src.game.rules import is_legal_move, legal_directions

    board = Board(grid=_live_grid())
    snapshot = copy.deepcopy(board._grid)
    # Act
    is_legal_move(board, "up")
    legal_directions(board)
    # Assert
    assert board._grid == snapshot


def test_t7_repeated_calls_stable():
    # Arrange
    from src.game.rules import is_game_over, is_legal_move, legal_directions

    board = Board(grid=_live_grid())
    snapshot = copy.deepcopy(board._grid)
    # Act
    first = (
        is_game_over(board),
        [is_legal_move(board, d) for d in DIRECTIONS],
        legal_directions(board),
    )
    second = (
        is_game_over(board),
        [is_legal_move(board, d) for d in DIRECTIONS],
        legal_directions(board),
    )
    # Assert
    assert first == second
    assert board._grid == snapshot


@pytest.mark.parametrize("bogus", ["diagonal", "", "LEFT"])
def test_t8_unknown_direction_raises(bogus):
    # Arrange
    from src.game.rules import is_legal_move

    board = Board(grid=_live_grid())
    # Act / Assert
    with pytest.raises(ValueError, match="up.*down.*left.*right"):
        is_legal_move(board, bogus)


def test_t9_slide_error_parity():
    # Arrange
    board = Board(grid=_live_grid())
    # Act / Assert
    with pytest.raises(ValueError):
        board.slide("diagonal")


def test_t10_no_pygame_no_banned_rng():
    # Arrange
    path = pathlib.Path("src/game/rules.py")
    # Act
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        pytest.skip("rules.py absent — scan pending (red phase)")
        return
    # Assert
    assert "pygame" not in text
    assert "SystemRandom" not in text
    assert "random.seed" not in text and "random.random" not in text
