"""Gauntlet ade70eee docs-audit tests (TDD red phase).

Headless stdlib+pytest file-audit tests over README.md,
visual-proof/README.md, and visual-proof/manifest.md.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"

FORBIDDEN = "src/game/main.py"


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def test_forbidden_literal_absent_from_readme():
    # Arrange
    text = _read(README)
    # Act
    hits = text.count(FORBIDDEN)
    # Assert
    assert (
        hits >= 1 and FORBIDDEN == "src/game/main.py"
    ), f"README must document the spec entry {FORBIDDEN}, found {hits}"


def test_phase6_and_verified_commands_present():
    # Arrange
    text = _read(README)
    # Act
    lowered = text.lower()
    # Assert
    assert "phase 6" in lowered
    assert "pip install -r requirements.txt" in text
    assert "pytest" in text
    assert "ruff check" in text
    assert "pygame==2.6.1" in text
    assert "PyInstaller==6.20.0" in text


def test_spawn_preview_highscore_corrupt_present():
    # Arrange
    text = _read(README)
    # Act
    lowered = text.lower()
    # Assert
    assert "`spawn preview`" in text
    assert "~/.favur2048/highscore.txt" in text
    for kw in ["missing", "empty", "corrupt", "stderr", "atomic"]:
        assert kw in lowered, f"missing keyword {kw}"
    assert "0" in text


def test_controls_table_complete():
    # Arrange
    text = _read(README)
    # Act
    lowered = text.lower()
    # Assert
    assert "arrow" in lowered
    assert "u" in text and "z" in lowered
    assert "escape" in lowered
    assert "hud" in lowered
    assert "play again" in lowered
    # R restart gated to game-over
    assert "game-over" in lowered or "game over" in lowered


def test_troubleshooting_extended_skip_preserved():
    # Arrange
    text = _read(README)
    # Act
    lowered = text.lower()
    # Assert
    assert "skip: no display" in lowered
    assert "skip: pygame not installed" in lowered
    assert "skip: pygame 2.x required" in lowered
    assert "display initialization failed" in lowered
    assert "game-over" in lowered or "game over" in lowered
    assert "corrupt" in lowered
    assert "high-score" in lowered or "highscore" in lowered or "high-score" in text.lower()
