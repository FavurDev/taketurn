"""Gauntlet 2431d1eb R4: changelog and README alignment tests."""

from __future__ import annotations

from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_changelog_adheres_to_keep_a_changelog() -> None:
    # Arrange
    path = _REPO_ROOT / "CHANGELOG.md"
    # Act
    content = path.read_text(encoding="utf-8")
    # Assert
    assert "# Changelog" in content
    assert "## [0.0.1]" in content
    assert "### Added" in content
    assert "### Changed" in content
    assert "### Fixed" in content


def test_readme_references_version_and_changelog() -> None:
    # Arrange
    path = _REPO_ROOT / "README.md"
    # Act
    content = path.read_text(encoding="utf-8")
    # Assert
    assert "0.0.1" in content, "README must cite version 0.0.1"
    assert "CHANGELOG" in content, "README must link CHANGELOG.md"
    assert "Semantic Versioning" in content or "SemVer" in content
