"""Anchor-aware two-hop hub navigation tests (Phase 7 Sprint 3 Task 1, SOW:P7.7)."""

from __future__ import annotations

import re
from collections import deque
from pathlib import Path

from tests.docs.test_integration_guide_commands import guide_path, repo_root
from tests.docs.test_readme_accuracy import _reachable_within_hops

GUIDE_REL = "demos/2048game/taketurn-demo/docs/integration-guide.md"

HUB_TARGETS: tuple[tuple[str, str], ...] = (
    *((GUIDE_REL, f"clip-{i:02d}") for i in range(1, 13)),
    (GUIDE_REL, "integrate-your-own-app"),
)

HUB_PATHS: tuple[str, ...] = (
    "README.md",
    "docs/index.md",
    "demos/2048game/README.md",
)

_MD_LINK_RE = re.compile(r"(?<!!)\[[^\]]+\]\(([^)]+)\)")
_ATX_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")


def github_slug(heading_text: str) -> str:
    """Return the GitHub-flavored Markdown anchor slug for *heading_text*.

    Args:
        heading_text: Raw heading text without leading ``#`` markers.

    Returns:
        Lowercase slug with punctuation removed and spaces converted to hyphens.
    """
    cleaned = re.sub(r"[^\w\s-]", "", heading_text.strip().lower())
    return cleaned.replace(" ", "-")


def heading_slugs(md_text: str) -> list[str]:
    """Return all GitHub heading slugs in *md_text*, applying duplicate suffixes.

    Args:
        md_text: Full Markdown document text.

    Returns:
        Ordered list of heading slugs, with ``-1``, ``-2``, ... for duplicates.
    """
    slugs: list[str] = []
    counts: dict[str, int] = {}
    in_fence = False

    for raw in md_text.splitlines():
        stripped = raw.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = _ATX_HEADING_RE.match(stripped)
        if not match:
            continue
        base = github_slug(match.group(2))
        seen = counts.get(base, 0)
        counts[base] = seen + 1
        slugs.append(base if seen == 0 else f"{base}-{seen}")
    return slugs


def _strip_fenced_blocks(md_text: str) -> str:
    """Return *md_text* with fenced code blocks removed."""
    in_fence = False
    kept: list[str] = []
    for raw in md_text.splitlines():
        if raw.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if not in_fence:
            kept.append(raw)
    return "\n".join(kept)


def anchor_links(md_path: Path) -> list[tuple[str, Path, str]]:
    """Extract relative Markdown links with their fragment from *md_path*.

    Ignores fenced code blocks, image embeds, and ``http://``/``https://``/``mailto:`` URLs.

    Args:
        md_path: Path to the Markdown file to inspect.

    Returns:
        List of ``(raw_target, resolved_path, fragment)`` tuples.
    """
    text = _strip_fenced_blocks(md_path.read_text(encoding="utf-8"))
    results: list[tuple[str, Path, str]] = []
    for match in _MD_LINK_RE.finditer(text):
        raw = match.group(1).strip().strip("<>")
        if not raw:
            continue
        lowered = raw.lower()
        if lowered.startswith(("http://", "https://", "mailto:")):
            continue
        target_token = raw.split()[0]
        if "#" in target_token:
            path_part, fragment = target_token.split("#", 1)
        else:
            path_part, fragment = target_token, ""
        if path_part:
            resolved = (md_path.parent / path_part).resolve()
        else:
            resolved = md_path.resolve()
        results.append((raw, resolved, fragment))
    return results


def anchor_reachable_within_hops(
    start_md: Path,
    target_rel: str,
    anchor: str,
    max_hops: int = 2,
    *,
    base_dir: Path | None = None,
) -> tuple[bool, list[str]]:
    """Check whether *target_rel* and *anchor* are reachable within *max_hops* links.

    Wraps :func:`_reachable_within_hops` with anchor verification and returns the
    shortest file path found from *start_md* to *target_rel*.

    Args:
        start_md: Starting hub Markdown file.
        target_rel: Target file path relative to *base_dir* (or repository root).
        anchor: Expected GitHub heading slug in the target file.
        max_hops: Maximum number of relative-link hops allowed.
        base_dir: Optional root directory for resolving *target_rel* (defaults to repo root).

    Returns:
        ``(True, path_list)`` when reachable and the anchor exists, else ``(False, [])``.
    """
    root = base_dir.resolve() if base_dir is not None else repo_root()
    start_resolved = start_md.resolve()
    target_path = (root / target_rel).resolve()

    reachable = _reachable_within_hops(start_resolved, max_hops)
    if target_path not in reachable or not target_path.is_file():
        return (False, [])

    slugs = heading_slugs(target_path.read_text(encoding="utf-8"))
    if anchor not in slugs:
        return (False, [])

    if target_path == start_resolved:
        return (True, [start_resolved.name])

    predecessors: dict[Path, Path | None] = {start_resolved: None}
    queue: deque[tuple[Path, int]] = deque([(start_resolved, 0)])

    while queue:
        current, depth = queue.popleft()
        if depth >= max_hops:
            continue
        for _, next_path, _ in anchor_links(current):
            if not next_path.exists():
                continue
            if next_path == target_path:
                predecessors[next_path] = current
                chain: list[str] = []
                node: Path | None = next_path
                while node is not None:
                    try:
                        chain.append(node.relative_to(root).as_posix())
                    except ValueError:
                        chain.append(node.as_posix())
                    node = predecessors[node]
                chain.reverse()
                return (True, chain)
            if (
                depth + 1 < max_hops
                and next_path.is_file()
                and next_path.suffix.lower() == ".md"
                and next_path not in predecessors
            ):
                predecessors[next_path] = current
                queue.append((next_path, depth + 1))

    return (False, [])


