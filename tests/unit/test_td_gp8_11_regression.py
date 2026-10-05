"""TD-GP8-11 regression suite (Phase 9 Sprint 1 Task 6, TDD red phase).

 TEST 1..7 per pseudocode TDD Test Structure. Headless, stdlib-only.
"""

# CHANGELOG:
# - Phase 9 Sprint 1 Task 6: Created TD-GP8-11 regression suite.
from __future__ import annotations

import ast
import importlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
SEQ_BUILDER = ROOT / "tests" / "unit" / "test_sequence_builder.py"
PKG_INIT = ROOT / "src" / "taketurn" / "__init__.py"
FACADES_DIR = ROOT / "src" / "taketurn" / "facades"

EXPECTED_REGRESSION_SYMBOLS: list[str] = [
    "Expectation",
    "ExpectationSet",
    "FactoryTarget",
    "GenerationResult",
    "InstrumentTarget",
    "ObservationExpectation",
    "RegressionGenerator",
    "StepStatusExpectation",
    "StructuredFieldExpectation",
    "TargetSpec",
    "WindowTarget",
    "failure_evidence",
    "generate_regression",
    "resolve_pointer",
    "run_regression",
]

FORBIDDEN_SYMBOLS: list[str] = [
    "load_factory",
    "FailureEvidenceRecorder",
    "FailureSummary",
    "_parse_bounds_value",
    "_bounds_to_dict",
]


def _is_dunder(name: str) -> bool:
    return name.startswith("__") and name.endswith("__")


def _collect_import_violations(source: str, label: str) -> list[str]:
    """Collect private window.target import violations from source text.

    Args:
        source: Python source text to scan.
        label: Label identifying the source in violation messages.

    Returns:
        Violation descriptions, empty when the source is clean.

    Raises:
        SyntaxError: If the source text cannot be parsed.
    """
    tree = ast.parse(source, filename=label)
    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level and not module:
                continue
            if "taketurn.window.target._" in module:
                violations.append(f"{label}:{node.lineno}: private module {module}")
            elif module == "taketurn.window.target":
                for alias in node.names:
                    if alias.name.startswith("_") and not _is_dunder(alias.name):
                        violations.append(f"{label}:{node.lineno}: private symbol {alias.name}")
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if "taketurn.window.target._" in alias.name:
                    violations.append(f"{label}:{node.lineno}: private module {alias.name}")
    return violations


def _violations_for_path(path: Path) -> list[str]:
    """Collect private-import violations from the source file at path.

    Args:
        path: Source file to read and scan.

    Returns:
        Violation descriptions, empty when the file is clean.

    Raises:
        FileNotFoundError: If the file at path does not exist.
        UnicodeDecodeError: If the file is not valid UTF-8.
    """
    return _collect_import_violations(path.read_text(encoding="utf-8"), path.name)


def test_1_no_private_import_in_sequence_builder() -> None:
    # Arrange
    # Act
    violations = _violations_for_path(SEQ_BUILDER)
    # Assert
    assert violations == [], "Private window.target imports:\n" + "\n".join(violations)


def test_2_scanner_detects_planted_private_import() -> None:
    # Arrange
    snippet_a = "from taketurn.window.target._session import WindowSessionTarget\n"
    snippet_b = "from taketurn.window.target import _parse_bounds_value\n"
    # Act
    viol_a = _collect_import_violations(snippet_a, "<planted-a>")
    viol_b = _collect_import_violations(snippet_b, "<planted-b>")
    # Assert
    assert len(viol_a) == 1
    assert len(viol_b) == 1


@pytest.mark.parametrize("symbol_name", EXPECTED_REGRESSION_SYMBOLS)
def test_3_public_regression_symbol_exported(symbol_name: str) -> None:
    # Arrange
    taketurn = importlib.import_module("taketurn")
    # Act
    obj = getattr(taketurn, symbol_name, None)
    # Assert
    assert symbol_name in taketurn.__all__, f"{symbol_name} missing from taketurn.__all__"
    assert obj is not None, f"{symbol_name} not importable from taketurn"


def test_3b_regression_callables_are_callable() -> None:
    # Arrange
    taketurn = importlib.import_module("taketurn")
    # Act
    names = [
        "generate_regression",
        "run_regression",
        "failure_evidence",
        "resolve_pointer",
        "RegressionGenerator",
    ]
    # Assert
    for name in names:
        assert callable(getattr(taketurn, name)), f"{name} not callable"


def test_4_unexported_and_private_symbols_absent() -> None:
    # Arrange
    taketurn = importlib.import_module("taketurn")
    # Act
    all_names: list[str] = list(taketurn.__all__)
    # Assert
    for forbidden in FORBIDDEN_SYMBOLS:
        assert forbidden not in all_names, f"{forbidden} must not be in taketurn.__all__"
    for exported in all_names:
        if exported == "__version__":
            continue
        assert not exported.startswith("_"), f"private name in __all__: {exported}"


def test_5_regression_facade_composition_root(tmp_path: Path) -> None:
    # Arrange
    from taketurn import TakeTurn
    from taketurn.facades.regression_facade import RegressionFacade

    tt = TakeTurn(storage_root=tmp_path)
    try:
        # Act
        facade = tt.regression
        # Assert
        assert isinstance(facade, RegressionFacade)
        assert callable(getattr(facade, "generate", None))
        assert callable(getattr(facade, "run_regression", None)) or callable(
            getattr(facade, "run", None)
        )
        assert hasattr(facade, "failure_evidence")
    finally:
        tt.shutdown()


def test_6_verify_close_absent_sites() -> None:
    # Arrange
    taketurn = importlib.import_module("taketurn")
    # Act
    has_parse = hasattr(taketurn, "_parse_bounds_value")
    has_bounds = hasattr(taketurn, "_bounds_to_dict")
    # Assert
    assert has_parse is False
    assert has_bounds is False


def test_7_no_private_imports_in_init_and_facades() -> None:
    # Arrange
    targets = [PKG_INIT, *sorted(FACADES_DIR.glob("*.py"))]
    assert targets, "no target files found"
    # Act
    violations: list[str] = []
    for path in targets:
        violations.extend(_violations_for_path(path))
    # Assert
    assert violations == [], "Private window.target imports:\n" + "\n".join(violations)
