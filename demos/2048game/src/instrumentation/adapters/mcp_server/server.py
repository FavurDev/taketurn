"""MCP Streamable HTTP server adapter (Phase 3 Sprint 1 Task 4).

Transport only over the frozen dispatcher and the protocol layer. SDK probe
(F-034): mcp 2.2.0 installed; raw inputSchema dicts and structuredContent are
passed through verbatim by the registry descriptors; handler failures are
surfaced as JSON-RPC error objects carrying the frozen envelope (ADR-307
Option 1); OpenTelemetry remains at its default with no exporter configured,
so no outbound telemetry traffic is emitted. Tool count (F-035): the frozen
core registry enumerates 8 tools; the adapter exposes exactly what the
registry enumerates and never patches the core.
"""

from __future__ import annotations

import asyncio
import inspect
import socket
import threading
from typing import Any

from src.instrumentation import _log
from src.instrumentation.adapters.mcp_server.limits import InboundGuard
from src.instrumentation.config.settings import is_loopback_host
from src.instrumentation.protocol import (
    adapter_error,
    error_object,
    resource_descriptors,
    resource_read_result,
    tool_call_result,
    tool_descriptors,
)

ADAPTER_JOIN_TIMEOUT_S = 3.0
PORT_LINE_TEMPLATE = "MCP_PORT={port}\n"


class AdapterStartError(Exception):
    """Typed class (a) start failure carrying a token-free reason phrase."""

    def __init__(self, reason: str) -> None:
        """Store the reason and pass it to the base exception."""
        super().__init__(reason)
        self.reason = reason

    def __str__(self) -> str:
        """Return the reason unchanged."""
        return self.reason


try:
    from mcp.shared.exceptions import MCPError as _MCPErrorBase
except ImportError:  # pragma: no cover -- SDK not installed; adapter stays importable
    _MCPErrorBase = Exception  # type: ignore[assignment]


class _ErrorData(dict):
    """Dict JSON-RPC error object with attribute access for SDK middleware."""

    @property
    def code(self) -> Any:  # type: ignore[override]
        """Return the JSON-RPC code."""
        return self["code"]

    @property
    def message(self) -> Any:  # type: ignore[override]
        """Return the message."""
        return self["message"]

    @property
    def data(self) -> Any:  # type: ignore[override]
        """Return the data payload."""
        return self["data"]


class SdkError(_MCPErrorBase):  # type: ignore[misc]
    """SDK-facing error carrying a JSON-RPC error object."""

    def __init__(self, error: dict) -> None:
        """Store the JSON-RPC error object."""
        super().__init__(error.get("code"), error.get("message"), error.get("data"))
        self.error = _ErrorData(error)


