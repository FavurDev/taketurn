"""Headless TTIC guidance docs verification suite (Phase 9 Sprint 2 Task 3).

Verifies docs/ttic/baseline-profile.md and docs/ttic/authoring-guide.md
via static pathlib + regex + AST analysis. Filesystem read-only; no GUI,
no subprocess, no network, no taketurn imports.
"""

# CHANGELOG:
# - Phase 9 Sprint 2 Task 3 (T3 docs suite): Created headless TTIC guidance docs verification suite.

from __future__ import annotations

import ast
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

KNOWN_ROOTS: set[str] = {"fixtures", "protocol", "docs", "examples", "src", "tests"}

REQUIRED_LANGUAGES: tuple[str, ...] = ("C++", "C#", "Go", "Java", "Python", "Rust", "TypeScript")

LABEL = "RECOMMENDED / NON-MANDATORY"


def extract_cited_paths(markdown: str) -> list[str]:
    """Extract backticked repo-relative paths with known roots.

    Args:
        markdown: Markdown text to scan for backticked path citations.

    Returns:
        Ordered deduplicated list of cited paths.
    """
    extracted: list[str] = []
    for token in re.findall(r"`([^`\r\n]+)`", markdown):
        item = token.strip().strip(".,;:!?\"'")
        if "/" not in item:
            continue
        root = item.split("/", 1)[0].lstrip("./")
        # Handle leading ./ prefix: first segment may be '.' or empty.
        if root in (".", ""):
            rest = item.lstrip("./")
            root = rest.split("/", 1)[0] if "/" in rest else ""
            item = rest.strip(".,;:!?\"'")
        if root in KNOWN_ROOTS and item not in extracted:
            extracted.append(item)
    return extracted


def verify_cited_paths(markdown: str, *, repo_root: Path) -> list[str]:
    """Return cited paths that do not resolve under repo_root.

    Args:
        markdown: Markdown text to check.
        repo_root: Repository root for resolution.

    Returns:
        List of unresolved cited paths (empty when all resolve).
    """
    unresolved: list[str] = []
    for path_str in extract_cited_paths(markdown):
        if not (repo_root / path_str).exists():
            unresolved.append(path_str)
    return unresolved


def check_authoring_guide_languages(markdown: str) -> list[str]:
    """Return required languages missing as level-2 headings.

    Args:
        markdown: Authoring guide markdown text.

    Returns:
        List of missing language names (empty when all present).
    """
    headings = {h.strip() for h in re.findall(r"(?m)^##\s+([^\r\n]+)", markdown)}
    return [lang for lang in REQUIRED_LANGUAGES if lang not in headings]


def has_recommended_non_mandatory_label(markdown: str) -> bool:
    """Check for the RECOMMENDED / NON-MANDATORY status label.

    Args:
        markdown: Baseline profile markdown text.

    Returns:
        True when the label is present.
    """
    return LABEL in markdown


def extract_fixture_advertised_tools(fixture_path: Path) -> set[str]:
    """Extract advertised tool names from the fixture source without executing it.

    Args:
        fixture_path: Path to fixtures/ttic/python/app.py.

    Returns:
        Set of advertised tool name strings.
    """
    source = fixture_path.read_text(encoding="utf-8")
    names: set[str] = set()
    try:
        tree = ast.parse(source)
    except SyntaxError:
        tree = None
    if tree is not None:
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and node.value
                in {"echo", "add", "taketurn.readiness", "taketurn.state", "taketurn.reset"}
            ):
                names.add(node.value)
    if not names:
        names.update(re.findall(r'"name":\s*"([^"]+)"', source))
    return names


def test_ut_9_2_1_extract_cited_paths_and_ignores_non_paths() -> None:
    # Arrange
    synthetic = (
        "Check `fixtures/ttic/go/main.go` and `protocol/ttic-v1.schema.json`. "
        "Ignore `tools/call`, `tools/list`, `echo`, `add`, `TAKETURN_TTIC_URL`."
    )
    # Act
    result = extract_cited_paths(synthetic)
    # Assert
    assert result == ["fixtures/ttic/go/main.go", "protocol/ttic-v1.schema.json"]
    assert "tools/call" not in result
    assert "tools/list" not in result
    assert "echo" not in result


