"""Headless unit tests for the Spike C MCP harness (Phase 4 Sprint 2 Task 4).

Green-phase suite guarding the harness module
``probes/spikes/spike_c_mcp.py``: revision-gate honesty, validated
provenance, bounded C5 behavior, credential redaction, and transcript
layout. Headless with mocked session doubles; no live network.
"""

from __future__ import annotations

import ast
import asyncio
import json
import re
from pathlib import Path

import pytest

from probes.spikes._contract import EvidenceBundle, HostConfiguration, SpikeVerdict, VerdictLabel
from taketurn.artifacts import StorageManager
from taketurn.connections import ConnectionRegistry


def test_harness_module_not_pytest_collected() -> None:
    # Arrange
    harness_path = Path("probes/spikes/spike_c_mcp.py")
    # Act
    import probes.spikes.spike_c_mcp as harness  # noqa: F401

    collected = harness.__file__
    # Assert
    assert harness_path.name.startswith("spike_")
    assert not harness_path.name.startswith("test_")
    assert collected is not None


def test_harness_registers_connection_through_shipped_registry(tmp_path: Path) -> None:
    # Arrange
    from probes.spikes import spike_c_mcp as harness

    # Act
    connection_id = harness.register_mcp_connection(
        storage_root=str(tmp_path),
        name="spike_c_server",
        endpoint="http://127.0.0.1:8000/mcp",
        transport="streamable_http",
    )
    # Assert
    assert re.fullmatch(r"^con_[0-9a-f]{32}$", connection_id) is not None
    assert (tmp_path / "connections" / f"{connection_id}.json").exists()
    registry = ConnectionRegistry(storage_manager=StorageManager(tmp_path))
    stored = registry.get(connection_id)
    assert stored.name == "spike_c_server"


def test_revision_mismatch_closes_all_five_blocked_verbatim() -> None:
    # Arrange
    from probes.spikes import spike_c_mcp as harness
    from probes.spikes._contract import format_verdict_line

    # Act
    verdicts = harness.build_blocked_verdicts(
        observed_revision="2024-11-05", provenance="representative_fixture"
    )
    # Assert
    assert len(verdicts) == 5
    assert tuple(v.question_id for v in verdicts) == (
        "C1-tool-discovery",
        "C2-tool-call",
        "C3-resource-list",
        "C4-resource-read",
        "C5-unadvertised-capability",
    )
    for verdict in verdicts:
        assert verdict.verdict == VerdictLabel.BLOCKED
        assert verdict.diagnostic_verbatim == "2024-11-05"
        assert verdict.provenance == "representative_fixture"
        assert verdict.absorbing_phase == "Phase 5"
        assert verdict.contract_change.strip() != ""
        assert re.match(
            r"^VERDICT spike=C question=C[1-5]-.* result=BLOCKED$", format_verdict_line(verdict)
        )


def test_provenance_validation_refuses_missing_or_unlabelled() -> None:
    # Arrange
    from probes.spikes import spike_c_mcp as harness  # noqa: F401

    host = HostConfiguration()
    # Act & Assert
    with pytest.raises(ValueError, match="Spike C requires provenance"):
        SpikeVerdict(
            spike_id="C",
            question_id="C1-tool-discovery",
            question="Does tool discovery normalize?",
            verdict=VerdictLabel.CONFIRMED,
            evidence_refs=("ref.json",),
            host_config=host,
            provenance=None,  # type: ignore[arg-type]
        )
    with pytest.raises(ValueError, match="Spike C requires provenance"):
        SpikeVerdict(
            spike_id="C",
            question_id="C1-tool-discovery",
            question="Does tool discovery normalize?",
            verdict=VerdictLabel.CONFIRMED,
            evidence_refs=("ref.json",),
            host_config=host,
            provenance="untrusted_random",  # type: ignore[arg-type]
        )
    assert (
        SpikeVerdict(
            spike_id="C",
            question_id="C1-tool-discovery",
            question="Does tool discovery normalize?",
            verdict=VerdictLabel.CONFIRMED,
            evidence_refs=("ref.json",),
            host_config=host,
            provenance="third_party",
        ).provenance
        == "third_party"
    )
    assert (
        SpikeVerdict(
            spike_id="C",
            question_id="C1-tool-discovery",
            question="Does tool discovery normalize?",
            verdict=VerdictLabel.CONFIRMED,
            evidence_refs=("ref.json",),
            host_config=host,
            provenance="representative_fixture",
        ).provenance
        == "representative_fixture"
    )


