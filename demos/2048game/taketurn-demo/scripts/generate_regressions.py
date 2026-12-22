"""Regression generation driver CLI (Phase 5 Sprint 2 Task 3, ADR-504/ADR-505).

Reads recorded run IDs from ``docs/evidence/phase-5-sprint-2/regression-sources.json``,
loads each RunPackage via ``turn.runs.load``, generates raw pytest modules via
``turn.regression.generate`` into ``<storage_root>/regen-staging/<module>.py``,
saves the byte-exact raw output under ``tests/generated/raw/<module>.py.txt``,
applies ``harness.regen.repoint`` (E1-E4), writes ``tests/generated/<module>.py``,
and maintains ``tests/generated/EDITS.md``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import taketurn
from taketurn.errors import TakeTurnError
from taketurn.regression import (
    ExpectationSet,
    InstrumentTarget,
    StructuredFieldExpectation,
    WindowTarget,
)

from harness import TRANSFORM_VERSION, RegenTransformError, load_config, repoint
from scripts._regression_scenarios import SCENARIO_NAMES, RegressionScenario, scenario_for

DEMO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCES_PATH = (
    DEMO_ROOT / "docs" / "evidence" / "phase-5-sprint-2" / "regression-sources.json"
)
DEFAULT_GENERATED_DIR = DEMO_ROOT / "tests" / "generated"
EDITS_APPLIED = "E1, E2, E3, E4"


def _atomic_write_text(path: Path, text: str) -> None:
    """Write UTF-8 text with LF newlines atomically via tempfile + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write raw bytes atomically via tempfile + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def build_expectations(scenario: RegressionScenario) -> ExpectationSet:
    """Build a public :class:`ExpectationSet` from ``scenario.assertions``.

    Recorded MCP tool results wrap the game state under ``/structured`` inside
    ``step.value``, so scenario pointers relative to the state payload are
    mapped to ``/structured<pointer>`` for ``turn.regression.generate`` and
    runtime ``resolve_pointer(result.steps[i].value, ...)`` checks.
    """
    items: list[StructuredFieldExpectation] = []
    for assertion in scenario.assertions:
        pointer = (
            assertion.pointer
            if assertion.pointer.startswith("/structured/") or assertion.pointer == "/structured"
            else f"/structured{assertion.pointer}"
        )
        # StructuredFieldExpectation.step is 1-based (matching operations.json position).
        step_one_based = assertion.step_index + 1
        if isinstance(assertion.contains, str):
            items.append(
                StructuredFieldExpectation(
                    step=step_one_based,
                    pointer=pointer,
                    contains=assertion.contains,
                )
            )
        else:
            items.append(
                StructuredFieldExpectation(
                    step=step_one_based,
                    pointer=pointer,
                    equals=assertion.equals,
                )
            )
    return ExpectationSet(items=tuple(items))


def build_targets(package: Any) -> list[WindowTarget | InstrumentTarget]:
    """Map every recorded binding_ref in ``package`` to a WindowTarget or InstrumentTarget.

    Never copies ``process_id`` (volatile across launches).
    """
    targets: list[WindowTarget | InstrumentTarget] = []
    window_target = getattr(package, "window_target", None)
    if window_target is not None:
        targets.append(
            WindowTarget(
                binding_ref=window_target.target_key,
                title=window_target.title,
                class_name=window_target.class_name,
            )
        )
    for binding in getattr(package, "bindings", ()):
        targets.append(
            InstrumentTarget(
                binding_ref=binding.label,
                connection_name=binding.label,
            )
        )
    return targets


def _extract_generator_version(raw_text: str) -> str:
    """Read generator version from the emitted raw header."""
    header_prefix = "# taketurn-regression: version="
    for line in raw_text.splitlines()[:10]:
        if line.startswith(header_prefix):
            return line[len(header_prefix) :].strip()
    return "unknown"


def _render_edits_md(entries: list[dict[str, str]]) -> str:
    """Render ``tests/generated/EDITS.md`` with one entry per generated module."""
    lines = [
        "# Generated Regression Modules — Re-Pointing Audit Log",
        "",
        "Each module below was emitted by `turn.regression.generate(...)`, saved byte-exact under `raw/`,",
        "and transformed by `harness.regen.repoint` applying only edits E1–E4 (ADR-504).",
        "",
        "| Module | Source Run ID | Generator Version | Transform Version | Edits Applied |",
        "| --- | --- | --- | --- | --- |",
    ]
    for entry in entries:
        lines.append(
            f"| `{entry['module']}.py` | `{entry['source_run_id']}` | "
            f"`{entry['generator_version']}` | `{entry['transform_version']}` | "
            f"{entry['edits_applied']} |"
        )
    lines.append("")
    return "\n".join(lines)


