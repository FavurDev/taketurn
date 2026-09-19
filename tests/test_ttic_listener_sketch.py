"""Red-phase headless suite for the TTIC listener sketch dispatch core.

Loads probes/ttic/listener_sketch.py via importlib spec_from_file_location.
Headless, in-process: calls handle_frame(state, raw_bytes) directly with
synthetic byte strings. All tests FAIL while the probe module is absent.
"""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROBE_PATH = ROOT / "probes" / "ttic" / "listener_sketch.py"

TRANSCRIPT_RE = re.compile(
    r"^TRANSCRIPT:\s+case=\S+\s+method=\S+\s+response=\S+.*\s+verdict=(PASS|FAIL)$"
)


def load_probe():
    """Load probes/ttic/listener_sketch.py; fails in red phase."""
    # Arrange
    assert PROBE_PATH.exists(), f"probe absent (red phase): {PROBE_PATH}"
    # Act
    spec = importlib.util.spec_from_file_location("listener_sketch", PROBE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # Assert
    return module


def _register_payload(token="SECRET", session="sess-123", version=1, rid=1):
    # Arrange helper
    return {
        "jsonrpc": "2.0",
        "id": rid,
        "method": "taketurn/register",
        "params": {
            "protocolVersion": version,
            "token": token,
            "sessionId": session,
            "application": {"name": "app", "version": "1.0.0"},
        },
    }


def _frame(payload):
    return json.dumps(payload).encode("utf-8")


def _resp(result):
    assert result.response is not None
    raw = result.response
    if isinstance(raw, (bytes, bytearray)):
        raw = bytes(raw).decode("utf-8")
    return json.loads(raw)


def test_register_success():
    # Arrange
    probe = load_probe()
    state = probe.ListenerState(expected_token="SECRET", expected_session_id="sess-123")
    raw = _frame(_register_payload())
    # Act
    result = probe.handle_frame(state, raw)
    # Assert
    resp = _resp(result)
    assert resp["id"] == 1
    assert resp["result"]["status"] == "registered"
    assert resp["result"]["protocolVersion"] == 1
    assert state.registered is True


def test_register_invalid_token_rejected():
    # Arrange
    probe = load_probe()
    state = probe.ListenerState(expected_token="SECRET", expected_session_id="sess-123")
    raw = _frame(_register_payload(token="WRONG_TOKEN"))
    # Act
    result = probe.handle_frame(state, raw)
    # Assert
    resp = _resp(result)
    assert resp["id"] == 1
    assert resp["error"]["code"] == -32000
    assert "invalid token" in resp["error"]["message"].lower()
    assert state.registered is False


def test_register_session_conflict_rejected():
    # Arrange
    probe = load_probe()
    state = probe.ListenerState(expected_token="SECRET", expected_session_id="sess-123")
    raw = _frame(_register_payload(session="competing-sess-999"))
    # Act
    result = probe.handle_frame(state, raw)
    # Assert
    resp = _resp(result)
    assert resp["id"] == 1
    assert resp["error"]["code"] == -32001
    assert "session conflict" in resp["error"]["message"].lower()
    assert state.registered is False


def test_register_unsupported_major_version_rejected():
    # Arrange
    probe = load_probe()
    state = probe.ListenerState(expected_token="SECRET", expected_session_id="sess-123")
    raw = _frame(_register_payload(version=2))
    # Act
    result = probe.handle_frame(state, raw)
    # Assert
    resp = _resp(result)
    assert resp["id"] == 1
    assert resp["error"]["code"] == -32600
    assert "unsupported major version 2" in resp["error"]["message"].lower()
    assert "supported version: 1" in resp["error"]["message"].lower()
    assert resp["error"]["data"]["supported"] == 1


def test_resilience_malformed_json_survives():
    # Arrange
    probe = load_probe()
    state = probe.ListenerState(expected_token="SECRET", expected_session_id="sess-123")
    malformed = b'{"jsonrpc": "2.0", id: unquoted}'
    # Act
    result = probe.handle_frame(state, malformed)
    # Assert
    resp = _resp(result)
    assert resp["id"] is None
    assert resp["error"]["code"] == -32700
    assert result.close_connection is False
    # Act: listener survives — follow-up valid frame still dispatches
    follow = probe.handle_frame(state, _frame(_register_payload()))
    # Assert
    assert _resp(follow)["result"]["status"] == "registered"


def test_resilience_oversized_message_rejected():
    # Arrange
    probe = load_probe()
    state = probe.ListenerState(
        expected_token="SECRET",
        expected_session_id="sess-123",
        max_message_bytes=1048576,
    )
    oversized = b"A" * (1048576 + 1)
    # Act
    result = probe.handle_frame(state, oversized)
    # Assert
    resp = _resp(result)
    assert resp["id"] is None
    assert resp["error"]["code"] == -32002
    assert result.close_connection is False


def test_resilience_unknown_method_error():
    # Arrange
    probe = load_probe()
    state = probe.ListenerState(
        expected_token="SECRET", expected_session_id="sess-123", registered=True
    )
    raw = _frame({"jsonrpc": "2.0", "id": 9, "method": "nope/unknown", "params": {}})
    # Act
    result = probe.handle_frame(state, raw)
    # Assert
    resp = _resp(result)
    assert resp["id"] == 9
    assert resp["error"]["code"] == -32601


def test_resilience_duplicate_response_error():
    # Arrange
    probe = load_probe()
    state = probe.ListenerState(
        expected_token="SECRET", expected_session_id="sess-123", registered=True
    )
    raw = _frame(
        {
            "jsonrpc": "2.0",
            "id": 9,
            "result": {"ok": True},
            "error": {"code": -32600, "message": "x"},
        }
    )
    # Act
    result = probe.handle_frame(state, raw)
    # Assert
    resp = _resp(result)
    assert resp["error"]["code"] == -32600


def test_unregistered_capability_access_rejected():
    # Arrange
    probe = load_probe()
    state = probe.ListenerState(expected_token="SECRET", expected_session_id="sess-123")
    raw = _frame({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    # Act
    result = probe.handle_frame(state, raw)
    # Assert
    resp = _resp(result)
    assert resp["id"] == 2
    assert resp["error"]["code"] == -32000
    assert state.registered is False


def test_tools_list_success():
    # Arrange
    probe = load_probe()
    state = probe.ListenerState(
        expected_token="SECRET", expected_session_id="sess-123", registered=True
    )
    raw = _frame({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    # Act
    result = probe.handle_frame(state, raw)
    # Assert
    resp = _resp(result)
    assert resp["id"] == 2
    assert isinstance(resp["result"]["tools"], list)
    assert any(t["name"] == "echo_tool" for t in resp["result"]["tools"])


def test_tools_call_structured_content_success():
    # Arrange
    probe = load_probe()
    state = probe.ListenerState(
        expected_token="SECRET", expected_session_id="sess-123", registered=True
    )
    raw = _frame(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "echo_tool", "arguments": {"message": "hello"}},
        }
    )
    # Act
    result = probe.handle_frame(state, raw)
    # Assert
    resp = _resp(result)
    assert resp["id"] == 3
    assert "error" not in resp
    assert resp["result"]["isError"] is False
    assert resp["result"]["content"] == [{"type": "text", "text": "ok"}]
    assert resp["result"]["structuredContent"] == {"echo": "hello"}


def test_tools_call_application_error_envelope():
    # Arrange
    probe = load_probe()
    state = probe.ListenerState(
        expected_token="SECRET", expected_session_id="sess-123", registered=True
    )
    raw = _frame(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "failing_tool", "arguments": {}},
        }
    )
    # Act
    result = probe.handle_frame(state, raw)
    # Assert
    resp = _resp(result)
    assert resp["id"] == 4
    assert "error" not in resp
    assert resp["result"]["isError"] is True
    assert resp["result"]["content"] == [{"type": "text", "text": "domain error"}]
    assert resp["result"]["structuredContent"]["reason"] == "state error"


def test_tools_call_timeout_enforced():
    # Arrange
    probe = load_probe()
    state = probe.ListenerState(
        expected_token="SECRET",
        expected_session_id="sess-123",
        registered=True,
        call_timeout_seconds=0.001,
    )
    raw = _frame(
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "slow_tool", "arguments": {}},
        }
    )
    # Act
    result = probe.handle_frame(state, raw)
    # Assert
    resp = _resp(result)
    assert resp["id"] == 5
    assert "error" in resp


def test_transcript_verdict_schema_regex():
    # Arrange
    probe = load_probe()
    state = probe.ListenerState(expected_token="SECRET", expected_session_id="sess-123")
    lines: list[str] = []
    # Act: emit verdicts for register, invalid token, version rejection, oversized
    for payload in (
        _register_payload(),
        _register_payload(token="WRONG_TOKEN"),
        _register_payload(version=2),
    ):
        result = probe.handle_frame(state, _frame(payload))
        lines.append(probe.format_transcript("CASE", "taketurn/register", result))
    result = probe.handle_frame(state, b"A" * (1048576 + 1))
    lines.append(probe.format_transcript("OVERSIZED_MESSAGE", "UNKNOWN", result))
    # Assert
    assert lines
    for line in lines:
        assert TRANSCRIPT_RE.match(line), f"bad transcript line: {line!r}"
