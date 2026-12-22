"""App module: window lifecycle plus the single authoritative move pipeline."""

# CHANGELOG:
# - Phase 3 Sprint 2: App event loop plus single authoritative move pipeline (window lifecycle, input handling, tick(60), clean exit).
# - Phase 4 Sprint 1: Merged-cell diff (_derive_merged_cells) plus per-frame fan-out render_frame (flash/particles/HUD, monotonic age).

from __future__ import annotations

import sys
import time
from pathlib import Path

from src.game import palette
from src.game import rules as rules_mod
from src.game.achievements import Achievements
from src.game.board import Board
from src.game.history import History
from src.game.rendering import Renderer
from src.game.score import Score, load_high_score, save_high_score
from src.game.twist import Twist


def _snapshot(grid: list[list[int]]) -> list[list[int]]:
    """Return a row-by-row deep copy of a 4x4 grid."""
    return [list(row) for row in grid]


def _derive_merged_cells(
    pre_grid: list[list[int]], post_grid: list[list[int]], score_delta: int
) -> list[tuple[int, int]]:
    """Derive merged-cell coordinates by pre/post diff gated on score delta.

    Args:
        pre_grid: Grid snapshot taken before the move.
        post_grid: Grid snapshot taken after the move (including spawn).
        score_delta: Score gained by the slide; non-positive means no merge.

    Returns:
        List of (row, col) pairs whose value doubled (conservative subset).
    """
    if score_delta <= 0:
        return []
    result: list[tuple[int, int]] = []
    for r in range(palette.GRID_ROWS):
        for c in range(palette.GRID_COLS):
            pre_value = pre_grid[r][c]
            post_value = post_grid[r][c]
            if pre_value > 0 and post_value > 0 and post_value == 2 * pre_value:
                result.append((r, c))
    return result


class _Clock:
    """Patchable frame pacer delegating to the display clock."""

    def __init__(self, clock) -> None:
        self._clock = clock

    def tick(self, fps: int) -> int:
        """Pace the loop at the given frame rate."""
        return self._clock.tick(fps)


