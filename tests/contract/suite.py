"""TTIC contract suite data models (Phase 5 Sprint 3 Task 5)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast


@dataclass(frozen=True)
class StepOutcome:
    """Outcome of a single contract vector step.

    Args:
        step_id: Identifier matching the vector step id.
        status: PASS, FAIL, or SKIPPED.
        detail: Diagnostic text or discrepancy report.
    """

    step_id: str
    status: Literal["PASS", "FAIL", "SKIPPED"]
    detail: str | None = None


@dataclass(frozen=True)
class MatrixRow:
    """Language matrix row with ADR-402 construction-time validation.

    Args:
        language: Language identifier (e.g. "python").
        toolchain: Toolchain description (e.g. "python 3.13").
        verdict: PASS, FAIL, or ENVIRONMENT_LIMITED.
        steps: Recorded steps executed during the contract run.
        rerun_instructions: Mandatory when verdict is ENVIRONMENT_LIMITED.
        diagnostic: Failure details or limitation rationale.

    Raises:
        ValueError: If ENVIRONMENT_LIMITED lacks non-empty rerun_instructions,
            if PASS has no steps, or if PASS contains a non-PASS step.
    """

    language: str
    toolchain: str | None
    verdict: Literal["PASS", "FAIL", "ENVIRONMENT_LIMITED"]
    steps: tuple[StepOutcome, ...] = ()
    rerun_instructions: str | None = None
    diagnostic: str | None = None

    def __post_init__(self) -> None:
        if self.verdict == "ENVIRONMENT_LIMITED":
            if self.rerun_instructions is None or len(self.rerun_instructions.strip()) == 0:
                raise ValueError(
                    "MatrixRow with verdict ENVIRONMENT_LIMITED must provide "
                    "non-empty rerun_instructions"
                )
        if self.verdict == "PASS":
            if len(self.steps) == 0:
                raise ValueError("MatrixRow with verdict PASS must contain at least one step")
            if any(step.status != "PASS" for step in self.steps):
                raise ValueError("MatrixRow with verdict PASS cannot have non-PASS step outcomes")


def load_contract_vector(vector_path: str | Path | None = None) -> dict[str, Any]:
    """Load the language-neutral TTIC contract vector v1.

    Args:
        vector_path: Explicit vector path; defaults to ttic-vector-v1.json
            resolved relative to this module file.

    Returns:
        Parsed vector dictionary.
    """
    resolved = (
        Path(vector_path)
        if vector_path is not None
        else Path(__file__).parent / "ttic-vector-v1.json"
    )
    return cast("dict[str, Any]", json.loads(resolved.read_text(encoding="utf-8")))
