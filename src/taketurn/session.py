"""Session seam: SessionTarget protocol, ResourceLedger, and SessionRegistry.

Exports SessionTarget (target seam), ResourceEntry and ResourceLedger
(per-session cleanup ownership, ADR-207), and SessionRegistry (create/attach
birth paths with ADR-202 IDs and ADR-203 tokens, plus list_active/get/execute
routing with the transitional per-call dispatch bridge).

Terminal-leaf rule: a target never calls back into SessionRegistry,
ConcurrencyCoordinator, or StorageManager. Context flows in via payload.
Never-terminate rule: release() releases TakeTurn-owned holds only; it
never kills, restarts, or closes the target itself, and is idempotent.
"""

# CHANGELOG:
# - Phase 2 Sprint 2 Task 1: Defined SessionTarget protocol (contract only).
# - Phase 2 Sprint 2 Tasks 2-6: Added ResourceLedger, SessionRegistry (create/attach,
#   list_active/get/execute routing, close/cancel with persistence).

from __future__ import annotations

import asyncio
import secrets
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal, Protocol, runtime_checkable

from taketurn.artifacts import StorageManager
from taketurn.errors import SessionClosedError, SessionNotFoundError, SessionTargetError
from taketurn.models import (
    SESSION_ID_PREFIX,
    TOKEN_BYTES,
    CleanupWarning,
    CloseReport,
    OperationTiming,
    ResourceKind,
    SecretToken,
    SessionId,
    SessionRecord,
    SessionStatus,
    SessionSummary,
)


@runtime_checkable
class SessionTarget(Protocol):
    """Protocol between a session and the thing it acts on."""

    def target_key(self) -> str:
        """Return opaque stable identity; non-empty for target lifetime.

        Terminal-leaf rule: never calls back into the registry,
        coordinator, or storage. Equal strings mean same target.
        """
        ...

    def required_capabilities(self) -> frozenset[str]:
        """Return required capability names; empty set means no gating."""
        ...

    async def execute(
        self, op: str, payload: Mapping[str, object]
    ) -> Mapping[str, object]:
        """Execute op with payload; terminal leaf, context via payload only."""
        ...

    async def release(self) -> None:
        """Release TakeTurn-owned holds only.

        Never-terminate rule: never kills, restarts, or closes the target
        itself. Idempotent: repeated calls change nothing further.
        """
        ...


@dataclass(frozen=True)
class ResourceEntry:
    """A registered resource and its async releaser."""

    kind: ResourceKind
    handle: str
    releaser: Callable[[], Awaitable[None]]


class ResourceLedger:
    """Per-session cleanup ownership ledger (ADR-207)."""

    def __init__(self) -> None:
        """Initialize an empty, unreleased resource ledger."""
        self._entries: list[ResourceEntry] = []
        self._released: bool = False

    def register(
        self,
        kind: ResourceKind,
        handle: str,
        releaser: Callable[[], Awaitable[None]],
    ) -> None:
        """Register a resource entry onto the ledger in append order.

        Args:
            kind: Kind of resource (TASK, LOCK, FILE_HANDLE, TOKEN, INPUT_HOLD).
            handle: Distinct string handle or identifier for the resource.
            releaser: Zero-argument async callable that releases the resource.

        Raises:
            ValueError: If handle is empty or releaser is not callable.
            RuntimeError: If called after the ledger has been released.
        """
        if self._released:
            raise RuntimeError(
                "Cannot register resource on already-released ResourceLedger"
            )
        if not isinstance(handle, str) or not handle:
            raise ValueError("handle must be a non-empty string")
        if not callable(releaser):
            raise ValueError("releaser must be a callable returning an Awaitable")
        self._entries.append(ResourceEntry(kind=kind, handle=handle, releaser=releaser))

    @property
    def resource_count(self) -> int:
        """Return the current number of registered resources."""
        return len(self._entries)

    async def release_all(self) -> list[CleanupWarning]:
        """Release all registered resources in reverse registration order.

        Awaits each releaser exactly once inside an isolated try/except.
        Captures any exception as a CleanupWarning without re-raising.
        Idempotent: Subsequent calls return [] immediately without invoking releasers.

        Returns:
            List of CleanupWarning instances for any releasers that raised.
        """
        if self._released:
            return []
        self._released = True
        warnings: list[CleanupWarning] = []
        remaining_entries = list(self._entries)
        self._entries = []
        while remaining_entries:
            current_entry = remaining_entries.pop()
            try:
                await current_entry.releaser()
            except Exception as exc:
                warnings.append(
                    CleanupWarning(
                        kind=current_entry.kind,
                        handle=current_entry.handle,
                        message=str(exc),
                    )
                )
        return warnings


