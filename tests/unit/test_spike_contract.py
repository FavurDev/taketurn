"""Red-phase unit suite for the spike evidence contract (Phase 4 Sprint 1 Task 2).

Covers UT-1.1 through UT-1.17 exactly as specified in the pseudocode
document's TDD Test Structure section. Headless, deterministic, stdlib
plus pytest only; filesystem tests use the ``tmp_path`` fixture.

Precondition: tests run with the repository root as the working directory,
so relative source paths such as probes/spikes/_contract.py resolve.
"""

from __future__ import annotations

import ast
import re
import sys
from collections.abc import Mapping
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from probes.spikes._contract import (
    EvidenceBundle,
    HostConfiguration,
    SpikeFinding,
    SpikeVerdict,
    ValidationStepRecord,
    VerdictLabel,
    coerce_verdict_label,
    format_verdict_line,
)


def _host(**overrides: object) -> HostConfiguration:
    """Build a valid HostConfiguration with optional field overrides."""
    kwargs: dict[str, object] = {
        "os_name": "Windows",
        "os_build": "22631",
        "cpu": "AMD64",
        "gpu": "NVIDIA RTX 4090",
        "interactive_desktop": True,
    }
    kwargs.update(overrides)
    return HostConfiguration(**kwargs)  # type: ignore[arg-type]


def _base_kwargs(**overrides: object) -> dict[str, object]:
    """Build valid SpikeVerdict kwargs with optional overrides."""
    kwargs: dict[str, object] = {
        "spike_id": "A",
        "question_id": "A1-accelerated-capture",
        "question": "Does accelerated capture work?",
        "verdict": VerdictLabel.NEGATIVE_RESULT,
        "evidence_refs": ["probes/spikes/reports/spike_a/report.md"],
        "host_config": _host(),
        "measured": {"gdi_ms_median": 19.61, "fps_sustained": 51.0},
        "diagnostic_verbatim": "Direct3D surface capture refused with TT-090",
        "rerun_instructions": None,
        "provenance": None,
        "contract_change": "no change required",
        "absorbing_phase": "none",
    }
    kwargs.update(overrides)
    return kwargs


def test_spike_verdict_successful_construction() -> None:
    # Arrange
    host = HostConfiguration(
        os_name="Windows",
        os_build="22631",
        cpu="AMD64",
        gpu="NVIDIA RTX 4090",
        interactive_desktop=True,
    )
    measured = {"gdi_ms_median": 19.61, "fps_sustained": 51.0}
    # Act
    verdict = SpikeVerdict(
        spike_id="A",
        question_id="A1-accelerated-capture",
        question="Does accelerated capture work?",
        verdict=VerdictLabel.NEGATIVE_RESULT,
        evidence_refs=["probes/spikes/reports/spike_a/report.md"],
        host_config=host,
        measured=measured,
        diagnostic_verbatim="Direct3D surface capture refused with TT-090",
        rerun_instructions=None,
        provenance=None,
        contract_change="no change required",
        absorbing_phase="none",
    )
    # Assert
    assert verdict.spike_id == "A"
    assert verdict.question_id == "A1-accelerated-capture"
    assert verdict.verdict == VerdictLabel.NEGATIVE_RESULT
    assert verdict.evidence_refs == ("probes/spikes/reports/spike_a/report.md",)
    assert verdict.host_config == host
    assert verdict.measured == measured
    assert verdict.diagnostic_verbatim == "Direct3D surface capture refused with TT-090"
    assert isinstance(verdict.recorded_at, str) and verdict.recorded_at.strip() != ""


def test_spike_verdict_immutability() -> None:
    # Arrange
    verdict = SpikeVerdict(**_base_kwargs())  # type: ignore[arg-type]
    # Act & Assert
    with pytest.raises((FrozenInstanceError, AttributeError)):
        verdict.spike_id = "B"  # type: ignore[misc]
    with pytest.raises((FrozenInstanceError, AttributeError)):
        verdict.evidence_refs = []  # type: ignore[misc]
    assert isinstance(verdict.measured, Mapping)
    with pytest.raises(TypeError):
        verdict.measured["extra"] = 1.0  # type: ignore[index]


def test_refusal_empty_evidence_refs() -> None:
    # Arrange
    kwargs = _base_kwargs(evidence_refs=[])
    # Act & Assert
    with pytest.raises(ValueError, match="evidence_refs"):
        SpikeVerdict(**kwargs)  # type: ignore[arg-type]


def test_refusal_whitespace_evidence_refs() -> None:
    # Arrange
    kwargs = _base_kwargs(evidence_refs=["", "   "])
    # Act & Assert
    with pytest.raises(ValueError, match="evidence_refs"):
        SpikeVerdict(**kwargs)  # type: ignore[arg-type]


