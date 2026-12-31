"""Gauntlet 8c1aaf8e: changelog and README alignment tests."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
# tools/next_release.py raises it in every place at once
_VERSION = tomllib.loads((_REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"][
    "version"
]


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
    assert f"Version `{_VERSION}`" in content, f"README must cite version {_VERSION}"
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
    assert "## [1.0.0]" in content
    assert "## [0.0.1]" in content
    assert f"## [{_VERSION}]" in content
    compare = "https://github.com/FavurDev/taketurn/compare"
    assert f"[Unreleased]: {compare}/v{_VERSION}...HEAD" in content
    assert "[1.0.0]: https://github.com/FavurDev/taketurn/compare/v0.0.1...v1.0.0" in content
    assert "[0.0.1]: https://github.com/FavurDev/taketurn/releases/tag/v0.0.1" in content


def test_readme_base_library_mcp_is_optional_extra() -> None:
    # Arrange & Act
    content = (_REPO_ROOT / "README.md").read_text(encoding="utf-8")
    # Assert: AC-4/AC-10 line 40 must not claim MCP in base
    assert "taketurn[mcp]" in content, "README must identify MCP as optional extra taketurn[mcp]"
    assert "Base library (core window control, observation, sequences, MCP client)" not in content


def test_readme_see_also_links_index_and_api_pages() -> None:
    # Arrange & Act
    content = (_REPO_ROOT / "README.md").read_text(encoding="utf-8")
    # Assert: AC-10 See Also links
    assert "docs/index.md" in content, "README See Also must link docs/index.md"
    assert "docs/window.md" in content, "README See Also must link window API page"


def test_changelog_and_release_notes_dates_agree() -> None:
    # Arrange & Act
    changelog = (_REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    notes = (_REPO_ROOT / "docs" / "release-notes" / "v0.0.1.md").read_text(encoding="utf-8")
    # Assert: AC-4 both agree on 2026-10-05
    assert "2026-10-05" in changelog
    assert "2026-10-05" in notes, "release-notes date must agree with CHANGELOG on 2026-10-05"
    assert "2026-10-06" not in notes, "stale 2026-10-06 date must go"
    assert "taketurn[all]" in notes, "release-notes must list taketurn[all] extra"


def test_readme_has_install_and_yank_recovery() -> None:
    # Arrange
    # Updated for 1.0.0 release (Phase 9 Sprint 2 Task 5): README is now the 1.0.0 PyPI page
    # with `pip install taketurn` instead of the pre-release "not yet published" notice.
    path = _REPO_ROOT / "README.md"
    # Act
    content = path.read_text(encoding="utf-8")
    # Assert
    assert "pip install taketurn" in content
    assert "poetry install" in content
    assert "### Rollout, Rollback & Yank Recovery" in content
    assert "592" in content
    assert "pip install taketurn==<prior_version>" in content


def test_changelog_unreleased_has_no_duplicates() -> None:
    # Arrange
    content = (_REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    # Act
    unrel = re.split(r"\n## \[", content.split("## [Unreleased]")[1])[0]
    added = unrel.split("### Added")[1].split("###")[0] if "### Added" in unrel else ""
    # Assert: Unreleased must not duplicate 0.0.1 items. (Sprint 4 added
    # legitimate Unreleased/Added entries, so the old "- None." expectation
    # no longer holds; the duplicate guard below is the live intent.)
    assert "Window input runtime" not in added, "Unreleased must not duplicate 0.0.1 items"


def test_changelog_001_has_none_subsections() -> None:
    # Arrange
    content = (_REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    # Act
    section = content.split("## [0.0.1]")[1]
    # Assert
    for name in ("### Deprecated", "### Removed", "### Security"):
        assert name in section, f"0.0.1 must contain {name}"
        body = section.split(name)[1].split("###")[0].split("[")[0]
        assert "None" in body, f"{name} must state None"
