"""Phase 10 Sprint 4 Task 7: release docs (CHANGELOG/LICENSE/verdicts) verification."""

from __future__ import annotations

import re
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib  # type: ignore[import-not-found,no-redef,unused-ignore]

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CI_YAML_PATH = _REPO_ROOT / ".github/workflows/ci.yml"
_CAPABILITY_MARKERS = (
    "tt.window",
    "tt.observe",
    "tt.instrument",
    "tt.runs",
    "tt.regression",
    "tt.sessions",
)
_BASE_REQUIREMENT_IDS = frozenset(
    {
        "window-input",
        "window-observe",
        "ttic-contract",
        "sequence-record",
        "run-package",
        "replay",
        "regression-gen",
        "packaging",
    }
)
_DEFERRED_IDS = (
    "TD-GP8-7",
    "TD-GP8-2",
    "TD-GP9-9",
    "TD-GP8-8",
    "TD-004",
    "TD-005",
    "TD-SP7S2-001",
)
_JOB_RE = re.compile(r"^[ ]{2}([A-Za-z0-9_-]+):")


def parse_ci_jobs(ci_yaml_path: Path) -> frozenset[str]:
    """Extract top-level job names from the ``jobs:`` block of a CI YAML file.

    Args:
        ci_yaml_path: Path to the GitHub Actions workflow YAML file.

    Returns:
        Frozenset of discovered job names.

    Raises:
        ValueError: If the ``jobs:`` block is missing or no jobs are found.
    """
    text = ci_yaml_path.read_text(encoding="utf-8")
    lines = text.splitlines()
    in_jobs = False
    jobs: set[str] = set()
    for line in lines:
        stripped = line.strip()
        if not in_jobs:
            if stripped == "jobs:":
                in_jobs = True
            continue
        if line and not line[0].isspace():
            break
        match = _JOB_RE.match(line)
        if match is not None:
            jobs.add(match.group(1))
    if not in_jobs:
        raise ValueError(f"missing 'jobs:' block in {ci_yaml_path}")
    if not jobs:
        raise ValueError(f"no jobs found in {ci_yaml_path}")
    return frozenset(jobs)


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
    # Arrange: load changelog and project version.
    text = (_REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    version = _pyproject_version()
    # Act: compare version constant (single unit under test: version pin).
    # Assert: exactly one observable outcome per assertion block.
    assert version == "0.0.1"
    assert f"## [{version}]" in text


def test_rel02_changelog_covers_capability_set() -> None:
    # Arrange: load changelog text.
    text = (_REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    # Act: scan for capability markers (single scan outcome).
    # Assert: every marker present.
    for marker in _CAPABILITY_MARKERS:
        assert marker in text, f"CHANGELOG missing capability marker {marker!r}"


def test_rel03_license_mit_spdx_aligned() -> None:
    # Arrange: load license text.
    content = (_REPO_ROOT / "LICENSE").read_text(encoding="utf-8")
    # Act: inspect license identifiers (single inspection).
    # Assert: MIT identifiers present.
    assert "MIT License" in content
    assert "SPDX-License-Identifier: MIT" in content


def test_rel04_verdict_table_structure() -> None:
    # Arrange: parse verdict rows.
    rows = _verdict_rows()
    # Act: collect requirement ids (single parse outcome).
    ids = {cells[0] for cells in rows}
    # Assert: exactly 9 rows with 7 non-empty columns incl workflow-5-window.
    assert len(rows) == 9, f"expected 9 verdict rows, got {len(rows)}"
    assert "workflow-5-window" in ids, "missing workflow-5-window row"
    assert _BASE_REQUIREMENT_IDS <= ids, f"missing base ids: {_BASE_REQUIREMENT_IDS - ids}"
    for cells in rows:
        assert len(cells) == 7, f"expected 7 columns, got {cells!r}"
        assert cells[1] == "linux", f"row {cells[0]!r} platform must be linux"
        assert all(cell != "" for cell in cells), f"row {cells[0]!r} has empty cell"


def test_rel05_verdict_zero_pass_honesty() -> None:
    # Arrange: parse rows and load preamble.
    rows = _verdict_rows()
    text = (_REPO_ROOT / "docs/platform/phase-10-linux-verdicts.md").read_text(encoding="utf-8")
    # Act: collect verdicts (single collection).
    verdicts = [cells[2] for cells in rows]
    # Assert: all ENVIRONMENT_LIMITED, zero PASS, honesty statement citing C-13.
    for cells in rows:
        assert cells[2] == "ENVIRONMENT_LIMITED", f"row {cells[0]!r} must not claim PASS"
    assert "PASS" not in verdicts, "zero PASS claims required"
    assert "No Linux item is reported PASS" in text
    assert "C-13" in text


def test_rel06_verdict_reasons_qualified() -> None:
    # Arrange: parse verdict rows.
    rows = _verdict_rows()
    # Act: collect reasons (single collection).
    # Assert: every reason qualified with ENVIRONMENT_LIMITED: prefix.
    for cells in rows:
        assert cells[6].startswith("ENVIRONMENT_LIMITED:"), f"row {cells[0]!r} reason unqualified"


def test_rel07_verdict_rerun_commands() -> None:
    # Arrange: parse verdict rows.
    rows = _verdict_rows()
    # Act: collect rerun commands (single collection).
    # Assert: every rerun command non-empty and containing pytest.
    for cells in rows:
        assert cells[4] != "", f"row {cells[0]!r} rerun command empty"
        assert "pytest" in cells[4], f"row {cells[0]!r} rerun command missing pytest"


def test_rel08_verdict_ci_jobs_planned() -> None:
    # Arrange: parse rows and discover CI jobs dynamically.
    rows = _verdict_rows()
    discovered = parse_ci_jobs(_CI_YAML_PATH)
    # Act: collect row ci_jobs (single collection).
    # Assert: every row ci_job is in the discovered set.
    assert len(discovered) > 0, "discovered CI job set must be non-empty"
    for cells in rows:
        assert cells[5] in discovered, f"row {cells[0]!r} ci_job {cells[5]!r} not in ci.yml"


def test_rel09_platform_doc_consistency() -> None:
    # Arrange: load platform matrix and verdict doc.
    platform = (_REPO_ROOT / "docs/platform.md").read_text(encoding="utf-8")
    verdicts = (_REPO_ROOT / "docs/platform/phase-10-linux-verdicts.md").read_text(encoding="utf-8")
    # Act: inspect consistency claims (single inspection).
    # Assert: honest Linux status, cross-reference, no contradictory PASS.
    assert "ENVIRONMENT_LIMITED" in platform, "platform.md must state ENVIRONMENT_LIMITED for Linux"
    assert "Limited" in platform, "platform.md must state Limited for Wayland"
    assert "phase-10-linux-verdicts.md" in platform, "platform.md must cross-reference verdicts doc"
    assert "No Linux item is reported PASS" in verdicts
    assert "Linux PASS" not in platform, "platform.md must not claim a Linux PASS"


def test_rel10_deferred_debt_restatements() -> None:
    # Arrange: load technical-debt register.
    text = (_REPO_ROOT / "docs/technical-debt.md").read_text(encoding="utf-8")
    # Act: locate restatement section (single lookup).
    # Assert: section exists and all 7 deferred items restated with post-v1.
    assert "Phase 10 Sprint 4 Deferred Technical Debt Restatement" in text
    section = text.split("Phase 10 Sprint 4 Deferred Technical Debt Restatement", 1)[1]
    for debt_id in _DEFERRED_IDS:
        assert debt_id in section, f"restatement missing {debt_id}"
    assert section.count("post-v1") >= 7, "each deferred item needs a post-v1 target"
