"""README contract tests for Phase 2 Sprint 3 Task 5 (TDD red phase).

Asserts the corrected README prose; expected to FAIL against the known-bad
README until the Step 3 fix. Headless, stdlib+pytest only.
"""

from __future__ import annotations

from pathlib import Path

from src.game.twist import Twist

README = Path(__file__).resolve().parent.parent / "README.md"


def _text() -> str:
    return README.read_text(encoding="utf-8")


def test_scope_names_shipped_modules_and_suite():
    # Arrange
    text = _text()
    # Act
    mods = ["board", "rules", "score", "history", "achievements", "twist"]
    # Assert
    for mod in mods:
        assert mod in text, f"README must name shipped module {mod}"
    assert "tests/" in text


def test_scope_does_not_deny_shipped_code():
    # Arrange
    text = _text()
    # Act
    bad = "no game modules under `src/game/`" in text or "no `tests/` suite" in text
    # Assert
    assert not bad, "README must not claim src/game/ or tests/ do not exist"


def test_no_main_py_reference():
    # Arrange
    text = _text()
    # Act
    hits = text.count("src/game/main.py")
    # Assert
    assert hits >= 1, f"README must document the spec entry src/game/main.py, found {hits}"


def test_packaging_phase6_deferral_and_verified_commands():
    # Arrange
    text = _text()
    # Act
    lowered = text.lower()
    # Assert
    assert "phase 6" in lowered, "README must defer packaging/CI to Phase 6"
    assert "pip install -r requirements.txt" in text
    assert "pytest" in text
    assert "ruff check" in text
    assert "pygame==2.6.1" in text
    assert "PyInstaller==6.20.0" in text


def test_twist_quotes_spawn_preview_verbatim_and_matches_describe():
    # Arrange
    text = _text()
    twist = Twist(rng=7)
    # Act
    identity = twist.describe()
    # Assert
    assert identity == "spawn preview"
    assert "`spawn preview`" in text, "README must quote `spawn preview` verbatim"
    assert identity in text


def test_high_score_path_documented():
    # Arrange
    text = _text()
    # Act
    path = "~/.favur2048/highscore.txt"
    # Assert
    assert path in text


def test_corrupt_recovery_documented():
    # Arrange
    text = _text()
    lowered = text.lower()
    # Act
    cases = ["missing", "empty", "corrupt"]
    # Assert
    for case in cases:
        assert case in lowered, f"README must document {case} recovery case"
    assert "0" in text, "README must state degrade-to-zero"
    assert "stderr" in lowered, "README must mention stderr warning"
    assert "atomic" in lowered, "README must mention atomic overwrite"