@pytest.mark.asyncio
async def test_c5_hang_records_negative_result_not_retried() -> None:
    # Arrange
    from probes.spikes import spike_c_mcp as harness

    calls = 0

    class HangingSession:
        async def send_request(self, *args: object, **kwargs: object) -> object:
            nonlocal calls
            calls += 1
            await asyncio.sleep(100)
            return None

    # Act
    verdict, transcript = await harness.probe_c5_unadvertised_capability(
        session=HangingSession(),
        provenance="representative_fixture",
        host_config=HostConfiguration(),
        timeout_seconds=0.05,
    )
    # Assert
    assert verdict.verdict == VerdictLabel.NEGATIVE_RESULT
    assert verdict.measured is not None and verdict.measured["wait_ms"] >= 40.0
    assert calls == 1
    assert transcript.get("outcome") == "HANG_TIMEOUT"


@pytest.mark.asyncio
async def test_c5_explicit_refusal_records_confirmed() -> None:
    # Arrange
    from probes.spikes import spike_c_mcp as harness

    err_text = "Method custom/discover not found (-32601)"

    class RefusingSession:
        async def send_request(self, *args: object, **kwargs: object) -> object:
            raise RuntimeError(err_text)

    # Act
    verdict, transcript = await harness.probe_c5_unadvertised_capability(
        session=RefusingSession(),
        provenance="representative_fixture",
        host_config=HostConfiguration(),
        timeout_seconds=1.0,
    )
    # Assert
    assert verdict.verdict == VerdictLabel.CONFIRMED
    assert err_text in str(transcript)


def test_credential_tokens_masked_in_transcripts(tmp_path: Path) -> None:
    # Arrange
    from probes.spikes import spike_c_mcp as harness

    raw_json = '{"token": "tok_1234567890abcdef", "auth": "Bearer secret_api_key_xyz_123"}'
    # Act
    sanitized = harness.redact_credentials(raw_json)
    bundle = EvidenceBundle(
        spike_id="C",
        question_id="redaction",
        artifacts={"spike_c/redaction.json": sanitized},
        root="probes/spikes/reports",
    )
    written = bundle.write(base_dir=str(tmp_path))
    # Assert
    assert "tok_1234567890abcdef" not in sanitized
    assert "Bearer secret_api_key_xyz_123" not in sanitized
    assert harness.REDACTION_MASK in sanitized
    content = (tmp_path / "probes/spikes/reports/spike_c/redaction.json").read_text(
        encoding="utf-8"
    )
    assert "tok_1234567890abcdef" not in content
    assert written == ["probes/spikes/reports/spike_c/redaction.json"]


def test_transcripts_written_under_reports_with_raw_beside_normalized(tmp_path: Path) -> None:
    # Arrange
    from probes.spikes import spike_c_mcp as harness

    import json

    transcripts = {
        f"c{i}": {"raw_response": {"n": i}, "normalized_shape": {"n": i}} for i in range(1, 6)
    }
    # Act
    written = harness.write_spike_c_transcripts(transcripts, repo_root=str(tmp_path))
    # Assert
    assert len(written) == 5
    for rel in written:
        assert rel.startswith("probes/spikes/reports/spike_c/")
        assert rel.endswith(".json")
        payload = json.loads((tmp_path / rel).read_text(encoding="utf-8"))
        assert "raw_response" in payload
        assert "normalized_shape" in payload


