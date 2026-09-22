"""Standalone TTIC outbound client sketch (Phase 1 Sprint 4 Task 4).

Connects outward over loopback WebSocket to the TTIC listener sketch,
performs taketurn/register handshake, tools/list and tools/call, and
exercises contract failure modes. Stdlib + websockets only (ADR-013).
"""

# CHANGELOG:
# - Sprint 4 (remediation 80b8513): added sanitize_token shared helper and fixed
#   failure-mode verdict tokens to be VERDICT_RE-compliant.
# - Sprint 5 Task 4 (TD-002): removed dead assignment in client sketch.

import argparse
import asyncio
import json
import sys
from dataclasses import dataclass, field
from typing import Any, cast


class ArgumentValidationError(ValueError):
    """Raised when CLI arguments fail fail-fast validation."""


@dataclass
class ClientConfig:
    """Connection and execution parameters for the client sketch."""

    host: str = "127.0.0.1"
    port: int = 8765
    token: str = "SECRET"
    session_id: str = "sess-123"
    app_name: str = "demo-app"
    app_version: str = "1.0.0"
    app_language: str = "python"
    mode: str = "happy_path"
    tool_name: str = "echo_tool"
    tool_args: dict[str, Any] = field(default_factory=dict)
    timeout: float = 5.0


@dataclass
class ParsedResponse:
    """Normalized view of one JSON-RPC response frame."""

    is_protocol_error: bool = False
    is_tool_error: bool = False
    error_code: int | None = None
    error_message: str = ""
    error_data: Any = None
    result_payload: Any = None
    content: list[Any] = field(default_factory=list)
    structured_content: Any = None
    request_id: Any = None


@dataclass
class Verdict:
    """Fixed-schema verdict record."""

    case: str = ""
    method: str = ""
    observed: str = ""
    status: str = "FAIL"


MODES = [
    "happy_path",
    "invalid_token",
    "wrong_session",
    "unsupported_version",
    "malformed_json",
    "unknown_request_id",
    "duplicate_response",
    "oversized_message",
]

FAILURE_METHOD = {
    "invalid_token": "taketurn/register",
    "wrong_session": "taketurn/register",
    "unsupported_version": "taketurn/register",
    "malformed_json": "taketurn/register",
    "unknown_request_id": "tools/call",
    "duplicate_response": "taketurn/register",
    "oversized_message": "taketurn/register",
}

EXPECTED_CODES = {
    "invalid_token": -32000,
    "wrong_session": -32001,
    "unsupported_version": -32600,
    "malformed_json": -32700,
    "unknown_request_id": -32600,
    "duplicate_response": -32600,
    "oversized_message": -32002,
}


def parse_arguments(args: list[str]) -> ClientConfig:
    """Parse and fail-fast validate CLI arguments.

    Args:
        args: Raw argument list (excluding program name).

    Returns:
        Validated ClientConfig.

    Raises:
        ArgumentValidationError: If any argument is invalid.
    """
    parser = argparse.ArgumentParser(description="TTIC client sketch")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--token", default="SECRET")
    parser.add_argument("--session-id", default="sess-123")
    parser.add_argument("--app-name", default="demo-app")
    parser.add_argument("--app-version", default="1.0.0")
    parser.add_argument("--app-language", default="python")
    parser.add_argument("--mode", choices=MODES, default="happy_path")
    parser.add_argument("--tool-name", default="echo_tool")
    parser.add_argument("--tool-args", default="{}")
    parser.add_argument("--timeout", type=float, default=5.0)
    try:
        parsed = parser.parse_args(args)
    except SystemExit as exc:
        raise ArgumentValidationError(f"argument parsing failed: exit {exc.code}") from exc
    if parsed.port is None or not 1 <= parsed.port <= 65535:
        raise ArgumentValidationError("port must be between 1 and 65535")
    if not parsed.token:
        raise ArgumentValidationError("token must not be empty")
    if not parsed.session_id:
        raise ArgumentValidationError("sessionId must not be empty")
    if not parsed.app_name:
        raise ArgumentValidationError("application name must not be empty")
    try:
        tool_args = json.loads(parsed.tool_args)
    except (ValueError, TypeError) as exc:
        raise ArgumentValidationError("tool-args must be a valid JSON object") from exc
    if not isinstance(tool_args, dict):
        raise ArgumentValidationError("tool-args must be a valid JSON object")
    if parsed.timeout is None or parsed.timeout <= 0:
        raise ArgumentValidationError("timeout must be positive")
    return ClientConfig(
        host=parsed.host,
        port=parsed.port,
        token=parsed.token,
        session_id=parsed.session_id,
        app_name=parsed.app_name,
        app_version=parsed.app_version,
        app_language=parsed.app_language,
        mode=parsed.mode,
        tool_name=parsed.tool_name,
        tool_args=tool_args,
        timeout=parsed.timeout,
    )


