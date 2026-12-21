"""Headless layout guard and .gitignore negation tests for the Phase 7 clip catalogue.

Verifies that no file under ``clips/`` sits outside the documented catalogue layout
(AC-3, SR-6) and that ``.gitignore`` carries the three scoped negations after the
``*.webp`` ignore rule (SR-5).
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

DEMO_ROOT: Path = Path(__file__).resolve().parents[2]
FRAME_PATTERN: re.Pattern[str] = re.compile(
    r"^raw/clip-[0-9]{2}/frames/[0-9]{4}-[A-Za-z0-9._-]+\.png$"
)
RAW_META_PATTERN: re.Pattern[str] = re.compile(
    r"^raw/clip-[0-9]{2}/(package(-[A-Za-z0-9._-]+)?\.json|SOURCE\.json)$"
)
CAPTION_PART_PATTERN: re.Pattern[str] = re.compile(
    r"^raw/clip-[0-9]{2}/(operations|steps|diagnostics|timeline|instrumentation)(-[A-Za-z0-9._-]+)?\.json$"
)
CUT_PATTERN: re.Pattern[str] = re.compile(
    r"^cuts/clip-[0-9]{2}\.(webp|poster\.png|export\.json|captions\.json)$"
)
WATCH_PATTERN: re.Pattern[str] = re.compile(r"^watch/clip-[0-9]{2}\.md$")
NEGATIONS: tuple[str, ...] = (
    "!clips/raw/**",
    "!clips/cuts/*.webp",
    "!clips/cuts/*.png",
)


def _layout_violations(clips_root: Path) -> list[str]:
    """Return sorted POSIX-relative paths under ``clips_root`` outside the catalogue layout."""
    violations: list[str] = []
    for path in clips_root.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(clips_root).as_posix()
        if rel == "MANIFEST.md":
            continue
        if FRAME_PATTERN.match(rel):
            continue
        if RAW_META_PATTERN.match(rel):
            continue
        if CAPTION_PART_PATTERN.match(rel):
            continue
        if CUT_PATTERN.match(rel):
            continue
        if WATCH_PATTERN.match(rel):
            continue
        violations.append(rel)
    return sorted(violations)


def _touch(path: Path) -> None:
    """Create parent directories and an empty file at ``path``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")


def test_seeded_scratch_webp_under_clips_is_flagged_by_name(tmp_path: Path) -> None:
    """AC-3: A scratch WebP under clips/ outside the layout is flagged by name."""
    # Arrange
    clips_root = tmp_path / "clips"
    _touch(clips_root / "cuts" / "clip-01.webp")
    _touch(clips_root / "cuts" / "scratch.webp")

    # Act
    violations = _layout_violations(clips_root)

    # Assert
    assert violations == ["cuts/scratch.webp"]


def test_valid_layout_produces_no_violations(tmp_path: Path) -> None:
    """SR-6: Every documented catalogue path produces zero violations."""
    # Arrange
    clips_root = tmp_path / "clips"
    for rel in (
        "MANIFEST.md",
        "raw/clip-01/frames/0001-move.png",
        "raw/clip-01/package.json",
        "raw/clip-01/operations.json",
        "raw/clip-01/steps.json",
        "raw/clip-01/diagnostics.json",
        "raw/clip-01/timeline.json",
        "raw/clip-01/instrumentation.json",
        "raw/clip-01/SOURCE.json",
        "cuts/clip-01.webp",
        "cuts/clip-01.poster.png",
        "cuts/clip-01.export.json",
        "cuts/clip-01.captions.json",
        "watch/clip-01.md",
    ):
        _touch(clips_root / rel)

    # Act
    violations = _layout_violations(clips_root)

    # Assert
    assert violations == []


