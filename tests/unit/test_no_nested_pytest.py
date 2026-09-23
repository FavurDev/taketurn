"""AST ban on nested pytest subprocesses (Phase 5 Sprint 2 Task 3, TEST 1)."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
TESTS_DIR = ROOT / "tests"


def _is_pytest_arg(node: ast.AST) -> bool:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return "pytest" in node.value
    if isinstance(node, ast.List | ast.Tuple):
        for elt in node.elts:
            if (
                isinstance(elt, ast.Constant)
                and isinstance(elt.value, str)
                and "pytest" in elt.value
            ):
                return True
    return False


def _call_name(node: ast.Call) -> str:
    func = node.func
    if isinstance(func, ast.Attribute):
        val = func.value
        if isinstance(val, ast.Name):
            return val.id + "." + func.attr
    if isinstance(func, ast.Name):
        return func.id
    return ""


def test_ast_forbids_nested_pytest_invocations() -> None:
    # Arrange
    violations: list[str] = []
    # Act
    for path in sorted(TESTS_DIR.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = _call_name(node)
            if name in (
                "subprocess.run",
                "subprocess.Popen",
                "subprocess.call",
                "subprocess.check_call",
                "subprocess.check_output",
                "os.system",
                "os.popen",
            ):
                if any(_is_pytest_arg(a) for a in node.args):
                    violations.append(
                        f"Forbidden child pytest subprocess in {path} line {node.lineno}"
                    )
                for kw in node.keywords:
                    if _is_pytest_arg(kw.value):
                        violations.append(
                            f"Forbidden child pytest subprocess in {path} line {node.lineno}"
                        )
                        break
            elif name == "pytest.main":
                violations.append(f"Forbidden pytest.main re-entry in {path} line {node.lineno}")
    # Assert
    assert violations == [], "Nested pytest invocations:\n" + "\n".join(violations)
