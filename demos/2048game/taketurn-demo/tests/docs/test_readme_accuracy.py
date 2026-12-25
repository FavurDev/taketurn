"""Documentation-accuracy regression tests for top-level hubs and demo READMEs.

Pins Gauntlet loop 166eeb33 round 3 technical-writer findings:
- GR-166eeb33.3.1: Navigation hub link resolution, <=2-hop reachability, Phase 4
  status labels, and 2048game README instrumentation setup requirements.
- GR-166eeb33.3.2: taketurn-demo README factual accuracy against
  requirements-instrumentation.txt, harness/config.py, and harness/secret_scan.py.
"""

from __future__ import annotations

import re
from collections import deque
from pathlib import Path

import pytest

from harness.secret_scan import DEFAULT_ROOTS

REPO_ROOT = Path(__file__).resolve().parents[5]

HUB_REL_PATHS = (
    Path("README.md"),
    Path("docs/index.md"),
    Path("demos/2048game/README.md"),
)
PHASE_LABEL_HUBS = (
    Path("README.md"),
    Path("docs/index.md"),
)
GAME_README_REL = Path("demos/2048game/README.md")
DEMO_README_REL = Path("demos/2048game/taketurn-demo/README.md")
REQUIRED_REACHABLE_REL_PATHS = (
    Path("demos/2048game/taketurn-demo/README.md"),
    Path("demos/2048game/taketurn-demo/docs/integration-guide.md"),
    Path("demos/2048game/taketurn-demo/docs/findings.md"),
)

_MD_LINK_RE = re.compile(r"(?<!!)\[[^\]]+\]\(([^)]+)\)")
# Updated for 1.0.0 release (Phase 9 Sprint 2 Task 5): top-level hubs carry the 1.0.0 release
# label instead of the stale pre-release "Phase 4" status line.
_RELEASE_LABEL_RE = re.compile(r"\b1\.0\.0\b")
_GITHUB_BLOB_PREFIX = "https://github.com/FavurDev/taketurn/blob/main/"
_DISALLOWED_VENV_RE = re.compile(r"\.venv(?!-spike\b)")
_FALSE_REQS_INCLUDE_RE = re.compile(
    r"requirements-instrumentation\.txt[^.]*\b(?:references|includes?)\b[^.]*"
    r"(?:the\s+base|requirements\.txt)",
    re.IGNORECASE,
)


def _strip_fenced_blocks(markdown_text: str) -> str:
    """Return *markdown_text* with fenced code blocks removed."""
    in_fence = False
    kept: list[str] = []
    for raw in markdown_text.splitlines():
        if raw.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if not in_fence:
            kept.append(raw)
    return "\n".join(kept)


def _extract_fenced_blocks(markdown_text: str) -> list[str]:
    """Return the body of every fenced code block in *markdown_text*."""
    blocks: list[str] = []
    in_fence = False
    current: list[str] = []
    for raw in markdown_text.splitlines():
        if raw.strip().startswith("```"):
            if in_fence:
                blocks.append("\n".join(current))
                current = []
                in_fence = False
            else:
                in_fence = True
                current = []
            continue
        if in_fence:
            current.append(raw)
    return blocks


def _extract_h2_sections(markdown_text: str) -> list[tuple[str, str]]:
    """Return ``(heading, body)`` pairs for all ``## `` sections outside fences."""
    sections: list[tuple[str, str]] = []
    in_fence = False
    current_heading: str | None = None
    current_lines: list[str] = []
    for raw in markdown_text.splitlines():
        stripped = raw.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            if current_heading is not None:
                current_lines.append(raw)
            continue
        if not in_fence and stripped.startswith("## "):
            if current_heading is not None:
                sections.append((current_heading, "\n".join(current_lines)))
            current_heading = stripped[3:].strip()
            current_lines = []
            continue
        if current_heading is not None:
            current_lines.append(raw)
    if current_heading is not None:
        sections.append((current_heading, "\n".join(current_lines)))
    return sections


