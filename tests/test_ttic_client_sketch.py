"""Red-phase headless suite for the TTIC client sketch.

Loads probes/ttic/client_sketch.py via importlib spec_from_file_location.
Headless: MockTransportConnection test double only, no live sockets.
All tests FAIL while the probe module is absent (red phase).
"""

# CHANGELOG:
# - Sprint 4 (remediation 80b8513): added 7-mode parametrized VERDICT_RE
#   conformance test for failure-mode verdict lines.
# - Sprint 5 Task 4 (TD-001): added README-CLI consistency regression test.

from __future__ import annotations

import ast
import asyncio
import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PROBE_PATH = ROOT / "probes" / "ttic" / "client_sketch.py"
SCHEMA_PATH = ROOT / "protocol" / "ttic-v1.schema.json"

VERDICT_RE = re.compile(
    r"^VERDICT: case=[a-zA-Z0-9_]+ method=[a-zA-Z0-9_/]+ observed=[a-zA-Z0-9_]+ status=(PASS|FAIL)$"
)


def load_probe():
    """Load probes/ttic/client_sketch.py; fails in red phase."""
    # Arrange
    assert PROBE_PATH.exists(), f"probe absent (red phase): {PROBE_PATH}"
    # Act
    spec = importlib.util.spec_from_file_location("client_sketch", PROBE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # Assert
    return module


def load_schema_defs():
    """Load $defs from the TTIC v1 JSON schema."""
    # Arrange
    raw = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    # Act
    defs = raw.get("$defs", {})
    # Assert
    assert defs, "schema $defs missing"
    return defs


def assert_structural_conformance(payload: dict, method: str, defs: dict) -> None:
    """Minimal structural conformance check against schema $defs (no jsonschema dep)."""
    # Arrange
    key = {
        "taketurn/register": "register_request",
        "tools/list": "tools_list_request",
        "tools/call": "tools_call_request",
    }[method]
    expected = defs[key]
    # Act: check required top-level keys and consts
    # Assert
    for req in expected.get("required", []):
        assert req in payload, f"missing required field {req!r} for {key}"
    assert payload["jsonrpc"] == "2.0"
    assert payload["method"] == expected["properties"]["method"]["const"]
    params = payload["params"]
    for req in expected["properties"]["params"].get("required", []):
        assert req in params, f"missing required param {req!r} for {key}"
    if method == "taketurn/register":
        assert params["protocolVersion"] == 1


class MockTransportConnection:
    """Async test double for the transport interface."""

    def __init__(self, canned_responses: list[str | bytes] | None = None):
        """Initialise buffers."""
        self.sent_messages: list[str | bytes] = []
        self.canned_responses: list[str | bytes] = list(canned_responses or [])
        self.closed = False

    async def send(self, message: str | bytes) -> None:
        """Record an outgoing message."""
        self.sent_messages.append(message)

    async def receive(self) -> str | bytes:
        """Return the next canned response."""
        assert self.canned_responses, "no canned responses left"
        return self.canned_responses.pop(0)

    async def close(self) -> None:
        """Mark the transport closed."""
        self.closed = True


def _config(probe, mode="happy_path"):
    # Arrange helper
    return probe.ClientConfig(
        host="127.0.0.1",
        port=8765,
        token="SECRET",
        session_id="sess-123",
        app_name="demo-app",
        app_version="1.0.0",
        app_language="python",
        mode=mode,
        tool_name="get_state",
        tool_args={},
        timeout=5.0,
    )


def test_register_request_shape():
    """TEST-1: register request shape conformance."""
    # Arrange
    probe = load_probe()
    defs = load_schema_defs()
    # Act
    payload = probe.build_register_request(
        request_id=1,
        token="TEST_TOKEN",
        session_id="sess-abc",
        app_name="my-app",
        app_version="2.1.0",
        app_language="python",
        protocol_version=1,
    )
    # Assert
    assert payload == {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "taketurn/register",
        "params": {
            "protocolVersion": 1,
            "token": "TEST_TOKEN",
            "sessionId": "sess-abc",
            "application": {"name": "my-app", "version": "2.1.0", "language": "python"},
        },
    }
    assert_structural_conformance(payload, "taketurn/register", defs)


def test_tools_list_request_shape():
    """TEST-2: tools/list request shape conformance."""
    # Arrange
    probe = load_probe()
    defs = load_schema_defs()
    # Act
    payload = probe.build_tools_list_request(request_id=2)
    # Assert
    assert payload == {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
    assert_structural_conformance(payload, "tools/list", defs)


def test_tools_call_request_shape():
    """TEST-3: tools/call request shape conformance."""
    # Arrange
    probe = load_probe()
    defs = load_schema_defs()
    # Act
    payload = probe.build_tools_call_request(
        request_id=3, name="get_state", arguments={"verbosity": "high"}
    )
    # Assert
    assert payload == {
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/call",
        "params": {"name": "get_state", "arguments": {"verbosity": "high"}},
    }
    assert_structural_conformance(payload, "tools/call", defs)


def test_hybrid_error_model_response_parsing():
    """TEST-4: hybrid error model response parsing."""
    # Arrange
    probe = load_probe()
    env1 = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "error": {
                "code": -32000,
                "message": "registration rejected: invalid token",
                "data": {"reason": "invalid token"},
            },
        }
    )
    env2 = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "result": {
                "content": [{"type": "text", "text": "state ready"}],
                "structuredContent": {"state": "ready"},
                "isError": False,
            },
        }
    )
    env3 = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "result": {
                "isError": True,
                "content": [{"type": "text", "text": "tool failed"}],
                "structuredContent": {"reason": "bad state"},
            },
        }
    )
    # Act
    p1 = probe.parse_response(env1)
    p2 = probe.parse_response(env2)
    p3 = probe.parse_response(env3)
    # Assert
    assert (
        p1.is_protocol_error is True
        and p1.error_code == -32000
        and p1.is_tool_error is False
    )
    assert p2.is_protocol_error is False and p2.is_tool_error is False
    assert p2.structured_content == {"state": "ready"}
    assert p3.is_protocol_error is False and p3.is_tool_error is True
    assert p3.structured_content == {"reason": "bad state"}


