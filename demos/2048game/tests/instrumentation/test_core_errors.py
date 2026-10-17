"""Tests for core/errors.py frozen table."""

from __future__ import annotations

import sys

import pytest

from src.instrumentation.core.errors import CoreError, ErrorCode, to_envelope

_TABLE: list[tuple[ErrorCode, int, object]] = [
    (ErrorCode.INVALID_PARAMS, -32602, None),
    (ErrorCode.UNKNOWN_TOOL, -32601, None),
    (ErrorCode.UNKNOWN_RESOURCE, -32002, None),
    (ErrorCode.TIMEOUT, -32001, "TT-131"),
    (ErrorCode.RESULT_TOO_LARGE, -32003, None),
    (ErrorCode.GAME_OVER, -32004, None),
    (ErrorCode.SHUTTING_DOWN, -32005, None),
    (ErrorCode.INTERNAL, -32603, None),
]


def test_timeout_envelope_exact() -> None:
    assert to_envelope(CoreError(ErrorCode.TIMEOUT, "x")) == {
        "code": "TIMEOUT",
        "tt_code": "TT-131",
        "jsonrpc_code": -32001,
        "message": "x",
    }


@pytest.mark.parametrize(("code", "jsonrpc", "tt"), _TABLE)
def test_envelope_table(code: ErrorCode, jsonrpc: int, tt: object) -> None:
    env = to_envelope(CoreError(code, "m"))
    assert env["jsonrpc_code"] == jsonrpc
    assert env["tt_code"] == tt
    assert list(env.keys()) == ["code", "tt_code", "jsonrpc_code", "message"]


def test_import_isolation() -> None:
    before = set(sys.modules)
    import src.instrumentation.core as core

    assert core.CoreError is CoreError
    after = set(sys.modules) - before
    assert "taketurn" not in after
    assert not any(m == "socket" or m.startswith("socket.") for m in after)
