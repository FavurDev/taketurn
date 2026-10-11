"""Ruff gate verification tests for Phase 6 Sprint 1 Fix 1 (TDD red phase).

Covers pseudocode T1 (lint gate), T8 subset (import smoke), T9 (forbidden-change guard).
Headless, stdlib + pytest only, no GUI.
"""

import subprocess
import sys


def test_ruff_check_exits_zero():
    # Arrange: clean tree expected after Fix 1 passes.
    # Act: run whole-tree lint check once.
    result = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "."],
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
    from pathlib import Path

    text = Path(".github/workflows/ci.yml").read_text(encoding="utf-8")
    # Assert: lint step still runs bare whole-tree check.
    assert "ruff check ." in text
