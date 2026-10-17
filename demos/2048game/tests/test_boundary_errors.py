"""Boundary suite against shipped Board/Rules/Score/History units. Headless, stdlib+pytest only."""

import random

import pytest
from src.game import rules
from src.game.board import Board
from src.game.history import History
from src.game.score import HighScoreError, Score, load_high_score, save_high_score


def _dead_grid():
    """Build a full 4x4 checkerboard grid with zero merges."""
    return [[2 if (r + c) % 2 == 0 else 4 for c in range(4)] for r in range(4)]


def test_slide_bad_direction_raises():
    # Arrange
    board = Board(grid=[[0] * 4 for _ in range(4)], rng=random.Random(12345))
    # Act + Assert
    with pytest.raises(ValueError):
        board.slide("diagonal")
    # Assert: no mutation
    assert len(board.empty_cells()) == 16


def test_is_legal_move_bad_direction_raises():
    # Arrange
    board = Board(grid=[[0] * 4 for _ in range(4)], rng=random.Random(12345))
    before = [list(r) for r in board._grid]
    # Act + Assert
    with pytest.raises(ValueError):
        rules.is_legal_move(board, "sideways")
    # Assert: caller board bit-identical
    assert [list(r) for r in board._grid] == before


def test_spawn_on_full_raises():
    # Arrange
    board = Board(grid=_dead_grid(), rng=random.Random(12345))
    cells = board.empty_cells()
    # Act + Assert
    assert cells == []
    with pytest.raises(ValueError):
        board.spawn_tile()


def test_illegal_moves_are_state_identical_noops():
    # Arrange
    grid = _dead_grid()
    board = Board(grid=[list(r) for r in grid], rng=random.Random(12345))
    # Act
    flags = [rules.is_legal_move(board, d) for d in ("up", "down", "left", "right")]
    legal = rules.legal_directions(board)
    over = rules.is_game_over(board)
    # Assert
    assert flags == [False, False, False, False]
    assert legal == []
    assert over is True
    # Act
    resolved, delta, changed = board.slide("left")
    # Assert: bit-identical no-op
    assert changed is False
    assert delta == 0
    assert resolved == grid
    # Arrange: companion full-pair probe
    pair = _dead_grid()
    pair[0][0] = 2
    pair[0][1] = 2
    pair_board = Board(grid=pair, rng=random.Random(12345))
    # Act + Assert
    assert rules.is_game_over(pair_board) is False
    assert len(rules.legal_directions(pair_board)) >= 1


def test_empty_board_queries_do_not_raise():
    # Arrange
    board = Board(grid=[[0] * 4 for _ in range(4)], rng=random.Random(12345))
    # Act
    empty_flag = board.is_empty()
    cells = board.empty_cells()
    merges = board.possible_merges()
    over = rules.is_game_over(board)
    _resolved, delta, changed = board.slide("left")
    # Assert
    assert empty_flag is True
    assert len(cells) == 16
    assert merges == 0
    assert over is False
    assert changed is False
    assert delta == 0


def test_score_negative_delta_raises():
    # Arrange
    score = Score(value=0)
    # Act + Assert
    with pytest.raises(ValueError):
        score.add(-4)
    # Assert: value unchanged, boundary either side green
    assert score.value == 0
    score.add(0)
    assert score.value == 0
    score.add(8)
    assert score.value == 8


def test_history_empty_undo_noop():
    # Arrange
    history = History()
    # Act
    result = history.undo()
    # Assert
    assert result is None
    assert history.depth() == 0


def test_history_depth_counts_exactly():
    # Arrange
    history = History()
    board = Board(grid=[[0] * 4 for _ in range(4)], rng=random.Random(12345))
    # Act
    history.push(board, 0)
    history.push(board, 4)
    # Assert
    assert history.depth() == 2
    # Act
    pair = history.undo()
    # Assert: isolated pair, depth decremented
    assert pair is not None
    assert history.depth() == 1
    pair[0][0][0] = 9999
    second = history.undo()
    assert second is not None
    assert second[0][0][0] != 9999
    assert history.depth() == 0


@pytest.mark.parametrize(
    "form,content",
    [("empty", ""), ("garbage", "not-a-number"), ("float", "12.5"), ("negative", "-7")],
)
def test_load_high_score_corrupt_raises(tmp_path, form, content):
    # Arrange
    path = tmp_path / f"hs_{form}.txt"
    path.write_text(content, encoding="utf-8")
    assert path.exists()
    # Act + Assert
    with pytest.raises(HighScoreError) as excinfo:
        load_high_score(path)
    # Assert
    assert "corrupt high-score file" in str(excinfo.value)


def test_load_high_score_missing_degrades_to_zero(tmp_path, capsys):
    # Arrange
    path = tmp_path / "never_written.txt"
    assert not path.exists()
    # Act
    value = load_high_score(path)
    err = capsys.readouterr().err
    # Assert
    assert value == 0
    assert err == ""


def test_save_then_load_round_trip(tmp_path):
    # Arrange
    path = tmp_path / "hs.txt"
    # Act
    save_high_score(path, 1234)
    value = load_high_score(path)
    # Assert
    assert value == 1234


def test_max_tile_merge():
    # Arrange: max-tile pair row with seeded stream.
    grid = [[0] * 4 for _ in range(4)]
    grid[0] = [131072, 131072, 0, 0]
    board = Board(grid=grid, rng=random.Random(12345))
    # Act: slide left.
    resolved, delta, changed = board.slide("left")
    # Assert: exact max-tile row, exact delta, changed True.
    assert resolved[0] == [262144, 0, 0, 0]
    assert delta == 262144
    assert changed is True


@pytest.mark.parametrize(
    "input_row,expected_row,expected_delta",
    [
        ([2, 2, 2, 2], [4, 4, 0, 0], 8),
        ([4, 4, 4, 4], [8, 8, 0, 0], 16),
        ([2, 2, 2, 0], [4, 2, 0, 0], 4),
    ],
)
def test_single_merge_chain_boundaries(input_row, expected_row, expected_delta):
    # Arrange: chain row with seeded stream (no double-merge allowed).
    grid = [[0] * 4 for _ in range(4)]
    grid[0] = list(input_row)
    board = Board(grid=grid, rng=random.Random(12345))
    # Act: slide left.
    resolved, delta, changed = board.slide("left")
    # Assert: exact row, exact delta, changed True, never double-merged.
    assert resolved[0] == expected_row
    assert delta == expected_delta
    assert changed is True
    assert resolved[0] != [8, 0, 0, 0]
    assert resolved[0] != [16, 0, 0, 0]


def test_save_overwrites_corrupt_file(tmp_path):
    # Arrange
    path = tmp_path / "hs.txt"
    path.write_text("garbage!!", encoding="utf-8")
    # Act
    save_high_score(path, 1234)
    value = load_high_score(path)
    # Assert
    assert value == 1234