@pytest.mark.asyncio
async def test_run_spike_c_live_execution_mocked_stdio(tmp_path: Path, capsys: object) -> None:
    # Arrange
    from unittest import mock

    from probes.spikes import spike_c_mcp as harness
    from probes.spikes._contract import VerdictLabel

    class _InitResult:
        protocolVersion = "2026-07-28"

    class _ToolsResult:
        tools: list[object] = []

    class _CallResult:
        isError = False
        content: list[object] = []
        structuredContent: dict[str, object] = {}

    class _ResourcesResult:
        resources: list[object] = []

    class _ReadResult:
        contents: list[object] = []

    session = mock.AsyncMock()
    session.initialize.return_value = _InitResult()
    session.list_tools.return_value = _ToolsResult()
    session.call_tool.return_value = _CallResult()
    session.list_resources.return_value = _ResourcesResult()
    session.read_resource.return_value = _ReadResult()
    session.send_request.side_effect = RuntimeError("Method custom/discover not found (-32601)")
    with (
        mock.patch.object(harness, "stdio_client", create=True) as mock_stdio,
        mock.patch.object(harness, "ClientSession", create=True) as mock_session_cls,
    ):
        mock_stdio.return_value.__aenter__.return_value = (object(), object())
        mock_session_cls.return_value.__aenter__.return_value = session
        # Act
        verdicts = await harness.run_spike_c(
            endpoint=None, transport="stdio", storage_root=str(tmp_path), force_fixture=True
        )
        out = str(capsys.readouterr().out)  # type: ignore[attr-defined]
    # Assert
    assert len(verdicts) == 5
    assert all(v.verdict == VerdictLabel.CONFIRMED for v in verdicts)
    assert all(v.provenance == "representative_fixture" for v in verdicts)
    assert (tmp_path / "probes" / "spikes" / "reports" / "spike_c").exists()
    assert out.count("VERDICT") >= 5


@pytest.mark.asyncio
async def test_run_spike_c_live_revision_mismatch_blocked(tmp_path: Path) -> None:
    # Arrange
    from unittest import mock

    from probes.spikes import spike_c_mcp as harness
    from probes.spikes._contract import VerdictLabel

    class _InitMismatch:
        protocolVersion = "2024-11-05"

    session = mock.AsyncMock()
    session.initialize.return_value = _InitMismatch()
    with (
        mock.patch.object(harness, "stdio_client", create=True) as mock_stdio,
        mock.patch.object(harness, "ClientSession", create=True) as mock_session_cls,
        mock.patch.object(harness, "probe_c1_tool_discovery") as spy_c1,
    ):
        mock_stdio.return_value.__aenter__.return_value = (object(), object())
        mock_session_cls.return_value.__aenter__.return_value = session
        # Act
        verdicts = await harness.run_spike_c(
            endpoint=None, transport="stdio", storage_root=str(tmp_path), force_fixture=True
        )
    # Assert
    assert len(verdicts) == 5
    assert all(v.verdict == VerdictLabel.BLOCKED for v in verdicts)
    assert all(v.diagnostic_verbatim == "2024-11-05" for v in verdicts)
    spy_c1.assert_not_called()


@pytest.mark.asyncio
async def test_run_spike_c_spawn_failure_environment_limited(tmp_path: Path) -> None:
    # Arrange
    from unittest import mock

    from probes.spikes import spike_c_mcp as harness
    from probes.spikes._contract import VerdictLabel

    def _raise(*args: object, **kwargs: object) -> object:
        raise OSError("Failed to spawn subprocess: python not found")

    with mock.patch.object(harness, "stdio_client", create=True) as mock_stdio:
        mock_stdio.side_effect = _raise
        # Act
        verdicts = await harness.run_spike_c(
            endpoint=None, transport="stdio", storage_root=str(tmp_path), force_fixture=True
        )
    # Assert
    assert len(verdicts) == 5
    assert all(v.verdict == VerdictLabel.ENVIRONMENT_LIMITED for v in verdicts)
    for verdict in verdicts:
        assert verdict.diagnostic_verbatim is not None
        assert "Failed to spawn subprocess" in verdict.diagnostic_verbatim
        assert verdict.rerun_instructions is not None and verdict.rerun_instructions.strip() != ""


