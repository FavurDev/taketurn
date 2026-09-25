"""Stdlib-only spike evidence contract (Phase 4 Sprint 1 Task 2).

Defines the frozen spike verdict, evidence bundle, finding, and
validation-step records consumed by the Phase 4 spike harnesses.

Attributes:
    _PERMITTED_ROOTS: Permitted evidence-bundle roots.
"""

# CHANGELOG:
# - Phase 6 Sprint 2 Task 10: TD-518 review docstring polish on the shared
#   evidence seam helper single-sourced from this contract.

from __future__ import annotations

import datetime
import os
import platform
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from types import MappingProxyType
from typing import Literal


class VerdictLabel(str, Enum):
    """Closed set of spike verdict labels.

    Attributes:
        CONFIRMED: Spike question confirmed.
        NEGATIVE_RESULT: Spike question answered negatively.
        BLOCKED: Spike blocked; diagnostic required.
        ENVIRONMENT_LIMITED: Environment limited; diagnostic and rerun required.
        FEASIBLE: Approach feasible.
        FEASIBLE_WITH_CAVEATS: Feasible with caveats.
        NOT_FEASIBLE: Approach not feasible.
    """

    CONFIRMED = "CONFIRMED"
    NEGATIVE_RESULT = "NEGATIVE_RESULT"
    BLOCKED = "BLOCKED"
    ENVIRONMENT_LIMITED = "ENVIRONMENT_LIMITED"
    FEASIBLE = "FEASIBLE"
    FEASIBLE_WITH_CAVEATS = "FEASIBLE_WITH_CAVEATS"
    NOT_FEASIBLE = "NOT_FEASIBLE"

    def is_existence_family(self) -> bool:
        """Return True when this label belongs to the existence family."""
        return self in (
            VerdictLabel.CONFIRMED,
            VerdictLabel.NEGATIVE_RESULT,
            VerdictLabel.BLOCKED,
            VerdictLabel.ENVIRONMENT_LIMITED,
        )

    def is_feasibility_family(self) -> bool:
        """Return True when this label belongs to the feasibility family."""
        return self in (
            VerdictLabel.FEASIBLE,
            VerdictLabel.FEASIBLE_WITH_CAVEATS,
            VerdictLabel.NOT_FEASIBLE,
        )


_PERMITTED_ROOTS: tuple[str, str] = ("probes/spikes/reports", "visual-proof")


def get_evidence_timestamp() -> str:
    """Return deterministic evidence timestamp when the seam is set.

    Returns:
        Value of TAKETURN_EVIDENCE_TIMESTAMP when non-empty, else live UTC now.
    """
    env_val = os.environ.get("TAKETURN_EVIDENCE_TIMESTAMP")
    if env_val is not None and env_val.strip():
        return env_val.strip()
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _utc_now_iso() -> str:
    """Delegate to the canonical evidence-timestamp seam."""
    return get_evidence_timestamp()


def coerce_verdict_label(value: VerdictLabel | str) -> VerdictLabel:
    """Coerce a label or its name to a VerdictLabel.

    Args:
        value: VerdictLabel instance or its string value.

    Returns:
        The corresponding VerdictLabel member.

    Raises:
        ValueError: If the value is not a known verdict label.
    """
    if isinstance(value, VerdictLabel):
        return value
    if isinstance(value, str):
        try:
            return VerdictLabel(value)
        except ValueError:
            raise ValueError(f"Unknown verdict label: {value!r}") from None
    raise ValueError(f"Verdict label must be str or VerdictLabel, got {type(value).__name__}")


@dataclass(frozen=True)
class HostConfiguration:
    """Host description; never raises on construction.

    Attributes:
        os_name: Operating system name.
        os_build: Operating system build string.
        cpu: CPU description.
        gpu: GPU description; coerced to "unknown" when missing.
        interactive_desktop: Whether an interactive desktop is present.
        display_topology: Display topology entries.
        captured_at: ISO capture timestamp; defaults to now when blank.
        python_version: Python version; defaults to running version when blank.
    """

    os_name: str = "unknown"
    os_build: str = "unknown"
    cpu: str = "unknown"
    gpu: str | None = "unknown"
    display_topology: tuple[str, ...] | Sequence[str] = ()
    python_version: str = ""
    interactive_desktop: bool = False
    captured_at: str = ""

    def __post_init__(self) -> None:
        gpu = self.gpu
        if gpu is None or (isinstance(gpu, str) and gpu.strip() == ""):
            object.__setattr__(self, "gpu", "unknown")
        topo = self.display_topology
        if isinstance(topo, tuple):
            normalized = topo
        else:
            try:
                normalized = tuple(topo)
            except TypeError:
                normalized = ()
        object.__setattr__(self, "display_topology", normalized)
        if not self.captured_at or not self.captured_at.strip():
            object.__setattr__(self, "captured_at", _utc_now_iso())
        if not self.python_version or not self.python_version.strip():
            object.__setattr__(self, "python_version", platform.python_version())


