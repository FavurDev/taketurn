"""HoldCompensator: stateless held-input compensation over the session tracker (ADR-706).

The compensator holds no per-run state: the session's HeldInputTracker is the
single owner of active holds. Downs register their matching up on the tracker
BEFORE dispatch (ADR-304); a successful matching up deregisters via the
tracker. release_all() releases a run's records in reverse order through the
tracker, isolating each failure as a CleanupIssue. It never calls
SessionTarget.release() (C-11).
"""

# CHANGELOG:
# - Phase 6 Sprint 1 Task 6: Created HoldCompensator with registration-before-
#   dispatch, reverse-order compensating release, isolation, and idempotence.
# - Phase 7 Sprint 1 Task 3 (TD-GP6-3): Refactored to stateless
#   HoldCompensator(tracker_for, dispatcher); the session HeldInputTracker is
#   the single owner of active holds (ADR-706).

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING

from taketurn.sequence.dispatch import OperationDispatcher, RunContext
from taketurn.sequence.model import Operation
from taketurn.sequence.results import CleanupIssue
from taketurn.window.models import Coordinate, CoordinateSpace, HoldKind, HoldRecord

if TYPE_CHECKING:
    from taketurn.models import SessionId
    from taketurn.window.held_input import HeldInputTracker


class HoldCompensator:
    """Stateless compensation over the session-owned HeldInputTracker."""

    def __init__(
        self,
        tracker_for: Callable[[SessionId], HeldInputTracker],
        dispatcher: OperationDispatcher,
    ) -> None:
        """Bind the compensator to a tracker resolver and a dispatcher.

        Args:
            tracker_for: Callable resolving the session's HeldInputTracker.
            dispatcher: OperationDispatcher used to dispatch compensating ups.
        """
        self._tracker_for = tracker_for
        self._dispatcher = dispatcher

    async def register(self, operation: Operation, session_id: SessionId) -> HoldRecord | None:
        """Acquire the compensating up on the session tracker before the down dispatches.

        Args:
            operation: The compensating key_up/pointer_up operation to owe.
            session_id: Session whose tracker owns the hold.

        Returns:
            The acquired HoldRecord, or None when the operation carries no
            usable key/button code.

        Raises:
            ValueError: If the operation is not a key_up/pointer_up verb.
        """
        if operation.verb not in ("key_up", "pointer_up"):
            raise ValueError("compensation operations must be key_up or pointer_up")
        tracker = self._tracker_for(session_id)
        if operation.verb == "key_up":
            kind = HoldKind.KEY
            raw_code = operation.args.get("key")
        else:
            kind = HoldKind.POINTER_BUTTON
            raw_code = operation.args.get("button")
        if not isinstance(raw_code, str) or not raw_code:
            return None
        raw_handle = operation.args.get("handle")
        handle = raw_handle if isinstance(raw_handle, str) and raw_handle else "default_handle"
        point: Coordinate | None = None
        raw_x = operation.args.get("x")
        raw_y = operation.args.get("y")
        if (
            isinstance(raw_x, int)
            and not isinstance(raw_x, bool)
            and isinstance(raw_y, int)
            and not isinstance(raw_y, bool)
        ):
            point = Coordinate(space=CoordinateSpace.CLIENT, x=float(raw_x), y=float(raw_y))

        async def releaser() -> None:
            ctx = RunContext(session_id=session_id, run_id="", results={})
            await self._dispatcher.dispatch(operation, ctx)

        return tracker.acquire(
            kind=kind, code=raw_code, handle=handle, releaser=releaser, point=point
        )

    async def deregister(
        self,
        session_id: SessionId,
        key: str | None = None,
        button: str | None = None,
    ) -> None:
        """Remove the matching hold from the tracker after a successful up dispatch.

        The record is popped synchronously without awaiting its releaser: the
        physical up already dispatched, so awaiting would double-dispatch it.

        Args:
            session_id: Session whose tracker owns the hold.
            key: Key name for key_up compensation.
            button: Button name for pointer_up compensation.
        """
        if key is not None:
            kind = HoldKind.KEY
            code = key
        elif button is not None:
            kind = HoldKind.POINTER_BUTTON
            code = button
        else:
            return None
        tracker = self._tracker_for(session_id)
        tracker.try_discard(kind, code)
        return None

    async def release_all(
        self, session_id: SessionId, records: Sequence[HoldRecord]
    ) -> tuple[CleanupIssue, ...]:
        """Release the run's records in reverse order through the tracker; never raises.

        Args:
            session_id: Session whose tracker owns the holds.
            records: Run-local hold records still owed.

        Returns:
            Tuple of CleanupIssue entries for each failed release.
        """
        tracker = self._tracker_for(session_id)
        issues: list[CleanupIssue] = []
        for record in reversed(list(records)):
            try:
                await tracker.release_code(record.kind, record.code)
            except Exception as exc:
                code = str(getattr(exc, "code", "UNKNOWN") or "UNKNOWN")
                if not code:
                    code = "UNKNOWN"
                issues.append(
                    CleanupIssue(
                        stage="release_hold",
                        code=code,
                        message=str(exc),
                        operation_id=record.ledger_handle,
                    )
                )
        return tuple(issues)
