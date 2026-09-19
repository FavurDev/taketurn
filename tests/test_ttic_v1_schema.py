"""Red-phase conformance suite for protocol/ttic-v1.schema.json.

Verifies the TTIC v1 JSON Schema (Draft 2020-12) per the Sprint 4 Task 2
blueprint TDD Test Structure (test_01..test_10). Headless, deterministic,
Arrange-Act-Assert; no network, no display. Uses jsonschema
Draft202012Validator when importable, else a structural fallback.
"""

from __future__ import annotations

import json
from pathlib import Path

try:
    from jsonschema import Draft202012Validator  # type: ignore
except Exception:  # pragma: no cover - fallback path
    Draft202012Validator = None  # type: ignore[assignment]

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "protocol" / "ttic-v1.schema.json"

EXPECTED_DEFS = [
    "register_request",
    "register_response_success",
    "register_response_failure",
    "tools_list_request",
    "tools_list_response",
    "tools_call_request",
    "tools_call_response",
    "resources_list_request",
    "resources_list_response",
    "resources_read_request",
    "resources_read_response",
    "error_envelope",
    "version_rejection_error",
]

SIX_CODES = [-32700, -32600, -32601, -32000, -32001, -32002]


def load_schema() -> dict:
    """Read and parse the schema file (raises FileNotFoundError in red phase)."""
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def get_def_validator(def_name: str):
    """Return a validator bound to schema $defs/def_name via $ref."""
    schema = load_schema()
    assert (
        Draft202012Validator is not None
    ), "jsonschema Draft202012Validator unavailable"
    ref_schema = {"$ref": f"#/$defs/{def_name}", "$defs": schema.get("$defs", {})}
    # Merge root $schema dialect hint if present.
    if "$schema" in schema:
        ref_schema["$schema"] = schema["$schema"]
    return Draft202012Validator(ref_schema)


def _walk_no_additional_false(node) -> int:
    count = 0
    if isinstance(node, dict):
        if node.get("additionalProperties") is False:
            count += 1
        for value in node.values():
            count += _walk_no_additional_false(value)
    elif isinstance(node, list):
        for item in node:
            count += _walk_no_additional_false(item)
    return count


def test_01_schema_loads_and_parses_valid_json():
    # Arrange
    schema_path = SCHEMA_PATH
    # Act
    text = schema_path.read_text(encoding="utf-8")
    data = json.loads(text)
    # Assert
    assert isinstance(data, dict)
    assert data["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert data["title"] == "TTIC v1 Message Schema"


def test_02_schema_valid_draft_2020_12():
    # Arrange
    data = load_schema()
    validator_cls = Draft202012Validator
    # Act
    assert validator_cls is not None, "jsonschema library not available"
    validator_cls.check_schema(data)
    # Assert (no exception means valid)


def test_03_defs_inventory_complete():
    # Arrange
    data = load_schema()
    expected_defs = list(EXPECTED_DEFS)
    # Act
    present_defs = list(data.get("$defs", {}).keys())
    # Assert
    missing = [d for d in expected_defs if d not in present_defs]
    assert not missing, f"missing $defs: {missing}"


def test_04_no_additional_properties_false_anywhere():
    # Arrange
    data = load_schema()
    # Act
    count = _walk_no_additional_false(data)
    # Assert
    assert count == 0, f"found {count} additionalProperties:false instances"


def test_05_register_request_positive_and_unknown_fields():
    # Arrange
    validator = get_def_validator("register_request")
    valid_req = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "taketurn/register",
        "params": {
            "protocolVersion": 1,
            "token": "SEC",
            "sessionId": "s-1",
            "application": {"name": "app", "version": "1.0", "extra_prop": "preserved"},
        },
        "extra_envelope": 42,
    }
    # Act
    errors = list(validator.iter_errors(valid_req))
    # Assert
    assert errors == [], f"unexpected errors: {errors}"


def test_06_register_request_negative_missing_token_or_bad_version():
    # Arrange
    validator = get_def_validator("register_request")
    bad_req_1 = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "taketurn/register",
        "params": {
            "protocolVersion": 1,
            "sessionId": "s-1",
            "application": {"name": "app", "version": "1.0"},
        },
    }
    bad_req_2 = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "taketurn/register",
        "params": {
            "protocolVersion": 2,
            "token": "SEC",
            "sessionId": "s-1",
            "application": {"name": "app", "version": "1.0"},
        },
    }
    # Act
    errs_1 = list(validator.iter_errors(bad_req_1))
    errs_2 = list(validator.iter_errors(bad_req_2))
    # Assert
    assert len(errs_1) > 0 and len(errs_2) > 0


def test_07_register_response_success_and_failure():
    # Arrange
    success_val = get_def_validator("register_response_success")
    failure_val = get_def_validator("register_response_failure")
    good_success = {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {
            "status": "registered",
            "protocolVersion": 1,
            "capabilities": {"tools": True},
        },
    }
    good_failure = {
        "jsonrpc": "2.0",
        "id": 1,
        "error": {
            "code": -32000,
            "message": "auth failed",
            "data": {"reason": "bad token"},
        },
    }
    bad_failure = {
        "jsonrpc": "2.0",
        "id": 1,
        "error": {"code": -99999, "message": "bad code"},
    }
    # Act
    err_s = list(success_val.iter_errors(good_success))
    err_f = list(failure_val.iter_errors(good_failure))
    err_bf = list(failure_val.iter_errors(bad_failure))
    # Assert
    assert len(err_s) == 0 and len(err_f) == 0 and len(err_bf) > 0


def test_08_tools_call_response_hybrid_error_model():
    # Arrange
    val = get_def_validator("tools_call_response")
    happy_result = {
        "jsonrpc": "2.0",
        "id": 3,
        "result": {
            "content": [{"type": "text", "text": "done"}],
            "structuredContent": {"val": 10},
            "isError": False,
        },
    }
    app_err_result = {
        "jsonrpc": "2.0",
        "id": 3,
        "result": {
            "content": [{"type": "text", "text": "tool fail"}],
            "structuredContent": {"error": "syntax"},
            "isError": True,
        },
    }
    # Act
    err_happy = list(val.iter_errors(happy_result))
    err_app = list(val.iter_errors(app_err_result))
    # Assert
    assert len(err_happy) == 0 and len(err_app) == 0


def test_09_error_envelopes_six_codes_enum():
    # Arrange
    val = get_def_validator("error_envelope")
    codes = list(SIX_CODES)
    # Act
    code_results = [
        len(
            list(
                val.iter_errors(
                    {"jsonrpc": "2.0", "id": 1, "error": {"code": c, "message": "msg"}}
                )
            )
        )
        == 0
        for c in codes
    ]
    invalid_code_res = len(
        list(
            val.iter_errors(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "error": {"code": -32003, "message": "invalid"},
                }
            )
        )
    )
    # Assert
    assert all(code_results) and invalid_code_res > 0


def test_10_version_rejection_actionable_supported_1():
    # Arrange
    val = get_def_validator("version_rejection_error")
    good_reject = {
        "jsonrpc": "2.0",
        "id": 1,
        "error": {
            "code": -32600,
            "message": "unsupported major version",
            "data": {"supported": 1},
        },
    }
    bad_reject = {
        "jsonrpc": "2.0",
        "id": 1,
        "error": {"code": -32600, "message": "unsupported", "data": {"supported": 2}},
    }
    # Act
    err_good = list(val.iter_errors(good_reject))
    err_bad = list(val.iter_errors(bad_reject))
    # Assert
    assert len(err_good) == 0 and len(err_bad) > 0
