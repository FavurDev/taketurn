"""Legality and game-over suites for Rules. Headless, stdlib+pytest only."""

import ast
import copy
import random
from pathlib import Path

import pytest
from src.game import rules
from src.game.board import SIZE, Board
from src.game.rules import is_game_over, is_legal_move, legal_directions


def _canonical_grid():
    grid = [[0] * SIZE for _ in range(SIZE)]
    grid[0] = [2, 2, 4, 0]
    return grid


def _dead_grid():
    return [[2 if (r + c) % 2 == 0 else 4 for c in range(SIZE)] for r in range(SIZE)]


def test_legality_round_trip_legal():
    # Arrange: board where slide changes the grid.
    board = Board(grid=_canonical_grid(), rng=random.Random(12345))
    snapshot = copy.deepcopy(board._grid)
    # Act: legality probe then real slide.
    legal = is_legal_move(board, "left")
    # Assert: legal True and slide changes the grid.
    assert legal is True
    resolved, _, changed = board.slide("left")
    assert changed is True
    assert resolved != snapshot


def test_legality_round_trip_illegal():
    # Arrange: dead board where slide changes nothing.
    board = Board(grid=_dead_grid(), rng=random.Random(12345))
    snapshot = copy.deepcopy(board._grid)
    empties_before = len(board.empty_cells())
    # Act: legality probe.
    legal = is_legal_move(board, "left")
    # Assert: False, bit-identical grid, no spawn performed.
    assert legal is False
    assert board._grid == snapshot
    assert len(board.empty_cells()) == empties_before


def test_game_over_false_with_empty():
    # Arrange: board with an empty cell.
    board = Board(grid=[[0] * SIZE for _ in range(SIZE)], rng=random.Random(12345))
    # Act: game-over query.
    flag = is_game_over(board)
    # Assert: False.
    assert flag is False


def test_game_over_false_with_pair_on_full():
    # Arrange: full board with one equal adjacent pair.
    grid = _dead_grid()
    grid[0][0] = 2
    grid[0][1] = 2
    board = Board(grid=grid, rng=random.Random(12345))
    # Act: game-over query.
    flag = is_game_over(board)
    # Assert: False.
    assert flag is False


def test_game_over_true_full_zero_merges():
    # Arrange: full board with zero merges.
    board = Board(grid=_dead_grid(), rng=random.Random(12345))
    assert board.possible_merges() == 0
    # Act: game-over query.
    flag = is_game_over(board)
    # Assert: True.
    assert flag is True


def test_legal_directions_dead_empty():
    # Arrange: dead board.
    board = Board(grid=_dead_grid(), rng=random.Random(12345))
    # Act: enumerate legal directions.
    directions = legal_directions(board)
    # Assert: empty list and False in every direction.
    assert directions == []
    for direction in ("up", "down", "left", "right"):
        assert is_legal_move(board, direction) is False


class _MutatingProbeBoard(Board):
    """Test double whose slide mutates the caller grid before delegating.

    Args:
        grid: Board grid rows.
        rng: Seeded random generator.
    """

    victim = None

    def __init__(self, grid, rng=None):
        super().__init__(grid=grid, rng=rng if rng is not None else random.Random(12345))

    def slide(self, direction):
        if _MutatingProbeBoard.victim is not None:
            _MutatingProbeBoard.victim._grid[0][0] = 9999
        self._grid[0][0] = 9999
        return super().slide(direction)


def _section_1_6_body():
    # Arrange helper: isolate discovery.md section 1.6 body.
    root = Path(__file__).resolve().parents[1]
    text = (root / "taketurn-demo" / "docs" / "discovery.md").read_text(encoding="utf-8")
    start = text.index("### 1.6")
    rest = text[start:]
    idx = rest.find("\n## ", 1)
    return rest if idx == -1 else rest[:idx]


def test_discovery_section_1_6_states_4x4_constants():
    # Arrange: read section 1.6 body.
    body = _section_1_6_body()
    # Act: check expected tokens.
    # Assert: 4x4 constants present.
    assert "GRID_ORIGIN_X=87" in body
    assert "GRID_COLS=4" in body
    assert "GRID_ROWS=4" in body
    assert "525" in body
    assert "(72, 105, 555, 555)" in body
    assert "(0, 0, 700, 120)" in body


def test_discovery_section_1_6_has_no_stale_5x5_tokens():
    # Arrange: read section 1.6 body.
    body = _section_1_6_body()
    # Act: scan for forbidden tokens.
    # Assert: no stale tokens remain.
    assert "GRID_ORIGIN_X=20" not in body
    assert "GRID_COLS=5" not in body
    assert "GRID_ROWS=5" not in body
    assert "660" not in body
    assert "690" not in body
    assert "5x5" not in body


def test_rules_module_contains_no_assert_statement():
    # Arrange: read rules.py source.
    root = Path(__file__).resolve().parents[1]
    source = (root / "src" / "game" / "rules.py").read_text(encoding="utf-8")
    # Act: parse and collect Assert nodes.
    tree = ast.parse(source)
    asserts = [n for n in ast.walk(tree) if isinstance(n, ast.Assert)]
    # Assert: no assert statements.
    assert asserts == []


def test_is_legal_move_raises_runtime_error_on_purity_violation(monkeypatch):
    # Arrange: canonical board with mutating probe double.
    board = Board(grid=_canonical_grid(), rng=random.Random(12345))
    _MutatingProbeBoard.victim = board
    monkeypatch.setattr(rules, "Board", _MutatingProbeBoard)
    # Act: call legality probe expecting RuntimeError.
    with pytest.raises(RuntimeError, match="purity violation: caller board mutated"):
        # Assert: RuntimeError raised with clear message.
        rules.is_legal_move(board, "left")
    _MutatingProbeBoard.victim = None


def test_is_legal_move_returns_true_and_preserves_caller_board():
    # Arrange: canonical board with snapshot.
    board = Board(grid=_canonical_grid(), rng=random.Random(12345))
    before = copy.deepcopy(board._grid)
    # Act: legality probe.
    result = rules.is_legal_move(board, "left")
    # Assert: True and caller board unchanged.
    assert result is True
    assert board._grid == before


def test_is_legal_move_returns_false_and_preserves_caller_board():
    # Arrange: dead board with snapshot.
    board = Board(grid=_dead_grid(), rng=random.Random(12345))
    before = copy.deepcopy(board._grid)
    # Act: legality probe.
    result = rules.is_legal_move(board, "left")
    # Assert: False and caller board unchanged.
    assert result is False
    assert board._grid == before
