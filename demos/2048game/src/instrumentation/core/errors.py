"""Frozen error-code table (ADR-204). Stdlib only."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class ErrorCode(Enum):
    """Frozen error codes with JSON-RPC numbers."""

    INVALID_PARAMS = -32602
    UNKNOWN_TOOL = -32601
    UNKNOWN_RESOURCE = -32002
    TIMEOUT = -32001
    RESULT_TOO_LARGE = -32003
    GAME_OVER = -32004
    SHUTTING_DOWN = -32005
    INTERNAL = -32603


_TT_CODES: dict[str, str | None] = {
    "INVALID_PARAMS": None,
    "UNKNOWN_TOOL": None,
    "UNKNOWN_RESOURCE": None,
    "TIMEOUT": "TT-131",
    "RESULT_TOO_LARGE": None,
    "GAME_OVER": None,
    "SHUTTING_DOWN": None,
    "INTERNAL": None,
}


@dataclass(frozen=True)
class CoreError(Exception):
    """Structured core error value (raisable; Origin: automatic relaxation)."""

    code: ErrorCode
    message: str


def to_envelope(err: CoreError) -> dict[str, object]:
    """Build the frozen error envelope dict in key order."""
    return {
        "code": err.code.name,
        "tt_code": _TT_CODES[err.code.name],
        "jsonrpc_code": err.code.value,
        "message": err.message,
    }
