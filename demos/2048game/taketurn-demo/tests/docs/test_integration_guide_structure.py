"""Structure and hub-link tests for GR-ace8aea2.3.6 (integration-guide.md & READMEs)."""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[5]
DEMO_ROOT = REPO_ROOT / "demos" / "2048game" / "taketurn-demo"
GUIDE_PATH = DEMO_ROOT / "docs" / "integration-guide.md"
ROOT_README = REPO_ROOT / "README.md"
DEMO_README = DEMO_ROOT / "README.md"


def _headings(text: str) -> list[tuple[int, str]]:
    """Return (level, title) for every Markdown heading outside fenced code blocks."""
    result: list[tuple[int, str]] = []
    in_fence = False
    for line in text.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = re.match(r"^(#{2,3})\s+(.+?)\s*$", line)
        if m:
            result.append((len(m.group(1)), m.group(2)))
    return result


def test_guide_has_topic_sections() -> None:
    """integration-guide.md has consolidated topic-level H2 sections."""
    text = GUIDE_PATH.read_text(encoding="utf-8")
    h2s = {title for level, title in _headings(text) if level == 2}
    for required in ("Clips", "Secret scanning", "Harness API", "Autoplayer", "Troubleshooting"):
        assert required in h2s, f"Missing required topic section '## {required}'"


def test_guide_has_no_chronological_phase_headings() -> None:
    """No H2/H3 heading in integration-guide.md may contain chronological 'Phase 5' or 'Phase 6'."""
    text = GUIDE_PATH.read_text(encoding="utf-8")
    for level, title in _headings(text):
        assert "Phase 5" not in title, f"Chronological heading found (H{level}): {title!r}"
        assert "Phase 6" not in title, f"Chronological heading found (H{level}): {title!r}"


def test_clips_section_orders_clip_headings_01_to_12() -> None:
    """Under ## Clips, Clip 01..12 entries appear in ascending order."""
    text = GUIDE_PATH.read_text(encoding="utf-8")
    in_clips = False
    in_fence = False
    clip_nums: list[int] = []
    for line in text.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if line.startswith("## "):
            title = line[3:].strip()
            if title == "Clips":
                in_clips = True
                continue
            if in_clips:
                break
        if in_clips:
            m = re.match(r"^Clip\s+(\d{2})\s+[—-]", line.strip())
            if m:
                clip_nums.append(int(m.group(1)))
    assert clip_nums == list(range(1, 13)), f"Expected Clip 01..12 in order, got {clip_nums}"


def test_required_anchors_preserved() -> None:
    """Required anchors remain top-level H2s and ## Completion Judgment is absent."""
    text = GUIDE_PATH.read_text(encoding="utf-8")
    h2s = {title for level, title in _headings(text) if level == 2}
    for anchor in ("Frozen error codes", "Linux route probe", "Troubleshooting"):
        assert anchor in h2s, f"Missing required anchor '## {anchor}'"
    assert "Completion Judgment" not in h2s


def test_replays_readme_linked_from_docs_index_linked_from_root_readme() -> None:
    """docs/index.md links to autoplayer/replays/README.md and root README.md links docs/index.md."""
    # Updated for 1.0.0 PyPI-page README rewrite (commit ea37cb3): replays README is linked from docs/index.md.
    index_text = (REPO_ROOT / "docs" / "index.md").read_text(encoding="utf-8")
    assert "demos/2048game/taketurn-demo/autoplayer/replays/README.md" in index_text
    root_text = ROOT_README.read_text(encoding="utf-8")
    assert "https://github.com/FavurDev/taketurn/blob/main/docs/index.md" in root_text


def test_replays_readme_linked_from_demo_readme() -> None:
    """taketurn-demo/README.md links to autoplayer/replays/README.md."""
    text = DEMO_README.read_text(encoding="utf-8")
    assert "autoplayer/replays/README.md" in text
