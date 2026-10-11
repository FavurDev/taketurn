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
    content = _changelog()
    # Act
    match = re.search(r"^## \[(?P<ver>\d+\.\d+\.\d+)\] - 2026-10-05$", content, flags=re.MULTILINE)
    # Assert
    assert match is not None, "CHANGELOG must keep heading ## [0.0.1] - 2026-10-05"
    assert match.group("ver") == "0.0.1"
    assert match.group("ver") == _pyproject_version()
    assert match.group("ver") == taketurn.get_library_version()


def test_changelog_lists_delivered_capabilities() -> None:
    # Arrange
    content = _changelog()
    # Act
    release_tail = content.split("## [0.0.1]", 1)[1]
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


def test_verdict_table_honest_and_complete() -> None:
    # Arrange
    path = _REPO_ROOT / "docs" / "platform" / "phase-10-linux-verdicts.md"
    # Act
    lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.startswith("|")]
    rows = [ln for ln in lines[2:] if "ENVIRONMENT_LIMITED" in ln or "PASS" in ln or "FAIL" in ln]
    # Assert
    assert len(rows) == 9, f"expected 9 verdict rows, got {len(rows)}"
    for row in rows:
        cells = [c.strip() for c in row.strip().strip("|").split("|")]
        assert len(cells) == 7, f"row must have 7 cells: {row}"
        assert cells[1] == "linux"
        assert cells[2] == "ENVIRONMENT_LIMITED", f"no Linux PASS allowed: {row}"
        assert cells[4].startswith("poetry run pytest") or cells[4].startswith("xvfb-run")
        assert cells[5] in _ALLOWED_CI_JOBS, f"unknown ci_job: {cells[5]}"
        assert cells[6].startswith("ENVIRONMENT_LIMITED:")
    assert "http" not in "\n".join(rows).lower().replace("xvfb", ""), "no CI URLs claimed"


def test_changelog_added_has_no_hedging() -> None:
    # Arrange
    content = _changelog()
    # Act
    added = content.split("### Added", 1)[1].split("###", 1)[0].lower()
    # Assert
    for word in ("should", "consider", "approximately", "around", "tbd", "todo"):
        assert word not in added, f"hedging/placeholder {word!r} in CHANGELOG Added"


def test_changelog_has_no_invented_dates() -> None:
    # Arrange
    content = _changelog()
    # Act
    dates = re.findall(r"\d{4}-\d{2}-\d{2}", content)
    # Assert
    assert dates == ["2026-10-05"], f"only date allowed is 2026-10-05, got {dates}"