@pytest.mark.asyncio
async def test_run_spike_c_third_party_unreachable_fallback(tmp_path: Path) -> None:
    # Arrange
    from unittest import mock

    from probes.spikes import spike_c_mcp as harness

    class _InitFallback:
        protocolVersion = "2026-07-28"

    class _ToolsFallback:
        tools: list[object] = []

    class _CallFallback:
        isError = False
        content: list[object] = []
        structuredContent: dict[str, object] = {}

    class _ResourcesFallback:
        resources: list[object] = []

    class _ReadFallback:
        contents: list[object] = []

    session = mock.AsyncMock()
    session.initialize.return_value = _InitFallback()
    session.list_tools.return_value = _ToolsFallback()
    session.call_tool.return_value = _CallFallback()
    session.list_resources.return_value = _ResourcesFallback()
    session.read_resource.return_value = _ReadFallback()
    session.send_request.side_effect = RuntimeError("Method custom/discover not found (-32601)")
    with (
        mock.patch.object(harness, "stdio_client", create=True) as mock_stdio,
        mock.patch.object(harness, "ClientSession", create=True) as mock_session_cls,
    ):
        mock_stdio.return_value.__aenter__.return_value = (object(), object())
        mock_session_cls.return_value.__aenter__.return_value = session
        # Act
        verdicts = await harness.run_spike_c(
            endpoint="http://192.0.2.1:8000/mcp",
            transport="stdio",
            storage_root=str(tmp_path),
            force_fixture=False,
        )
    # Assert
    assert len(verdicts) == 5
    assert all(v.provenance == "representative_fixture" for v in verdicts)


@pytest.mark.asyncio
async def test_run_spike_c_mismatch_writes_revision_evidence(tmp_path: Path) -> None:
    # Arrange
    from unittest import mock

    from probes.spikes import spike_c_mcp as harness
    from probes.spikes._contract import VerdictLabel

    class _InitMismatch:
        protocolVersion = "2025-11-25"

    session = mock.AsyncMock()
    session.initialize.return_value = _InitMismatch()
    with (
        mock.patch.object(harness, "stdio_client", create=True) as mock_stdio,
        mock.patch.object(harness, "ClientSession", create=True) as mock_session_cls,
    ):
        mock_stdio.return_value.__aenter__.return_value = (object(), object())
        mock_session_cls.return_value.__aenter__.return_value = session
        # Act
        verdicts = await harness.run_spike_c(
            endpoint=None, transport="stdio", storage_root=str(tmp_path), force_fixture=True
        )
    # Assert
    assert len(verdicts) == 5
    assert all(v.verdict == VerdictLabel.BLOCKED for v in verdicts)
    md_path = tmp_path / "probes" / "spikes" / "reports" / "spike_c" / "revision_mismatch.md"
    json_path = tmp_path / "probes" / "spikes" / "reports" / "spike_c" / "revision_mismatch.json"
    assert md_path.exists()
    assert json_path.exists()
    assert "observed_revision: 2025-11-25" in md_path.read_text(encoding="utf-8")
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["operation"] == "revision-gate"
    assert payload["normalized_shape"]["observed_revision"] == "2025-11-25"


def test_harness_has_no_private_taketurn_imports() -> None:
    # Arrange
    harness_path = Path("probes/spikes/spike_c_mcp.py")
    source = harness_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(harness_path))
    # Act
    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("taketurn._") or alias.name.startswith(
                    "taketurn.window.adapters."
                ):
                    violations.append(
                        f"{harness_path}:{node.lineno}: private import '{alias.name}'"
                    )
        elif isinstance(node, ast.ImportFrom):
            if node.module is not None and (
                node.module.startswith("taketurn._")
                or node.module.startswith("taketurn.window.adapters.")
            ):
                violations.append(
                    f"{harness_path}:{node.lineno}: private import from '{node.module}'"
                )
    # Assert
    assert violations == [], "Private taketurn imports found:\n" + "\n".join(violations)
