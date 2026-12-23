"""Synchronous instrument namespace for MCP and TTIC providers.

Extracted from taketurn.__init__.py. Exposes InstrumentFacade with the
MCP verbs (attach_mcp, list_tools, call, list_resources, read, detach)
and the TTIC verbs (ttic_endpoint, await_ttic, start_ttic_listener).
"""

# CHANGELOG:
# - Phase 10 Sprint 2: Structural debt remediation; no public behavior change.

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from collections.abc import Mapping
from taketurn.errors import InstrumentUnavailableError
from taketurn.models import OperationTiming, SessionId

if TYPE_CHECKING:
    from taketurn import TticListenerHandle
    from taketurn.instrument.models import ProviderHandshake
    from taketurn.instrument.service import TticEndpointInfo


class InstrumentFacade:
    """Synchronous instrument namespace bridging to InstrumentService."""

    def __init__(self, taketurn: Any) -> None:
        """Bind the facade to its owning TakeTurn composition root.

        Wires the default production provider factories (mcp, ttic) into
        InstrumentService as the composition root (ADR-002).

        Args:
            taketurn: Owning facade providing sessions, coordinator, and runtime.
        """
        from taketurn.instrument.loopback import default_mcp_provider_factory
        from taketurn.instrument.loopback import default_ttic_provider_factory
        from taketurn.instrument.service import InstrumentService

        self._tt = taketurn
        self._service = InstrumentService(
            sessions=taketurn._sessions,
            coordinator=taketurn._coordinator,
            runtime=taketurn._runtime,
            providers={"mcp": default_mcp_provider_factory, "ttic": default_ttic_provider_factory},
        )
        self._ttic_handle: TticListenerHandle | None = None

    def attach_mcp(
        self,
        session_id: SessionId | str,
        endpoint: Any = None,
        provider: Any = None,
        timeout_ms: int = 5000,
        *,
        connection: str | None = None,
    ) -> Any:
        """Attach an MCP provider to a session.

        Args:
            session_id: Session to instrument.
            endpoint: Accepted types: None, str URL, or dict/ConnectionDefinition.
            provider: Accepted types: None or InstrumentProvider instance.
            timeout_ms: Per-call timeout in milliseconds.
            connection: Registered connection name or id to resolve via the
                ConnectionRegistry into an endpoint. Ignored unless endpoint
                is None.

        Omitting provider/endpoint on an unsupported runtime triggers TT-090 refusal.

        Returns:
            The negotiated ProviderHandshake.

        Raises:
            ConnectionNotFoundError: If the named connection is unknown (TT-100).
        """
        resolved_endpoint = endpoint
        if connection is not None and resolved_endpoint is None:
            from taketurn.errors import ConnectionNotFoundError
            from taketurn.instrument.models import McpEndpoint
            from taketurn.models import ConnectionId

            try:
                definition = self._tt._connections.get(ConnectionId(connection))
            except ConnectionNotFoundError:
                definition = self._tt._connections.get_by_name(connection)
            resolved_endpoint = McpEndpoint.from_definition(definition)
        return self._tt._runtime.run(
            self._service.attach_mcp(
                session_id,
                endpoint=resolved_endpoint,
                provider=provider,
                timeout_ms=timeout_ms,
            )
        )

    def list_tools(
        self,
        session_id: SessionId | str,
        instrument: str | None = None,
        timeout_ms: int = 5000,
    ) -> Any:
        """List tools through the bound provider.

        Args:
            session_id: Session whose tools to list.
            instrument: Explicit kind, or None to infer.
            timeout_ms: Per-call timeout in milliseconds.

        Returns:
            Tuple of normalized tool descriptors.
        """
        return self._tt._runtime.run(
            self._service.list_tools(session_id, instrument=instrument, timeout_ms=timeout_ms)
        )

    def call(
        self,
        session_id: SessionId | str,
        name: str,
        arguments: Mapping[str, object] | None = None,
        instrument: str | None = None,
        timeout_ms: int = 5000,
        timing: OperationTiming | None = None,
        raise_on_error: bool = False,
    ) -> Any:
        """Invoke a tool through the bound provider.

        Args:
            session_id: Session owning the binding.
            name: Tool name to invoke.
            arguments: JSON-compatible tool arguments.
            instrument: Explicit kind, or None to infer.
            timeout_ms: Per-call timeout in milliseconds.
            timing: Optional operation timing contract.
            raise_on_error: When True, raise ToolCallFailedError on tool error.

        Returns:
            Normalized ToolResult.
        """
        args: Mapping[str, object] = arguments if arguments is not None else {}
        return self._tt._runtime.run(
            self._service.call(
                session_id,
                name,
                args,  # type: ignore[arg-type]
                instrument=instrument,
                timeout_ms=timeout_ms,
                timing=timing,
                raise_on_error=raise_on_error,
            )
        )

    def list_resources(
        self,
        session_id: SessionId | str,
        instrument: str | None = None,
        timeout_ms: int = 5000,
    ) -> Any:
        """List resources through the bound provider.

        Args:
            session_id: Session whose resources to list.
            instrument: Explicit kind, or None to infer.
            timeout_ms: Per-call timeout in milliseconds.

        Returns:
            Tuple of normalized resource descriptors.
        """
        return self._tt._runtime.run(
            self._service.list_resources(session_id, instrument=instrument, timeout_ms=timeout_ms)
        )

    def read(
        self,
        session_id: SessionId | str,
        uri: str,
        instrument: str | None = None,
        timeout_ms: int = 5000,
    ) -> Any:
        """Read a resource through the bound provider.

        Args:
            session_id: Session owning the binding.
            uri: Resource URI to read.
            instrument: Explicit kind, or None to infer.
            timeout_ms: Per-call timeout in milliseconds.

        Returns:
            Normalized ResourceContent.
        """
        return self._tt._runtime.run(
            self._service.read(session_id, uri=uri, instrument=instrument, timeout_ms=timeout_ms)
        )

    def detach(self, session_id: SessionId | str, instrument: str | None = None) -> None:
        """Idempotently detach bindings and close providers.

        Args:
            session_id: Session to detach from.
            instrument: Explicit kind, or None to detach all.
        """
        self._tt._runtime.run(self._service.detach(session_id, instrument=instrument))

    def ttic_endpoint(self, session_id: SessionId | str) -> TticEndpointInfo:
        """Issue a loopback TTIC endpoint handle for a session.

        Args:
            session_id: Session the endpoint is issued for.

        Returns:
            TticEndpointInfo with url, session_id, and a fresh bearer token.
        """
        return self._service.ttic_endpoint(session_id)

    def await_ttic(
        self,
        session_id: SessionId | str,
        timeout_ms: int = 10000,
        *,
        bind_to: SessionId | str | None = None,
    ) -> ProviderHandshake:
        """Block until the session's client registers, then bind a TticProvider.

        Args:
            session_id: Session awaiting registration.
            timeout_ms: Registration wait budget in milliseconds.
            bind_to: Optional target session to attach the resulting TTIC binding to
                (defaults to ``session_id``).

        Returns:
            ProviderHandshake with provider_kind 'ttic' and protocol 'ttic/1'.
        """
        return cast(
            "ProviderHandshake",
            self._tt._runtime.run(
                self._service.await_ttic(session_id, timeout_ms=timeout_ms, bind_to=bind_to)
            ),
        )

    def start_ttic_listener(self, *, host: str = "127.0.0.1", port: int = 0) -> TticListenerHandle:
        """Start (or return the already-running) TTIC loopback listener.

        Args:
            host: Bind host; must be loopback (TT-131 otherwise).
            port: Bind port; 0 selects an ephemeral port.

        Returns:
            A TticListenerHandle; the same instance on repeated calls.

        Raises:
            EndpointPolicyError: If host is non-loopback (TT-131).
            InstrumentUnavailableError: If websockets is missing (TT-130).
        """
        cached = self._ttic_handle
        if cached is not None:
            return cached
        try:
            from taketurn.instrument.ttic.listener import TticListener
        except ImportError as exc:
            raise InstrumentUnavailableError(
                session_id="",
                kind="ttic",
                endpoint=f"ws://{host}:{port}/ttic/v1",
                reason=f"TTIC listener requires the optional websockets dependency ({exc})",
            ) from exc
        listener = TticListener(service=self._service, host=host, port=port)
        self._tt._runtime.run(listener.start())
        bound_port = int(listener.port)

        def _stop() -> None:
            if self._ttic_handle is None:
                return
            self._ttic_handle = None
            try:
                self._tt._runtime.run(listener.stop())
            except Exception:
                pass

        from taketurn import TticListenerHandle as _TticListenerHandle

        handle = _TticListenerHandle(
            url=f"ws://{host}:{bound_port}/ttic/v1",
            port=bound_port,
            _stop_fn=_stop,
        )
        self._ttic_handle = handle
        return handle