@dataclass(frozen=True)
class SpikeVerdict:
    """Immutable spike verdict with construction-time refusal conditions.

    Attributes:
        spike_id: Spike identifier (A, B, C, or D).
        question_id: Spike question identifier.
        question: Spike question text.
        verdict: Closed verdict label.
        evidence_refs: Non-empty evidence references.
        host_config: Host configuration record.
        measured: Measured numeric observations or None.
        diagnostic_verbatim: Required for BLOCKED/ENVIRONMENT_LIMITED.
        rerun_instructions: Required for ENVIRONMENT_LIMITED.
        provenance: Required for spike C, forbidden otherwise.
        contract_change: Required non-empty contract change text.
        absorbing_phase: Required non-empty absorbing phase text.
        recorded_at: ISO record timestamp; defaults to now when blank.
    """

    spike_id: Literal["A", "B", "C", "D"] = "A"
    question_id: str = ""
    question: str = ""
    verdict: VerdictLabel = VerdictLabel.NEGATIVE_RESULT
    evidence_refs: tuple[str, ...] = ()
    host_config: HostConfiguration = field(default_factory=HostConfiguration)
    measured: Mapping[str, float] | None = None
    diagnostic_verbatim: str | None = None
    rerun_instructions: str | None = None
    provenance: Literal["third_party", "representative_fixture"] | None = None
    contract_change: str = "no change required"
    absorbing_phase: str = "none"
    recorded_at: str = ""

    def __post_init__(self) -> None:
        if self.spike_id not in ("A", "B", "C", "D"):
            raise ValueError("Invalid spike_id: must be one of A, B, C, D")
        if not self.question_id or not self.question_id.strip():
            raise ValueError("question_id must be a non-empty string")
        if not self.question or not self.question.strip():
            raise ValueError("question must be a non-empty string")
        label = coerce_verdict_label(self.verdict)
        object.__setattr__(self, "verdict", label)
        refs = tuple(self.evidence_refs)
        if len(refs) == 0:
            raise ValueError(
                "Refusal condition: evidence_refs must be a non-empty list of repo-relative paths"
            )
        for ref in refs:
            if not isinstance(ref, str) or not ref.strip():
                raise ValueError(
                    "Refusal condition: evidence_refs entries must be non-empty strings"
                )
        object.__setattr__(self, "evidence_refs", refs)
        if self.measured is not None:
            if not isinstance(self.measured, Mapping):
                raise ValueError("measured must be a mapping")
            for key, val in self.measured.items():
                if not isinstance(key, str) or not isinstance(val, (int, float)):
                    raise ValueError("measured keys must be str and values numeric")
            object.__setattr__(self, "measured", MappingProxyType(dict(self.measured)))
        if label in (VerdictLabel.BLOCKED, VerdictLabel.ENVIRONMENT_LIMITED):
            if self.diagnostic_verbatim is None or not self.diagnostic_verbatim.strip():
                raise ValueError(
                    f"Refusal condition: {label.value} verdict requires non-empty diagnostic_verbatim"
                )
        if label == VerdictLabel.ENVIRONMENT_LIMITED:
            if self.rerun_instructions is None or not self.rerun_instructions.strip():
                raise ValueError(
                    "Refusal condition: ENVIRONMENT_LIMITED verdict requires non-empty rerun_instructions"
                )
        if self.spike_id == "C":
            if self.provenance not in ("third_party", "representative_fixture"):
                raise ValueError(
                    "Refusal condition: Spike C requires provenance of 'third_party' or 'representative_fixture'"
                )
        elif self.provenance is not None:
            raise ValueError(
                f"Refusal condition: provenance is only permitted for Spike C, not Spike {self.spike_id}"
            )
        if self.contract_change is None or not self.contract_change.strip():
            raise ValueError("Refusal condition: contract_change must be a non-empty string")
        if self.absorbing_phase is None or not self.absorbing_phase.strip():
            raise ValueError("Refusal condition: absorbing_phase must be a non-empty string")
        if not self.recorded_at or not self.recorded_at.strip():
            object.__setattr__(self, "recorded_at", _utc_now_iso())

    def format_verdict_line(self) -> str:
        """Format this verdict as a single VERDICT line.

        Returns:
            Verdict line derived from this record.
        """
        return format_verdict_line(self)


def format_verdict_line(verdict: SpikeVerdict) -> str:
    """Format a verdict as ``VERDICT spike=<id> question=<qid> result=<LABEL>``.

    Args:
        verdict: Spike verdict record to format.

    Returns:
        Single-line verdict string derived from the record.
    """
    label = verdict.verdict
    name = label.value if isinstance(label, VerdictLabel) else str(label)
    return f"VERDICT spike={verdict.spike_id} question={verdict.question_id} result={name}"


