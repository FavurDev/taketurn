"""TD register lint suite (Phase 6 Sprint 1 Task 1, red phase).

Validates the reconciled on-disk mirror docs/technical-debt.md:
heading hygiene, ID uniqueness, commit hashes on CLOSED rows, and
the Phase 6 Sprint 1 reconciliation table. Stdlib only.
"""

from __future__ import annotations

import re
from pathlib import Path

DOC_PATH = Path(__file__).resolve().parents[2] / "docs" / "technical-debt.md"

COMMIT_HASH_REGEX = re.compile(r"\b[0-9a-f]{7,40}\b", re.IGNORECASE)
TD_ID_REGEX = re.compile(r"\b(TD-\d+|MEDIUM-\d+|LOW-\d+)\b")
_STRAY_HEADING_REGEX = re.compile(r"^##\s*\|")
_SUMMARY_HEADING_REGEX = re.compile(r"^##\s+Summary\b")

RECON_SECTION = "## Phase 6 Sprint 1 Reconciliation"
RECON_COLUMNS = ["id", "content summary", "head evidence", "test", "disposition"]
RECON_IDS = ["TD-524", "TD-525", "TD-526", "TD-527", "TD-528", "TD-529"]


def parse_markdown_table_rows(markdown_text: str) -> list[dict[str, str]]:
    """Parse pipe tables with an 'id' header into row dicts."""
    rows_data: list[dict[str, str]] = []
    header_cols: list[str] = []
    for raw_line in markdown_text.splitlines():
        # Arrange/Act inline: trim and filter non-table lines.
        line = raw_line.strip()
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.split("|")]
        if cells and cells[0] == "":
            cells = cells[1:]
        if cells and cells[-1] == "":
            cells = cells[:-1]
        if not header_cols:
            if cells and cells[0].lower() == "id":
                header_cols = [cell.lower() for cell in cells]
            continue
        if cells and all(re.fullmatch(r"[:\-\s]+", cell) for cell in cells):
            continue
        if header_cols and len(cells) == len(header_cols):
            rows_data.append(dict(zip(header_cols, cells)))
    return rows_data


def find_stray_headings(markdown_text: str) -> list[str]:
    """Return lines that are stray '## |' pipe headings."""
    return [line for line in markdown_text.splitlines() if _STRAY_HEADING_REGEX.match(line.strip())]


def _detect_stray_pipe_headings(markdown_text: str) -> list[str]:
    """Checker alias used by negative-fixture tests."""
    return find_stray_headings(markdown_text)


def find_headings_by_pattern(markdown_text: str, pattern: str) -> list[str]:
    """Return stripped lines exactly matching the given heading text."""
    return [line.strip() for line in markdown_text.splitlines() if line.strip() == pattern]


def _find_duplicate_ids(ids: list[str]) -> list[str]:
    """Return sorted IDs occurring more than once."""
    return sorted({item for item in ids if ids.count(item) > 1})


def _row_has_commit_hash(row: dict[str, str]) -> bool:
    """Check CLOSED-row description+status+evidence cells for a commit hash."""
    combined = " ".join(
        row.get(key, "")
        for key in ("description", "status", "evidence", "disposition", "head evidence")
    )
    return COMMIT_HASH_REGEX.search(combined) is not None


def _read_doc() -> str:
    return DOC_PATH.read_text(encoding="utf-8")


def _recon_section_text(text: str) -> str:
    idx = text.find(RECON_SECTION)
    assert idx != -1, "missing '## Phase 6 Sprint 1 Reconciliation' section"
    return text[idx:]


def test_register_mirror_exists_and_readable() -> None:
    # Arrange
    target = DOC_PATH
    # Act
    assert target.is_file(), f"missing register mirror: {target}"
    text = target.read_text(encoding="utf-8")
    # Assert
    assert len(text) > 1000, f"register mirror too short: {len(text)} chars"


