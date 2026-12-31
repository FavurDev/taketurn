"""Red-phase integration suite for tt.sessions facade (Phase 6 Sprint 1 Task 3).

All tests are expected to FAIL/ERROR (red) until SessionsFacade,
tt.sessions, start_ttic_listener, and the attach_mcp endpoint-only
fix exist. Headless, deterministic, loopback-only; AAA-structured.

Not-yet-existing attributes are reached via getattr() so mypy --strict
stays clean while the runtime still raises AttributeError (red).
"""

from __future__ import annotations

import socket
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from taketurn import TakeTurn
from taketurn.errors import (
    EndpointPolicyError,
    InstrumentUnavailableError,
    ProtocolVersionUnsupportedError,
)
from taketurn.instrument.models import (
    ContentBlock,
    HttpEndpoint,
    ProviderHandshake,
    ResourceContent,
    ResourceDescriptor,
    ToolDescriptor,
    ToolResult,
)
from tests.fixtures.fake_target import FakeTarget


def _start_http_inprocess(port: int) -> tuple[Any, Any]:
    """Start the loopback MCP fixture in-process on a background thread.

    Returns (server_thread, shutdown_fn); the uvicorn server serves
    streamable-http on 127.0.0.1:<port> until shutdown_fn() is called.
    """
    import threading

    import uvicorn

    from tests.fixtures.mcp_fixture_server import create_fixture_server

    server = create_fixture_server(target_revision="2026-07-28")
    app = server.streamable_http_app()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    uvi = uvicorn.Server(config)
    thread = threading.Thread(target=uvi.run, daemon=True)
    thread.start()
    _wait_port(port)
    return uvi, thread


def _make_tt(tmp_path: Path) -> TakeTurn:
    """Build a TakeTurn facade on an isolated storage root."""
    return TakeTurn(storage_root=tmp_path / "store")


def _sessions(tt: TakeTurn) -> Any:
    """Reach the not-yet-existing tt.sessions namespace (red at HEAD)."""
    return getattr(tt, "sessions")


def _start_listener(tt: TakeTurn, *args: Any, **kwargs: Any) -> Any:
    """Reach the not-yet-existing start_ttic_listener (red at HEAD)."""
    return getattr(tt.instrument, "start_ttic_listener")(*args, **kwargs)


def _stop_listener(tt: TakeTurn) -> None:
    """Stop the TTIC listener via the handle (ADR-610: stop lives on the handle)."""
    handle = getattr(tt.instrument, "_ttic_handle")
    if handle is not None:
        handle.stop()


def _service(tt: TakeTurn) -> Any:
    """Reach the instrument service behind the instrument facade."""
    return getattr(tt.instrument, "_service")


class _StaleRevisionProvider:
    """InstrumentProvider double offering a stale protocol revision."""

    def __init__(self, protocol_version: str = "2025-06-18") -> None:
        self.protocol_version = protocol_version

    async def connect(self, timeout_ms: int) -> ProviderHandshake:
        return ProviderHandshake(provider_kind="mcp", protocol_version=self.protocol_version)

    async def list_tools(self, timeout_ms: int) -> tuple[ToolDescriptor, ...]:
        return ()

    async def call_tool(
        self, name: str, arguments: Mapping[str, Any], timeout_ms: int
    ) -> ToolResult:
        return ToolResult(content=(ContentBlock(text="ok"),))

    async def list_resources(self, timeout_ms: int) -> tuple[ResourceDescriptor, ...]:
        return ()

    async def read_resource(self, uri: str, timeout_ms: int) -> ResourceContent:
        return ResourceContent(uri=uri, text="body")

    async def close(self) -> None:
        return None


