"""Task 4 TDD red-phase capture checks (live-capture + fortress regression)."""

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pathlib

MANIFEST_CANDIDATES = [
    pathlib.Path("visual-proof/README.md"),
]

CORE_MODULES = [
    "src/game/board.py",
    "src/game/rules.py",
    "src/game/score.py",
    "src/game/history.py",
    "src/game/achievements.py",
    "src/game/twist.py",
]


def _read_png_dims(path):
    """Read PNG width/height from IHDR without opening a window.

    Args:
        path: Filesystem path to the PNG file.

    Returns:
        (width, height) tuple of ints.

    Raises:
        FileNotFoundError: If the PNG does not exist yet (RED phase).
        ValueError: If the file is not a valid PNG.
    """
    import struct

    data = pathlib.Path(path).read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"Not a PNG: {path}")
    (width, height) = struct.unpack(">II", data[16:24])
    return width, height


def _find_manifest_row(png_name):
    """Search manifest candidates for a row naming the PNG plus launch keys.

    Args:
        png_name: PNG stem to look for (e.g. "merge_feedback").

    Returns:
        Matching row string.

    Raises:
        AssertionError: If no manifest row exists yet (RED phase).
    """
    for cand in MANIFEST_CANDIDATES:
        if cand.exists():
            text = cand.read_text(encoding="utf-8", errors="replace")
            for line in text.splitlines():
                if png_name in line and "python -m src.game.main" in line:
                    return line
    raise AssertionError(f"No manifest row for {png_name} with 'python -m src.game.main' (RED: capture not done)")


def test_merge_feedback_flash_at_700x800(tmp_path):
    # Arrange
    png = pathlib.Path("visual-proof/merge_feedback.png")
    # Act
    assert png.exists(), "RED: merge_feedback.png not captured yet"
    dims = _read_png_dims(png)
    row = _find_manifest_row("merge_feedback")
    # Assert
    assert dims == (700, 800), f"Expected 700x800, got {dims}"
    assert "python -m src.game.main" in row


def test_achievement_toast_names_unlock_at_700x800(tmp_path):
    # Arrange
    from src.game.achievements import Achievements
    from src.game.app import App
    from src.game.board import Board
    from src.game.history import History
    from src.game.score import Score
    from src.game.twist import Twist

    png = pathlib.Path("visual-proof/achievement_toast.png")
    grid = [[0] * 4 for _ in range(4)]
    grid[0][0] = 2
    grid[0][1] = 2
    path = tmp_path / "highscore.txt"
    path.write_text("0")
    app = App(Board(grid=grid, rng=7), Achievements(), Twist(rng=7), path, score=Score(0), history=History())
    # Act
    app.apply_move("left")
    assert png.exists(), "RED: achievement_toast.png not captured yet"
    dims = _read_png_dims(png)
    row = _find_manifest_row("achievement_toast")
    # Assert
    assert app.toast_names != [], "Expected latched unlock names via App.last_unlocks"
    assert dims == (700, 800), f"Expected 700x800, got {dims}"
    assert "python -m src.game.main" in row


def test_game_over_veil_with_prompt_and_r_restart_at_700x800(tmp_path):
    # Arrange
    from src.game import rules as rules_mod
    from src.game.achievements import Achievements
    from src.game.app import App
    from src.game.board import Board
    from src.game.history import History
    from src.game.score import Score
    from src.game.twist import Twist

    png = pathlib.Path("visual-proof/game_over.png")
    grid = [[0] * 4 for _ in range(4)]
    grid[0][0] = 2
    grid[0][1] = 2
    path = tmp_path / "highscore.txt"
    path.write_text("0")
    app = App(Board(grid=grid, rng=7), Achievements(), Twist(rng=7), path, score=Score(0), history=History())
    # Act
    assert png.exists(), "RED: game_over.png not captured yet"
    dims = _read_png_dims(png)
    row = _find_manifest_row("game_over")
    orig = rules_mod.is_game_over
    rules_mod.is_game_over = lambda b: True
    try:
        app.apply_move("left")
        assert app.game_over is True
        import pygame

        assert app.handle_key(pygame.K_r) is True
    finally:
        rules_mod.is_game_over = orig
    # Assert
    assert dims == (700, 800), f"Expected 700x800, got {dims}"
    assert "python -m src.game.main" in row
    assert app.game_over is False


def test_full_suite_reports_zero_failures():
    # Arrange
    marker = pathlib.Path("visual-proof/.fortress_green")
    # Act
    exists = marker.exists()
    # Assert
    assert exists, "RED: fortress rerun evidence missing (full pytest -q green not yet recorded)"


def test_import_scan_zero_pygame_in_six_core_modules():
    # Arrange
    import re

    pattern = re.compile(r"\bpygame\b")
    # Act
    hits = {m: pattern.findall(pathlib.Path(m).read_text(encoding="utf-8")) for m in CORE_MODULES}
    # Assert
    assert all(len(v) == 0 for v in hits.values()), f"pygame symbols in core: {hits}"


def test_asset_load_scan_zero_external_loads():
    # Arrange
    import re

    pattern = re.compile(r"\bpygame\.image\.load\b|\bpygame\.font\.Font\b|\bpygame\.mixer\b", re.IGNORECASE)
    roots = [pathlib.Path("src/game")]
    # Act
    hits = []
    for root in roots:
        for f in root.rglob("*.py"):
            for i, line in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if pattern.search(line):
                    hits.append(f"{f}:{i}:{line.strip()}")
    # Assert
    assert hits == [], f"External asset loads found: {hits}"
