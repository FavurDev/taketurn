"""Window discovery and attachment for a launched 2048 game process.

Polls the public ``turn.window`` facade until exactly one window matches the
child PID and title, then attaches and returns the session identifier.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from harness.errors import AttachError


def attach_game(
    turn: Any,
    game: Any,
    *,
    title: str = "Favur 2048",
    timeout_s: float = 30.0,
    poll_s: float = 0.1,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> str:
    """Poll until one window matches ``game.pid`` and ``title``, then attach.

    Args:
        turn: Public TakeTurn facade (duck-typed; requires ``turn.window``).
        game: Live :class:`~harness.launch.GameProcess` (requires ``pid`` and ``alive()``).
        title: Substring to match against the window title.
        timeout_s: Maximum seconds to poll before raising ``window_not_found``.
        poll_s: Sleep interval between polls in seconds.
        clock: Monotonic clock seam for deterministic testing.
        sleep: Sleep seam for deterministic testing.

    Returns:
        Session identifier returned by ``turn.window.attach_window``.

    Raises:
        AttachError: With reason ``window_not_found``, ``ambiguous_window``,
            or ``attach_failed``.
    """
    deadline = clock() + timeout_s
    while True:
        try:
            matches = turn.window.find_windows(title_contains=title, process_id=game.pid)
        except Exception as exc:
            raise AttachError(
                f"window discovery failed: {exc}",
                reason="window_not_found",
            ) from exc

        count = len(matches)
        if count > 1:
            raise AttachError(
                f"ambiguous window: {count} windows match title={title!r} pid={game.pid}",
                reason="ambiguous_window",
            )
        if count == 1:
            try:
                session_id: str = turn.window.attach_window(
                    title_contains=title,
                    process_id=game.pid,
                )
            except Exception as exc:
                raise AttachError(
                    f"attach_window failed: {exc}",
                    reason="attach_failed",
                ) from exc
            return session_id

        if not game.alive():
            raise AttachError(
                f"game child exited before a window appeared (pid={game.pid})",
                reason="window_not_found",
            )
        if clock() >= deadline:
            raise AttachError(
                f"no window matching title={title!r} pid={game.pid} within {timeout_s}s",
                reason="window_not_found",
            )
        sleep(poll_s)
