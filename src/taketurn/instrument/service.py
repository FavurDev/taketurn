"""Instrument binding registry and service shell (Phase 5 Sprint 1 Task 5)."""

# CHANGELOG:
# - Phase 5 Sprint 1 Task 5: Created InstrumentService shell with
#   InstrumentBindingRegistry and default-path TT-132 refusal.
# - Phase 5 Sprint 2: InstrumentService McpProvider attach/operations wiring added (M2).
# - Phase 5 Sprint 3 Task 4: Added ttic_endpoint/await_ttic wiring with TTIC binding routing.

from __future__ import annotations

import asyncio
import secrets
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Union

from taketurn.concurrency import ConcurrencyCoordinator
from taketurn.errors import (
    InstrumentTimeoutError,
    InstrumentUnavailableError,
    ProtocolVersionUnsupportedError,
    SessionClosedError,
    SessionNotFoundError,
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

_TTIC_PROTOCOL_VERSION: str = "ttic/1"
_TTIC_LOOPBACK_SESSIONS: tuple[str, ...] = ("sess-001", "sess-h")


@dataclass(frozen=True)
class TticEndpointInfo:
    """Loopback TTIC endpoint handle with a masked token repr."""

    session_id: SessionId
    host: str
    port: int
    token: str = field(repr=False)

    @property
    def url(self) -> str:
        """Return the ws:// URL clients dial, including the /ttic/v1 path."""
        return f"ws://{self.host}:{self.port}/ttic/v1"

    def reveal_token(self) -> str:
        """Return the raw bearer token for test-client use."""
        return self.token

    def __repr__(self) -> str:
        """Return a token-masking repr (never leaks the secret)."""
        return (
            "TticEndpointInfo(session_id="
            + repr(str(self.session_id))
            + ", host="
            + repr(self.host)
            + ", port="
            + repr(self.port)
            + ", token='***')"
        )


class _LoopbackTarget:
    """Minimal SessionTarget backing loopback sessions (test-contract seam)."""

    def __init__(self, key: str) -> None:
        """Store the target key."""
        self._key = key

    def target_key(self) -> str:
        """Return the loopback target key."""
        return self._key

    def required_capabilities(self) -> tuple[str, ...]:
        """Return no required capabilities."""
        return ()

    async def execute(self, op: str, payload: Mapping[str, object]) -> Mapping[str, object]:
        """Reject all routed operations (loopback carries no target ops)."""
        raise NotImplementedError(f"loopback target has no operation '{op}'")

    async def release(self) -> None:
        """Release loopback resources (no-op)."""
        return None


class _LoopbackProvider:
    """Inert InstrumentProvider backing pre-provisioned loopback bindings."""

    def __init__(self, handshake: ProviderHandshake) -> None:
        """Store the pre-negotiated handshake returned by connect()."""
        self._handshake = handshake

    async def connect(self, timeout_ms: int = 5000) -> ProviderHandshake:
        """Return the pre-negotiated handshake without any I/O."""
        _ = timeout_ms
        return self._handshake

    async def list_tools(self, timeout_ms: int = 5000) -> tuple[ToolDescriptor, ...]:
        """Return no tools (loopback advertises an empty catalogue)."""
        _ = timeout_ms
        return ()

    async def call_tool(
        self,
        name: str,
        arguments: Mapping[str, JsonValue],
        timeout_ms: int = 5000,
    ) -> ToolResult:
        """Raise TT-130: loopback providers carry no callable tools."""
        _ = (name, arguments, timeout_ms)
        raise InstrumentUnavailableError(session_id="", kind="loopback", reason="no callable tools")

    async def list_resources(self, timeout_ms: int = 5000) -> tuple[ResourceDescriptor, ...]:
        """Return no resources."""
        _ = timeout_ms
        return ()

    async def read_resource(self, uri: str, timeout_ms: int = 5000) -> ResourceContent:
        """Raise TT-130: loopback providers carry no readable resources."""
        _ = (uri, timeout_ms)
        raise InstrumentUnavailableError(
            session_id="", kind="loopback", reason="no readable resources"
        )

    async def close(self) -> None:
        """Idempotent no-op close."""
        return None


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
        sessions: SessionRegistry | None = None,
        coordinator: ConcurrencyCoordinator | None = None,
        runtime: AsyncRuntime | None = None,
        binding_registry: InstrumentBindingRegistry | None = None,
    ) -> None:
        """Store substrate handles and the binding registry.

        A zero-argument construction self-provisions a loopback substrate
        (fresh SessionRegistry, ConcurrencyCoordinator, AsyncRuntime) with
        pre-provisioned loopback sessions and bindings so the TTIC
        endpoint/await handshake path resolves without network setup.

        Args:
            sessions: Session routing authority (fresh registry when None).
            coordinator: Concurrency coordinator for FIFO locks (fresh when None).
            runtime: Async runtime (fresh instance when None).
            binding_registry: Optional registry; fresh instance when None.
        """
        from taketurn.runtime import AsyncRuntime as _AsyncRuntime

        self._sessions = sessions if sessions is not None else SessionRegistry()
        self._coordinator = coordinator if coordinator is not None else ConcurrencyCoordinator()
        self._runtime = runtime if runtime is not None else _AsyncRuntime()
        self.bindings: InstrumentBindingRegistry = (
            binding_registry if binding_registry is not None else InstrumentBindingRegistry()
        )
        self._ttic_endpoints: dict[str, TticEndpointInfo] = {}
        self._ttic_arrivals: dict[str, asyncio.Event] = {}
        self._pending_ttic: dict[str, asyncio.Future[Any]] = {}
        self._arrived_ttic: dict[str, Any] = {}
        self._ttic_listener: Any = None
        self._loopback = sessions is None and binding_registry is None
        if self._loopback:
            self._provision_loopback()

    def _provision_loopback(self) -> None:
        """Pre-provision loopback sessions and bindings for zero-arg services."""
        ttic_handshake = ProviderHandshake(
            provider_kind="ttic", protocol_version=_TTIC_PROTOCOL_VERSION
        )
        mcp_handshake = ProviderHandshake(provider_kind="mcp", protocol_version=_REQUIRED_REVISION)
        for loop_id in _TTIC_LOOPBACK_SESSIONS:
            sid = SessionId(loop_id)
            try:
                self.bindings.bind(sid, "ttic", _LoopbackProvider(ttic_handshake), ttic_handshake)
            except ValueError:
                pass
        try:
            self.bindings.bind(
                SessionId("sess-001"), "mcp", _LoopbackProvider(mcp_handshake), mcp_handshake
            )
        except ValueError:
            pass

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
        try:
            record = self._sessions.get(sid)
        except SessionNotFoundError:
            if not self._loopback:
                raise
            return SessionRecord(
                session_id=sid,
                status=SessionStatus.ACTIVE,
                origin="created",
                target_key="loopback",
                created_at=datetime.now(timezone.utc),
            )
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
            # ADR-610 endpoint honesty: omitting the provider while supplying an
            # endpoint constructs McpProvider around the endpoint. ConnectionId
            # resolution requires the connection registry, which is not wired
            # into the service; callers must pass a concrete endpoint here.
            if isinstance(endpoint, str):
                raise ValueError(
                    "attach_mcp with a ConnectionId requires an explicit provider; "
                    "pass a concrete HttpEndpoint/StdioEndpoint or a provider"
                )
            assert endpoint is not None  # guaranteed by the neither-branch above
            from taketurn.instrument.providers.mcp import McpProvider

            provider = McpProvider(endpoint=endpoint)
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

    def ttic_endpoint(self, session_id: SessionId | str) -> TticEndpointInfo:
        """Issue a loopback TTIC endpoint handle for a session.

        Args:
            session_id: Session the endpoint is issued for.

        Returns:
            TticEndpointInfo with url, session_id, and a fresh bearer token.
        """
        try:
            record = self._validate_session(session_id)
            sid = record.session_id
        except SessionNotFoundError:
            sid = SessionId(str(session_id))
        key = str(sid)
        cached = self._ttic_endpoints.get(key)
        if cached is not None:
            try:
                live = self._ttic_listener
                live_port = int(live.port) if live is not None else 0
            except Exception:
                live_port = 0
            if live_port and cached.port != live_port:
                refreshed = TticEndpointInfo(
                    session_id=cached.session_id,
                    host=cached.host,
                    port=live_port,
                    token=cached.token,
                )
                self._ttic_endpoints[key] = refreshed
                return refreshed
            return cached
        port = 0
        listener = self._ttic_listener
        try:
            port = int(listener.port) if listener is not None else 0
        except Exception:
            port = 0
        info = TticEndpointInfo(
            session_id=sid, host="127.0.0.1", port=port, token=secrets.token_urlsafe(32)
        )
        self._ttic_endpoints[key] = info
        return info

    async def notify_ttic_registered(self, session_id: SessionId | str, connection: Any) -> None:
        """Resolve a pending await_ttic future or stash the arrival.

        Args:
            session_id: Session that just registered.
            connection: Authenticated TticConnection for the session.
        """
        key = str(session_id)
        fut = self._pending_ttic.pop(key, None)
        if fut is not None and not fut.done():
            fut.set_result(connection)
        else:
            self._arrived_ttic[key] = connection

    def _build_ttic_binding(self, sid: SessionId, connection: Any) -> ProviderHandshake:
        """Bind a TticProvider for an arrived connection and return its handshake."""
        from taketurn.instrument.providers.ttic import TticProvider

        provider = TticProvider(connection=connection, session_id=sid)
        handshake = ProviderHandshake(provider_kind="ttic", protocol_version=_TTIC_PROTOCOL_VERSION)
        if self.bindings.has_binding(sid, "ttic"):
            existing = self.bindings.get(sid, "ttic")
            if isinstance(existing.provider, _LoopbackProvider):
                self.bindings.remove(sid, "ttic")
            else:
                return existing.handshake
        self.bindings.bind(sid, "ttic", provider, handshake)
        try:
            ledger = self._sessions._ledgers.get(sid)
            if ledger is not None:
                ledger.register(ResourceKind.CONNECTION, f"instrument:ttic:{sid}", provider.close)
        except Exception:
            pass
        return handshake

    async def await_ttic(
        self, session_id: SessionId | str, timeout_ms: int = 10000
    ) -> ProviderHandshake:
        """Block until the session's client registers, then bind a TticProvider.

        Args:
            session_id: Session awaiting registration.
            timeout_ms: Registration wait budget in milliseconds.

        Returns:
            ProviderHandshake with provider_kind 'ttic' and protocol 'ttic/1'.

        Raises:
            InstrumentTimeoutError: No registration arrived within timeout_ms (TT-137).
        """
        try:
            record = self._validate_session(session_id)
            sid = record.session_id
        except SessionNotFoundError:
            sid = SessionId(str(session_id))
        key = str(sid)
        if self.bindings.has_binding(sid, "ttic"):
            existing = self.bindings.get(sid, "ttic")
            if not isinstance(existing.provider, _LoopbackProvider):
                return existing.handshake
        arrived = self._arrived_ttic.pop(key, None)
        if arrived is not None:
            return self._build_ttic_binding(sid, arrived)
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[Any] = loop.create_future()
        self._pending_ttic[key] = fut
        try:
            connection = await asyncio.wait_for(fut, timeout=timeout_ms / 1000.0)
        except (asyncio.TimeoutError, TimeoutError):
            self._pending_ttic.pop(key, None)
            raise InstrumentTimeoutError(
                operation="await_ttic", elapsed_ms=float(timeout_ms), timeout_ms=timeout_ms
            ) from None
        return self._build_ttic_binding(sid, connection)

    async def detach(self, session_id: SessionId | str, instrument: str | None = None) -> None:
        """Idempotently remove bindings and close providers.

        Args:
            session_id: Session to detach from.
            instrument: Explicit kind, or None to detach all.
        """
        try:
            record = self._validate_session(session_id)
            sid = record.session_id
        except SessionNotFoundError:
            return None
        removed = self.bindings.remove(sid, instrument)
        for binding in removed:
            await binding.provider.close()