def _load_sources_map(sources_path: Path) -> dict[str, dict[str, Any]]:
    """Load and validate ``regression-sources.json`` keyed by scenario name."""
    payload = json.loads(sources_path.read_text(encoding="utf-8"))
    if isinstance(payload, dict) and isinstance(payload.get("scenarios"), dict):
        return dict(payload["scenarios"])
    raise ValueError(f"Invalid regression-sources.json structure in {sources_path}")


def _build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser for ``generate_regressions``."""
    parser = argparse.ArgumentParser(
        prog="python -m scripts.generate_regressions",
        description="Generate and re-point TakeTurn regression modules from recorded sources.",
    )
    parser.add_argument(
        "--sources",
        type=Path,
        default=DEFAULT_SOURCES_PATH,
        help="Path to regression-sources.json.",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=DEFAULT_GENERATED_DIR,
        help="Output directory for generated modules, raw/, and EDITS.md.",
    )
    parser.add_argument(
        "--scenario",
        action="append",
        choices=SCENARIO_NAMES,
        help="Generate only the named scenario(s). Defaults to all three scenarios.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the regression generation driver and return a POSIX exit code."""
    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    selected = tuple(args.scenario) if args.scenario else SCENARIO_NAMES

    sources_map = _load_sources_map(args.sources)
    config = load_config()
    staging_dir = config.storage_root / "regen-staging"
    staging_dir.mkdir(parents=True, exist_ok=True)
    raw_dir = args.out_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    turn = taketurn.TakeTurn(storage_root=config.storage_root)
    edits_entries: list[dict[str, str]] = []
    try:
        for scenario_name in selected:
            scenario = scenario_for(scenario_name)
            source_entry = sources_map.get(scenario_name)
            if not isinstance(source_entry, dict) or not source_entry.get("run_id"):
                print(
                    f"ERROR: missing source run_id for scenario {scenario_name!r} in {args.sources}",
                    file=sys.stderr,
                )
                return 1
            source_run_id = str(source_entry["run_id"])

            try:
                package = turn.runs.load(source_run_id)
                expectations = build_expectations(scenario)
                targets = build_targets(package)
                staging_path = staging_dir / f"{scenario.module}.py"
                turn.regression.generate(
                    package,
                    expectations=expectations,
                    targets=targets,
                    output_path=staging_path,
                    session_mode="create",
                )
            except TakeTurnError as exc:
                code = getattr(exc, "code", "TT-ERR")
                print(
                    f"REFUSED scenario={scenario_name} source_run_id={source_run_id} [{code}] {exc}",
                    file=sys.stderr,
                )
                return 1

            raw_bytes = staging_path.read_bytes()
            raw_text = raw_bytes.decode("utf-8")
            try:
                repointed_text = repoint(raw_text, scenario)
            except RegenTransformError as exc:
                print(
                    f"TRANSFORM_ERROR scenario={scenario_name} reason={exc.reason}: {exc.detail}",
                    file=sys.stderr,
                )
                return 1

            _atomic_write_bytes(raw_dir / f"{scenario.module}.py.txt", raw_bytes)
            _atomic_write_text(args.out_dir / f"{scenario.module}.py", repointed_text)

            steps_count = len(getattr(package, "steps", ()))
            edits_entries.append(
                {
                    "module": scenario.module,
                    "source_run_id": source_run_id,
                    "generator_version": _extract_generator_version(raw_text),
                    "transform_version": TRANSFORM_VERSION,
                    "edits_applied": EDITS_APPLIED,
                }
            )
            print(
                f"GENERATED={scenario.module}.py "
                f"SOURCE_RUN_ID={source_run_id} "
                f"STEPS={steps_count} "
                f"EXPECTATIONS={len(expectations.items)}"
            )
    finally:
        turn.shutdown(timeout_s=5.0)

    _atomic_write_text(args.out_dir / "EDITS.md", _render_edits_md(edits_entries))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
