"""T1 repair-reopen red-phase verification suite (Fixes 2 and 4)."""

from __future__ import annotations

import ast
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SPIKE_FILE = (
    REPO_ROOT
    / "demos"
    / "2048game"
    / "taketurn-demo"
    / "tests"
    / "spikes"
    / "test_docs_alignment.py"
)
RUNNER_FILE = REPO_ROOT / "scripts" / "clean_copy_shard_run.py"
PRECOMMIT_FILE = REPO_ROOT / ".pre-commit-config.yaml"
JAR_PATH = "fixtures/ttic/java/app.jar"
FROZEN_PATHS = ["src/taketurn/", "src/game/", "demos/2048game/src/game/"]
RUNNER_FUNCS = [
    "run",
    "get_copy_root",
    "do_setup",
    "list_shards",
    "slug",
    "parse_output",
    "do_shard",
    "main",
]


def _assigned_but_unused(source: str) -> set[str]:
    # Arrange/Act helper: collect assigned names never loaded.
    tree = ast.parse(source)
    assigned: dict[str, int] = {}
    loaded: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            if isinstance(node.ctx, ast.Store):
                assigned.setdefault(node.id, 0)
                assigned[node.id] += 1
            elif isinstance(node.ctx, ast.Load):
                loaded.add(node.id)
    return {name for name in assigned if name not in loaded}


def test_f841_demo_readme_absent():
    # Arrange: read spike file source.
    # Act: scan for unused assignments.
    # Assert: demo_readme is not assigned-but-unused.
    src = SPIKE_FILE.read_text(encoding="utf-8")
    assert "demo_readme" not in _assigned_but_unused(src), "F841 demo_readme still present"


def test_f841_idx_absent():
    # Arrange: read spike file source.
    # Act: scan for unused assignments.
    # Assert: idx is not assigned-but-unused.
    src = SPIKE_FILE.read_text(encoding="utf-8")
    assert "idx" not in _assigned_but_unused(src), "F841 idx still present"


def test_spike_assertions_preserved():
    # Arrange: read spike file source.
    # Act: parse AST, collect function defs.
    # Assert: harness test and its assertions still present.
    src = SPIKE_FILE.read_text(encoding="utf-8")
    tree = ast.parse(src)
    funcs = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    assert "test_repo_docs_link_harness" in funcs
    assert src.count("assert") >= 4, "spike assertions were altered"


def test_shard_runner_ruff_format_clean():
    # Arrange: runner path exists.
    # Act: run ruff format --check (not nested pytest).
    # Assert: exit 0, no would-reformat.
    proc = subprocess.run(
        ["ruff", "format", "--check", str(RUNNER_FILE)], capture_output=True, text=True, timeout=60
    )
    assert proc.returncode == 0, f"runner not format-clean: {proc.stdout}{proc.stderr}"


def test_shard_runner_logic_intact():
    # Arrange: read runner source.
    # Act: check each expected function def present.
    # Assert: all eight functions present.
    src = RUNNER_FILE.read_text(encoding="utf-8")
    tree = ast.parse(src)
    funcs = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    for name in RUNNER_FUNCS:
        assert name in funcs, f"runner function missing: {name}"


def test_ruff_format_hook_excludes_frozen():
    # Arrange: read pre-commit config text.
    # Act: extract ruff-format hook block.
    # Assert: hook-level exclude covers all three frozen paths.
    text = PRECOMMIT_FILE.read_text(encoding="utf-8")
    fmt_idx = text.find("ruff-format")
    assert fmt_idx != -1, "ruff-format hook missing"
    block = text[fmt_idx : fmt_idx + 600]
    assert "exclude" in block, "ruff-format hook has no exclude"
    for frozen in FROZEN_PATHS:
        assert frozen.rstrip("/") in block, f"frozen path not excluded: {frozen}"


def test_ruff_lint_hook_not_excluded():
    # Arrange: read pre-commit config text.
    # Act: extract ruff lint hook block (before ruff-format).
    # Assert: lint hook carries no frozen-path exclude.
    text = PRECOMMIT_FILE.read_text(encoding="utf-8")
    fmt_idx = text.find("ruff-format")
    head = text[:fmt_idx]
    assert "id: ruff" in head, "ruff lint hook missing"
    for frozen in FROZEN_PATHS:
        assert frozen not in head, f"lint hook must not exclude {frozen}"


def test_app_jar_unmodified():
    # Arrange: repo root as cwd.
    # Act: git status porcelain on jar path.
    # Assert: empty output (unmodified).
    proc = subprocess.run(
        ["git", "status", "--porcelain", JAR_PATH],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=str(REPO_ROOT),
    )
    assert proc.stdout.strip() == "", f"app.jar modified: {proc.stdout.strip()}"


def test_throwaway_helpers_absent():
    # Arrange: glob scripts dir.
    # Act: collect t3_* and t6 helper paths.
    # Assert: none exist on disk.
    t3 = list((REPO_ROOT / "scripts").glob("t3_*.py"))
    t6 = REPO_ROOT / "scripts" / "t6_shard_sweep.py"
    found = [p.name for p in t3] + ([t6.name] if t6.exists() else [])
    assert found == [], f"throwaway helpers still present: {found}"
