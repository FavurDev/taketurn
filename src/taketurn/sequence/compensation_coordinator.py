"""SequenceCompensationCoordinator: held-input compensation collaborator (Gauntlet 8c1aaf8e D3)."""

# CHANGELOG:
# - Phase 10 Sprint 2: Structural debt remediation; no public behavior change.

from __future__ import annotations

from typing import Any

from taketurn._logging import get_logger
from taketurn.sequence.results import CleanupIssue


class SequenceCompensationCoordinator:
    """Coordinate held-input release compensation via public registry access."""

    def __init__(self, dispatcher: Any = None, window_controller: Any = None) -> None:
        """Store the dispatcher and window controller.

        Args:
            dispatcher: Dispatcher used for release operations.
            window_controller: Window controller for hold release.
        """
        self._dispatcher = dispatcher
        self._window_controller = window_controller

    def compensate_held_inputs(self, session_id: str, registry: Any) -> list[Any]:
        """Release held inputs recorded in the session ledger.

        Args:
            session_id: Session identifier.
            registry: Session registry exposing get_ledger(session_id).

        Returns:
            List of cleanup issues (empty when ledger is missing).
        """
        get_ledger = getattr(registry, "get_ledger", None)
        ledger = get_ledger(session_id) if callable(get_ledger) else None
        if ledger is None:
            return []
        held = list(getattr(ledger, "held_inputs", []) or [])
        issues: list[Any] = []
        for held_input in held:
            try:
                dispatch = getattr(self._dispatcher, "dispatch", None)
                if callable(dispatch):
                    dispatch(session_id, held_input)
            except Exception as exc:
                issues.append(exc)
        clear = getattr(ledger, "clear_held_inputs", None)
        if callable(clear):
            try:
                clear()
            except Exception as exc:
                get_logger(session_id).warning(
                    f"Held input clear failed for session {session_id}: {exc}"
                )
                issues.append(
                    CleanupIssue(stage="release_hold", code="TT-HELD-INPUT-CLEAR", message=str(exc))
                )
        return issues
