"""Loopback integration suite for the TTIC bridge. Real bridge + real listener double on 127.0.0.1."""

from __future__ import annotations

import asyncio
import json
import socket
import threading
import time

import pytest

from src.instrumentation.adapters.ttic_bridge import BridgeState
from src.instrumentation.core.bound import encode_bounded
from src.instrumentation.protocol import resource_descriptors, tool_descriptors

from ._ttic_listener_double import (
    TticListenerDouble,
    build_giant_text,
    build_oversized_request,
    build_resources_list,
    build_resources_read,
    build_tools_call,
    build_tools_list,
)

_TOKEN = "tok-ttic-loopback-7f3a9c"
_SESSION_ID = "sess-ttic-loopback-1"
_CAPTURED_STREAMS: list = []
_LOG_LINES: list = []


@pytest.fixture(autouse=True)
def _token_scan(capsys, monkeypatch):
    """Record _log lines and scan all captured output for the test token."""
    from src.instrumentation import _log

    original = _log.emit_line

    def recording_emit_line(stream, message):
        _LOG_LINES.append(str(message))
        return original(stream, message)

    monkeypatch.setattr(_log, "emit_line", recording_emit_line)
    _CAPTURED_STREAMS.clear()
    _LOG_LINES.clear()
    yield
    captured_out, captured_err = capsys.readouterr()
    blobs = [captured_out, captured_err]
    blobs.extend(stream.getvalue() for stream in _CAPTURED_STREAMS)
    blobs.extend(list(_LOG_LINES))
    _CAPTURED_STREAMS.clear()
    for blob in blobs:
        assert _TOKEN not in blob, "test token leaked into captured output"


@pytest.fixture
def pump(ttic_pump):
    """Bridge-ready pump with its streams registered for the token scan."""
    _CAPTURED_STREAMS.append(ttic_pump.stderr)
    _CAPTURED_STREAMS.append(ttic_pump.stdout)
    return ttic_pump


def _wait_until(predicate, timeout_s=5.0):
    """Poll a predicate with an event wait until the deadline."""
    deadline = time.monotonic() + timeout_s
    while not predicate():
        if time.monotonic() >= deadline:
            raise TimeoutError("condition not reached within " + str(timeout_s) + " s")
        threading.Event().wait(0.005)


