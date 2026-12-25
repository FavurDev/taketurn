"""Package boundary and leftover-string audit tests (Phase 9 Sprint 2 Task 2).

Verifies that repository-only tooling modules have been moved out of
``src/taketurn`` and that no spike leftovers or ``Phase 1 evidence`` wording
remain in the shipped package tree.
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_PACKAGE_ROOT = REPO_ROOT / "src" / "taketurn"

FORBIDDEN_MODULE_FILENAMES: frozenset[str] = frozenset(
    {
        "release_integrity.py",
        "isolation.py",
        "lifecycle_engine.py",
        "lifecycle_models.py",
        "lifecycle_spec.py",
        "profiles.py",
    }
)


def _iter_package_python_files() -> list[Path]:
    """Return all ``.py`` files under ``src/taketurn`` in deterministic order."""
    return sorted(SRC_PACKAGE_ROOT.rglob("*.py"))


def test_no_repository_tooling_modules_in_package() -> None:
    """Repository-only tooling modules must not reside under ``src/taketurn``."""
    # Arrange
    py_files = _iter_package_python_files()

    # Act
    offending = [
        str(path.relative_to(REPO_ROOT))
        for path in py_files
        if path.name in FORBIDDEN_MODULE_FILENAMES
    ]

    # Assert
    assert offending == [], (
        f"Repository-only tooling modules still present in src/taketurn: {offending}"
    )


def test_no_spike_leftovers_in_package() -> None:
    """No module under ``src/taketurn`` may contain the string ``spike`` (case-insensitive)."""
    # Arrange
    py_files = _iter_package_python_files()

    # Act
    matches: list[str] = []
    for path in py_files:
        text = path.read_text(encoding="utf-8")
        for line_no, line in enumerate(text.splitlines(), start=1):
            if "spike" in line.lower():
                matches.append(f"{path.relative_to(REPO_ROOT)}:{line_no}: {line.strip()}")

    # Assert
    assert matches == [], "Found 'spike' leftover(s) in src/taketurn:\n" + "\n".join(matches)


def test_no_phase_1_evidence_wording_in_package() -> None:
    """No module under ``src/taketurn`` may contain ``Phase 1 evidence`` (case-insensitive)."""
    # Arrange
    py_files = _iter_package_python_files()

    # Act
    matches: list[str] = []
    for path in py_files:
        text = path.read_text(encoding="utf-8")
        for line_no, line in enumerate(text.splitlines(), start=1):
            if "phase 1 evidence" in line.lower():
                matches.append(f"{path.relative_to(REPO_ROOT)}:{line_no}: {line.strip()}")

    # Assert
    assert matches == [], (
        "Found 'Phase 1 evidence' wording in src/taketurn:\n" + "\n".join(matches)
    )
