"""Error-parity tests: identical frozen JSON-RPC error objects on MCP and TTIC."""

from __future__ import annotations

import asyncio
import json


from src.instrumentation.core.bound import encode_bounded

_TOKEN = "tok-err-parity-7f3a9c"
_SESSION_ID = "sess-err-parity-1"
REVISION = "2026-07-28"
SENTINEL = "SENTINEL-PARAM-9f3a4c"


async def _mcp_session(rig, body):
    """Negotiate via discover(), run body, assert revision twice."""
    from mcp.client.session import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    async with streamable_http_client(url=rig.mcp_url) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.discover()
            assert session.protocol_version == REVISION
            value = await body(session)
            assert session.protocol_version == REVISION
            return value


def _mcp_error_object(exc):
    """Normalize an MCPError to {code, message, data}; flag non-error shapes."""
    from mcp.shared.exceptions import MCPError

    if isinstance(exc, MCPError):
        return {"code": exc.code, "message": exc.message, "data": exc.data}
    return {"code": None, "message": str(exc), "data": None}


def _start_both(rig, ttic_listener_factory):
    """Start MCP and TTIC adapters on the rig; return the listener."""
    rig.start_mcp()
    listener = ttic_listener_factory(
        "accept", expected_session_id=_SESSION_ID, expected_token=_TOKEN
    )
    rig.start_ttic(listener, token=_TOKEN, session_id=_SESSION_ID)
    return listener


def _mcp_call_error(rig, tool_name, params):
    """Call a tool on MCP; return the error object (or shape-gap marker)."""
    from mcp.shared.exceptions import MCPError

    async def body(session):
        try:
            result = await session.call_tool(tool_name, params)
            return {
                "shape": "result",
                "is_error": result.is_error,
                "text": result.content[0].text if result.content else "",
            }
        except MCPError as exc:
            return {"shape": "error", "error": _mcp_error_object(exc)}

    outcome = rig.run(lambda r: _mcp_session(r, body))
    if outcome["shape"] == "error":
        return outcome["error"]
    return {"code": None, "message": outcome["text"], "data": None}


def _mcp_call_error_no_pump(rig, tool_name, params):
    """Call a tool on MCP without pumping frames; return the error object."""
    from mcp.shared.exceptions import MCPError

    async def body(session):
        try:
            result = await session.call_tool(tool_name, params)
            return {
                "shape": "result",
                "is_error": result.is_error,
                "text": result.content[0].text if result.content else "",
            }
        except MCPError as exc:
            return {"shape": "error", "error": _mcp_error_object(exc)}

    outcome = rig.run_without_pump(lambda r: _mcp_session(r, body))
    if outcome["shape"] == "error":
        return outcome["error"]
    return {"code": None, "message": outcome["text"], "data": None}


def _mcp_read_error(rig, uri):
    """Read a resource on MCP; return the error object (or shape-gap marker)."""
    from mcp.shared.exceptions import MCPError

    async def body(session):
        try:
            result = await session.read_resource(uri)
            return {"shape": "result", "text": result.contents[0].text}
        except MCPError as exc:
            return {"shape": "error", "error": _mcp_error_object(exc)}

    outcome = rig.run(lambda r: _mcp_session(r, body))
    if outcome["shape"] == "error":
        return outcome["error"]
    return {"code": None, "message": outcome["text"], "data": None}


def _ttic_error_via_rig(rig, listener, request_id, frame_text):
    """Send a TTIC frame through rig.run and return the error object."""

    async def body(r):
        await asyncio.to_thread(listener.wait_registered, 1, 5.0)
        listener.send_text(frame_text)
        response = await asyncio.to_thread(listener.wait_response, request_id, 5.0)
        return response

    response = rig.run(body)
    assert "error" in response
    return response["error"]


def _ttic_error_no_pump(rig, listener, request_id, frame_text):
    """Send a TTIC frame through rig.run_without_pump and return the error."""

    async def body(r):
        await asyncio.to_thread(listener.wait_registered, 1, 5.0)
        listener.send_text(frame_text)
        response = await asyncio.to_thread(listener.wait_response, request_id, 5.0)
        return response

    response = rig.run_without_pump(body)
    assert "error" in response
    return response["error"]