def test_multi_run_package_metadata_produces_no_violations(tmp_path: Path) -> None:
    """SR-6: Multi-run package-<run_id>.json metadata files produce zero violations."""
    # Arrange
    clips_root = tmp_path / "clips"
    for rel in (
        "raw/clip-08/package.json",
        "raw/clip-08/package-run_4bb836c29498af62.json",
        "raw/clip-08/operations.json",
        "raw/clip-08/operations-run_4bb836c29498af62.json",
        "raw/clip-08/steps-run_4bb836c29498af62.json",
        "raw/clip-08/SOURCE.json",
        "raw/clip-09/package.json",
        "raw/clip-09/package-run_050beeb8efab71d4.json",
        "raw/clip-09/diagnostics-run_050beeb8efab71d4.json",
        "raw/clip-09/SOURCE.json",
    ):
        _touch(clips_root / rel)

    # Act
    violations = _layout_violations(clips_root)

    # Assert
    assert violations == []


def test_unknown_json_under_clips_raw_is_flagged_as_violation(tmp_path: Path) -> None:
    """SR-6: Any JSON file outside SOURCE/package/caption-part names is a violation."""
    # Arrange
    clips_root = tmp_path / "clips"
    _touch(clips_root / "raw" / "clip-01" / "operations.json")
    _touch(clips_root / "raw" / "clip-01" / "notes.json")

    # Act
    violations = _layout_violations(clips_root)

    # Assert
    assert violations == ["raw/clip-01/notes.json"]


def test_staging_dir_under_clips_raw_is_a_violation(tmp_path: Path) -> None:
    """SR-6: A leftover staging directory under clips/raw is reported as a violation."""
    # Arrange
    clips_root = tmp_path / "clips"
    _touch(clips_root / "raw" / ".clip-01.staging-1-1" / "frames" / "0001-x.png")

    # Act
    violations = _layout_violations(clips_root)

    # Assert
    assert len(violations) == 1
    assert violations[0].startswith("raw/.clip-01.staging")


def test_committed_clips_tree_has_no_layout_violations() -> None:
    """SR-6: The committed clips/ tree conforms to the catalogue layout."""
    # Arrange
    clips_root = DEMO_ROOT / "clips"
    if not clips_root.exists():
        pytest.skip("clips/ not present")

    # Act
    violations = _layout_violations(clips_root)

    # Assert
    assert violations == []


def test_gitignore_carries_scoped_negations_after_webp_ignore() -> None:
    """SR-5: .gitignore carries the three scoped negations after the *.webp ignore."""
    # Arrange
    lines = (DEMO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()

    # Act
    webp_indices = [idx for idx, line in enumerate(lines) if line.strip() == "*.webp"]
    webp_index = webp_indices[0] if webp_indices else None

    # Assert
    assert webp_index is not None, "*.webp ignore rule missing from .gitignore"
    for negation in NEGATIONS:
        matches = [idx for idx, line in enumerate(lines) if line.strip() == negation]
        assert len(matches) == 1, f"Expected {negation!r} once in .gitignore, found {matches}"
        assert matches[0] > webp_index, (
            f"Negation {negation!r} at line {matches[0] + 1} must appear after *.webp at line {webp_index + 1}"
        )


def test_no_module_level_mutable_containers_in_layout_guard() -> None:
    """SR-7: This layout guard module contains no module-level mutable containers."""
    # Arrange
    path = DEMO_ROOT / "tests" / "harness" / "test_catalogue_layout_guard.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    forbidden_types = (
        ast.List,
        ast.Dict,
        ast.Set,
        ast.ListComp,
        ast.DictComp,
        ast.SetComp,
    )
    forbidden_calls = frozenset(("list", "dict", "set"))

    # Act
    violations: list[str] = []
    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        for node in ast.walk(stmt):
            if isinstance(node, forbidden_types):
                violations.append(f"line {node.lineno}: {type(node).__name__}")
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in forbidden_calls
            ):
                violations.append(f"line {node.lineno}: call {node.func.id}()")

    # Assert
    assert violations == [], f"Mutable containers at module level: {violations}"
