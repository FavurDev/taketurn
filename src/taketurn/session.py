"""Session seam: SessionTarget protocol, ResourceLedger, and SessionRegistry.

Exports SessionTarget (target seam), ResourceEntry and ResourceLedger
(per-session cleanup ownership, ADR-207), and SessionRegistry (create/attach
birth paths with ADR-202 IDs and ADR-203 tokens).

Terminal-leaf rule: a target never calls back into SessionRegistry,
ConcurrencyCoordinator, or StorageManager. Context flows in via payload.
Never-terminate rule: release() releases TakeTurn-owned holds only; it
never kills, restarts, or closes the target itself, and is idempotent.
"""

# CHANGELOG:
# - Phase 2 Sprint 2 Task 1: Defined SessionTarget protocol (contract only).

from __future__ import annotations

import secrets
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal, Protocol, runtime_checkable

from taketurn.errors import SessionTargetError
from taketurn.models import (
    SESSION_ID_PREFIX,
    TOKEN_BYTES,
    CleanupWarning,
    OperationTiming,
    ResourceKind,
    SecretToken,
    SessionId,
    SessionRecord,
    SessionStatus,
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
    ) -> None:
        """Initialise with optional injected sources and empty instance state.

        Args:
            id_source: Generator for opaque session IDs. Defaults to ADR-202.
            token_source: Generator for per-session secret tokens. Defaults to ADR-203.
        """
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
        self._sessions: dict[SessionId, SessionRecord] = {}
        self._resources: dict[SessionId, list[object]] = {}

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
        return session_id
