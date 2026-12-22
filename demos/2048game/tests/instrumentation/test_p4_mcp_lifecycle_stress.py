"""Gated MCP server adapter lifecycle stress tests (Phase 4 Sprint 1 Task 1, ADR-401/ADR-404).

Headless, deterministic, stdlib + pytest + uvicorn only (no mcp SDK or pygame import).
All racing points are synchronized with threading.Event/Barrier gates and bounded joins.
"""

from __future__ import annotations

import asyncio
import io
import json
import select
import socket
import threading
import time
from typing import Any

import pytest

from src.instrumentation.adapters._errors import AdapterStartError
from src.instrumentation.adapters.mcp_server import server as mcp_server_mod
from src.instrumentation.adapters.mcp_server.limits import InboundGuard
from src.instrumentation.adapters.mcp_server.server import ADAPTER_JOIN_TIMEOUT_S, McpServerAdapter
from src.instrumentation.protocol import INBOUND_MAX_BYTES

JOIN_TIMEOUT_S = 5.0


def _wait_until(
    predicate: Any, timeout_s: float = JOIN_TIMEOUT_S, message: str = "condition timed out"
) -> None:
    """Poll predicate until truthy or raise TimeoutError."""
    deadline = time.monotonic() + timeout_s
    pause = threading.Event()
    while time.monotonic() < deadline:
        if predicate():
            return
        pause.wait(0.005)
    if predicate():
        return
    raise TimeoutError(message)