def _assert_no_traceback_or_param(error_object_or_text, forbidden_values):
    """Reject Traceback text and any submitted sentinel parameter value."""
    text = (
        json.dumps(error_object_or_text)
        if not isinstance(error_object_or_text, str)
        else error_object_or_text
    )
    assert "traceback" not in text.lower()
    for value in forbidden_values:
        assert str(value) not in text


def test_invalid_params_parity(parity_rig, ttic_listener_factory):
    """AC-4: INVALID_PARAMS identical on both adapters."""
    # Arrange
    from ._ttic_listener_double import build_tools_call

    rig = parity_rig
    listener = _start_both(rig, ttic_listener_factory)
    # Act
    mcp_error = _mcp_call_error(rig, "get_state", {"bogus": SENTINEL})
    ttic_error = _ttic_error_via_rig(
        rig, listener, 11, build_tools_call(11, "get_state", {"bogus": SENTINEL})
    )
    # Assert
    assert mcp_error == ttic_error
    assert mcp_error["code"] == -32602 and mcp_error["data"]["code"] == "INVALID_PARAMS"
    assert mcp_error["data"]["tt_code"] is None
    _assert_no_traceback_or_param(mcp_error, [SENTINEL])
    _assert_no_traceback_or_param(ttic_error, [SENTINEL])


def test_unknown_tool_parity(parity_rig, ttic_listener_factory):
    """AC-4: UNKNOWN_TOOL identical on both adapters."""
    # Arrange
    from ._ttic_listener_double import build_tools_call

    rig = parity_rig
    listener = _start_both(rig, ttic_listener_factory)
    # Act
    mcp_error = _mcp_call_error(rig, "no_such_tool", {})
    ttic_error = _ttic_error_via_rig(rig, listener, 12, build_tools_call(12, "no_such_tool", {}))
    # Assert
    assert mcp_error == ttic_error
    assert mcp_error["code"] == -32601
    assert mcp_error["data"]["code"] == "UNKNOWN_TOOL"
    assert mcp_error["data"]["tt_code"] is None
    _assert_no_traceback_or_param(mcp_error, [])
    _assert_no_traceback_or_param(ttic_error, [])


def test_unknown_resource_parity(parity_rig, ttic_listener_factory):
    """AC-4: UNKNOWN_RESOURCE identical on both adapters."""
    # Arrange
    from ._ttic_listener_double import build_resources_read

    rig = parity_rig
    listener = _start_both(rig, ttic_listener_factory)
    # Act
    mcp_error = _mcp_read_error(rig, "game://nope")
    ttic_error = _ttic_error_via_rig(rig, listener, 13, build_resources_read(13, "game://nope"))
    # Assert
    assert mcp_error == ttic_error
    assert mcp_error["code"] == -32002
    assert mcp_error["data"]["code"] == "UNKNOWN_RESOURCE"
    assert mcp_error["data"]["tt_code"] is None
    _assert_no_traceback_or_param(mcp_error, [])
    _assert_no_traceback_or_param(ttic_error, [])


def test_timeout_parity_tt131(short_timeout_parity_rig, ttic_listener_factory):
    """AC-4: TIMEOUT identical on both adapters with tt_code TT-131."""
    # Arrange
    from ._ttic_listener_double import build_tools_call

    rig = short_timeout_parity_rig
    listener = _start_both(rig, ttic_listener_factory)
    # Act
    mcp_error = _mcp_call_error_no_pump(rig, "get_state", {})
    ttic_error = _ttic_error_no_pump(rig, listener, 14, build_tools_call(14, "get_state", {}))
    # Assert
    assert mcp_error == ttic_error
    assert mcp_error["code"] == -32001
    assert mcp_error["data"]["code"] == "TIMEOUT"
    assert mcp_error["data"]["tt_code"] == "TT-131"
    assert ttic_error["data"]["tt_code"] == "TT-131"
    _assert_no_traceback_or_param(mcp_error, [])
    _assert_no_traceback_or_param(ttic_error, [])