def test_refusal_blocked_without_diagnostic() -> None:
    # Arrange
    kwargs = _base_kwargs(verdict=VerdictLabel.BLOCKED, diagnostic_verbatim=None)
    # Act & Assert
    with pytest.raises(ValueError, match="diagnostic_verbatim"):
        SpikeVerdict(**kwargs)  # type: ignore[arg-type]
    # Arrange
    kwargs = _base_kwargs(verdict=VerdictLabel.BLOCKED, diagnostic_verbatim="  ")
    # Act & Assert
    with pytest.raises(ValueError, match="diagnostic_verbatim"):
        SpikeVerdict(**kwargs)  # type: ignore[arg-type]


def test_refusal_env_limited_without_diagnostic() -> None:
    # Arrange
    kwargs = _base_kwargs(
        verdict=VerdictLabel.ENVIRONMENT_LIMITED,
        rerun_instructions="run under linux",
        diagnostic_verbatim=None,
    )
    # Act & Assert
    with pytest.raises(ValueError, match="diagnostic_verbatim"):
        SpikeVerdict(**kwargs)  # type: ignore[arg-type]
    # Arrange
    kwargs = _base_kwargs(
        verdict=VerdictLabel.ENVIRONMENT_LIMITED,
        rerun_instructions="run under linux",
        diagnostic_verbatim="",
    )
    # Act & Assert
    with pytest.raises(ValueError, match="diagnostic_verbatim"):
        SpikeVerdict(**kwargs)  # type: ignore[arg-type]


def test_refusal_env_limited_without_rerun_instructions() -> None:
    # Arrange
    kwargs = _base_kwargs(
        verdict=VerdictLabel.ENVIRONMENT_LIMITED,
        diagnostic_verbatim="Display unavailable",
        rerun_instructions=None,
    )
    # Act & Assert
    with pytest.raises(ValueError, match="rerun_instructions"):
        SpikeVerdict(**kwargs)  # type: ignore[arg-type]
    # Arrange
    kwargs = _base_kwargs(
        verdict=VerdictLabel.ENVIRONMENT_LIMITED,
        diagnostic_verbatim="Display unavailable",
        rerun_instructions="   ",
    )
    # Act & Assert
    with pytest.raises(ValueError, match="rerun_instructions"):
        SpikeVerdict(**kwargs)  # type: ignore[arg-type]


def test_refusal_spike_c_missing_provenance() -> None:
    # Arrange
    kwargs = _base_kwargs(
        spike_id="C",
        question_id="C1-tool-discovery",
        verdict=VerdictLabel.CONFIRMED,
        provenance=None,
    )
    # Act & Assert
    with pytest.raises(ValueError, match="provenance"):
        SpikeVerdict(**kwargs)  # type: ignore[arg-type]


def test_refusal_non_c_spike_with_provenance() -> None:
    # Arrange
    kwargs = _base_kwargs(
        spike_id="A",
        question_id="A1-accelerated-capture",
        verdict=VerdictLabel.NEGATIVE_RESULT,
        provenance="third_party",
    )
    # Act & Assert
    with pytest.raises(ValueError, match="provenance"):
        SpikeVerdict(**kwargs)  # type: ignore[arg-type]


def test_refusal_empty_contract_change_or_absorbing_phase() -> None:
    # Arrange
    kwargs = _base_kwargs(contract_change="")
    # Act & Assert
    with pytest.raises(ValueError):
        SpikeVerdict(**kwargs)  # type: ignore[arg-type]
    # Arrange
    kwargs = _base_kwargs(contract_change="  ")
    # Act & Assert
    with pytest.raises(ValueError):
        SpikeVerdict(**kwargs)  # type: ignore[arg-type]
    # Arrange
    kwargs = _base_kwargs(absorbing_phase="")
    # Act & Assert
    with pytest.raises(ValueError):
        SpikeVerdict(**kwargs)  # type: ignore[arg-type]
    # Arrange
    kwargs = _base_kwargs(absorbing_phase="  ")
    # Act & Assert
    with pytest.raises(ValueError):
        SpikeVerdict(**kwargs)  # type: ignore[arg-type]


def _valid_kwargs_for(spike_id: str, label: VerdictLabel, question_id: str) -> dict[str, object]:
    """Build valid kwargs for a spike/label combination."""
    kwargs = _base_kwargs(spike_id=spike_id, question_id=question_id, verdict=label)
    if label in (VerdictLabel.BLOCKED, VerdictLabel.ENVIRONMENT_LIMITED):
        kwargs["diagnostic_verbatim"] = "diagnostic"
    if label == VerdictLabel.ENVIRONMENT_LIMITED:
        kwargs["rerun_instructions"] = "rerun"
    if spike_id == "C":
        kwargs["provenance"] = "third_party"
    else:
        kwargs["provenance"] = None
    return kwargs


