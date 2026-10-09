"""Production loopback providers and default concrete provider factories (Phase 10 Sprint 2 Task 4)."""

# CHANGELOG:
# - Phase 10 Sprint 2: Structural debt remediation; no public behavior change.

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from taketurn.errors import InstrumentUnavailableError
from taketurn.instrument.models import (
    JsonValue,
    ProviderHandshake,
    ResourceContent,
    ResourceDescriptor,
    ToolDescriptor,
    ToolResult,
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


def default_mcp_provider_factory(endpoint: Any = None, **kwargs: Any) -> Any:
    """Build a production McpProvider around the given endpoint (lazy import).

    Args:
        endpoint: MCP endpoint value forwarded to McpProvider.
        kwargs: Ignored extra factory arguments for seam compatibility.

    Returns:
        A production McpProvider instance bound to the endpoint.
    """
    from taketurn.instrument.providers.mcp import McpProvider

    _ = kwargs
    return McpProvider(endpoint=endpoint)


def default_ttic_provider_factory(
    connection: Any = None, session_id: Any = None, **kwargs: Any
) -> Any:
    """Build a production TticProvider for the given connection (lazy import).

    Args:
        connection: Authenticated TTIC connection forwarded to TticProvider.
        session_id: Session the provider is bound to.
        kwargs: Ignored extra factory arguments for seam compatibility.

    Returns:
        A production TticProvider instance for the connection.
    """
    from taketurn.instrument.providers.ttic import TticProvider

    _ = kwargs
    return TticProvider(connection=connection, session_id=session_id)
