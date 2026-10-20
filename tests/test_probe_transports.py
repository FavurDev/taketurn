"""Red-phase suite for the Task 5 MCP transport parity probe.

Loads probes/mcp/probe_transports.py via importlib
spec_from_file_location. Headless, no live subprocesses: stdio_client,
streamablehttp_client and ClientSession are mocked per the blueprint.
All tests FAIL while the probe module is absent (red phase).
"""

from __future__ import annotations

import ast
import importlib.util
import json
import re
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, TypeVar
from unittest import mock

import anyio
import pytest

mcp = pytest.importorskip(
    "mcp", reason="OPTIONAL_EXTRA:mcp - official mcp SDK required for probe operations"
)
from mcp import types  # noqa: E402  # guarded by pytest.importorskip above

ROOT = Path(__file__).resolve().parent.parent
PROBE_PATH = ROOT / "probes" / "mcp" / "probe_transports.py"

_T = TypeVar("_T")


def run_async(func: Callable[[], Awaitable[_T]]) -> _T:
    """Drive an async closure to completion via anyio.run."""
    return anyio.run(func)


def load_probe():
    """Load probes/mcp/probe_transports.py; fails in red phase."""
    # Arrange
    assert PROBE_PATH.exists(), f"probe absent (red phase): {PROBE_PATH}"
    # Act
    spec = importlib.util.spec_from_file_location("probe_transports", PROBE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # Assert
    return module


def _make_stdio_ctx():
    """Build a fake stdio_client context manager yielding dummy streams."""

    @asynccontextmanager
    async def _ctx(_params):
        yield (object(), object())

    return _ctx


def _make_http_ctx():
    """Build a fake streamablehttp_client context manager yielding streams."""

    @asynccontextmanager
    async def _ctx(*args, **kwargs):
        yield (object(), object(), lambda: "fake-session-id")

    return _ctx


class FakeSession:
    """Async ClientSession stand-in with canned echo results."""

    def __init__(
        self,
        call_result: Any = None,
        prompts_error: Any = None,
    ) -> None:
        self._call_result = call_result
        self._prompts_error = prompts_error

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def initialize(self):
        return None

    async def call_tool(self, name: str, arguments: dict[str, Any]):
        return self._call_result

    async def list_prompts(self):
        if self._prompts_error is not None:
            raise self._prompts_error
        return []


def _echo_call_result(msg: str) -> types.CallToolResult:
    # Arrange helper: canned CallToolResult matching fixture_server shapes.
    return types.CallToolResult(
        structuredContent={
            "echo": msg,
            "timestamp": "2026-09-18T10:00:00Z",
            "length": len(msg),
        },
        content=[types.TextContent(type="text", text=f"Echo: {msg}")],
    )


def _passing_evidence(probe):
    # Arrange helper: populated TransportsEvidenceRecord with passing verdicts.
    return probe.TransportsEvidenceRecord(
        stdio_status="PASS",
        http_status="PASS",
        parity_status="PASS",
        capability_status="ERROR_RAISED",
        capability_detail="McpError",
        tasks_status="NOT_IMPLEMENTED",
        auth_status="SUPPORTED",
        redaction_status="PASS",
        legacy_sse_required=False,
        overall_verdict="PASS",
        stdio_result={"structuredContent": {"echo": "x"}},
        http_result={"structuredContent": {"echo": "x"}},
        sdk_version="2.2.0",
    )


def test_transport_parity_stdio_and_streamable_http():
    # Arrange
    probe = load_probe()
    msg = "Parity Test String"
    canned = _echo_call_result(msg)
    stdio_session = FakeSession(call_result=canned)
    http_session = FakeSession(call_result=canned)
    # Act
    with mock.patch("mcp.client.stdio.stdio_client", _make_stdio_ctx()):
        with mock.patch.object(probe, "ClientSession", return_value=stdio_session, create=True):
            stdio_obs, stdio_result = run_async(
                lambda: probe.probe_stdio_transport("fake/path/fixture_server.py", msg)
            )
    with mock.patch("mcp.client.streamable_http.streamablehttp_client", _make_http_ctx()):
        with mock.patch.object(probe, "ClientSession", return_value=http_session, create=True):
            http_obs, http_result = run_async(
                lambda: probe.probe_streamable_http_transport("http://127.0.0.1:9/mcp", msg, None)
            )
    # Assert
    assert stdio_obs.status == "PASS"
    assert http_obs.status == "PASS"
    assert stdio_result.structuredContent["echo"] == http_result.structuredContent["echo"]
    assert stdio_result.structuredContent["echo"] == msg


def test_unsupported_capability_surfacing_behavior_recorded():
    # Arrange
    probe = load_probe()
    from mcp.shared.exceptions import McpError

    err = McpError(types.ErrorData(code=-32601, message="Method not found: prompts/list"))
    session = FakeSession(prompts_error=err)
    # Act
    obs = run_async(lambda: probe.probe_capability_surfacing(session))
    # Assert
    assert obs.status == "ERROR_RAISED"
    assert obs.error_class == "McpError"
    assert obs.error_code == -32601


def test_tasks_extension_status_reported_absent():
    # Arrange
    probe = load_probe()
    # Act
    obs = probe.probe_tasks_extension_status()
    # Assert
    assert obs.implemented is False
    assert obs.status == "ABSENT"
    assert "io.modelcontextprotocol/tasks not exposed in mcp 2.2.0" in obs.finding


def test_credential_redaction_token_absent_from_artifacts():
    # Arrange
    probe = load_probe()
    secret_token = "secret-token-xyz-98765"
    evidence = _passing_evidence(probe)
    # Act
    output = probe.format_probe_output(evidence)
    result = probe.verify_credential_redaction(output, evidence.__dict__, secret_token)
    # Assert (clean direction)
    assert result is True
    assert secret_token not in output
    assert secret_token not in json.dumps(evidence.__dict__, default=str)
    assert "Bearer [REDACTED]" in output
    # Act (negative direction: inject the token into a copy of the evidence)
    leaked = dict(evidence.__dict__)
    leaked["stdio_result"] = {"leaked_header": f"Bearer {secret_token}"}
    leaked_output = output + f"\nleaked={secret_token}\n"
    # Assert (negative direction: verifier must catch the leak)
    assert probe.verify_credential_redaction(leaked_output, leaked, secret_token) is False


def test_legacy_sse_confirmed_not_required():
    # Arrange
    probe = load_probe()
    evidence = _passing_evidence(probe)
    # Act
    output = probe.format_probe_output(evidence)
    # Assert
    assert "LEGACY_SSE_REQUIRED: FALSE" in output


def test_probe_transports_adr013_clean_boundary():
    # Arrange
    assert PROBE_PATH.exists(), f"probe absent (red phase): {PROBE_PATH}"
    # Act
    source = PROBE_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                imports.add(a.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imports.add(node.module)
    # Assert
    assert "fixture_server" not in source
    assert "probe_operations" not in source
    assert "probe_revision_guard" not in source
    assert "src.taketurn" not in source and "from src" not in source
    for mod in imports:
        top = mod.split(".")[0]
        assert top in (
            "argparse",
            "asyncio",
            "anyio",
            "ast",
            "dataclasses",
            "datetime",
            "json",
            "mcp",
            "pathlib",
            "socket",
            "sys",
            "time",
            "typing",
            "urllib",
        ), f"forbidden import: {mod}"


def test_probe_transports_verdict_output_contract():
    # Arrange
    probe = load_probe()
    evidence = _passing_evidence(probe)
    # Act
    output = probe.format_probe_output(evidence)
    # Assert
    assert re.search(r"^TRANSPORT_PARITY_STDIO: PASS$", output, re.M)
    assert re.search(r"^TRANSPORT_PARITY_STREAMABLE_HTTP: PASS$", output, re.M)
    assert re.search(r"^TRANSPORT_PARITY_VERDICT: PASS$", output, re.M)
    assert re.search(r"^CAPABILITY_SURFACING_UNADVERTISED: .*$", output, re.M)
    assert re.search(r"^TASKS_EXTENSION_STATUS: NOT_IMPLEMENTED$", output, re.M)
    assert re.search(r"^AUTH_HEADER_CONFIGURATION: SUPPORTED$", output, re.M)
    assert re.search(r"^CREDENTIAL_REDACTION_VERIFIED: PASS$", output, re.M)
    assert re.search(r"^LEGACY_SSE_REQUIRED: FALSE$", output, re.M)
    assert re.search(r"^TRANSPORTS_PROBE_VERDICT: PASS$", output, re.M)
    assert re.search(r"^ENVIRONMENT_CAVEATS: .*$", output, re.M)


def test_environment_caveats_recorded_with_verdicts():
    # Arrange
    probe = load_probe()
    evidence = _passing_evidence(probe)
    # Act
    output = probe.format_probe_output(evidence)
    # Assert
    assert (
        "ENVIRONMENT_CAVEATS: platform=Windows 11 AMD64, host=127.0.0.1, mode=subprocess" in output
    )


def test_evidence_trail_aggregation_and_serialization():
    # Arrange
    probe = load_probe()
    evidence = _passing_evidence(probe)
    # Act
    output = probe.format_probe_output(evidence)
    # Assert
    assert "EVIDENCE_TRAIL:" in output
    assert "sdk_version=" in output
    assert "stdio_result=" in output
    assert "http_result=" in output
    assert "parity_matched=" in output
    assert "unsupported_capability=" in output
    assert "tasks_status=" in output
    assert "auth_config=" in output


def test_no_undeclared_runtime_dependencies():
    # Arrange
    assert PROBE_PATH.exists(), f"probe absent (red phase): {PROBE_PATH}"
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    # Act
    source = PROBE_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    third_party = set()
    for node in ast.walk(tree):
        mods = []
        if isinstance(node, ast.Import):
            mods = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods = [node.module]
        for mod in mods:
            top = mod.split(".")[0]
            if top not in (
                "argparse",
                "asyncio",
                "anyio",
                "ast",
                "collections",
                "contextlib",
                "dataclasses",
                "datetime",
                "json",
                "pathlib",
                "socket",
                "sys",
                "time",
                "typing",
                "unittest",
                "urllib",
            ):
                third_party.add(top)
    # Assert
    assert third_party <= {"mcp", "uvicorn"}
    assert 'mcp = "2.2.0"' in pyproject or "mcp" in pyproject