def _closed_port():
    """Bind a loopback port and release it, returning the port number."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _tool_params(name, tmp_path):
    """Return params for each registry tool name."""
    table = {
        "get_state": {},
        "list_achievements": {},
        "get_ready": {},
        "reset": {"seed": 7},
        "load_board": {
            "board": [[2, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]],
            "score": 0,
        },
        "set_seed": {"seed": 11},
        "set_high_score_path": {"path": str(tmp_path / "hs.json")},
        "get_capabilities": {},
        "simulate_move": {"direction": "up"},
        "get_rules": {},
    }
    return table[name]


def test_register_frame_and_list_methods_match_protocol_descriptors(pump, ttic_listener_factory):
    """AC-1: bridge registers and answers tools/list and resources/list."""
    # Arrange
    listener = ttic_listener_factory(
        "accept", expected_session_id=_SESSION_ID, expected_token=_TOKEN
    )
    bridge = pump.start_bridge(listener.url, token=_TOKEN, session_id=_SESSION_ID)
    pump.submit_spy.entries.clear()
    pump.core_spy.executions.clear()
    expected_tools = tool_descriptors()
    expected_resources = resource_descriptors()

    # Act
    async def body(p):
        await asyncio.to_thread(listener.wait_registered, 1, 5.0)
        listener.send_text(build_tools_list(10))
        listener.send_text(build_resources_list(11))
        tools_response = await asyncio.to_thread(listener.wait_response, 10, 5.0)
        resources_response = await asyncio.to_thread(listener.wait_response, 11, 5.0)
        return (tools_response, resources_response)

    tools_response, resources_response = pump.run(body)

    # Assert
    validation = listener.register_validations[0]
    assert validation["parsed"] is True
    assert validation["jsonrpc_ok"] and validation["id_ok"] and validation["method_ok"]
    assert validation["session_matches"] is True
    assert validation["token_matches"] is True
    assert validation["protocol_version_ok"] is True
    assert validation["application_name_ok"] is True
    assert validation["application_version_ok"] is True
    assert validation["application_language_ok"] is True
    assert tools_response == {"jsonrpc": "2.0", "id": 10, "result": {"tools": expected_tools}}
    assert resources_response == {
        "jsonrpc": "2.0",
        "id": 11,
        "result": {"resources": expected_resources},
    }
    assert len(expected_tools) == len(tool_descriptors()) and len(expected_tools) >= 1
    assert pump.submit_spy.entries == []
    assert pump.core_spy.executions == []
    assert bridge.state is BridgeState.SERVING


@pytest.mark.parametrize("tool_name", [d["name"] for d in tool_descriptors()])
def test_every_registry_tool_call_goes_through_submit_spy_and_runs_on_main_thread(
    pump, ttic_listener_factory, tmp_path, tool_name
):
    """AC-1: tools/call for every registry tool via submit spy on main thread."""
    # Arrange
    listener = ttic_listener_factory(
        "accept", expected_session_id=_SESSION_ID, expected_token=_TOKEN
    )
    params = _tool_params(tool_name, tmp_path)
    pump.start_bridge(listener.url, token=_TOKEN, session_id=_SESSION_ID)
    pump.submit_spy.entries.clear()
    pump.core_spy.executions.clear()

    # Act
    async def body(p):
        await asyncio.to_thread(listener.wait_registered, 1, 5.0)
        listener.send_text(build_tools_call(20, tool_name, params))
        return await asyncio.to_thread(listener.wait_response, 20, 5.0)

    response = pump.run(body)

    # Assert
    assert response["jsonrpc"] == "2.0" and response["id"] == 20
    assert "error" not in response
    result = response["result"]
    assert result["isError"] is False
    assert result["content"][0]["type"] == "text"
    assert result["content"][0]["text"] == encode_bounded(result["structuredContent"]).decode(
        "utf-8"
    )
    assert len(pump.submit_spy.entries) == 1
    entry = pump.submit_spy.entries[0]
    assert entry["name"] == tool_name
    assert entry["kind"] == "tool"
    assert entry["caller_ident"] != pump.main_ident
    assert len(pump.core_spy.executions) == 1
    execution = pump.core_spy.executions[0]
    assert execution["kind"] == "tool"
    assert execution["name"] == tool_name
    assert execution["ident"] == pump.main_ident


@pytest.mark.parametrize("uri", [d["uri"] for d in resource_descriptors()])
def test_every_resource_read_goes_through_submit_spy_and_runs_on_main_thread(
    pump, ttic_listener_factory, uri
):
    """AC-1: resources/read for both URIs via submit spy on main thread."""
    # Arrange
    listener = ttic_listener_factory(
        "accept", expected_session_id=_SESSION_ID, expected_token=_TOKEN
    )
    pump.start_bridge(listener.url, token=_TOKEN, session_id=_SESSION_ID)
    pump.submit_spy.entries.clear()
    pump.core_spy.executions.clear()

    # Act
    async def body(p):
        await asyncio.to_thread(listener.wait_registered, 1, 5.0)
        listener.send_text(build_resources_read(30, uri))
        return await asyncio.to_thread(listener.wait_response, 30, 5.0)

    response = pump.run(body)

    # Assert
    assert "error" not in response
    contents = response["result"]["contents"]
    assert len(contents) == 1
    assert contents[0]["uri"] == uri
    assert contents[0]["mimeType"] == "application/json"
    assert isinstance(contents[0]["text"], str) and contents[0]["text"] != ""
    assert len(pump.submit_spy.entries) == 1
    entry = pump.submit_spy.entries[0]
    assert entry["name"] == uri
    assert entry["kind"] == "resource"
    assert entry["caller_ident"] != pump.main_ident
    assert len(pump.core_spy.executions) == 1
    execution = pump.core_spy.executions[0]
    assert execution["kind"] == "resource"
    assert execution["name"] == uri
    assert execution["ident"] == pump.main_ident


def test_oversized_65537_byte_frame_invalid_request_then_valid_tools_call_succeeds(
    pump, ttic_listener_factory
):
    """AC-2: 65537-byte frame yields INVALID_REQUEST, then a valid call succeeds."""
    # Arrange
    listener = ttic_listener_factory(
        "accept", expected_session_id=_SESSION_ID, expected_token=_TOKEN
    )
    pump.start_bridge(listener.url, token=_TOKEN, session_id=_SESSION_ID)
    pump.submit_spy.entries.clear()
    pump.core_spy.executions.clear()
    oversized = build_oversized_request(40, 65537)
    assert len(oversized.encode("utf-8")) == 65537

    # Act
    async def body(p):
        await asyncio.to_thread(listener.wait_registered, 1, 5.0)
        listener.send_text(oversized)
        responses = await asyncio.to_thread(listener.wait_response_count, 1, 5.0)
        error_response = responses[0]
        listener.send_text(build_tools_call(41, "get_state", {}))
        valid_response = await asyncio.to_thread(listener.wait_response, 41, 5.0)
        return (error_response, valid_response)

    error_response, valid_response = pump.run(body)

    # Assert
    assert error_response["jsonrpc"] == "2.0"
    assert error_response["id"] is None
    assert error_response["error"]["code"] == -32600
    assert error_response["error"]["message"] == "inbound message exceeds 65536 bytes"
    assert error_response["error"]["data"]["code"] == "INVALID_REQUEST"
    assert error_response["error"]["data"]["tt_code"] is None
    assert "error" not in valid_response
    assert valid_response["result"]["structuredContent"]["schema"] == "favur2048.state/1"
    assert len(pump.submit_spy.entries) == 1
    assert pump.submit_spy.entries[0]["name"] == "get_state"
    assert pump.core_spy.executions[0]["ident"] == pump.main_ident
    assert listener.connection_count == 1


def test_frame_over_1_mib_closes_with_1009_and_pump_keeps_servicing(pump, ttic_listener_factory):
    """AC-3: frame over 1 MiB closes with 1009; pump reconnects and keeps servicing."""
    # Arrange
    listener = ttic_listener_factory(
        "accept", expected_session_id=_SESSION_ID, expected_token=_TOKEN
    )
    pump.start_bridge(listener.url, token=_TOKEN, session_id=_SESSION_ID)
    pump.submit_spy.entries.clear()
    pump.core_spy.executions.clear()
    giant = build_giant_text(1100000)
    assert len(giant.encode("utf-8")) > 1048576

    # Act
    async def body(p):
        await asyncio.to_thread(listener.wait_registered, 1, 5.0)
        listener.send_text(giant)
        close_code = await asyncio.to_thread(listener.wait_close, 1, 5.0)
        await asyncio.to_thread(listener.wait_registered, 2, 5.0)
        listener.send_text(build_tools_call(50, "get_state", {}))
        response = await asyncio.to_thread(listener.wait_response, 50, 5.0)
        return (close_code, response)

    close_code, response = pump.run(body, timeout_s=20.0)

    # Assert
    assert close_code == 1009
    assert listener.connection_count == 2
    assert "error" not in response
    assert response["result"]["structuredContent"]["schema"] == "favur2048.state/1"
    assert pump.core_spy.executions[-1]["ident"] == pump.main_ident
    assert pump.submit_spy.entries[-1]["name"] == "get_state"
    assert pump.bridge.state is BridgeState.SERVING
    assert [
        ln for ln in pump.stderr.getvalue().splitlines() if "TTIC_BRIDGE=started" not in ln
    ] == []


def test_listener_close_1000_detaches_bridge_with_socket_closed_and_no_stderr(
    pump, ttic_listener_factory
):
    """AC-4: listener 1000 close leaves the bridge DETACHED with no stderr."""
    # Arrange
    listener = ttic_listener_factory(
        "close_1000", expected_session_id=_SESSION_ID, expected_token=_TOKEN
    )
    bridge = pump.start_bridge(listener.url, token=_TOKEN, session_id=_SESSION_ID)

    # Act
    async def body(p):
        await asyncio.to_thread(listener.wait_registered, 1, 5.0)
        close_code = await asyncio.to_thread(listener.wait_close, 1, 5.0)
        await asyncio.to_thread(_wait_until, lambda: bridge.state is BridgeState.DETACHED, 5.0)
        return close_code

    close_code = pump.run(body)

    # Assert
    assert close_code == 1000
    assert bridge.state is BridgeState.DETACHED
    assert listener.connection_count == 1
    assert [
        ln for ln in pump.stderr.getvalue().splitlines() if "TTIC_BRIDGE=started" not in ln
    ] == []
    assert pump.submit_spy.entries == []


def test_registration_rejected_fails_with_one_token_free_line(pump, ttic_listener_factory):
    """AC-7: rejected registration ends in FAILED with one token-free line."""
    # Arrange
    listener = ttic_listener_factory(
        "reject", expected_session_id=_SESSION_ID, expected_token=_TOKEN, register_error_code=-32001
    )
    bridge = pump.start_bridge(listener.url, token=_TOKEN, session_id=_SESSION_ID)

    # Act
    async def body(p):
        close_code = await asyncio.to_thread(listener.wait_close, 1, 5.0)
        await asyncio.to_thread(_wait_until, lambda: bridge.state is BridgeState.FAILED, 5.0)
        return close_code

    close_code = pump.run(body)

    # Assert
    lines = [ln for ln in pump.stderr.getvalue().splitlines() if "TTIC_BRIDGE=started" not in ln]
    assert len(lines) == 1
    assert lines[0] == "favur2048: instrumentation ttic unavailable: registration rejected (-32001)"
    assert _TOKEN not in lines[0]
    assert close_code == 1000
    assert listener.connection_count == 1
    assert bridge.state is BridgeState.FAILED


def test_unreachable_url_gives_up_with_one_connect_failed_line(pump):
    """AC-8: unreachable URL ends in GAVE_UP with one connect-failed line."""
    # Arrange
    port = _closed_port()
    url = "ws://127.0.0.1:" + str(port) + "/ttic"
    bridge = pump.start_bridge(url, token=_TOKEN, session_id=_SESSION_ID)

    # Act
    _wait_until(lambda: bridge.state is BridgeState.GAVE_UP, 5.0)

    # Assert
    lines = [ln for ln in pump.stderr.getvalue().splitlines() if "TTIC_BRIDGE=started" not in ln]
    assert len(lines) == 1
    assert lines[0].startswith("favur2048: instrumentation ttic unavailable: connect failed (")
    assert lines[0].endswith(")")
    assert _TOKEN not in lines[0]
    assert bridge.state is BridgeState.GAVE_UP


def test_token_absent_from_all_captured_output_after_full_session(pump, ttic_listener_factory):
    """AC-5: token on the wire but absent from all captured output."""
    # Arrange
    listener = ttic_listener_factory(
        "accept", expected_session_id=_SESSION_ID, expected_token=_TOKEN
    )
    bridge = pump.start_bridge(listener.url, token=_TOKEN, session_id=_SESSION_ID)

    # Act
    async def body(p):
        await asyncio.to_thread(listener.wait_registered, 1, 5.0)
        listener.send_text(build_tools_call(60, "get_state", {}))
        await asyncio.to_thread(listener.wait_response, 60, 5.0)
        listener.send_close(1000)
        await asyncio.to_thread(_wait_until, lambda: bridge.state is BridgeState.DETACHED, 5.0)

    pump.run(body)

    # Assert
    assert _TOKEN in json.dumps(listener.register_frames[0])
    assert _TOKEN not in pump.stdout.getvalue()
    assert _TOKEN not in pump.stderr.getvalue()
    assert _TOKEN not in repr(bridge)
    assert all(_TOKEN not in line for line in _LOG_LINES)


def test_listener_double_binds_loopback_port_and_rejects_unknown_mode():
    """T10: double binds a loopback port; unknown mode raises ValueError."""
    # Arrange
    listener = TticListenerDouble("accept")
    try:
        # Act
        listener.start()
        # Assert
        assert isinstance(listener.port, int) and 1 <= listener.port <= 65535
        assert listener.url == "ws://127.0.0.1:" + str(listener.port) + "/ttic"
        assert listener.errors == []
        with pytest.raises(ValueError):
            TticListenerDouble("bogus")
    finally:
        listener.stop()
        listener.stop()


def test_listener_double_validates_register_frame_as_booleans_only(pump, ttic_listener_factory):
    """T11: register validation holds booleans only, never the token value."""
    # Arrange
    listener = ttic_listener_factory("accept", expected_session_id="s1", expected_token="tok-xyz")
    pump.start_bridge(listener.url, token="tok-xyz", session_id="s1")

    # Act
    async def body(p):
        await asyncio.to_thread(listener.wait_registered, 1, 5.0)

    pump.run(body)

    # Assert
    validation = listener.register_validations[0]
    assert all(isinstance(value, bool) for value in validation.values())
    assert validation["token_matches"] is True
    assert "tok-xyz" not in json.dumps(validation)
    assert listener.register_frames[0]["params"]["token"] == "tok-xyz"


def test_listener_double_waits_time_out_with_named_bound():
    """T12: blocking waits raise TimeoutError naming the count/id and bound."""
    # Arrange
    listener = TticListenerDouble("accept")
    listener.start()
    try:
        # Act / Assert
        with pytest.raises(TimeoutError) as exc_registered:
            listener.wait_registered(1, timeout_s=0.05)
        assert "1" in str(exc_registered.value) and "0.05" in str(exc_registered.value)
        with pytest.raises(TimeoutError) as exc_response:
            listener.wait_response(7, timeout_s=0.05)
        assert "7" in str(exc_response.value)
        with pytest.raises(TimeoutError):
            listener.wait_close(1, timeout_s=0.05)
    finally:
        listener.stop()


def test_listener_double_send_text_without_connection_raises():
    """T13: send_text with no connection raises RuntimeError."""
    # Arrange
    listener = TticListenerDouble("accept")
    listener.start()
    try:
        # Act / Assert
        with pytest.raises(RuntimeError, match="no active connection"):
            listener.send_text(build_tools_list(1))
    finally:
        listener.stop()


def test_oversized_request_builder_hits_exact_byte_length():
    """T14: oversized builder hits the exact byte length."""
    # Arrange / Act
    text = build_oversized_request(99, 65537)
    # Assert
    assert len(text.encode("utf-8")) == 65537
    assert json.loads(text)["id"] == 99
    assert json.loads(text)["method"] == "tools/call"
    with pytest.raises(ValueError):
        build_oversized_request(99, 10)


def test_frame_pump_close_detects_leaked_ttic_thread(seeded_app, tmp_path):
    """T15: FramePump.close reports a leaked favur2048-ttic thread."""
    # Arrange
    from .conftest import FramePump

    stop_event = threading.Event()
    fake = threading.Thread(target=stop_event.wait, name="favur2048-ttic", daemon=True)
    fake.start()
    test_pump = FramePump(seeded_app, tmp_path / "hs.json")
    try:
        # Act
        test_pump.close()
        # Assert
        assert "favur2048-ttic" in test_pump.leaked_threads
    finally:
        stop_event.set()
        fake.join(2.0)


def test_frame_pump_close_without_adapter_still_checks_threads(seeded_app, tmp_path):
    """T16: FramePump.close with no adapter still checks threads."""
    # Arrange
    from .conftest import FramePump

    test_pump = FramePump(seeded_app, tmp_path / "hs.json")
    # Act
    test_pump.close()
    # Assert
    assert test_pump.leaked_threads == []
