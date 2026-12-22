"""Red-phase unit tests for the MCP server adapter (Phase 3 Sprint 1 Task 4).

Stdlib + pytest only. No mcp import, no real socket, no real thread.
"""

from __future__ import annotations

import asyncio
import errno
import io
import json as _json
import pathlib
import re
import threading

import pytest


def _import_adapter():
    import src.instrumentation.adapters.mcp_server.server as server_mod

    return server_mod


class RecordingSocket:
    """Fake socket recording bind/listen/close calls."""

    def __init__(self, bind_error=None):
        self.bind_calls: list = []
        self.listen_calls: list = []
        self.close_count = 0
        self._bind_error = bind_error

    def bind(self, addr):
        self.bind_calls.append(addr)
        if self._bind_error is not None:
            raise self._bind_error

    def listen(self, n):
        self.listen_calls.append(n)

    def getsockname(self):
        return ("127.0.0.1", 40000)

    def close(self):
        self.close_count += 1


class RecordingSocketFactory:
    """Fake socket factory recording (family, type) calls."""

    def __init__(self, bind_error=None):
        self.calls: list = []
        self.sockets: list = []
        self._bind_error = bind_error

    def __call__(self, family, sock_type):
        self.calls.append((family, sock_type))
        sock = RecordingSocket(bind_error=self._bind_error)
        self.sockets.append(sock)
        return sock


class InlineThread:
    """Fake thread that never runs its target."""

    instances: list = []

    def __init__(self, target=None, name=None, daemon=None, stay_alive=False):
        self.target = target
        self.name = name
        self.daemon = daemon
        self._alive = False
        self.start_count = 0
        self.join_timeouts: list = []
        self._stay_alive = stay_alive
        InlineThread.instances.append(self)

    def start(self):
        self.start_count += 1
        self._alive = True

    def join(self, timeout=None):
        self.join_timeouts.append(timeout)
        if not self._stay_alive:
            self._alive = False

    def is_alive(self):
        return self._alive


class FakeDispatcher:
    """Fake dispatcher recording submit calls."""

    def __init__(self, outcome=None):
        self.calls: list = []
        self.outcome = outcome if outcome is not None else {"ok": True, "result": {"x": 1}}

    def submit(self, name, params=None, timeout_s=None, kind="tool"):
        self.calls.append({"name": name, "params": params, "timeout_s": timeout_s, "kind": kind})
        return self.outcome


class FakeAppFactory:
    """Fake app factory recording the adapter argument."""

    def __init__(self):
        self.calls: list = []
        self.sentinel = object()

    def __call__(self, adapter):
        self.calls.append(adapter)
        return self.sentinel


def _make_adapter(
    host="127.0.0.1",
    port=0,
    sock_factory=None,
    thread_factory=None,
    app_factory=None,
    dispatcher=None,
    stdout=None,
    stderr=None,
):
    server_mod = _import_adapter()
    sock_factory = sock_factory or RecordingSocketFactory()
    threads: list = []

    def tfactory(**kwargs):
        stay = getattr(tfactory, "stay_alive", False)
        thread = InlineThread(stay_alive=stay, **kwargs)
        threads.append(thread)
        return thread

    app_factory = app_factory or FakeAppFactory()
    dispatcher = dispatcher if dispatcher is not None else FakeDispatcher()
    stdout = stdout if stdout is not None else io.StringIO()
    stderr = stderr if stderr is not None else io.StringIO()
    ready_event = threading.Event()
    ready_event.set()
    adapter = server_mod.McpServerAdapter(
        dispatcher,
        host=host,
        port=port,
        stdout=stdout,
        stderr=stderr,
        socket_factory=sock_factory,
        thread_factory=tfactory,
        app_factory=app_factory,
        ready_event=ready_event,
    )
    return adapter, server_mod, sock_factory, threads, app_factory, stdout, stderr


def test_start_free_port_prints_one_port_line_and_binds_loopback():
    # Arrange
    InlineThread.instances.clear()
    adapter, _, sock_factory, threads, _, stdout, _ = _make_adapter(host="127.0.0.1", port=0)
    # Act
    result = adapter.start()
    # Assert
    assert result == 40000
    assert stdout.getvalue() == "MCP_PORT=40000\n"
    assert re.fullmatch(r"MCP_PORT=\d+\n", stdout.getvalue())
    sock = sock_factory.sockets[0]
    assert sock.bind_calls == [("127.0.0.1", 0)]
    assert sock.listen_calls == [128]
    assert threads[0].name == "favur2048-mcp"
    assert threads[0].daemon is True