def test_verdict_line_regex_conformance() -> None:
    # Arrange
    pattern = re.compile(r"^VERDICT spike=[ABCD] question=[a-zA-Z0-9_\-]+ result=[A-Z_]+$")
    labels = [
        VerdictLabel.CONFIRMED,
        VerdictLabel.NEGATIVE_RESULT,
        VerdictLabel.BLOCKED,
        VerdictLabel.ENVIRONMENT_LIMITED,
        VerdictLabel.FEASIBLE,
        VerdictLabel.FEASIBLE_WITH_CAVEATS,
        VerdictLabel.NOT_FEASIBLE,
    ]
    # Act & Assert
    for spike_id in ("A", "B", "C", "D"):
        for label in labels:
            verdict = SpikeVerdict(**_valid_kwargs_for(spike_id, label, f"{spike_id}1-q"))  # type: ignore[arg-type]
            assert pattern.match(format_verdict_line(verdict)) is not None
            assert pattern.match(verdict.format_verdict_line()) is not None


def test_verdict_line_no_drift() -> None:
    # Arrange
    verdict = SpikeVerdict(  # type: ignore[arg-type]
        **_base_kwargs(
            spike_id="B",
            question_id="B2-https",
            verdict=VerdictLabel.BLOCKED,
            diagnostic_verbatim="Mixed-content refused",
        )
    )
    # Act
    line = format_verdict_line(verdict)
    # Assert
    assert line == "VERDICT spike=B question=B2-https result=BLOCKED"


def test_evidence_bundle_repo_relative_paths(tmp_path: Path) -> None:
    # Arrange
    bundle = EvidenceBundle(
        spike_id="A",
        question_id="A1-capture",
        artifacts={"report.md": "# Report Content", "data.json": '{"k": 1}'},
        root="probes/spikes/reports",
    )
    # Act
    written_paths = bundle.write(base_dir=tmp_path)
    # Assert
    assert written_paths == [
        "probes/spikes/reports/report.md",
        "probes/spikes/reports/data.json",
    ]
    report = tmp_path / "probes/spikes/reports/report.md"
    data = tmp_path / "probes/spikes/reports/data.json"
    assert report.is_file()
    assert data.is_file()
    assert report.read_text(encoding="utf-8") == "# Report Content"
    assert data.read_text(encoding="utf-8") == '{"k": 1}'


def test_evidence_bundle_path_escape_refusal(tmp_path: Path) -> None:
    # Arrange
    attempts = [
        {"../evil.txt": "evil"},
        {"nested/../../evil.txt": "evil"},
        {"sub/../../../secret.txt": "secret"},
    ]
    # Act & Assert
    for traversal in attempts:
        bundle = EvidenceBundle(
            spike_id="A",
            question_id="A1",
            artifacts=traversal,
            root="probes/spikes/reports",
        )
        with pytest.raises(ValueError, match="Path escape refusal"):
            bundle.write(base_dir=tmp_path)
    # Act & Assert
    with pytest.raises(ValueError):
        EvidenceBundle(
            spike_id="A",
            question_id="A1",
            artifacts={"x.txt": "x"},
            root="src/taketurn",  # type: ignore[arg-type]
        )


def test_evidence_bundle_oserror_propagation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    bundle = EvidenceBundle(
        spike_id="A",
        question_id="A1",
        artifacts={"report.md": "content"},
        root="probes/spikes/reports",
    )

    def _raise_permission(self: Path, *args: object, **kwargs: object) -> None:
        raise PermissionError("denied")

    monkeypatch.setattr(Path, "write_text", _raise_permission)
    # Act & Assert
    with pytest.raises(OSError):
        bundle.write(base_dir=tmp_path)


def test_host_configuration_never_raises_gpu_unknown() -> None:
    # Arrange & Act
    first = HostConfiguration(os_name="Linux", os_build="6.5", cpu="x86_64", gpu=None)
    second = HostConfiguration(os_name="Windows", os_build="22631", cpu="AMD64", gpu="")
    # Assert
    assert first.gpu == "unknown"
    assert second.gpu == "unknown"
    assert isinstance(first.captured_at, str) and first.captured_at.strip() != ""
    assert isinstance(second.captured_at, str) and second.captured_at.strip() != ""
    assert tuple(first.display_topology) == ()
    assert tuple(second.display_topology) == ()


