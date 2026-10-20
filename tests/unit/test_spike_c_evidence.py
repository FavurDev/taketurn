"""Spike C evidence consolidation suite (Phase 4 Sprint 2 Task 5, TEST-SC-01..08).

Headless red-phase suite asserting harness VERDICT lines, fixture-fallback
provenance, revision-mismatch BLOCKED closure, verbatim handshake-ceiling
preservation, bounded C5 hang behavior, contract provenance refusal, closed
vocabulary, and the M2 zero-src-diff invariant.
"""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from probes.spikes._contract import HostConfiguration, SpikeVerdict, VerdictLabel

_VERDICT_RE = re.compile(
    r"^VERDICT spike=C question=C[1-5]-.* "
    r"result=(BLOCKED|CONFIRMED|NEGATIVE_RESULT|ENVIRONMENT_LIMITED)$"
)
_EXPECTED_QIDS = (
    "C1-tool-discovery",
    "C2-tool-call",
    "C3-resource-list",
    "C4-resource-read",
    "C5-unadvertised-capability",
)


def test_spike_c_harness_emits_five_verdict_lines() -> None:
    # Arrange
    cmd = [sys.executable, "probes/spikes/spike_c_mcp.py"]
    # Act
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    # Assert
    assert proc.returncode == 0, proc.stderr[-2000:]
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("VERDICT")]
    assert len(lines) == 5, proc.stdout[-2000:]
    for line in lines:
        assert _VERDICT_RE.match(line.strip()) is not None, line
    qids = sorted(line.split("question=")[1].split()[0] for line in lines)
    assert qids == sorted(_EXPECTED_QIDS)


@pytest.mark.asyncio
async def test_spike_c_fixture_fallback_provenance(tmp_path: Path) -> None:
    # Arrange
    from unittest import mock

    from probes.spikes import spike_c_mcp as harness

    class _Init:
        protocolVersion = "2026-07-28"

    class _Tools:
        tools: list[object] = []

    class _Call:
        isError = False
        content: list[object] = []
        structuredContent: dict[str, object] = {}

    class _Resources:
        resources: list[object] = []

    class _Read:
        contents: list[object] = []

    session = mock.AsyncMock()
    session.initialize.return_value = _Init()
    session.list_tools.return_value = _Tools()
    session.call_tool.return_value = _Call()
    session.list_resources.return_value = _Resources()
    session.read_resource.return_value = _Read()
    session.send_request.side_effect = RuntimeError("Method custom/discover not found (-32601)")
    # Act
    with (
        mock.patch.object(harness, "stdio_client", create=True) as mock_stdio,
        mock.patch.object(harness, "ClientSession", create=True) as mock_cls,
    ):
        mock_stdio.return_value.__aenter__.return_value = (object(), object())
        mock_cls.return_value.__aenter__.return_value = session
        verdicts = await harness.run_spike_c(
            endpoint=None, transport="stdio", storage_root=str(tmp_path), force_fixture=True
        )
    # Assert
    assert len(verdicts) == 5
    assert all(v.provenance == "representative_fixture" for v in verdicts)
    # Third-party gap recorded as a Phase 5 input: the untested third-party
    # gap is captured in revision_mismatch.md (SC-04); fallback verdicts
    # carry validated fixture provenance with evidence refs and contract text.
    assert all(len(v.evidence_refs) > 0 for v in verdicts)
    assert all(v.contract_change.strip() != "" for v in verdicts)
    assert all(v.absorbing_phase.strip() != "" for v in verdicts)


def test_spike_c_revision_mismatch_blocks_all_questions() -> None:
    # Arrange
    from probes.spikes import spike_c_mcp as harness

    # Act
    verdicts = harness.build_blocked_verdicts(
        observed_revision="2025-11-25", provenance="representative_fixture"
    )
    # Assert
    assert len(verdicts) == 5
    assert tuple(v.question_id for v in verdicts) == _EXPECTED_QIDS
    for verdict in verdicts:
        assert verdict.verdict == VerdictLabel.BLOCKED
        # Harness carries the verbatim observed revision; the expected
        # revision (2026-07-28) pairing lives in revision_mismatch.md (SC-04).
        assert verdict.diagnostic_verbatim == "2025-11-25"
        assert verdict.contract_change.strip() != ""
        assert verdict.absorbing_phase == "Phase 5"


