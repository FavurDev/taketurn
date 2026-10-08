"""TD-GP9-4 citation-presence scan unit test (Phase 10 Sprint 1 Task 8, red phase).

Stdlib-only (ast, re, pathlib) scanner verifying sprint-named files in
tests/regression/ carry a valid ``Citations:`` docstring block. Headless.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

CITATION_PATTERN = re.compile(
    r"(?i)Citations:\s*(TD-[A-Za-z0-9_-]+|Phase\s*\d+\s*Sprint\s*\d+\s*Task\s*\d+|P\d+S\d+(?:-T\d+)?)"
)

REGRESSION_DIR = Path(__file__).resolve().parent.parent / "regression"

_SELF_NAMES = frozenset({"test_citation_scan.py", "test_regression_citation_scan.py"})


def is_valid_citation(docstring: str | None) -> bool:
    """Check whether a module docstring carries a valid citation marker.

    Args:
        docstring: Module docstring text or None.

    Returns:
        True when CITATION_PATTERN matches, else False.
    """
    if not docstring:
        return False
    return CITATION_PATTERN.search(docstring) is not None


def scan_regression_citations(directory_path: Path) -> list[tuple[str, str]]:
    """Scan test_*.py files in a directory for citation markers.

    Args:
        directory_path: Directory containing candidate regression files.

    Returns:
        List of (filename, reason) violations; empty when all cited.
    """
    violations: list[tuple[str, str]] = []
    for file_path in sorted(directory_path.glob("test_*.py")):
        if file_path.name in _SELF_NAMES:
            continue
        try:
            source = file_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            violations.append((file_path.name, "File could not be read as UTF-8"))
            continue
        try:
            tree = ast.parse(source, filename=file_path.name)
        except SyntaxError:
            violations.append((file_path.name, "File failed AST syntax parsing"))
            continue
        docstring = ast.get_docstring(tree)
        if not docstring:
            violations.append((file_path.name, "Missing module docstring"))
            continue
        if not is_valid_citation(docstring):
            violations.append(
                (
                    file_path.name,
                    "Docstring lacks 'Citations:' line with valid TD-... or Phase/Sprint ID",
                )
            )
    return violations


find_uncited_regression_files = scan_regression_citations


def test_citation_scan_positive_all_regression_files_cited() -> None:
    # Arrange
    assert REGRESSION_DIR.is_dir(), f"missing regression dir: {REGRESSION_DIR}"
    # Act
    violations = scan_regression_citations(REGRESSION_DIR)
    # Assert
    assert violations == [], "Uncited regression files:\n" + "\n".join(
        f"{n}: {r}" for n, r in violations
    )


def test_citation_scan_negative_rejects_uncited_content(tmp_path: Path) -> None:
    # Arrange
    target = tmp_path / "test_uncited_sample.py"
    target.write_text(
        '"""A regression test with no citation marker.\n\nRegression scope: TT-999.\n"""\n\ndef test_dummy(): pass\n',
        encoding="utf-8",
    )
    # Act
    violations = scan_regression_citations(tmp_path)
    # Assert
    assert len(violations) == 1
    assert violations[0][0] == "test_uncited_sample.py"
    assert "Citations:" in violations[0][1]


def test_citation_scan_negative_rejects_file_with_malformed_citation_id(tmp_path: Path) -> None:
    # Arrange
    target = tmp_path / "test_empty_citation.py"
    target.write_text('"""Sample test with empty citation.\n\nCitations:\n"""\n', encoding="utf-8")
    # Act
    violations = scan_regression_citations(tmp_path)
    # Assert
    assert len(violations) == 1
    assert violations[0][0] == "test_empty_citation.py"


def test_citation_scan_empty_directory_handling(tmp_path: Path) -> None:
    # Arrange
    empty_dir = tmp_path / "empty_suite"
    empty_dir.mkdir()
    # Act
    violations = scan_regression_citations(empty_dir)
    # Assert
    assert violations == []


def test_citation_scan_ignores_non_test_files(tmp_path: Path) -> None:
    # Arrange
    (tmp_path / "helper_module.py").write_text('"""No citation here."""\n', encoding="utf-8")
    (tmp_path / "conftest.py").write_text('"""No citation here."""\n', encoding="utf-8")
    cited = tmp_path / "test_cited_sample.py"
    cited.write_text(
        '"""Sample.\n\nCitations: TD-GP8-11 (kwarg mismatch); protects against regression.\n"""\n',
        encoding="utf-8",
    )
    # Act
    violations = scan_regression_citations(tmp_path)
    # Assert
    assert violations == []
