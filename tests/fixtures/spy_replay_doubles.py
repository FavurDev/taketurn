"""Spy doubles for Phase 7 Sprint 3 Task 4 replay tests.

Async protocol-conforming doubles: SpyInstrumentationProvider implements the
InstrumentProvider boundary (connect/list_tools/call_tool/list_resources/
read_resource/close) returning real ToolDescriptor/ResourceDescriptor records
with fingerprints computed by the frozen v1 fingerprinter, so
build_live_session_view exercises the real discovery path. Schemas are mutable
per-instance so drift tests can mutate the spy (never global state).
"""

from __future__ import annotations

import contextlib
from collections.abc import Mapping
from typing import Any

from taketurn.concurrency import ConcurrencyCoordinator
from taketurn.instrument.fingerprints import fingerprint
from taketurn.instrument.models import (
    JsonValue,
    ProviderHandshake,
    ResourceContent,
    ResourceDescriptor,
    ToolDescriptor,
    ToolResult,
)

_MCP_REVISION = "2026-07-28"
_TTIC_PROTOCOL = "ttic/1"

_ECHO_SCHEMA_V1: dict[str, JsonValue] = {
    "type": "object",
    "properties": {"text": {"type": "string"}},
    "required": ["text"],
}
_ADD_SCHEMA_V1: dict[str, JsonValue] = {
    "type": "object",
    "properties": {"a": {"type": "number"}, "b": {"type": "number"}},
    "required": ["a", "b"],
}


class SpyWindowAdapter:
    """In-memory window adapter tracking input dispatch calls."""

    def __init__(self) -> None:
        """Initialize empty dispatch tracking state."""
        self.dispatch_events: list[str] = []
        self.input_count: int = 0

    def dispatch(self, event_name: str, payload: dict[str, Any]) -> None:
        """Record one input dispatch event.

        Args:
            event_name: Input event name.
            payload: Event payload (recorded by name only).
        """
        self.dispatch_events.append(event_name)
        self.input_count += 1

    def assert_zero_inputs(self) -> None:
        """Assert no input dispatch occurred."""
        assert self.input_count == 0, f"expected 0 inputs, got {self.input_count}"
        assert len(self.dispatch_events) == 0