def test_ut_9_2_2_red_proof_unresolved_cited_path_fails() -> None:
    # Arrange
    synthetic = "Reference implementation: `fixtures/ttic/nope/app.py`."
    repo_root = REPO_ROOT
    # Act
    unresolved = verify_cited_paths(synthetic, repo_root=repo_root)
    # Assert
    assert unresolved == ["fixtures/ttic/nope/app.py"]
    message = f"Unresolved citations found: {unresolved}"
    assert "fixtures/ttic/nope/app.py" in message


def test_ut_9_2_3_red_proof_missing_language_fails() -> None:
    # Arrange
    synthetic = "# TTIC Guide\n\n## C++\n..\n## C#\n..\n## Go\n..\n## Java\n..\n## Python\n..\n## TypeScript\n.."
    # Act
    missing = check_authoring_guide_languages(synthetic)
    # Assert
    assert missing == ["Rust"]
    assert "Rust" in f"Missing language sections in guide: {missing}"


def test_ut_9_2_4_red_proof_missing_label_fails() -> None:
    # Arrange
    synthetic = "# Baseline Profile Specification\n\n**Status**: MANDATORY / ENFORCED\n..."
    # Act
    has_label = has_recommended_non_mandatory_label(synthetic)
    # Assert
    assert has_label is False
    try:
        assert has_label, "missing 'RECOMMENDED / NON-MANDATORY' status label"
    except AssertionError as exc:
        assert "RECOMMENDED / NON-MANDATORY" in str(exc)
    else:
        raise AssertionError("expected label assertion to fail on synthetic profile")


def test_ut_9_2_5_baseline_profile_tools_match_fixture() -> None:
    # Arrange
    fixture_path = REPO_ROOT / "fixtures/ttic/python/app.py"
    profile_path = REPO_ROOT / "docs/ttic/baseline-profile.md"
    # Act
    advertised = extract_fixture_advertised_tools(fixture_path)
    profile_text = profile_path.read_text(encoding="utf-8")
    # Assert
    expected_tools = {"echo", "add", "taketurn.readiness", "taketurn.state", "taketurn.reset"}
    assert expected_tools <= advertised
    for tool in ("taketurn.readiness", "taketurn.state", "taketurn.reset"):
        assert tool in profile_text
        assert tool in advertised


def test_ut_9_2_6_real_docs_citations_resolve() -> None:
    # Arrange
    profile_text = (REPO_ROOT / "docs/ttic/baseline-profile.md").read_text(encoding="utf-8")
    guide_text = (REPO_ROOT / "docs/ttic/authoring-guide.md").read_text(encoding="utf-8")
    # Act
    profile_unresolved = verify_cited_paths(profile_text, repo_root=REPO_ROOT)
    guide_unresolved = verify_cited_paths(guide_text, repo_root=REPO_ROOT)
    # Assert
    assert not profile_unresolved, f"Unresolved paths in baseline-profile.md: {profile_unresolved}"
    assert not guide_unresolved, f"Unresolved paths in authoring-guide.md: {guide_unresolved}"
    assert len(extract_cited_paths(profile_text)) >= 4
    assert len(extract_cited_paths(guide_text)) >= 10


def test_ut_9_2_7_real_authoring_guide_has_all_languages() -> None:
    # Arrange
    guide_text = (REPO_ROOT / "docs/ttic/authoring-guide.md").read_text(encoding="utf-8")
    profile_text = (REPO_ROOT / "docs/ttic/baseline-profile.md").read_text(encoding="utf-8")
    # Act
    missing = check_authoring_guide_languages(guide_text)
    # Assert
    assert not missing, f"Missing language sections in docs/ttic/authoring-guide.md: {missing}"
    assert has_recommended_non_mandatory_label(profile_text)


def test_ut_9_2_8_suite_purity_ast_scan() -> None:
    # Arrange
    suite_source = Path(__file__).read_text(encoding="utf-8")
    tree = ast.parse(suite_source)
    # Act
    imports = set()
    calls = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imports.add(node.module.split(".")[0])
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute):
                calls.add(func.attr)
            elif isinstance(func, ast.Name):
                calls.add(func.id)
    # Assert
    assert "taketurn" not in imports
    assert "subprocess" not in imports
    assert "pytest_subprocess" not in imports
    assert "main" not in calls or "pytest" not in imports
    assert "Popen" not in calls and "run" not in calls or "subprocess" not in imports
