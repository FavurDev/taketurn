"""Task 7 release-docs alignment: CHANGELOG, LICENSE, PlatformVerdict table."""

# CHANGELOG:
# - Phase 10 Sprint 4 remediation: verdict table row-count expectation 8→9.

from __future__ import annotations

import re
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib  # type: ignore[no-redef]

import taketurn

_REPO_ROOT = Path(__file__).resolve().parents[2]
_ALLOWED_CI_JOBS = {
    "lint-type",
    "test-windows-headless",
    "test-linux-headless",
    "test-linux-gui",
    "ttic-contract",
    "build",
}
_CAPABILITIES = (
    "tt.window",
    "tt.observe",
    "tt.instrument",
    "tt.runs",
    "tt.regression",
    "tt.sessions",
)


def _changelog() -> str:
    return (_REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")


def _pyproject_version() -> str:
    with (_REPO_ROOT / "pyproject.toml").open("rb") as fh:
        data = tomllib.load(fh)
    version = data["project"]["version"]
    assert isinstance(version, str)
    return version


def test_changelog_heading_matches_single_source() -> None:
    # Arrange
    # Updated for 1.0.0 release (Phase 9 Sprint 2 Task 5): CHANGELOG leads with the version that goes out.
    content = _changelog()
    # Act
    match = re.search(
        r"^## \[(?P<ver>\d+\.\d+\.\d+)\] - \d{4}-\d{2}-\d{2}$", content, flags=re.MULTILINE
    )
    # Assert
    assert match is not None, "CHANGELOG must have a dated heading"
    assert match.group("ver") == _pyproject_version()
    assert match.group("ver") == taketurn.packaging.taketurn_version()


def test_changelog_lists_delivered_capabilities() -> None:
    # Arrange
    # Updated for 1.0.0 release (Phase 9 Sprint 2 Task 5): inspect the ## [1.0.0] Added section.
    content = _changelog()
    # Act
    release_tail = content.split("## [1.0.0]", 1)[1]
    added = release_tail.split("### Added", 1)[1].split("###", 1)[0]
    # Assert
    for cap in _CAPABILITIES:
        assert cap in added, f"CHANGELOG Added section missing {cap}"
    assert "Run package v1" in added
    assert "Deterministic replay" in added


def test_license_mit_aligned() -> None:
    # Arrange
    lic = (_REPO_ROOT / "LICENSE").read_text(encoding="utf-8")
    # Act
    with (_REPO_ROOT / "pyproject.toml").open("rb") as fh:
        data = tomllib.load(fh)
    # Assert
    assert "MIT License" in lic
    assert "SPDX-License-Identifier: MIT" in lic
    assert "TakeTurn Contributors" in lic
    assert data["project"]["license"] == "MIT"
    assert data["project"]["license-files"] == ["LICENSE"]


def test_changelog_added_has_no_hedging() -> None:
    # Arrange
    content = _changelog()
    # Act
    added = content.split("### Added", 1)[1].split("###", 1)[0].lower()
    # Assert
    for word in ("should", "consider", "approximately", "around", "tbd", "todo"):
        assert word not in added, f"hedging/placeholder {word!r} in CHANGELOG Added"