class SpyInstrumentationProvider:
    """Async InstrumentProvider double with mutable per-instance schemas."""

    def __init__(self, provider_type: str = "mcp", provider_name: str = "fixture") -> None:
        if provider_type not in ("mcp", "ttic"):
            raise ValueError("provider_type must be 'mcp' or 'ttic'")
        self.provider_type = provider_type
        self.provider_name = provider_name
        self.tool_schemas: dict[str, dict[str, JsonValue]] = {
            "echo": {k: v for k, v in _ECHO_SCHEMA_V1.items()},
            "add": {k: v for k, v in _ADD_SCHEMA_V1.items()},
        }
        self.resource_names: tuple[str, ...] = ("fixture://info",)
        self.list_tools_count = 0
        self.list_resources_count = 0
        self.call_tool_count = 0
        self.read_resource_count = 0
        self.call_log: list[tuple[str, str, dict[str, Any]]] = []

    @property
    def label(self) -> str:
        """Return the binding label used by the compat checker."""
        return self.provider_type + ":" + self.provider_name

    async def connect(self, timeout_ms: int = 5000) -> ProviderHandshake:
        """Negotiate the handshake with the pinned protocol revision."""
        _ = timeout_ms
        if self.provider_type == "ttic":
            return ProviderHandshake(provider_kind="ttic", protocol_version=_TTIC_PROTOCOL)
        return ProviderHandshake(provider_kind="mcp", protocol_version=_MCP_REVISION)

    def _tool_descriptors(self) -> tuple[ToolDescriptor, ...]:
        """Build current tool descriptors with live fingerprints."""
        descriptors: list[ToolDescriptor] = []
        for name in sorted(self.tool_schemas):
            schema = self.tool_schemas[name]
            provisional = ToolDescriptor(
                name=name, input_schema=dict(schema), fingerprint="sha256:pending"
            )
            digest = fingerprint(provisional)
            descriptors.append(
                ToolDescriptor(name=name, input_schema=dict(schema), fingerprint=digest)
            )
        return tuple(descriptors)

    def _resource_descriptors(self) -> tuple[ResourceDescriptor, ...]:
        """Build current resource descriptors with live fingerprints."""
        descriptors: list[ResourceDescriptor] = []
        for uri in sorted(self.resource_names):
            provisional = ResourceDescriptor(uri=uri, name=uri, fingerprint="sha256:pending")
            digest = fingerprint(provisional)
            descriptors.append(ResourceDescriptor(uri=uri, name=uri, fingerprint=digest))
        return tuple(descriptors)

    async def list_tools(self, timeout_ms: int = 5000) -> tuple[ToolDescriptor, ...]:
        """Return current tool descriptors (discovery only, no side effects)."""
        _ = timeout_ms
        self.list_tools_count += 1
        return self._tool_descriptors()

    async def list_resources(self, timeout_ms: int = 5000) -> tuple[ResourceDescriptor, ...]:
        """Return current resource descriptors (discovery only, no side effects)."""
        _ = timeout_ms
        self.list_resources_count += 1
        return self._resource_descriptors()

    async def call_tool(
        self, name: str, arguments: Mapping[str, JsonValue], timeout_ms: int = 5000
    ) -> ToolResult:
        """Record the call and return a canned ok result."""
        _ = timeout_ms
        self.call_tool_count += 1
        self.call_log.append(("call", name, dict(arguments)))
        return ToolResult()

    async def read_resource(self, uri: str, timeout_ms: int = 5000) -> ResourceContent:
        """Record the read and return canned content."""
        _ = timeout_ms
        self.read_resource_count += 1
        self.call_log.append(("read", uri, {}))
        return ResourceContent(uri=uri, text="spy-content")

    async def close(self) -> None:
        """Idempotent no-op close."""

    def set_tool_schema(self, name: str, schema: Mapping[str, JsonValue]) -> None:
        """Replace one tool's input schema (drift injection seam)."""
        self.tool_schemas[name] = dict(schema)

    def mutate_echo_schema(self) -> None:
        """Change the echo text field from string to integer (drift injection)."""
        drifted: dict[str, JsonValue] = {
            "type": "object",
            "properties": {"text": {"type": "integer"}},
            "required": ["text"],
        }
        self.tool_schemas["echo"] = drifted

    def snapshot_binding(self) -> Any:
        """Capture a BindingSnapshot of the current schemas for package seeding."""
        from taketurn.sequence.package import BindingSnapshot, SubjectFingerprint

        tools = tuple(
            SubjectFingerprint(kind="tool", name=desc.name, fingerprint=desc.fingerprint)
            for desc in self._tool_descriptors()
        )
        resources = tuple(
            SubjectFingerprint(kind="resource", name=desc.name, fingerprint=desc.fingerprint)
            for desc in self._resource_descriptors()
        )
        typed = "ttic" if self.provider_type == "ttic" else "mcp"
        return BindingSnapshot(
            label=self.label,
            provider_type=typed,  # type: ignore[arg-type]
            provider_name=self.provider_name,
            tools=tools,
            resources=resources,
        )

    def assert_zero_calls_or_reads(self) -> None:
        assert self.call_tool_count == 0, f"expected 0 tool calls, got {self.call_tool_count}"
        assert self.read_resource_count == 0
        assert len(self.call_log) == 0


class SpyStorageManager:
    """Storage double tracking write_json calls."""

    def __init__(self, underlying: Any) -> None:
        """Wrap a real storage manager with write tracking.

        Args:
            underlying: Real storage manager reads/writes delegate to.
        """
        self.underlying = underlying
        self.write_json_calls: list[str] = []
        self.delete_calls: list[str] = []

    def write_json(self, path: str, doc: dict[str, Any]) -> None:
        """Record a write then delegate to the underlying manager.

        Args:
            path: Document path written.
            doc: Document payload delegated verbatim.
        """
        self.write_json_calls.append(path)
        self.underlying.write_json(path, doc)

    def read_json(self, path: str) -> dict[str, Any]:
        """Delegate a read to the underlying manager.

        Args:
            path: Document path read.

        Returns:
            Document returned by the underlying manager.
        """
        document: dict[str, Any] = self.underlying.read_json(path)
        return document

    def list_json(self, prefix: str) -> list[str]:
        """Delegate a listing to the underlying manager.

        Args:
            prefix: Key prefix listed.

        Returns:
            Names returned by the underlying manager.
        """
        names: list[str] = self.underlying.list_json(prefix)
        return names

    def assert_zero_writes(self) -> None:
        """Assert no storage write occurred."""
        assert len(self.write_json_calls) == 0


class SpyConcurrencyCoordinator(ConcurrencyCoordinator):
    """Coordinator double counting target_lock acquisitions, delegating otherwise."""

    def __init__(self) -> None:
        super().__init__()
        self.lock_acquisitions = 0

    def target_lock(self, target_key: str) -> contextlib.AbstractAsyncContextManager[None]:
        outer = self
        inner = super().target_lock(target_key)

        @contextlib.asynccontextmanager
        async def _counting() -> Any:
            outer.lock_acquisitions += 1
            async with inner:
                yield None

        return _counting()

    def assert_never_acquired(self) -> None:
        assert self.lock_acquisitions == 0, f"expected 0 locks, got {self.lock_acquisitions}"
