"""SessionsFacade implementation (extracted from taketurn/__init__.py)."""

# CHANGELOG:
# - Phase 9 Sprint 3: added typing.cast annotations for mypy --strict
#   no-any-return compliance (commit 29ec4bf, annotation-only, zero behavior change).

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from taketurn.models import CloseReport, OperationTiming, SessionId, SessionRecord, SessionSummary
from taketurn.session import SessionTarget

if TYPE_CHECKING:
    pass


class SessionsFacade:
    """Public session surface delegating 1:1 to SessionRegistry (ADR-610, C-14)."""

    def __init__(self, taketurn: Any) -> None:
        """Bind the facade to its owning TakeTurn composition root.

        Args:
            taketurn: Owning facade providing the SessionRegistry.
        """
        self._tt = taketurn

    def create(self, target: SessionTarget, timing: OperationTiming | None = None) -> SessionId:
        """Create a new session against the target.

        Args:
            target: SessionTarget to create the session against.
            timing: Optional operation timing contract.

        Returns:
            The new opaque SessionId.
        """
        if timing is None:
            return cast(SessionId, self._tt._sessions.create(target))
        return cast(SessionId, self._tt._sessions.create(target, timing))

    def attach(self, target: SessionTarget, timing: OperationTiming | None = None) -> SessionId:
        """Attach a session against the target.

        Args:
            target: SessionTarget to attach the session against.
            timing: Optional operation timing contract.

        Returns:
            The new opaque SessionId.
        """
        if timing is None:
            return cast(SessionId, self._tt._sessions.attach(target))
        return cast(SessionId, self._tt._sessions.attach(target, timing))

    def list(self) -> list[SessionSummary]:
        """List active session summaries.

        Returns:
            List of SessionSummary for all active sessions.
        """
        return cast(list[SessionSummary], self._tt._sessions.list_active())

    def get(self, session_id: SessionId) -> SessionRecord:
        """Get a session record by id.

        Args:
            session_id: Session identifier to fetch.

        Returns:
            The SessionRecord for the id.
        """
        return cast(SessionRecord, self._tt._sessions.get(session_id))

    def close(self, session_id: SessionId) -> CloseReport:
        """Close the session idempotently without touching the process.

        Args:
            session_id: Session identifier to close.

        Returns:
            CloseReport for the teardown.
        """
        return cast(CloseReport, self._tt._sessions.close(session_id))
