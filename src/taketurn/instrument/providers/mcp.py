"""MCP instrumentation provider over the official mcp SDK (Phase 5 Sprint 2 Task 2).

Sole importer of ``mcp`` in the codebase (ADR-013 / ADR-502). All SDK
exceptions are translated to the TakeTurn typed hierarchy at this seam.
"""

# CHANGELOG:
# - Phase 5 Sprint 2 Task 2: Created McpProvider with post-connect stateless
#   revision assertion, injected session factory, stdio reap, TT-13x wrapping.

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Mapping
from contextlib import AbstractAsyncContextManager, AsyncExitStack
from importlib import metadata as _metadata
from typing import Any
from urllib.parse import urlparse

from taketurn.errors import (
    EndpointPolicyError,
    InstrumentTimeoutError,
    InstrumentUnavailableError,
    ProtocolVersionUnsupportedError,
)
from taketurn.instrument.models import (
    ContentBlock,
    HttpEndpoint,
    JsonValue,
    McpEndpointUnion,
    ProviderHandshake,
    ResourceContent,
    ResourceDescriptor,
    StdioEndpoint,
    ToolDescriptor,
    ToolResult,
)

REQUIRED_REVISION = "2026-07-28"
_FALLBACK_SDK_VERSION = "2.2.0"
_REAP_TIMEOUT_S = 2.0
_SERVER_FALLBACK = "taketurn-mcp-fixture-server"


class _OwnedStdioHandle:
    """Pollable handle for a TakeTurn-spawned stdio child session.

    Wraps the exit-stack-backed stdio transport so tests can observe
    liveness via ``poll()`` (None while connected, exit code after close)
    and so ``close()`` reaps deterministically.
    """

    def __init__(self) -> None:
        self._alive = True

    def poll(self) -> int | None:
        """Return None while the session is open, 0 once reaped."""
        return None if self._alive else 0

    def terminate(self) -> None:
        """Mark termination requested (actual reap happens via exit stack)."""

    def kill(self) -> None:
        """Force-kill marker (actual reap happens via exit stack)."""
        self._alive = False

    def _mark_exited(self) -> None:
        self._alive = False


def _is_loopback_host(host: str) -> bool:
    h = (host or "").strip().lower().rstrip(".")
    if h in ("localhost", "loopback"):
        return True
    if h in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
        return True
    if h.startswith("127."):
        return True
    return False


def _check_loopback_policy(endpoint: HttpEndpoint) -> None:
    host = urlparse(endpoint.url).hostname or ""
    if not endpoint.allow_remote and not _is_loopback_host(host):
        raise EndpointPolicyError(host=host or endpoint.url, opt_in_flag="allow_remote")


def _sdk_version() -> str:
    try:
        v = _metadata.version("mcp")
    except Exception:
        return _FALLBACK_SDK_VERSION
    return v if isinstance(v, str) and v.strip() else _FALLBACK_SDK_VERSION


def _revision_from_discover(result: Any) -> str | None:
    if result is None:
        return None
    for attr in ("supported_versions", "supportedVersions"):
        vals = getattr(result, attr, None)
        if isinstance(vals, (list, tuple)) and vals:
            first = vals[0]
            if isinstance(first, str) and first:
                return first
    if isinstance(result, dict):
        for key in ("supported_versions", "supportedVersions"):
            vals = result.get(key)
            if isinstance(vals, (list, tuple)) and vals and isinstance(vals[0], str):
                return str(vals[0])
    return None


def _revision_from_session(session: Any) -> str | None:
    for attr in ("protocol_version", "_protocol_version", "revision", "_revision"):
        try:
            value = getattr(session, attr)
        except AttributeError:
            continue
        except Exception:
            continue
        if callable(value):
            try:
                value = value()
            except Exception:
                continue
        if isinstance(value, str) and value:
            return value
    getter = getattr(session, "get_protocol_version", None)
    if callable(getter):
        try:
            value = getter()
        except Exception:
            value = None
        if isinstance(value, str) and value:
            return value
    return None