def _free_port() -> int:
    """Return a free loopback port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_port(port: int, deadline_s: float = 15.0) -> None:
    """Poll until the loopback port accepts connections."""
    start = time.monotonic()
    while time.monotonic() - start < deadline_s:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return
        except OSError:
            time.sleep(0.1)
    raise AssertionError(f"fixture server did not open port {port}")


def test_sessions_surface_exact_attribute_set(tmp_path: Path) -> None:
    """VC-1.1: tt.sessions exposes exactly {create, attach, list, get, close}."""
    # Arrange
    tt = _make_tt(tmp_path)
    try:
        # Act
        surface = _sessions(tt)
        names = {name for name in dir(surface) if not name.startswith("_")}
        # Assert
        assert names == {"create", "attach", "list", "get", "close"}
    finally:
        tt.shutdown()


def test_sessions_delegation_spies_single_identical_calls(tmp_path: Path) -> None:
    """VC-1.1: each facade method delegates once with identical args."""
    # Arrange
    tt = _make_tt(tmp_path)
    calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    class _Spy:
        def _record(self, name: str, *args: Any, **kwargs: Any) -> Any:
            calls.append((name, args, kwargs))
            raise RuntimeError(f"spy-stop:{name}")

        def create(self, *args: Any, **kwargs: Any) -> Any:
            return self._record("create", *args, **kwargs)

        def attach(self, *args: Any, **kwargs: Any) -> Any:
            return self._record("attach", *args, **kwargs)

        def list_active(self, *args: Any, **kwargs: Any) -> Any:
            return self._record("list_active", *args, **kwargs)

        def get(self, *args: Any, **kwargs: Any) -> Any:
            return self._record("get", *args, **kwargs)

        def close(self, *args: Any, **kwargs: Any) -> Any:
            return self._record("close", *args, **kwargs)

    object.__setattr__(tt, "_sessions", _Spy())
    target = FakeTarget()
    try:
        # Act / Assert
        with pytest.raises(RuntimeError, match="spy-stop:create"):
            _sessions(tt).create(target)
        with pytest.raises(RuntimeError, match="spy-stop:attach"):
            _sessions(tt).attach(target)
        with pytest.raises(RuntimeError, match="spy-stop:list_active"):
            _sessions(tt).list()
        with pytest.raises(RuntimeError, match="spy-stop:get"):
            _sessions(tt).get("sid-1")
        with pytest.raises(RuntimeError, match="spy-stop:close"):
            _sessions(tt).close("sid-1")
        assert [name for name, _, _ in calls] == ["create", "attach", "list_active", "get", "close"]
        assert calls[0][1] == (target,)
    finally:
        tt.shutdown()


def test_sessions_lifecycle_create_list_get_close(tmp_path: Path) -> None:
    """VC-1.2: create -> list -> get -> close lifecycle against FakeTarget."""
    # Arrange
    tt = _make_tt(tmp_path)
    target = FakeTarget()
    try:
        # Act
        session_id = _sessions(tt).create(target)
        listed = _sessions(tt).list()
        fetched = _sessions(tt).get(session_id)
        report = _sessions(tt).close(session_id)
        # Assert
        assert [summary.session_id for summary in listed] == [session_id]
        assert fetched.session_id == session_id
        assert str(fetched.status) == "ACTIVE"
        assert report.session_id == session_id
        assert _sessions(tt).list() == []
    finally:
        tt.shutdown()


def test_sessions_close_leaves_target_alive(tmp_path: Path) -> None:
    """VC-1.2: target stays alive after close (release path is clean)."""
    # Arrange
    tt = _make_tt(tmp_path)
    target = FakeTarget()
    try:
        # Act
        session_id = _sessions(tt).create(target)
        _sessions(tt).close(session_id)
        # Assert
        assert target.alive is True
    finally:
        tt.shutdown()


def test_attach_mcp_endpoint_only_loopback_no_tt132(tmp_path: Path) -> None:
    """VC-1.3: endpoint-only attach over loopback completes without TT-132."""
    # Arrange
    tt = _make_tt(tmp_path)
    port = _free_port()
    uvi, thread = _start_http_inprocess(port)
    try:
        target = FakeTarget()
        session_id = _sessions(tt).create(target)
        endpoint = HttpEndpoint(url=f"http://127.0.0.1:{port}/mcp")
        # Act
        handshake = tt._runtime.run(_service(tt).attach_mcp(session_id, endpoint))
        # Assert
        assert handshake.provider_kind == "mcp"
        assert handshake.protocol_version == "2026-07-28"
    finally:
        uvi.should_exit = True
        thread.join(timeout=15)
        tt.shutdown()


def test_attach_mcp_genuine_revision_mismatch_raises_tt132(tmp_path: Path) -> None:
    """VC-1.3: genuine revision mismatch still raises TT-132."""
    # Arrange
    tt = _make_tt(tmp_path)
    try:
        target = FakeTarget()
        session_id = _sessions(tt).create(target)
        stale = _StaleRevisionProvider(protocol_version="2025-06-18")
        # Act / Assert
        with pytest.raises(ProtocolVersionUnsupportedError) as exc_info:
            tt._runtime.run(_service(tt).attach_mcp(session_id, provider=stale))
        assert exc_info.value.code == "TT-132"
    finally:
        tt.shutdown()


def test_start_ttic_listener_twice_returns_same_handle(tmp_path: Path) -> None:
    """VC-1.4: starting the listener twice returns the same handle."""
    # Arrange
    tt = _make_tt(tmp_path)
    try:
        # Act
        first = _start_listener(tt)
        second = _start_listener(tt)
        # Assert
        assert first is second
        assert getattr(tt.instrument, "_ttic_handle") is first
    finally:
        _stop_listener(tt)
        tt.shutdown()


@pytest.mark.flaky(reruns=3)
def test_ttic_listener_stop_bounded_and_idempotent(tmp_path: Path) -> None:
    """VC-1.4: stop() is bounded and idempotent."""
    # Arrange
    tt = _make_tt(tmp_path)
    try:
        _start_listener(tt)
        # Act
        start = time.monotonic()
        _stop_listener(tt)
        _stop_listener(tt)
        elapsed = time.monotonic() - start
        # Assert
        assert elapsed < 15.0
        assert getattr(tt.instrument, "_ttic_handle") is None
    finally:
        tt.shutdown()


def test_ttic_listener_non_loopback_host_raises_tt131(tmp_path: Path) -> None:
    """TT-131: non-loopback listener host is refused."""
    # Arrange
    tt = _make_tt(tmp_path)
    try:
        # Act / Assert
        with pytest.raises(EndpointPolicyError) as exc_info:
            _start_listener(tt, host="203.0.113.7")
        assert exc_info.value.code == "TT-131"
    finally:
        tt.shutdown()


def test_ttic_listener_missing_websockets_raises_tt130(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TT-130: patched-out websockets import raises InstrumentUnavailableError."""
    # Arrange
    import builtins

    tt = _make_tt(tmp_path)
    real_import = builtins.__import__

    def _blocked(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "taketurn.instrument.ttic.listener" or name.startswith("websockets"):
            raise ImportError(f"blocked:{name}")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _blocked)
    try:
        # Act / Assert
        with pytest.raises(InstrumentUnavailableError) as exc_info:
            _start_listener(tt)
        assert exc_info.value.code == "TT-130"
    finally:
        tt.shutdown()


