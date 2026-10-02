"""Red-phase AST test: examples report SequenceResult outcomes (AC-5). Headless."""

from __future__ import annotations

import ast
from pathlib import Path


def _source_text(name: str) -> str:
    # Arrange helper
    path = Path(__file__).parents[2] / "examples" / name
    return path.read_text(encoding="utf-8")


def _assert_example_reports_outcomes(name: str) -> None:
    # Arrange
    text = _source_text(name)
    # Act
    tree = ast.parse(text)
    dumped = ast.dump(tree)
    # Assert
    assert "status" in text
    assert "failing_operation_id" in text
    assert ".status" in dumped and "failing_operation_id" in dumped
    assert "for " in text and "step" in text.lower()


def test_examples_report_sequence_outcomes_workflow_5() -> None:
    # Arrange / Act / Assert
    _assert_example_reports_outcomes("workflow_5_window.py")


def test_examples_report_sequence_outcomes_workflow_6() -> None:
    # Arrange / Act / Assert
    _assert_example_reports_outcomes("workflow_6_sequence.py")
