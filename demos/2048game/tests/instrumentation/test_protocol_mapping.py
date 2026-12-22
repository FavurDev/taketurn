"""Unit tests for src/instrumentation/protocol (I-12). Stdlib + pytest only."""

from __future__ import annotations

import ast
import importlib
import json
import pathlib
import sys

import pytest
from src.instrumentation.core.bound import encode_bounded
from src.instrumentation.core.errors import CoreError, ErrorCode, to_envelope
from src.instrumentation.core.tools import RESOURCES, TOOLS, ToolSpec
from src.instrumentation.protocol import (
    Request,
    adapter_error,
    decode_request,
    error_object,
    resource_descriptors,
    resource_read_result,
    tool_call_result,
    tool_descriptors,
)

_TABLE: list[tuple[ErrorCode, int, object, str]] = [
    (ErrorCode.INVALID_PARAMS, -32602, None, "INVALID_PARAMS"),
    (ErrorCode.UNKNOWN_TOOL, -32601, None, "UNKNOWN_TOOL"),
    (ErrorCode.UNKNOWN_RESOURCE, -32002, None, "UNKNOWN_RESOURCE"),
    (ErrorCode.TIMEOUT, -32001, "TT-131", "TIMEOUT"),
    (ErrorCode.RESULT_TOO_LARGE, -32003, None, "RESULT_TOO_LARGE"),
    (ErrorCode.GAME_OVER, -32004, None, "GAME_OVER"),
    (ErrorCode.SHUTTING_DOWN, -32005, None, "SHUTTING_DOWN"),
    (ErrorCode.INTERNAL, -32603, None, "INTERNAL"),
]


@pytest.mark.parametrize(("code", "jsonrpc", "tt", "name"), _TABLE)
def test_error_object_table(code: ErrorCode, jsonrpc: int, tt: object, name: str) -> None:
    # Arrange
    env = to_envelope(CoreError(code, "m"))
    # Act
    obj = error_object(env)
    # Assert
    assert obj == {"code": jsonrpc, "message": "m", "data": {"code": name, "tt_code": tt}}
    assert list(obj.keys()) == ["code", "message", "data"]
    assert list(obj["data"].keys()) == ["code", "tt_code"]


def test_error_mapping_is_total_over_error_table() -> None:
    # Arrange
    codes = list(ErrorCode)
    assert len(codes) == 8
    # Act
    first = [error_object(to_envelope(CoreError(c, "m"))) for c in codes]
    second = [error_object(to_envelope(CoreError(c, "m"))) for c in codes]
    # Assert
    assert {o["data"]["code"] for o in first} == {c.name for c in codes}
    assert len({o["code"] for o in first}) >= 1
    assert first == second


def test_error_object_has_no_traceback_text() -> None:
    # Arrange
    env = to_envelope(CoreError(ErrorCode.INTERNAL, "handler failed"))
    snapshot = dict(env)
    # Act
    obj = error_object(env)
    # Assert
    assert "Traceback" not in json.dumps(obj)
    assert 'File "' not in json.dumps(obj)
    assert obj["message"] == "handler failed"
    assert env == snapshot


def test_error_object_timeout_carries_tt_131() -> None:
    # Arrange
    env = to_envelope(CoreError(ErrorCode.TIMEOUT, "timed out"))
    # Act
    obj = error_object(env)
    # Assert
    assert obj["code"] == -32001
    assert obj["data"] == {"code": "TIMEOUT", "tt_code": "TT-131"}


def test_error_object_missing_key_raises_key_error() -> None:
    # Arrange
    env: dict = {}
    # Act / Assert
    with pytest.raises(KeyError):
        error_object(env)


@pytest.mark.parametrize(
    ("kind", "code", "name"),
    [
        ("parse", -32700, "PARSE_ERROR"),
        ("invalid_request", -32600, "INVALID_REQUEST"),
        ("method_not_found", -32601, "METHOD_NOT_FOUND"),
    ],
)
def test_adapter_error_table(kind: str, code: int, name: str) -> None:
    # Arrange
    msg = "msg"
    # Act
    obj = adapter_error(kind, msg)
    # Assert
    assert obj == {"code": code, "message": msg, "data": {"code": name, "tt_code": None}}