def _relative_link_targets(md_path: Path) -> list[tuple[str, Path]]:
    """Extract relative Markdown link targets from *md_path*.

    Ignores ``http://``, ``https://``, ``mailto:``, and anchor-only ``#...`` links,
    as well as links inside fenced code blocks and image embeds.

    Args:
        md_path: Absolute path to the Markdown file to scan.

    Returns:
        List of ``(raw_target, resolved_path)`` pairs.
    """
    text = _strip_fenced_blocks(md_path.read_text(encoding="utf-8"))
    results: list[tuple[str, Path]] = []
    for match in _MD_LINK_RE.finditer(text):
        raw = match.group(1).strip().strip("<>")
        if not raw or raw.startswith("#"):
            continue
        # Updated for 1.0.0 release (Phase 9 Sprint 2 Task 5): README.md uses absolute GitHub
        # blob URLs for PyPI rendering; resolve same-repo blob/main/ URLs against REPO_ROOT.
        if raw.startswith(_GITHUB_BLOB_PREFIX):
            repo_rel = raw[len(_GITHUB_BLOB_PREFIX) :].split()[0].split("#", 1)[0]
            if repo_rel:
                results.append((raw, (REPO_ROOT / repo_rel).resolve()))
            continue
        lowered = raw.lower()
        if lowered.startswith(("http://", "https://", "mailto:")):
            continue
        # Strip optional Markdown link title and URL fragment.
        target_part = raw.split()[0].split("#", 1)[0]
        if not target_part:
            continue
        resolved = (md_path.parent / target_part).resolve()
        results.append((raw, resolved))
    return results


def _reachable_within_hops(start_md: Path, max_hops: int) -> set[Path]:
    """Return resolved paths reachable from *start_md* within *max_hops* relative links.

    A hop follows a relative Markdown link into a target path. Intermediate
    expansion continues only through existing workspace ``.md`` files.

    Args:
        start_md: Starting Markdown hub file.
        max_hops: Maximum number of relative-link hops to traverse.

    Returns:
        Set of resolved target ``Path`` objects reachable in ``<= max_hops``.
    """
    start_resolved = start_md.resolve()
    reachable: set[Path] = {start_resolved}
    visited_md: set[Path] = {start_resolved}
    queue: deque[tuple[Path, int]] = deque([(start_resolved, 0)])

    while queue:
        current, depth = queue.popleft()
        if depth >= max_hops:
            continue
        for _, target in _relative_link_targets(current):
            if not target.exists():
                continue
            reachable.add(target)
            if (
                depth + 1 < max_hops
                and target.is_file()
                and target.suffix.lower() == ".md"
                and target not in visited_md
            ):
                visited_md.add(target)
                queue.append((target, depth + 1))

    return reachable


@pytest.mark.parametrize("hub_rel", HUB_REL_PATHS, ids=lambda p: p.as_posix())
def test_hub_relative_links_resolve(hub_rel: Path) -> None:
    """GR-166eeb33.3.1(a): Every relative Markdown link in each hub resolves."""
    # Arrange
    hub_path = REPO_ROOT / hub_rel

    # Act
    broken = [
        (raw, resolved)
        for raw, resolved in _relative_link_targets(hub_path)
        if not resolved.exists()
    ]

    # Assert
    assert not broken, f"{hub_rel.as_posix()} has broken relative links: {broken}"


@pytest.mark.parametrize("hub_rel", HUB_REL_PATHS, ids=lambda p: p.as_posix())
def test_hub_reaches_taketurn_demo_docs_within_two_hops(hub_rel: Path) -> None:
    """GR-166eeb33.3.1(b): Key taketurn-demo docs are reachable in <=2 relative-link hops."""
    # Arrange
    hub_path = REPO_ROOT / hub_rel
    expected_targets = {
        rel.as_posix(): (REPO_ROOT / rel).resolve() for rel in REQUIRED_REACHABLE_REL_PATHS
    }

    # Act
    reachable = _reachable_within_hops(hub_path, max_hops=2)
    missing = [name for name, path in expected_targets.items() if path not in reachable]

    # Assert
    assert (
        not missing
    ), f"{hub_rel.as_posix()} cannot reach required docs within <=2 hops: {missing}"


@pytest.mark.parametrize("hub_rel", PHASE_LABEL_HUBS, ids=lambda p: p.as_posix())
def test_top_level_hubs_mention_release_label(hub_rel: Path) -> None:
    """GR-166eeb33.3.1(c): README.md and docs/index.md carry the 1.0.0 release status label.

    Updated for 1.0.0 release (Phase 9 Sprint 2 Task 5): replaced stale 'Phase 4' label check
    with '1.0.0'.
    """
    # Arrange
    text = (REPO_ROOT / hub_rel).read_text(encoding="utf-8")

    # Act
    match = _RELEASE_LABEL_RE.search(text)

    # Assert
    assert (
        match is not None
    ), f"{hub_rel.as_posix()} must contain a release status label mentioning '1.0.0'"


