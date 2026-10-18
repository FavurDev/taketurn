"""Main entry module: process entry only, no loop or rendering."""

# CHANGELOG:
# - Phase 3 Sprint 2: main() process entry with freeze_support plus display-failure path.

from __future__ import annotations

import multiprocessing
import sys
from pathlib import Path


def main() -> int:
    """Run the game loop with default collaborators; return 0 clean, 1 on display failure.

    Returns:
        Integer status: 0 on clean exit, 1 on display-initialization failure.

    Raises:
        pygame.error: Never raised; caught internally per E-DISP-01.
    """
    multiprocessing.freeze_support()
    import pygame

    try:
        from src.game.achievements import Achievements
        from src.game.app import App
        from src.game.board import Board
        from src.game.history import History
        from src.game.score import Score
        from src.game.twist import Twist

        board = Board()
        achievements = Achievements()
        twist = Twist()
        score = Score()
        history = History()
        high_score_path = Path.home() / ".favur2048" / "highscore.txt"
        app = App(
            board,
            achievements,
            twist,
            high_score_path,
            score=score,
            history=history,
        )
        try:
            from src.instrumentation import activate

            activate(app)
        except Exception:  # noqa: BLE001
            from src.instrumentation import _log as _instrumentation_log

            _instrumentation_log.emit_line(sys.stderr, "activation failed")
        app.run()
        return 0
    except pygame.error as detail:
        print(f"favur2048: display initialization failed: {detail}", file=sys.stderr)
        return 1
    finally:
        # R5.5: the finally owns the single display release on every path
        # (success, pygame.error, or any other exception, which propagates).
        # pygame.display.quit() is safe when the display was never initialised.
        pygame.display.quit()


if __name__ == "__main__":
    sys.exit(main())
