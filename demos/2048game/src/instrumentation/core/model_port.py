"""ModelPort: adapter over the live frozen App with setup write methods. Stdlib only."""

from __future__ import annotations

import os
import random

from src.game import rules
from src.game.board import Board
from src.game.history import History
from src.game.score import Score, load_high_score
from src.game.twist import Twist


class ModelPort:
    """Adapter over a live frozen App: read accessors plus setup write methods."""

    def __init__(self, app: object) -> None:
        """Bind the port to a live App.

        Args:
            app: Live frozen App instance; held by reference, never snapshotted.
        """
        self._app = app

    def board(self) -> list[list[int]]:
        """Return a fresh copy of the live grid.

        Reads the frozen Board._grid attribute directly; Board has no public
        grid accessor and src/game is frozen (AC-8).

        Returns:
            Fresh nested list of ints copied from the live grid.
        """
        raw = self._app.board._grid
        return [list(row) for row in raw]

    def score(self) -> int:
        """Return the live accumulated score.

        Returns:
            Value of app.score.value.
        """
        return self._app.score.value

    def best(self) -> int:
        """Return the persisted best score.

        Returns:
            Value of app.best.
        """
        return self._app.best

    def move_count(self) -> int:
        """Return the count of applied legal moves.

        Returns:
            Value of app.move_count.
        """
        return self._app.move_count

    def history_depth(self) -> int:
        """Return the number of undoable snapshots.

        Returns:
            Result of app.history.depth().
        """
        return self._app.history.depth()

    def game_over(self) -> bool:
        """Return the terminal-state flag.

        Returns:
            Value of app.game_over.
        """
        return self._app.game_over

    def running(self) -> bool:
        """Return the run-loop flag.

        Returns:
            Value of app.running.
        """
        return self._app.running

    def renderer(self) -> object | None:
        """Return the renderer object, or None when headless.

        Returns:
            Value of app.renderer.
        """
        return self._app.renderer

    def achievements_unlocked(self) -> set[str]:
        """Return the live set of unlocked achievement names.

        Returns:
            Value of app.achievements.unlocked.
        """
        return self._app.achievements.unlocked

    def twist_name(self) -> str:
        """Return the twist identity string.

        Returns:
            Result of app.twist.describe().
        """
        return self._app.twist.describe()

    def twist_preview(self) -> tuple[int, int, int] | None:
        """Return the pending twist preview triple or None.

        Returns:
            Result of app.twist.peek().
        """
        return self._app.twist.peek()

    def twist(self) -> object:
        """Return the live Twist object by reference (no copy, no mutation).

        Callers MUST ``copy.deepcopy`` the returned object before any use and
        must never call ``apply`` or ``undo`` on the live instance.

        Returns:
            Live ``app.twist`` instance.
        """
        return self._app.twist

    def high_score_path(self) -> object:
        """Return the high-score path the app was constructed with.

        Returns:
            Value of app.high_score_path.
        """
        return self._app.high_score_path

    def install_run(
        self, seed: int | None, grid: list[list[int]] | None, score: int | None
    ) -> None:
        """Replace the live run: reset latches, install seeded Board/Twist, grid, score.

        Args:
            seed: Run seed, or None for an unseeded run.
            grid: Cells to install, or None to spawn two starting tiles.
            score: Score to install, or None to keep 0.
        """
        app = self._app
        app.reset_run()
        if seed is None:
            rng = random.Random()
        else:
            rng = random.Random(seed)
        if grid is None:
            board = Board(rng=rng)
            board.spawn_tile()
            board.spawn_tile()
        else:
            board = Board(grid=grid, rng=rng)
        twist = Twist(rng=rng)
        twist.apply(board)
        app.board = board
        app.twist = twist
        if score is None:
            app.score = Score(0)
        else:
            app.score = Score(score)
        app.move_count = 0
        app.history = History()
        if grid is None:
            app.game_over = False
        else:
            app.game_over = rules.is_game_over(board)

    def set_high_score(self, path: str, best: int) -> None:
        """Validate the file once, then set path and best in memory; never writes disk.

        Args:
            path: High-score file path to adopt.
            best: High-score value to install in memory.

        Raises:
            HighScoreError: If the path exists and is corrupt/non-UTF-8/non-integer.
        """
        if os.path.isfile(path):
            load_high_score(path)
        app = self._app
        app.high_score_path = path
        app.best = best
