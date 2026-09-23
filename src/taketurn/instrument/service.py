"""Instrument binding registry and service shell (Phase 5 Sprint 1 Task 5)."""

# CHANGELOG:
# - Phase 5 Sprint 1 Task 5: Created InstrumentService shell with
#   InstrumentBindingRegistry and default-path TT-132 refusal.
# - Phase 5 Sprint 2: InstrumentService McpProvider attach/operations wiring added (M2).

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Union

from taketurn.concurrency import ConcurrencyCoordinator
from taketurn.errors import (
    InstrumentUnavailableError,
    ProtocolVersionUnsupportedError,
    SessionClosedError,
    ToolCallFailedError,
)
from taketurn.instrument.models import (
    JsonValue,
    McpEndpointUnion,
    ProviderHandshake,
    ResourceContent,
    ResourceDescriptor,
    ToolDescriptor,
    ToolResult,
)
from taketurn.instrument.providers.base import InstrumentProvider
from taketurn.models import ConnectionId, ResourceKind, SessionId, SessionRecord, SessionStatus
from taketurn.runtime import AsyncRuntime
from taketurn.session import SessionRegistry
from taketurn.timing import OperationTiming

_REQUIRED_REVISION: str = "2026-07-28"

InstrumentKind = Union[str, None]


@dataclass
class InstrumentBinding:
    """Active session-to-provider binding record."""

    session_id: SessionId
    kind: str
    provider: InstrumentProvider
    handshake: ProviderHandshake
    bound_at: datetime


class InstrumentBindingRegistry:
    """In-memory session-to-provider binding tracker."""

    def __init__(self) -> None:
        """Initialize empty bindings with a guard lock.

        Note: self._lock is reserved for future concurrent multi-threaded
        provider lifecycle mutations; current synchronous operations do not
        acquire the lock by design.
        """
        self._bindings: dict[SessionId, dict[str, InstrumentBinding]] = {}
        self._lock: asyncio.Lock = asyncio.Lock()

    def bind(
        self,
        session_id: SessionId,
        kind: str,
        provider: InstrumentProvider,
        handshake: ProviderHandshake,
    ) -> InstrumentBinding:
        """Register a binding, rejecting duplicates.

        Args:
            session_id: Owning session identifier.
            kind: Provider kind tag ('mcp' or 'ttic').
            provider: Provider instance to bind.
            handshake: Negotiated handshake record.

        Returns:
            The new InstrumentBinding.

        Raises:
            ValueError: If kind is invalid or a binding already exists.
        """
        if kind not in ("mcp", "ttic"):
            raise ValueError(f"kind must be 'mcp' or 'ttic', got '{kind}'")
        per_session = self._bindings.get(session_id)
        if per_session is not None and kind in per_session:
            raise ValueError(
                f"A binding of kind '{kind}' already exists for session '{session_id}'"
            )
        binding = InstrumentBinding(
            session_id=session_id,
            kind=kind,
            provider=provider,
            handshake=handshake,
            bound_at=datetime.now(timezone.utc),
        )
        if per_session is None:
            self._bindings[session_id] = {kind: binding}
        else:
            per_session[kind] = binding
        return binding

    def get(self, session_id: SessionId, kind: str | None = None) -> InstrumentBinding:
        """Return the binding for a session, inferring single bindings.

        Args:
            session_id: Owning session identifier.
            kind: Explicit kind, or None to infer a single binding.

        Returns:
            The matching InstrumentBinding.

        Raises:
            InstrumentUnavailableError: If no (matching) binding exists.
            ValueError: If kind is None and multiple bindings exist.
        """
        per_session = self._bindings.get(session_id)
        if not per_session:
            raise InstrumentUnavailableError(
                session_id=str(session_id),
                kind=kind or "any",
                reason="No instrumentation binding exists for session",
            )
        if kind is None:
            if len(per_session) == 1:
                return next(iter(per_session.values()))
            raise ValueError(
                f"Multiple bindings exist for session '{session_id}'; "
                "explicit instrument kind ('mcp' or 'ttic') is required"
            )
        binding = per_session.get(kind)
        if binding is None:
            raise InstrumentUnavailableError(
                session_id=str(session_id),
                kind=kind,
                reason=f"No '{kind}' binding exists for session",
            )
        return binding

    def remove(self, session_id: SessionId, kind: str | None = None) -> list[InstrumentBinding]:
        """Remove bindings for a session.

        Args:
            session_id: Owning session identifier.
            kind: Explicit kind, or None to remove all.

        Returns:
            Removed bindings, or [] when none existed.
        """
        per_session = self._bindings.get(session_id)
        if per_session is None:
            return []
        if kind is None:
            removed = list(per_session.values())
            del self._bindings[session_id]
            return removed
        binding = per_session.pop(kind, None)
        if binding is None:
            return []
        if not per_session:
            del self._bindings[session_id]
        return [binding]

    def has_binding(self, session_id: SessionId, kind: str | None = None) -> bool:
        """Return True when a (matching) binding exists.

        Args:
            session_id: Owning session identifier.
            kind: Explicit kind, or None for any binding.

        Returns:
            True when the binding exists.
        """
        per_session = self._bindings.get(session_id)
        if per_session is None:
            return False
        if kind is None:
            return len(per_session) > 0
        return kind in per_session


