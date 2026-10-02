"""Session-scoped held input tracker (Phase 3 Sprint 2 Task 3).

Manages active held keyboard keys and pointer buttons, registering every
hold on the session's ResourceLedger under ResourceKind.INPUT_HOLD strictly
before caller dispatch (ADR-302). No dispatch, no background cleanup.

Public interface:
    HeldInputTracker: per-session active hold tracking.
    HeldInputTracker.__init__(ledger): bind to a session ResourceLedger.
    HeldInputTracker.acquire(kind, code, handle, releaser, point=None): register + record.
    HeldInputTracker.release(record): idempotently release one hold.
    HeldInputTracker.release_code(kind, code): release oldest matching hold (TD-GP6-3 single owner).
    HeldInputTracker.active_for(kind, code): read-only lookup of oldest matching hold.
    HeldInputTracker.try_discard(kind, code): drop oldest matching hold without running releaser.
    HeldInputTracker.release_all(): reverse-order teardown, never raises.
    HeldInputTracker.held(): immutable snapshot of active holds.
"""

# CHANGELOG:
# - Phase 3 Sprint 2 Task 3: Created HeldInputTracker with ledger-backed held input tracking.
# - Phase 3 Sprint 2 Task 5: acquire() accepts optional pointer hold coordinate recorded on HoldRecord.
# - Phase 7 Sprint 1 Task 3 (TD-GP6-3): Added release_code/active_for single-owner lookup by (kind, code).

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable

from taketurn.errors import InputRejectedError
from taketurn.models import CleanupWarning, ResourceKind
from taketurn.session import ResourceLedger
from taketurn.window.models import Coordinate, HoldKind, HoldRecord


