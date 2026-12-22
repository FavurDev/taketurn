"""Headless unit tests for harness.regen and scripts.generate_regressions (Phase 5 Sprint 2 Task 3)."""

from __future__ import annotations

import ast
import difflib
from pathlib import Path
from types import SimpleNamespace

import pytest
from taketurn.regression import InstrumentTarget, WindowTarget

from harness.regen import RegenTransformError, repoint
from harness.secret_scan import detect_line
from scripts._regression_scenarios import SCENARIO_NAMES, scenario_for
from scripts.generate_regressions import build_expectations, build_targets

RAW_DIR = Path(__file__).resolve().parents[1] / "generated" / "raw"
BINDING_PREFIXES = (
    "    tt.window.attach(",
    "    tt.instrument.attach_mcp(",
)
FACTORY_COMMENT = "    # Factory target loaded by session create"


def _load_double_merge_raw() -> str:
    """Read the committed real raw generator output for double_merge."""
    return (RAW_DIR / "test_regress_double_merge.py.txt").read_text(encoding="utf-8")


def _extract_source_run_id(raw_source: str) -> str:
    """Extract the quoted SOURCE_RUN_ID literal from raw emitter source."""
    prefix = "SOURCE_RUN_ID: str = "
    for line in raw_source.splitlines():
        if line.startswith(prefix):
            raw_val = line[len(prefix) :].strip()
            if len(raw_val) >= 2 and raw_val[0] == raw_val[-1] and raw_val[0] in ("'", '"'):
                return raw_val[1:-1]
    raise AssertionError("SOURCE_RUN_ID line not found in raw fixture")


def test_repoint_preserves_step_lines_and_check_expectations_byte_identical() -> None:
    """T1: run_regression step lines and check_expectations body stay byte-identical (AC-2)."""
    # Arrange
    raw = _load_double_merge_raw()
    scenario = scenario_for("double_merge")

    # Act
    out = repoint(raw, scenario)

    # Assert
    raw_lines = raw.splitlines()
    out_lines = out.splitlines()

    raw_ix = next(
        i for i, line in enumerate(raw_lines) if line.startswith("    ix = tt.interact(session_id,")
    )
    raw_ret = next(
        i for i, line in enumerate(raw_lines) if line == "    return tt.execute(ix.run())"
    )
    out_ix = next(
        i for i, line in enumerate(out_lines) if line.startswith("    ix = tt.interact(session_id,")
    )
    out_ret = next(
        i for i, line in enumerate(out_lines) if line == "    return tt.execute(ix.run())"
    )
    assert out_lines[out_ix : out_ret + 1] == raw_lines[raw_ix : raw_ret + 1]

    raw_chk = raw_lines.index("def check_expectations(result: taketurn.SequenceResult) -> None:")
    raw_test = next(i for i, line in enumerate(raw_lines) if line.startswith("def test_"))
    out_chk = out_lines.index("def check_expectations(result: taketurn.SequenceResult) -> None:")
    out_test = next(i for i, line in enumerate(out_lines) if line.startswith("@pytest.mark.gui"))
    assert out_lines[out_chk:out_test] == raw_lines[raw_chk:raw_test]


def test_repoint_applies_only_edits_e1_to_e4() -> None:
    """T2: only edits E1-E4 differ between raw and re-pointed output (AC-2)."""
    # Arrange
    raw = _load_double_merge_raw()
    scenario = scenario_for("double_merge")
    raw_lines = raw.splitlines()
    raw_test_idx = next(i for i, line in enumerate(raw_lines) if line.startswith("def test_"))
    raw_test_region = set(raw_lines[raw_test_idx:])

    # Act
    out = repoint(raw, scenario)
    out_lines = out.splitlines()
    doc_end_idx = out_lines.index('"""')
    e1_lines = set(out_lines[: doc_end_idx + 1])
    out_wrapper_idx = out_lines.index("@pytest.mark.gui")
    e3_e4_wrapper_lines = set(out_lines[out_wrapper_idx:])
    diff = list(difflib.ndiff(raw_lines, out_lines))

    # Assert
    for entry in diff:
        if entry.startswith("- "):
            removed = entry[2:]
            is_binding = removed.startswith(BINDING_PREFIXES) or removed == FACTORY_COMMENT
            assert is_binding or removed in raw_test_region, f"Unexpected removed line: {removed!r}"
        elif entry.startswith("+ "):
            added = entry[2:]
            is_allowed = (
                added in e1_lines or added == "import pytest" or added in e3_e4_wrapper_lines
            )
            assert is_allowed, f"Unexpected added line: {added!r}"


def test_repoint_docstring_names_source_run_id_and_all_pointers() -> None:
    """T3: E1 docstring names SOURCE_RUN_ID, scenario, catches, and every selected pointer (AC-3)."""
    # Arrange
    raw = _load_double_merge_raw()
    scenario = scenario_for("double_merge")
    source_run_id = _extract_source_run_id(raw)

    # Act
    out = repoint(raw, scenario)
    doc = ast.get_docstring(ast.parse(out))

    # Assert
    assert doc is not None
    assert out.splitlines()[0].startswith('"""taketurn-regression-repoint:')
    assert source_run_id in doc
    assert scenario.name in doc
    assert scenario.catches in doc
    for assertion in scenario.assertions:
        assert f"step {assertion.step_index + 1} {assertion.pointer}" in doc