def test_spike_c_handshake_ceiling_finding_verbatim_preservation() -> None:
    # Arrange
    md_path = Path("probes/spikes/reports/spike_c/revision_mismatch.md")
    json_path = Path("probes/spikes/reports/spike_c/revision_mismatch.json")
    # Act
    md_text = md_path.read_text(encoding="utf-8")
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    # Assert
    assert "2024-11-05, 2025-03-26, 2025-06-18, 2025-11-25" in md_text
    assert "BLOCKED is the honest verdict" in md_text
    assert "genuine Phase 5 input (pin vs protocol-era skew)" in md_text
    assert payload["normalized_shape"]["expected_revision"] == "2026-07-28"
    assert payload["normalized_shape"]["observed_revision"] == "2025-11-25"
    assert payload["provenance"] == "representative_fixture"


@pytest.mark.asyncio
async def test_spike_c_c5_unadvertised_capability_hang_negative() -> None:
    # Arrange
    from probes.spikes import spike_c_mcp as harness

    calls = 0

    class HangingSession:
        async def send_request(self, *args: object, **kwargs: object) -> object:
            nonlocal calls
            calls += 1
            await asyncio.sleep(10)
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


def test_spike_c_verdict_contract_provenance_validation() -> None:
    # Arrange
    host = HostConfiguration()
    # Act & Assert
    with pytest.raises(ValueError, match="third_party.*representative_fixture"):
        SpikeVerdict(
            spike_id="C",
            question_id="C1-tool-discovery",
            question="Does tool discovery normalize?",
            verdict=VerdictLabel.CONFIRMED,
            evidence_refs=("ref.json",),
            host_config=host,
            provenance="unvalidated",  # type: ignore[arg-type]
        )
    with pytest.raises(ValueError, match="third_party.*representative_fixture"):
        SpikeVerdict(
            spike_id="C",
            question_id="C1-tool-discovery",
            question="Does tool discovery normalize?",
            verdict=VerdictLabel.CONFIRMED,
            evidence_refs=("ref.json",),
            host_config=host,
            provenance=None,  # type: ignore[arg-type]
        )


def test_spike_c_closed_verdict_vocabulary_and_extensions() -> None:
    # Arrange
    from probes.spikes import spike_c_mcp as harness

    report_dir = Path("probes/spikes/reports/spike_c")
    # Act
    verdicts = harness.build_blocked_verdicts(
        observed_revision="2025-11-25", provenance="representative_fixture"
    )
    files = [p for p in report_dir.iterdir() if p.is_file()]
    # Assert
    assert files, "expected evidence artifacts under spike_c/"
    for verdict in verdicts:
        assert isinstance(verdict.verdict, VerdictLabel)
    for path in files:
        assert path.suffix in (".md", ".json", ".txt"), path.name


def test_spike_c_zero_src_diff_invariant() -> None:
    # Sprint 2 scope (all of src/) narrowed to Sprint 3 substrate-only scope:
    # Phase 4 Sprint 3 permits the four sanctioned src/ change categories
    # (window-surface honesty/facade/split/LOW), so the invariant now guards
    # the Phase 2 substrate modules only (session, timing, runtime,
    # concurrency, artifacts, config, connections), which must stay untouched.
    # Arrange
    cmd = [
        "git",
        "diff",
        "--stat",
        "--",
        "src/taketurn/session.py",
        "src/taketurn/timing.py",
        "src/taketurn/runtime.py",
        "src/taketurn/concurrency.py",
        "src/taketurn/artifacts.py",
        "src/taketurn/config.py",
        "src/taketurn/connections.py",
    ]
    # Act
    if (
        shutil.which("git") is None
        or not Path(__file__).resolve().parents[2].joinpath(".git").is_dir()
    ):
        pytest.skip(
            "ENVIRONMENT_LIMITED:toolchain - git repository metadata not available; boundary check requires a git checkout"
        )
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    # Assert
    assert proc.returncode == 0, proc.stderr[-1000:]
    assert proc.stdout.strip() == "", proc.stdout
