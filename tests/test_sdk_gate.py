"""Red-phase verification suite for the MCP SDK verification gate (Phase 5 Sprint 1 Task 1).

Covers VC-1.1, VC-1.2, ADR-402 verdict rules, pin disposition, Spike C
refresh formatting, and TD-407/408 regression checks. Headless.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from unittest import mock

import pytest

from probes.mcp.sdk_gate import (
    _probe_live_revision,
    apply_pin_disposition,
    run_sdk_gate,
    run_spike_c_refresh,
)
from probes.spikes._contract import HostConfiguration, SpikeVerdict, VerdictLabel


def _read_negotiated_results(verdict: SpikeVerdict) -> dict[str, str]:
    """Read the negotiated_results map from the gate evidence JSON."""
    import json

    assert len(verdict.evidence_refs) == 1
    payload = json.loads(Path(verdict.evidence_refs[0]).read_text(encoding="utf-8"))
    assert payload.get("provenance") == "live_sdk_client"
    return dict(payload["negotiated_results"])


def test_gate_live_fixture_2026_07_28_negotiation() -> None:
    # Arrange
    from probes.mcp.fixture_server import CURRENT_REVISION

    assert CURRENT_REVISION == "2026-07-28"
    # Act
    verdict = run_sdk_gate()
    live = _probe_live_revision("2026-07-28")
    # Assert
    negotiated = _read_negotiated_results(verdict)
    assert negotiated["2026-07-28"] == live
    assert live == "2026-07-28"
    assert verdict.verdict is VerdictLabel.CONFIRMED
    assert verdict.provenance == "representative_fixture"


def test_gate_capped_fixture_2025_11_25_refusal() -> None:
    # Arrange
    live_capped = _probe_live_revision("2025-11-25")
    # Act
    verdict = run_sdk_gate()
    # Assert
    negotiated = _read_negotiated_results(verdict)
    assert negotiated["2025-11-25"] == live_capped
    assert live_capped == "2025-11-25"
    # The capped fixture must never negotiate 2026-07-28: no ACCEPT_PIN may
    # ever rest on the capped mode. The gate verdict itself answers the
    # 2026-07-28 question, so it stays CONFIRMED while the capped evidence
    # records the older revision.
    assert negotiated["2025-11-25"] != "2026-07-28"
    assert verdict.verdict is VerdictLabel.CONFIRMED


def test_environment_limited_verdict_requires_rerun_instructions() -> None:
    # Arrange
    diagnostic = "Missing loopback network"
    rerun: str | None = ""
    # Act & Assert
    with pytest.raises(
        ValueError, match="ENVIRONMENT_LIMITED verdict requires non-empty rerun_instructions"
    ):
        SpikeVerdict(
            spike_id="C",
            question_id="G1-sdk-serves-2026-07-28",
            question="Does installed mcp SDK serve protocol revision 2026-07-28 on loopback fixture?",
            verdict=VerdictLabel.ENVIRONMENT_LIMITED,
            evidence_refs=("probes/spikes/reports/mcp_sdk_gate.json",),
            host_config=HostConfiguration(),
            diagnostic_verbatim=diagnostic,
            rerun_instructions=rerun,
            provenance="representative_fixture",
            contract_change="none",
            absorbing_phase="Phase 5",
        )


def test_blocked_verdict_requires_diagnostic_verbatim() -> None:
    # Arrange
    diagnostic: str | None = None
    # Act & Assert
    with pytest.raises(ValueError, match="BLOCKED verdict requires non-empty diagnostic_verbatim"):
        SpikeVerdict(
            spike_id="C",
            question_id="G1-sdk-serves-2026-07-28",
            question="Does installed mcp SDK serve protocol revision 2026-07-28 on loopback fixture?",
            verdict=VerdictLabel.BLOCKED,
            evidence_refs=("probes/spikes/reports/mcp_sdk_gate.json",),
            host_config=HostConfiguration(),
            diagnostic_verbatim=diagnostic,
            provenance="representative_fixture",
            contract_change="none",
            absorbing_phase="Phase 5",
        )


def test_pin_disposition_accept_leaves_pin_unchanged() -> None:
    # Arrange
    original = Path("pyproject.toml").read_bytes()
    original_hash = hashlib.sha256(original).hexdigest()
    gate_verdict = SpikeVerdict(
        spike_id="C",
        question_id="G1-sdk-serves-2026-07-28",
        question="Does installed mcp SDK serve protocol revision 2026-07-28 on loopback fixture?",
        verdict=VerdictLabel.CONFIRMED,
        evidence_refs=("probes/spikes/reports/mcp_sdk_gate.json",),
        host_config=HostConfiguration(),
        provenance="representative_fixture",
        contract_change="no change required",
        absorbing_phase="Phase 5 Sprint 1",
    )
    # Act
    result = apply_pin_disposition(gate_verdict)
    # Assert
    assert result == "ACCEPT_PIN"
    assert hashlib.sha256(Path("pyproject.toml").read_bytes()).hexdigest() == original_hash


def test_pin_disposition_bump_requires_version() -> None:
    # Arrange
    gate_verdict = SpikeVerdict(
        spike_id="C",
        question_id="G1-sdk-serves-2026-07-28",
        question="Does installed mcp SDK serve protocol revision 2026-07-28 on loopback fixture?",
        verdict=VerdictLabel.NEGATIVE_RESULT,
        evidence_refs=("probes/spikes/reports/mcp_sdk_gate.json",),
        host_config=HostConfiguration(),
        provenance="representative_fixture",
        contract_change="exact pin bump required",
        absorbing_phase="Phase 5 Sprint 1",
    )
    # Act & Assert
    with pytest.raises(ValueError, match="lowest_verified_release must be provided"):
        apply_pin_disposition(gate_verdict, lowest_verified_release=None)


def test_spike_c_refresh_and_findings_format(tmp_path: Path) -> None:
    # Arrange
    register = tmp_path / "findings.md"
    register.write_text("# Findings\n", encoding="utf-8")
    host = HostConfiguration()
    qids = (
        "C1-tool-discovery",
        "C2-tool-call",
        "C3-resource-list",
        "C4-resource-read",
        "C5-unadvertised-capability",
    )
    stub_verdicts = [
        SpikeVerdict(
            spike_id="C",
            question_id=qid,
            question=f"Question {qid}?",
            verdict=VerdictLabel.CONFIRMED,
            evidence_refs=(f"probes/spikes/reports/spike_c/{qid}.json",),
            host_config=host,
            provenance="representative_fixture",
            contract_change="no change required",
            absorbing_phase="Phase 5 Sprint 1",
        )
        for qid in qids
    ]
    with mock.patch("probes.spikes.spike_c_mcp.run_spike_c", return_value=stub_verdicts):
        # Act
        run_spike_c_refresh(findings_register_path=register)
    # Assert
    content = register.read_text(encoding="utf-8")
    assert "### Phase 5 Sprint 1 Refreshed Spike C Findings (2026-07-28)" in content
    for qid in qids:
        assert f"F-{qid}" in content


def test_single_verdict_line_and_headless_fallback(capsys: pytest.CaptureFixture[str]) -> None:
    # Arrange
    with mock.patch("socket.create_connection", side_effect=ConnectionRefusedError("refused")):
        # Act
        verdict = run_sdk_gate()
        from probes.spikes._contract import format_verdict_line

        print(format_verdict_line(verdict), flush=True)
        out = capsys.readouterr().out
    # Assert
    assert verdict.verdict == VerdictLabel.ENVIRONMENT_LIMITED
    lines = [line for line in out.splitlines() if line.startswith("VERDICT")]
    assert len(lines) == 1
    assert re.match(
        r"^VERDICT spike=C question=G1-sdk-serves-2026-07-28 result=ENVIRONMENT_LIMITED$", lines[0]
    )
    assert verdict.rerun_instructions is not None and "loopback" in verdict.rerun_instructions
