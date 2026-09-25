"""HoldCompensator: executor-local held-input ledger with compensating release (ADR-606).

Per-run ledger of compensating key_up/pointer_up operations still owed. Downs
register their matching up BEFORE dispatch (ADR-304); a successful matching up
removes the entry. release_all() dispatches remaining entries in reverse order
through OperationDispatcher with zero timing, isolating each failure as a
CleanupIssue. It never calls SessionTarget.release() (C-11).
"""

# CHANGELOG:
# - Phase 6 Sprint 1 Task 6: Created HoldCompensator with registration-before-
#   dispatch, reverse-order compensating release, isolation, and idempotence.

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from taketurn.sequence.dispatch import OperationDispatcher, RunContext
from taketurn.sequence.model import Operation
from taketurn.sequence.results import CleanupIssue

if TYPE_CHECKING:
    from taketurn.models import SessionId


@dataclass(frozen=True)
class _CompensationEntry:
    """One owed compensating up operation for a session."""

    operation: Operation
    session_id: "SessionId"


class HoldCompensator:
    """Executor-local ledger of compensating releases still owed."""

    def __init__(self, dispatcher: OperationDispatcher) -> None:
        """Bind the compensator to the run's dispatcher.

        Args:
            dispatcher: OperationDispatcher used to dispatch compensating ups.
        """
        self._dispatcher = dispatcher
        self._entries: list[_CompensationEntry] = []
        self._released = False

    def register(self, operation: Operation, session_id: "SessionId") -> None:
        """Register a compensating up operation before its down dispatches.

        Args:
            operation: The compensating key_up/pointer_up operation to owe.
            session_id: Session the compensating dispatch targets.

        Raises:
            RuntimeError: If called after release_all has run.
            ValueError: If the operation is not a key_up/pointer_up verb.
        """
        if self._released:
            raise RuntimeError("Cannot register compensation after release_all")
        if operation.verb not in ("key_up", "pointer_up"):
            raise ValueError("compensation operations must be key_up or pointer_up")
        self._entries.append(_CompensationEntry(operation=operation, session_id=session_id))

    def deregister(self, key: str | None = None, button: str | None = None) -> None:
        """Remove the matching up entry after a successful up dispatch.

        Args:
            key: Key name for key_up compensation.
            button: Button name for pointer_up compensation.
        """
        if key is not None:
            self._entries = [
                e
                for e in self._entries
                if not (e.operation.verb == "key_up" and e.operation.args.get("key") == key)
            ]
        elif button is not None:
            self._entries = [
                e
                for e in self._entries
                if not (
                    e.operation.verb == "pointer_up" and e.operation.args.get("button") == button
                )
            ]

    @property
    def outstanding(self) -> int:
        """Return the number of compensating operations still owed."""
        return len(self._entries)

    async def release_all(self) -> tuple[CleanupIssue, ...]:
        """Dispatch remaining compensating ups in reverse order; never raises.

        Returns:
            Tuple of CleanupIssue entries for each failed release.
        """
        if self._released:
            return ()
        self._released = True
        issues: list[CleanupIssue] = []
        remaining = list(self._entries)
        self._entries = []
        while remaining:
            entry = remaining.pop()
            ctx = RunContext(
                session_id=entry.session_id,
                run_id="",
                results={},
            )
            try:
                await self._dispatcher.dispatch(entry.operation, ctx)
            except Exception as exc:
                issues.append(
                    CleanupIssue(
                        stage="release_hold",
                        code=str(getattr(exc, "code", "UNKNOWN")),
                        message=str(exc),
                        operation_id=entry.operation.operation_id,
                    )
                )
        return tuple(issues)
