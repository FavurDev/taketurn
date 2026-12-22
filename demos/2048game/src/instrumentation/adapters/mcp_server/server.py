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
import contextlib
import inspect
import json
import socket
import threading
from typing import Any

from src.instrumentation import _log
from src.instrumentation.adapters._errors import AdapterStartError
from src.instrumentation.adapters.mcp_server.limits import MCP_PATH, InboundGuard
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
GRACEFUL_SHUTDOWN_TIMEOUT_S = 1
LIMIT_CONCURRENCY = 8

SUPPORTED_PROTOCOL_VERSION = "2026-07-28"
PROTOCOL_VERSION_HEADER = b"mcp-protocol-version"
INITIALIZE_METHOD = "initialize"
_MSG_UNSUPPORTED_REVISION = "unsupported protocol revision"
_MSG_UNSUPPORTED_HEADER = "unsupported MCP-Protocol-Version header"

STATE_NEW = "NEW"
STATE_STARTING = "STARTING"
STATE_READY = "READY"
STATE_STOPPING = "STOPPING"
STATE_STOPPED = "STOPPED"
STATE_FAILED = "FAILED"


def _close_quietly(sock: Any) -> None:
    """Close a socket idempotently, ignoring OSError."""
    if sock is None:
        return
    with contextlib.suppress(OSError):
        sock.close()


class _ProtocolVersionGuard:
    """Pure-ASGI middleware enforcing MCP 2026-07-28 revision and header conformance."""

    def __init__(self, app: Any) -> None:
        """Store the wrapped downstream ASGI app."""
        self._app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        """Refuse unsupported MCP-Protocol-Version headers or initialize revisions."""
        if scope.get("type") != "http":
            await self._app(scope, receive, send)
            return
        if scope.get("method") != "POST" or scope.get("path") != MCP_PATH:
            await self._app(scope, receive, send)
            return

        chunks: list[bytes] = []
        while True:
            message = await receive()
            if message.get("type") != "http.request":
                break
            chunks.append(message.get("body", b""))
            if not message.get("more_body", False):
                break
        body = b"".join(chunks)

        header_value: str | None = None
        for name, value in scope.get("headers", []):
            if name.lower() == PROTOCOL_VERSION_HEADER:
                header_value = value.decode("latin-1").strip()
                break

        parsed: Any = None
        try:
            parsed = json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            parsed = None

        if isinstance(parsed, dict):
            request_id = parsed.get("id")
            if isinstance(request_id, bool) or not isinstance(request_id, (str, int)):
                request_id = None

            rejection: str | None = None
            if header_value is not None and header_value != SUPPORTED_PROTOCOL_VERSION:
                rejection = _MSG_UNSUPPORTED_HEADER
            elif parsed.get("method") == INITIALIZE_METHOD:
                params = parsed.get("params")
                revision = params.get("protocolVersion") if isinstance(params, dict) else None
                if revision != SUPPORTED_PROTOCOL_VERSION:
                    rejection = _MSG_UNSUPPORTED_REVISION

            if rejection is not None:
                payload = {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "error": adapter_error("invalid_request", rejection),
                }
                encoded = json.dumps(payload).encode("utf-8")
                headers = [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(encoded)).encode()),
                ]
                await send({"type": "http.response.start", "status": 200, "headers": headers})
                await send({"type": "http.response.body", "body": encoded})
                return

        replayed = False

        async def replay_receive() -> dict:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self._app(scope, replay_receive, send)


class _ReadinessGate:
    """ASGI wrapper signaling adapter readiness on lifespan startup complete."""

    def __init__(self, app: Any, on_ready: Any) -> None:
        """Store the wrapped ASGI app and readiness callback."""
        self._app = app
        self._on_ready = on_ready

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        """Forward ASGI messages and invoke on_ready on lifespan.startup.complete."""
        if scope.get("type") != "lifespan":
            await self._app(scope, receive, send)
            return

        async def _send_wrapper(message: dict) -> None:
            if message.get("type") == "lifespan.startup.complete":
                self._on_ready()
            await send(message)

        await self._app(scope, receive, _send_wrapper)


def _default_config_factory(_adapter: Any, app: Any, host: str, port: int) -> Any:
    """Build the production uvicorn.Config with bounded graceful shutdown and concurrency cap."""
    import uvicorn

    return uvicorn.Config(
        app=app,
        host=host,
        port=port,
        log_config=None,
        access_log=False,
        lifespan="on",
        timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_TIMEOUT_S,
        limit_concurrency=LIMIT_CONCURRENCY,
    )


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


