"""Instrumentation provider boundary contract (Phase 5 Sprint 1 Task 2)."""

# CHANGELOG:
# - Phase 5 Sprint 1 Task 2: Created InstrumentProvider protocol (connect,
#   list_tools, call_tool, list_resources, read_resource, close).

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol, runtime_checkable

from taketurn.instrument.models import (
    JsonValue,
    ProviderHandshake,
    ResourceContent,
    ResourceDescriptor,
    ToolDescriptor,
    ToolResult,
)


@runtime_checkable
class InstrumentProvider(Protocol):
    """Async boundary contract for all instrumentation providers."""

    async def connect(self, timeout_ms: int) -> ProviderHandshake:
        """Connect to provider and negotiate protocol version.

        Args:
            timeout_ms: Per-call timeout in milliseconds.

        Returns:
            ProviderHandshake negotiated with the provider.
        """
        ...

    async def list_tools(self, timeout_ms: int) -> tuple[ToolDescriptor, ...]:
        """List available tools normalized as ToolDescriptor instances.

        Args:
            timeout_ms: Per-call timeout in milliseconds.

        Returns:
            Tuple of normalized tool descriptors.
        """
        ...

    async def call_tool(
        self, name: str, arguments: Mapping[str, JsonValue], timeout_ms: int
    ) -> ToolResult:
        """Invoke tool by name with arguments.

        Args:
            name: Tool name to invoke.
            arguments: JSON-compatible tool arguments.
            timeout_ms: Per-call timeout in milliseconds.

        Returns:
            ToolResult for the call (is_error True on tool error).
        """
        ...

    async def list_resources(self, timeout_ms: int) -> tuple[ResourceDescriptor, ...]:
        """List available resources normalized as ResourceDescriptor instances.

        Args:
            timeout_ms: Per-call timeout in milliseconds.

        Returns:
            Tuple of normalized resource descriptors.
        """
        ...

    async def read_resource(self, uri: str, timeout_ms: int) -> ResourceContent:
        """Read textual resource content for uri.

        Args:
            uri: Resource URI to read.
            timeout_ms: Per-call timeout in milliseconds.

        Returns:
            Normalized resource content.
        """
        ...

    async def close(self) -> None:
        """Idempotent provider disconnect and resource cleanup.

        Never raises.
        """
        ...
