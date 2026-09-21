"""Red-phase regression suite for TD-004 protocol JSON pretty-printing.

Verifies protocol/ttic-v1.schema.json and protocol/ttic-v1.examples.json
are multiline, 2-space indented, trailing-newline terminated, and
semantically identical to their parsed representation. Headless,
deterministic, Arrange-Act-Assert; stdlib json + pathlib only.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "protocol" / "ttic-v1.schema.json"
EXAMPLES_PATH = ROOT / "protocol" / "ttic-v1.examples.json"

EXPECTED_SCHEMA_DEFS = [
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

EXPECTED_EXAMPLE_KEYS = [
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
    "error_parse_error",
    "error_invalid_request",
    "error_method_not_found",
    "error_oversized_message",
    "error_registration_auth",
    "error_session_conflict",
    "version_rejection_error",
]


def _assert_multiline_and_indented(raw_text: str) -> None:
    # Arrange/Act done by caller; Assert shared formatting contract.
    lines = raw_text.splitlines()
    assert len(lines) > 50, f"Expected multiline file, got {len(lines)} lines"
    assert raw_text.endswith("\n"), "Expected trailing newline"
    assert not raw_text.endswith("\n\n"), "Expected single trailing newline"
    assert any(
        line.startswith("  ") and not line.startswith("    ") for line in lines
    ), "Expected 2-space indentation"


def test_schema_json_multiline_and_indented() -> None:
    # Arrange: path to the schema file.
    # Act: read raw text.
    raw_text = SCHEMA_PATH.read_text(encoding="utf-8")
    # Assert: multiline, indented, trailing newline.
    _assert_multiline_and_indented(raw_text)


def test_examples_json_multiline_and_indented() -> None:
    # Arrange: path to the examples file.
    # Act: read raw text.
    raw_text = EXAMPLES_PATH.read_text(encoding="utf-8")
    # Assert: multiline, indented, trailing newline.
    _assert_multiline_and_indented(raw_text)


def test_schema_json_semantic_equivalence() -> None:
    # Arrange: load reference data via the standard json parser.
    # Act: parse the schema file.
    raw_text = SCHEMA_PATH.read_text(encoding="utf-8")
    parsed = json.loads(raw_text)
    # Assert: key content plus exact indent=2 round-trip identity.
    assert parsed["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert parsed["title"] == "TTIC v1 Message Schema"
    assert set(EXPECTED_SCHEMA_DEFS) <= set(parsed["$defs"].keys())
    assert raw_text == json.dumps(parsed, indent=2, ensure_ascii=False) + "\n"


def test_examples_json_semantic_equivalence() -> None:
    # Arrange: load reference data via the standard json parser.
    # Act: parse the examples file.
    raw_text = EXAMPLES_PATH.read_text(encoding="utf-8")
    parsed = json.loads(raw_text)
    # Assert: key content plus exact indent=2 round-trip identity.
    assert parsed["version"] == 1
    assert parsed["$schema"] == "./ttic-v1.schema.json"
    assert set(EXPECTED_EXAMPLE_KEYS) <= set(parsed["examples"].keys())
    assert raw_text == json.dumps(parsed, indent=2, ensure_ascii=False) + "\n"