def _port_accepts(port: int) -> bool:
    """Return True if 127.0.0.1:<port> accepts a TCP connection."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(0.2)
    try:
        return sock.connect_ex(("127.0.0.1", port)) == 0
    finally:
        sock.close()


def _post_mcp(port: int, body: bytes = b"{}") -> None:
    """Send a single POST /mcp request over loopback, ignoring shutdown disconnects."""
    req = (
        f"POST /mcp HTTP/1.1\r\n"
        f"Host: 127.0.0.1:{port}\r\n"
        f"Content-Type: application/json\r\n"
        f"Content-Length: {len(body)}\r\n"
        f"Connection: close\r\n\r\n"
    ).encode("ascii") + body
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(3.0)
    try:
        sock.connect(("127.0.0.1", port))
        sock.sendall(req)
        while sock.recv(4096):
            pass
    except OSError:
        pass
    finally:
        sock.close()


class GatedThreadFactory:
    """Thread factory that gates the worker before invoking target."""

    def __init__(self) -> None:
        self.worker_entered = threading.Event()
        self.release_worker = threading.Event()
        self.threads: list[threading.Thread] = []

    def __call__(
        self, *, target: Any, name: str | None = None, daemon: bool | None = None
    ) -> threading.Thread:
        def _gated() -> None:
            self.worker_entered.set()
            self.release_worker.wait(timeout=JOIN_TIMEOUT_S)
            target()

        thread = threading.Thread(target=_gated, name=name, daemon=daemon)
        self.threads.append(thread)
        return thread


class RecordingSocketFactory:
    """Socket factory wrapping real sockets and recording every created instance."""

    def __init__(self) -> None:
        self.sockets: list[socket.socket] = []

    def __call__(self, family: int, sock_type: int) -> socket.socket:
        sock = socket.socket(family, sock_type)
        self.sockets.append(sock)
        return sock


class BlockingDispatcher:
    """Fake dispatcher whose submit() blocks on a threading.Event gate."""

    def __init__(self) -> None:
        self.submit_entered = threading.Event()
        self.release = threading.Event()
        self.timed_out = False

    def submit(
        self, name: str, params: Any = None, timeout_s: Any = None, kind: str = "tool"
    ) -> dict[str, Any]:
        self.submit_entered.set()
        released = self.release.wait(timeout=2.0)
        if not released:
            self.timed_out = True
        return {"ok": False, "error": {"code": "INTERNAL", "message": "stopped"}}


class MinimalApp:
    """Minimal ASGI app supporting lifespan gating, dispatcher calls, and hung handlers."""

    def __init__(
        self,
        *,
        lifespan_entered: threading.Event | None = None,
        release_lifespan: threading.Event | None = None,
        dispatcher: Any = None,
        handler_entered: threading.Event | None = None,
        never_return: bool = False,
    ) -> None:
        self._lifespan_entered = lifespan_entered
        self._release_lifespan = release_lifespan
        self._dispatcher = dispatcher
        self._handler_entered = handler_entered
        self._never_return = never_return

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        scope_type = scope.get("type")
        if scope_type == "lifespan":
            while True:
                message = await receive()
                msg_type = message.get("type")
                if msg_type == "lifespan.startup":
                    if self._lifespan_entered is not None:
                        self._lifespan_entered.set()
                    if self._release_lifespan is not None:
                        await asyncio.to_thread(self._release_lifespan.wait, JOIN_TIMEOUT_S)
                    await send({"type": "lifespan.startup.complete"})
                elif msg_type == "lifespan.shutdown":
                    await send({"type": "lifespan.shutdown.complete"})
                    return
        if scope_type == "http":
            while True:
                message = await receive()
                if message.get("type") != "http.request" or not message.get("more_body", False):
                    break
            if self._handler_entered is not None:
                self._handler_entered.set()
            if self._never_return:
                await asyncio.Event().wait()
            if self._dispatcher is not None:
                await asyncio.to_thread(
                    self._dispatcher.submit, "get_state", {}, timeout_s=None, kind="tool"
                )
            body = b'{"ok":true}'
            await send(
                {
                    "type": "http.response.start",
                    "status": 200,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode("ascii")),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})


class FailingLifespanApp:
    """Minimal ASGI app whose lifespan startup fails immediately."""

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") == "lifespan":
            message = await receive()
            if message.get("type") == "lifespan.startup":
                await send(
                    {"type": "lifespan.startup.failed", "message": "injected startup failure"}
                )
            return
        await send({"type": "http.response.start", "status": 500, "headers": []})
        await send({"type": "http.response.body", "body": b""})


def _parse_http_response(raw: bytes) -> tuple[int, dict[str, Any]]:
    """Parse a minimal HTTP/1.1 JSON response into (status_code, json_body)."""
    header_bytes, _, body_bytes = raw.partition(b"\r\n\r\n")
    status_line = header_bytes.split(b"\r\n", 1)[0].decode("ascii", errors="replace")
    status_code = int(status_line.split(" ", 2)[1])
    return status_code, json.loads(body_bytes.decode("utf-8"))


# TR-1 (AC-1 / QAC-1.1000000)
def test_immediate_stop_while_worker_gated_before_serve_ends_stopped() -> None:
    # Arrange
    thread_factory = GatedThreadFactory()
    sock_factory = RecordingSocketFactory()
    stdout = io.StringIO()
    stderr = io.StringIO()
    adapter = McpServerAdapter(
        dispatcher=object(),
        host="127.0.0.1",
        port=0,
        stdout=stdout,
        stderr=stderr,
        socket_factory=sock_factory,
        thread_factory=thread_factory,
        app_factory=lambda _a: MinimalApp(),
    )
    start_result: dict[str, Any] = {"port": None, "error": None}

    def _run_start() -> None:
        try:
            start_result["port"] = adapter.start()
        except BaseException as exc:  # noqa: BLE001
            start_result["error"] = exc

    thread_a = threading.Thread(target=_run_start, daemon=True)
    thread_b = threading.Thread(target=adapter.stop, daemon=True)

    # Act
    try:
        thread_a.start()
        assert thread_factory.worker_entered.wait(
            timeout=JOIN_TIMEOUT_S
        ), "worker never entered gate"
        bound_port = sock_factory.sockets[0].getsockname()[1]
        assert adapter.state == "STARTING"

        thread_b.start()
        _wait_until(
            lambda: adapter.state == "STOPPING", JOIN_TIMEOUT_S, "adapter did not enter STOPPING"
        )
        thread_factory.release_worker.set()

        thread_b.join(timeout=JOIN_TIMEOUT_S)
        thread_a.join(timeout=JOIN_TIMEOUT_S)
        assert not thread_b.is_alive(), "stop() thread did not finish within budget"
        assert not thread_a.is_alive(), "start() thread did not finish within budget"

        # Assert
        assert adapter.state == "STOPPED"
        assert adapter.stop_transitions == 1
        assert not thread_factory.threads[0].is_alive()
        assert not _port_accepts(bound_port)
        assert stdout.getvalue() == ""
        assert isinstance(start_result["error"], AdapterStartError)
        assert "stopped before ready" in str(start_result["error"])
    finally:
        thread_factory.release_worker.set()
        adapter.stop()
        if thread_b.ident is not None:
            thread_b.join(timeout=JOIN_TIMEOUT_S)
        if thread_a.ident is not None:
            thread_a.join(timeout=JOIN_TIMEOUT_S)


# TR-2 (AC-7 supporting)
def test_four_concurrent_stop_callers_transition_stopped_once() -> None:
    # Arrange
    stdout = io.StringIO()
    stderr = io.StringIO()
    adapter = McpServerAdapter(
        dispatcher=object(),
        host="127.0.0.1",
        port=0,
        stdout=stdout,
        stderr=stderr,
        app_factory=lambda _a: MinimalApp(),
    )
    adapter.start()
    barrier = threading.Barrier(4)
    errors: list[BaseException] = []

    def _caller() -> None:
        try:
            barrier.wait(timeout=JOIN_TIMEOUT_S)
            adapter.stop()
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    callers = [threading.Thread(target=_caller, daemon=True) for _ in range(4)]

    # Act
    try:
        for t in callers:
            t.start()
        for t in callers:
            t.join(timeout=JOIN_TIMEOUT_S)
            assert not t.is_alive(), "concurrent stop caller did not finish"

        # Assert
        assert errors == []
        assert adapter.state == "STOPPED"
        assert adapter.stop_transitions == 1
        assert adapter.port is None
    finally:
        adapter.stop()


# TR-3 (AC-3 / QAC-1.1000002)
def test_port_line_absent_while_lifespan_startup_gated_and_printed_once_after() -> None:
    # Arrange
    lifespan_entered = threading.Event()
    release_lifespan = threading.Event()
    stdout = io.StringIO()
    stderr = io.StringIO()
    adapter = McpServerAdapter(
        dispatcher=object(),
        host="127.0.0.1",
        port=0,
        stdout=stdout,
        stderr=stderr,
        app_factory=lambda _a: MinimalApp(
            lifespan_entered=lifespan_entered,
            release_lifespan=release_lifespan,
        ),
    )
    start_result: dict[str, Any] = {"port": None, "error": None}

    def _run_start() -> None:
        try:
            start_result["port"] = adapter.start()
        except BaseException as exc:  # noqa: BLE001
            start_result["error"] = exc

    thread_a = threading.Thread(target=_run_start, daemon=True)

    # Act
    try:
        thread_a.start()
        assert lifespan_entered.wait(timeout=JOIN_TIMEOUT_S), "lifespan startup never entered"
        before_release = stdout.getvalue()

        release_lifespan.set()
        thread_a.join(timeout=JOIN_TIMEOUT_S)
        assert not thread_a.is_alive(), "start() did not finish after lifespan release"
        assert start_result["error"] is None, f"unexpected start error: {start_result['error']}"
        port = start_result["port"]
        after_release = stdout.getvalue()

        # Assert
        assert before_release == ""
        assert after_release == f"MCP_PORT={port}\n"
        assert adapter.state == "READY"
        assert adapter.port == port
    finally:
        release_lifespan.set()
        adapter.stop()
        if thread_a.ident is not None:
            thread_a.join(timeout=JOIN_TIMEOUT_S)


# TR-4 (AC-4 / QAC-1.1000003)
def test_serve_failure_after_bind_leaves_failed_socket_closed_no_port_line() -> None:
    # Arrange
    sock_factory = RecordingSocketFactory()
    stdout = io.StringIO()
    stderr = io.StringIO()
    adapter = McpServerAdapter(
        dispatcher=object(),
        host="127.0.0.1",
        port=0,
        stdout=stdout,
        stderr=stderr,
        socket_factory=sock_factory,
        app_factory=lambda _a: FailingLifespanApp(),
    )

    # Act / Assert
    try:
        with pytest.raises(AdapterStartError):
            adapter.start()
        assert adapter.state == "FAILED"
        assert len(sock_factory.sockets) == 1
        assert sock_factory.sockets[0].fileno() == -1
        assert stdout.getvalue() == ""
        assert adapter.port is None
        adapter.stop()
    finally:
        adapter.stop()


# TR-5 (AC-2 / QAC-1.1000001)
def test_in_flight_tool_call_stop_returns_below_join_budget() -> None:
    # Arrange
    dispatcher = BlockingDispatcher()
    stdout = io.StringIO()
    stderr = io.StringIO()
    adapter = McpServerAdapter(
        dispatcher=dispatcher,
        host="127.0.0.1",
        port=0,
        stdout=stdout,
        stderr=stderr,
        app_factory=lambda _a: MinimalApp(dispatcher=dispatcher),
    )
    port = adapter.start()
    client = threading.Thread(
        target=_post_mcp, args=(port, b'{"method":"tools/call"}'), daemon=True
    )
    stop_thread = threading.Thread(target=adapter.stop, daemon=True)

    # Act
    try:
        client.start()
        assert dispatcher.submit_entered.wait(
            timeout=JOIN_TIMEOUT_S
        ), "in-flight tool call never reached dispatcher"

        t0 = time.monotonic()
        stop_thread.start()
        _wait_until(
            lambda: adapter.state == "STOPPING", JOIN_TIMEOUT_S, "adapter did not enter STOPPING"
        )
        dispatcher.release.set()
        stop_thread.join(timeout=JOIN_TIMEOUT_S)
        elapsed = time.monotonic() - t0

        # Assert
        assert not stop_thread.is_alive(), "stop() did not finish within budget"
        assert (
            elapsed < ADAPTER_JOIN_TIMEOUT_S
        ), f"stop() took {elapsed:.3f}s, expected < {ADAPTER_JOIN_TIMEOUT_S}s"
        assert adapter.state == "STOPPED"
        assert not dispatcher.timed_out
    finally:
        dispatcher.release.set()
        adapter.stop()
        if stop_thread.ident is not None:
            stop_thread.join(timeout=JOIN_TIMEOUT_S)


# TR-6 (AC-8 supporting)
def test_never_returning_handler_stop_below_budget_and_thread_is_daemon() -> None:
    # Arrange
    handler_entered = threading.Event()
    captured_threads: list[threading.Thread] = []

    def _recording_thread_factory(
        *, target: Any, name: str | None = None, daemon: bool | None = None
    ) -> threading.Thread:
        thread = threading.Thread(target=target, name=name, daemon=daemon)
        captured_threads.append(thread)
        return thread

    stdout = io.StringIO()
    stderr = io.StringIO()
    adapter = McpServerAdapter(
        dispatcher=object(),
        host="127.0.0.1",
        port=0,
        stdout=stdout,
        stderr=stderr,
        thread_factory=_recording_thread_factory,
        app_factory=lambda _a: MinimalApp(handler_entered=handler_entered, never_return=True),
    )
    port = adapter.start()
    client = threading.Thread(target=_post_mcp, args=(port, b"{}"), daemon=True)

    # Act
    try:
        client.start()
        assert handler_entered.wait(
            timeout=JOIN_TIMEOUT_S
        ), "never-returning handler was not entered"

        t0 = time.monotonic()
        adapter.stop()
        elapsed = time.monotonic() - t0

        # Assert
        assert (
            elapsed < ADAPTER_JOIN_TIMEOUT_S
        ), f"stop() took {elapsed:.3f}s, expected < {ADAPTER_JOIN_TIMEOUT_S}s"
        assert adapter.state == "STOPPED"
        assert len(captured_threads) == 1
        assert captured_threads[0].daemon is True
    finally:
        adapter.stop()


# TR-7 (AC-5 / QAC-1.1000004)
def test_fifty_immediate_start_stop_cycles_leak_no_thread_or_socket() -> None:
    # Arrange
    before = {t.ident for t in threading.enumerate() if t.name.startswith("favur2048-mcp")}
    ports: list[int] = []
    states: list[str] = []

    # Act
    for _ in range(50):
        adapter = McpServerAdapter(
            dispatcher=object(),
            host="127.0.0.1",
            port=0,
            stdout=io.StringIO(),
            stderr=io.StringIO(),
            app_factory=lambda _a: MinimalApp(),
        )
        port = adapter.start()
        ports.append(port)
        adapter.stop()
        states.append(adapter.state)

    # Assert
    after = {t.ident for t in threading.enumerate() if t.name.startswith("favur2048-mcp")}
    assert after == before == set()
    assert all(not _port_accepts(p) for p in ports)
    assert all(s == "STOPPED" for s in states)


# TR-8 part (a) — deterministic ASGI-level read deadline (AC-6 / QAC-1.1000005)
def test_inbound_guard_read_deadline_returns_frozen_error_and_bounded_buffering() -> None:
    # Arrange
    downstream_called = False
    sent: list[dict[str, Any]] = []
    chunk_sent = False

    async def _downstream(scope: dict[str, Any], receive: Any, send: Any) -> None:
        nonlocal downstream_called
        downstream_called = True

    async def _receive() -> dict[str, Any]:
        nonlocal chunk_sent
        if not chunk_sent:
            chunk_sent = True
            return {"type": "http.request", "body": b"a" * 1024, "more_body": True}
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    async def _send(message: dict[str, Any]) -> None:
        sent.append(message)

    guard = InboundGuard(_downstream, read_deadline_s=0.2)
    scope = {"type": "http", "method": "POST", "path": "/mcp"}

    # Act
    asyncio.run(guard(scope, _receive, _send))

    # Assert
    assert not downstream_called
    assert len(sent) == 2
    assert sent[0]["status"] == 200
    payload = json.loads(sent[1]["body"].decode("utf-8"))
    assert payload["error"]["data"]["code"] == "INVALID_REQUEST"
    assert guard.max_buffered_bytes == 1024
    assert guard.max_buffered_bytes <= INBOUND_MAX_BYTES


# TR-8 part (b) — adapter-level socket trickle integration confirmation (AC-6 / QAC-1.1000005)
def test_slow_body_past_read_deadline_returns_frozen_error_and_bounded_buffering() -> None:
    # Arrange
    stdout = io.StringIO()
    stderr = io.StringIO()
    adapter = McpServerAdapter(
        dispatcher=object(),
        host="127.0.0.1",
        port=0,
        stdout=stdout,
        stderr=stderr,
        app_factory=lambda _a: MinimalApp(),
    )
    port = adapter.start()
    total_len = 20 * 1024
    headers = (
        f"POST /mcp HTTP/1.1\r\n"
        f"Host: 127.0.0.1:{port}\r\n"
        f"Content-Type: application/json\r\n"
        f"Content-Length: {total_len}\r\n"
        f"Connection: close\r\n\r\n"
    ).encode("ascii")

    # Act
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(3.0)
    try:
        sock.connect(("127.0.0.1", port))
        sock.sendall(headers)
        for _ in range(13):
            try:
                sock.sendall(b"x" * 1024)
            except OSError:
                break
            readable, _, _ = select.select([sock], [], [], 0.2)
            if readable:
                break

        chunks: list[bytes] = []
        while True:
            try:
                data = sock.recv(4096)
            except OSError:
                break
            if not data:
                break
            chunks.append(data)
        raw = b"".join(chunks)
        buffered = adapter.max_buffered_bytes
    finally:
        sock.close()
        adapter.stop()

    # Assert
    assert raw, "expected HTTP response after read deadline"
    status_code, payload = _parse_http_response(raw)
    assert status_code == 200
    assert payload["error"]["data"]["code"] == "INVALID_REQUEST"
    assert buffered <= INBOUND_MAX_BYTES


# RF-9c7363f9 (Phase 4 Sprint 2 Task 9)
def test_start_readiness_wait_is_bounded_and_raises_adapter_start_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Bounded readiness wait fails with AdapterStartError when worker never signals ready."""

    class _NoOpThread:
        def start(self) -> None:
            return None

        def is_alive(self) -> bool:
            return False

        def join(self, timeout: float | None = None) -> None:
            del timeout

    # Arrange
    monkeypatch.setattr(mcp_server_mod, "ADAPTER_JOIN_TIMEOUT_S", 0.05)
    ready_event = threading.Event()
    stdout = io.StringIO()
    stderr = io.StringIO()
    adapter = McpServerAdapter(
        dispatcher=object(),
        host="127.0.0.1",
        port=0,
        stdout=stdout,
        stderr=stderr,
        app_factory=lambda _a: MinimalApp(),
        thread_factory=lambda **_kwargs: _NoOpThread(),
        ready_event=ready_event,
    )
    outcome: dict[str, Any] = {}

    def _run_start() -> None:
        t0 = time.monotonic()
        try:
            outcome["port"] = adapter.start()
        except Exception as exc:  # noqa: BLE001 -- test captures outcome
            outcome["error"] = exc
        finally:
            outcome["elapsed"] = time.monotonic() - t0

    # Act
    caller = threading.Thread(target=_run_start, daemon=True)
    caller.start()
    try:
        caller.join(timeout=1.0)
        finished = not caller.is_alive()
    finally:
        ready_event.set()
        caller.join(timeout=1.0)

    # Assert
    assert finished, "McpServerAdapter.start() blocked past the bounded readiness wait"
    assert isinstance(outcome.get("error"), AdapterStartError)
    assert adapter.state == "FAILED"
    assert "MCP_PORT=" not in stdout.getvalue()
    assert outcome["elapsed"] < 1.0