@pytest.mark.parametrize(
    "mode",
    [
        "invalid_token",
        "wrong_session",
        "unsupported_version",
        "malformed_json",
        "unknown_request_id",
        "duplicate_response",
        "oversized_message",
    ],
)
def test_failure_mode_payload_derivation(mode):
    """TEST-5: failure-mode payload derivation for all 7 modes."""
    # Arrange
    probe = load_probe()
    config = _config(probe)
    # Act
    payload = probe.build_failure_mode_payload(mode, config, request_id=1)
    # Assert
    if mode == "invalid_token":
        assert (
            "INVALID_BAD_TOKEN" in json.dumps(payload)
            if isinstance(payload, dict)
            else "INVALID_BAD_TOKEN" in str(payload)
        )
    elif mode == "wrong_session":
        assert (
            "foreign_session_999" in json.dumps(payload)
            if isinstance(payload, dict)
            else "foreign_session_999" in str(payload)
        )
    elif mode == "unsupported_version":
        text = (
            json.dumps(payload) if isinstance(payload, (dict, list)) else str(payload)
        )
        assert '"protocolVersion": 2' in text or '"protocolVersion":2' in text
    elif mode == "malformed_json":
        assert isinstance(payload, (str, bytes))
        with pytest.raises(json.JSONDecodeError):
            json.loads(
                payload if isinstance(payload, str) else bytes(payload).decode("utf-8")
            )
    elif mode == "unknown_request_id":
        obj = json.loads(payload) if isinstance(payload, (str, bytes)) else payload
        assert obj["id"] == 999999
    elif mode == "duplicate_response":
        obj = json.loads(payload) if isinstance(payload, (str, bytes)) else payload
        assert "result" in obj and "method" not in obj
    elif mode == "oversized_message":
        raw = payload if isinstance(payload, (str, bytes)) else json.dumps(payload)
        size = len(raw.encode("utf-8")) if isinstance(raw, str) else len(bytes(raw))
        assert size > 1048576


@pytest.mark.parametrize(
    "args",
    [
        ["--port", "0"],
        ["--port", "70000"],
        ["--token", ""],
        ["--session-id", ""],
        ["--tool-args", "{bad_json"],
        ["--mode", "nonexistent"],
    ],
)
def test_cli_argument_validation_fail_fast(args):
    """TEST-6: fail-fast CLI argument validation."""
    # Arrange
    probe = load_probe()
    # Act + Assert
    with pytest.raises(probe.ArgumentValidationError):
        probe.parse_arguments(args)