@dataclass(frozen=True)
class EvidenceBundle:
    """Artifact bundle constrained to permitted report roots.

    Attributes:
        spike_id: Spike identifier (A, B, C, or D).
        question_id: Spike question identifier.
        artifacts: Mapping of relative name to text or bytes content.
        root: Bundle root; must be a permitted root.
    """

    spike_id: Literal["A", "B", "C", "D"] = "A"
    question_id: str = ""
    artifacts: Mapping[str, bytes | str] = field(default_factory=dict)
    root: Literal["probes/spikes/reports", "visual-proof"] = "probes/spikes/reports"

    def __post_init__(self) -> None:
        if self.spike_id not in ("A", "B", "C", "D"):
            raise ValueError("Invalid spike_id: must be one of A, B, C, D")
        if self.root not in _PERMITTED_ROOTS:
            raise ValueError(f"root must be one of {_PERMITTED_ROOTS}")

    def write(
        self,
        base_dir: str | Path | None = None,
        repo_root_path: str | Path | None = None,
    ) -> list[str]:
        """Write artifacts under the bundle root; return repo-relative POSIX paths.

        Args:
            base_dir: Base directory for the bundle root.
            repo_root_path: Alias for the base directory when base_dir is None.

        Returns:
            Repo-relative POSIX paths of written artifacts.

        Raises:
            ValueError: If an artifact name escapes the bundle root or content is invalid.
            OSError: If artifact directories or files cannot be written.
        """
        base = base_dir if base_dir is not None else repo_root_path
        if base is None:
            base = Path(".")
        base_path = Path(base)
        written: list[str] = []
        for name, content in dict(self.artifacts).items():
            candidate = Path(name)
            if ".." in candidate.parts:
                raise ValueError(f"Path escape refusal: {name!r}")
            target = base_path / self.root / candidate
            resolved_base = (base_path / self.root).resolve()
            try:
                resolved_target = target.resolve()
                resolved_target.relative_to(resolved_base)
            except ValueError:
                raise ValueError(f"Path escape refusal: {name!r}") from None
            resolved_target.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, str):
                resolved_target.write_text(content, encoding="utf-8")
            elif isinstance(content, (bytes, bytearray)):
                resolved_target.write_bytes(bytes(content))
            else:
                raise ValueError("Artifact content must be str or bytes")
            written.append(f"{self.root}/{candidate.as_posix()}")
        return written


@dataclass(frozen=True)
class SpikeFinding:
    """One row of the findings register projected from a validated verdict.

    Attributes:
        finding_id: Finding identifier (e.g. F-A1).
        source_question_id: Source verdict question identifier.
        verdict: Verdict label copied from the verdict.
        evidence_summary: One line plus evidence reference paths.
        contract_change: Contract change copied from the verdict.
        absorbing_phase: Absorbing phase copied from the verdict.
        phase5_input: True when the finding affects Phase 5 design.
    """

    finding_id: str = ""
    source_question_id: str = ""
    verdict: VerdictLabel = VerdictLabel.NEGATIVE_RESULT
    evidence_summary: str = ""
    contract_change: str = ""
    absorbing_phase: str = ""
    phase5_input: bool = False

    @classmethod
    def from_verdict(
        cls, finding_id: str, verdict: SpikeVerdict, phase5_input: bool = False
    ) -> SpikeFinding:
        """Build a finding projected from a validated verdict.

        Args:
            finding_id: Finding identifier for the new row.
            verdict: Source spike verdict record.
            phase5_input: Whether the finding affects Phase 5 design.

        Returns:
            New SpikeFinding projected from the verdict.
        """
        refs = ", ".join(tuple(verdict.evidence_refs))
        summary = f"{verdict.question} Evidence: {refs}"
        return cls(
            finding_id=finding_id,
            source_question_id=verdict.question_id,
            verdict=verdict.verdict,
            evidence_summary=summary,
            contract_change=verdict.contract_change,
            absorbing_phase=verdict.absorbing_phase,
            phase5_input=phase5_input,
        )


@dataclass(frozen=True)
class ValidationStepRecord:
    """Single validation-step record for one of the 16 Validation Process steps.

    Attributes:
        step_number: Step number in 1..16.
        step_text: Non-empty step description.
        outcome: Closed outcome label.
        evidence: Non-empty evidence text.
        note: Optional note (used for step 1 gui-marker design).
    """

    step_number: int = 1
    step_text: str = ""
    outcome: Literal["PASS", "FAIL", "ENVIRONMENT_LIMITED", "DESIGN_RECORDED"] = "PASS"
    evidence: str = ""
    note: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.step_number, int) or isinstance(self.step_number, bool):
            raise ValueError("step_number must be an integer between 1 and 16")
        if not 1 <= self.step_number <= 16:
            raise ValueError("step_number must be an integer between 1 and 16")
        if self.outcome not in ("PASS", "FAIL", "ENVIRONMENT_LIMITED", "DESIGN_RECORDED"):
            raise ValueError(
                "outcome must be one of PASS, FAIL, ENVIRONMENT_LIMITED, DESIGN_RECORDED"
            )
        if not self.step_text or not self.step_text.strip():
            raise ValueError("step_text must be a non-empty string")
        if not self.evidence or not self.evidence.strip():
            raise ValueError("evidence must be a non-empty string")


__all__: list[str] = [
    "EvidenceBundle",
    "HostConfiguration",
    "SpikeFinding",
    "SpikeVerdict",
    "ValidationStepRecord",
    "VerdictLabel",
    "coerce_verdict_label",
    "format_verdict_line",
    "get_evidence_timestamp",
]