def test_adapter_error_unknown_kind_raises_value_error() -> None:
    # Arrange
    kind = "bogus"
    # Act / Assert
    with pytest.raises(ValueError):
        adapter_error(kind, "msg")


def test_tool_descriptors_mirror_registry() -> None:
    # Arrange
    expected = [
        {"name": s.name, "description": s.description, "inputSchema": s.input_schema}
        for s in TOOLS.values()
    ]
    # Act
    got = tool_descriptors()
    # Assert
    assert got == expected
    assert [d["name"] for d in got] == list(TOOLS.keys())
    assert len(got) == len(TOOLS)


def test_tool_descriptors_accept_custom_registry() -> None:
    # Arrange
    custom = {
        "t": ToolSpec(
            name="t", description="d", input_schema={"type": "object"}, handler=None, mutates=False
        )
    }
    before = dict(TOOLS)
    # Act
    got = tool_descriptors(custom)
    # Assert
    assert got == [{"name": "t", "description": "d", "inputSchema": {"type": "object"}}]
    assert TOOLS == before


def test_tool_descriptors_schema_is_a_copy() -> None:
    # Arrange
    got = tool_descriptors()
    # Act
    got[0]["inputSchema"]["__probe__"] = 1
    # Assert
    assert "__probe__" not in list(TOOLS.values())[0].input_schema


def test_resource_descriptors_mirror_registry() -> None:
    # Arrange
    expected = [
        {
            "uri": uri,
            "name": TOOLS[t].name,
            "description": TOOLS[t].description,
            "mimeType": "application/json",
        }
        for uri, t in RESOURCES.items()
    ]
    # Act
    got = resource_descriptors()
    # Assert
    assert got == expected
    assert [d["uri"] for d in got] == ["game://state", "game://achievements"]


def test_resource_descriptors_empty_registry() -> None:
    # Arrange
    resources: dict = {}
    # Act
    got = resource_descriptors(resources)
    # Assert
    assert got == []


def test_tool_call_result_success_shape() -> None:
    # Arrange
    result = {"a": 1, "b": [True, None, "x"]}
    outcome = {"ok": True, "result": result}
    # Act
    res = tool_call_result(outcome)
    # Assert
    assert res == {
        "content": [{"type": "text", "text": encode_bounded(result).decode("utf-8")}],
        "structuredContent": result,
        "isError": False,
    }
    assert res["content"][0]["text"].encode("utf-8") == encode_bounded(result)
    assert list(res.keys()) == ["content", "structuredContent", "isError"]


def test_tool_call_result_unicode_text_is_byte_identical() -> None:
    # Arrange
    result = {"s": "\u00e9"}
    # Act
    res = tool_call_result({"ok": True, "result": result})
    # Assert
    assert res["content"][0]["text"].encode("utf-8") == encode_bounded(result)
    assert "\\u00e9" not in res["content"][0]["text"]


def test_tool_call_result_rejects_failed_outcome() -> None:
    # Arrange
    outcome = {"ok": False, "error": to_envelope(CoreError(ErrorCode.INTERNAL, "x"))}
    # Act / Assert
    with pytest.raises(ValueError):
        tool_call_result(outcome)


def test_tool_call_result_propagates_result_too_large() -> None:
    # Arrange
    outcome = {"ok": True, "result": {"k": "x" * 70000}}
    # Act / Assert
    with pytest.raises(CoreError) as exc_info:
        tool_call_result(outcome)
    assert exc_info.value.code is ErrorCode.RESULT_TOO_LARGE


def test_resource_read_result_shape() -> None:
    # Arrange
    uri = "game://state"
    outcome = {
        "ok": True,
        "result": {"uri": uri, "mimeType": "application/json", "text": '{"a":1}'},
    }
    # Act
    res = resource_read_result(uri, outcome)
    # Assert
    assert res == {"contents": [{"uri": uri, "mimeType": "application/json", "text": '{"a":1}'}]}


