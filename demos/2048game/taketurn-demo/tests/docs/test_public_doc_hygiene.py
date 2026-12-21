"""Public documentation hygiene and two-hop hub reachability tests (Phase 6 Sprint 1 Task 4).

Locks AC-2 (zero ``registry://`` URIs and zero internal tool-runner jargon terms
in public docs) and AC-3 (``regressions/README.md``, ``tests/generated/EDITS.md``,
and the Linux route record reachable within two links of each hub).
"""

from __future__ import annotations

import re
from pathlib import Path

from tests.docs.test_integration_guide_commands import repo_root
from tests.docs.test_readme_accuracy import _reachable_within_hops

PUBLIC_DOCS: tuple[Path, ...] = (
    Path("README.md"),
    Path("docs/index.md"),
    Path("docs/media.md"),
    Path("demos/2048game/taketurn-demo/README.md"),
    Path("demos/2048game/taketurn-demo/docs/integration-guide.md"),
    Path("demos/2048game/taketurn-demo/docs/findings.md"),
    Path("demos/2048game/taketurn-demo/tests/generated/EDITS.md"),
    Path("demos/2048game/taketurn-demo/regressions/README.md"),
    Path("demos/2048game/taketurn-demo/autoplayer/replays/README.md"),
)

JARGON_TERMS: tuple[str, ...] = (
    "tool-runner",
    "tool runner",
    "orchestrator",
    "sub-agent",
    "subagent",
    "concierge",
    "attempt_completion",
    "strategy_done",
    "work_begin",
    "work_end",
    "kickoff",
    "gauntlet",
    "critic",
    "pseudocode mode",
    "code mode",
    "registry://",
)


def _build_jargon_pattern() -> re.Pattern[str]:
    alternatives: list[str] = []
    for term in JARGON_TERMS:
        escaped = re.escape(term)
        if term[-1].isalnum() or term[-1] == "_":
            alternatives.append(rf"\b{escaped}\b")
        else:
            alternatives.append(rf"\b{escaped}")
    alternatives.append(r"\bFavur\b(?!\s*2048)")
    return re.compile("|".join(alternatives), re.IGNORECASE)


JARGON_PATTERN: re.Pattern[str] = _build_jargon_pattern()

HUB_PATHS: tuple[Path, ...] = (
    Path("README.md"),
    Path("docs/index.md"),
    Path("demos/2048game/taketurn-demo/README.md"),
)

REQUIRED_REACHABLE: tuple[Path, ...] = (
    Path("demos/2048game/taketurn-demo/regressions/README.md"),
    Path("demos/2048game/taketurn-demo/tests/generated/EDITS.md"),
    Path("demos/2048game/taketurn-demo/docs/evidence/phase-5-linux/linux-route-record.md"),
    Path("demos/2048game/taketurn-demo/autoplayer/replays/README.md"),
)


def test_public_docs_have_no_registry_uris() -> None:
    """AC-2: public docs contain zero registry:// URIs."""
    # Arrange
    root = repo_root()
    hits: list[str] = []
    # Act
    for rel in PUBLIC_DOCS:
        text = (root / rel).read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), start=1):
            if "registry://" in line:
                hits.append(f"{rel.as_posix()}:{lineno}: {line.strip()}")
    # Assert
    assert hits == [], "registry:// URIs found in public docs:\n" + "\n".join(hits)


def test_public_docs_have_no_tool_runner_jargon() -> None:
    """AC-2: public docs contain zero internal tool-runner jargon terms."""
    # Arrange
    root = repo_root()
    hits: list[str] = []
    # Act
    for rel in PUBLIC_DOCS:
        text = (root / rel).read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), start=1):
            for match in JARGON_PATTERN.finditer(line):
                hits.append(f"{rel.as_posix()}:{lineno}: {match.group(0)!r}")
    # Assert
    assert hits == [], "tool-runner jargon found in public docs:\n" + "\n".join(hits)


def test_jargon_pattern_detects_seeded_fragment() -> None:
    """Self-test: JARGON_PATTERN detects seeded jargon, registry://, and standalone Favur."""
    # Arrange
    fragment = "This orchestrator runs the gauntlet and writes a registry://doc; see Favur notes."
    # Act
    matches = JARGON_PATTERN.findall(fragment)
    lowered = [m.lower() for m in matches]
    # Assert
    for expected in ("orchestrator", "gauntlet", "registry://", "favur"):
        assert expected in lowered, f"expected {expected!r} in matches: {matches}"


def test_jargon_pattern_allows_frozen_product_names() -> None:
    """Self-test: JARGON_PATTERN does not flag frozen product names or GitHub org."""
    # Arrange
    fragment = (
        "Set FAVUR2048_MCP=1 and FAVUR2048_GAME_PYTHON; "
        "the window title is Favur 2048; see FavurDev/taketurn."
    )
    # Act
    matches = JARGON_PATTERN.findall(fragment)
    # Assert
    assert matches == [], f"unexpected matches on frozen product names: {matches}"


def test_hubs_reach_required_docs_within_two_hops() -> None:
    """AC-3: regressions/README.md, EDITS.md, and linux-route-record.md are <=2 hops from each hub."""
    # Arrange
    root = repo_root()
    expected_targets = {rel.as_posix(): (root / rel).resolve() for rel in REQUIRED_REACHABLE}
    missing: list[str] = []
    # Act
    for hub_rel in HUB_PATHS:
        hub_path = root / hub_rel
        reachable = _reachable_within_hops(hub_path, max_hops=2)
        for target_name, target_path in expected_targets.items():
            if target_path not in reachable:
                missing.append(f"{hub_rel.as_posix()} -> {target_name}")
    # Assert
    assert missing == [], "required docs not reachable within 2 hops:\n" + "\n".join(missing)
