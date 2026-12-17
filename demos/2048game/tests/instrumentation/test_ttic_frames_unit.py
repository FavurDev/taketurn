"""Red-phase unit tests for the TTIC bridge frames module (Phase 3 Sprint 2 Task 1).

Pure, synchronous, stdlib + pytest only. No asyncio, no socket, no websockets.
"""

from __future__ import annotations

import io
import json

import pytest


def _import_frames():
    import src.instrumentation.adapters.ttic_bridge.frames as frames_mod

    return frames_mod


class FakeSubmit:
    """Recording submit callable: submit(name, params, kind)."""

    def __init__(self, outcome=None, error=None):
        self.calls: list = []
        self.outcome = outcome
        self.error = error

    def __call__(self, name, params, kind):
        self.calls.append((name, params, kind))
        if self.error is not None:
            raise self.error
        return self.outcome


def test_register_frame_carries_i17_fields():
    # Arrange
    frames_mod = _import_frames()
    # Act
    frame = frames_mod.build_register_frame("sess-1", "tok-abc")
    # Assert
    assert frame["jsonrpc"] == "2.0"
    assert frame["id"] == 1
    assert frame["method"] == "taketurn/register"
    assert frame["params"]["sessionId"] == "sess-1"
    assert frame["params"]["token"] == "tok-abc"
    assert frame["params"]["protocolVersion"] == 1
    assert type(frame["params"]["protocolVersion"]) is int
    assert frame["params"]["application"] == {
        "name": "favur-2048",
        "version": "1.0.0",
        "language": "python",
    }
    assert json.loads(json.dumps(frame))["params"]["token"] == "tok-abc"


def test_register_frame_repr_redacts_token():
    # Arrange
    frames_mod = _import_frames()
    frame = frames_mod.build_register_frame("sess-1", "tok-abc")
    # Act / Assert
    assert "tok-abc" not in repr(frame)
    assert "tok-abc" not in str(frame)
    assert "<redacted>" in repr(frame)


def test_tools_list_equals_protocol_descriptors():
    # Arrange
    from src.instrumentation.protocol import tool_descriptors

    frames_mod = _import_frames()
    fake = FakeSubmit()
    raw = '{"jsonrpc":"2.0","id":7,"method":"tools/list"}'
    # Act
    response = frames_mod.route(raw, fake)
    # Assert
    assert response == {"jsonrpc": "2.0", "id": 7, "result": {"tools": tool_descriptors()}}
    assert fake.calls == []


def test_resources_list_equals_protocol_descriptors():
    # Arrange
    from src.instrumentation.protocol import resource_descriptors

    frames_mod = _import_frames()
    fake = FakeSubmit()
    raw = '{"jsonrpc":"2.0","id":8,"method":"resources/list"}'
    # Act
    response = frames_mod.route(raw, fake)
    # Assert
    assert response == {
        "jsonrpc": "2.0",
        "id": 8,
        "result": {"resources": resource_descriptors()},
    }
    assert fake.calls == []


def test_unknown_method_yields_method_not_found():
    # Arrange
    frames_mod = _import_frames()
    fake = FakeSubmit()
    raw = '{"jsonrpc":"2.0","id":2,"method":"game/move"}'
    # Act
    response = frames_mod.route(raw, fake)
    # Assert
    assert response["error"]["code"] == -32601
    assert response["error"]["data"] == {"code": "METHOD_NOT_FOUND", "tt_code": None}
    assert response["id"] == 2
    assert fake.calls == []


def test_non_string_name_yields_invalid_params():
    # Arrange
    frames_mod = _import_frames()
    fake = FakeSubmit()
    raw = '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":5,"arguments":{}}}'
    # Act
    response = frames_mod.route(raw, fake)
    # Assert
    assert response["error"]["code"] == -32602
    assert response["error"]["data"]["code"] == "INVALID_PARAMS"
    assert fake.calls == []


def test_non_object_arguments_yields_invalid_params():
    # Arrange
    frames_mod = _import_frames()
    fake = FakeSubmit()
    raw = (
        '{"jsonrpc":"2.0","id":3,"method":"tools/call",'
        '"params":{"name":"get_state","arguments":[1]}}'
    )
    # Act
    response = frames_mod.route(raw, fake)
    # Assert
    assert response["error"]["code"] == -32602
    assert fake.calls == []


def test_absent_params_tools_call_yields_invalid_params():
    # Arrange
    frames_mod = _import_frames()
    fake = FakeSubmit()
    raw = '{"jsonrpc":"2.0","id":3,"method":"tools/call"}'
    # Act
    response = frames_mod.route(raw, fake)
    # Assert
    assert response["error"]["code"] == -32602
    assert response["error"]["data"]["code"] == "INVALID_PARAMS"
    assert fake.calls == []


def test_absent_params_resources_read_yields_invalid_params():
    # Arrange
    frames_mod = _import_frames()
    fake = FakeSubmit()
    raw = '{"jsonrpc":"2.0","id":4,"method":"resources/read"}'
    # Act
    response = frames_mod.route(raw, fake)
    # Assert
    assert response["error"]["code"] == -32602
    assert response["error"]["data"]["code"] == "INVALID_PARAMS"
    assert fake.calls == []


def test_non_string_uri_yields_invalid_params():
    # Arrange
    frames_mod = _import_frames()
    fake = FakeSubmit()
    raw = '{"jsonrpc":"2.0","id":4,"method":"resources/read","params":{"uri":3}}'
    # Act
    response = frames_mod.route(raw, fake)
    # Assert
    assert response["error"]["code"] == -32602
    assert fake.calls == []


