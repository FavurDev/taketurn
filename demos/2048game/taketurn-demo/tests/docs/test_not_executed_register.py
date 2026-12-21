"""Not-executed register cross-check tests (Phase 7 Sprint 3 Task 1, SOW:P7.6)."""

from __future__ import annotations

from dataclasses import dataclass

from tests.docs.test_integration_guide_commands import (
    block_id,
    command_blocks,
    demo_root,
    extract_code_blocks,
    guide_path,
    normalize_block,
    not_executed_reason,
)

CATEGORIES: tuple[str, ...] = (
    "over-cap",
    "linux-unavailable",
    "install",
    "expected-red-patch",
    "expected-nonzero-teaching",
)
REGISTER_HEADING = "Commands not executed live"
REGISTER_COLUMNS: tuple[str, ...] = ("Block", "Section", "Reason", "Category")
GUIDE_REL = "demos/2048game/taketurn-demo/docs/integration-guide.md"
README_REL = "demos/2048game/taketurn-demo/README.md"
_PWSH_LANGS = frozenset({"powershell", "pwsh", "ps1"})


@dataclass(frozen=True)
class RegisterRow:
    """One parsed row from the ``## Commands not executed live`` table."""

    block: str
    section: str
    reason: str
    category: str


def _parse_table_cells(line: str) -> list[str]:
    """Split a Markdown table row into stripped cell strings."""
    trimmed = line.strip().removeprefix("|").removesuffix("|")
    return [cell.strip() for cell in trimmed.split("|")]


def parse_register(guide_text: str) -> list[RegisterRow]:
    """Parse the ``## Commands not executed live`` register table from *guide_text*.

    Args:
        guide_text: Full Markdown text of the integration guide.

    Returns:
        List of parsed :class:`RegisterRow` entries, or an empty list if the
        register heading or table is absent.
    """
    in_fence = False
    in_section = False
    section_lines: list[str] = []

    for raw in guide_text.splitlines():
        stripped = raw.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if stripped.startswith("## "):
            heading_text = stripped[3:].strip()
            if heading_text == REGISTER_HEADING:
                in_section = True
                continue
            if in_section:
                break
        if in_section:
            section_lines.append(raw)

    if not section_lines:
        return []

    rows: list[RegisterRow] = []
    header_found = False
    separator_skipped = False

    for raw in section_lines:
        stripped = raw.strip()
        if not stripped.startswith("|"):
            if header_found and separator_skipped:
                break
            continue
        cells = _parse_table_cells(stripped)
        if not header_found:
            if tuple(cells) == REGISTER_COLUMNS:
                header_found = True
            continue
        if not separator_skipped:
            separator_skipped = True
            continue
        if len(cells) != 4:
            block_val = cells[0] if cells else "<malformed>"
            section_val = cells[1] if len(cells) > 1 else ""
            rows.append(RegisterRow(block=block_val, section=section_val, reason="", category=""))
            continue
        rows.append(
            RegisterRow(
                block=cells[0].strip("`"),
                section=cells[1],
                reason=cells[2],
                category=cells[3].strip("`"),
            )
        )

    return rows


def non_executed_pwsh_blocks(md_text: str, file_rel: str) -> list[tuple[str, str]]:
    """Return ``(block_id, file_rel)`` for every ``# NOT_EXECUTED:`` PowerShell block.

    Args:
        md_text: Full Markdown text of the document.
        file_rel: Repository-relative path of the document.

    Returns:
        List of ``(block_id, file_rel)`` pairs in document order.
    """
    results: list[tuple[str, str]] = []
    for block in extract_code_blocks(md_text):
        if block.language not in _PWSH_LANGS:
            continue
        if not_executed_reason(block) is not None:
            results.append((block_id(block), file_rel))
    return results


def _posix_block_keys(md_text: str, file_rel: str) -> set[tuple[str, str]]:
    """Return ``(block_id, file_rel)`` for every fenced ``bash`` block in *md_text*."""
    return {(block_id(block), file_rel) for block in extract_code_blocks(md_text) if block.language == "bash"}


