"""Window discovery and attachment for a launched 2048 game process.

Polls the public ``turn.window`` facade until exactly one window matches the
child PID and title, then attaches and returns the session identifier.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

import psutil

from harness.errors import AttachError


def _candidate_pids(root_pid: int) -> list[int]:
    """Return ``root_pid`` followed by any live descendant PIDs.

    On Windows a venv ``python.exe`` launcher stub spawns the real interpreter
    as a child process, so the game window may be owned by a descendant PID
    rather than ``Popen.pid``.
    """
    pids: list[int] = [root_pid]
    try:
        proc = psutil.Process(root_pid)
        for child in proc.children(recursive=True):
            if child.pid not in pids:
                pids.append(child.pid)
    except psutil.Error:
        pass
    return pids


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
        matched_pairs: list[tuple[int, Any]] = []
        for candidate_pid in _candidate_pids(game.pid):
            try:
                found = turn.window.find_windows(
                    title_contains=title,
                    process_id=candidate_pid,
                )
            except Exception as exc:
                raise AttachError(
                    f"window discovery failed: {exc}",
                    reason="window_not_found",
                ) from exc
            for window in found:
                matched_pairs.append((candidate_pid, window))
            if matched_pairs:
                break

        count = len(matched_pairs)
        if count > 1:
            raise AttachError(
                f"ambiguous window: {count} windows match title={title!r} pid={game.pid}",
                reason="ambiguous_window",
            )
        if count == 1:
            owner_pid = matched_pairs[0][0]
            try:
                session_id: str = turn.window.attach_window(
                    title_contains=title,
                    process_id=owner_pid,
                    assume_ownership=True,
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
