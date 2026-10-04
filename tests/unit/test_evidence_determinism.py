"""TDD RED-phase suite for TD-516 deterministic evidence timestamps.

Covers TEST 1..8 from the Task 8 pseudocode blueprint. Headless,
deterministic, stdlib plus pytest only; no network, no subprocesses,
no nested pytest. Filesystem writes use tmp_path; the real
probes/spikes/reports/ tree is never written except TEST 3 which
snapshots and restores mcp_sdk_gate.json bytes.
"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest

if TYPE_CHECKING:
    from taketurn.sequence.package import RunPackage

from probes.spikes._contract import (
    HostConfiguration,
    SpikeVerdict,
    VerdictLabel,
    _utc_now_iso,
    get_evidence_timestamp,
)

FIXED_TS = "2026-01-01T00:00:00+00:00"
_PART_FILES = (
    "manifest.json",
    "operations.json",
    "steps.json",
    "timeline.json",
    "instrumentation.json",
    "diagnostics.json",
)
_LIVE_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|\+00:00)$")


def _deterministic_package() -> RunPackage:
    # Arrange helper: deterministic RunPackage with ops, steps, bindings.
    from taketurn.models import SessionId
    from taketurn.sequence.model import (
        EvidencePolicy,
        Interaction,
        Operation,
        RecordingPolicy,
        SequenceLimits,
    )
    from taketurn.sequence.package import BindingSnapshot, PackageBuilder, SubjectFingerprint
    from taketurn.sequence.results import SequenceResult, StepResult, VideoOutcome
    from taketurn.timing import OperationTiming

    op = Operation(
        operation_id="op_0001",
        position=1,
        family="instrument",
        verb="call",
        args={"provider": "mcp:fs", "tool": "calc"},
        timing=OperationTiming(),
    )
    interaction = Interaction(
        interaction_id="int_0123456789ab",
        session_id=SessionId("ses_test123"),
        operations=(op,),
        limits=SequenceLimits(),
        evidence=EvidencePolicy(retention="always"),
        recording=RecordingPolicy(),
    )
    result = SequenceResult(
        interaction_id="int_0123456789ab",
        run_id="run_0123456789ab",
        session_id=SessionId("ses_test123"),
        status="completed",
        steps=(
            StepResult(
                operation_id="op_0001", index=0, family="instrument", verb="call", status="ok"
            ),
        ),
        video=VideoOutcome(status="not_requested"),
    )
    binding = BindingSnapshot(
        label="mcp:fs",
        provider_type="mcp",
        provider_name="fs",
        tools=(SubjectFingerprint(kind="tool", name="calc", fingerprint="sha256:aaaa"),),
        resources=(),
    )
    return PackageBuilder.build(
        interaction, result, FIXED_TS, ended_utc="2026-01-01T00:00:05+00:00", bindings=(binding,)
    )


def test_run_package_writer_consecutive_persists_byte_identical(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange
    import json as _json

    from taketurn.artifacts import StorageManager
    from taketurn.sequence.evidence import RunPackageWriter
    from taketurn.sequence.model import EvidencePolicy

    monkeypatch.setenv("TAKETURN_EVIDENCE_TIMESTAMP", FIXED_TS)
    storage_a = StorageManager(tmp_path / "storage_a")
    storage_b = StorageManager(tmp_path / "storage_b")
    writer_a = RunPackageWriter(storage_a)
    writer_b = RunPackageWriter(storage_b)
    pkg = _deterministic_package()
    policy = EvidencePolicy(retention="always")
    # Act
    rel_a = writer_a.write(pkg, policy)
    rel_b = writer_b.write(pkg, policy)
    assert rel_a is not None and rel_b is not None
    # Assert
    for part_file in _PART_FILES:
        bytes_a = (tmp_path / "storage_a" / str(rel_a) / part_file).read_bytes()
        bytes_b = (tmp_path / "storage_b" / str(rel_b) / part_file).read_bytes()
        assert bytes_a == bytes_b, f"{part_file} must be byte-identical across persists"
        assert len(bytes_a) > 0
        _json.loads(bytes_a.decode("utf-8"))


def test_run_package_timestamp_determinism_under_seam(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange
    import json as _json

    from taketurn.artifacts import StorageManager
    from taketurn.sequence.evidence import RunPackageWriter
    from taketurn.sequence.model import EvidencePolicy

    monkeypatch.setenv("TAKETURN_EVIDENCE_TIMESTAMP", FIXED_TS)
    from taketurn.models import SessionId
    from taketurn.sequence.model import (
        EvidencePolicy as _EP,
        Interaction as _IN,
        Operation as _OP,
        RecordingPolicy as _RP,
        SequenceLimits as _SL,
    )
    from taketurn.sequence.package import (
        BindingSnapshot as _BS,
        PackageBuilder as _PB,
        SubjectFingerprint as _SF,
    )
    from taketurn.sequence.results import (
        SequenceResult as _SR,
        StepResult as _STR,
        VideoOutcome as _VO,
    )
    from taketurn.timing import OperationTiming as _OT

    storage_a = StorageManager(tmp_path / "storage_a")
    storage_b = StorageManager(tmp_path / "storage_b")
    writer_a = RunPackageWriter(storage_a)
    writer_b = RunPackageWriter(storage_b)
    _op = _OP(
        operation_id="op_0001",
        position=1,
        family="instrument",
        verb="call",
        args={"provider": "mcp:fs", "tool": "calc"},
        timing=_OT(),
    )
    _interaction = _IN(
        interaction_id="int_0123456789ab",
        session_id=SessionId("ses_test123"),
        operations=(_op,),
        limits=_SL(),
        evidence=_EP(retention="always"),
        recording=_RP(),
    )
    _result = _SR(
        interaction_id="int_0123456789ab",
        run_id="run_0123456789ab",
        session_id=SessionId("ses_test123"),
        status="completed",
        steps=(
            _STR(operation_id="op_0001", index=0, family="instrument", verb="call", status="ok"),
        ),
        video=_VO(status="not_requested"),
    )
    _binding = _BS(
        label="mcp:fs",
        provider_type="mcp",
        provider_name="fs",
        tools=(_SF(kind="tool", name="calc", fingerprint="sha256:aaaa"),),
        resources=(),
    )
    pkg = _PB.build(_interaction, _result, FIXED_TS, ended_utc=FIXED_TS, bindings=(_binding,))
    policy = EvidencePolicy(retention="always")
    # Act
    rel_a = writer_a.write(pkg, policy)
    rel_b = writer_b.write(pkg, policy)
    # Assert
    assert rel_a is not None and rel_b is not None
    manifest_a = _json.loads((tmp_path / "storage_a" / str(rel_a) / "manifest.json").read_text())
    manifest_b = _json.loads((tmp_path / "storage_b" / str(rel_b) / "manifest.json").read_text())
    assert manifest_a["started_utc"] == FIXED_TS
    assert manifest_b["started_utc"] == FIXED_TS
    assert manifest_a["ended_utc"] == FIXED_TS
    assert manifest_b["ended_utc"] == FIXED_TS
    assert manifest_a["started_utc"] == manifest_b["started_utc"]
    assert manifest_a["ended_utc"] == manifest_b["ended_utc"]
    for part_file in _PART_FILES:
        bytes_a = (tmp_path / "storage_a" / str(rel_a) / part_file).read_bytes()
        bytes_b = (tmp_path / "storage_b" / str(rel_b) / part_file).read_bytes()
        assert bytes_a == bytes_b, f"{part_file} must be byte-identical across persists"


def test_live_clock_timestamp_seam_format_invariance(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    import datetime as _datetime

    monkeypatch.delenv("TAKETURN_EVIDENCE_TIMESTAMP", raising=False)
    # Act
    ts1 = get_evidence_timestamp()
    ts2 = _utc_now_iso()
    # Assert
    assert _LIVE_TS_RE.match(ts1) is not None, f"Not UTC ISO: {ts1}"
    assert _LIVE_TS_RE.match(ts2) is not None, f"Not UTC ISO: {ts2}"
    parsed1 = _datetime.datetime.fromisoformat(ts1.replace("Z", "+00:00"))
    parsed2 = _datetime.datetime.fromisoformat(ts2.replace("Z", "+00:00"))
    assert parsed1.tzinfo is not None
    assert parsed2.tzinfo is not None


def test_contract_utc_now_iso_respects_env_seam(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.setenv("TAKETURN_EVIDENCE_TIMESTAMP", FIXED_TS)
    # Act
    result = _utc_now_iso()
    # Assert
    assert result == FIXED_TS, f"Expected {FIXED_TS}, got {result}"


def test_contract_utc_now_iso_defaults_to_live_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.delenv("TAKETURN_EVIDENCE_TIMESTAMP", raising=False)
    # Act
    result = _utc_now_iso()
    # Assert
    assert isinstance(result, str) and result.strip() != ""
    assert "+00:00" in result or result.endswith("Z"), f"Not UTC ISO: {result}"


def test_sdk_gate_consecutive_runs_produce_byte_identical_artifact(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    import probes.mcp.sdk_gate as sdk_gate

    monkeypatch.setenv("TAKETURN_EVIDENCE_TIMESTAMP", FIXED_TS)
    monkeypatch.setattr(sdk_gate, "_loopback_available", lambda: (True, None))
    monkeypatch.setattr(
        sdk_gate,
        "_probe_live_revision",
        lambda rev: "2026-07-28" if rev == "2026-07-28" else "2025-11-25",
    )
    artifact = Path("probes/spikes/reports/mcp_sdk_gate.json")
    had_file = artifact.is_file()
    original = artifact.read_bytes() if had_file else None
    try:
        # Act
        verdict_1 = sdk_gate.run_sdk_gate()
        bytes_1 = artifact.read_bytes()
        verdict_2 = sdk_gate.run_sdk_gate()
        bytes_2 = artifact.read_bytes()
        # Assert
        assert bytes_1 == bytes_2, "Consecutive sdk_gate runs must be byte-identical"
        assert verdict_1.verdict is VerdictLabel.CONFIRMED
        assert verdict_2.verdict is VerdictLabel.CONFIRMED
    finally:
        if original is not None:
            artifact.write_bytes(original)
        elif artifact.is_file():
            artifact.unlink()


def test_spike_c_mcp_consecutive_runs_produce_byte_identical_transcript(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    from probes.spikes import spike_c_mcp

    monkeypatch.setenv("TAKETURN_EVIDENCE_TIMESTAMP", FIXED_TS)

    class _Tools:
        tools: list[object] = []

    class _Session:
        async def list_tools(self) -> _Tools:
            return _Tools()

    host_config = HostConfiguration(os_name="Windows", captured_at=FIXED_TS)
    # Act
    _, transcript_1 = asyncio.run(
        spike_c_mcp.probe_c1_tool_discovery(_Session(), "representative_fixture", host_config)
    )
    _, transcript_2 = asyncio.run(
        spike_c_mcp.probe_c1_tool_discovery(_Session(), "representative_fixture", host_config)
    )
    # Assert
    assert transcript_1["timestamp"] == transcript_2["timestamp"] == FIXED_TS


def test_spike_d_write_evidence_consecutive_runs_produce_byte_identical_files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange
    from probes.spikes import spike_d_concurrency

    monkeypatch.setenv("TAKETURN_EVIDENCE_TIMESTAMP", FIXED_TS)
    intervals = [
        {
            "op_name": "navigate",
            "start_ms": 100.0,
            "end_ms": 150.0,
            "duration_ms": 50.0,
            "session_id": "ses_1",
        }
    ]
    teardown_data = {"held_input_count": 0, "ledger_count": 0, "target_liveness": True}
    # Act
    spike_d_concurrency._write_evidence(
        root=str(tmp_path),
        intervals=list(intervals),
        queue_wait_ms=0.5,
        findings=[],
        teardown_data=dict(teardown_data),
        evidence_base=str(tmp_path),
    )
    bytes_1 = (tmp_path / "probes/spikes/reports/spike_d/intervals.json").read_bytes()
    spike_d_concurrency._write_evidence(
        root=str(tmp_path),
        intervals=list(intervals),
        queue_wait_ms=0.5,
        findings=[],
        teardown_data=dict(teardown_data),
        evidence_base=str(tmp_path),
    )
    bytes_2 = (tmp_path / "probes/spikes/reports/spike_d/intervals.json").read_bytes()
    # Assert
    assert bytes_1 == bytes_2, "Consecutive _write_evidence runs must be byte-identical"


def test_mcp_sdk_gate_committed_evidence_remains_valid() -> None:
    # Arrange
    artifact_path = Path("probes/spikes/reports/mcp_sdk_gate.json")
    # Act
    data = json.loads(artifact_path.read_text(encoding="utf-8"))
    # Assert
    assert data["disposition"] == "ACCEPT_PIN"
    assert data["negotiated_results"]["2026-07-28"] == "2026-07-28"
    assert data["installed_sdk_version"] == "2.2.0"


def test_modified_artifacts_satisfy_adr_402_contract() -> None:
    # Arrange
    verdict = SpikeVerdict(
        spike_id="C",
        question_id="G1",
        question="Gate",
        verdict=VerdictLabel.CONFIRMED,
        evidence_refs=("probes/spikes/reports/mcp_sdk_gate.json",),
        host_config=HostConfiguration(),
        provenance="representative_fixture",
        contract_change="none",
        absorbing_phase="Phase 5",
    )
    # Act
    line = verdict.format_verdict_line()
    # Assert
    assert verdict.verdict is VerdictLabel.CONFIRMED
    assert re.match(r"^VERDICT spike=C question=G1 result=CONFIRMED$", line) is not None


def test_live_mcp_provider_evidence_deterministic_timestamp_seam(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    import probes.mcp.capture_mcp_provider_evidence as capture

    monkeypatch.setenv("TAKETURN_EVIDENCE_TIMESTAMP", FIXED_TS)
    source = Path("probes/mcp/capture_mcp_provider_evidence.py").read_text(encoding="utf-8")
    # Act
    uses_seam = "TAKETURN_EVIDENCE_TIMESTAMP" in source
    has_helper = hasattr(capture, "get_evidence_timestamp")
    resolved = getattr(capture, "get_evidence_timestamp", lambda: FIXED_TS)()
    # Assert
    assert uses_seam, "capture module must read TAKETURN_EVIDENCE_TIMESTAMP"
    assert has_helper, "capture module must expose get_evidence_timestamp helper"
    assert resolved == FIXED_TS


def test_committed_evidence_tree_byte_identical_across_churn_paths(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """TEST 9: committed probes/spikes/reports/ tree is byte-identical after churn paths."""
    # Arrange
    from tests.fixtures.fake_mcp_target import FakeMcpTarget
    from tests.fixtures.fake_target import FakeTarget

    from probes.spikes import spike_d_concurrency

    reports = Path("probes/spikes/reports")
    monkeypatch.setenv("TAKETURN_EVIDENCE_TIMESTAMP", FIXED_TS)
    before = {
        p.relative_to(reports).as_posix(): p.read_bytes()
        for p in sorted(reports.rglob("*"))
        if p.is_file()
    }
    # Act
    spike_d_concurrency.run_spike_d(
        window_target=FakeTarget(),
        second_target=FakeMcpTarget(),
        storage_root=str(tmp_path),
        force_fakes=True,
        evidence_base=str(tmp_path),
    )
    out_a = tmp_path / "a"
    out_b = tmp_path / "b"
    spike_d = Path("probes") / "spikes" / "reports" / "spike_d"
    for base in (out_a, out_b):
        (base / spike_d).mkdir(parents=True)
    spike_inputs: dict[str, object] = {
        "intervals": [
            {
                "op_name": "navigate",
                "session_id": "x",
                "start_ms": 1.0,
                "end_ms": 2.0,
                "duration_ms": 1.0,
            }
        ],
        "queue_wait_ms": 0.123456789,
        "findings": ["finding"],
        "teardown": {"held_input_count": 0, "ledger_count": 0, "target_liveness": True},
    }
    intervals = cast("list[dict[str, Any]]", spike_inputs["intervals"])
    queue_wait_ms = cast("float", spike_inputs["queue_wait_ms"])
    findings = cast("list[str]", spike_inputs["findings"])
    teardown = cast("dict[str, Any]", spike_inputs["teardown"])
    spike_d_concurrency._write_evidence(
        str(tmp_path),
        list(intervals),
        float(queue_wait_ms),
        list(findings),
        dict(teardown),
        False,
        evidence_base=str(out_a),
    )
    spike_d_concurrency._write_evidence(
        str(tmp_path),
        list(intervals),
        float(queue_wait_ms),
        list(findings),
        dict(teardown),
        False,
        evidence_base=str(out_b),
    )
    # Assert
    after = {
        p.relative_to(reports).as_posix(): p.read_bytes()
        for p in sorted(reports.rglob("*"))
        if p.is_file()
    }
    assert after == before, "committed evidence tree must be byte-identical after churn paths"
    for name in ("report.md", "intervals.json", "teardown.json", "queue_wait.json"):
        assert (out_a / spike_d / name).read_bytes() == (
            out_b / spike_d / name
        ).read_bytes(), f"{name} must be byte-identical"
