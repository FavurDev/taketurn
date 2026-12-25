"""Public API reference and export-surface tests (Phase 9 Sprint 2 Task 2).

Verifies that ``taketurn``, ``taketurn.errors``, and ``taketurn.media`` define
``__all__``, resolve every exported name, document every exported callable and
class, and list every exported name in ``docs/api.md``.
"""

from __future__ import annotations

import inspect
import re
from pathlib import Path
from types import ModuleType

import pytest

import taketurn
import taketurn.errors
import taketurn.media

REPO_ROOT = Path(__file__).resolve().parents[2]
API_DOC_PATH = REPO_ROOT / "docs" / "api.md"

PUBLIC_MODULES: list[tuple[str, ModuleType]] = [
    ("taketurn", taketurn),
    ("taketurn.errors", taketurn.errors),
    ("taketurn.media", taketurn.media),
]


def _public_exception_names(module: ModuleType) -> set[str]:
    """Return all public BaseException subclass names defined in ``module``."""
    return {
        name
        for name, obj in inspect.getmembers(module, inspect.isclass)
        if not name.startswith("_")
        and issubclass(obj, BaseException)
        and obj.__module__ == module.__name__
    }


def test_errors_all_equals_public_exception_classes() -> None:
    """``taketurn.errors.__all__`` must exist and match its public exception classes."""
    # Arrange
    expected = _public_exception_names(taketurn.errors)

    # Act
    actual_all: list[str] | None = getattr(taketurn.errors, "__all__", None)

    # Assert
    assert actual_all is not None, "taketurn.errors must define __all__"
    assert set(actual_all) == expected, (
        f"taketurn.errors.__all__ mismatch: "
        f"missing={sorted(expected - set(actual_all))}, "
        f"extra={sorted(set(actual_all) - expected)}"
    )


@pytest.mark.parametrize(("module_name", "module"), PUBLIC_MODULES)
def test_all_exported_names_resolve(module_name: str, module: ModuleType) -> None:
    """Every name in ``__all__`` must resolve to an attribute on its module."""
    # Arrange
    exported: list[str] | None = getattr(module, "__all__", None)

    # Act & Assert
    assert exported is not None, f"{module_name} must define __all__"
    assert len(exported) > 0, f"{module_name}.__all__ must not be empty"
    missing = [name for name in exported if not hasattr(module, name)]
    assert missing == [], f"{module_name}.__all__ contains unresolved names: {missing}"


@pytest.mark.parametrize(("module_name", "module"), PUBLIC_MODULES)
def test_exported_callables_and_classes_have_docstrings(
    module_name: str,
    module: ModuleType,
) -> None:
    """Every exported callable or class in ``__all__`` must have a non-empty docstring."""
    # Arrange
    exported: list[str] | None = getattr(module, "__all__", None)
    assert exported is not None, f"{module_name} must define __all__"

    # Act
    undocumented: list[str] = []
    for name in exported:
        obj = getattr(module, name)
        if (inspect.isclass(obj) or callable(obj)) and not inspect.getdoc(obj):
            undocumented.append(name)

    # Assert
    assert (
        undocumented == []
    ), f"{module_name} exports callables/classes without docstrings: {undocumented}"


@pytest.mark.parametrize(("module_name", "module"), PUBLIC_MODULES)
def test_all_exported_names_appear_in_api_reference(
    module_name: str,
    module: ModuleType,
) -> None:
    """Every name in ``__all__`` must be documented in ``docs/api.md``."""
    # Arrange
    assert API_DOC_PATH.is_file(), f"Public API reference missing: {API_DOC_PATH}"
    exported: list[str] | None = getattr(module, "__all__", None)
    assert exported is not None, f"{module_name} must define __all__"
    doc_text = API_DOC_PATH.read_text(encoding="utf-8")

    # Act
    missing_from_doc = [
        name for name in exported if not re.search(rf"\b{re.escape(name)}\b", doc_text)
    ]

    # Assert
    assert (
        missing_from_doc == []
    ), f"{module_name} exported names missing from {API_DOC_PATH.name}: {missing_from_doc}"


def test_api_reference_error_codes_match_source() -> None:
    """Every TT-xxx code in ``docs/api.md`` matches the exception class's ``.code`` attribute."""
    # Arrange
    doc_text = API_DOC_PATH.read_text(encoding="utf-8")
    row_pattern = re.compile(r"^\|\s*`([^`]+)`\s*\|\s*[^|]+\|\s*[^|]+\|\s*([^|]+)\|")
    code_pattern = re.compile(r"\bTT-\d{3}\b")
    expected_names = set(taketurn.errors.__all__)

    # Act
    seen_in_errors_section: set[str] = set()
    in_errors_section = False
    mismatches: list[str] = []

    for line in doc_text.splitlines():
        if line.startswith("## "):
            in_errors_section = "taketurn.errors" in line
            continue
        match = row_pattern.match(line)
        if not match:
            continue
        name, summary = match.group(1), match.group(2)
        if name not in expected_names:
            continue
        expected_code: str = getattr(taketurn.errors, name).code
        found_codes = code_pattern.findall(summary)
        if in_errors_section:
            seen_in_errors_section.add(name)
            if found_codes != [expected_code]:
                mismatches.append(
                    f"taketurn.errors:{name} expected [{expected_code}], got {found_codes}"
                )
        elif found_codes and found_codes != [expected_code]:
            mismatches.append(f"taketurn:{name} expected [{expected_code}], got {found_codes}")

    # Assert
    missing = sorted(expected_names - seen_in_errors_section)
    assert not missing, f"docs/api.md taketurn.errors section missing exceptions: {missing}"
    assert not mismatches, "docs/api.md TT code mismatches:\n" + "\n".join(mismatches)
