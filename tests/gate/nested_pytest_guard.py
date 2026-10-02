"""Nested-pytest guard (TD-604): AST scan forbidding child pytest processes."""

from __future__ import annotations

import ast
from pathlib import Path


def scan_source_for_nested_pytest(source: str) -> list[str]:
    """Scan source for nested-pytest launch patterns.

    Args:
        source: Python source text to audit.

    Returns:
        List of violation descriptions; empty when clean.
    """
    violations: list[str] = []
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    # Scope: direct in-test-suite launches of a child pytest process. Out of scope:
    # docs/examples mentioning pytest in prose, and collection-only introspection
    # (e.g. --collect-only argument assembly without execution) which spawns nothing.
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr in ("main", "console_main"):
                if isinstance(func.value, ast.Name) and func.value.id in ("pytest", "pytest_main"):
                    violations.append("Forbidden nested pytest invocation: pytest.main()")
            if isinstance(func, ast.Name) and func.id == "runpytest":
                violations.append("Forbidden nested pytest invocation: runpytest()")
            if (
                isinstance(func, ast.Attribute)
                and isinstance(func.value, ast.Name)
                and func.value.id == "runpytest"
            ):
                violations.append("Forbidden nested pytest invocation: runpytest()")
            if isinstance(func, ast.Attribute) and func.attr in (
                "run",
                "call",
                "Popen",
                "check_output",
                "check_call",
                "system",
            ):
                for arg in node.args:
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        lowered = arg.value.strip().lower()
                        if lowered.startswith("pytest") or "pytest" in lowered:
                            violations.append(f"Forbidden nested pytest subprocess: {arg.value!r}")
                    if isinstance(arg, ast.List):
                        for elt in arg.elts:
                            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                                lowered = elt.value.strip().lower()
                                if lowered == "pytest" or "pytest.main" in lowered:
                                    violations.append(
                                        f"Forbidden nested pytest subprocess: {elt.value!r}"
                                    )
                for kw in node.keywords:
                    if isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                        lowered = kw.value.value.strip().lower()
                        if "pytest" in lowered:
                            violations.append(
                                f"Forbidden nested pytest subprocess: {kw.value.value!r}"
                            )
    return violations


def scan_tree_for_nested_pytest(root: str = "tests/") -> list[str]:
    """Scan test tree for nested-pytest patterns.

    Args:
        root: Directory to walk for ``test_*.py`` files.

    Returns:
        Sorted violation descriptions with file prefixes.
    """
    found: list[str] = []
    for path in sorted(Path(root).rglob("test_*.py")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for item in scan_source_for_nested_pytest(text):
            found.append(f"{path.as_posix()}: {item}")
    return sorted(found)