def test_resource_read_result_rejects_failed_outcome() -> None:
    # Arrange
    outcome = {"ok": False, "error": to_envelope(CoreError(ErrorCode.UNKNOWN_RESOURCE, "x"))}
    # Act / Assert
    with pytest.raises(ValueError):
        resource_read_result("game://state", outcome)


def test_resource_read_result_rejects_missing_text() -> None:
    # Arrange
    outcome = {"ok": True, "result": {"uri": "game://state"}}
    # Act / Assert
    with pytest.raises(ValueError):
        resource_read_result("game://state", outcome)


def test_decode_request_accepts_valid_bytes() -> None:
    # Arrange
    raw = b'{"jsonrpc":"2.0","id":7,"method":"tools/list","params":{}}'
    # Act
    req = decode_request(raw)
    # Assert
    assert isinstance(req, Request)
    assert req.method == "tools/list"
    assert req.params == {}
    assert req.id == 7
    assert req.jsonrpc == "2.0"


def test_decode_request_accepts_str_input() -> None:
    # Arrange
    text = '{"jsonrpc":"2.0","id":7,"method":"tools/list","params":{}}'
    # Act
    req = decode_request(text)
    # Assert
    assert isinstance(req, Request)
    assert req.id == 7


def test_decode_request_defaults_params_and_id() -> None:
    # Arrange
    raw = b'{"jsonrpc":"2.0","method":"tools/list"}'
    # Act
    req = decode_request(raw)
    # Assert
    assert req.params == {}
    assert req.id is None


def test_decode_request_accepts_exact_bound() -> None:
    # Arrange
    base = b'{"jsonrpc":"2.0","method":"tools/list"}'
    raw = base + b" " * (65536 - len(base))
    assert len(raw) == 65536
    # Act
    req = decode_request(raw)
    # Assert
    assert isinstance(req, Request)


def test_decode_request_rejects_one_over_bound() -> None:
    # Arrange
    base = b'{"jsonrpc":"2.0","method":"tools/list"}'
    raw = base + b" " * (65537 - len(base))
    assert len(raw) == 65537
    # Act
    res = decode_request(raw)
    # Assert
    assert isinstance(res, dict)
    assert res["code"] == -32600
    assert res["data"] == {"code": "INVALID_REQUEST", "tt_code": None}
    assert res["id"] is None


def test_decode_request_rejects_malformed_json() -> None:
    # Arrange
    raw = b'{"jsonrpc":"2.0",'
    # Act
    res = decode_request(raw)
    # Assert
    assert res["code"] == -32700
    assert res["data"]["code"] == "PARSE_ERROR"
    assert res["id"] is None


def test_decode_request_rejects_invalid_utf8() -> None:
    # Arrange
    raw = b"\xff\xfe\x00"
    # Act
    res = decode_request(raw)
    # Assert
    assert res["code"] == -32700
    assert res["data"]["code"] == "PARSE_ERROR"


def test_decode_request_rejects_empty_bytes() -> None:
    # Arrange
    raw = b""
    # Act
    res = decode_request(raw)
    # Assert
    assert res["code"] == -32700


@pytest.mark.parametrize("raw", [b"[]", b"null", b"123", b'"x"', b"true"])
def test_decode_request_rejects_non_object_json(raw: bytes) -> None:
    # Arrange: raw is the parametrized non-object JSON payload
    # Act
    res = decode_request(raw)
    # Assert
    assert res["code"] == -32600
    assert res["data"]["code"] == "INVALID_REQUEST"
    assert res["id"] is None


def test_decode_request_rejects_wrong_jsonrpc_version() -> None:
    # Arrange
    raw = b'{"jsonrpc":"1.0","id":7,"method":"m"}'
    # Act
    res = decode_request(raw)
    # Assert
    assert res["code"] == -32600
    assert res["id"] == 7


