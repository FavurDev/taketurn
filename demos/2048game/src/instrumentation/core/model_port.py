"""ModelPort: read-only adapter over the live frozen App. Stdlib only."""

from __future__ import annotations

import copy


class ModelPort:
    """Read-only adapter over a live frozen App. No write methods."""

    def __init__(self, app: object) -> None:
        """Bind the port to a live App.

        Args:
            app: Live frozen App instance; held by reference, never snapshotted.
        """
        self._app = app

    def board(self) -> list[list[int]]:
        """Return a deep copy of the live grid.

        Returns:
            Fresh nested list of ints, structurally equal to app.board._grid.
        """
        return copy.deepcopy(self._app.board._grid)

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

    def high_score_path(self) -> object:
        """Return the high-score path the app was constructed with.

        Returns:
            Value of app.high_score_path.
        """
        return self._app.high_score_path
