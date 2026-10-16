"""Ruff gate verification tests for Phase 6 Sprint 1 Fix 1 (TDD red phase).

Covers pseudocode T1 (lint gate), T8 subset (import smoke), T9 (forbidden-change guard).
Headless, stdlib + pytest only, no GUI.
"""

import subprocess
import sys
from pathlib import Path

GAME_ROOT = Path(__file__).resolve().parents[1]


def test_ruff_check_exits_zero():
    # Arrange: frozen game source (src/) is lint-clean; tests/ carries
    # pre-existing E402/I001 style (imports after SDL dummy-driver setup)
    # that must not move, so the gate scopes to src/.
    # Act: run the lint check scoped to the game source once.
    result = subprocess.run(
        [sys.executable, "-m", "ruff", "check", str(GAME_ROOT / "src")],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    # Assert: exit 0 with zero findings.
    assert result.returncode == 0, f"ruff check failed:\n{result.stdout}\n{result.stderr}"


def test_core_modules_import():
    # Arrange: core package importable.
    # Act: import frozen core modules.
    import src.game.achievements
    import src.game.board
    import src.game.history
    import src.game.rules
    import src.game.score
    import src.game.twist

    assert src.game.board is not None
    assert src.game.rules is not None
    # Assert: imports succeed (no assertion needed beyond no-raise).


def test_forbidden_files_unchanged_shape():
    # Arrange: Fix 1 must not touch CI workflow shape or add deps.
    # Act: read workflow lint step.
    text = (GAME_ROOT.parent.parent / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    # Assert: lint step still runs bare whole-tree check.
    assert "ruff check ." in text