def row_key(row: RegisterRow) -> tuple[str, str]:
    """Extract ``(block_id, file_rel)`` from a :class:`RegisterRow`."""
    section_text = row.section.strip()
    for sep in (" — ", " -- "):
        if sep in section_text:
            section_text = section_text.split(sep, 1)[0]
            break
    file_part = section_text.strip().strip("`")
    return (row.block.strip().strip("`"), file_part)


def cross_check(guide_text: str, readme_text: str) -> list[str]:
    """Compare register rows against non-executed PowerShell blocks across both files.

    Args:
        guide_text: Full Markdown text of ``docs/integration-guide.md``.
        readme_text: Full Markdown text of ``demos/2048game/taketurn-demo/README.md``.

    Returns:
        List of human-readable drift messages naming the offending block ID and file.
        An empty list indicates zero drift.
    """
    rows = parse_register(guide_text)
    blocks = non_executed_pwsh_blocks(guide_text, GUIDE_REL) + non_executed_pwsh_blocks(
        readme_text,
        README_REL,
    )
    posix_keys = _posix_block_keys(guide_text, GUIDE_REL) | _posix_block_keys(readme_text, README_REL)

    row_keys = {row_key(row) for row in rows}
    block_keys = set(blocks)

    messages: list[str] = []

    for bid, file_rel in blocks:
        if (bid, file_rel) not in row_keys:
            messages.append(f"missing row: {bid} in {file_rel}")

    for row in rows:
        bid, file_rel = row_key(row)
        if (bid, file_rel) not in block_keys and not (
            row.category == "linux-unavailable" and (bid, file_rel) in posix_keys
        ):
            messages.append(f"stale row: {bid} in {file_rel}")

        if not row.reason.strip():
            messages.append(f"invalid row: {bid} in {file_rel} (empty reason)")
        if not row.category.strip():
            messages.append(f"invalid row: {bid} in {file_rel} (empty category)")
        elif row.category not in CATEGORIES:
            messages.append(
                f"invalid row: {bid} in {file_rel} (unknown category {row.category!r})"
            )

    return messages


def test_seeded_missing_row_is_reported() -> None:
    """A seeded non-executed block with no register row fails naming block ID and file."""
    # Arrange
    seeded_guide = (
        "## Demo section\n\n"
        "```powershell\n"
        "# NOT_EXECUTED: over the 120 s live cap\n"
        "poetry run python -m scripts.clip_11_autoplayer --platform windows\n"
        "```\n\n"
        "## Commands not executed live\n\n"
        "| Block | Section | Reason | Category |\n"
        "| --- | --- | --- | --- |\n"
    )
    expected_bid = non_executed_pwsh_blocks(seeded_guide, GUIDE_REL)[0][0]

    # Act
    report = cross_check(seeded_guide, "")

    # Assert
    assert any(
        "missing row:" in msg and expected_bid in msg and GUIDE_REL in msg for msg in report
    ), f"Expected missing row report for {expected_bid} in {GUIDE_REL}, got: {report}"


def test_seeded_stale_row_is_reported() -> None:
    """A seeded register row with no matching block fails naming block ID and file."""
    # Arrange
    seeded_guide = (
        "## Commands not executed live\n\n"
        "| Block | Section | Reason | Category |\n"
        "| --- | --- | --- | --- |\n"
        f"| ghost-block-L99 | {GUIDE_REL} — Ghost | No longer present | over-cap |\n"
    )

    # Act
    report = cross_check(seeded_guide, "")

    # Assert
    assert any(
        "stale row:" in msg and "ghost-block-L99" in msg and GUIDE_REL in msg for msg in report
    ), f"Expected stale row report for ghost-block-L99 in {GUIDE_REL}, got: {report}"


def test_seeded_empty_reason_is_reported() -> None:
    """A seeded register row with an empty Reason is reported as invalid."""
    # Arrange
    seeded_guide = (
        "## Demo section\n\n"
        "```powershell\n"
        "# NOT_EXECUTED: over cap\n"
        "echo hi\n"
        "```\n\n"
        "## Commands not executed live\n\n"
        "| Block | Section | Reason | Category |\n"
        "| --- | --- | --- | --- |\n"
        f"| demo-section-L3 | {GUIDE_REL} — Demo section |  | over-cap |\n"
    )

    # Act
    report = cross_check(seeded_guide, "")

    # Assert
    assert any(
        "invalid row:" in msg and "demo-section-L3" in msg and GUIDE_REL in msg and "empty reason" in msg
        for msg in report
    ), f"Expected empty reason report, got: {report}"


