"""Phase 10 Sprint 3 Task 7: release docs (CHANGELOG/LICENSE/verdicts) verification."""

# CHANGELOG:
# - Phase 10 Sprint 3 remediation cycle 1 (commit 6755879): ruff-format only, no behavior change.

from __future__ import annotations

from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib  # type: ignore[no-redef]

_REPO_ROOT = Path(__file__).resolve().parents[2]
_PLANNED_CI_JOBS = frozenset({"test-linux-gui", "ttic-contract", "test-linux-headless", "build"})
_CAPABILITY_MARKERS = (
    "tt.window",
    "tt.observe",
    "tt.instrument",
    "tt.runs",
    "tt.regression",
    "tt.sessions",
)


def _pyproject_version() -> str:
    with (_REPO_ROOT / "pyproject.toml").open("rb") as fh:
        data = tomllib.load(fh)
    return str(data["project"]["version"])


def _verdict_rows() -> list[list[str]]:
    lines = (
        (_REPO_ROOT / "docs/platform/phase-10-linux-verdicts.md")
        .read_text(encoding="utf-8")
        .splitlines()
    )
    rows: list[list[str]] = []
    for line in lines:
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells[0] == "requirement_id":
            continue
        if set(cells) == {"---"} or all(set(c) <= {"-"} for c in cells):
            continue
        rows.append(cells)
    return rows


def test_rel01_changelog_heading_matches_pyproject() -> None:
    text = (_REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    version = _pyproject_version()
    assert version == "0.0.1"
    assert f"## [{version}]" in text


def test_rel02_changelog_covers_capability_set() -> None:
    text = (_REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    for marker in _CAPABILITY_MARKERS:
        assert marker in text, f"CHANGELOG missing capability marker {marker!r}"


def test_rel03_license_mit_spdx_aligned() -> None:
    content = (_REPO_ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "MIT License" in content
    assert "SPDX-License-Identifier: MIT" in content


def test_rel04_verdict_table_structure() -> None:
    rows = _verdict_rows()
    assert len(rows) == 8, f"expected 8 verdict rows, got {len(rows)}"
    for cells in rows:
        assert len(cells) == 7, f"expected 7 columns, got {cells!r}"
        assert cells[1] == "linux"
        assert cells[4] != ""


def test_rel05_verdict_zero_pass_honesty() -> None:
    rows = _verdict_rows()
    for cells in rows:
        assert cells[2] == "ENVIRONMENT_LIMITED", f"row {cells[0]!r} must not claim PASS"
    text = (_REPO_ROOT / "docs/platform/phase-10-linux-verdicts.md").read_text(encoding="utf-8")
    assert "No Linux item is reported PASS" in text


def test_rel06_verdict_reasons_qualified() -> None:
    rows = _verdict_rows()
    for cells in rows:
        assert cells[6].startswith("ENVIRONMENT_LIMITED:"), f"row {cells[0]!r} reason unqualified"


def test_rel07_verdict_rerun_commands() -> None:
    rows = _verdict_rows()
    for cells in rows:
        assert "pytest" in cells[4], f"row {cells[0]!r} rerun command missing pytest"


def test_rel08_verdict_ci_jobs_planned() -> None:
    rows = _verdict_rows()
    for cells in rows:
        assert cells[5] in _PLANNED_CI_JOBS, f"row {cells[0]!r} ci_job {cells[5]!r} not planned"