def test_start_bind_host_is_loopback_only():
    # Arrange
    adapter, _, sock_factory, _, _, _, _ = _make_adapter(host="127.0.0.1", port=0)
    # Act
    adapter.start()
    # Assert
    hosts = [addr[0] for sock in sock_factory.sockets for addr in sock.bind_calls]
    assert hosts == ["127.0.0.1"]


def test_start_eaddrinuse_raises_and_prints_no_port_line():
    # Arrange
    err = OSError(errno.EADDRINUSE, "Address already in use")
    sock_factory = RecordingSocketFactory(bind_error=err)
    started_threads: list = []

    def tfactory(**kwargs):
        thread = InlineThread(**kwargs)
        started_threads.append(thread)
        return thread

    server_mod = _import_adapter()
    stdout, stderr = io.StringIO(), io.StringIO()
    adapter = server_mod.McpServerAdapter(
        FakeDispatcher(),
        host="127.0.0.1",
        port=50000,
        stdout=stdout,
        stderr=stderr,
        socket_factory=sock_factory,
        thread_factory=tfactory,
        app_factory=FakeAppFactory(),
    )
    # Act / Assert
    with pytest.raises(server_mod.AdapterStartError) as exc_info:
        adapter.start()
    assert "50000" in exc_info.value.reason
    assert stdout.getvalue() == ""
    assert started_threads == []
    assert adapter.port is None
    assert sock_factory.sockets[0].close_count == 1


def test_start_non_loopback_host_refused_before_socket():
    # Arrange
    server_mod = _import_adapter()
    sock_factory = RecordingSocketFactory()
    started: list = []
    stdout, stderr = io.StringIO(), io.StringIO()
    adapter = server_mod.McpServerAdapter(
        FakeDispatcher(),
        host="0.0.0.0",
        port=0,
        stdout=stdout,
        stderr=stderr,
        socket_factory=sock_factory,
        thread_factory=lambda **kw: started.append(kw) or InlineThread(**kw),
        app_factory=FakeAppFactory(),
    )
    # Act / Assert
    with pytest.raises(server_mod.AdapterStartError):
        adapter.start()
    assert sock_factory.calls == []
    assert stdout.getvalue() == ""
    assert started == []


def test_start_port_out_of_range_refused_before_socket():
    # Arrange
    server_mod = _import_adapter()
    sock_factory = RecordingSocketFactory()
    adapter = server_mod.McpServerAdapter(
        FakeDispatcher(),
        host="127.0.0.1",
        port=70000,
        stdout=io.StringIO(),
        stderr=io.StringIO(),
        socket_factory=sock_factory,
        thread_factory=lambda **kw: InlineThread(**kw),
        app_factory=FakeAppFactory(),
    )
    # Act / Assert
    with pytest.raises(server_mod.AdapterStartError):
        adapter.start()
    assert sock_factory.calls == []


def test_stop_twice_is_idempotent_and_bounded():
    # Arrange
    adapter, _, sock_factory, threads, _, _, _ = _make_adapter(host="127.0.0.1", port=0)
    adapter.start()
    thread = threads[0]
    # Act
    adapter.stop()
    first_joins = list(thread.join_timeouts)
    adapter.stop()
    # Assert
    assert first_joins == [3.0]
    assert thread.join_timeouts == [3.0]
    assert adapter.port is None
    assert sock_factory.sockets[0].close_count == 1
    assert not thread.is_alive()


def test_stop_times_out_with_one_log_line():
    # Arrange
    adapter, _, _, threads, _, _, stderr = _make_adapter(host="127.0.0.1", port=0)
    adapter.start()
    thread = threads[0]
    thread._stay_alive = True
    thread._alive = True
    # Act
    adapter.stop()
    # Assert
    assert thread.join_timeouts == [3.0]
    lines = stderr.getvalue().splitlines()
    assert len(lines) == 1
    assert lines[0].startswith("favur2048: instrumentation")
    assert "mcp stop timed out" in lines[0]


def test_stop_before_start_is_noop():
    # Arrange
    server_mod = _import_adapter()
    sock_factory = RecordingSocketFactory()
    stdout, stderr = io.StringIO(), io.StringIO()
    adapter = server_mod.McpServerAdapter(
        FakeDispatcher(),
        host="127.0.0.1",
        port=0,
        stdout=stdout,
        stderr=stderr,
        socket_factory=sock_factory,
        thread_factory=lambda **kw: InlineThread(**kw),
        app_factory=FakeAppFactory(),
    )
    # Act
    adapter.stop()
    # Assert
    assert sock_factory.calls == []
    assert stdout.getvalue() == ""
    assert stderr.getvalue() == ""