def test_seeded_empty_or_unknown_category_is_reported() -> None:
    """Seeded rows with an empty or unknown Category are each reported as invalid."""
    # Arrange
    seeded_guide = (
        "## First\n\n"
        "```powershell\n"
        "# NOT_EXECUTED: first\n"
        "echo 1\n"
        "```\n\n"
        "## Second\n\n"
        "```powershell\n"
        "# NOT_EXECUTED: second\n"
        "echo 2\n"
        "```\n\n"
        "## Commands not executed live\n\n"
        "| Block | Section | Reason | Category |\n"
        "| --- | --- | --- | --- |\n"
        f"| first-L3 | {GUIDE_REL} — First | Missing cat |  |\n"
        f"| second-L10 | {GUIDE_REL} — Second | Unknown cat | misc |\n"
    )

    # Act
    report = cross_check(seeded_guide, "")

    # Assert
    assert any(
        "invalid row:" in msg and "first-L3" in msg and GUIDE_REL in msg and "empty category" in msg
        for msg in report
    ), f"Expected empty category report, got: {report}"
    assert any(
        "invalid row:" in msg and "second-L10" in msg and GUIDE_REL in msg and "unknown category" in msg
        for msg in report
    ), f"Expected unknown category report, got: {report}"


def test_register_rows_equal_non_executed_blocks() -> None:
    """Register rows exactly equal the non-executed PowerShell blocks across guide and README."""
    # Arrange
    guide_text = guide_path().read_text(encoding="utf-8")
    readme_text = (demo_root() / "README.md").read_text(encoding="utf-8")

    # Act
    rows = parse_register(guide_text)
    report = cross_check(guide_text, readme_text)

    # Assert
    assert report == [], "Register drift detected:\n" + "\n".join(report)
    print(f"register cross-check: {len(rows)} rows, 0 drift")


def test_every_register_row_has_non_empty_reason_and_valid_category() -> None:
    """Every register row has a non-empty reason and a category from the closed set."""
    # Arrange
    guide_text = guide_path().read_text(encoding="utf-8")
    rows = parse_register(guide_text)

    # Act
    errors: list[str] = []
    for row in rows:
        bid, file_rel = row_key(row)
        if not row.reason.strip():
            errors.append(f"{bid} in {file_rel}: empty reason")
        if row.category not in CATEGORIES:
            errors.append(f"{bid} in {file_rel}: invalid category {row.category!r}")

    # Assert
    assert rows, "Register table '## Commands not executed live' is missing or empty"
    assert errors == [], "Invalid register rows:\n" + "\n".join(errors)


def test_every_posix_block_is_registered_linux_unavailable_or_twinned() -> None:
    """Every POSIX (bash) block in the guide and README is registered linux-unavailable or twinned."""
    # Arrange
    guide_text = guide_path().read_text(encoding="utf-8")
    readme_text = (demo_root() / "README.md").read_text(encoding="utf-8")
    rows = parse_register(guide_text)
    linux_registered = {row_key(row) for row in rows if row.category == "linux-unavailable"}
    doc_blocks = [
        (GUIDE_REL, command_blocks(guide_text)),
        (README_REL, command_blocks(readme_text)),
    ]
    pwsh_normalized = {
        normalize_block(block)
        for _, blocks in doc_blocks
        for block in blocks
        if block.language in _PWSH_LANGS
    }
    pwsh_headings = {
        (file_rel, block.heading)
        for file_rel, blocks in doc_blocks
        for block in blocks
        if block.language in _PWSH_LANGS
    }

    # Act
    unaccounted: list[str] = []
    for file_rel, blocks in doc_blocks:
        for block in blocks:
            if block.language != "bash":
                continue
            key = (block_id(block), file_rel)
            if key in linux_registered:
                continue
            if normalize_block(block) in pwsh_normalized:
                continue
            if (file_rel, block.heading) in pwsh_headings:
                continue
            unaccounted.append(f"{key[0]} in {key[1]}")

    # Assert
    assert unaccounted == [], "Unaccounted POSIX blocks:\n" + "\n".join(unaccounted)