_ERROR_CLASS_CACHE: type | None = None


def _sdk_error_class() -> type:
    """Lazily construct and cache the SdkError subclass of mcp.shared.exceptions.MCPError."""
    global _ERROR_CLASS_CACHE
    if _ERROR_CLASS_CACHE is not None:
        return _ERROR_CLASS_CACHE
    from mcp.shared.exceptions import MCPError

    class SdkError(MCPError):
        """SDK-facing error carrying a JSON-RPC error object."""

        def __init__(self, error: dict) -> None:
            """Store the JSON-RPC error object."""
            super().__init__(error.get("code"), error.get("message"), error.get("data"))
            self.error = _ErrorData(error)

    SdkError.__name__ = "SdkError"
    SdkError.__qualname__ = "SdkError"
    SdkError.__module__ = __name__
    _ERROR_CLASS_CACHE = SdkError
    return SdkError


def __getattr__(name: str) -> Any:
    """Lazily expose SdkError without importing mcp at module load time (PEP 562)."""
    if name == "SdkError":
        return _sdk_error_class()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


class McpServerAdapter:
    """Loopback-only MCP server adapter over the frozen dispatcher."""

    def __init__(
        self,
        dispatcher: Any,
        *,
        host: str,
        port: int,
        stdout: Any,
        stderr: Any,
        socket_factory: Any = socket.socket,
        thread_factory: Any = threading.Thread,
        app_factory: Any = None,
        submit_timeout_s: Any = None,
        config_factory: Any = None,
        ready_event: threading.Event | None = None,
    ) -> None:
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
        self._config_factory = config_factory
        self._lock = threading.Lock()
        self._state = STATE_NEW
        self._stop_transitions = 0
        self._ready_event = ready_event if ready_event is not None else threading.Event()
        self._teardown_done = threading.Event()
        self._start_done = threading.Event()
        self._failure_reason: str | None = None
        self._socket: Any = None
        self._thread: Any = None
        self._server: Any = None
        self._guarded: Any = None
        self._bound_port: int | None = None

    @property
    def port(self) -> int | None:
        """Return the bound port, or None when not started."""
        return self._bound_port

    @property
    def state(self) -> str:
        """Return the current lifecycle state."""
        with self._lock:
            return self._state

    @property
    def stop_transitions(self) -> int:
        """Return the number of STOPPING->STOPPED transitions completed."""
        with self._lock:
            return self._stop_transitions

    @property
    def max_buffered_bytes(self) -> int:
        """Return the high-water mark of buffered inbound bytes."""
        guarded = self._guarded
        if guarded is None:
            return 0
        return guarded.max_buffered_bytes

    def _on_lifespan_ready(self) -> None:
        """Signal that ASGI lifespan startup has completed."""
        self._ready_event.set()

    def start(self) -> int:
        """Validate, pre-bind, build server, start daemon worker, wait for readiness, print port line."""
        with self._lock:
            if self._state != STATE_NEW:
                raise AdapterStartError("already started")
            self._state = STATE_STARTING
        try:
            if not is_loopback_host(self.host):
                raise AdapterStartError("host must be loopback")
            if (
                not isinstance(self.port_arg, int)
                or isinstance(self.port_arg, bool)
                or self.port_arg < 0
                or self.port_arg > 65535
            ):
                raise AdapterStartError("port out of range")
            factory = self.app_factory
            if factory is None:
                try:
                    import mcp  # noqa: F401
                    import uvicorn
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
                _close_quietly(sock)
                raise AdapterStartError("port " + str(self.port_arg) + " unavailable") from None
            try:
                app = factory(self)
                guarded = InboundGuard(_ProtocolVersionGuard(app))
            except Exception as exc:  # noqa: BLE001 -- app_factory isolation boundary
                _close_quietly(sock)
                raise AdapterStartError("mcp app build failed: " + type(exc).__name__) from None
            try:
                wrapped = _ReadinessGate(guarded, self._on_lifespan_ready)
                config_builder = (
                    self._config_factory
                    if self._config_factory is not None
                    else _default_config_factory
                )
                config = config_builder(self, wrapped, self.host, bound_port)
                import uvicorn

                server = uvicorn.Server(config)
            except Exception as exc:  # noqa: BLE001 -- server/config build isolation boundary
                _close_quietly(sock)
                raise AdapterStartError("mcp server build failed: " + type(exc).__name__) from None

            with self._lock:
                if self._state != STATE_STARTING:
                    _close_quietly(sock)
                    raise AdapterStartError("stopped before ready")
                self._socket = sock
                self._guarded = guarded
                self._server = server
                self._bound_port = bound_port
                thread = self.thread_factory(target=self._serve, name="favur2048-mcp", daemon=True)
                self._thread = thread
                try:
                    thread.start()
                except Exception as exc:  # noqa: BLE001 -- thread_factory isolation boundary
                    self._socket = None
                    self._thread = None
                    self._server = None
                    self._guarded = None
                    self._bound_port = None
                    _close_quietly(sock)
                    raise AdapterStartError(
                        "mcp thread start failed: " + type(exc).__name__
                    ) from None

            ready = self._ready_event.wait(timeout=ADAPTER_JOIN_TIMEOUT_S)
            if not ready:
                with self._lock:
                    if self._state == STATE_STARTING:
                        self._state = STATE_FAILED
                        if self._failure_reason is None:
                            self._failure_reason = "readiness timeout"

            with self._lock:
                if self._state == STATE_STARTING:
                    if self._failure_reason is None and self._ready_event.is_set():
                        self._state = STATE_READY
                    else:
                        self._state = STATE_FAILED
                        if self._failure_reason is None:
                            self._failure_reason = "serve failed before ready"
                state = self._state
                reason = self._failure_reason
                port = self._bound_port

            if state == STATE_READY and port is not None:
                self.stdout.write(PORT_LINE_TEMPLATE.format(port=port))
                self.stdout.flush()
                return port

            if state == STATE_FAILED:
                with self._lock:
                    _close_quietly(self._socket)
                    self._socket = None
                    self._thread = None
                    self._server = None
                    self._guarded = None
                    self._bound_port = None
                raise AdapterStartError(reason or "serve failed before ready")

            raise AdapterStartError("stopped before ready")
        except AdapterStartError:
            with self._lock:
                if self._state == STATE_STARTING:
                    self._state = STATE_FAILED
            raise
        finally:
            self._start_done.set()

    def _serve(self) -> None:
        """Run pre-built uvicorn.Server over the pre-bound socket; roll back on failure.

        The worker thread drives ``Server._serve`` (exactly what ``serve``
        awaits after installing process signal handlers) on a fresh event
        loop instead of ``Server.run``/``Server.serve``: both install process
        signal handlers, and ``signal.signal`` raises ValueError outside the
        main thread, which killed the server before it could answer
        ``server/discover``. Shutdown still flows through ``should_exit`` as
        set by :meth:`stop`. Verified against installed uvicorn 0.53.0, whose
        ``_serve`` performs lifespan setup, startup, main loop and shutdown.
        """
        server = self._server
        sock = self._socket
        failure: str | None = None
        try:
            asyncio.run(server._serve(sockets=[sock]))
        except BaseException as exc:  # noqa: BLE001 -- includes SystemExit from uvicorn startup failure
            failure = type(exc).__name__
        with self._lock:
            if (failure is not None or self._state == STATE_STARTING) and self._state in (
                STATE_STARTING,
                STATE_READY,
            ):
                self._state = STATE_FAILED
                self._failure_reason = failure or "serve ended before ready"
            if self._state == STATE_FAILED:
                _close_quietly(sock)
            self._ready_event.set()

    def stop(self) -> None:
        """Shut down idempotently and thread-safely within a bounded join; never raise."""
        owner = False
        wait_event: threading.Event | None = None
        with self._lock:
            state = self._state
            if state == STATE_NEW:
                return
            if state in (STATE_STOPPED, STATE_FAILED):
                return
            if state == STATE_STOPPING:
                wait_event = self._teardown_done
            else:
                self._state = STATE_STOPPING
                owner = True
                server = self._server
                if server is not None:
                    with contextlib.suppress(Exception):
                        server.should_exit = True
                self._ready_event.set()
                wait_event = self._teardown_done

        if not owner:
            if wait_event is not None:
                wait_event.wait(ADAPTER_JOIN_TIMEOUT_S)
            return

        try:
            with self._lock:
                thread = self._thread
            if thread is None:
                self._start_done.wait(ADAPTER_JOIN_TIMEOUT_S)
            else:
                alive = False
                with contextlib.suppress(Exception):
                    alive = thread.is_alive()
                if alive:
                    thread.join(ADAPTER_JOIN_TIMEOUT_S)
                    still = False
                    with contextlib.suppress(Exception):
                        still = thread.is_alive()
                    if still:
                        with self._lock:
                            server = self._server
                        if server is not None:
                            with contextlib.suppress(Exception):
                                server.force_exit = True
                        _log.emit_line(self.stderr, "mcp stop timed out")
            with self._lock:
                sock = self._socket
            _close_quietly(sock)
        finally:
            with self._lock:
                self._socket = None
                self._thread = None
                self._server = None
                self._guarded = None
                self._bound_port = None
                if self._state == STATE_STOPPING:
                    self._state = STATE_STOPPED
                    self._stop_transitions += 1
                self._teardown_done.set()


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
                raise _sdk_error_class()(error_object(_internal_envelope())) from None
        raise _sdk_error_class()(error_object(outcome["error"]))

    async def _read_resource(uri: Any) -> dict:
        outcome = await _submit_resource(adapter, uri)
        if isinstance(outcome, dict) and outcome.get("ok"):
            try:
                return resource_read_result(uri, outcome)
            except ValueError as exc:
                _log.emit_line(adapter.stderr, "mcp internal error: " + type(exc).__name__)
                raise _sdk_error_class()(error_object(_internal_envelope())) from None
        raise _sdk_error_class()(error_object(outcome["error"]))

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
        raise _sdk_error_class()(adapter_error("invalid_request", "tool name must be a string"))
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        raise _sdk_error_class()(adapter_error("invalid_request", "arguments must be an object"))
    try:
        outcome = await asyncio.to_thread(
            adapter.dispatcher.submit,
            name,
            arguments,
            timeout_s=adapter.submit_timeout_s,
            kind="tool",
        )
    except Exception as exc:  # noqa: BLE001 -- dispatcher isolation boundary
        _log.emit_line(adapter.stderr, "mcp internal error: " + type(exc).__name__)
        raise _sdk_error_class()(error_object(_internal_envelope())) from None
    if isinstance(outcome, dict) and outcome.get("ok"):
        return outcome
    raise _sdk_error_class()(error_object(outcome["error"]))