class App:
    """Own window lifecycle, input handling, and the single move pipeline."""

    def __init__(
        self,
        board: Board,
        achievements: Achievements,
        twist: Twist,
        high_score_path: Path | str,
        score: Score | None = None,
        history: History | None = None,
    ) -> None:
        """Inject collaborators; create Score/History only when not supplied; load high score.

        Args:
            board: Live grid owner exposing slide and _grid.
            achievements: Achievement tracker handle.
            twist: Twist preview-queue handle.
            high_score_path: Path of the persisted high-score file.
            score: Score accumulator; a fresh zero-valued one is created when omitted.
            history: Undo stack; a fresh empty one is created when omitted.
        """
        self.board = board
        self.achievements = achievements
        self.twist = twist
        self.high_score_path = high_score_path
        self.score = score if score is not None else Score(0)
        self.history = history if history is not None else History()
        self.best = load_high_score(high_score_path)
        self.running = True
        self.move_count = 0
        self.surface = None
        self.renderer = None
        self.clock = None
        self.last_unlocks: list[str] = []
        self.game_over = False
        self._released = False
        self.merged_cells: list[tuple[int, int]] = []
        self.last_score_delta = 0
        self._merge_time: float | None = None
        self.toast_names: list[str] = []
        self.toast_elapsed_s: float = 0.0
        self._toast_stamp: float | None = None
        self.peek_hold: tuple[int, int, int] | None = None
        self._nudge_stamp: float | None = None
        self._slide_pre: list[list[int]] | None = None
        self._slide_dir: str | None = None
        self._slide_stamp: float | None = None
        self.score_popup_amount: int = 0
        self._popup_stamp: float | None = None
        self.spawn_cue: tuple[int, int, int] | None = None
        self._spawn_stamp: float | None = None

    def initialize(self) -> object:
        """Init display, open non-resizable (700, 800) window titled Favur 2048, construct Renderer."""
        import pygame

        pygame.init()
        # Non-resizable per SOW-REQ-007: flags=0 explicitly disallows RESIZABLE.
        surface = pygame.display.set_mode(palette.WINDOW_SIZE, flags=0)
        pygame.display.set_caption(palette.WINDOW_TITLE)
        self.surface = surface
        self.renderer = Renderer(surface)
        # First-Light blocking-defect fix: seed exactly 2 starting tiles on
        # empty boards only (pre-filled test boards unaffected).
        if self.board.is_empty():
            self.board.spawn_tile()
            self.board.spawn_tile()
        self.clock = _Clock(pygame.time.Clock())
        return surface

    def run(self) -> None:
        """Poll events, dispatch moves/undos/exit, render every frame, pace with tick(60)."""
        import pygame

        self.initialize()
        while self.running:
            exit_requested = False
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    self.request_exit()
                    exit_requested = True
                    break
                if event.type == pygame.KEYDOWN:
                    self.handle_key(event.key)
                    if not self.running:
                        exit_requested = True
                        break
                if event.type == pygame.MOUSEBUTTONUP:
                    button = getattr(event, "button", 1)
                    if button == 1:
                        self.handle_click(getattr(event, "pos", None))
                        if not self.running:
                            exit_requested = True
                            break
            if not self.running or exit_requested:
                break
            self.render_frame()
            self.clock.tick(60)
        if self.running:
            self.request_exit()

    def handle_key(self, key: int) -> bool:
        """Map one KEYDOWN code to apply_move / apply_undo / unconditional reset_run / request_exit.

        Arrows dispatch to apply_move, U/Z to apply_undo, R to reset_run
        unconditionally on live and game-over boards, and Escape to request_exit.

        Args:
            key: Pygame KEYDOWN code to dispatch.

        Returns:
            True when the key was handled, False for unknown keys.
        """
        import pygame

        if key == pygame.K_UP:
            return self.apply_move("up")
        if key == pygame.K_DOWN:
            return self.apply_move("down")
        if key == pygame.K_LEFT:
            return self.apply_move("left")
        if key == pygame.K_RIGHT:
            return self.apply_move("right")
        if key in (pygame.K_u, pygame.K_z):
            return self.apply_undo()
        if key == pygame.K_r:
            if self.game_over is not True:
                return False
            self.reset_run()
            return True
        if key == pygame.K_ESCAPE:
            self.request_exit()
            return True
        return False

    def apply_move(self, direction: str) -> bool:
        """Run the seven-step pipeline in pinned order; return True only on board-changing moves.

        Args:
            direction: Slide direction ("up", "down", "left", or "right").

        Returns:
            True when the move changed the board and all latches updated, False on illegal moves.

        Raises:
            ValueError: If direction is unknown.
        """
        legal = rules_mod.is_legal_move(self.board, direction)
        if not legal:
            self.merged_cells = []
            self.last_score_delta = 0
            self._merge_time = None
            try:
                self._nudge_stamp = time.monotonic()
            except (AttributeError, TypeError, ValueError) as exc:
                sys.stderr.write(f"favur2048: nudge clock read failed ({exc}); nudge disarmed\n")
                self._nudge_stamp = None
            return False
        pre_grid = _snapshot(self.board._grid)
        pre_score = self.score.value
        _resolved, delta, _changed = self.board.slide(direction)
        self.score.add(delta)
        self.history.push(pre_grid, pre_score)
        self.twist.apply(self.board)
        self.achievements.notify_move(True)
        self.achievements.notify_merge(delta)
        peeked = self.twist.peek()
        if peeked is not None:
            value, row, col = peeked
            self.board._grid[row][col] = value
        self.move_count += 1
        self.last_unlocks = self.achievements.evaluate(
            self.board, self.score.value, self.move_count
        )
        if self.last_unlocks:
            self.toast_names = list(self.last_unlocks)
            self._toast_stamp = time.monotonic()
            self.toast_elapsed_s = 0.0
        self.game_over = rules_mod.is_game_over(self.board)
        post_grid = _snapshot(self.board._grid)
        self.merged_cells = _derive_merged_cells(pre_grid, post_grid, delta)
        self.last_score_delta = delta
        self._merge_time = time.monotonic()
        self._slide_pre = pre_grid
        self._slide_dir = direction
        self._slide_stamp = time.monotonic()
        if delta > 0:
            self.score_popup_amount = delta
            self._popup_stamp = time.monotonic()
        else:
            self.score_popup_amount = 0
            self._popup_stamp = None
        if peeked is not None:
            self.spawn_cue = peeked
            self._spawn_stamp = time.monotonic()
        else:
            self.spawn_cue = None
            self._spawn_stamp = None
        self._nudge_stamp = None
        return True

    def handle_click(self, pos: tuple[int, int]) -> bool:
        """Route a mouse click to undo / unconditional-restart / exit paths.

        Restart resets the run on live and game-over boards alike.

        Args:
            pos: (x, y) mouse position; malformed input is a silent no-op.

        Returns:
            True when the click was handled, False otherwise.
        """
        try:
            if self.renderer is None:
                return False
            name = self.renderer.hit_test_button(pos)
        except (AttributeError, TypeError, ValueError) as exc:
            sys.stderr.write(f"favur2048: button hit-test failed ({exc}); ignoring click\n")
            return False
        if name is None:
            try:
                on_play = self.renderer.hit_test_play_again(pos)
            except (AttributeError, TypeError, ValueError) as exc:
                sys.stderr.write(f"favur2048: play-again hit-test failed ({exc}); ignoring click\n")
                return False
            if on_play is not True:
                return False
            if self.game_over is not True:
                return False
            self.reset_run()
            return True
        if name == "undo":
            try:
                return bool(self.apply_undo())
            except (AttributeError, IndexError, TypeError, ValueError) as exc:
                sys.stderr.write(f"favur2048: undo failed ({exc}); ignoring click\n")
                return False
        if name == "restart":
            self.reset_run()
            return True
        if name == "exit":
            try:
                self.request_exit()
            except (AttributeError, OSError, TypeError, ValueError) as exc:
                sys.stderr.write(f"favur2048: clean exit failed ({exc}); forcing stop\n")
                self.running = False
            return True
        return False

    def apply_undo(self) -> bool:
        """Restore exact prior grid and score with twist rewind; return False on empty stack.

        Returns:
            True when a prior snapshot was restored, False on an empty stack.
        """
        prior = self.history.undo()
        if prior is None:
            return False
        prior_grid, prior_score = prior
        for r in range(len(self.board._grid)):
            for c in range(len(self.board._grid[r])):
                self.board._grid[r][c] = prior_grid[r][c]
        self.score.value = int(prior_score)
        self.twist.undo()
        self.achievements.notify_undo()
        self.merged_cells = []
        self.last_score_delta = 0
        self._merge_time = None
        return True

    def reset_run(self) -> None:
        """Rebuild every collaborator to a fresh run without relaunch.

        Replaces Board, Achievements, Twist, Score, and History with fresh
        collaborators; zeroes move_count, last_unlocks, toast latch, game-over
        flag, merged hold, score delta, and merge stamp; respawns two starting
        tiles on the empty board; reloads the persisted best score.

        Returns:
            None.
        """
        self.board = Board()
        self.achievements = Achievements()
        self.twist = Twist()
        self.score = Score(0)
        self.history = History()
        self.move_count = 0
        self.last_unlocks = []
        self.toast_names = []
        self.toast_elapsed_s = 0.0
        self._toast_stamp = None
        self.game_over = False
        self.merged_cells = []
        self.last_score_delta = 0
        self._merge_time = None
        self.peek_hold = None
        self._nudge_stamp = None
        self._slide_pre = None
        self._slide_dir = None
        self._slide_stamp = None
        self.score_popup_amount = 0
        self._popup_stamp = None
        self.spawn_cue = None
        self._spawn_stamp = None
        if self.board.is_empty():
            self.board.spawn_tile()
            self.board.spawn_tile()
        self.twist.apply(self.board)
        self.best = load_high_score(self.high_score_path)

    def render_frame(self) -> None:
        """Draw one frame from a single defensive snapshot fanned out to all draw calls."""
        from src.game.achievements import ACHIEVEMENTS as _roster

        snapshot = _snapshot(self.board._grid)
        live = self.score.value
        best = max(self.best, live)
        self.renderer.draw_frame(snapshot, live, best)
        if self._merge_time is None:
            age_s = 0.0
        else:
            try:
                age_s = max(0.0, time.monotonic() - self._merge_time)
            except (AttributeError, TypeError, ValueError) as exc:
                sys.stderr.write(f"favur2048: merge clock read failed ({exc}); using age 0\n")
                age_s = 0.0
        try:
            self.renderer.draw_flash(list(self.merged_cells), age_s, snapshot)
        except TypeError:
            self.renderer.draw_flash(list(self.merged_cells), age_s)
        self.renderer.draw_particles(list(self.merged_cells), age_s)
        self.peek_hold = self.twist.peek()
        try:
            self.renderer.draw_hud(live, best, self.twist.describe(), self.peek_hold)
        except TypeError:
            self.renderer.draw_hud(live, best, self.twist.describe())
        if not self.toast_names or self._toast_stamp is None:
            self.toast_elapsed_s = 0.0
        else:
            try:
                self.toast_elapsed_s = max(0.0, time.monotonic() - self._toast_stamp)
            except (AttributeError, TypeError, ValueError) as exc:
                sys.stderr.write(f"favur2048: toast clock read failed ({exc}); using age 0\n")
                self.toast_elapsed_s = 0.0
        draw_toast = getattr(self.renderer, "draw_toast", None)
        if callable(draw_toast):
            try:
                draw_toast(list(self.toast_names), self.toast_elapsed_s, _roster)
            except TypeError:
                draw_toast(list(self.toast_names), self.toast_elapsed_s)
        draw_game_over = getattr(self.renderer, "draw_game_over", None)
        if callable(draw_game_over):
            try:
                draw_game_over(self.game_over, live, best)
            except TypeError:
                draw_game_over(self.game_over)
        draw_ghost = getattr(self.renderer, "draw_ghost", None)
        if callable(draw_ghost):
            draw_ghost(self.peek_hold)
        try:
            slide_age = None
            if self._slide_stamp is not None and self._slide_pre is not None:
                slide_age = max(0.0, time.monotonic() - self._slide_stamp)
            draw_slide = getattr(self.renderer, "draw_slide", None)
            if callable(draw_slide) and slide_age is not None and self._slide_dir is not None:
                draw_slide(list(self._slide_pre), snapshot, self._slide_dir, slide_age)
            draw_merge_pop = getattr(self.renderer, "draw_merge_pop", None)
            if callable(draw_merge_pop):
                draw_merge_pop(list(self.merged_cells), age_s, snapshot)
            popup_age = None
            if self._popup_stamp is not None:
                popup_age = max(0.0, time.monotonic() - self._popup_stamp)
            draw_popup = getattr(self.renderer, "draw_score_popup", None)
            if callable(draw_popup) and popup_age is not None:
                draw_popup(self.score_popup_amount, list(self.merged_cells), popup_age)
            spawn_age = None
            if self._spawn_stamp is not None:
                spawn_age = max(0.0, time.monotonic() - self._spawn_stamp)
            draw_spawn = getattr(self.renderer, "draw_spawn_in", None)
            if callable(draw_spawn) and spawn_age is not None:
                draw_spawn(self.spawn_cue, spawn_age)
        except (AttributeError, TypeError, ValueError) as exc:
            sys.stderr.write(f"favur2048: overlay draw failed ({exc}); frame continues\n")
        self._paint_nudge()

    def _paint_nudge(self) -> None:
        """Paint the illegal-move nudge bar by age; disarm after 0.25s."""
        import pygame

        if self._nudge_stamp is None:
            return
        try:
            age = time.monotonic() - self._nudge_stamp
        except (AttributeError, TypeError, ValueError) as exc:
            sys.stderr.write(f"favur2048: nudge age read failed ({exc}); nudge disarmed\n")
            self._nudge_stamp = None
            return
        if not isinstance(age, (int, float)) or age < 0:
            self._nudge_stamp = None
            return
        if age > 0.25:
            self._nudge_stamp = None
            return
        try:
            if self.surface is None:
                return
            fade = 1.0 - float(age) / 0.25
            width = max(4, int(24 * fade))
            bar = pygame.Rect(
                palette.GRID_ORIGIN_X - width - 6,
                palette.GRID_ORIGIN_Y,
                width,
                palette.GRID_ROWS * palette.TILE_SIZE + (palette.GRID_ROWS - 1) * palette.GUTTER,
            )
            self.surface.fill(palette.TILE_2048, bar)
        except (AttributeError, TypeError, ValueError) as exc:
            sys.stderr.write(f"favur2048: nudge bar paint failed ({exc}); nudge disarmed\n")
            self._nudge_stamp = None
            return

    def request_exit(self) -> None:
        """Save high score if beaten and signal the main loop to exit.

        Display teardown is owned exclusively by ``main.main()``'s ``finally`` block.
        """
        if self._released:
            return
        self._released = True
        self.running = False
        if self.score.value > self.best:
            save_high_score(self.high_score_path, self.score.value)
            self.best = self.score.value