class InstrumentService:
    """Central instrumentation service over session substrate."""

    def __init__(
        self,
        sessions: SessionRegistry,
        coordinator: ConcurrencyCoordinator,
        runtime: AsyncRuntime,
        binding_registry: InstrumentBindingRegistry | None = None,
    ) -> None:
        """Store substrate handles and the binding registry.

        Args:
            sessions: Session routing authority.
            coordinator: Concurrency coordinator for FIFO locks.
            runtime: Async runtime (stored for symmetry; service methods are async).
            binding_registry: Optional registry; fresh instance when None.
        """
        self._sessions = sessions
        self._coordinator = coordinator
        self._runtime = runtime
        self.bindings: InstrumentBindingRegistry = (
            binding_registry if binding_registry is not None else InstrumentBindingRegistry()
        )

    def _validate_session(self, session_id: SessionId | str) -> SessionRecord:
        """Validate a session, propagating TT-080/TT-081.

        Args:
            session_id: Session identifier to validate.

        Returns:
            The stored SessionRecord.

        Raises:
            SessionNotFoundError: If the session ID is unknown.
            SessionClosedError: If the session is CLOSED or CANCELLING.
        """
        sid = SessionId(str(session_id))
        record = self._sessions.get(sid)
        if record.status in (SessionStatus.CLOSED, SessionStatus.CANCELLING):
            raise SessionClosedError(str(sid), record.status.value)
        return record

    async def attach_mcp(
        self,
        session_id: SessionId | str,
        endpoint: McpEndpointUnion | ConnectionId | None = None,
        provider: InstrumentProvider | None = None,
        timeout_ms: int = 5000,
    ) -> ProviderHandshake:
        """Attach an MCP provider to a session with revision enforcement.

        Args:
            session_id: Session to instrument.
            endpoint: Optional endpoint value (requires an explicit provider in Sprint 1).
            provider: Explicit provider instance.
            timeout_ms: Per-call timeout in milliseconds.

        Returns:
            The negotiated ProviderHandshake.

        Raises:
            ProtocolVersionUnsupportedError: On default path, endpoint-without-provider,
                or unsupported negotiated revision.
            ValueError: If an MCP binding already exists.
        """
        record = self._validate_session(session_id)
        sid = record.session_id
        if provider is None and endpoint is None:
            raise ProtocolVersionUnsupportedError(
                provider="mcp", offered="none", required=_REQUIRED_REVISION
            )
        if provider is None:
            raise ProtocolVersionUnsupportedError(
                provider="mcp", offered="unsupported_default", required=_REQUIRED_REVISION
            )
        if self.bindings.has_binding(sid, "mcp"):
            raise ValueError(f"An MCP instrument binding already exists for session '{sid}'")
        lock_key = "instrument:" + str(sid) + ":mcp"
        async with self._coordinator.target_lock(lock_key):
            handshake = await provider.connect(timeout_ms)
            if handshake.protocol_version != _REQUIRED_REVISION:
                await provider.close()
                raise ProtocolVersionUnsupportedError(
                    provider="mcp", offered=handshake.protocol_version, required=_REQUIRED_REVISION
                )
            self.bindings.bind(sid, "mcp", provider, handshake)
            try:
                ledger = self._sessions._ledgers.get(sid)
                if ledger is not None:
                    ledger.register(
                        ResourceKind.CONNECTION, f"instrument:mcp:{sid}", provider.close
                    )
            except Exception:
                pass
            return handshake

    async def list_tools(
        self,
        session_id: SessionId | str,
        instrument: str | None = None,
        timeout_ms: int = 5000,
    ) -> tuple[ToolDescriptor, ...]:
        """List tools through the bound provider under the per-binding FIFO lock."""
        record = self._validate_session(session_id)
        sid = record.session_id
        binding = self.bindings.get(sid, instrument)
        lock_key = "instrument:" + str(sid) + ":" + binding.kind
        async with self._coordinator.target_lock(lock_key):
            return await binding.provider.list_tools(timeout_ms)

    async def call(
        self,
        session_id: SessionId | str,
        name: str,
        arguments: Mapping[str, JsonValue],
        instrument: str | None = None,
        timeout_ms: int = 5000,
        timing: OperationTiming | None = None,
        raise_on_error: bool = False,
    ) -> ToolResult:
        """Invoke a tool through the bound provider under the per-binding FIFO lock."""
        _ = timing
        record = self._validate_session(session_id)
        sid = record.session_id
        binding = self.bindings.get(sid, instrument)
        lock_key = "instrument:" + str(sid) + ":" + binding.kind
        async with self._coordinator.target_lock(lock_key):
            result = await binding.provider.call_tool(name, arguments, timeout_ms)
            if result.is_error and raise_on_error:
                text = result.content[0].text if result.content else "Tool call failed"
                raise ToolCallFailedError(tool_name=name, content=text)
            return result

    async def list_resources(
        self,
        session_id: SessionId | str,
        instrument: str | None = None,
        timeout_ms: int = 5000,
    ) -> tuple[ResourceDescriptor, ...]:
        """List resources through the bound provider under the per-binding FIFO lock."""
        record = self._validate_session(session_id)
        sid = record.session_id
        binding = self.bindings.get(sid, instrument)
        lock_key = "instrument:" + str(sid) + ":" + binding.kind
        async with self._coordinator.target_lock(lock_key):
            return await binding.provider.list_resources(timeout_ms)

    async def read(
        self,
        session_id: SessionId | str,
        uri: str,
        instrument: str | None = None,
        timeout_ms: int = 5000,
    ) -> ResourceContent:
        """Read a resource through the bound provider under the per-binding FIFO lock."""
        record = self._validate_session(session_id)
        sid = record.session_id
        binding = self.bindings.get(sid, instrument)
        lock_key = "instrument:" + str(sid) + ":" + binding.kind
        async with self._coordinator.target_lock(lock_key):
            return await binding.provider.read_resource(uri, timeout_ms)

    async def detach(self, session_id: SessionId | str, instrument: str | None = None) -> None:
        """Idempotently remove bindings and close providers.

        Args:
            session_id: Session to detach from.
            instrument: Explicit kind, or None to detach all.
        """
        record = self._validate_session(session_id)
        sid = record.session_id
        removed = self.bindings.remove(sid, instrument)
        for binding in removed:
            await binding.provider.close()
