"""AST audit: examples import only the public taketurn surface (Phase 9 Sprint 3 Task 2).

Audit logic (PublicImportVisitor, dynamic public-surface derivation, and
check_example_imports) lives in this test module per the established
test_examples_private_access.py pattern. Public surface is derived at runtime
from taketurn.__all__ and submodule __all__ — no hardcoded export list.
"""

from __future__ import annotations

import ast
import importlib
from dataclasses import dataclass, field
from pathlib import Path

import pytest

import taketurn

ROOT = Path(__file__).resolve().parent.parent.parent
EXAMPLES_DIR = ROOT / "examples"


@dataclass
class ImportRecord:
    """One import statement extracted from source."""

    line: int
    module: str
    symbol: str | None
    level: int = 0


class PublicImportVisitor(ast.NodeVisitor):
    """Collect every Import / ImportFrom statement with line numbers."""

    def __init__(self) -> None:
        self.imports: list[ImportRecord] = []

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.imports.append(
                ImportRecord(line=node.lineno, module=alias.name, symbol=None, level=0)
            )
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        base = node.module or ""
        level = node.level or 0
        for alias in node.names:
            self.imports.append(
                ImportRecord(line=node.lineno, module=base, symbol=alias.name, level=level)
            )
        self.generic_visit(node)


def extract_imports(source_code: str) -> list[ImportRecord]:
    """Parse source and return all import records.

    Args:
        source_code: Python source text to parse.

    Returns:
        List of ImportRecord entries in source order.
    """
    tree = ast.parse(source_code)
    visitor = PublicImportVisitor()
    visitor.visit(tree)
    return visitor.imports


@dataclass
class PublicSurface:
    """Dynamically derived public surface of the taketurn package."""

    root_symbols: frozenset[str] = field(default_factory=frozenset)

    def is_import_allowed(
        self, module_name: str, symbol_name: str | None, level: int = 0
    ) -> tuple[bool, str]:
        if level > 0:
            return (False, f"Relative imports are not allowed in examples (level={level})")
        if not module_name:
            return (False, "Relative imports without module base are not allowed in examples")
        segments = module_name.split(".")
        if segments[0] in ("tests", "probes"):
            return (False, f"Import from forbidden internal test or probe package: {module_name}")
        if segments[0] == "taketurn":
            if any(seg.startswith("_") for seg in segments):
                return (False, f"Import from private taketurn submodule: {module_name}")
            if module_name == "taketurn":
                if symbol_name is None:
                    return (True, "")
                if symbol_name == "*":
                    return (False, "Wildcard imports are not allowed in examples")
                if symbol_name in self.root_symbols:
                    return (True, "")
                return (False, f"Symbol '{symbol_name}' is not exported in taketurn public surface")
            if symbol_name is not None:
                if symbol_name == "*":
                    return (False, "Wildcard imports are not allowed in examples")
                if symbol_name.startswith("_"):
                    return (False, f"Import of private symbol '{symbol_name}' from {module_name}")
                try:
                    mod = importlib.import_module(module_name)
                except ImportError as err:
                    return (False, f"Cannot import taketurn submodule '{module_name}': {err}")
                all_attr = getattr(mod, "__all__", None)
                if isinstance(all_attr, (list, tuple)):
                    if symbol_name not in all_attr:
                        return (False, f"Symbol '{symbol_name}' not in __all__ of {module_name}")
                elif symbol_name.startswith("_"):
                    return (False, f"Symbol '{symbol_name}' is private in {module_name}")
            return (True, "")
        if module_name == "__future__":
            return (True, "")
        if segments[0].startswith("_"):
            return (False, f"Import from private module: {module_name}")
        return (True, "")


def derive_public_surface() -> PublicSurface:
    """Introspect taketurn.__all__ (fallback: public dir() names).

    Args:
        None.

    Returns:
        PublicSurface built from the live taketurn exports.
    """
    all_attr = getattr(taketurn, "__all__", None)
    if all_attr is None:
        names = frozenset(n for n in dir(taketurn) if not n.startswith("_"))
    else:
        names = frozenset(all_attr)
    return PublicSurface(root_symbols=names)


def check_example_imports(source_text: str, filename: str = "<synthetic>") -> list[str]:
    """Parse source, validate each import, return violation descriptions.

    Args:
        source_text: Python source text to audit.
        filename: Label used in violation messages.

    Returns:
        List of violation descriptions, empty when clean.
    """
    records = extract_imports(source_text)
    surface = derive_public_surface()
    violations: list[str] = []
    for record in records:
        allowed, reason = surface.is_import_allowed(
            record.module, record.symbol, level=record.level
        )
        if not allowed:
            violations.append(f"{filename}:{record.line}: {reason}")
    return violations