class McpServerAdapter:
    """Loopback-only MCP server adapter over the frozen dispatcher."""

    def __init__(self, dispatcher: Any, *, host: str, port: int, stdout: Any, stderr: Any,
                 socket_factory: Any = socket.socket,
                 thread_factory: Any = threading.Thread,
                 app_factory: Any = None, submit_timeout_s: Any = None) -> None:
        """Store injected collaborators; open no socket and load no SDK here."""
        self.dispatcher = dispatcher
        self.host = host
        self.port_arg = port
        self.stdout = stdout
        self.stderr = stderr
        self.socket_factory = socket_factory
        self.thread_factory = thread_factory
        self.app_factory = app_factory
        self.submit_timeout_s = submit_timeout_s
        self._socket: Any = None
        self._thread: Any = None
        self._server: Any = None
        self._guarded: Any = None
        self._started = False
        self._bound_port: int | None = None

    @property
    def port(self) -> int | None:
        """Return the bound port, or None when not started."""
        return self._bound_port

    def start(self) -> int:
        """Validate, pre-bind, build the app, start the thread, print the port line."""
        if self._started:
            raise AdapterStartError("already started")
        if not is_loopback_host(self.host):
            raise AdapterStartError("host must be loopback")
        if (not isinstance(self.port_arg, int) or isinstance(self.port_arg, bool)
                or self.port_arg < 0 or self.port_arg > 65535):
            raise AdapterStartError("port out of range")
        factory = self.app_factory
        if factory is None:
            try:
                import mcp  # noqa: F401
                import uvicorn  # noqa: F401
            except ImportError:
                raise AdapterStartError("mcp SDK not installed") from None
            factory = _build_sdk_app
        sock = None
        try:
            sock = self.socket_factory(socket.AF_INET, socket.SOCK_STREAM)
            sock.bind((self.host, self.port_arg))
            sock.listen(128)
            bound_port = sock.getsockname()[1]
        except OSError:
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
            raise AdapterStartError("port " + str(self.port_arg) + " unavailable") from None
        try:
            app = factory(self)
            guarded = InboundGuard(app)
        except Exception as exc:
            try:
                sock.close()
            except OSError:
                pass
            raise AdapterStartError("mcp app build failed: " + type(exc).__name__) from None
        # Publish every field _serve reads before starting the thread: the
        # worker dereferences self._socket/self._guarded immediately, and a
        # start-then-assign order lets it observe None (uvicorn then fails
        # with "Neither host/port nor sock were specified").
        self._socket = sock
        self._server = app
        self._guarded = guarded
        self._bound_port = bound_port
        try:
            thread = self.thread_factory(target=self._serve, name="favur2048-mcp", daemon=False)
            thread.start()
        except Exception as exc:
            self._socket = None
            self._server = None
            self._guarded = None
            self._bound_port = None
            try:
                sock.close()
            except OSError:
                pass
            raise AdapterStartError("mcp thread start failed: " + type(exc).__name__) from None
        self._thread = thread
        self._started = True
        self.stdout.write(PORT_LINE_TEMPLATE.format(port=bound_port))
        self.stdout.flush()
        return bound_port

    def _serve(self) -> None:
        """Run uvicorn over the pre-bound socket; log internal errors once.

        The worker thread drives ``Server._serve`` (exactly what ``serve``
        awaits after installing process signal handlers) on a fresh event
        loop instead of ``Server.run``/``Server.serve``: both install process
        signal handlers, and ``signal.signal`` raises ValueError outside the
        main thread, which killed the server before it could answer
        ``server/discover``. Shutdown still flows through ``should_exit`` as
        set by :meth:`stop`. Verified against installed uvicorn 0.53.0, whose
        ``_serve`` performs lifespan setup, startup, main loop and shutdown.
        """
        try:
            import uvicorn

            # lifespan="on": the SDK's Starlette app carries
            # lifespan=lambda app: session_manager.run(), which initialises the
            # task group that serves every request; "off" leaves it unset and
            # every request fails with "Task group is not initialized".
            config = uvicorn.Config(
                app=self._guarded if self._guarded is not None else self._server,
                host=self.host, port=self._bound_port,
                log_config=None, access_log=False, lifespan="on")
            server = uvicorn.Server(config)
            self._server = server
            asyncio.run(server._serve(sockets=[self._socket]))
        except Exception as exc:
            _log.emit_line(self.stderr, "mcp internal error: " + type(exc).__name__)

    def stop(self) -> None:
        """Shut down idempotently within a bounded join; never raise."""
        if not self._started:
            return
        self._started = False
        server = self._server
        if server is not None and hasattr(server, "should_exit"):
            try:
                server.should_exit = True
            except Exception:
                pass
        thread = self._thread
        if thread is not None:
            try:
                alive = thread.is_alive()
            except Exception:
                alive = False
            if alive:
                thread.join(ADAPTER_JOIN_TIMEOUT_S)
                try:
                    still = thread.is_alive()
                except Exception:
                    still = False
                if still:
                    _log.emit_line(self.stderr, "mcp stop timed out")
        sock = self._socket
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        self._socket = None
        self._thread = None
        self._server = None
        self._guarded = None
        self._bound_port = None