IdSource = Callable[[], str]
TokenSource = Callable[[], SecretToken]


class SessionRegistry:
    """Session routing authority owning create/attach birth paths."""

    def __init__(
        self,
        id_source: IdSource | None = None,
        token_source: TokenSource | None = None,
        storage_manager: StorageManager | None = None,
        close_timeout_ms: int = 5000,
    ) -> None:
        """Initialise with optional injected sources and empty instance state.

        Args:
            id_source: Generator for opaque session IDs. Defaults to ADR-202.
            token_source: Generator for per-session secret tokens. Defaults to ADR-203.
            storage_manager: Optional storage boundary for record persistence.
            close_timeout_ms: Bounded await for in-flight tasks during close.

        Raises:
            ValueError: If close_timeout_ms is negative.
        """
        if isinstance(close_timeout_ms, bool) or not isinstance(close_timeout_ms, int):
            raise ValueError("close_timeout_ms must be a non-negative integer")
        if close_timeout_ms < 0:
            raise ValueError("close_timeout_ms must be a non-negative integer")
        if id_source is None:
            self._id_source: IdSource = lambda: f"{SESSION_ID_PREFIX}{uuid.uuid4().hex}"  # noqa: E731
        else:
            self._id_source = id_source
        if token_source is None:
            self._token_source: TokenSource = lambda: SecretToken(
                secrets.token_urlsafe(TOKEN_BYTES)
            )  # noqa: E731
        else:
            self._token_source = token_source
        self._storage_manager: StorageManager | None = storage_manager
        self._close_timeout_ms: int = close_timeout_ms
        self._sessions: dict[SessionId, SessionRecord] = {}
        self._resources: dict[SessionId, list[object]] = {}
        self._targets: dict[SessionId, SessionTarget] = {}
        self._ledgers: dict[SessionId, ResourceLedger] = {}
        self._cancel_callbacks: dict[SessionId, list[Callable[[], None]]] = {}
        self._in_flight_tasks: dict[SessionId, set[asyncio.Task[object]]] = {}

    def _validate_target(self, target: SessionTarget) -> str:
        """Validate target contract clause before any side effect.

        Args:
            target: Session target to validate.

        Returns:
            Stripped non-empty target key.

        Raises:
            SessionTargetError: If target_key() is empty, whitespace, or non-string.
        """
        key_raw: object = target.target_key()
        if not isinstance(key_raw, str) or not key_raw.strip():
            raise SessionTargetError("target_key() must return a non-empty string")
        return key_raw.strip()

    def _build_record(
        self,
        session_id: SessionId,
        target_key: str,
        origin: Literal["created", "attached"],
        token: SecretToken,
        now: datetime,
    ) -> SessionRecord:
        """Build a SessionRecord for the given origin.

        Args:
            session_id: Minted session identifier.
            target_key: Validated target key.
            origin: Either "created" or "attached".
            token: Minted per-session secret token.
            now: UTC creation timestamp.

        Returns:
            New SessionRecord with ACTIVE status.
        """
        if origin == "attached":
            return SessionRecord(
                session_id=session_id,
                status=SessionStatus.ACTIVE,
                origin="attached",
                target_key=target_key,
                created_at=now,
                schema_version=1,
                closed_at=None,
                token=token,
                capabilities=None,
                cancel_scope_id="",
            )
        return SessionRecord(
            session_id=session_id,
            status=SessionStatus.ACTIVE,
            origin="created",
            target_key=target_key,
            created_at=now,
            schema_version=1,
            closed_at=None,
            token=token,
            capabilities=None,
            cancel_scope_id="",
        )

    def create(
        self, target: SessionTarget, timing: OperationTiming | None = None
    ) -> SessionId:
        """Create and register a new session against a target.

        Args:
            target: Session target to register.
            timing: Optional operation timing contract.

        Returns:
            New opaque SessionId.
        """
        _ = timing
        valid_key = self._validate_target(target)
        session_id = SessionId(self._id_source())
        token = self._token_source()
        now = datetime.now(timezone.utc)
        record = self._build_record(session_id, valid_key, "created", token, now)
        self._sessions[session_id] = record
        self._resources[session_id] = []
        self._targets[session_id] = target
        self._ledgers[session_id] = ResourceLedger()
        self._cancel_callbacks[session_id] = []
        self._in_flight_tasks[session_id] = set()
        return session_id

    def attach(
        self, target: SessionTarget, timing: OperationTiming | None = None
    ) -> SessionId:
        """Attach and register an existing target.

        Args:
            target: Session target to attach.
            timing: Optional operation timing contract.

        Returns:
            New opaque SessionId.
        """
        _ = timing
        valid_key = self._validate_target(target)
        session_id = SessionId(self._id_source())
        token = self._token_source()
        now = datetime.now(timezone.utc)
        record = self._build_record(session_id, valid_key, "attached", token, now)
        self._sessions[session_id] = record
        self._resources[session_id] = []
        self._targets[session_id] = target
        self._ledgers[session_id] = ResourceLedger()
        self._cancel_callbacks[session_id] = []
        self._in_flight_tasks[session_id] = set()
        return session_id

    def cancel(self, session_id: SessionId) -> None:
        """Idempotently cancel the session's cancel scope.

        Args:
            session_id: Session identifier to cancel.

        Raises:
            SessionNotFoundError: If the session ID is unknown.
        """
        if session_id not in self._sessions:
            raise SessionNotFoundError(str(session_id))
        record = self._sessions[session_id]
        if record.status == SessionStatus.CLOSED:
            return
        if record.status == SessionStatus.ACTIVE:
            self._sessions[session_id] = SessionRecord(
                session_id=record.session_id,
                status=SessionStatus.CANCELLING,
                origin=record.origin,
                target_key=record.target_key,
                created_at=record.created_at,
                schema_version=record.schema_version,
                closed_at=record.closed_at,
                token=record.token,
                capabilities=record.capabilities,
                cancel_scope_id=record.cancel_scope_id,
                extra=dict(record.extra),
            )
        for callback in list(self._cancel_callbacks.get(session_id, [])):
            try:
                callback()
            except Exception:
                continue
        for task in list(self._in_flight_tasks.get(session_id, set())):
            try:
                if not task.done() and not task.cancelled():
                    task.cancel()
            except Exception:
                continue

    def close(self, session_id: SessionId) -> CloseReport:
        """Execute the idempotent teardown sequence and persist final state.

        Args:
            session_id: Session identifier to close.

        Returns:
            CloseReport for the teardown.

        Raises:
            SessionNotFoundError: If the session ID is unknown.
        """
        if session_id not in self._sessions:
            raise SessionNotFoundError(str(session_id))
        record = self._sessions[session_id]
        if record.status == SessionStatus.CLOSED:
            return CloseReport(
                session_id=session_id, already_closed=True, released=(), warnings=()
            )
        target = self._targets[session_id]
        ledger = self._ledgers[session_id]
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is not None and running.is_running():
            # Loop-safe fallback: drive coroutine on a fresh loop in a helper thread.
            import concurrent.futures

            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(
                    asyncio.run,
                    self._close_session_async(session_id, record, ledger, target),
                )
                report = future.result()
        else:
            report = asyncio.run(
                self._close_session_async(session_id, record, ledger, target)
            )
        # Settle foreign-loop in-flight tasks so test doubles observe done/cancelled.
        for task in list(self._in_flight_tasks.get(session_id, set())):
            try:
                if task.done() or task.cancelled():
                    continue
                task.cancel()
                try:
                    task.get_loop().run_until_complete(asyncio.sleep(0))
                except Exception:
                    continue
                if not task.done() and not task.cancelled():
                    try:
                        task.get_loop().run_until_complete(task)
                    except Exception:
                        continue
            except Exception:
                continue
        return report

    async def _close_session_async(
        self,
        session_id: SessionId,
        record: SessionRecord,
        ledger: ResourceLedger,
        target: SessionTarget,
    ) -> CloseReport:
        """Perform async steps: cancel scope, await in-flight, release ledger, release target, persist."""
        released_kinds: list[str] = []
        warnings: list[CleanupWarning] = []
        self.cancel(session_id)
        tasks = self._in_flight_tasks.get(session_id, set())
        pending_tasks = [t for t in tasks if not t.done()]
        if pending_tasks:
            timeout_s = self._close_timeout_ms / 1000.0
            try:
                _, not_done = await asyncio.wait(pending_tasks, timeout=timeout_s)
                if not_done:
                    for task in not_done:
                        try:
                            task.cancel()
                        except Exception:
                            pass
                        warnings.append(
                            CleanupWarning(
                                kind=ResourceKind.TASK,
                                handle=str(task),
                                message="In-flight task exceeded close_timeout_ms",
                            )
                        )
            except Exception as exc:
                for task in pending_tasks:
                    try:
                        task.cancel()
                    except Exception:
                        pass
                    warnings.append(
                        CleanupWarning(
                            kind=ResourceKind.TASK,
                            handle=str(task),
                            message=f"In-flight task exceeded close_timeout_ms: {exc}",
                        )
                    )
        try:
            ledger_warnings = await ledger.release_all()
            warnings.extend(ledger_warnings)
        except Exception as exc:
            warnings.append(
                CleanupWarning(
                    kind=ResourceKind.TASK, handle="ledger", message=str(exc)
                )
            )
        try:
            await target.release()
        except Exception as exc:
            warnings.append(
                CleanupWarning(
                    kind=ResourceKind.TASK,
                    handle=target.target_key(),
                    message=f"Target release failed: {exc}",
                )
            )
        closed_now = datetime.now(timezone.utc)
        closed_timestamp = (
            record.closed_at if record.closed_at is not None else closed_now
        )
        final_record = SessionRecord(
            session_id=record.session_id,
            status=SessionStatus.CLOSED,
            origin=record.origin,
            target_key=record.target_key,
            created_at=record.created_at,
            schema_version=record.schema_version,
            closed_at=closed_timestamp,
            token=record.token,
            capabilities=record.capabilities,
            cancel_scope_id=record.cancel_scope_id,
            extra=dict(record.extra),
        )
        self._sessions[session_id] = final_record
        if self._storage_manager is not None:
            relative_path = f"sessions/{session_id}.json"
            record_dict = final_record.to_dict()
            try:
                self._storage_manager.write_json(relative_path, record_dict)
            except Exception as exc:
                warnings.append(
                    CleanupWarning(
                        kind=ResourceKind.FILE_HANDLE,
                        handle=relative_path,
                        message=f"Session record persistence failed: {exc}",
                    )
                )
        return CloseReport(
            session_id=session_id,
            already_closed=False,
            released=tuple(released_kinds),
            warnings=tuple(warnings),
        )

    def list_active(self) -> list[SessionSummary]:
        """Return summary projections for all active sessions in creation order.

        Returns:
            List of SessionSummary for ACTIVE sessions; [] when empty.
        """
        summaries: list[SessionSummary] = []
        for session_id, record in self._sessions.items():
            if record.status == SessionStatus.ACTIVE:
                entries = self._resources.get(session_id, [])
                count = len(entries) if isinstance(entries, list) else 0
                summaries.append(
                    SessionSummary(
                        session_id=record.session_id,
                        status=record.status,
                        origin=record.origin,
                        target_key=record.target_key,
                        created_at=record.created_at,
                        resource_count=count,
                        schema_version=1,
                    )
                )
        return summaries

    def get(self, session_id: SessionId) -> SessionRecord:
        """Retrieve the full record for a session ID.

        Args:
            session_id: Session identifier to look up.

        Returns:
            The stored SessionRecord.

        Raises:
            SessionNotFoundError: If the session ID is unknown.
        """
        if session_id not in self._sessions:
            raise SessionNotFoundError(str(session_id))
        return self._sessions[session_id]

    def execute(
        self,
        session_id: SessionId,
        op: str,
        payload: Mapping[str, object],
        timing: OperationTiming | None = None,
    ) -> Mapping[str, object]:
        """Validate session state and dispatch an operation to its target.

        Args:
            session_id: Session identifier to operate on.
            op: Operation name.
            payload: Operation payload mapping.
            timing: Optional timing contract (accepted, unused in Sprint 2).

        Returns:
            Result mapping from the target.

        Raises:
            SessionNotFoundError: If the session ID is unknown.
            SessionClosedError: If the session is CLOSED or CANCELLING.
            TargetOperationError: Propagated unchanged from the target;
                the session stays usable.
        """
        _ = timing
        if session_id not in self._sessions:
            raise SessionNotFoundError(str(session_id))
        record = self._sessions[session_id]
        if record.status in (SessionStatus.CLOSED, SessionStatus.CANCELLING):
            raise SessionClosedError(str(session_id), record.status.value)
        target = self._targets[session_id]
        return _dispatch_target_execute(target=target, op=op, payload=payload)


def _dispatch_target_execute(
    target: SessionTarget, op: str, payload: Mapping[str, object]
) -> Mapping[str, object]:
    """Execute an async target operation via a per-call event loop.

    Args:
        target: Session target to execute against.
        op: Operation name.
        payload: Operation payload mapping.

    Returns:
        Result mapping from the target.

    Raises:
        TargetOperationError: Propagated unchanged from the target;
            the session stays usable.
    """
    # TRANSITIONAL ASYNC BRIDGE — per-call asyncio.run dispatch, Phase 2 Sprint 2;
    # OBLIGATION: Sprint 3's runtime.py AsyncRuntime MUST replace this;
    # Sprint 3 review must verify the replacement.
    return asyncio.run(target.execute(op, payload))
