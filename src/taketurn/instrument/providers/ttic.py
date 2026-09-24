"""TTIC instrumentation provider over a session-bound TticConnection.

Normalizes TTIC ``tools/*`` and ``resources/*`` responses into the frozen
M1 models with v1 fingerprints. Never imports websockets; all transport
goes through the injected connection object.

Capability learning: the provider records the resource URIs observed in
:meth:`list_resources` results. :meth:`read_resource` refuses an unadvertised
URI pre-send (TT-139) when the capability set is known — including when a
prior listing returned zero resources — so no frame is emitted for a call
that is statically known to be unadvertised.
"""

# CHANGELOG:
# - Phase 5 Sprint 3 Task 4: Created TticProvider with four-operation
#   normalization, v1 fingerprints, TT-139 pre-send refusal, isError
#   data/raise mapping, and per-instance FIFO serialization.

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any

from taketurn.errors import CapabilityNotAdvertisedError, ToolCallFailedError
from taketurn.instrument.fingerprints import fingerprint
from taketurn.instrument.models import (
    ContentBlock,
    JsonValue,
    ProviderHandshake,
    ResourceContent,
    ResourceDescriptor,
    ToolDescriptor,
    ToolResult,
)
from taketurn.models import SessionId
from taketurn.timing import Clock, SystemClock

_DEFAULT_TIMEOUT_MS: int = 5000


