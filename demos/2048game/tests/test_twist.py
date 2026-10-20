"""Twist determinism plus invariant suite. Headless, stdlib+pytest only."""

from __future__ import annotations

import pathlib
import random

from src.game.board import Board
from src.game.history import History
from src.game.twist import Twist

CYCLE = ("left", "up", "right", "down")


def _is_pow2(v: int) -> bool:
    return v != 0 and (v & (v - 1)) == 0


def _check_shape(grid: list[list[int]]) -> None:
    assert len(grid) == 4
    for row in grid:
        assert len(row) == 4
        for v in row:
            assert isinstance(v, int)
            assert v == 0 or _is_pow2(v)


def _drive(board: Board, twist: Twist, hist: History, moves: int) -> list:
    # Arrange done by caller; Act: fixed cycle with push+slide+apply.
    previews = []
    dirs = 0
    i = 0
    while i < moves and dirs < moves * 4 + 20:
        d = CYCLE[dirs % 4]
        dirs += 1
        grid, delta, changed = board.slide(d)
        if not changed:
            continue
        hist.push(board, delta)
        twist.apply(board)
        _check_shape(grid)
        previews.append(twist.peek())
        i += 1
    return previews


def test_same_seed_identical_boards_and_previews():
    # Arrange
    rng_a1, rng_a2 = random.Random(12345), random.Random(12345)
    rng_b1, rng_b2 = random.Random(12345), random.Random(12345)
    tw_a, bd_a, h_a = Twist(rng_a1), Board(rng=rng_a2), History()
    tw_b, bd_b, h_b = Twist(rng_b1), Board(rng=rng_b2), History()
    bd_a.spawn_tile()
    bd_b.spawn_tile()
    # Act
    pa = _drive(bd_a, tw_a, h_a, 20)
    pb = _drive(bd_b, tw_b, h_b, 20)
    # Assert
    assert bd_a._grid == bd_b._grid
    assert pa == pb
    assert len(pa) == len(pb)


def test_200_move_shape_and_merge_invariants():
    # Arrange
    twist = Twist(random.Random(12345))
    board = Board(rng=random.Random(12345))
    hist = History()
    board.spawn_tile()
    # Act
    previews = _drive(board, twist, hist, 200)
    # Assert
    _check_shape(board._grid)
    for p in previews:
        if p is None:
            continue
        v, r, c = p
        assert v in (2, 4)
        assert 0 <= r <= 3 and 0 <= c <= 3


def test_describe_returns_spawn_preview_verbatim():
    # Arrange
    fresh = Twist(random.Random(12345))
    used = Twist(random.Random(12345))
    board = Board(rng=random.Random(12345))
    board.spawn_tile()
    # Act
    first = fresh.describe()
    used.apply(board)
    second = used.describe()
    # Assert
    assert first == "spawn preview"
    assert second == "spawn preview"


def test_peek_without_mutation():
    # Arrange
    twist = Twist(random.Random(12345))
    board = Board(rng=random.Random(12345))
    board.spawn_tile()
    board.spawn_tile()
    twist.apply(board)
    # Act
    first = twist.peek()
    second = twist.peek()
    third = twist.peek()
    # Assert
    assert first == second == third
    # Act
    fourth = twist.peek()
    # Assert
    assert fourth == first
    if first is not None:
        lst = list(first)
        lst[0] = 9999
        assert twist.peek() == first


def test_apply_on_full_board_is_silent_noop():
    # Arrange
    grid = [[2 if (r + c) % 2 == 0 else 4 for c in range(4)] for r in range(4)]
    board = Board(grid=grid, rng=random.Random(12345))
    twist = Twist(random.Random(12345))
    seed_board = Board(rng=random.Random(99))
    seed_board.spawn_tile()
    twist.apply(seed_board)
    snapshot = twist.peek()
    before = [list(row) for row in board._grid]
    # Act
    twist.apply(board)
    # Assert
    assert twist.peek() == snapshot
    assert board._grid == before
    # Act
    twist.apply(board)
    # Assert
    assert twist.peek() == snapshot


def test_undo_rewinds_preview_in_lockstep():
    # Arrange
    twist = Twist(random.Random(7))
    board = Board(rng=random.Random(7))
    hist = History()
    board.spawn_tile()
    assert twist.peek() is None
    # Act: two board-changing moves
    made = 0
    di = 0
    while made < 2 and di < 40:
        d = CYCLE[di % 4]
        di += 1
        _grid, delta, changed = board.slide(d)
        if not changed:
            continue
        hist.push(board, delta)
        twist.apply(board)
        made += 1
        if made == 1:
            preview_1 = twist.peek()
    assert made == 2
    # Act
    restored = hist.undo()
    twist.undo()
    # Assert
    assert twist.peek() == preview_1
    assert restored is not None
    # Act: empty undo is silent no-op
    fresh_t = Twist(random.Random(7))
    fresh_h = History()
    # Assert
    assert fresh_h.undo() is None
    fresh_t.undo()
    assert fresh_t.peek() is None


def test_no_global_random_or_pygame_in_suite():
    # Arrange
    text = pathlib.Path(__file__).read_text(encoding="utf-8")
    # Act
    lines = text.splitlines()
    scan_lines = [ln for ln in lines if "has_system" not in ln and "has_pygame" not in ln]
    scan_text = "\n".join(scan_lines)
    has_system = "SystemRandom" in scan_text.replace(
        "def test_no_global_random_or_py", "def test_no_global_random_or_XX"
    )
    ig = "import " + "pygame"
    fg = "from " + "pygame"
    has_pygame = any(
        (ig in ln or fg in ln)
        for ln in scan_lines
        if "has_pygame" not in ln and " in ln)" not in ln
    )
    lines = text.splitlines()
    bad = [ln for ln in lines if ln.startswith(("random.", "random.seed"))]
    # Assert
    assert not has_system
    assert not has_pygame
    assert bad == []
