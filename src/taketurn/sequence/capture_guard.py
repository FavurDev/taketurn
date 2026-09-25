"""Facade-owned nested-capture guard for open interaction builders (ADR-601, IR-H-011).

Instance state only; no module-level mutable state (no-globals audit).
"""

# CHANGELOG:
# - Phase 6 Sprint 1 Task 5: Created CaptureGuard with a threading.Lock over
#   the set of session ids with an open builder; second open raises TT-122.
# - Phase 6 Sprint 2 Task 4: TT-122 exit-path hardening — builder run/discard/
#   __exit__ paths clear the guard so no stale session blocks the next open.

from __future__ import annotations

import threading

from taketurn.errors import NestedCaptureError
from taketurn.models import SessionId


class CaptureGuard:
    """Thread-safe set of sessions with an open interaction builder."""

    def __init__(self) -> None:
        """Initialize the lock and the empty active-session set."""
        self._lock = threading.Lock()
        self._active_sessions: set[SessionId] = set()

    def acquire(self, session_id: SessionId) -> None:
        """Mark the session as having an open builder.

        Args:
            session_id: Session identifier to guard.

        Raises:
            NestedCaptureError: If the session already has an open builder (TT-122).
        """
        with self._lock:
            if session_id in self._active_sessions:
                raise NestedCaptureError(session_id=session_id)
            self._active_sessions.add(session_id)

    def release(self, session_id: SessionId) -> None:
        """Idempotently remove the session's guard entry.

        Args:
            session_id: Session identifier whose guard entry to clear.
        """
        with self._lock:
            self._active_sessions.discard(session_id)

    def is_active(self, session_id: SessionId) -> bool:
        """Return True when the session has an open builder.

        Args:
            session_id: Session identifier to check.

        Returns:
            True when the session has an open builder, False otherwise.
        """
        with self._lock:
            return session_id in self._active_sessions
