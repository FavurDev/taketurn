"""Unit tests for TTIC wire framing (TEST 1..9).

Covers src/taketurn/instrument/ttic/wire.py encode/decode paths.
"""

from __future__ import annotations

import json

import pytest

from taketurn.errors import PayloadTooLargeError, ProtocolViolationError
from taketurn.instrument.ttic.wire import (
    decode_frame,
    encode_error,
    encode_request,
    encode_response,
)


def test_wire_encode_request_valid() -> None:
    # Arrange
    request_id = 1
    method = "tools/list"
    params = {}
    # Act
    wire_str = encode_request(request_id, method, params)
    # Assert
    parsed = json.loads(wire_str)
    assert parsed["jsonrpc"] == "2.0"
    assert parsed["id"] == 1
    assert parsed["method"] == "tools/list"
    assert parsed["params"] == {}


def test_wire_encode_request_invalid_id() -> None:
    # Arrange
    invalid_ids: list[object] = [0, -1, "not_int", None]
    # Act & Assert
    for invalid_id in invalid_ids:
        with pytest.raises(ValueError):
            encode_request(invalid_id, "tools/list", {})  # type: ignore[arg-type]


def test_wire_encode_response_valid() -> None:
    # Arrange
    request_id = 42
    result = {"tools": [{"name": "echo"}]}
    # Act
    wire_str = encode_response(request_id, result)
    # Assert
    parsed = json.loads(wire_str)
    assert parsed["jsonrpc"] == "2.0"
    assert parsed["id"] == 42
    assert parsed["result"] == {"tools": [{"name": "echo"}]}


def test_wire_encode_error_valid() -> None:
    # Arrange
    request_id = 10
    code = -32601
    message = "Method not found"
    data = {"method": "unknown"}
    # Act
    wire_str = encode_error(request_id, code, message, data)
    # Assert
    parsed = json.loads(wire_str)
    assert parsed["jsonrpc"] == "2.0"
    assert parsed["id"] == 10
    assert parsed["error"] == {
        "code": -32601,
        "message": "Method not found",
        "data": {"method": "unknown"},
    }


def test_wire_decode_valid_request_and_response() -> None:
    # Arrange
    valid_req = '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"echo"}}'
    valid_resp = '{"jsonrpc":"2.0","id":1,"result":{"content":[{"type":"text","text":"hello"}]}}'
    # Act
    parsed_req = decode_frame(valid_req)
    parsed_resp = decode_frame(valid_resp)
    # Assert
    assert parsed_req == {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "echo"},
    }
    assert parsed_resp == {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {"content": [{"type": "text", "text": "hello"}]},
    }


def test_wire_decode_oversized_frame_raises_tt136() -> None:
    # Arrange
    oversize_str = '{"jsonrpc":"2.0","id":1,"method":"ping","params":"' + ("x" * 2000) + '"}'
    # Act & Assert
    with pytest.raises(PayloadTooLargeError) as exc_info:
        decode_frame(oversize_str, max_bytes=1024)
    assert exc_info.value.code == "TT-136"
    assert exc_info.value.size > 2000
    assert exc_info.value.limit == 1024


def test_wire_decode_non_utf8_binary_raises_tt135() -> None:
    # Arrange
    invalid_utf8_bytes = b"\x80\x81\x82\xff"
    # Act & Assert
    with pytest.raises(ProtocolViolationError) as exc_info:
        decode_frame(invalid_utf8_bytes)
    assert exc_info.value.code == "TT-135"


def test_wire_decode_malformed_json_raises_tt135() -> None:
    # Arrange
    malformed_inputs = ["not json", "{missing_bracket", ""]
    # Act & Assert
    for item in malformed_inputs:
        with pytest.raises(ProtocolViolationError) as exc_info:
            decode_frame(item)
        assert exc_info.value.code == "TT-135"


def test_wire_decode_invalid_envelope_raises_tt135() -> None:
    # Arrange
    envelopes = [
        '{"jsonrpc":"1.0","id":1}',
        '{"id":1,"result":{}}',
        '{"jsonrpc":"2.0","id":1}',
        '{"jsonrpc":"2.0","id":1,"result":{},"error":{"code":-1,"message":"fail"}}',
    ]
    # Act & Assert
    for envelope in envelopes:
        with pytest.raises(ProtocolViolationError) as exc_info:
            decode_frame(envelope)
        assert exc_info.value.code == "TT-135"