@pytest.mark.parametrize(
    ("mode", "expected_code"),
    [
        ("invalid_token", -32000),
        ("wrong_session", -32001),
        ("unsupported_version", -32600),
        ("malformed_json", -32700),
        ("unknown_request_id", -32600),
        ("duplicate_response", -32600),
        ("oversized_message", -32002),
    ],
)
def test_failure_mode_verdict_transcript_regex_contract(capsys, mode, expected_code):
    """Failure-mode verdict lines must match VERDICT_RE (red phase)."""
    # Arrange
    probe = load_probe()
    method = probe.FAILURE_METHOD[mode]
    parsed = probe.ParsedResponse(
        is_protocol_error=True,
        is_tool_error=False,
        error_code=expected_code,
        error_message="Simulated error",
    )
    case = mode + "_case"
    # Act
    verdict = probe.classify_verdict(case, method, parsed, mode)
    probe.emit_verdict(verdict)
    out = capsys.readouterr().out.strip()
    # Assert
    assert verdict.status == "PASS"
    assert "-" not in verdict.observed
    assert VERDICT_RE.match(out), f"bad verdict line: {out!r}"


def test_verdict_transcript_regex_contract(capsys):
    """TEST-7: verdict transcript regex contract."""
    # Arrange
    probe = load_probe()
    verdict = probe.Verdict(
        case="test_case", method="tools/call", observed="SUCCESS", status="PASS"
    )
    # Act
    probe.emit_verdict(verdict)
    out = capsys.readouterr().out.strip()
    # Assert
    assert VERDICT_RE.match(out), f"bad verdict line: {out!r}"


def test_full_client_headless_workflow(capsys):
    """TEST-8: full client headless workflow with mock transport."""
    # Arrange
    probe = load_probe()
    canned = [
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "result": {
                    "status": "registered",
                    "protocolVersion": 1,
                    "capabilities": {"tools": True},
                },
            }
        ),
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "result": {
                    "tools": [
                        {
                            "name": "get_state",
                            "description": "d",
                            "inputSchema": {"type": "object"},
                        }
                    ]
                },
            }
        ),
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "result": {
                    "content": [{"type": "text", "text": "ok"}],
                    "structuredContent": {"state": "active"},
                    "isError": False,
                },
            }
        ),
    ]
    transport = MockTransportConnection(canned_responses=list(canned))
    config = _config(probe, mode="happy_path")
    # Act
    code = asyncio.run(probe.run_client(config, transport=transport))
    out = capsys.readouterr().out
    # Assert
    assert code == 0
    assert len(transport.sent_messages) == 3
    methods = [json.loads(m)["method"] for m in transport.sent_messages]
    assert methods == ["taketurn/register", "tools/list", "tools/call"]
    assert out.count("status=PASS") == 3


def test_readme_ttic_client_cli_and_output_consistency():
    """TEST-1: README TTIC client section documents all MODES and VERDICT output."""
    # Arrange
    probe = load_probe()
    readme_text = (ROOT / "probes" / "README.md").read_text(encoding="utf-8")
    # Act
    start = readme_text.index("### probes/ttic/client_sketch.py")
    rest = readme_text[start:]
    nxt = rest.find("\n## ", 1)
    section = rest[:nxt] if nxt != -1 else rest
    # Assert
    for mode in probe.MODES:
        assert mode in section, f"mode {mode!r} missing from README client section"
    assert "VERDICT: case=" in section
    assert "status=<PASS|FAIL>" in section or "status=PASS" in section
    # TRANSCRIPT output belongs to listener_sketch.py, not client_sketch.py:
    assert (
        "TRANSCRIPT" in section
    ), "TRANSCRIPT attribution note missing from client section"
    assert "listener_sketch.py" in section


def test_adr013_boundary_statement_enforcement():
    """TEST-9: ADR-013 AST boundary check."""
    # Arrange
    assert PROBE_PATH.exists(), f"probe absent (red phase): {PROBE_PATH}"
    source = PROBE_PATH.read_text(encoding="utf-8")
    # Act
    tree = ast.parse(source)
    # Assert
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert "listener_sketch" not in alias.name
                assert "probes" not in alias.name
                assert alias.name != "taketurn" and not alias.name.startswith(
                    "taketurn."
                )
                assert alias.name != "src.taketurn" and not alias.name.startswith(
                    "src."
                )
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            assert "listener_sketch" not in mod
            assert "probes" not in mod
            assert mod != "taketurn" and not mod.startswith("taketurn.")
            assert mod != "src" and not mod.startswith("src.")