def test_decode_request_rejects_non_string_method() -> None:
    # Arrange
    raw = b'{"jsonrpc":"2.0","id":"abc","method":5}'
    # Act
    res = decode_request(raw)
    # Assert
    assert res["code"] == -32600
    assert res["id"] == "abc"


@pytest.mark.parametrize(
    "raw",
    [
        b'{"jsonrpc":"2.0","id":3,"method":"m","params":[1]}',
        b'{"jsonrpc":"2.0","id":3,"method":"m","params":null}',
    ],
)
def test_decode_request_rejects_non_object_params(raw: bytes) -> None:
    # Arrange: raw is the parametrized non-object params payload
    # Act
    res = decode_request(raw)
    # Assert
    assert res["code"] == -32600
    assert res["id"] == 3


@pytest.mark.parametrize(
    "raw",
    [
        b'{"jsonrpc":"2.0","id":true,"method":"m"}',
        b'{"jsonrpc":"2.0","id":1.5,"method":"m"}',
        b'{"jsonrpc":"2.0","id":{},"method":"m"}',
    ],
)
def test_decode_request_rejects_bad_id_type(raw: bytes) -> None:
    # Arrange: raw is the parametrized bad-id payload
    # Act
    res = decode_request(raw)
    # Assert
    assert res["code"] == -32600
    assert res["id"] is None


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"{",
        b"\x00",
        b"[" * 5000,
        b'{"jsonrpc":"2.0","method":"m","params":{"a":' + b"[" * 2000 + b"]" * 2000 + b"}}",
        None,
        123,
        "x",
        b"x" * 65537,
    ],
    ids=[
        "empty",
        "lbrace",
        "nul",
        "brackets-5000",
        "deep-nesting",
        "none",
        "int",
        "str",
        "oversize-65537",
    ],
)
def test_decode_request_never_raises(raw: object) -> None:
    # Arrange: raw is the parametrized hostile input
    # Act
    res = decode_request(raw)
    # Assert
    assert isinstance(res, (Request, dict))
    if isinstance(res, dict):
        assert set(res.keys()) == {"code", "message", "data", "id"}
        assert res["code"] in {-32700, -32600}


def test_protocol_ast_import_scan() -> None:
    # Arrange
    protocol_dir = (
        pathlib.Path(__file__).resolve().parents[2] / "src" / "instrumentation" / "protocol"
    )
    files = sorted(protocol_dir.glob("*.py"))
    assert files
    assert {f.name for f in files} >= {"__init__.py", "mapping.py", "inbound.py"}
    # Act / Assert
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name != "mcp" and not alias.name.startswith("mcp.")
                    assert alias.name != "websockets" and not alias.name.startswith("websockets.")
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                assert mod != "mcp" and not mod.startswith("mcp.")
                assert mod != "websockets" and not mod.startswith("websockets.")
            elif isinstance(node, ast.Call):
                func = node.func
                is_dynamic = (isinstance(func, ast.Name) and func.id == "__import__") or (
                    isinstance(func, ast.Attribute) and func.attr == "import_module"
                )
                if is_dynamic:
                    for arg in node.args:
                        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                            assert arg.value != "mcp" and not arg.value.startswith("mcp.")
                            assert arg.value != "websockets" and not arg.value.startswith(
                                "websockets."
                            )


def test_protocol_import_does_not_load_sdks() -> None:
    # Arrange
    before = set(sys.modules)
    # Act
    importlib.import_module("src.instrumentation.protocol")
    importlib.import_module("src.instrumentation.protocol.mapping")
    importlib.import_module("src.instrumentation.protocol.inbound")
    # Assert
    new = set(sys.modules) - before
    assert not any(m == "mcp" or m.startswith("mcp.") for m in new)
    assert not any(m == "websockets" or m.startswith("websockets.") for m in new)
    assert "taketurn" not in new
    assert "src.instrumentation.protocol" in sys.modules
    assert "src.instrumentation.protocol.mapping" in sys.modules
    assert "src.instrumentation.protocol.inbound" in sys.modules
