"""Deterministic generator for the committed Phase 7 mini RunPackage v1 fixtures.

Produces five fixture packages (six run directories) plus ``manifest.json``
through the real ``PackageBuilder`` + ``RunPackageWriter`` codec and the stdlib
``encode_png`` encoder. Fixed UTC timestamps and fixed RGBA32 pixel buffers
ensure byte-identical output across runs.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from taketurn.artifacts import StorageManager
from taketurn.sequence.evidence import RunPackageWriter
from taketurn.sequence.model import (
    EvidencePolicy,
    Interaction,
    Operation,
    RecordingPolicy,
    SequenceLimits,
)
from taketurn.sequence.package import PackageBuilder
from taketurn.sequence.results import SequenceResult, StepResult
from taketurn.window.models import CapturedImage
from taketurn.window.png import encode_png

FIXED_STARTED_UTC = "2026-12-21T00:00:00+00:00"
FIXED_ENDED_UTC = "2026-12-21T00:00:05+00:00"
IMAGE_WIDTH = 8
IMAGE_HEIGHT = 8
IMAGE_STRIDE = IMAGE_WIDTH * 4


@dataclass(frozen=True, slots=True)
class _StepSpec:
    """Declarative specification for one operation/step pair in a fixture run."""

    operation_id: str
    family: str
    verb: str
    args: tuple[tuple[str, Any], ...]
    status: Literal["ok", "failed"] = "ok"
    value: Any = None
    error_code: str | None = None
    rgba: tuple[int, int, int, int] | None = None


@dataclass(frozen=True, slots=True)
class _RunSpec:
    """Declarative specification for one fixture run directory."""

    run_id: str
    interaction_id: str
    session_id: str
    status: Literal["completed", "failed"]
    steps: tuple[_StepSpec, ...]
    primary_code: str | None = None


@dataclass(frozen=True, slots=True)
class _PackageSpec:
    """Declarative specification for one logical fixture package in manifest.json."""

    package_id: str
    status: Literal["completed", "failed"]
    runs: tuple[_RunSpec, ...]


FIXTURE_SPECS: tuple[_PackageSpec, ...] = (
    _PackageSpec(
        package_id="blackbox",
        status="completed",
        runs=(
            _RunSpec(
                run_id="run_0000000000a1",
                interaction_id="int_0000000000a1",
                session_id="ses_p7fix_0001",
                status="completed",
                steps=(
                    _StepSpec(
                        operation_id="op_0001",
                        family="observe",
                        verb="screenshot",
                        args=(("label", "frame_0"),),
                        rgba=(32, 64, 128, 255),
                    ),
                    _StepSpec(
                        operation_id="op_0002",
                        family="observe",
                        verb="screenshot",
                        args=(("label", "frame_1"),),
                        rgba=(64, 128, 192, 255),
                    ),
                ),
            ),
        ),
    ),
    _PackageSpec(
        package_id="instrumented",
        status="completed",
        runs=(
            _RunSpec(
                run_id="run_0000000000a2",
                interaction_id="int_0000000000a2",
                session_id="ses_p7fix_0002",
                status="completed",
                steps=(
                    _StepSpec(
                        operation_id="op_0001",
                        family="observe",
                        verb="screenshot",
                        args=(("label", "before_state"),),
                        rgba=(40, 140, 80, 255),
                    ),
                    _StepSpec(
                        operation_id="op_0002",
                        family="instrument",
                        verb="call",
                        args=(("name", "get_state"),),
                        value={"move": 3, "score": 120, "max": 64},
                    ),
                    _StepSpec(
                        operation_id="op_0003",
                        family="observe",
                        verb="screenshot",
                        args=(("label", "after_state"),),
                        rgba=(80, 180, 120, 255),
                    ),
                ),
            ),
        ),
    ),
    _PackageSpec(
        package_id="failed-tt137",
        status="failed",
        runs=(
            _RunSpec(
                run_id="run_0000000000a3",
                interaction_id="int_0000000000a3",
                session_id="ses_p7fix_0003",
                status="failed",
                primary_code="TT-137",
                steps=(
                    _StepSpec(
                        operation_id="op_0001",
                        family="observe",
                        verb="screenshot",
                        args=(("label", "pre_failure"),),
                        rgba=(180, 120, 40, 255),
                    ),
                    _StepSpec(
                        operation_id="op_0002",
                        family="instrument",
                        verb="call",
                        args=(("name", "get_state"),),
                        status="failed",
                        error_code="TT-137",
                    ),
                    _StepSpec(
                        operation_id="op_0003",
                        family="observe",
                        verb="screenshot",
                        args=(("label", "post_failure"),),
                        rgba=(200, 60, 60, 255),
                    ),
                ),
            ),
        ),
    ),
    _PackageSpec(
        package_id="two-run",
        status="completed",
        runs=(
            _RunSpec(
                run_id="run_0000000000a4",
                interaction_id="int_0000000000a4",
                session_id="ses_p7fix_0004",
                status="completed",
                steps=(
                    _StepSpec(
                        operation_id="op_0001",
                        family="observe",
                        verb="screenshot",
                        args=(("label", "run_a_frame"),),
                        rgba=(100, 80, 180, 255),
                    ),
                ),
            ),
            _RunSpec(
                run_id="run_0000000000a5",
                interaction_id="int_0000000000a5",
                session_id="ses_p7fix_0005",
                status="completed",
                steps=(
                    _StepSpec(
                        operation_id="op_0001",
                        family="observe",
                        verb="screenshot",
                        args=(("label", "run_b_frame"),),
                        rgba=(160, 100, 200, 255),
                    ),
                ),
            ),
        ),
    ),
    _PackageSpec(
        package_id="zero-screenshot",
        status="failed",
        runs=(
            _RunSpec(
                run_id="run_0000000000a6",
                interaction_id="int_0000000000a6",
                session_id="ses_p7fix_0006",
                status="failed",
                steps=(
                    _StepSpec(
                        operation_id="op_0001",
                        family="instrument",
                        verb="call",
                        args=(("name", "get_state"),),
                        status="failed",
                    ),
                ),
            ),
        ),
    ),
)


def _solid_png(rgba: tuple[int, int, int, int]) -> bytes:
    """Encode a deterministic 8x8 RGBA32 PNG filled with ``rgba``."""
    pixels = bytes(rgba) * (IMAGE_WIDTH * IMAGE_HEIGHT)
    image = CapturedImage(
        width=IMAGE_WIDTH,
        height=IMAGE_HEIGHT,
        stride=IMAGE_STRIDE,
        pixel_format="RGBA32",
        pixels=pixels,
        backend="fixture",
        captured_at_ms=0,
        cost_ms=0.0,
    )
    return encode_png(image)


def _write_run(storage: StorageManager, run_spec: _RunSpec) -> None:
    """Materialise one fixture run package and its observation PNGs."""
    operations = tuple(
        Operation(
            operation_id=step.operation_id,
            position=idx + 1,
            family=step.family,
            verb=step.verb,
            args=dict(step.args),
        )
        for idx, step in enumerate(run_spec.steps)
    )
    interaction = Interaction(
        interaction_id=run_spec.interaction_id,
        session_id=run_spec.session_id,  # type: ignore[arg-type]
        operations=operations,
        limits=SequenceLimits(),
        evidence=EvidencePolicy(retention="always"),
        recording=RecordingPolicy(),
    )

    step_results: list[StepResult] = []
    failing_op_id: str | None = None
    failing_idx: int | None = None
    for idx, step in enumerate(run_spec.steps):
        artifact_ref: str | None = None
        if step.family == "observe" and step.verb == "screenshot":
            artifact_ref = f"runs/{run_spec.run_id}/observations/{step.operation_id}.png"
        if step.status == "failed" and failing_op_id is None:
            failing_op_id = step.operation_id
            failing_idx = idx
        step_results.append(
            StepResult(
                operation_id=step.operation_id,
                index=idx,
                family=step.family,
                verb=step.verb,
                status=step.status,
                started_ms=idx * 100,
                ended_ms=idx * 100 + 50,
                value=step.value,
                artifact_ref=artifact_ref,
                error_code=step.error_code,
            )
        )

    result = SequenceResult(
        interaction_id=run_spec.interaction_id,
        run_id=run_spec.run_id,
        session_id=run_spec.session_id,  # type: ignore[arg-type]
        status=run_spec.status,
        steps=tuple(step_results),
        failing_operation_id=failing_op_id,
        failing_index=failing_idx,
    )
    package = PackageBuilder.build(
        interaction,
        result,
        FIXED_STARTED_UTC,
        primary_code=run_spec.primary_code,
        ended_utc=FIXED_ENDED_UTC,
    )
    RunPackageWriter(storage).write(package, EvidencePolicy(retention="always"))

    for step in run_spec.steps:
        if step.family == "observe" and step.verb == "screenshot" and step.rgba is not None:
            png_bytes = _solid_png(step.rgba)
            png_path = storage.resolve(
                f"runs/{run_spec.run_id}/observations/{step.operation_id}.png"
            )
            png_path.parent.mkdir(parents=True, exist_ok=True)
            png_path.write_bytes(png_bytes)


def build_fixtures(dest_root: Path) -> None:
    """Write all five Phase 7 fixture packages and ``manifest.json`` under ``dest_root``."""
    dest_root.mkdir(parents=True, exist_ok=True)
    storage = StorageManager(dest_root)
    manifest_packages: list[dict[str, Any]] = []
    for pkg_spec in FIXTURE_SPECS:
        for run_spec in pkg_spec.runs:
            _write_run(storage, run_spec)
        manifest_packages.append(
            {
                "id": pkg_spec.package_id,
                "run_ids": [run_spec.run_id for run_spec in pkg_spec.runs],
                "status": pkg_spec.status,
            }
        )
    manifest = {
        "schema": "phase7-fixtures/1",
        "packages": manifest_packages,
    }
    manifest_path = dest_root / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    """Regenerate the committed Phase 7 fixtures in ``tests/harness/fixtures/phase7``."""
    dest_root = Path(__file__).resolve().parents[2] / "harness" / "fixtures" / "phase7"
    build_fixtures(dest_root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
