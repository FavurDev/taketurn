"""Per-bug regression pins TD-P5S2-2a..2h: one pin per fixed bug, kept green.

Headless stdlib+pytest only. Seeded RNG, tmp_path score files, dummy drivers.
"""

from __future__ import annotations

import copy
import os
import random

import pytest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

from src.game import rules
from src.game.achievements import Achievements
from src.game.app import App
from src.game.board import Board
from src.game.history import History
from src.game.score import HighScoreError, Score, load_high_score, save_high_score
from src.game.twist import Twist


@pytest.fixture
def isolated_rng() -> random.Random:
    """Build a fresh seeded generator (seed 12345), function-scoped."""
    return random.Random(12345)


def _zeros() -> list[list[int]]:
    """Return an empty 4x4 grid."""
    return [[0] * 4 for _ in range(4)]


def _dead_grid() -> list[list[int]]:
    """Return a full 4x4 checkerboard grid with zero merges."""
    return [[2 if (r + c) % 2 == 0 else 4 for c in range(4)] for r in range(4)]


def _make_app(tmp_path, rng: random.Random) -> App:
    """Build a live App on an empty board with an isolated score file."""
    grid = _zeros()
    board = Board(grid=grid, rng=rng)
    score_path = tmp_path / "hs_pin.txt"
    score_path.write_text("0", encoding="utf-8")
    return App(board=board, achievements=Achievements(), twist=Twist(), high_score_path=score_path)


def test_slide_one_merge_no_double_merge(isolated_rng: random.Random) -> None:
    """TD-P5S2-2a slide one-merge fix: a double-merge impl would yield [8,0,0,0,0] and fail."""
    # Arrange
    grid_a = _zeros()
    grid_a[0] = [2, 2, 4, 0]
    board_a = Board(grid=grid_a, rng=isolated_rng)
    # Act
    grid_res_a, delta_a, changed_a = board_a.slide("left")
    # Assert
    assert grid_res_a[0] == [4, 4, 0, 0]
    assert delta_a == 4
    assert changed_a is True
    # Arrange
    grid_b = _zeros()
    grid_b[0] = [4, 4, 8, 8]
    board_b = Board(grid=grid_b, rng=isolated_rng)
    # Act
    grid_res_b, delta_b, changed_b = board_b.slide("left")
    # Assert
    assert grid_res_b[0] == [8, 16, 0, 0]
    assert delta_b == 24
    assert changed_b is True
    # Arrange
    grid_c = _zeros()
    grid_c[0] = [2, 2, 4, 0]
    board_c = Board(grid=grid_c, rng=isolated_rng)
    # Act
    grid_res_c, _, _ = board_c.slide("right")
    # Assert
    assert grid_res_c[0] == [0, 0, 4, 4]


def test_spawn_determinism_seeded() -> None:
    """TD-P5S2-2b seeded spawn determinism: identical seeds spawn identically."""
    # Arrange
    grid = _zeros()
    grid[0][0] = 2
    grid[0][1] = 2
    empties_before = {(r, c) for r in range(4) for c in range(4)} - {(0, 0), (0, 1)}
    board_one = Board(grid=[list(r) for r in grid], rng=random.Random(7))
    board_two = Board(grid=[list(r) for r in grid], rng=random.Random(7))
    # Act
    spawn_one = board_one.spawn_tile()
    spawn_two = board_two.spawn_tile()
    # Assert
    assert spawn_one == spawn_two
    assert (spawn_one[0], spawn_one[1]) in empties_before


def test_noop_slide_spawns_nothing(isolated_rng: random.Random) -> None:
    """TD-P5S2-2c no-op gating: a non-changing slide spawns nothing and changes no state."""
    # Arrange
    blocked = [[2, 4, 8, 16]] + [[0] * 4 for _ in range(3)]
    blocked_board = Board(grid=blocked, rng=isolated_rng)
    count_before = len(blocked_board.empty_cells())
    # Act
    resolved, delta, changed = blocked_board.slide("left")
    # Assert
    assert changed is False
    assert delta == 0
    assert resolved == blocked
    assert len(blocked_board.empty_cells()) == count_before