class HeldInputTracker:
    """Track session-scoped held inputs backed by a ResourceLedger."""

    def __init__(self, ledger: ResourceLedger) -> None:
        """Initialize tracker bound to session ResourceLedger.

        Args:
            ledger: Session-owned resource ledger for INPUT_HOLD entries.

        Raises:
            ValueError: If ledger is not a ResourceLedger instance.
        """
        if ledger is None or not isinstance(ledger, ResourceLedger):
            raise ValueError("ledger must be an instance of ResourceLedger")
        self._ledger: ResourceLedger = ledger
        self._active_holds: dict[HoldRecord, Callable[[], Awaitable[None]]] = {}
        self._ordered_records: list[HoldRecord] = []
        self._released: bool = False
        self._next_seq: int = 1

    def acquire(
        self,
        kind: HoldKind,
        code: str,
        handle: str,
        releaser: Callable[[], Awaitable[None]],
        point: Coordinate | None = None,
    ) -> HoldRecord:
        """Register INPUT_HOLD on session ledger before caller dispatch; return HoldRecord.

        Each acquire creates a distinct HoldRecord; acquiring the same
        (kind, code) twice records two holds and release_code drains the
        oldest match first (last-wins ordering is not collapsed).

        Args:
            kind: Kind of hold (key or pointer button).
            code: Input code; must be a non-empty string.
            handle: Window handle; must be a non-empty string.
            releaser: Zero-argument async callable releasing the hold.
            point: Optional pointer hold coordinate; None for key holds.

        Returns:
            New HoldRecord for the tracked hold.

        Raises:
            RuntimeError: If tracker released, or ledger already released.
            InputRejectedError: If code or handle is not a non-empty string.
            ValueError: If releaser is not callable.
        """
        if self._released:
            raise RuntimeError("Cannot acquire hold on released HeldInputTracker")
        if not isinstance(code, str) or not code:
            raise InputRejectedError(
                key_repr=str(code), reason="Hold code must be a non-empty string"
            )
        if not isinstance(handle, str) or not handle:
            raise InputRejectedError(
                key_repr=str(handle), reason="Window handle must be a non-empty string"
            )
        if not callable(releaser):
            raise ValueError("releaser must be a callable returning an Awaitable")
        ledger_handle = f"hold_{self._next_seq}_{kind.value}_{code}"
        self._next_seq += 1
        current_ms = int(time.monotonic() * 1000)
        record = HoldRecord(
            kind=kind,
            code=code,
            handle=handle,
            ledger_handle=ledger_handle,
            acquired_at_ms=current_ms,
            point=point,
        )

        async def ledger_releaser() -> None:
            await self.release(record)

        self._ledger.register(
            kind=ResourceKind.INPUT_HOLD, handle=ledger_handle, releaser=ledger_releaser
        )
        self._ordered_records.append(record)
        self._active_holds[record] = releaser
        return record

    async def release(self, record: HoldRecord) -> None:
        """Idempotently release a specific hold.

        Args:
            record: HoldRecord to release; unknown records are a silent no-op.
        """
        if record not in self._active_holds:
            return None
        releaser = self._active_holds.pop(record)
        if record in self._ordered_records:
            self._ordered_records.remove(record)
        await releaser()
        return None

    def active_for(self, kind: HoldKind, code: str) -> HoldRecord | None:
        """Return the oldest active hold matching (kind, code), if any.

        Read-only lookup; the tracker state is unchanged.

        Args:
            kind: Kind of hold to look up.
            code: Input code to look up.

        Returns:
            Oldest matching HoldRecord, or None when no hold matches.
        """
        for record in self._ordered_records:
            if record.kind == kind and record.code == code and record in self._active_holds:
                return record
        return None

    def try_discard(self, kind: HoldKind, code: str) -> bool:
        """Discard the oldest active hold matching (kind, code) without running its releaser.

        Used when the physical up already dispatched, so awaiting the
        releaser would double-dispatch it.

        Args:
            kind: Kind of hold to discard.
            code: Input code to discard.

        Returns:
            True when a matching hold was discarded, False when none is active.
        """
        for record in self._ordered_records:
            if record.kind == kind and record.code == code and record in self._active_holds:
                self._active_holds.pop(record, None)
                if record in self._ordered_records:
                    self._ordered_records.remove(record)
                return True
        return False

    async def release_code(self, kind: HoldKind, code: str) -> bool:
        """Release the oldest active hold matching (kind, code).

        The matching record is popped synchronously (no await between lookup
        and pop) so concurrent releasers on the same event loop cannot both
        claim it; the releaser is awaited only after the pop.

        Args:
            kind: Kind of hold to release.
            code: Input code to release.

        Returns:
            True when a matching hold was released, False when none is active.
        """
        if self._released:
            return False
        target: HoldRecord | None = None
        for record in self._ordered_records:
            if record.kind == kind and record.code == code and record in self._active_holds:
                target = record
                break
        if target is None:
            return False
        releaser = self._active_holds.pop(target)
        if target in self._ordered_records:
            self._ordered_records.remove(target)
        await releaser()
        return True

    async def release_all(self) -> list[CleanupWarning]:
        """Release all active holds in reverse acquisition order; never raises.

        Returns:
            List of CleanupWarning for releasers that raised.
        """
        warnings: list[CleanupWarning] = []
        if self._released:
            return []
        self._released = True
        reversed_items = [
            (rec, self._active_holds[rec])
            for rec in reversed(self._ordered_records)
            if rec in self._active_holds
        ]
        self._ordered_records = []
        self._active_holds = {}
        for rec, releaser in reversed_items:
            try:
                await releaser()
            except Exception as exc:
                warnings.append(
                    CleanupWarning(
                        kind=ResourceKind.INPUT_HOLD,
                        handle=rec.ledger_handle,
                        message=str(exc),
                    )
                )
        return warnings

    def held(self) -> frozenset[HoldRecord]:
        """Return immutable snapshot of currently active hold records.

        Returns:
            Immutable frozenset of the currently active hold records.
        """
        return frozenset(self._active_holds.keys())