def test_st_9_3_1_flags_private_symbol() -> None:
    # Arrange
    source = "from taketurn.window.target import _helper\n"
    # Act
    violations = check_example_imports(source, "synthetic_private_helper.py")
    # Assert
    assert len(violations) == 1
    assert "synthetic_private_helper.py:1" in violations[0]
    assert "_helper" in violations[0]
    assert "private" in violations[0].lower()


def test_st_9_3_2_flags_forbidden_test_module() -> None:
    # Arrange
    source = "from tests.fixtures import fake_target\n"
    # Act
    violations = check_example_imports(source, "synthetic_test_fixture.py")
    # Assert
    assert len(violations) == 1
    assert "tests.fixtures" in violations[0]


def test_st_9_3_2_flags_forbidden_probe_module() -> None:
    # Arrange
    source = "import probes.windows.capture_gdi as cap\n"
    # Act
    violations = check_example_imports(source, "synthetic_probe_module.py")
    # Assert
    assert len(violations) == 1
    assert "probes" in violations[0]


def test_st_9_3_2_flags_forbidden_modules() -> None:
    # Arrange
    source = "from tests.fixtures import fake_target\nimport probes.windows.capture_gdi as cap\n"
    # Act
    violations = check_example_imports(source, "synthetic_st932.py")
    # Assert
    assert len(violations) >= 2
    assert any("tests.fixtures" in m for m in violations)
    assert any("probes" in m for m in violations)


def test_st_9_3_3_accepts_public_import() -> None:
    # Arrange
    source = "from taketurn import TakeTurn, RuntimeConfig\n"
    # Act
    violations = check_example_imports(source, "synthetic_public_exports.py")
    # Assert
    assert violations == []


def test_st_9_3_3_accepts_stdlib_imports() -> None:
    # Arrange
    source = "import asyncio\nfrom pathlib import Path\nimport sys\n"
    # Act
    violations = check_example_imports(source, "synthetic_stdlib.py")
    # Assert
    assert violations == []


def test_mixed_aliases_flag_only_private() -> None:
    # Arrange
    source = "from taketurn import TakeTurn, _unexported_symbol\n"
    # Act
    violations = check_example_imports(source, "synthetic_mixed_aliases.py")
    # Assert
    assert len(violations) == 1
    assert "_unexported_symbol" in violations[0]
    assert not any("TakeTurn" in m for m in violations)


def test_td_609_fail_closed_on_unimportable_submodule() -> None:
    # Arrange
    source = "from taketurn.window.targt import helper\n"
    # Act
    violations = check_example_imports(source, "synthetic_typo_submodule.py")
    # Assert
    assert len(violations) == 1
    assert "synthetic_typo_submodule.py:1" in violations[0]
    assert "taketurn.window.targt" in violations[0]
    assert "Cannot import taketurn submodule" in violations[0]


def test_td_610_relative_import_level_flagged() -> None:
    # Arrange
    source = "from . import sibling\nfrom .mod import thing\n"
    # Act
    violations = check_example_imports(source, "synthetic_relative_imports.py")
    # Assert
    assert len(violations) == 2
    assert "synthetic_relative_imports.py:1" in violations[0]
    assert "Relative imports are not allowed in examples" in violations[0]
    assert "synthetic_relative_imports.py:2" in violations[1]
    assert "Relative imports are not allowed in examples" in violations[1]


def test_st_9_3_4_real_examples_clean() -> None:
    # Arrange
    files = sorted(EXAMPLES_DIR.glob("workflow_*.py"))
    assert len(files) >= 7, f"expected >=7 workflow files, found {len(files)}"
    names = {p.name for p in files}
    if "workflow_9_ttic_reference.py" not in names:
        print("workflow_9 not yet present (expected for Wave 1)")
    # Act
    all_violations: list[str] = []
    for path in files:
        text = path.read_text(encoding="utf-8")
        all_violations.extend(check_example_imports(text, path.name))
    # Assert
    assert all_violations == [], "Import violations in examples:\n" + "\n".join(all_violations)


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
def test_examples_public_imports_all_seven(workflow_filename: str) -> None:
    # Arrange
    path = EXAMPLES_DIR / workflow_filename
    assert path.is_file(), f"missing example file: {workflow_filename}"
    source_text = path.read_text(encoding="utf-8")
    # Act
    violations = check_example_imports(source_text, workflow_filename)
    # Assert
    assert violations == [], f"Import violations in {workflow_filename}:\n" + "\n".join(violations)