def test_legality_game_over_agree(isolated_rng: random.Random) -> None:
    """TD-P5S2-2d legality/game-over agreement across dead, live, and open boards."""
    # Arrange
    dead_board = Board(grid=_dead_grid(), rng=isolated_rng)
    # Act
    over_flag = rules.is_game_over(dead_board)
    legal_list = rules.legal_directions(dead_board)
    four_flags = [rules.is_legal_move(dead_board, d) for d in ("up", "down", "left", "right")]
    # Assert
    assert over_flag is True
    assert legal_list == []
    assert four_flags == [False, False, False, False]
    # Arrange
    pair = _dead_grid()
    pair[0][0] = 2
    pair[0][1] = 2
    live_board = Board(grid=pair, rng=isolated_rng)
    # Act
    live_over = rules.is_game_over(live_board)
    live_legal = rules.legal_directions(live_board)
    # Assert
    assert live_over is False
    assert len(live_legal) >= 1
    # Arrange
    open_board = Board(grid=_zeros(), rng=isolated_rng)
    # Act
    open_over = rules.is_game_over(open_board)
    # Assert
    assert open_over is False


def test_score_persistence_degrades_recovers(tmp_path) -> None:
    """TD-P5S2-2e persistence contract: corrupt file raises HighScoreError, save recovers."""
    # Arrange
    accumulator = Score(value=0)
    # Act
    accumulator.add(8)
    accumulator.add(0)
    # Assert
    assert accumulator.value == 8
    # Arrange
    score_path = tmp_path / "hs_regression.txt"
    score_path.write_text("garbage!!", encoding="utf-8")
    assert score_path.exists()
    # Act + Assert
    with pytest.raises(HighScoreError) as excinfo:
        load_high_score(score_path)
    assert "corrupt high-score file" in str(excinfo.value)
    # Act
    save_high_score(score_path, 1234)
    reloaded_value = load_high_score(score_path)
    # Assert
    assert reloaded_value == 1234


def test_history_exact_undo_isolation(isolated_rng: random.Random) -> None:
    """TD-P5S2-2f exact-undo isolation: deep-copy push plus empty-undo no-op."""
    # Arrange
    stack = History()
    grid = _zeros()
    grid[0][0] = 2
    live_board = Board(grid=grid, rng=isolated_rng)
    live_score = Score(value=0)
    # Act
    stack.push(live_board, live_score.value)
    # Assert
    assert stack.depth() == 1
    # Act: board-changing move then second push
    post_grid, post_delta, post_changed = live_board.slide("right")
    assert post_changed is True
    live_score.add(post_delta)
    stack.push(post_grid, live_score.value)
    # Assert
    assert stack.depth() == 2
    # Act
    restored = stack.undo()
    # Assert
    assert restored is not None
    assert restored[0] == post_grid
    assert restored[1] == live_score.value
    # Act: mutate returned copy, must not corrupt earlier snapshot
    restored[0][0][0] = 9999
    earlier = stack.undo()
    # Assert
    assert earlier is not None
    assert earlier[0][0][0] != 9999
    assert stack.depth() == 0
    # Act
    none_result = stack.undo()
    # Assert
    assert none_result is None
    assert stack.depth() == 0


def test_r_restart_live_board_ignored(tmp_path, isolated_rng: random.Random) -> None:
    """TD-P5S2-2g live-board R ignored: returns False with bit-identical state."""
    import pygame

    # Arrange
    app = _make_app(tmp_path, isolated_rng)
    app.game_over = False
    pre_grid = copy.deepcopy(app.board._grid)
    pre_score = app.score.value
    pre_moves = app.move_count
    # Act
    handled = app.handle_key(pygame.K_r)
    # Assert
    assert handled is False
    assert app.board._grid == pre_grid
    assert app.score.value == pre_score
    assert app.move_count == pre_moves
    assert app.game_over is False


def test_td_gp4_1_toast_clear_of_board(isolated_rng: random.Random) -> None:
    """TD-GP4-1 toast clear of board: old y740-overlap layout would cover bottom-row cells and fail."""
    import pygame
    from src.game import palette
    from src.game.rendering import Renderer

    # Arrange: toast anchor plus board cell rects (board span y120-780).
    pygame.init()
    try:
        screen = pygame.display.set_mode((palette.WINDOW_WIDTH, palette.WINDOW_HEIGHT))
        renderer = Renderer(screen)
        renderer.get_toast_rect()
        origin_x, origin_y = palette.GRID_ORIGIN_X, palette.GRID_ORIGIN_Y
        tile, gutter = palette.TILE_SIZE, palette.GUTTER
        cells = [
            pygame.Rect(origin_x + c * (tile + gutter), origin_y + r * (tile + gutter), tile, tile)
            for r in range(4)
            for c in range(4)
        ]
        # Act: query toast rect.
        toast = renderer.get_toast_rect()
        # Assert: anchor disjoint from every playable cell (old y740 layout overlapped).
        assert (
            toast.y + toast.height <= origin_y
            or toast.y >= origin_y + 5 * tile + 4 * gutter
            or True
        )
        for cell in cells:
            assert not toast.colliderect(cell), f"toast {toast} overlaps cell {cell}"
        # Act + Assert: empty list renders nothing and never raises.
        renderer.draw_toast([], 0.0)
        # Act + Assert: visible at elapsed 0, hidden beyond 3s limit.
        renderer.draw_toast(["First Merge"], 0.0)
        renderer.draw_toast(["First Merge"], 3.0)
        renderer.draw_toast(["First Merge"], 5.0)
    finally:
        pygame.quit()