def build_register_request(
    request_id: int | str,
    token: str,
    session_id: str,
    app_name: str,
    app_version: str,
    app_language: str,
    protocol_version: int = 1,
) -> dict[str, Any]:
    """Build a taketurn/register JSON-RPC request.

    Args:
        request_id: JSON-RPC request identifier.
        token: Per-session authentication credential.
        session_id: Session binding identifier.
        app_name: Application descriptor name.
        app_version: Application descriptor version.
        app_language: Application descriptor language.
        protocol_version: TTIC major version, defaults to 1.

    Returns:
        Conformant taketurn/register request dict.
    """
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": "taketurn/register",
        "params": {
            "protocolVersion": protocol_version,
            "token": token,
            "sessionId": session_id,
            "application": {
                "name": app_name,
                "version": app_version,
                "language": app_language,
            },
        },
    }


def build_tools_list_request(request_id: int | str) -> dict[str, Any]:
    """Build a tools/list JSON-RPC request.

    Args:
        request_id: JSON-RPC request identifier.

    Returns:
        Conformant tools/list request dict.
    """
    return {"jsonrpc": "2.0", "id": request_id, "method": "tools/list", "params": {}}


def build_tools_call_request(
    request_id: int | str, name: str, arguments: dict[str, Any]
) -> dict[str, Any]:
    """Build a tools/call JSON-RPC request.

    Args:
        request_id: JSON-RPC request identifier.
        name: Tool name to invoke.
        arguments: Tool arguments object.

    Returns:
        Conformant tools/call request dict.
    """
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }


def build_failure_mode_payload(
    mode: str, config: ClientConfig, request_id: int | str
) -> str | bytes | dict[str, Any]:
    """Build the failure-mode payload for the given mode.

    Args:
        mode: Failure-mode key (invalid_token, wrong_session,
            unsupported_version, malformed_json, unknown_request_id,
            duplicate_response, oversized_message).
        config: Client connection and execution parameters.
        request_id: JSON-RPC id stamped on the derived request.

    Returns:
        Serialized JSON frame, raw malformed bytes, or dict payload.

    Raises:
        ArgumentValidationError: Unknown failure-mode key.
    """
    if mode == "invalid_token":
        req = build_register_request(
            request_id,
            "INVALID_BAD_TOKEN",
            config.session_id,
            config.app_name,
            config.app_version,
            config.app_language,
        )
        return json.dumps(req)
    if mode == "wrong_session":
        req = build_register_request(
            request_id,
            config.token,
            "foreign_session_999",
            config.app_name,
            config.app_version,
            config.app_language,
        )
        return json.dumps(req)
    if mode == "unsupported_version":
        req = build_register_request(
            request_id,
            config.token,
            config.session_id,
            config.app_name,
            config.app_version,
            config.app_language,
            protocol_version=2,
        )
        return json.dumps(req)
    if mode == "malformed_json":
        return '{"jsonrpc": "2.0", "id": 1, "method": "taketurn/register", "params": '
    if mode == "unknown_request_id":
        # Response frame bearing an id the listener never issued: the
        # listener rejects it as "duplicate response or invalid request"
        # (-32600), which is what EXPECTED_CODES requires for this mode.
        return '{"jsonrpc": "2.0", "id": 999999, "result": {"status": "registered"}}'
    if mode == "duplicate_response":
        return '{"jsonrpc": "2.0", "id": 1, "result": {"status": "registered"}}'
    if mode == "oversized_message":
        padding = "A" * (1048576 + 1024)
        req = build_register_request(
            request_id,
            config.token,
            config.session_id,
            padding,
            config.app_version,
            config.app_language,
        )
        return json.dumps(req)
    raise ArgumentValidationError(f"unknown failure mode: {mode}")


