"""Stdlib-only JSON-RPC 2.0 wire framing for TTIC.

Encodes requests/responses/errors and validates inbound frames,
classifying failures as TT-135 (protocol violation) or TT-136 (oversize).
"""

# CHANGELOG:
# - Phase 5 Sprint 3 Task 2: Created stdlib-only JSON-RPC 2.0 wire framing
#   with TT-135/TT-136 failure classification.

from __future__ import annotations

import json
from typing import Any
from collections.abc import Mapping

from taketurn.errors import PayloadTooLargeError, ProtocolViolationError

DEFAULT_MAX_MESSAGE_BYTES: int = 1_048_576


def encode_request(request_id: int, method: str, params: Mapping[str, Any] | None = None) -> str:
    """Encode a JSON-RPC 2.0 request payload string.

    Args:
        request_id: Positive integer request identifier.
        method: Non-empty method name.
        params: Optional params mapping.

    Returns:
        JSON text payload string.

    Raises:
        ValueError: If request_id is not a positive integer or method is empty.
    """
    if isinstance(request_id, bool) or not isinstance(request_id, int) or request_id <= 0:
        raise ValueError("request_id must be a positive integer")
    if not isinstance(method, str) or not method:
        raise ValueError("method must be a non-empty string")
    payload: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        payload["params"] = dict(params)
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def encode_response(request_id: int, result: Mapping[str, Any]) -> str:
    """Encode a JSON-RPC 2.0 success response payload string.

    Args:
        request_id: Positive integer request identifier.
        result: Result mapping.

    Returns:
        JSON text payload string.

    Raises:
        ValueError: If request_id is not a positive integer.
    """
    if isinstance(request_id, bool) or not isinstance(request_id, int) or request_id <= 0:
        raise ValueError("request_id must be a positive integer")
    payload: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id, "result": dict(result)}
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def encode_error(request_id: int | None, code: int, message: str, data: Any = None) -> str:
    """Encode a JSON-RPC 2.0 error response payload string.

    Args:
        request_id: Request identifier or None.
        code: JSON-RPC error code.
        message: Error message.
        data: Optional error data.

    Returns:
        JSON text payload string.

    Raises:
        ValueError: If request_id is neither None nor an integer.
    """
    if request_id is not None and (isinstance(request_id, bool) or not isinstance(request_id, int)):
        raise ValueError("request_id must be an integer or None")
    error_obj: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error_obj["data"] = data
    payload: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id, "error": error_obj}
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def decode_frame(
    raw_frame: str | bytes, max_bytes: int = DEFAULT_MAX_MESSAGE_BYTES
) -> dict[str, Any]:
    """Decode and validate a raw UTF-8 frame into a JSON-RPC 2.0 dictionary.

    Args:
        raw_frame: Raw frame text or bytes.
        max_bytes: Maximum allowed frame byte length.

    Returns:
        Parsed JSON-RPC 2.0 dictionary.

    Raises:
        PayloadTooLargeError: If frame exceeds max_bytes (TT-136).
        ProtocolViolationError: If frame is binary, malformed, or non-conforming (TT-135).
    """
    if isinstance(raw_frame, bytes):
        byte_len = len(raw_frame)
        if byte_len > max_bytes:
            raise PayloadTooLargeError(size=byte_len, limit=max_bytes, context="wire frame decode")
        try:
            text = raw_frame.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ProtocolViolationError(
                operation="decode_frame",
                detail=f"Non UTF-8 binary frame rejected: {exc}",
                attributable=False,
            ) from exc
    elif isinstance(raw_frame, str):
        byte_len = len(raw_frame.encode("utf-8"))
        if byte_len > max_bytes:
            raise PayloadTooLargeError(size=byte_len, limit=max_bytes, context="wire frame decode")
        text = raw_frame
    else:
        raise ProtocolViolationError(
            operation="decode_frame",
            detail=f"Expected str or bytes, got {type(raw_frame).__name__}",
            attributable=False,
        )
    try:
        parsed: Any = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ProtocolViolationError(
            operation="decode_frame", detail=f"Malformed JSON: {exc}", attributable=False
        ) from exc
    if not isinstance(parsed, dict):
        raise ProtocolViolationError(
            operation="decode_frame",
            detail=f"JSON-RPC payload must be an object, got {type(parsed).__name__}",
            attributable=False,
        )
    if parsed.get("jsonrpc") != "2.0":
        raise ProtocolViolationError(
            operation="decode_frame",
            detail="Payload missing or invalid jsonrpc 2.0 marker",
            attributable=False,
        )
    has_method = "method" in parsed
    has_result = "result" in parsed
    has_error = "error" in parsed
    if not (has_method or has_result or has_error):
        raise ProtocolViolationError(
            operation="decode_frame",
            detail="JSON-RPC payload must contain 'method', 'result', or 'error'",
            attributable=False,
        )
    if has_result and has_error:
        raise ProtocolViolationError(
            operation="decode_frame",
            detail="JSON-RPC payload cannot contain both 'result' and 'error'",
            attributable=False,
        )
    if has_error:
        error_val = parsed["error"]
        if not isinstance(error_val, dict) or "code" not in error_val or "message" not in error_val:
            raise ProtocolViolationError(
                operation="decode_frame",
                detail="JSON-RPC error object must contain 'code' and 'message'",
                attributable=False,
            )
    return parsed
