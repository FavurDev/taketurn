"""Bounded, never-raising teardown for TakeTurn sessions and game processes.

Executes per-session ``detach`` and ``close`` -> ``sessions.list`` (pre-shutdown
leftover snapshot) -> ``shutdown(timeout_s=5.0)`` -> per-game ``reap`` and
``alive`` check, recording any swallowed errors in :class:`TeardownReport`.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class TeardownReport:
    """Summary of a :func:`bounded_teardown` pass."""

    closed_sessions: tuple[str, ...]
    leftover_sessions: tuple[str, ...]
    leftover_pids: tuple[int, ...]
    elapsed_s: float
    errors: tuple[str, ...] = ()


def bounded_teardown(
    turn: Any,
    sessions: Iterable[str],
    games: Iterable[Any],
    *,
    clock: Callable[[], float] = time.monotonic,
    shutdown: bool = True,
) -> TeardownReport:
    """Detach, close, optionally shut down, and reap within a bounded pass; never raises.

    Args:
        turn: Public TakeTurn facade (duck-typed).
        sessions: Session identifiers to detach and close.
        games: :class:`~harness.launch.GameProcess` instances to reap.
        clock: Monotonic clock seam for deterministic timing.
        shutdown: When ``True`` (default), invoke ``turn.shutdown(timeout_s=5.0)``.
            Pass ``False`` for stage-scoped teardown that keeps the shared facade alive.

    Returns:
        Frozen :class:`TeardownReport` capturing closed sessions, pre-shutdown
        leftover sessions, surviving game PIDs, elapsed time, and any errors.
    """
    start = clock()
    session_list = list(sessions)
    game_list = list(games)
    closed: list[str] = []
    leftover_sessions: list[str] = []
    leftover_pids: list[int] = []
    errors: list[str] = []

    try:
        for sid in session_list:
            try:
                turn.instrument.detach(sid)
            except Exception as exc:
                errors.append(f"instrument.detach({sid}): {exc}")
            try:
                turn.sessions.close(sid)
                closed.append(str(sid))
            except Exception as exc:
                errors.append(f"sessions.close({sid}): {exc}")

        try:
            summaries = turn.sessions.list()
            leftover_sessions = [str(getattr(s, "session_id", s)) for s in summaries]
        except Exception as exc:
            errors.append(f"sessions.list: {exc}")

        if shutdown:
            try:
                turn.shutdown(timeout_s=5.0)
            except Exception as exc:
                errors.append(f"shutdown: {exc}")

        for game in game_list:
            pid_label = getattr(game, "pid", "?")
            try:
                game.reap()
            except Exception as exc:
                errors.append(f"reap({pid_label}): {exc}")
            try:
                still_alive = bool(game.alive())
            except Exception as exc:
                errors.append(f"alive({pid_label}): {exc}")
                still_alive = False
            if still_alive:
                force_kill_fn = getattr(game, "force_kill", None)
                if callable(force_kill_fn):
                    try:
                        force_kill_fn()
                    except Exception as exc:
                        errors.append(f"force_kill({pid_label}): {exc}")
                    try:
                        still_alive = bool(game.alive())
                    except Exception as exc:
                        errors.append(f"alive({pid_label}): {exc}")
                if still_alive:
                    leftover_pids.append(game.pid)
    except Exception as exc:
        errors.append(f"teardown: {exc}")

    elapsed = clock() - start
    return TeardownReport(
        closed_sessions=tuple(closed),
        leftover_sessions=tuple(leftover_sessions),
        leftover_pids=tuple(leftover_pids),
        elapsed_s=elapsed,
        errors=tuple(errors),
    )