def test_contract_imports_stdlib_only() -> None:
    # Arrange
    source = Path("probes/spikes/_contract.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    # Act
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.module is not None:
                imported.append(node.module.split(".")[0])
    # Assert
    disallowed = ["taketurn", "pytest", "mcp", "websockets", "PIL", "numpy", "cv2"]
    for name in disallowed:
        assert name not in imported
    assert "taketurn" not in imported
    stdlib_names = set(sys.stdlib_module_names)
    for name in imported:
        assert name in stdlib_names, f"Non-stdlib import: {name}"


def test_verdict_label_closed_vocabulary() -> None:
    # Arrange
    existence = ["CONFIRMED", "NEGATIVE_RESULT", "BLOCKED", "ENVIRONMENT_LIMITED"]
    feasibility = ["FEASIBLE", "FEASIBLE_WITH_CAVEATS", "NOT_FEASIBLE"]
    # Act & Assert
    for raw in existence + feasibility:
        assert coerce_verdict_label(raw).value == raw
    for raw in existence:
        assert coerce_verdict_label(raw).is_existence_family() is True
    for raw in feasibility:
        assert coerce_verdict_label(raw).is_feasibility_family() is True
    for bad in ["confirmed", "PASSED", "UNKNOWN", "", "FEASIBLE "]:
        with pytest.raises(ValueError):
            coerce_verdict_label(bad)
    with pytest.raises(ValueError):
        coerce_verdict_label(123)  # type: ignore[arg-type]


def test_spike_finding_projection() -> None:
    # Arrange
    verdict = SpikeVerdict(**_base_kwargs())  # type: ignore[arg-type]
    # Act
    finding = SpikeFinding.from_verdict("F-A1", verdict, phase5_input=True)
    # Assert
    assert finding.finding_id == "F-A1"
    assert finding.source_question_id == verdict.question_id
    assert finding.verdict == verdict.verdict
    assert verdict.question in finding.evidence_summary
    assert verdict.evidence_refs[0] in finding.evidence_summary
    assert finding.contract_change == verdict.contract_change
    assert finding.absorbing_phase == verdict.absorbing_phase
    assert finding.phase5_input is True
    defaulted = SpikeFinding.from_verdict("F-A2", verdict)
    assert defaulted.phase5_input is False


def test_validation_step_record() -> None:
    # Arrange & Act
    record = ValidationStepRecord(
        step_number=1,
        step_text="Run gate",
        outcome="DESIGN_RECORDED",
        evidence="cmd",
        note="gui-marker",
    )
    # Assert
    assert record.step_number == 1
    assert record.outcome == "DESIGN_RECORDED"
    assert record.note == "gui-marker"
    assert (
        ValidationStepRecord(step_number=2, step_text="t", outcome="PASS", evidence="e").note
        is None
    )
    for bad_step in [0, 17]:
        with pytest.raises(ValueError):
            ValidationStepRecord(step_number=bad_step, step_text="t", outcome="PASS", evidence="e")
    with pytest.raises(ValueError):
        ValidationStepRecord(step_number=1, step_text="t", outcome="pass", evidence="e")  # type: ignore[arg-type]


def test_spike_id_domain_enforced() -> None:
    # Arrange
    kwargs = _base_kwargs(spike_id="E")
    # Act & Assert
    with pytest.raises(ValueError):
        SpikeVerdict(**kwargs)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        EvidenceBundle(spike_id="X", question_id="Q", artifacts={}, root="probes/spikes/reports")  # type: ignore[arg-type]


def test_provenance_value_domain() -> None:
    # Arrange
    kwargs = _base_kwargs(
        spike_id="C",
        question_id="C1-tool-discovery",
        verdict=VerdictLabel.CONFIRMED,
        provenance="bogus",
    )
    # Act & Assert
    with pytest.raises(ValueError):
        SpikeVerdict(**kwargs)  # type: ignore[arg-type]


def test_evidence_bundle_visual_proof_root(tmp_path: Path) -> None:
    # Arrange
    bundle = EvidenceBundle(
        spike_id="A", question_id="A1", artifacts={"frame.png": b"\x89PNG"}, root="visual-proof"
    )
    # Act
    written = bundle.write(base_dir=tmp_path)
    # Assert
    assert written == ["visual-proof/frame.png"]
    assert (tmp_path / "visual-proof/frame.png").read_bytes() == b"\x89PNG"


def test_evidence_bundle_bytes_round_trip(tmp_path: Path) -> None:
    # Arrange
    bundle = EvidenceBundle(
        spike_id="A",
        question_id="A1",
        artifacts={"log.bin": b"\x00\x01", "note.md": "hi"},
        root="probes/spikes/reports",
    )
    # Act
    written = bundle.write(base_dir=tmp_path)
    # Assert
    assert written == ["probes/spikes/reports/log.bin", "probes/spikes/reports/note.md"]
    assert (tmp_path / "probes/spikes/reports/log.bin").read_bytes() == b"\x00\x01"
    assert (tmp_path / "probes/spikes/reports/note.md").read_text(encoding="utf-8") == "hi"


def test_measured_none_accepted() -> None:
    # Arrange & Act
    verdict = SpikeVerdict(**_base_kwargs(measured=None))  # type: ignore[arg-type]
    # Assert
    assert verdict.measured is None