def test_github_slug_matches_github_rules() -> None:
    """Slug generation matches GitHub rules for punctuation and em-dash."""
    # Arrange
    headings = [
        "Clip 01",
        "Integrate your own app",
        "Sub-suite 6 — shipped-vs-patch regression matrix",
        "Commands not executed live",
        "What's new? (v2)",
    ]

    # Act
    slugs = [github_slug(heading) for heading in headings]

    # Assert
    assert slugs == [
        "clip-01",
        "integrate-your-own-app",
        "sub-suite-6--shipped-vs-patch-regression-matrix",
        "commands-not-executed-live",
        "whats-new-v2",
    ]


def test_heading_slugs_applies_duplicate_suffix_rule() -> None:
    """Duplicate heading titles receive GitHub -1, -2 suffixes in order."""
    # Arrange
    md = "## Clip 01\n\ntext\n\n## Clip 01\n\ntext\n\n## Clip 01\n"

    # Act
    slugs = heading_slugs(md)

    # Assert
    assert slugs == ["clip-01", "clip-01-1", "clip-01-2"]


def test_heading_slugs_ignores_fenced_code_blocks() -> None:
    """Headings inside fenced code blocks are ignored."""
    # Arrange
    md = "## Real\n\n```text\n## Fake\n```\n"

    # Act
    slugs = heading_slugs(md)

    # Assert
    assert slugs == ["real"]


def test_unreachable_target_reports_no_path(tmp_path: Path) -> None:
    """An unreachable target returns (False, []) for diagnostic reporting."""
    # Arrange
    start_md = tmp_path / "start.md"
    other_md = tmp_path / "other.md"
    target_md = tmp_path / "target.md"
    start_md.write_text("# Start\n\nSee [other](other.md).\n", encoding="utf-8")
    other_md.write_text("# Other\n", encoding="utf-8")
    target_md.write_text("# Target\n\n### Clip 01\n", encoding="utf-8")

    # Act
    reachable, path = anchor_reachable_within_hops(
        start_md,
        "target.md",
        "clip-01",
        max_hops=2,
        base_dir=tmp_path,
    )

    # Assert
    assert reachable is False
    assert path == []


def test_all_13_targets_reachable_within_two_links() -> None:
    """All 13 hub targets (#clip-01..#clip-12, #integrate-your-own-app) are reachable in <=2 links."""
    # Arrange
    start = repo_root() / "README.md"
    failures: list[str] = []

    # Act
    for file_rel, anchor in HUB_TARGETS:
        ok, path = anchor_reachable_within_hops(start, file_rel, anchor, max_hops=2)
        if not ok:
            path_desc = " -> ".join(path) if path else "no path"
            failures.append(f"{file_rel}#{anchor} -> {path_desc}")

    # Assert
    assert failures == [], "Unreachable hub targets:\n" + "\n".join(failures)
    print(f"hub navigation: {len(HUB_TARGETS)}/{len(HUB_TARGETS)} targets reachable within 2 links")


def test_each_target_heading_exists() -> None:
    """Each of the 13 target anchors exists as a heading slug in the integration guide."""
    # Arrange
    slugs = set(heading_slugs(guide_path().read_text(encoding="utf-8")))

    # Act
    missing = [anchor for _, anchor in HUB_TARGETS if anchor not in slugs]

    # Assert
    assert missing == [], f"Missing guide target anchors: {missing}"


def test_hub_map_links_resolve_to_existing_anchors() -> None:
    """Every anchor link in the three hub documents resolves to an existing file and heading slug."""
    # Arrange
    root = repo_root()
    broken: list[str] = []

    # Act
    for hub_rel in HUB_PATHS:
        hub_path = root / hub_rel
        for raw, resolved, fragment in anchor_links(hub_path):
            if not fragment:
                if not resolved.exists():
                    broken.append(f"{hub_rel}: {raw} -> missing path {resolved}")
                continue
            if not resolved.is_file():
                broken.append(f"{hub_rel}: {raw} -> missing file {resolved}")
                continue
            slugs = set(heading_slugs(resolved.read_text(encoding="utf-8")))
            if fragment not in slugs:
                broken.append(f"{hub_rel}: {raw} -> missing anchor #{fragment}")

    # Assert
    assert broken == [], "Broken hub anchor links:\n" + "\n".join(broken)
