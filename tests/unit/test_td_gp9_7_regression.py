"""TD-GP9-7 red-phase regression suite (Phase 10 Sprint 4 Task 6).

Headless, stdlib-only file-content assertions for CHANGELOG footer URLs,
per-version release notes scoping, and release conventions.

System:
    Documentation and release-convention regression coverage; no product
    code under test.

Dependencies:
    Standard library only (pathlib); reads CHANGELOG.md,
    docs/release-notes/v0.0.1.md, and docs/release-conventions.md.

Used-by:
    Pytest regression gate for TD-GP9-7 closure evidence.

Interface:
    Eight test functions asserting footer URL resolution, notes scoping,
    and convention-record content; no fixtures or helpers exported.
"""

from __future__ import annotations

from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_changelog_footer_urls_resolve_against_v0_0_1() -> None:
    # Arrange
    changelog_path = _REPO_ROOT / "CHANGELOG.md"
    # Act
    changelog_text = changelog_path.read_text(encoding="utf-8")
    # Assert — updated for 1.0.0 CHANGELOG rewrite (commit ea37cb3): Unreleased now compares against v1.0.0.
    assert (
        "[Unreleased]: https://github.com/FavurDev/taketurn/compare/v1.0.0...HEAD" in changelog_text
    )
    assert "[0.0.1]: https://github.com/FavurDev/taketurn/releases/tag/v0.0.1" in changelog_text


def test_changelog_footer_urls_syntax_and_targets() -> None:
    # Arrange
    changelog_path = _REPO_ROOT / "CHANGELOG.md"
    # Act — updated for 1.0.0 CHANGELOG rewrite (commit ea37cb3): footer now includes [1.0.0].
    lines = [line.strip() for line in changelog_path.read_text(encoding="utf-8").splitlines()]
    footer_lines = [
        line for line in lines if line.startswith(("[Unreleased]:", "[1.0.0]:", "[0.0.1]:"))
    ]
    # Assert
    assert len(footer_lines) == 3
    assert "https://github.com/FavurDev/taketurn/compare/v1.0.0...HEAD" in footer_lines[0]
    assert "https://github.com/FavurDev/taketurn/compare/v0.0.1...v1.0.0" in footer_lines[1]
    assert "https://github.com/FavurDev/taketurn/releases/tag/v0.0.1" in footer_lines[2]


def test_per_version_release_notes_v0_0_1_exists() -> None:
    # Arrange
    notes_path = _REPO_ROOT / "docs" / "release-notes" / "v0.0.1.md"
    # Act
    exists = notes_path.exists()
    size = notes_path.stat().st_size if exists else 0
    # Assert
    assert exists is True
    assert size > 100


def test_per_version_release_notes_v0_0_1_excludes_unreleased() -> None:
    # Arrange
    notes_path = _REPO_ROOT / "docs" / "release-notes" / "v0.0.1.md"
    # Act
    notes_text = notes_path.read_text(encoding="utf-8")
    # Assert
    assert "[Unreleased]" not in notes_text
    assert "unreleased" not in notes_text.lower()
    assert "compare/v0.0.1...HEAD" not in notes_text


def test_per_version_release_notes_v0_0_1_content_parity() -> None:
    # Arrange
    notes_path = _REPO_ROOT / "docs" / "release-notes" / "v0.0.1.md"
    changelog_path = _REPO_ROOT / "CHANGELOG.md"
    # Act
    notes_text = notes_path.read_text(encoding="utf-8")
    changelog_text = changelog_path.read_text(encoding="utf-8")
    # Assert
    assert "### Added" in notes_text
    assert "### Changed" in notes_text
    assert "### Fixed" in notes_text
    assert "TakeTurn public facade" in notes_text
    assert "AsyncRuntime" in notes_text
    assert changelog_text  # changelog source must be non-empty


def test_release_conventions_file_exists() -> None:
    # Arrange
    conventions_path = _REPO_ROOT / "docs" / "release-conventions.md"
    # Act
    exists = conventions_path.exists()
    # Assert
    assert exists is True


def test_release_conventions_policy_documented() -> None:
    # Arrange
    conventions_path = _REPO_ROOT / "docs" / "release-conventions.md"
    # Act
    text = conventions_path.read_text(encoding="utf-8")
    # Assert
    assert "# TakeTurn Release Conventions" in text
    assert "Tag Placement Policy" in text
    assert "AFTER the final commit" in text or "after the final commit" in text
    assert "gh release create" in text


def test_release_conventions_adjudication_documented() -> None:
    # Arrange
    conventions_path = _REPO_ROOT / "docs" / "release-conventions.md"
    # Act
    text = conventions_path.read_text(encoding="utf-8")
    # Assert
    assert "v0.0.1" in text
    assert "Sprint 3" in text or "sprint 3" in text
    assert "not retroactively re-cut" in text or "NOT retroactively re-cut" in text