class TticProvider:
    """InstrumentProvider over a TTIC connection with capability learning."""

    def __init__(
        self,
        connection: Any,
        session_id: SessionId | str,
        clock: Clock | None = None,
        application_metadata: Mapping[str, Any] | None = None,
    ) -> None:
        """Store the connection, session, clock, and application metadata.

        Args:
            connection: Session-bound connection exposing ``request``.
            session_id: Owning session identifier.
            clock: Clock used for timeout measurement; defaults to SystemClock.
            application_metadata: Optional application metadata snapshot.
        """
        self._connection = connection
        self._session_id = SessionId(session_id)
        self._clock: Clock = clock if clock is not None else SystemClock()
        self._application_metadata: dict[str, Any] = (
            dict(application_metadata) if application_metadata else {}
        )
        self._lock = asyncio.Lock()
        self._closed = False
        self._known_tools: set[str] | None = None
        self._known_resources: set[str] | None = None

    async def connect(self, timeout_ms: int = _DEFAULT_TIMEOUT_MS) -> ProviderHandshake:
        """Negotiate the TTIC protocol version over the bound connection.

        Args:
            timeout_ms: Per-call timeout in milliseconds (unused; handshake is local).

        Returns:
            Handshake record identifying this provider as TTIC v1.
        """
        return ProviderHandshake(provider_kind="ttic", protocol_version="ttic/1")

    async def list_tools(self, timeout_ms: int = _DEFAULT_TIMEOUT_MS) -> tuple[ToolDescriptor, ...]:
        """List available tools normalized as ToolDescriptor instances.

        Args:
            timeout_ms: Per-call timeout in milliseconds.

        Returns:
            Normalized tool descriptors with v1 fingerprints.
        """
        async with self._lock:
            response = await self._connection.request(
                "tools/list", {"sessionId": str(self._session_id)}, timeout_ms
            )
        raw_tools: Any = response.get("tools", [])
        if raw_tools is None:
            raw_tools = []
        out: list[ToolDescriptor] = []
        for entry in raw_tools:
            if not isinstance(entry, Mapping):
                continue
            name = str(entry.get("name", ""))
            schema = entry.get("inputSchema", entry.get("input_schema", {}))
            if not isinstance(schema, dict):
                schema = {}
            description = entry.get("description", None)
            if description is not None and not isinstance(description, str):
                description = str(description)
            # IMPLEMENTATION DECISION: provisional-descriptor fingerprint pattern.
            # Rationale: frozen v1 fingerprinter hashes only name+inputSchema, so
            # hash a provisional descriptor then rebuild with the digest, exactly
            # as McpProvider does. Alternatives: hand-rolled sha256 (duplicates
            # frozen logic, risks ADR-507 drift) — rejected.
            provisional = ToolDescriptor(
                name=name,
                input_schema=dict(schema),
                fingerprint="",
                description=description,
            )
            digest = fingerprint(provisional)
            out.append(
                ToolDescriptor(
                    name=provisional.name,
                    input_schema=provisional.input_schema,
                    fingerprint=digest,
                    description=provisional.description,
                )
            )
        self._known_tools = {tool.name for tool in out}
        return tuple(out)

    async def call_tool(
        self,
        name: str,
        arguments: Mapping[str, JsonValue],
        timeout_ms: int = _DEFAULT_TIMEOUT_MS,
        raise_on_error: bool = False,
    ) -> ToolResult:
        """Invoke a tool by name with arguments.

        Args:
            name: Tool name to invoke.
            arguments: JSON-compatible tool arguments.
            timeout_ms: Per-call timeout in milliseconds.
            raise_on_error: Convert is_error=True into ToolCallFailedError (TT-138).

        Returns:
            Normalized tool result; isError is surfaced as data by default.

        Raises:
            ToolCallFailedError: is_error response with raise_on_error=True (TT-138).
        """
        async with self._lock:
            response = await self._connection.request(
                "tools/call",
                {"sessionId": str(self._session_id), "name": name, "arguments": dict(arguments)},
                timeout_ms,
            )
        raw_content: Any = response.get("content", [])
        if raw_content is None:
            raw_content = []
        blocks: list[ContentBlock] = []
        for item in raw_content:
            if (
                isinstance(item, Mapping)
                and item.get("type") == "text"
                and isinstance(item.get("text"), str)
            ):
                blocks.append(ContentBlock(text=str(item["text"])))
        structured_raw = response.get("structured", response.get("structuredContent", None))
        structured: dict[str, JsonValue] | None = (
            structured_raw if isinstance(structured_raw, dict) else None
        )
        is_error = bool(response.get("isError", response.get("is_error", False)))
        result = ToolResult(content=tuple(blocks), structured=structured, is_error=is_error)
        if is_error and raise_on_error:
            failure_text = " ".join(block.text for block in blocks) or "Tool execution failed"
            raise ToolCallFailedError(tool_name=name, content=failure_text, is_error=True)
        return result

    async def list_resources(
        self, timeout_ms: int = _DEFAULT_TIMEOUT_MS
    ) -> tuple[ResourceDescriptor, ...]:
        """List available resources normalized as ResourceDescriptor instances.

        Args:
            timeout_ms: Per-call timeout in milliseconds.

        Returns:
            Normalized resource descriptors with v1 fingerprints.
        """
        async with self._lock:
            response = await self._connection.request(
                "resources/list", {"sessionId": str(self._session_id)}, timeout_ms
            )
        raw_items: Any = response.get("resources", [])
        if raw_items is None:
            raw_items = []
        out: list[ResourceDescriptor] = []
        for entry in raw_items:
            if not isinstance(entry, Mapping):
                continue
            uri = str(entry.get("uri", ""))
            res_name = str(entry.get("name", uri))
            mime_type = entry.get("mimeType", entry.get("mime_type", None))
            if mime_type is not None and not isinstance(mime_type, str):
                mime_type = str(mime_type)
            provisional = ResourceDescriptor(
                uri=uri,
                name=res_name,
                fingerprint="",
                mime_type=mime_type,
            )
            digest = fingerprint(provisional)
            out.append(
                ResourceDescriptor(
                    uri=provisional.uri,
                    name=provisional.name,
                    fingerprint=digest,
                    mime_type=provisional.mime_type,
                )
            )
        self._known_resources = {res.uri for res in out}
        return tuple(out)

    async def read_resource(
        self, uri: str, timeout_ms: int = _DEFAULT_TIMEOUT_MS
    ) -> ResourceContent:
        """Read textual resource content for uri.

        Args:
            uri: Resource URI to read.
            timeout_ms: Per-call timeout in milliseconds.

        Returns:
            Normalized resource content.

        Raises:
            CapabilityNotAdvertisedError: URI not in the learned capability set (TT-139).
        """
        known = self._known_resources
        if known is not None and uri not in known:
            raise CapabilityNotAdvertisedError(
                capability="resources", provider="ttic", operation="read_resource"
            )
        async with self._lock:
            response = await self._connection.request(
                "resources/read", {"sessionId": str(self._session_id), "uri": uri}, timeout_ms
            )
        contents: Any = response.get("contents", [])
        if not contents:
            return ResourceContent(uri=uri, text="", mime_type=None)
        first = contents[0] if isinstance(contents[0], Mapping) else {}
        text = first.get("text", "")
        mime_type = first.get("mimeType", first.get("mime_type", None))
        return ResourceContent(
            uri=uri,
            text=str(text) if isinstance(text, str) else "",
            mime_type=mime_type if isinstance(mime_type, str) else None,
        )

    async def close(self) -> None:
        """Idempotent provider disconnect and resource cleanup.

        Never raises.
        """
        if self._closed:
            return
        self._closed = True
        close_fn = getattr(self._connection, "close", None)
        if callable(close_fn):
            try:
                await close_fn()
            except Exception:
                pass