def test_registered_tool_names_equal_registry_enumeration():
    # Arrange
    from src.instrumentation.protocol import tool_descriptors

    captured = {}

    class CaptureFactory(FakeAppFactory):
        def __call__(self, adapter):
            server_mod = _import_adapter()
            captured.update(server_mod._build_handlers(adapter))
            return self.sentinel

    factory = CaptureFactory()
    adapter, server_mod, _, _, _, _, _ = _make_adapter(app_factory=factory)
    expected = [d["name"] for d in tool_descriptors()]
    # Act
    adapter.start()
    # Assert
    assert sorted(captured.keys()) == sorted(
        ["tools/list", "resources/list", "tools/call", "resources/read"]
    )
    listed = captured["tools/list"]()
    assert [t["name"] for t in listed["tools"]] == expected


def test_registered_resource_uris_equal_registry_enumeration():
    # Arrange
    from src.instrumentation.protocol import resource_descriptors

    captured = {}

    class CaptureFactory(FakeAppFactory):
        def __call__(self, adapter):
            server_mod = _import_adapter()
            captured.update(server_mod._build_handlers(adapter))
            return self.sentinel

    factory = CaptureFactory()
    adapter, _, _, _, _, _, _ = _make_adapter(app_factory=factory)
    expected = [d["uri"] for d in resource_descriptors()]
    # Act
    adapter.start()
    # Assert
    listed = captured["resources/list"]()
    assert [r["uri"] for r in listed["resources"]] == expected
    assert expected == ["game://state", "game://achievements"]


def test_adapter_source_contains_no_literal_tool_names_or_handlers():
    # Arrange
    from src.instrumentation.core.tools import TOOLS

    base = (
        pathlib.Path(__file__).resolve().parents[2]
        / "src"
        / "instrumentation"
        / "adapters"
        / "mcp_server"
    )
    server_text = (base / "server.py").read_text(encoding="utf-8")
    limits_text = (base / "limits.py").read_text(encoding="utf-8")
    combined = server_text + "\n" + limits_text
    # Act / Assert
    for name in TOOLS:
        assert ('"%s"' % name) not in combined
        assert ("'%s'" % name) not in combined
    assert "handle_" not in combined
    assert "tool_descriptors()" in server_text
    assert "resource_descriptors()" in server_text


def test_tools_call_routes_through_dispatcher_submit_and_maps_result():
    # Arrange
    from src.instrumentation.protocol import tool_call_result

    outcome = {"ok": True, "result": {"x": 1}}
    dispatcher = FakeDispatcher(outcome=outcome)
    server_mod = _import_adapter()
    stdout, stderr = io.StringIO(), io.StringIO()
    adapter = server_mod.McpServerAdapter(
        dispatcher,
        host="127.0.0.1",
        port=0,
        stdout=stdout,
        stderr=stderr,
        socket_factory=RecordingSocketFactory(),
        thread_factory=lambda **kw: InlineThread(**kw),
        app_factory=FakeAppFactory(),
    )
    handlers = server_mod._build_handlers(adapter)
    # Act
    result = asyncio.run(handlers["tools/call"]("get_state", {}))
    # Assert
    assert dispatcher.calls == [
        {"name": "get_state", "params": {}, "timeout_s": None, "kind": "tool"}
    ]
    assert result == tool_call_result(outcome)


def test_tools_call_failed_outcome_raises_jsonrpc_error_object():
    # Arrange
    from src.instrumentation.core.errors import CoreError, ErrorCode, to_envelope
    from src.instrumentation.protocol import error_object

    envelope = to_envelope(CoreError(ErrorCode.UNKNOWN_TOOL, "unknown tool: bogus"))
    dispatcher = FakeDispatcher(outcome={"ok": False, "error": envelope})
    server_mod = _import_adapter()
    adapter = server_mod.McpServerAdapter(
        dispatcher,
        host="127.0.0.1",
        port=0,
        stdout=io.StringIO(),
        stderr=io.StringIO(),
        socket_factory=RecordingSocketFactory(),
        thread_factory=lambda **kw: InlineThread(**kw),
        app_factory=FakeAppFactory(),
    )
    handlers = server_mod._build_handlers(adapter)
    # Act / Assert
    with pytest.raises(server_mod.SdkError) as exc_info:
        asyncio.run(handlers["tools/call"]("bogus", {}))
    assert exc_info.value.error == error_object(envelope)
    assert "Traceback" not in str(exc_info.value)