def test_no_ttic_state_on_instrument_service(tmp_path: Path) -> None:
    """Design correction: handle state lives on InstrumentFacade, not the service."""
    # Arrange
    tt = _make_tt(tmp_path)
    try:
        # Act
        _start_listener(tt)
        # Assert
        assert not hasattr(_service(tt), "_ttic_handle")
        assert getattr(tt.instrument, "_ttic_handle") is not None
    finally:
        _stop_listener(tt)
        tt.shutdown()


def test_workflow_2_mcp_runs_in_process(tmp_path: Path) -> None:
    """Examples: workflow_2 main() runs in-process with bounded teardown."""
    # Arrange
    import examples.workflow_2_mcp as workflow_2

    source = Path(str(workflow_2.__file__)).read_text(encoding="utf-8")
    assert ".sessions.create(" in source, "workflow_2 must drive the public tt.sessions surface"
    # Act
    start = time.monotonic()
    result = workflow_2.main()
    elapsed = time.monotonic() - start
    # Assert
    assert result == 0
    assert elapsed < 120.0


def test_workflow_3_ttic_runs_in_process(tmp_path: Path) -> None:
    """Examples: workflow_3 main() runs in-process with bounded teardown."""
    # Arrange
    import examples.workflow_3_ttic as workflow_3

    source = Path(str(workflow_3.__file__)).read_text(encoding="utf-8")
    assert ".sessions.create(" in source, "workflow_3 must drive the public tt.sessions surface"
    # Act
    start = time.monotonic()
    result = workflow_3.main()
    elapsed = time.monotonic() - start
    # Assert
    assert result == 0
    assert elapsed < 120.0


def test_examples_use_public_session_surface_only() -> None:
    """Examples 2/3 use tt.sessions (no private _sessions/_runtime/_service)."""
    # Arrange
    import ast as _ast

    root = Path(__file__).resolve().parent.parent.parent / "examples"
    # Act
    violations: list[str] = []
    for name in ("workflow_2_mcp.py", "workflow_3_ttic.py"):
        tree = _ast.parse((root / name).read_text(encoding="utf-8"))
        for node in _ast.walk(tree):
            if isinstance(node, _ast.Attribute) and node.attr in {
                "_sessions",
                "_runtime",
                "_service",
            }:
                violations.append(f"{name}:{node.lineno}: .{node.attr}")
    # Assert
    assert violations == [], "Examples use private surface:\n" + "\n".join(violations)
