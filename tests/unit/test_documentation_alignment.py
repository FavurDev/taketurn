"""Gauntlet 8c1aaf8e: changelog and README alignment tests."""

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


def test_changelog_has_unreleased_and_compare_links() -> None:
    # Arrange
    path = _REPO_ROOT / "CHANGELOG.md"
    # Act
    content = path.read_text(encoding="utf-8")
    # Assert
    assert "## [Unreleased]" in content
    assert "### Breaking Changes" in content
    assert "### Migration Guidance" in content
    assert "## [0.0.1]" in content
    assert "[Unreleased]: https://github.com/FavurDev/taketurn/compare/v0.0.1...HEAD" in content
    assert "[0.0.1]: https://github.com/FavurDev/taketurn/releases/tag/v0.0.1" in content


def test_readme_has_yank_recovery_and_pre_release_status() -> None:
    # Arrange
    path = _REPO_ROOT / "README.md"
    # Act
    content = path.read_text(encoding="utf-8")
    lowered = content.lower()
    # Assert
    assert "not yet published" in lowered or "not published" in lowered
    assert "public pypi" in lowered
    assert "poetry install" in content
    assert "### Rollout, Rollback & Yank Recovery" in content
    assert "592" in content
    assert "pip install taketurn==<prior_version>" in content