def parse_response(raw_message: str | bytes) -> ParsedResponse:
    """Parse one raw JSON-RPC frame into the hybrid error model.

    Args:
        raw_message: Raw frame bytes or text from the transport.

    Returns:
        ParsedResponse separating protocol errors from isError results.
    """
    if isinstance(raw_message, (bytes, bytearray)):
        try:
            raw_message = bytes(raw_message).decode("utf-8")
        except (UnicodeDecodeError, ValueError):
            return ParsedResponse(
                is_protocol_error=True,
                error_code=-32700,
                error_message="malformed json",
            )
    try:
        obj = json.loads(raw_message)
    except (ValueError, TypeError):
        return ParsedResponse(
            is_protocol_error=True, error_code=-32700, error_message="malformed json"
        )
    if not isinstance(obj, dict):
        return ParsedResponse(
            is_protocol_error=True,
            error_code=-32600,
            error_message="invalid json-rpc envelope",
        )
    if "error" in obj:
        err = obj.get("error") or {}
        return ParsedResponse(
            is_protocol_error=True,
            is_tool_error=False,
            error_code=err.get("code"),
            error_message=str(err.get("message", "")),
            error_data=err.get("data"),
            request_id=obj.get("id"),
        )
    if "result" in obj:
        result = obj.get("result") or {}
        is_err = bool(result.get("isError", False)) if isinstance(result, dict) else False
        return ParsedResponse(
            is_protocol_error=False,
            is_tool_error=is_err,
            result_payload=result,
            content=result.get("content", []) if isinstance(result, dict) else [],
            structured_content=result.get("structuredContent")
            if isinstance(result, dict)
            else None,
            request_id=obj.get("id"),
        )
    return ParsedResponse(
        is_protocol_error=True,
        error_code=-32600,
        error_message="invalid json-rpc envelope",
    )


def sanitize_token(raw_value: Any, fallback: str = "FAILURE", max_len: int = 64) -> str:
    """Sanitize a value into a VERDICT_RE-compliant token.

    Args:
        raw_value: Arbitrary string or integer input to normalize.
        fallback: Token returned when input is empty or sanitizes to empty.
        max_len: Maximum token length before per-character sanitization.

    Returns:
        Token matching ^[a-zA-Z0-9_]+$.
    """
    text_val = "" if raw_value is None else str(raw_value)
    if not text_val:
        return fallback
    truncated_val = text_val.replace(" ", "_")[:max_len]
    clean_chars = [c if c.isalnum() or c == "_" else "_" for c in truncated_val]
    result = "".join(clean_chars)
    return result or fallback


def classify_verdict(
    case_name: str, method: str, parsed: ParsedResponse, expected_status: str
) -> Verdict:
    """Classify a parsed response into a PASS/FAIL verdict.

    Args:
        case_name: Verification case label for the verdict line.
        method: TTIC method under test.
        parsed: Parsed hybrid-error-model response.
        expected_status: Expected outcome key or happy_path.

    Returns:
        Verdict with observed token and PASS/FAIL status.
    """
    if expected_status == "happy_path":
        if not parsed.is_protocol_error and not parsed.is_tool_error:
            return Verdict(case=case_name, method=method, observed="SUCCESS", status="PASS")
        observed = sanitize_token(parsed.error_message, fallback="FAILURE")
        return Verdict(case=case_name, method=method, observed=observed, status="FAIL")
    expected_code = EXPECTED_CODES.get(expected_status)
    if (
        parsed.is_protocol_error
        and parsed.error_code is not None
        and parsed.error_code == expected_code
    ):
        return Verdict(
            case=case_name,
            method=method,
            observed=sanitize_token(f"REJECTED_CODE_{abs(parsed.error_code)}"),
            status="PASS",
        )
    return Verdict(case=case_name, method=method, observed="UNEXPECTED_RESPONSE", status="FAIL")