def test_no_stray_pipe_headings() -> None:
    # Arrange
    text = _read_doc()
    # Act
    strays = find_stray_headings(text)
    # Assert
    assert strays == [], f"stray pipe headings found: {strays}"


def test_summary_heading_appears_exactly_once() -> None:
    # Arrange
    text = _read_doc()
    # Act
    matches = [
        line.strip() for line in text.splitlines() if _SUMMARY_HEADING_REGEX.match(line.strip())
    ]
    # Assert
    assert len(matches) == 1, f"expected exactly one '## Summary', found {len(matches)}"


def test_td_006_appears_exactly_once() -> None:
    # Arrange
    text = _read_doc()
    # Act
    rows = parse_markdown_table_rows(text)
    td_006_rows = [row for row in rows if row.get("id") == "TD-006"]
    td_006_headings = [
        line for line in text.splitlines() if "TD-006" in line and line.strip().startswith("#")
    ]
    # Assert
    assert len(td_006_rows) == 1, f"expected one TD-006 row, found {len(td_006_rows)}"
    assert len(td_006_headings) <= 1, f"duplicate TD-006 headings: {td_006_headings}"


def test_td_headings_and_ids_are_unique() -> None:
    # Arrange
    text = _read_doc()
    # Act
    rows = parse_markdown_table_rows(text)
    ids = [row["id"] for row in rows if "id" in row]
    duplicates = _find_duplicate_ids(ids)
    headings = [line.strip() for line in text.splitlines() if line.strip().startswith("##")]
    dup_headings = _find_duplicate_ids(headings)
    # Assert
    assert duplicates == [], f"duplicate TD ids: {duplicates}"
    assert dup_headings == [], f"duplicate headings: {dup_headings}"


def test_closed_rows_carry_commit_hash() -> None:
    # Arrange
    text = _read_doc()
    # Act
    rows = parse_markdown_table_rows(text)
    closed_rows = [row for row in rows if "status" in row and "closed" in row["status"].lower()]
    # Assert
    assert closed_rows, "no CLOSED rows found"
    for row in closed_rows:
        assert _row_has_commit_hash(row), f"missing commit hash in closed row {row.get('id')}"


def test_phase6_sprint1_reconciliation_table_structure() -> None:
    # Arrange
    text = _read_doc()
    # Act
    section = _recon_section_text(text)
    rows = parse_markdown_table_rows(section)
    header_line = next((line for line in section.splitlines() if line.strip().startswith("|")), "")
    header_cells = [cell.strip().lower() for cell in header_line.strip().strip("|").split("|")]
    ids = [row.get("id", "") for row in rows]
    # Assert
    assert header_cells == RECON_COLUMNS, f"unexpected reconciliation columns: {header_cells}"
    for expected in RECON_IDS:
        assert expected in ids, f"missing reconciliation row {expected}"
    for row in rows:
        assert all(row.get(col, "") for col in RECON_COLUMNS), f"empty cell in row {row.get('id')}"


def test_negative_fixture_missing_hash_fails_checker() -> None:
    # Arrange
    bad_row = {
        "id": "TD-999",
        "status": "CLOSED (2026-09-24)",
        "description": "Resolved without hash",
    }
    # Act
    has_hash = _row_has_commit_hash(bad_row)
    # Assert
    assert has_hash is False


def test_negative_fixture_duplicate_id_fails_checker() -> None:
    # Arrange
    fixture_ids = ["TD-101", "TD-102", "TD-101"]
    # Act
    duplicates = _find_duplicate_ids(fixture_ids)
    # Assert
    assert duplicates == ["TD-101"]


def test_negative_fixture_stray_pipe_heading_fails_checker() -> None:
    # Arrange
    fixture_text = "## | ID | Component |\n| ID | Component |\n| TD-999 | test |"
    # Act
    strays = _detect_stray_pipe_headings(fixture_text)
    # Assert
    assert strays == ["## | ID | Component |"]
