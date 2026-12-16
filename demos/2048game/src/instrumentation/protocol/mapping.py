"""Pure protocol wire mapping over the frozen core contracts (I-12). Stdlib only."""

from __future__ import annotations

from src.instrumentation.core.bound import encode_bounded
from src.instrumentation.core.tools import RESOURCES, TOOLS

_ADAPTER_ERRORS: dict[str, tuple[int, str]] = {
    "parse": (-32700, "PARSE_ERROR"),
    "invalid_request": (-32600, "INVALID_REQUEST"),
    "method_not_found": (-32601, "METHOD_NOT_FOUND"),
}

_MIME_TYPE = "application/json"


def tool_descriptors(tools: dict = TOOLS) -> list[dict]:
    """Build tools/list wire descriptors in registry order.

    Args:
        tools: Mapping of name to ToolSpec, defaulting to frozen TOOLS.

    Returns:
        List of descriptor dicts with name, description, inputSchema.
    """
    result: list[dict] = []
    for spec in tools.values():
        result.append(
            {
                "name": spec.name,
                "description": spec.description,
                "inputSchema": dict(spec.input_schema),
            }
        )
    return result


def resource_descriptors(resources: dict = RESOURCES) -> list[dict]:
    """Build resources/list wire descriptors in registry order.

    Args:
        resources: Mapping of uri to tool name, defaulting to frozen RESOURCES.

    Returns:
        List of descriptor dicts with uri, name, description, mimeType.
    """
    result: list[dict] = []
    for uri, tool_name in resources.items():
        spec = TOOLS[tool_name]
        result.append(
            {"uri": uri, "name": spec.name, "description": spec.description, "mimeType": _MIME_TYPE}
        )
    return result


def tool_call_result(outcome: dict) -> dict:
    """Map a successful CallOutcome to the tools/call wire shape.

    Args:
        outcome: CallOutcome dict with truthy ok and a result value.

    Returns:
        Wire dict with content, structuredContent, isError keys.

    Raises:
        ValueError: If outcome is not a successful CallOutcome.
    """
    if not isinstance(outcome, dict) or "ok" not in outcome or not outcome["ok"]:
        raise ValueError("tool_call_result requires a successful CallOutcome")
    result = outcome["result"]
    text = encode_bounded(result).decode("utf-8")
    return {
        "content": [{"type": "text", "text": text}],
        "structuredContent": result,
        "isError": False,
    }


def resource_read_result(uri: str, outcome: dict) -> dict:
    """Map a successful resources/read CallOutcome to the wire shape.

    Args:
        uri: Resource URI echoed verbatim.
        outcome: CallOutcome dict whose result holds a text string.

    Returns:
        Wire dict with a contents list.

    Raises:
        ValueError: If outcome failed or result lacks a text string.
    """
    if not isinstance(outcome, dict) or "ok" not in outcome or not outcome["ok"]:
        raise ValueError("resource_read_result requires a successful CallOutcome")
    result = outcome["result"]
    if not isinstance(result, dict) or "text" not in result or not isinstance(result["text"], str):
        raise ValueError("resource_read_result requires a result with a text string")
    return {"contents": [{"uri": uri, "mimeType": _MIME_TYPE, "text": result["text"]}]}


def error_object(envelope: dict) -> dict:
    """Map a frozen error envelope to the JSON-RPC error object.

    Args:
        envelope: to_envelope output with code, tt_code, jsonrpc_code, message.

    Returns:
        JSON-RPC error dict with code, message, data keys.
    """
    name = envelope["code"]
    tt = envelope["tt_code"]
    jsonrpc_code = envelope["jsonrpc_code"]
    message = envelope["message"]
    return {"code": jsonrpc_code, "message": message, "data": {"code": name, "tt_code": tt}}


def adapter_error(kind: str, message: str) -> dict:
    """Build an adapter-level JSON-RPC error object.

    Args:
        kind: One of parse, invalid_request, method_not_found.
        message: Fixed caller message string.

    Returns:
        JSON-RPC error dict with tt_code None.

    Raises:
        ValueError: If kind is unknown.
    """
    if kind not in _ADAPTER_ERRORS:
        raise ValueError("unknown adapter error kind: " + str(kind))
    code, name = _ADAPTER_ERRORS[kind]
    return {"code": code, "message": message, "data": {"code": name, "tt_code": None}}