def test_resources_read_routes_through_dispatcher_submit_with_resource_kind():
    # Arrange
    from src.instrumentation.protocol import resource_read_result

    outcome = {"ok": True, "result": {"text": "{}"}}
    dispatcher = FakeDispatcher(outcome=outcome)
    server_mod = _import_adapter()
    adapter = server_mod.McpServerAdapter(
        dispatcher,
        host="127.0.0.1",
        port=0,
        stdout=io.StringIO(),
        stderr=io.StringIO(),
        socket_factory=RecordingSocketFactory(),
        thread_factory=lambda **kw: InlineThread(**kw),
        app_factory=FakeAppFactory(),
    )
    handlers = server_mod._build_handlers(adapter)
    # Act
    result = asyncio.run(handlers["resources/read"]("game://state"))
    # Assert
    assert dispatcher.calls == [
        {"name": "game://state", "params": None, "timeout_s": None, "kind": "resource"}
    ]
    assert result == resource_read_result("game://state", outcome)


def test_inbound_guard_rejects_over_64k_with_invalid_request_and_passes_under():
    # Arrange
    _import_adapter()
    import src.instrumentation.adapters.mcp_server.limits as limits_mod

    downstream_calls: list = []

    async def downstream(scope, receive, send):
        message = await receive()
        downstream_calls.append(message.get("body", b""))
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    guard = limits_mod.InboundGuard(downstream)
    scope = {"type": "http", "method": "POST", "path": "/mcp"}

    def make_receive(body: bytes):
        sent = {"done": False}

        async def receive():
            if not sent["done"]:
                sent["done"] = True
                return {"type": "http.request", "body": body, "more_body": False}
            return {"type": "http.disconnect"}

        return receive

    sent_messages: list = []

    async def send(message):
        sent_messages.append(message)

    # Act: 65536 passes
    asyncio.run(guard(scope, make_receive(b"a" * 65536), send))
    # Assert
    assert downstream_calls == [b"a" * 65536]
    # Act: 65537 rejected
    downstream_calls.clear()
    sent_messages.clear()
    asyncio.run(guard(scope, make_receive(b"a" * 65537), send))
    # Assert
    assert downstream_calls == []
    bodies = [m.get("body", b"") for m in sent_messages if m["type"] == "http.response.body"]
    assert len(bodies) == 1
    import json as _json

    payload = _json.loads(bodies[0].decode("utf-8"))
    assert sent_messages[0]["status"] == 200
    assert payload["jsonrpc"] == "2.0"
    assert payload["id"] is None
    assert payload["error"]["data"]["code"] == "INVALID_REQUEST"
    assert payload["error"]["message"] == "inbound message exceeds 65536 bytes"


def test_inbound_guard_rejects_over_transport_cap_with_413():
    # Arrange
    import src.instrumentation.adapters.mcp_server.limits as limits_mod

    downstream_calls: list = []

    async def downstream(scope, receive, send):
        downstream_calls.append(True)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    guard = limits_mod.InboundGuard(downstream)
    scope = {"type": "http", "method": "POST", "path": "/mcp"}
    body = b"a" * (limits_mod.TRANSPORT_MAX_BYTES + 1)

    async def receive():
        if not hasattr(receive, "done"):
            receive.done = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    sent: list = []

    async def send(message):
        sent.append(message)

    # Act
    asyncio.run(guard(scope, receive, send))
    # Assert
    assert sent[0]["status"] == 413
    assert downstream_calls == []
    bodies = [m.get("body", b"") for m in sent if m["type"] == "http.response.body"]
    assert len(bodies) == 1
    payload = _json.loads(bodies[0].decode("utf-8"))
    assert payload["jsonrpc"] == "2.0"
    assert payload["id"] is None
    assert payload["error"]["data"]["code"] == "INVALID_REQUEST"
    assert payload["error"]["message"] == "inbound message too large"


def test_requirements_instrumentation_pins_mcp_and_websockets():
    # Arrange
    path = pathlib.Path(__file__).resolve().parents[2] / "requirements-instrumentation.txt"
    lines = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    # Act / Assert
    assert "mcp>=2.2.0,<3.0" in lines
    assert any(ln.startswith("uvicorn>=0.31.1,<1.0") for ln in lines)
    assert "websockets>=13.0,<14.0" in lines
    assert not any("taketurn" in ln for ln in lines)


def test_shipped_requirements_unchanged():
    # Arrange
    path = pathlib.Path(__file__).resolve().parents[2] / "requirements.txt"
    lines = [
        ln.strip()
        for ln in path.read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    # Act / Assert
    assert set(lines) == {"pygame==2.6.1", "PyInstaller==6.20.0"}
    assert not any(ln.startswith("mcp") for ln in lines)
