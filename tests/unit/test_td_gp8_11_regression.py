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

    Flags absolute (``taketurn.window.target``) and relative
    (``..window.target``) private imports, including private submodules
    (``._``) and private imported symbols.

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
            is_relative_target = node.level > 0 and "window.target" in module
            is_absolute_target = module == "taketurn.window.target" or module.startswith(
                "taketurn.window.target."
            )
            if not (is_relative_target or is_absolute_target):
                continue
            if "._" in module:
                violations.append(f"{label}:{node.lineno}: private module {module}")
                continue
            if module.endswith("window.target"):
                for alias in node.names:
                    if alias.name.startswith("_") and not _is_dunder(alias.name):
                        violations.append(f"{label}:{node.lineno}: private symbol {alias.name}")
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if "taketurn.window.target._" in alias.name or "window.target._" in alias.name:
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


def test_8_window_public_helpers_identity_and_exports() -> None:
    # Arrange
    import taketurn.window as window_pkg
    import taketurn.window.target as target_pkg

    expected_all = [
        "OpDescriptor",
        "WindowSessionTarget",
        "dict_to_observation",
        "format_window_target_key",
        "parse_bounds_value",
        "parse_window_target_key",
    ]
    # Act
    actual_all: list[str] = list(window_pkg.__all__)
    # Assert
    assert actual_all == expected_all
    assert set(actual_all) == {
        "OpDescriptor",
        "WindowSessionTarget",
        "dict_to_observation",
        "format_window_target_key",
        "parse_bounds_value",
        "parse_window_target_key",
    }
    for symbol in actual_all:
        assert hasattr(window_pkg, symbol) is True
        assert not symbol.startswith("_")
    assert getattr(window_pkg, "WindowSessionTarget") is getattr(target_pkg, "WindowSessionTarget")
    assert getattr(window_pkg, "format_window_target_key") is getattr(
        target_pkg, "format_window_target_key"
    )
    assert getattr(window_pkg, "parse_window_target_key") is getattr(
        target_pkg, "parse_window_target_key"
    )
    assert getattr(window_pkg, "OpDescriptor") is getattr(window_pkg, "_OpDescriptor")
    assert getattr(window_pkg, "OpDescriptor") is getattr(target_pkg, "_OpDescriptor")
    assert getattr(window_pkg, "dict_to_observation") is getattr(window_pkg, "_dict_to_observation")
    assert getattr(window_pkg, "dict_to_observation") is getattr(target_pkg, "_dict_to_observation")
    assert getattr(window_pkg, "parse_bounds_value") is getattr(window_pkg, "_parse_bounds_value")
    assert getattr(window_pkg, "parse_bounds_value") is getattr(target_pkg, "_parse_bounds_value")
    assert getattr(window_pkg, "_OP_DESCRIPTORS") is getattr(target_pkg, "_OP_DESCRIPTORS")
    assert "_OpDescriptor" not in window_pkg.__all__
    assert "_dict_to_observation" not in window_pkg.__all__
    assert "_parse_bounds_value" not in window_pkg.__all__


def test_9_facades_scope_guard_detects_relative_and_absolute_private_imports() -> None:
    # Arrange
    snippet_1 = "from ..window.target import _dict_to_observation\n"
    snippet_2 = "from ..window.target._ops import _OpDescriptor\n"
    snippet_3 = "from taketurn.window.target._observation import _parse_bounds_value\n"
    snippet_4 = "from taketurn.window import WindowSessionTarget, OpDescriptor\n"
    # Act
    violations_1 = _collect_import_violations(snippet_1, "<synthetic_rel_sym>")
    violations_2 = _collect_import_violations(snippet_2, "<synthetic_rel_mod>")
    violations_3 = _collect_import_violations(snippet_3, "<synthetic_abs_mod>")
    violations_4 = _collect_import_violations(snippet_4, "<synthetic_clean>")
    # Assert
    assert len(violations_1) == 1
    assert "_dict_to_observation" in violations_1[0]
    assert len(violations_2) == 1
    assert "window.target._ops" in violations_2[0]
    assert len(violations_3) == 1
    assert "taketurn.window.target._observation" in violations_3[0]
    assert len(violations_4) == 0