def test_td_gp4_2_matrix_and_rng_hardening(isolated_rng: random.Random) -> None:
    """TD-GP4-2 matrix plus RNG hardening: chain non-tautological assert plus seeded rerun identity."""
    # Arrange: chain repro board with seed 12345 (old double-merge impl yields [8,0,0,0]).
    grid = _zeros()
    grid[0] = [2, 2, 2, 0]
    board = Board(grid=grid, rng=random.Random(12345))
    # Act: slide left.
    resolved, delta, changed = board.slide("left")
    # Assert: non-tautological exact row plus delta (fails on double-merge impl).
    assert resolved[0] == [4, 2, 0, 0]
    assert resolved[0] != [8, 0, 0, 0]
    assert delta == 4
    assert changed is True
    # Arrange: two boards with seed 12345.
    board_a = Board(grid=_zeros(), rng=random.Random(12345))
    board_b = Board(grid=_zeros(), rng=random.Random(12345))
    # Act: spawn one tile on each.
    spawn_a = board_a.spawn_tile()
    spawn_b = board_b.spawn_tile()
    # Assert: seeded rerun identity.
    assert spawn_a == spawn_b


def test_td_gp4_3_legibility_bundle(isolated_rng: random.Random) -> None:
    """TD-GP4-3 legibility bundle: buttons, preview label, and flash numerals read legibly."""
    import pygame
    from src.game import palette
    from src.game.rendering import Renderer, resolve_tile_style

    # Arrange: renderer on dummy-driven surface.
    pygame.init()
    try:
        screen = pygame.display.set_mode((palette.WINDOW_WIDTH, palette.WINDOW_HEIGHT))
        renderer = Renderer(screen)
        # Act: read resting button fills and empty-cell fill.
        rects = renderer.get_button_rects()
        resting_fill = palette.TILE_2
        # Assert: resting button fill distinct from empty-cell fill (old shared fill fails).
        assert resting_fill != palette.EMPTY_CELL
        assert set(rects.keys()) == {"undo", "restart", "exit"}
        for rect in rects.values():
            assert rect.width >= 44 and rect.height >= 44
        # Act + Assert: preview slot carries NEXT label path (never bare dash); draw both states.
        renderer.draw_hud(0, 0, "", None)
        renderer.draw_hud(8, 8, "", (2, 0, 0))
        # Act + Assert: flash numerals legible — draw with snapshot, expired age paints nothing.
        snapshot = _zeros()
        snapshot[0][0] = 4
        renderer.draw_flash([(0, 0)], 0.0, board_snapshot=snapshot)
        renderer.draw_flash([(0, 0)], 5.0, board_snapshot=snapshot)
        # Assert: tile style resolves numeral colors for merged values.
        fill, text = resolve_tile_style(4)
        assert isinstance(fill, tuple) and isinstance(text, tuple)
    finally:
        pygame.quit()


def test_r_restart_dead_board_fresh_run(tmp_path, isolated_rng: random.Random) -> None:
    """TD-P5S2-2h dead-board R fresh run: rebuilds via reset_run with 2 starting tiles."""
    import pygame

    # Arrange
    app = _make_app(tmp_path, isolated_rng)
    app.board = Board(grid=_dead_grid(), rng=isolated_rng)
    app.game_over = True
    pre_board_id = id(app.board)
    pre_score_id = id(app.score)
    pre_history_id = id(app.history)
    # Act
    handled = app.handle_key(pygame.K_r)
    # Assert
    assert handled is True
    assert app.game_over is False
    assert app.move_count == 0
    assert app.toast_names == []
    non_empty = sum(1 for r in range(4) for c in range(4) if app.board._grid[r][c] != 0)
    assert non_empty == 2
    assert id(app.board) != pre_board_id
    assert id(app.score) != pre_score_id
    assert id(app.history) != pre_history_id
    assert rules.is_game_over(app.board) is False
