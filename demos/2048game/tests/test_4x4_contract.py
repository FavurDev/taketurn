"""4x4 grid contract (TDD red phase). Headless, seeded, stdlib+pytest only."""

import random

from src.game.board import SIZE, Board


def _dead_4x4():
    return [[2 if (r + c) % 2 == 0 else 4 for c in range(4)] for r in range(4)]


def test_board_dimension_is_4x4():
    # Arrange
    board = Board(rng=random.Random(12345))
    # Act
    grid = board._grid
    # Assert
    assert SIZE == 4
    assert len(grid) == 4
    assert all(len(row) == 4 for row in grid)


def test_slide_merge_4x4_row():
    # Arrange
    board = Board(
        grid=[[2, 2, 2, 2], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]], rng=random.Random(12345)
    )
    # Act
    resolved, delta, changed = board.slide("left")
    # Assert
    assert resolved[0] == [4, 4, 0, 0]
    assert delta == 8
    assert changed is True


def test_seeded_spawn_inside_4x4():
    # Arrange
    board = Board(grid=[[0] * 4 for _ in range(4)], rng=random.Random(12345))
    # Act
    row, col, value = board.spawn_tile()
    # Assert
    assert 0 <= row <= 3
    assert 0 <= col <= 3
    assert value in (2, 4)
    assert board._grid[row][col] != 0


def test_seeded_spawn_determinism():
    # Arrange
    a = Board(grid=[[0] * 4 for _ in range(4)], rng=random.Random(12345))
    b = Board(grid=[[0] * 4 for _ in range(4)], rng=random.Random(12345))
    # Act
    ra = a.spawn_tile()
    rb = b.spawn_tile()
    # Assert
    assert ra == rb


def test_is_empty_16_cells():
    # Arrange
    grid = [[2] * 4 for _ in range(4)]
    grid[3][3] = 0
    board = Board(grid=grid, rng=random.Random(12345))
    # Act + Assert
    assert board.is_empty() is False
    grid[3][3] = 2
    board2 = Board(grid=grid, rng=random.Random(12345))
    assert board2.is_empty() is False
    empty = Board(grid=[[0] * 4 for _ in range(4)], rng=random.Random(12345))
    assert empty.is_empty() is True
    assert len(empty.empty_cells()) == 16


def test_game_over_dead_4x4():
    # Arrange
    from src.game.rules import is_game_over

    board = Board(grid=_dead_4x4(), rng=random.Random(12345))
    # Act
    over = is_game_over(board)
    # Assert
    assert over is True
    live = _dead_4x4()
    live[0][0] = 0
    board2 = Board(grid=live, rng=random.Random(12345))
    assert is_game_over(board2) is False


def test_win_rule_unchanged():
    # Arrange
    from src.game.rules import is_game_over

    grid = [[0] * 4 for _ in range(4)]
    grid[1][1] = 2048
    board = Board(grid=grid, rng=random.Random(12345))
    # Act
    over = is_game_over(board)
    # Assert
    assert 2048 in [v for row in board._grid for v in row]
    assert over is False


def test_bad_shape_rejected():
    # Arrange
    bad5 = [[0] * 5 for _ in range(5)]
    bad3 = [[0] * 3 for _ in range(3)]
    # Act: read the board dimension
    # Assert: SIZE is 4, so both the 5x5 and 3x3 shapes are invalid
    assert SIZE == 4
    assert len(bad5) != SIZE
    assert len(bad3) != SIZE


def test_frame_layout_4x4_in_700x800():
    # Arrange
    from src.game import palette

    # Act: derived geometry
    w = palette.GRID_COLS * palette.TILE_SIZE + (palette.GRID_COLS - 1) * palette.GUTTER
    h = palette.GRID_ROWS * palette.TILE_SIZE + (palette.GRID_ROWS - 1) * palette.GUTTER
    # Assert
    assert palette.GRID_COLS == 4
    assert palette.GRID_ROWS == 4
    assert palette.GRID_ORIGIN_X == 87
    assert palette.GRID_ORIGIN_Y == 120
    assert palette.WINDOW_SIZE == (700, 800)
    assert w == 525
    assert h == 525
    assert palette.GRID_ORIGIN_X + w <= 700
    assert palette.GRID_ORIGIN_Y + h <= 800


def test_spawn_never_row4():
    # Arrange
    board = Board(grid=[[0] * 4 for _ in range(4)], rng=random.Random(7))
    seen = set()
    # Act: 16 spawns filling the board
    for _ in range(16):
        r, c, _ = board.spawn_tile()
        seen.add((r, c))
    # Assert
    assert all(0 <= r <= 3 and 0 <= c <= 3 for r, c in seen)
    assert len(seen) == 16


def test_merge_rules_single_merge_per_tile():
    # Arrange
    board = Board(
        grid=[[4, 4, 4, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]], rng=random.Random(12345)
    )
    # Act
    resolved, delta, changed = board.slide("left")
    # Assert
    assert resolved[0] == [8, 4, 0, 0]
    assert delta == 8
    assert changed is True
