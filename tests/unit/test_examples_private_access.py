"""AST scan: examples must not use private attribute access (Phase 6 Sprint 1 Task 3).

Red phase: asserts zero _-prefixed attribute accesses on non-self objects
(dunder-exempt) across examples/**/*.py.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
EXAMPLES_DIR = ROOT / "examples"


def _collect_violations(path: Path) -> list[str]:
    """Collect private-attribute violations in one file."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    violations: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute):
            continue
        name = node.attr
        if not name.startswith("_") or (name.startswith("__") and name.endswith("__")):
            continue
        receiver = node.value
        if isinstance(receiver, ast.Name) and receiver.id in {"self", "cls"}:
            continue
        violations.append(f"{path.name}:{node.lineno}: private access .{name}")
    return violations


def test_examples_have_no_private_attribute_access() -> None:
    """Examples use only public facade surface (zero private accesses)."""
    # Arrange
    files = sorted(EXAMPLES_DIR.glob("*.py"))
    assert files, "no example files found"
    # Act
    violations: list[str] = []
    for path in files:
        violations.extend(_collect_violations(path))
    # Assert
    assert violations == [], "Private attribute access in examples:\n" + "\n".join(violations)


def test_workflow_9_private_access_explicit() -> None:
    """Workflow_9 complies when present; skips cleanly when absent (Wave 2)."""
    # Arrange
    target = EXAMPLES_DIR / "workflow_9_ttic_reference.py"
    # Act
    if not target.exists():
        pytest.skip("workflow_9_ttic_reference.py does not exist yet (Wave 2 deliverable)")
    violations = _collect_violations(target)
    # Assert
    assert violations == [], "Private attribute access in workflow_9:\n" + "\n".join(violations)


_SEVEN_WORKFLOWS = [
    "workflow_1_uninstrumented.py",
    "workflow_2_mcp.py",
    "workflow_3_ttic.py",
    "workflow_4_regression.py",
    "workflow_5_window.py",
    "workflow_6_sequence.py",
    "workflow_7_replay.py",
]


@pytest.mark.parametrize("workflow_filename", _SEVEN_WORKFLOWS)
def test_examples_private_access_all_seven(workflow_filename: str) -> None:
    # Arrange
    target = EXAMPLES_DIR / workflow_filename
    assert target.is_file(), f"missing example file: {workflow_filename}"
    # Act
    violations = _collect_violations(target)
    # Assert
    assert violations == [], f"Private access in {workflow_filename}:\n" + "\n".join(violations)
