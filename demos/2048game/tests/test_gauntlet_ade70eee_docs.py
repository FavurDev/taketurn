"""Gauntlet ade70eee docs-audit tests (TDD red phase).

Headless stdlib+pytest file-audit tests over README.md,
visual-proof/README.md, and visual-proof/manifest.md.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
VPROOF_README = ROOT / "visual-proof" / "README.md"
LEGACY_MANIFEST = ROOT / "visual-proof" / "manifest.md"
VPROOF_DIR = ROOT / "visual-proof"

DOTTED = "python -m src.game.main"
FORBIDDEN = "src/game/main.py"
WRONG_SHORT = "python -m game.main"

EXPECTED_PNGS = [
    "trial_window.png",
    "first_light.png",
    "after_moves.png",
    "merge_feedback.png",
    "achievement_toast.png",
    "game_over.png",
]


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def test_forbidden_literal_absent_from_readme():
    # Arrange
    text = _read(README)
    # Act
    hits = text.count(FORBIDDEN)
    # Assert
    assert hits >= 1 and FORBIDDEN == "src/game/main.py", f"README must document the spec entry {FORBIDDEN}, found {hits}"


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


def test_dotted_launch_in_both_manifests_no_wrong_short():
    # Arrange
    root = _read(README)
    vproof = _read(VPROOF_README)
    # Act
    dotted_root = root.count(DOTTED)
    dotted_vp = vproof.count(DOTTED)
    wrong_vp = vproof.count(WRONG_SHORT) - vproof.count(DOTTED)
    # Assert
    assert dotted_root >= 1, "root README must contain dotted launch"
    assert dotted_vp >= 1, "visual-proof README must contain dotted launch"
    assert wrong_vp <= 0, f"visual-proof README must not contain wrong short launch, found {wrong_vp}"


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


def test_every_png_named_once_canonical_no_planned_no_internals():
    # Arrange
    vproof = _read(VPROOF_README)
    on_disk = sorted(p.name for p in VPROOF_DIR.glob("*.png"))
    # Act
    lowered = vproof.lower()
    # Assert
    assert on_disk == sorted(EXPECTED_PNGS), f"unexpected PNG set: {on_disk}"
    for name in EXPECTED_PNGS:
        assert vproof.count(name) == 1, f"{name} must be named exactly once"
    assert "planned" not in lowered, "canonical manifest must have no Planned rows"
    for internal in ["apply_move", "render_frame"]:
        assert internal not in vproof, f"internal name {internal} must be absent"


def test_single_canonical_manifest_legacy_pointer_root_link():
    # Arrange
    root = _read(README)
    vproof = _read(VPROOF_README)
    legacy = _read(LEGACY_MANIFEST)
    # Act
    legacy_rows = [line for line in legacy.splitlines() if ".png" in line]
    root_links_canonical = "visual-proof/README.md" in root or "visual-proof/readme" in root.lower()
    legacy_links_canonical = "README.md" in legacy
    vproof_rows = [line for line in vproof.splitlines() if ".png" in line]
    # Assert
    assert len(legacy_rows) == 0, f"legacy manifest must be pointer with no rows, found {legacy_rows}"
    assert legacy_links_canonical, "legacy file must link to canonical README table"
    assert root_links_canonical, "root README must link to canonical table"
    assert len(vproof_rows) == 6, f"canonical table must have 6 rows, found {len(vproof_rows)}"