async def _submit_resource(adapter: McpServerAdapter, uri: Any) -> dict:
    """Validate resource input and return the raw dispatcher CallOutcome.

    Raises:
        SdkError: Carrying the JSON-RPC error object for invalid input,
            dispatcher failure, or a failed core outcome.
    """
    if not isinstance(uri, str):
        raise _sdk_error_class()(adapter_error("invalid_request", "resource uri must be a string"))
    try:
        outcome = await asyncio.to_thread(
            adapter.dispatcher.submit,
            uri,
            None,
            timeout_s=adapter.submit_timeout_s,
            kind="resource",
        )
    except Exception as exc:  # noqa: BLE001 -- dispatcher isolation boundary
        _log.emit_line(adapter.stderr, "mcp internal error: " + type(exc).__name__)
        raise _sdk_error_class()(error_object(_internal_envelope())) from None
    if isinstance(outcome, dict) and outcome.get("ok"):
        return outcome
    raise _sdk_error_class()(error_object(outcome["error"]))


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

    server_cls = getattr(_mcp_server, "MCPServer", None) or _mcp_server.Server

    class _AdapterServer(server_cls):  # type: ignore[valid-type,misc]
        """SDK server routing every call through the adapter submit path."""

        async def call_tool(
            self, name: str, arguments: dict | None = None, context: Any = None
        ) -> Any:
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
            name=name,
            description=descriptor["description"],
        )
        tool.parameters = dict(descriptor["inputSchema"])
    for descriptor in resource_descriptors():
        resource = FunctionResource.from_function(
            _make_sdk_resource_function(adapter, descriptor["uri"]),
            uri=descriptor["uri"],
            name=descriptor["name"],
            description=descriptor["description"],
            mime_type=descriptor["mimeType"],
        )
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
        [
            inspect.Parameter(key, inspect.Parameter.KEYWORD_ONLY, default=None)
            for key in properties
            if key.isidentifier()
        ]
    )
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
        structured_content=wire["structuredContent"],
    )


__all__ = [  # noqa: F822 -- SdkError is lazily exposed via PEP 562 __getattr__
    "ADAPTER_JOIN_TIMEOUT_S",
    "PORT_LINE_TEMPLATE",
    "AdapterStartError",
    "McpServerAdapter",
    "SdkError",
]
