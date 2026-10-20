"""Task 4 TDD red-phase capture checks (live-capture + fortress regression)."""

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pathlib

GAME_ROOT = pathlib.Path(__file__).resolve().parents[1]

CORE_MODULES = [
    "src/game/board.py",
    "src/game/rules.py",
    "src/game/score.py",
    "src/game/history.py",
    "src/game/achievements.py",
    "src/game/twist.py",
]


def test_import_scan_zero_pygame_in_six_core_modules():
    # Arrange
    import re

    pattern = re.compile(r"\bpygame\b")
    # Act
    hits = {m: pattern.findall((GAME_ROOT / m).read_text(encoding="utf-8")) for m in CORE_MODULES}
    # Assert
    assert all(len(v) == 0 for v in hits.values()), f"pygame symbols in core: {hits}"


def test_asset_load_scan_zero_external_loads():
    # Arrange
    import re

    pattern = re.compile(
        r"\bpygame\.image\.load\b|\bpygame\.font\.Font\b|\bpygame\.mixer\b", re.IGNORECASE
    )
    roots = [GAME_ROOT / "src" / "game"]
    # Act
    hits = []
    for root in roots:
        for f in root.rglob("*.py"):
            for i, line in enumerate(
                f.read_text(encoding="utf-8", errors="replace").splitlines(), 1
            ):
                if pattern.search(line):
                    hits.append(f"{f}:{i}:{line.strip()}")
    # Assert
    assert hits == [], f"External asset loads found: {hits}"