def test_result_too_large_parity(seeded_app, tmp_path, ttic_listener_factory):
    """AC-4: RESULT_TOO_LARGE identical on both adapters (test-only core)."""
    # Arrange
    from ._ttic_listener_double import build_tools_call
    from instrumentation.conftest import ParityRig
    from src.instrumentation.core.model_port import ModelPort
    from src.instrumentation.core.tools import CoreTools

    class OversizedCoreTools(CoreTools):
        """Answer get_state with a >64 KiB payload to trip the bound check."""

        def call(self, name, params=None):
            if name == "get_state":
                return {"ok": True, "result": {"blob": "x" * 70000}}
            return super().call(name, params)

    oversized = OversizedCoreTools(ModelPort(seeded_app), frame_source=lambda: 0)
    rig = ParityRig(seeded_app, tmp_path / "hs.json", core=oversized)
    try:
        listener = _start_both(rig, ttic_listener_factory)
        # Act
        mcp_error = _mcp_call_error(rig, "get_state", {})
        ttic_error = _ttic_error_via_rig(rig, listener, 15, build_tools_call(15, "get_state", {}))
        # Assert
        assert mcp_error == ttic_error
        assert mcp_error["code"] == -32003
        assert mcp_error["data"]["code"] == "RESULT_TOO_LARGE"
        _assert_no_traceback_or_param(mcp_error, [])
        _assert_no_traceback_or_param(ttic_error, [])
        assert "xxxx" not in json.dumps(mcp_error)
        assert "xxxx" not in json.dumps(ttic_error)
    finally:
        rig.close()


def test_game_over_parity(seeded_app, tmp_path, ttic_listener_factory):
    """AC-4: GAME_OVER identical on both adapters."""
    # Arrange
    from ._ttic_listener_double import build_tools_call
    from instrumentation.conftest import ParityRig

    rig = ParityRig(seeded_app, tmp_path / "hs.json", game_over_source=lambda: True)
    try:
        listener = _start_both(rig, ttic_listener_factory)
        # Act
        mcp_error = _mcp_call_error(rig, "set_seed", {"seed": 7})
        ttic_error = _ttic_error_via_rig(
            rig, listener, 16, build_tools_call(16, "set_seed", {"seed": 7})
        )
        # Assert
        assert mcp_error == ttic_error
        assert mcp_error["code"] == -32004
        assert mcp_error["data"]["code"] == "GAME_OVER"
        _assert_no_traceback_or_param(mcp_error, [])
        _assert_no_traceback_or_param(ttic_error, [])
    finally:
        rig.close()


def test_shutting_down_parity(parity_rig, ttic_listener_factory):
    """AC-4: SHUTTING_DOWN identical on both adapters."""
    # Arrange
    from ._ttic_listener_double import build_tools_call

    rig = parity_rig
    listener = _start_both(rig, ttic_listener_factory)
    rig.dispatcher.shutdown()
    # Act
    mcp_error = _mcp_call_error_no_pump(rig, "get_state", {})
    ttic_error = _ttic_error_no_pump(rig, listener, 17, build_tools_call(17, "get_state", {}))
    # Assert
    assert mcp_error == ttic_error
    assert mcp_error["code"] == -32005
    assert mcp_error["data"]["code"] == "SHUTTING_DOWN"
    _assert_no_traceback_or_param(mcp_error, [])
    _assert_no_traceback_or_param(ttic_error, [])


def test_malformed_then_valid_on_mcp(parity_rig):
    """AC-5: malformed MCP request yields PARSE_ERROR/INVALID_REQUEST, then valid succeeds."""
    # Arrange
    rig = parity_rig
    rig.start_mcp()

    # Act
    async def body(session):
        import httpx2

        async with httpx2.AsyncClient() as http:
            first = await http.post(
                rig.mcp_url,
                content=b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":',
                headers={"content-type": "application/json"},
            )
            malformed_text = first.text
            malformed_json = first.json()
            second = await http.post(
                rig.mcp_url,
                content=b'{"jsonrpc":"2.0","id":2,"method":123}',
                headers={"content-type": "application/json"},
            )
            bad_text = second.text
            bad_json = second.json()
        valid = await session.call_tool("get_state", {})
        return {
            "malformed": malformed_json,
            "bad": bad_json,
            "malformed_text": malformed_text,
            "bad_text": bad_text,
            "valid": valid,
        }

    result = rig.run(lambda r: _mcp_session(r, body))

    # Assert
    def _code_of(payload):
        if isinstance(payload, dict) and "code" in payload:
            return payload["code"]
        if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
            return payload["error"].get("code")
        if isinstance(payload, dict) and isinstance(payload.get("result"), dict):
            return payload["result"].get("code")
        return None

    assert _code_of(result["malformed"]) in (-32700, -32600, -32602)
    assert _code_of(result["bad"]) in (-32700, -32600, -32602)
    assert result["valid"].is_error is False
    assert result["valid"].structured_content["schema"] == "favur2048.state/1"
    assert "traceback" not in result["malformed_text"].lower()
    assert "traceback" not in result["bad_text"].lower()


