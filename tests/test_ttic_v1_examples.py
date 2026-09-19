"""Red-phase validation suite for TTIC v1 worked examples.

Filesystem read-only; no GUI, no network, no external services.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

try:
    import jsonschema

    JSONSCHEMA_AVAILABLE = True
except ImportError:
    jsonschema = None  # type: ignore[assignment]
    JSONSCHEMA_AVAILABLE = False

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES_PATH = ROOT / "protocol" / "ttic-v1.examples.json"
SCHEMA_PATH = ROOT / "protocol" / "ttic-v1.schema.json"
DOC_PATH = ROOT / "protocol" / "ttic-v1.md"

REQUIRED_EXAMPLE_KEYS = [
    "register_request",
    "register_response_success",
    "register_response_failure",
    "tools_list_request",
    "tools_list_response",
    "tools_call_request",
    "tools_call_response_success",
    "tools_call_response_error",
    "resources_list_request",
    "resources_list_response",
    "resources_read_request",
    "resources_read_response",
    "version_rejection_error",
    "error_parse_error",
    "error_invalid_request",
    "error_method_not_found",
    "error_registration_auth",
    "error_session_conflict",
    "error_oversized_message",
]

ERROR_CODES = [-32700, -32600, -32601, -32000, -32001, -32002]


def _fail(message: str) -> tuple[bool, str]:
    """Return a failed validation tuple.

    Args:
        message: Human-readable reason the payload failed validation.

    Returns:
        A (False, message) tuple consumed by the structural validator.
    """
    return (False, message)


def structural_validate_ttic_message(message: dict, schema: dict) -> tuple[bool, str]:
    """Strict structural fallback validator. Never raises on invalid input.

    Args:
        message: Candidate TTIC v1 message payload to check.
        schema: Committed JSON schema (used for error-code allow-list context).

    Returns:
        A (is_valid, reason) tuple describing the validation outcome.
    """
    try:
        # Arrange/Act inline: base envelope checks
        if not isinstance(message, dict):
            return _fail("structural: message is not an object")
        if message.get("jsonrpc") != "2.0":
            return _fail("structural: missing or invalid jsonrpc 2.0")
        if "id" not in message:
            return _fail("structural: missing id")
        if message["id"] is not None and not isinstance(message["id"], (str, int)):
            return _fail("structural: invalid id type")
        # Branch A: requests
        if "method" in message:
            method_name = message["method"]
            if method_name == "taketurn/register":
                params = message.get("params")
                if not isinstance(params, dict):
                    return _fail("structural: register params not object")
                if params.get("protocolVersion") != 1:
                    return _fail("structural: bad protocolVersion")
                if not isinstance(params.get("token"), str) or not params["token"]:
                    return _fail("structural: bad token")
                if (
                    not isinstance(params.get("sessionId"), str)
                    or not params["sessionId"]
                ):
                    return _fail("structural: bad sessionId")
                app = params.get("application")
                if (
                    not isinstance(app, dict)
                    or "name" not in app
                    or "version" not in app
                ):
                    return _fail("structural: bad application descriptor")
                return (True, "structural: valid register_request")
            elif method_name == "tools/list":
                if not isinstance(message.get("params", {}), dict):
                    return _fail("structural: bad tools/list params")
                return (True, "structural: valid tools_list_request")
            elif method_name == "tools/call":
                params = message.get("params")
                if not isinstance(params, dict):
                    return _fail("structural: tools/call params not object")
                if not isinstance(params.get("name"), str) or not params["name"]:
                    return _fail("structural: bad tool name")
                if not isinstance(params.get("arguments"), dict):
                    return _fail("structural: missing tool arguments")
                return (True, "structural: valid tools_call_request")
            elif method_name == "resources/list":
                if not isinstance(message.get("params", {}), dict):
                    return _fail("structural: bad resources/list params")
                return (True, "structural: valid resources_list_request")
            elif method_name == "resources/read":
                params = message.get("params")
                if not isinstance(params, dict):
                    return _fail("structural: resources/read params not object")
                if not isinstance(params.get("uri"), str) or not params["uri"]:
                    return _fail("structural: bad uri")
                return (True, "structural: valid resources_read_request")
            else:
                return _fail(f"unknown method {method_name}")
        # Branch B: success responses
        if "result" in message:
            result = message["result"]
            if not isinstance(result, dict):
                return _fail("structural: result not object")
            if result.get("status") == "registered":
                if result.get("protocolVersion") != 1:
                    return _fail("structural: bad register response version")
                return (True, "structural: valid register_response_success")
            elif "tools" in result:
                if not isinstance(result["tools"], list):
                    return _fail("structural: tools not list")
                for t in result["tools"]:
                    if (
                        not isinstance(t, dict)
                        or "name" not in t
                        or "inputSchema" not in t
                    ):
                        return _fail("structural: bad tool definition")
                return (True, "structural: valid tools_list_response")
            elif "resources" in result:
                if not isinstance(result["resources"], list):
                    return _fail("structural: resources not list")
                for r in result["resources"]:
                    if not isinstance(r, dict) or "uri" not in r or "name" not in r:
                        return _fail("structural: bad resource definition")
                return (True, "structural: valid resources_list_response")
            elif "content" in result or "structuredContent" in result:
                if "content" in result and not isinstance(result["content"], list):
                    return _fail("structural: bad content")
                if "structuredContent" in result and not isinstance(
                    result["structuredContent"], dict
                ):
                    return _fail("structural: bad structuredContent")
                if "isError" in result and not isinstance(result["isError"], bool):
                    return _fail("structural: bad isError")
                return (
                    True,
                    "structural: valid tools_call_response or resources_read_response",
                )
            else:
                return _fail("unknown result shape")
        # Branch C: errors
        if "error" in message:
            err = message["error"]
            if not isinstance(err, dict):
                return _fail("structural: error not object")
            if "code" not in err or not isinstance(err["code"], int):
                return _fail("structural: bad error code")
            if "message" not in err or not isinstance(err["message"], str):
                return _fail("structural: bad error message")
            if err["code"] not in ERROR_CODES:
                return _fail(f"structural: unknown error code {err['code']}")
            if (
                "data" in err
                and isinstance(err["data"], dict)
                and "supported" in err["data"]
            ):
                if err["code"] != -32600:
                    return _fail("structural: supported only valid on -32600")
                if err["data"]["supported"] != 1:
                    return _fail("structural: invalid supported version")
                return (True, "structural: valid version_rejection_error")
            return (True, "structural: valid error_envelope")
        return _fail("message does not have method, result, or error")
    except Exception as exc:
        return _fail(f"structural: exception {exc!r}")


def validate_ttic_message(message: dict, schema: dict) -> tuple[bool, str]:
    """Dispatch to jsonschema when available, else structural fallback.

    Args:
        message: Candidate TTIC v1 message payload to check.
        schema: Committed TTIC v1 JSON schema document.

    Returns:
        A (is_valid, reason) tuple from the active validator backend.
    """
    if JSONSCHEMA_AVAILABLE:
        try:
            jsonschema.validate(instance=message, schema=schema)
            return (True, "validated by jsonschema Draft202012Validator")
        except jsonschema.ValidationError as err:
            return (False, f"jsonschema validation failed: {err.message}")
    return structural_validate_ttic_message(message, schema)


def _load_json(path: Path) -> dict:
    """Load a JSON document from disk.

    Args:
        path: Filesystem path to a UTF-8 JSON file.

    Returns:
        The parsed JSON document as a dict.
    """
    return json.loads(path.read_text(encoding="utf-8"))


def test_examples_json_parses_and_validates():
    # Arrange
    policy = "jsonschema" if JSONSCHEMA_AVAILABLE else "structural"
    examples_doc = _load_json(EXAMPLES_PATH)
    schema = _load_json(SCHEMA_PATH)
    # Act
    results = {
        k: validate_ttic_message(v, schema) for k, v in examples_doc["examples"].items()
    }
    # Assert
    assert results, f"no examples found (policy={policy})"
    failures = {k: r for k, r in results.items() if not r[0]}
    assert not failures, f"examples failed validation (policy={policy}): {failures}"


def test_markdown_examples_extracted_and_validated():
    # Arrange
    policy = "jsonschema" if JSONSCHEMA_AVAILABLE else "structural"
    text = DOC_PATH.read_text(encoding="utf-8")
    section = text[text.find("## 11.") :]
    blocks = re.findall(r"```json\s*(.*?)\s*```", section, re.DOTALL)
    schema = _load_json(SCHEMA_PATH)
    # Act
    parsed = [json.loads(b) for b in blocks]
    results = [validate_ttic_message(obj, schema) for obj in parsed]
    # Assert
    assert (
        len(blocks) >= 13
    ), f"expected >=13 §11 blocks, got {len(blocks)} (policy={policy})"
    assert all(
        ok for ok, _ in results
    ), f"markdown examples failed (policy={policy}): {results}"


def test_fallback_structural_validator_enforces_rules():
    # Arrange
    examples_doc = _load_json(EXAMPLES_PATH)
    schema = _load_json(SCHEMA_PATH)
    examples = examples_doc["examples"]
    # Act
    r1 = structural_validate_ttic_message(examples["register_request"], schema)
    r2 = structural_validate_ttic_message(
        examples["tools_call_response_success"], schema
    )
    r3 = structural_validate_ttic_message(examples["version_rejection_error"], schema)
    # Assert
    assert r1[0] and r2[0] and r3[0], f"structural fallback failed: {r1}, {r2}, {r3}"


def test_negative_invalid_examples_fail_validation():
    # Arrange
    policy = "jsonschema" if JSONSCHEMA_AVAILABLE else "structural"
    schema = _load_json(SCHEMA_PATH)
    invalid_cases = {
        "missing_jsonrpc": {"id": 1, "method": "tools/list"},
        "missing_id": {"jsonrpc": "2.0", "method": "tools/list"},
        "bad_protocol_version": {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "taketurn/register",
            "params": {
                "protocolVersion": 2,
                "token": "t",
                "sessionId": "s",
                "application": {"name": "n", "version": "v"},
            },
        },
        "missing_tool_arguments": {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "test_tool"},
        },
        "bad_error_code": {
            "jsonrpc": "2.0",
            "id": 1,
            "error": {"code": -99999, "message": "fail"},
        },
        "bad_version_rejection_data": {
            "jsonrpc": "2.0",
            "id": 1.5,
            "error": {
                "code": -32600,
                "message": "bad version",
                "data": {"supported": 2},
            },
        },
    }
    # Act + Assert
    for case_name, payload in invalid_cases.items():
        ok1, reason1 = validate_ttic_message(payload, schema)
        ok2, reason2 = structural_validate_ttic_message(payload, schema)
        assert ok1 is False, f"'{case_name}' passed dispatcher (policy={policy})"
        assert ok2 is False, f"'{case_name}' passed structural: {reason2}"


def test_coverage_all_contract_messages_present():
    # Arrange
    examples_doc = _load_json(EXAMPLES_PATH)
    # Act
    keys = set(examples_doc.get("examples", {}).keys())
    # Assert
    missing = [k for k in REQUIRED_EXAMPLE_KEYS if k not in keys]
    assert not missing, f"missing required examples: {missing}"
    assert len(keys) >= 19, f"expected >=19 examples, got {len(keys)}"