def test_repoint_is_idempotent() -> None:
    """T4: repoint(repoint(raw, scenario), scenario) == repoint(raw, scenario) (AC-2, AC-6)."""
    # Arrange
    raw = _load_double_merge_raw()
    scenario = scenario_for("double_merge")

    # Act
    once = repoint(raw, scenario)
    twice = repoint(once, scenario)

    # Assert
    assert twice == once


def test_repoint_raises_unexpected_shape_on_missing_ix_anchor(tmp_path: Path) -> None:
    """T5: missing ix anchor raises RegenTransformError('unexpected_shape') and writes no files (AC-6)."""
    # Arrange
    raw = _load_double_merge_raw()
    scenario = scenario_for("double_merge")
    broken = raw.replace(
        "    ix = tt.interact(session_id,", "    ix = tt.interact_renamed(session_id,", 1
    )
    before = set(tmp_path.iterdir())

    # Act
    with pytest.raises(RegenTransformError) as exc_info:
        repoint(broken, scenario)

    # Assert
    assert exc_info.value.reason == "unexpected_shape"
    assert set(tmp_path.iterdir()) == before


@pytest.mark.parametrize(
    "missing_line",
    [
        "# DO NOT EDIT BY HAND \u2014 regenerate via tt.regression.generate",
        "    return tt.execute(ix.run())",
        "def check_expectations(result: taketurn.SequenceResult) -> None:",
    ],
)
def test_repoint_raises_unexpected_shape_on_missing_structural_anchors(missing_line: str) -> None:
    """T6: missing header, return, or check_expectations anchor raises unexpected_shape (AC-6)."""
    # Arrange
    raw = _load_double_merge_raw()
    scenario = scenario_for("double_merge")
    broken = "\n".join(line for line in raw.splitlines() if line != missing_line) + "\n"

    # Act
    with pytest.raises(RegenTransformError) as exc_info:
        repoint(broken, scenario)

    # Assert
    assert exc_info.value.reason == "unexpected_shape"


def test_repoint_raises_binding_lines_unrecognised() -> None:
    """T7: unrecognised line in binding region raises RegenTransformError('binding_lines_unrecognised') (AC-6)."""
    # Arrange
    raw = _load_double_merge_raw()
    scenario = scenario_for("double_merge")
    run_header = (
        "def run_regression(tt: taketurn.TakeTurn, session_id: str) -> taketurn.SequenceResult:"
    )
    broken = raw.replace(run_header, f"{run_header}\n    tt.window.focus(session_id)", 1)

    # Act
    with pytest.raises(RegenTransformError) as exc_info:
        repoint(broken, scenario)

    # Assert
    assert exc_info.value.reason == "binding_lines_unrecognised"


def test_repoint_raises_test_function_missing() -> None:
    """T8: missing def test_ function raises RegenTransformError('test_function_missing') (AC-6)."""
    # Arrange
    raw = _load_double_merge_raw()
    scenario = scenario_for("double_merge")
    lines = raw.splitlines()
    test_idx = next(i for i, line in enumerate(lines) if line.startswith("def test_"))
    broken = "\n".join(lines[:test_idx]) + "\n"

    # Act
    with pytest.raises(RegenTransformError) as exc_info:
        repoint(broken, scenario)

    # Assert
    assert exc_info.value.reason == "test_function_missing"


def test_secret_scanner_finds_nothing_in_raw_or_repointed_outputs() -> None:
    """T9: secret scanner reports zero hits across all committed raw and re-pointed modules."""
    # Arrange
    raw_files = sorted(RAW_DIR.glob("*.py.txt"))
    assert len(raw_files) == len(SCENARIO_NAMES)
    by_module = {scenario_for(name).module: scenario_for(name) for name in SCENARIO_NAMES}

    # Act / Assert
    for raw_path in raw_files:
        module_stem = raw_path.name.removesuffix(".py.txt")
        scenario = by_module[module_stem]
        raw_text = raw_path.read_text(encoding="utf-8")
        out_text = repoint(raw_text, scenario)
        for label, text in (("raw", raw_text), ("repointed", out_text)):
            for lineno, line in enumerate(text.splitlines(), start=1):
                hits = detect_line(line, ())
                assert hits == [], f"Secret hit in {label} {raw_path.name}:{lineno}: {hits}"


def test_driver_build_expectations_and_build_targets() -> None:
    """T10: build_expectations and build_targets map scenario assertions and package bindings cleanly."""
    # Arrange
    scenario = scenario_for("double_merge")
    fake_package = SimpleNamespace(
        bindings=(SimpleNamespace(label="mcp"),),
        window_target=SimpleNamespace(target_key="win", title="Favur 2048", class_name=None),
    )

    # Act
    expectations = build_expectations(scenario)
    targets = build_targets(fake_package)

    # Assert
    assert len(expectations.items) == len(scenario.assertions)
    for item, assertion in zip(expectations.items, scenario.assertions, strict=True):
        assert item.step == assertion.step_index + 1
        assert item.pointer == f"/structured{assertion.pointer}"
        if isinstance(assertion.contains, str):
            assert item.contains == assertion.contains
        else:
            assert item.equals == assertion.equals

    instrument_targets = [t for t in targets if isinstance(t, InstrumentTarget)]
    window_targets = [t for t in targets if isinstance(t, WindowTarget)]
    assert len(instrument_targets) == 1
    assert instrument_targets[0].binding_ref == "mcp"
    assert instrument_targets[0].connection_name == "mcp"
    assert len(window_targets) == 1
    assert window_targets[0].binding_ref == "win"
    assert window_targets[0].title == "Favur 2048"
    assert window_targets[0].class_name is None
    assert window_targets[0].process_id is None