def _build_handlers(adapter: McpServerAdapter) -> dict:
    """Build the four request handlers by enumerating the core registry."""
    handlers: dict = {}

    def _list_tools() -> dict:
        return {"tools": tool_descriptors()}

    def _list_resources() -> dict:
        return {"resources": resource_descriptors()}

    async def _call_tool(name: Any, arguments: Any = None) -> dict:
        outcome = await _submit_tool(adapter, name, arguments)
        if isinstance(outcome, dict) and outcome.get("ok"):
            try:
                return tool_call_result(outcome)
            except ValueError as exc:
                _log.emit_line(adapter.stderr, "mcp internal error: " + type(exc).__name__)
                raise SdkError(error_object(_internal_envelope())) from None
        raise SdkError(error_object(outcome["error"]))

    async def _read_resource(uri: Any) -> dict:
        outcome = await _submit_resource(adapter, uri)
        if isinstance(outcome, dict) and outcome.get("ok"):
            try:
                return resource_read_result(uri, outcome)
            except ValueError as exc:
                _log.emit_line(adapter.stderr, "mcp internal error: " + type(exc).__name__)
                raise SdkError(error_object(_internal_envelope())) from None
        raise SdkError(error_object(outcome["error"]))

    handlers["tools/list"] = _list_tools
    handlers["resources/list"] = _list_resources
    handlers["tools/call"] = _call_tool
    handlers["resources/read"] = _read_resource
    return handlers


def _internal_envelope() -> dict:
    from src.instrumentation.core.errors import CoreError, ErrorCode, to_envelope

    return to_envelope(CoreError(ErrorCode.INTERNAL, "internal error"))


async def _submit_tool(adapter: McpServerAdapter, name: Any, arguments: Any = None) -> dict:
    """Validate tool input and return the raw dispatcher CallOutcome.

    Raises:
        SdkError: Carrying the JSON-RPC error object for invalid input,
            dispatcher failure, or a failed core outcome.
    """
    if not isinstance(name, str):
        raise SdkError(adapter_error("invalid_request", "tool name must be a string"))
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        raise SdkError(adapter_error("invalid_request", "arguments must be an object"))
    try:
        outcome = await asyncio.to_thread(
            adapter.dispatcher.submit, name, arguments,
            timeout_s=adapter.submit_timeout_s, kind="tool")
    except Exception as exc:
        _log.emit_line(adapter.stderr, "mcp internal error: " + type(exc).__name__)
        raise SdkError(error_object(_internal_envelope())) from None
    if isinstance(outcome, dict) and outcome.get("ok"):
        return outcome
    raise SdkError(error_object(outcome["error"]))


async def _submit_resource(adapter: McpServerAdapter, uri: Any) -> dict:
    """Validate resource input and return the raw dispatcher CallOutcome.

    Raises:
        SdkError: Carrying the JSON-RPC error object for invalid input,
            dispatcher failure, or a failed core outcome.
    """
    if not isinstance(uri, str):
        raise SdkError(adapter_error("invalid_request", "resource uri must be a string"))
    try:
        outcome = await asyncio.to_thread(
            adapter.dispatcher.submit, uri, None,
            timeout_s=adapter.submit_timeout_s, kind="resource")
    except Exception as exc:
        _log.emit_line(adapter.stderr, "mcp internal error: " + type(exc).__name__)
        raise SdkError(error_object(_internal_envelope())) from None
    if isinstance(outcome, dict) and outcome.get("ok"):
        return outcome
    raise SdkError(error_object(outcome["error"]))