def test_game_readme_instrumentation_setup_references_both_requirements() -> None:
    """GR-166eeb33.3.1(d): demos/2048game/README.md instrumentation setup installs both req files."""
    # Arrange
    text = (REPO_ROOT / GAME_README_REL).read_text(encoding="utf-8")
    fenced_blocks = _extract_fenced_blocks(text)
    inst_sections = [
        body for heading, body in _extract_h2_sections(text) if "instrumentation" in heading.lower()
    ]

    # Act
    has_fenced_both = any(
        "requirements.txt" in block and "requirements-instrumentation.txt" in block
        for block in fenced_blocks
    )
    has_section_both = any(
        "requirements.txt" in body and "requirements-instrumentation.txt" in body
        for body in inst_sections
    )

    # Assert
    assert has_fenced_both or has_section_both, (
        f"{GAME_README_REL.as_posix()} must contain an instrumentation setup block or "
        "section referencing both requirements.txt and requirements-instrumentation.txt"
    )


def test_demo_readme_has_no_dot_venv_fallback() -> None:
    """GR-166eeb33.3.2(a): taketurn-demo/README.md does not claim a .venv fallback."""
    # Arrange
    text = (REPO_ROOT / DEMO_README_REL).read_text(encoding="utf-8")

    # Act
    matches = _DISALLOWED_VENV_RE.findall(text)

    # Assert
    assert not matches, (
        f"{DEMO_README_REL.as_posix()} must not reference '.venv' outside '.venv-spike'; "
        f"found {len(matches)} occurrence(s)"
    )


def test_demo_readme_does_not_claim_instrumentation_reqs_include_base() -> None:
    """GR-166eeb33.3.2(b): taketurn-demo/README.md does not claim instrumentation reqs include base."""
    # Arrange
    text = (REPO_ROOT / DEMO_README_REL).read_text(encoding="utf-8")
    normalized = " ".join(text.split())

    # Act
    match = _FALSE_REQS_INCLUDE_RE.search(normalized)

    # Assert
    assert match is None, (
        f"{DEMO_README_REL.as_posix()} falsely claims requirements-instrumentation.txt "
        f"references/includes requirements.txt: {match.group(0)!r}"
    )


def test_demo_readme_relative_links_resolve() -> None:
    """GR-166eeb33.3.2(c): Every relative Markdown link in taketurn-demo/README.md resolves."""
    # Arrange
    readme_path = REPO_ROOT / DEMO_README_REL

    # Act
    broken = [
        (raw, resolved)
        for raw, resolved in _relative_link_targets(readme_path)
        if not resolved.exists()
    ]

    # Assert
    assert not broken, f"{DEMO_README_REL.as_posix()} has broken relative links: {broken}"


def test_demo_readme_names_all_default_secret_scan_roots() -> None:
    """GR-166eeb33.3.2(d): taketurn-demo/README.md names all 5 DEFAULT_ROOTS from secret_scan."""
    # Arrange
    text = (REPO_ROOT / DEMO_README_REL).read_text(encoding="utf-8")

    # Act
    missing_roots = [root for root in DEFAULT_ROOTS if root not in text]

    # Assert
    assert len(DEFAULT_ROOTS) == 5, f"expected 5 DEFAULT_ROOTS, got {len(DEFAULT_ROOTS)}"
    assert not missing_roots, (
        f"{DEMO_README_REL.as_posix()} is missing secret_scan.DEFAULT_ROOTS entries: "
        f"{missing_roots}"
    )


def test_demo_readme_venv_block_installs_both_requirements_with_posix_form() -> None:
    """GR-166eeb33.3.2(e): Game-side venv setup installs both req files with Windows + POSIX forms."""
    # Arrange
    text = (REPO_ROOT / DEMO_README_REL).read_text(encoding="utf-8")
    venv_sections = [
        body for heading, body in _extract_h2_sections(text) if "venv" in heading.lower()
    ]
    assert venv_sections, f"no '## ...venv...' section found in {DEMO_README_REL.as_posix()}"
    venv_body = venv_sections[0]
    venv_fences = "\n".join(_extract_fenced_blocks(venv_body))

    # Act
    has_base_req = "requirements.txt" in venv_fences
    has_inst_req = "requirements-instrumentation.txt" in venv_fences
    has_windows_form = "Scripts/python" in venv_body
    has_posix_form = "bin/python" in venv_body or "bin/activate" in venv_body

    # Assert
    assert has_base_req and has_inst_req, (
        f"{DEMO_README_REL.as_posix()} game-side venv setup block must install both "
        "requirements.txt and requirements-instrumentation.txt"
    )
    assert has_windows_form and has_posix_form, (
        f"{DEMO_README_REL.as_posix()} game-side venv section must include both "
        "Windows Scripts/python and POSIX bin/python or bin/activate forms"
    )
