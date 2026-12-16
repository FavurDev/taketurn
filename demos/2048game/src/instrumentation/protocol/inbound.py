"""Inbound JSON-RPC 2.0 request decode with 64 KiB bound (I-12). Stdlib only."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from src.instrumentation.protocol.mapping import adapter_error

INBOUND_MAX_BYTES: int = 65536


@dataclass(frozen=True)
class Request:
    """Value returned by decode_request for a well-formed request."""

    jsonrpc: str
    method: str
    params: dict
    id: str | int | None = None


def _as_bytes(raw: object) -> bytes | None:
    """Normalise raw input to bytes without raising."""
    if isinstance(raw, bytes):
        return raw
    if isinstance(raw, bytearray):
        return bytes(raw)
    if isinstance(raw, str):
        try:
            return raw.encode("utf-8")
        except UnicodeEncodeError:
            return None
    return None


def _recover_id(parsed: object) -> str | int | None:
    """Extract a recoverable JSON-RPC request id from a parsed object."""
    if not isinstance(parsed, dict) or "id" not in parsed:
        return None
    value = parsed["id"]
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (str, int)):
        return value
    return None


def _fail(kind: str, message: str, id_value: str | int | None) -> dict:
    """Build a failure dict with key order code, message, data, id."""
    obj = adapter_error(kind, message)
    obj["id"] = id_value
    return obj


def decode_request(raw: object) -> Request | dict:
    """Decode an inbound JSON-RPC 2.0 request, never raising on bad input.

    Args:
        raw: Raw inbound bytes, bytearray, or str.

    Returns:
        A Request on success, or an error dict with code, message, data, id.
    """
    raw_bytes = _as_bytes(raw)
    if raw_bytes is None:
        return _fail("invalid_request", "request must be a JSON object", None)
    if len(raw_bytes) > INBOUND_MAX_BYTES:
        return _fail("invalid_request", "inbound message exceeds 65536 bytes", None)
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return _fail("parse", "inbound message is not valid UTF-8", None)
    try:
        parsed: Any = json.loads(text)
    except (ValueError, RecursionError):
        return _fail("parse", "inbound message is not valid JSON", None)
    if not isinstance(parsed, dict):
        return _fail("invalid_request", "request must be a JSON object", None)
    recovered_id = _recover_id(parsed)
    if parsed.get("jsonrpc") != "2.0":
        return _fail("invalid_request", 'jsonrpc must be "2.0"', recovered_id)
    method = parsed.get("method")
    if not isinstance(method, str):
        return _fail("invalid_request", "method must be a string", recovered_id)
    if "params" in parsed:
        params = parsed["params"]
        if not isinstance(params, dict):
            return _fail("invalid_request", "params must be an object", recovered_id)
    else:
        params = {}
    if "id" in parsed and parsed["id"] is not None:
        id_value = parsed["id"]
        if isinstance(id_value, bool) or not isinstance(id_value, (str, int)):
            return _fail("invalid_request", "id must be a string, integer or null", None)
        request_id: str | int | None = id_value
    else:
        request_id = None
    return Request(jsonrpc="2.0", method=method, params=params, id=request_id)