def _build_sdk_app(adapter: McpServerAdapter) -> Any:
    """Build the mcp 2.2.0 Streamable HTTP app over the registry.

    The installed SDK registers tools via ``Tool.from_function`` (schema is
    derived from the function signature) and resources via
    ``FunctionResource.from_function``. The registry descriptors are therefore
    applied in two steps: register a function whose explicit keyword-only
    parameters mirror the descriptor properties (so SDK-side validation passes
    arguments through), then overwrite the advertised ``parameters`` with the
    exact registry ``inputSchema`` dict.
    """
    import mcp.server as _mcp_server
    from mcp.server.mcpserver.resources.types import FunctionResource

    server_cls = getattr(_mcp_server, "MCPServer", None) or getattr(_mcp_server, "Server")

    class _AdapterServer(server_cls):  # type: ignore[valid-type,misc]
        """SDK server routing every call through the adapter submit path."""

        async def call_tool(self, name: str, arguments: dict | None = None, context: Any = None) -> Any:
            """Route tools/call through _submit_tool so frozen errors surface."""
            outcome = await _submit_tool(adapter, name, arguments if arguments is not None else {})
            return _sdk_tool_result(outcome)

        async def read_resource(self, uri: Any, context: Any = None) -> Any:
            """Route resources/read through _submit_resource so frozen errors surface."""
            from mcp.server.lowlevel.helper_types import ReadResourceContents

            text_uri = str(uri)
            outcome = await _submit_resource(adapter, text_uri)
            wire = resource_read_result(text_uri, outcome)
            item = wire["contents"][0]
            return [ReadResourceContents(content=item["text"], mime_type=item["mimeType"])]

    server = _AdapterServer("favur2048")
    for descriptor in tool_descriptors():
        name = descriptor["name"]
        properties = descriptor["inputSchema"].get("properties", {})
        tool = server._tool_manager.add_tool(
            _make_sdk_tool_function(adapter, name, properties),
            name=name, description=descriptor["description"])
        tool.parameters = dict(descriptor["inputSchema"])
    for descriptor in resource_descriptors():
        resource = FunctionResource.from_function(
            _make_sdk_resource_function(adapter, descriptor["uri"]),
            uri=descriptor["uri"], name=descriptor["name"],
            description=descriptor["description"], mime_type=descriptor["mimeType"])
        server._resource_manager.add_resource(resource)
    builder = getattr(server, "streamable_http_app", None)
    if builder is not None:
        try:
            return builder(streamable_http_path="/mcp")
        except TypeError:
            return builder()
    return server


def _make_sdk_tool_function(adapter: McpServerAdapter, name: str, properties: dict) -> Any:
    """Build an SDK tool function with explicit params mirroring the schema."""

    async def _sdk_tool_fn(**kwargs: Any) -> Any:
        arguments = {key: value for key, value in kwargs.items() if value is not None}
        outcome = await _submit_tool(adapter, name, arguments)
        return _sdk_tool_result(outcome)

    _sdk_tool_fn.__signature__ = inspect.Signature(
        [inspect.Parameter(key, inspect.Parameter.KEYWORD_ONLY, default=None)
         for key in properties if key.isidentifier()])
    return _sdk_tool_fn


def _make_sdk_resource_function(adapter: McpServerAdapter, uri: str) -> Any:
    """Build an SDK resource function returning the core text payload."""

    async def _sdk_resource_fn() -> Any:
        outcome = await _submit_resource(adapter, uri)
        return resource_read_result(uri, outcome)["contents"][0]["text"]

    return _sdk_resource_fn


def _sdk_tool_result(outcome: dict) -> Any:
    """Map a successful CallOutcome to an SDK CallToolResult.

    The SDK passes a returned CallToolResult through unchanged, preserving
    both the text content and the structuredContent payload verbatim.
    """
    from mcp_types import CallToolResult, TextContent

    wire = tool_call_result(outcome)
    return CallToolResult(
        content=[TextContent(type="text", text=wire["content"][0]["text"])],
        structured_content=wire["structuredContent"])


__all__ = ["ADAPTER_JOIN_TIMEOUT_S", "PORT_LINE_TEMPLATE", "AdapterStartError", "McpServerAdapter", "SdkError"]
