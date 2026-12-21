"""Clip reproduction doc-command tests (Phase 7 Sprint 3 Task 1, SOW:P7.6)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from harness.catalogue import CLIP_SPECS, get_spec
from harness.desktop import require_interactive_desktop
from tests.docs.test_integration_guide_commands import (
    LIVE_CAP_TIMEOUT_S,
    CodeBlock,
    assert_documented_exit,
    block_id,
    extract_code_blocks,
    guide_path,
    live_cap,
    not_executed_reason,
    repo_root,
    run_pwsh_block,
)
from tests.docs.test_not_executed_register import GUIDE_REL, parse_register, row_key

_REPRODUCE_SECTION_HEADING = "Reproduce a clip"
_CLIP_HEADING_RE = re.compile(r"^Clip\s+(0[1-9]|1[0-2])$")
_PWSH_LANGS = frozenset({"powershell", "pwsh", "ps1"})


def _reproduce_section_line_range(guide_text: str) -> tuple[int, int] | None:
    """Return 1-based ``(start_line, end_line)`` of ``## Reproduce a clip``."""
    in_section = False
    in_fence = False
    start_line: int | None = None
    end_line: int | None = None

    for lineno, raw in enumerate(guide_text.splitlines(), start=1):
        stripped = raw.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if not in_fence and stripped.startswith("## "):
            heading_text = stripped[3:].strip()
            if heading_text == _REPRODUCE_SECTION_HEADING:
                in_section = True
                start_line = lineno + 1
                continue
            if in_section:
                end_line = lineno - 1
                break
    if start_line is None:
        return None
    if end_line is None:
        end_line = len(guide_text.splitlines())
    return (start_line, end_line)


def reproduce_clip_blocks(guide_text: str) -> dict[str, CodeBlock]:
    """Return ``{clip_id: CodeBlock}`` for PowerShell blocks under ``## Reproduce a clip``.

    Args:
        guide_text: Full Markdown text of ``docs/integration-guide.md``.

    Returns:
        Mapping from two-digit clip ID (``"01"``..``"12"``) to its PowerShell block.
    """
    span = _reproduce_section_line_range(guide_text)
    if span is None:
        return {}
    start_line, end_line = span

    blocks: dict[str, CodeBlock] = {}
    for block in extract_code_blocks(guide_text):
        if not (start_line <= block.start_line <= end_line):
            continue
        if block.language not in _PWSH_LANGS:
            continue
        match = _CLIP_HEADING_RE.match(block.heading.strip())
        if match:
            blocks[match.group(1)] = block
    return blocks


def strip_expected_exit(body: str) -> str:
    """Return *body* with any ``# EXPECTED_EXIT:`` marker line removed and stripped."""
    kept = [
        line for line in body.splitlines() if not line.strip().startswith("# EXPECTED_EXIT:")
    ]
    return "\n".join(kept).strip()


def _discover_executable_clip_blocks() -> tuple[CodeBlock, ...]:
    """Return executable PowerShell clip-reproduction blocks in clip order."""
    guide_text = guide_path().read_text(encoding="utf-8")
    by_clip = reproduce_clip_blocks(guide_text)
    executable: list[CodeBlock] = []
    for spec in CLIP_SPECS:
        block = by_clip.get(spec.clip_id)
        if block is not None and not_executed_reason(block) is None:
            executable.append(block)
    return tuple(executable)


CLIP_REPRODUCTION_BLOCKS: tuple[CodeBlock, ...] = _discover_executable_clip_blocks()


def test_documented_clip_commands_equal_catalogue_spec() -> None:
    """Documented clip commands under ``## Reproduce a clip`` equal ``ClipSpec.command`` for all 12 clips."""
    # Arrange
    guide_text = guide_path().read_text(encoding="utf-8")
    by_clip = reproduce_clip_blocks(guide_text)

    # Act & Assert
    for spec in CLIP_SPECS:
        assert spec.clip_id in by_clip, (
            f"Missing '### Clip {spec.clip_id}' PowerShell block under '## Reproduce a clip'"
        )
        block = by_clip[spec.clip_id]
        normalized = strip_expected_exit(block.body)
        assert normalized == spec.command.strip(), (
            f"Clip {spec.clip_id} documented command differs from ClipSpec.command:\n"
            f"  documented: {normalized!r}\n"
            f"  catalogue : {spec.command.strip()!r}"
        )


def test_clips_11_and_12_are_registered_over_cap_and_not_executed() -> None:
    """Clips 11 and 12 carry ``# NOT_EXECUTED:``, are registered ``over-cap``, and are not executed."""
    # Arrange
    guide_text = guide_path().read_text(encoding="utf-8")
    by_clip = reproduce_clip_blocks(guide_text)
    rows = parse_register(guide_text)
    over_cap_keys = {row_key(row) for row in rows if row.category == "over-cap"}
    executable_ids = {block_id(block) for block in CLIP_REPRODUCTION_BLOCKS}

    # Act & Assert
    for clip_id in ("11", "12"):
        assert clip_id in by_clip, f"Missing '### Clip {clip_id}' PowerShell block"
        block = by_clip[clip_id]
        spec = get_spec(clip_id)
        assert not_executed_reason(block) is not None, (
            f"Clip {clip_id} ({spec.title}) must carry a # NOT_EXECUTED: marker"
        )
        bid = block_id(block)
        assert bid not in executable_ids, f"Clip {clip_id} must not be in CLIP_REPRODUCTION_BLOCKS"
        assert (bid, GUIDE_REL) in over_cap_keys, (
            f"Clip {clip_id} ({bid}) must be registered with category 'over-cap' in {GUIDE_REL}"
        )


@pytest.mark.gui
@pytest.mark.parametrize("block", CLIP_REPRODUCTION_BLOCKS, ids=block_id)
def test_clip_reproduction_block_exits_with_expected_exit(block: CodeBlock, tmp_path: Path) -> None:
    """Each executable clip-reproduction block exits with its ``# EXPECTED_EXIT`` within 120 s."""
    # Arrange
    require_interactive_desktop()
    cap = live_cap(block)
    timeout_s = min(cap if cap is not None else LIVE_CAP_TIMEOUT_S, LIVE_CAP_TIMEOUT_S)

    # Act
    result = run_pwsh_block(block, cwd=repo_root(), timeout_s=timeout_s, tmp_dir=tmp_path)

    # Assert
    assert_documented_exit(block, result)
    assert result.timed_out is False