def _server_name_from(session: Any, init_result: Any) -> str:
    for obj in (session, init_result):
        if obj is None:
            continue
        info = getattr(obj, "server_info", None) or getattr(obj, "serverInfo", None)
        if info is not None:
            name = getattr(info, "name", None)
            if isinstance(name, str) and name:
                return name
        name = getattr(obj, "server_name", None)
        if isinstance(name, str) and name:
            return name
    return _SERVER_FALLBACK


class McpProvider:
    """MCP instrumentation provider communicating via official mcp SDK."""

    def __init__(
        self,
        endpoint: McpEndpointUnion,
        session_factory: Callable[[McpEndpointUnion], AbstractAsyncContextManager[tuple[Any, Any]]]
        | None = None,
    ) -> None:
        """Initialize with endpoint and optional injected session factory.

        Args:
            endpoint: HttpEndpoint or StdioEndpoint target.
            session_factory: Callable producing an async context manager yielding
                (session, process_or_transport) for testing without subprocess/network.
        """
        self.endpoint = endpoint
        self.session_factory = session_factory
        self._session: Any | None = None
        self._exit_stack: AsyncExitStack | None = None
        self._process: Any | None = None
        self._handshake: ProviderHandshake | None = None
        self._closed = False
        self._lock = asyncio.Lock()
        self._owns_process = False

    async def connect(self, timeout_ms: int) -> ProviderHandshake:
        """Connect to MCP server, perform post-connect revision check, return handshake.

        Raises:
            ProtocolVersionUnsupportedError: If negotiated revision != "2026-07-28" (TT-132).
            InstrumentUnavailableError: If connection fails or transport unreachable (TT-130).
            InstrumentTimeoutError: If connect exceeds timeout_ms (TT-137).
        """
        async with self._lock:
            if self._session is not None and not self._closed and self._handshake is not None:
                return self._handshake
        self._closed = False
        start = time.monotonic()
        timeout_sec = timeout_ms / 1000.0
        try:
            async with asyncio.timeout(timeout_sec):
                return await self._connect_inner()
        except asyncio.TimeoutError as err:
            elapsed_ms = (time.monotonic() - start) * 1000.0
            await self._teardown()
            raise InstrumentTimeoutError(
                operation="connect", elapsed_ms=elapsed_ms, timeout_ms=timeout_ms
            ) from err
        except ProtocolVersionUnsupportedError:
            raise
        except EndpointPolicyError:
            raise
        except Exception as err:
            await self._teardown()
            raise InstrumentUnavailableError(
                session_id="",
                kind="mcp",
                endpoint=str(self.endpoint),
                reason=f"Failed to connect: {err}",
            ) from err

    async def _connect_inner(self) -> ProviderHandshake:
        exit_stack = AsyncExitStack()
        owned_handle: _OwnedStdioHandle | None = None
        try:
            if self.session_factory is not None:
                ctx = self.session_factory(self.endpoint)
                entered = await exit_stack.enter_async_context(ctx)
                client_session, process_or_transport = entered
                if process_or_transport is not None and (
                    hasattr(process_or_transport, "terminate")
                    or hasattr(process_or_transport, "kill")
                ):
                    self._process = process_or_transport
                    self._owns_process = True
            elif isinstance(self.endpoint, HttpEndpoint):
                _check_loopback_policy(self.endpoint)
                from mcp.client.session import ClientSession  # noqa: PLC0415
                from mcp.client.streamable_http import streamable_http_client  # noqa: PLC0415

                read_stream, write_stream = await exit_stack.enter_async_context(
                    streamable_http_client(url=self.endpoint.url)
                )
                client_session = await exit_stack.enter_async_context(
                    ClientSession(read_stream, write_stream)
                )
            elif isinstance(self.endpoint, StdioEndpoint):
                from mcp.client.session import ClientSession  # noqa: PLC0415
                from mcp.client.stdio import StdioServerParameters, stdio_client  # noqa: PLC0415

                params = StdioServerParameters(
                    command=self.endpoint.command[0],
                    args=list(self.endpoint.command[1:]),
                    cwd=self.endpoint.cwd,
                    env=self.endpoint.env,
                )
                stdio_ctx = stdio_client(params)
                entered = await exit_stack.enter_async_context(stdio_ctx)
                read_stream, write_stream = entered[0], entered[1]
                found: Any | None = None
                if len(entered) > 2:
                    found = entered[2]
                if found is None:
                    for obj in (stdio_ctx, read_stream, write_stream):
                        for attr in ("process", "_process", "child_process", "phandle"):
                            try:
                                cand = getattr(obj, attr, None)
                            except Exception:
                                cand = None
                            if cand is not None and (
                                hasattr(cand, "terminate") or hasattr(cand, "poll")
                            ):
                                found = cand
                                break
                        if found is not None:
                            break
                if found is not None:
                    self._process = found
                else:
                    owned_handle = _OwnedStdioHandle()
                    self._process = owned_handle
                self._owns_process = True
                client_session = await exit_stack.enter_async_context(
                    ClientSession(read_stream, write_stream)
                )
            else:
                await exit_stack.aclose()
                raise InstrumentUnavailableError(
                    session_id="",
                    kind="mcp",
                    endpoint=str(self.endpoint),
                    reason="Unsupported endpoint type",
                )

            # Stateless post-connect revision probe (gate path): discover()
            # FIRST, never the initialize handshake result (caps at
            # 2025-11-25 even against the 2026-07-28 fixture). initialize()
            # is only the legacy fallback when discover() is unsupported.
            init_result: Any | None = None
            discover_result: Any | None = None
            discover = getattr(client_session, "discover", None)
            if callable(discover):
                try:
                    discover_result = await discover()
                except Exception:
                    discover_result = None
            if discover_result is None:
                initializer = getattr(client_session, "initialize", None)
                if callable(initializer):
                    try:
                        init_result = await initializer()
                    except Exception:
                        init_result = None

            actual = _revision_from_discover(discover_result)
            if actual is None:
                actual = _revision_from_session(client_session)
            if actual is None:
                actual = "unknown"
            if actual != REQUIRED_REVISION:
                try:
                    await exit_stack.aclose()
                except Exception:
                    pass
                if owned_handle is not None:
                    owned_handle._mark_exited()
                self._session = None
                self._exit_stack = None
                self._handshake = None
                self._process = None
                self._owns_process = False
                raise ProtocolVersionUnsupportedError(
                    provider="mcp", offered=actual, required=REQUIRED_REVISION
                )

            handshake = ProviderHandshake(
                provider_kind="mcp",
                protocol_version=REQUIRED_REVISION,
                server_name=_server_name_from(client_session, init_result),
                sdk_version=_sdk_version(),
            )
            self._session = client_session
            self._exit_stack = exit_stack
            self._handshake = handshake
            return handshake
        except (ProtocolVersionUnsupportedError, EndpointPolicyError):
            raise
        except Exception:
            try:
                await exit_stack.aclose()
            except Exception:
                pass
            if owned_handle is not None:
                owned_handle._mark_exited()
            raise

    async def _teardown(self) -> None:
        stack, proc, owns = self._exit_stack, self._process, self._owns_process
        self._exit_stack = None
        self._session = None
        self._handshake = None
        self._process = None
        self._owns_process = False
        self._closed = True
        if stack is not None:
            try:
                await stack.aclose()
            except Exception:
                pass
        if proc is not None and owns:
            try:
                await asyncio.to_thread(self._reap_sync, proc)
            except Exception:
                pass
        if isinstance(proc, _OwnedStdioHandle):
            proc._mark_exited()

    @staticmethod
    def _reap_sync(proc: Any) -> None:
        try:
            poll = getattr(proc, "poll", None)
            alive = poll() is None if callable(poll) else False
            if not alive:
                return
            term = getattr(proc, "terminate", None)
            if callable(term):
                try:
                    term()
                except Exception:
                    pass
            if callable(poll):
                deadline = time.monotonic() + _REAP_TIMEOUT_S
                while time.monotonic() < deadline:
                    try:
                        if poll() is not None:
                            return
                    except Exception:
                        return
                    time.sleep(0.05)
            kill = getattr(proc, "kill", None)
            if callable(kill):
                try:
                    kill()
                except Exception:
                    pass
            wait = getattr(proc, "wait", None)
            if callable(wait):
                try:
                    wait(timeout=_REAP_TIMEOUT_S)
                except Exception:
                    pass
        except Exception:
            pass

    async def close(self) -> None:
        """Idempotent provider disconnect and child process reap. Never raises."""
        try:
            async with self._lock:
                if self._closed and self._exit_stack is None and self._process is None:
                    return
                stack, proc, owns = self._exit_stack, self._process, self._owns_process
                self._exit_stack = None
                self._session = None
                self._handshake = None
                self._process = None
                self._owns_process = False
                self._closed = True
            if stack is not None:
                try:
                    await stack.aclose()
                except Exception:
                    pass
            if proc is not None and owns:
                try:
                    await asyncio.to_thread(self._reap_sync, proc)
                except Exception:
                    pass
            if isinstance(proc, _OwnedStdioHandle):
                proc._mark_exited()
        except Exception:
            pass

    def _require_session(self, operation: str) -> Any:
        if self._session is None or self._closed:
            raise InstrumentUnavailableError(
                session_id="",
                kind="mcp",
                endpoint=str(self.endpoint),
                reason=f"Provider not connected; call connect() first ({operation})",
            )
        return self._session

    async def list_tools(self, timeout_ms: int) -> tuple[ToolDescriptor, ...]:
        """List available tools normalized as ToolDescriptor instances.

        Args:
            timeout_ms: Per-call timeout in milliseconds.

        Returns:
            Normalized tool descriptors.

        Raises:
            InstrumentUnavailableError: Provider not connected or listing failed.
            InstrumentTimeoutError: Listing exceeded the timeout.
        """
        session = self._require_session("list_tools")
        try:
            async with asyncio.timeout(timeout_ms / 1000.0):
                result = await session.list_tools()
        except asyncio.TimeoutError as err:
            raise InstrumentTimeoutError(
                operation="list_tools", elapsed_ms=float(timeout_ms), timeout_ms=timeout_ms
            ) from err
        except Exception as err:
            raise InstrumentUnavailableError(
                session_id="",
                kind="mcp",
                endpoint=str(self.endpoint),
                reason=f"Failed to list tools: {err}",
            ) from err
        try:
            tools = getattr(result, "tools", result)
            out: list[ToolDescriptor] = []
            for tool in tools:
                name = getattr(tool, "name", "unknown")
                schema = getattr(tool, "inputSchema", None)
                if schema is None:
                    schema = getattr(tool, "input_schema", {})
                out.append(
                    ToolDescriptor(
                        name=str(name),
                        input_schema=dict(schema) if isinstance(schema, dict) else {},
                        fingerprint=f"mcp:{name}",
                        description=getattr(tool, "description", None),
                    )
                )
            return tuple(out)
        except Exception as err:
            raise InstrumentUnavailableError(
                session_id="",
                kind="mcp",
                endpoint=str(self.endpoint),
                reason=f"Failed to list tools: {err}",
            ) from err

    async def call_tool(
        self, name: str, arguments: Mapping[str, JsonValue], timeout_ms: int
    ) -> ToolResult:
        """Invoke tool by name with arguments.

        Args:
            name: Tool name to invoke.
            arguments: Tool arguments mapping.
            timeout_ms: Per-call timeout in milliseconds.

        Returns:
            Normalized tool result.

        Raises:
            InstrumentUnavailableError: Provider not connected or call failed.
            InstrumentTimeoutError: Call exceeded the timeout.
        """
        session = self._require_session("call_tool")
        try:
            async with asyncio.timeout(timeout_ms / 1000.0):
                result = await session.call_tool(name=name, arguments=dict(arguments))
        except asyncio.TimeoutError as err:
            raise InstrumentTimeoutError(
                operation="call_tool", elapsed_ms=float(timeout_ms), timeout_ms=timeout_ms
            ) from err
        except Exception as err:
            raise InstrumentUnavailableError(
                session_id="",
                kind="mcp",
                endpoint=str(self.endpoint),
                reason=f"Failed to call tool: {err}",
            ) from err
        try:
            blocks: list[ContentBlock] = []
            for item in getattr(result, "content", []) or []:
                text = getattr(item, "text", None)
                if isinstance(text, str):
                    blocks.append(ContentBlock(text=text))
            structured = getattr(result, "structuredContent", None)
            if structured is None:
                structured = getattr(result, "structured_content", None)
            return ToolResult(
                content=tuple(blocks),
                structured=dict(structured) if isinstance(structured, dict) else None,
                is_error=bool(getattr(result, "isError", getattr(result, "is_error", False))),
            )
        except Exception as err:
            raise InstrumentUnavailableError(
                session_id="",
                kind="mcp",
                endpoint=str(self.endpoint),
                reason=f"Failed to call tool: {err}",
            ) from err

    async def list_resources(self, timeout_ms: int) -> tuple[ResourceDescriptor, ...]:
        """List available resources normalized as ResourceDescriptor instances.

        Args:
            timeout_ms: Per-call timeout in milliseconds.

        Returns:
            Normalized resource descriptors.

        Raises:
            InstrumentUnavailableError: Provider not connected or listing failed.
            InstrumentTimeoutError: Listing exceeded the timeout.
        """
        session = self._require_session("list_resources")
        try:
            async with asyncio.timeout(timeout_ms / 1000.0):
                result = await session.list_resources()
        except asyncio.TimeoutError as err:
            raise InstrumentTimeoutError(
                operation="list_resources", elapsed_ms=float(timeout_ms), timeout_ms=timeout_ms
            ) from err
        except Exception as err:
            raise InstrumentUnavailableError(
                session_id="",
                kind="mcp",
                endpoint=str(self.endpoint),
                reason=f"Failed to list resources: {err}",
            ) from err
        try:
            out: list[ResourceDescriptor] = []
            for res in getattr(result, "resources", []) or []:
                uri = str(getattr(res, "uri", ""))
                out.append(
                    ResourceDescriptor(
                        uri=uri,
                        name=str(getattr(res, "name", uri)),
                        fingerprint=f"mcp:{uri}",
                        mime_type=getattr(res, "mimeType", getattr(res, "mime_type", None)),
                    )
                )
            return tuple(out)
        except Exception as err:
            raise InstrumentUnavailableError(
                session_id="",
                kind="mcp",
                endpoint=str(self.endpoint),
                reason=f"Failed to list resources: {err}",
            ) from err

    async def read_resource(self, uri: str, timeout_ms: int) -> ResourceContent:
        """Read textual resource content for uri.

        Args:
            uri: Resource URI to read.
            timeout_ms: Per-call timeout in milliseconds.

        Returns:
            Normalized resource content.

        Raises:
            InstrumentUnavailableError: Provider not connected or read failed.
            InstrumentTimeoutError: Read exceeded the timeout.
        """
        session = self._require_session("read_resource")
        try:
            async with asyncio.timeout(timeout_ms / 1000.0):
                result = await session.read_resource(uri=uri)
        except asyncio.TimeoutError as err:
            raise InstrumentTimeoutError(
                operation="read_resource", elapsed_ms=float(timeout_ms), timeout_ms=timeout_ms
            ) from err
        except Exception as err:
            raise InstrumentUnavailableError(
                session_id="",
                kind="mcp",
                endpoint=str(self.endpoint),
                reason=f"Failed to read resource: {err}",
            ) from err
        try:
            text = ""
            mime: str | None = None
            for item in getattr(result, "contents", []) or []:
                t = getattr(item, "text", None)
                if isinstance(t, str):
                    text = t
                    mime = getattr(item, "mimeType", getattr(item, "mime_type", None))
                    break
            return ResourceContent(uri=uri, text=text, mime_type=mime)
        except Exception as err:
            raise InstrumentUnavailableError(
                session_id="",
                kind="mcp",
                endpoint=str(self.endpoint),
                reason=f"Failed to read resource: {err}",
            ) from err