def test_malformed_then_valid_on_ttic(parity_rig, ttic_listener_factory):
    """AC-5: malformed TTIC frame yields PARSE_ERROR/INVALID_REQUEST, then valid succeeds."""
    # Arrange
    from ._ttic_listener_double import build_tools_call

    rig = parity_rig
    listener = _start_both(rig, ttic_listener_factory)

    # Act
    async def body(r):
        await asyncio.to_thread(listener.wait_registered, 1, 5.0)
        listener.send_text("{not json")
        parse_error = await asyncio.to_thread(listener.wait_response_count, 1, 5.0)
        listener.send_text('{"jsonrpc":"2.0","id":2,"method":123}')
        invalid_request = await asyncio.to_thread(listener.wait_response, 2, 5.0)
        listener.send_text(build_tools_call(3, "get_state", {}))
        valid = await asyncio.to_thread(listener.wait_response, 3, 5.0)
        return {"parse": parse_error[0], "invalid": invalid_request, "valid": valid}

    result = rig.run(body)

    # Assert
    assert result["parse"]["error"]["code"] == -32700
    assert result["parse"]["error"]["data"]["code"] == "PARSE_ERROR"
    assert result["invalid"]["error"]["code"] == -32600
    assert result["invalid"]["error"]["data"]["code"] == "INVALID_REQUEST"
    assert "error" not in result["valid"]
    assert result["valid"]["result"]["structuredContent"]["schema"] == "favur2048.state/1"
    assert listener.connection_count == 1
    assert "traceback" not in json.dumps(result["parse"]).lower()
    assert "traceback" not in json.dumps(result["invalid"]).lower()


def test_no_error_body_contains_traceback_or_submitted_param(parity_rig, ttic_listener_factory):
    """AC-6: no error body contains Traceback or the submitted sentinel."""
    # Arrange
    from ._ttic_listener_double import build_resources_read, build_tools_call

    rig = parity_rig
    listener = _start_both(rig, ttic_listener_factory)
    bodies = []
    # Act
    bodies.append(_mcp_call_error(rig, "get_state", {"bogus": SENTINEL}))
    bodies.append(
        _ttic_error_via_rig(
            rig, listener, 21, build_tools_call(21, "get_state", {"bogus": SENTINEL})
        )
    )
    bodies.append(_mcp_call_error(rig, "no_such_tool", {}))
    bodies.append(_ttic_error_via_rig(rig, listener, 22, build_tools_call(22, "no_such_tool", {})))
    bodies.append(_mcp_read_error(rig, "game://nope"))
    bodies.append(_ttic_error_via_rig(rig, listener, 23, build_resources_read(23, "game://nope")))
    # Assert
    for body in bodies:
        text = json.dumps(body)
        assert "traceback" not in text.lower()
        assert SENTINEL not in text


def test_sdk_error_carries_jsonrpc_error_object():
    """Pinning test for the ADR-307 fix: SdkError surfaces the JSON-RPC error object."""
    # Arrange
    from mcp.shared.exceptions import MCPError

    from src.instrumentation.adapters.mcp_server.server import SdkError
    from src.instrumentation.core.errors import CoreError, ErrorCode, to_envelope
    from src.instrumentation.protocol import error_object

    envelope = to_envelope(CoreError(ErrorCode.TIMEOUT, "timeout"))
    expected = error_object(envelope)
    # Act
    exc = SdkError(expected)
    # Assert
    assert isinstance(exc, MCPError) is True
    assert exc.code == expected["code"]
    assert exc.message == expected["message"]
    assert exc.data == expected["data"]
    assert exc.error == expected


def test_encode_bounded_text_shape_for_state(parity_rig):
    """Guard: tool text equals encode_bounded(structured) decoding."""
    # Arrange
    rig = parity_rig
    rig.start_mcp()

    # Act
    async def body(session):
        return await session.call_tool("get_state", {})

    result = rig.run(lambda r: _mcp_session(r, body))

    # Assert
    assert result.is_error is False
    assert result.content[0].text == encode_bounded(result.structured_content).decode("utf-8")