def test_notification_yields_no_response():
    # Arrange
    frames_mod = _import_frames()
    fake = FakeSubmit(outcome={"ok": True, "result": {}})
    raw = (
        '{"jsonrpc":"2.0","method":"tools/call",'
        '"params":{"name":"get_state","arguments":{}}}'
    )
    # Act
    response = frames_mod.route(raw, fake)
    # Assert
    assert response is None
    assert fake.calls == [("get_state", {}, "tool")]


def test_explicit_null_id_is_notification():
    # Arrange
    frames_mod = _import_frames()
    fake = FakeSubmit(outcome={"ok": True, "result": {}})
    raw = (
        '{"jsonrpc":"2.0","id":null,"method":"tools/call",'
        '"params":{"name":"get_state","arguments":{}}}'
    )
    # Act
    response = frames_mod.route(raw, fake)
    # Assert
    assert response is None
    assert fake.calls == [("get_state", {}, "tool")]


@pytest.mark.parametrize("req_id", [0, "", "abc"])
def test_id_echoed_verbatim(req_id):
    # Arrange
    frames_mod = _import_frames()
    fake = FakeSubmit()
    raw = json.dumps({"jsonrpc": "2.0", "id": req_id, "method": "tools/list"})
    # Act
    response = frames_mod.route(raw, fake)
    # Assert
    assert response["id"] == req_id


def test_tools_call_success_maps_through_tool_call_result():
    # Arrange
    from src.instrumentation.protocol import tool_call_result

    frames_mod = _import_frames()
    outcome = {"ok": True, "result": {"score": 4}}
    fake = FakeSubmit(outcome=outcome)
    raw = (
        '{"jsonrpc":"2.0","id":5,"method":"tools/call",'
        '"params":{"name":"get_state","arguments":{}}}'
    )
    # Act
    response = frames_mod.route(raw, fake)
    # Assert
    assert response["result"] == tool_call_result(outcome)
    assert fake.calls == [("get_state", {}, "tool")]


def test_tools_call_error_outcome_maps_through_error_object():
    # Arrange
    from src.instrumentation.core.errors import CoreError, ErrorCode, to_envelope
    from src.instrumentation.protocol import error_object

    frames_mod = _import_frames()
    envelope = to_envelope(CoreError(ErrorCode.TIMEOUT, "get_state: timeout"))
    fake = FakeSubmit(outcome={"ok": False, "error": envelope})
    raw = (
        '{"jsonrpc":"2.0","id":5,"method":"tools/call",'
        '"params":{"name":"get_state","arguments":{}}}'
    )
    # Act
    response = frames_mod.route(raw, fake)
    # Assert
    assert response["error"] == error_object(envelope)
    assert response["error"]["data"]["tt_code"] == "TT-131"


def test_resources_read_success_maps_through_resource_read_result():
    # Arrange
    from src.instrumentation.protocol import resource_read_result

    frames_mod = _import_frames()
    outcome = {"ok": True, "result": {"text": "{}"}}
    fake = FakeSubmit(outcome=outcome)
    raw = (
        '{"jsonrpc":"2.0","id":6,"method":"resources/read",'
        '"params":{"uri":"game://state"}}'
    )
    # Act
    response = frames_mod.route(raw, fake)
    # Assert
    assert response["result"] == resource_read_result("game://state", outcome)
    assert fake.calls == [("game://state", None, "resource")]


def test_malformed_json_yields_parse_error():
    # Arrange
    frames_mod = _import_frames()
    fake = FakeSubmit()
    # Act
    response = frames_mod.route("{not json", fake)
    # Assert
    assert response["error"]["code"] == -32700
    assert response["id"] is None


def test_oversized_inbound_yields_invalid_request():
    # Arrange
    frames_mod = _import_frames()
    fake = FakeSubmit()
    raw = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}) + " " * 65537
    # Act
    response = frames_mod.route(raw, fake)
    # Assert
    assert response["error"]["code"] == -32600


def test_handler_exception_yields_internal_with_class_name_only():
    # Arrange
    frames_mod = _import_frames()
    fake = FakeSubmit(error=RuntimeError("boom tok-abc"))
    stderr = io.StringIO()
    raw = (
        '{"jsonrpc":"2.0","id":5,"method":"tools/call",'
        '"params":{"name":"get_state","arguments":{}}}'
    )
    # Act
    response = frames_mod.route(raw, fake, stderr=stderr)
    # Assert
    assert response["error"]["code"] == -32603
    assert response["error"]["data"]["code"] == "INTERNAL"
    assert "RuntimeError" in response["error"]["message"]
    assert "Traceback" not in json.dumps(response)
    assert "tok-abc" not in json.dumps(response)
    lines = stderr.getvalue().splitlines()
    assert len(lines) == 1
    assert lines[0].endswith("ttic internal error: RuntimeError")


def test_malformed_call_outcome_falls_back_to_internal():
    # Arrange
    frames_mod = _import_frames()
    fake = FakeSubmit(outcome={"ok": False})
    raw = (
        '{"jsonrpc":"2.0","id":5,"method":"tools/call",'
        '"params":{"name":"get_state","arguments":{}}}'
    )
    # Act
    response = frames_mod.route(raw, fake)
    # Assert
    assert response["error"]["code"] == -32603
    assert response["error"]["data"]["code"] == "INTERNAL"


def test_second_register_frame_is_method_not_found():
    # Arrange
    frames_mod = _import_frames()
    fake = FakeSubmit()
    raw = '{"jsonrpc":"2.0","id":9,"method":"taketurn/register"}'
    # Act
    response = frames_mod.route(raw, fake)
    # Assert
    assert response["error"]["code"] == -32601
    assert fake.calls == []