def emit_verdict(verdict: Verdict) -> None:
    """Print one fixed-schema verdict line to stdout.

    Args:
        verdict: Verdict dataclass to render.

    Returns:
        None; writes one VERDICT line with flush.
    """
    print(
        f"VERDICT: case={verdict.case} method={verdict.method} observed={verdict.observed} status={verdict.status}",
        flush=True,
    )


async def _send_receive(transport: Any, payload: str | bytes, timeout: float) -> ParsedResponse:
    await transport.send(payload)
    raw = await asyncio.wait_for(transport.receive(), timeout=timeout)
    return parse_response(raw)


async def run_client(config: ClientConfig, transport: Any | None = None) -> int:
    """Execute the client workflow and return an exit code.

    Args:
        config: Client connection and execution parameters.
        transport: Injected transport double; live socket when None.

    Returns:
        Process exit code (0 success, 1 verification failure).
    """
    if transport is None:
        import websockets  # lazy: unit tests with injected transport never need it

        ws = await websockets.connect(f"ws://{config.host}:{config.port}")

        class _WsTransport:
            def __init__(self, ws: Any) -> None:
                self._ws = ws

            async def send(self, message: str | bytes) -> None:
                await self._ws.send(
                    message if isinstance(message, str) else message.decode("utf-8")
                )

            async def receive(self) -> str:
                raw_message = await self._ws.recv()
                return cast(str, raw_message)

            async def close(self) -> None:
                await self._ws.close()

        transport = _WsTransport(ws)
    try:
        if config.mode == "happy_path":
            reg = build_register_request(
                1,
                config.token,
                config.session_id,
                config.app_name,
                config.app_version,
                config.app_language,
            )
            parsed = await _send_receive(transport, json.dumps(reg), config.timeout)
            verdict = classify_verdict(
                "happy_path_register", "taketurn/register", parsed, "happy_path"
            )
            emit_verdict(verdict)
            if verdict.status != "PASS":
                return 1
            lst = build_tools_list_request(2)
            parsed = await _send_receive(transport, json.dumps(lst), config.timeout)
            verdict = classify_verdict("happy_path_tools_list", "tools/list", parsed, "happy_path")
            emit_verdict(verdict)
            if verdict.status != "PASS":
                return 1
            call = build_tools_call_request(3, config.tool_name, config.tool_args)
            parsed = await _send_receive(transport, json.dumps(call), config.timeout)
            if (
                not parsed.is_protocol_error
                and not parsed.is_tool_error
                and parsed.structured_content is None
            ):
                parsed = ParsedResponse(
                    is_protocol_error=True,
                    error_code=-32600,
                    error_message="missing structuredContent",
                )
            verdict = classify_verdict("happy_path_tools_call", "tools/call", parsed, "happy_path")
            emit_verdict(verdict)
            return 0 if verdict.status == "PASS" else 1
        payload = build_failure_mode_payload(config.mode, config, request_id=1)
        wire_payload = json.dumps(payload) if isinstance(payload, dict) else payload
        parsed = await _send_receive(transport, wire_payload, config.timeout)
        verdict = classify_verdict(
            config.mode,
            FAILURE_METHOD.get(config.mode, "taketurn/register"),
            parsed,
            config.mode,
        )
        emit_verdict(verdict)
        return 0 if verdict.status == "PASS" else 1
    finally:
        try:
            await transport.close()
        except Exception:
            pass


def main() -> None:
    """CLI entry point with fail-fast validation (exit code 2)."""
    try:
        config = parse_arguments(sys.argv[1:])
    except ArgumentValidationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc
    raise SystemExit(asyncio.run(run_client(config)))


if __name__ == "__main__":
    main()
