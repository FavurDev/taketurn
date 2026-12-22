"""TTIC bridge register frame and request router (I-17). Stdlib plus frozen instrumentation only."""

from __future__ import annotations

from src.instrumentation import _log
from src.instrumentation.core.errors import CoreError, ErrorCode, to_envelope
from src.instrumentation.protocol import (
    adapter_error,
    decode_request,
    error_object,
    resource_descriptors,
    resource_read_result,
    tool_call_result,
    tool_descriptors,
)

REGISTER_METHOD = "taketurn/register"
APPLICATION_NAME = "favur-2048"
APPLICATION_VERSION = "1.0.0"
APPLICATION_LANGUAGE = "python"
REDACTED = "<redacted>"


class RegisterFrame(dict):
    """Outbound register frame dict with a redacted repr."""

    def __repr__(self) -> str:
        """Return a dict repr with any token value replaced by <redacted>."""
        copy = dict(self)
        params = copy.get("params")
        if isinstance(params, dict) and "token" in params:
            inner = dict(params)
            inner["token"] = REDACTED
            copy["params"] = inner
        if "token" in copy:
            copy["token"] = REDACTED
        return repr(copy)


def build_register_frame(session_id: str, token: str) -> RegisterFrame:
    """Build the outbound taketurn/register frame.

    Args:
        session_id: Configured session identifier.
        token: Configured bearer token (kept in the mapping, redacted in repr).

    Returns:
        RegisterFrame with jsonrpc, id, method and params.
    """
    return RegisterFrame(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": REGISTER_METHOD,
            "params": {
                "sessionId": session_id,
                "token": token,
                "protocolVersion": 1,
                "application": {
                    "name": APPLICATION_NAME,
                    "version": APPLICATION_VERSION,
                    "language": APPLICATION_LANGUAGE,
                },
            },
        }
    )


def invalid_params(message: str) -> dict:
    """Build an INVALID_PARAMS error object without inventing a code.

    Args:
        message: Fixed adapter-level message.

    Returns:
        JSON-RPC error object dict.
    """
    envelope = to_envelope(CoreError(ErrorCode.INVALID_PARAMS, message))
    return error_object(envelope)


def outcome_error(outcome: object) -> dict:
    """Map a failed CallOutcome to an error object with an INTERNAL fallback.

    Args:
        outcome: CallOutcome dict or malformed value.

    Returns:
        JSON-RPC error object dict.
    """
    if isinstance(outcome, dict) and isinstance(outcome.get("error"), dict):
        return error_object(outcome["error"])
    envelope = to_envelope(CoreError(ErrorCode.INTERNAL, "INTERNAL"))
    return error_object(envelope)


def dispatch_request(request: object, submit: object) -> tuple:
    """Dispatch one decoded request to the submit callable.

    Args:
        request: Decoded Request value.
        submit: Callable submit(name, params, kind).

    Returns:
        Tuple of ("result", payload) or ("error", payload).
    """
    method = request.method  # type: ignore[union-attr]
    params = request.params  # type: ignore[union-attr]
    if method == "tools/list":
        return ("result", {"tools": tool_descriptors()})
    if method == "resources/list":
        return ("result", {"resources": resource_descriptors()})
    if method == "tools/call":
        if params is None:
            params = {}
        if not isinstance(params, dict):
            return (
                "error",
                invalid_params("Invalid params: name must be a string and arguments an object"),
            )
        name = params.get("name")
        arguments = params.get("arguments", {})
        if not isinstance(name, str) or not isinstance(arguments, dict):
            return (
                "error",
                invalid_params("Invalid params: name must be a string and arguments an object"),
            )
        outcome = submit(name, arguments, "tool")  # type: ignore[operator]
        if isinstance(outcome, dict) and outcome.get("ok") is True:
            return ("result", tool_call_result(outcome))
        return ("error", outcome_error(outcome))
    if method == "resources/read":
        if params is None:
            params = {}
        if not isinstance(params, dict):
            return ("error", invalid_params("Invalid params: uri must be a string"))
        uri = params.get("uri")
        if not isinstance(uri, str):
            return ("error", invalid_params("Invalid params: uri must be a string"))
        outcome = submit(uri, None, "resource")  # type: ignore[operator]
        if isinstance(outcome, dict) and outcome.get("ok") is True:
            return ("result", resource_read_result(uri, outcome))
        return ("error", outcome_error(outcome))
    return ("error", adapter_error("method_not_found", "Method not found"))


def route(raw: object, submit: object, *, stderr: object = None) -> dict | None:
    """Decode one inbound frame and produce the JSON-RPC response.

    Args:
        raw: Raw inbound frame.
        submit: Callable submit(name, params, kind).
        stderr: Optional stream for the internal-error diagnostic line.

    Returns:
        Response dict, or None for a notification.
    """
    decoded = decode_request(raw)
    if isinstance(decoded, dict):
        return {
            "jsonrpc": "2.0",
            "id": decoded.get("id"),
            "error": {
                "code": decoded["code"],
                "message": decoded["message"],
                "data": decoded["data"],
            },
        }
    request = decoded
    if request.id is None:  # type: ignore[union-attr]
        try:
            dispatch_request(request, submit)
        except Exception as exc:  # noqa: BLE001 -- isolation point: per-notification handler boundary
            if stderr is not None:
                _log.emit_line(stderr, "ttic internal error: " + type(exc).__name__)
        return None
    try:
        kind, payload = dispatch_request(request, submit)
    except Exception as exc:  # noqa: BLE001 -- isolation point: per-request handler boundary
        if stderr is not None:
            _log.emit_line(stderr, "ttic internal error: " + type(exc).__name__)
        envelope = to_envelope(CoreError(ErrorCode.INTERNAL, type(exc).__name__))
        return {"jsonrpc": "2.0", "id": request.id, "error": error_object(envelope)}  # type: ignore[union-attr]
    if kind == "result":
        return {"jsonrpc": "2.0", "id": request.id, "result": payload}  # type: ignore[union-attr]
    return {"jsonrpc": "2.0", "id": request.id, "error": payload}  # type: ignore[union-attr]
