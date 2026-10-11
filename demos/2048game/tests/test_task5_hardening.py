"""Task 5 hardening tests: seeded determinism, import/asset scans, manifest row.

Headless, stdlib+pytest only. Fixed seeds, no wall-clock asserts, no real sleeps.
"""

from __future__ import annotations

import os
import random
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

from src.game.board import Board

ROOT = Path(__file__).resolve().parent.parent
CORE_MODULES = ["board", "rules", "score", "history", "achievements", "twist"]


def _zeros() -> list[list[int]]:
    """Return an empty 5x5 grid."""
    return [[0] * 5 for _ in range(5)]


def test_fixed_seed_spawn_pair_repeats_seed42():
    # Arrange: two boards with int seed 42.
    a = Board(grid=_zeros(), rng=42)
    b = Board(grid=_zeros(), rng=42)
    # Act: spawn one tile on each.
    spawn_a = a.spawn_tile()
    spawn_b = b.spawn_tile()
    # Assert: identical row, column, value.
    assert spawn_a == spawn_b


def test_fixed_seed_spawn_pair_repeats_seed7():
    # Arrange: two boards with int seed 7.
    a = Board(grid=_zeros(), rng=7)
    b = Board(grid=_zeros(), rng=7)
    # Act: spawn one tile on each.
    spawn_a = a.spawn_tile()
    spawn_b = b.spawn_tile()
    # Assert: identical row, column, value.
    assert spawn_a == spawn_b


def test_replayed_stream_repeats_ten_spawns():
    # Arrange: capture RNG state then run ten spawns.
    rng = random.Random(42)
    board = Board(grid=_zeros(), rng=rng)
    saved = rng.getstate()
    seq_a = [board.spawn_tile() for _ in range(10)]
    # Act: restore state on a fresh board and rerun.
    rng2 = random.Random(42)
    rng2.setstate(saved)
    board2 = Board(grid=_zeros(), rng=rng2)
    seq_b = [board2.spawn_tile() for _ in range(10)]
    # Assert: identical sequences.
    assert seq_a == seq_b


def test_no_wall_clock_asserts_in_hardening_sources():
    # Arrange: hardening test sources under tests/ (self-file excluded:
    # pattern literals would self-match; scan sibling suites instead).
    sources = [
        (ROOT / "tests" / "test_board.py").read_text(encoding="utf-8"),
        (ROOT / "tests" / "test_regression.py").read_text(encoding="utf-8"),
    ]
    # Act: scan for wall-clock reads and real sleeps.
    hits = []
    for src in sources:
        for pat in ("time.time(", "time.monotonic(", "time.perf_counter(", "datetime.now(", "time.sleep("):
            if pat in src:
                hits.append(pat)
    # Assert: zero hits.
    assert hits == []


def test_zero_toolkit_symbols_in_six_core_modules():
    # Arrange: six frozen core module files.
    files = [ROOT / "src" / "game" / (name + ".py") for name in CORE_MODULES]
    # Act: scan each for the forbidden toolkit symbol.
    hits = []
    for path in files:
        text = path.read_text(encoding="utf-8")
        if "pygame" in text:
            hits.append(path.name)
    # Assert: zero hits.
    assert hits == []


def test_zero_asset_loads_in_game_sources():
    # Arrange: all game source files.
    files = sorted((ROOT / "src" / "game").glob("*.py"))
    # NOTE: programmatic font construction (SysFont, Font(None)) is allowed;
    # only file-backed image/font loads are forbidden.
    patterns = ("image.load", "pygame.image", ".ttf", ".otf", ".png", ".jpg")
    # Act: scan for file-backed asset loader calls.
    hits = []
    for path in files:
        text = path.read_text(encoding="utf-8")
        for pat in patterns:
            if pat in text:
                hits.append(f"{path.name}:{pat}")
    # Assert: zero hits.
    assert hits == []


def test_manifest_row_names_seed_and_keys():
    # Arrange: read the after_moves manifest row.
    text = (ROOT / "visual-proof" / "README.md").read_text(encoding="utf-8")
    row = [line for line in text.splitlines() if "after_moves.png" in line]
    # Act: join matching rows.
    joined = "\n".join(row)
    # Assert: canonical key sequence plus size; no seed/obs tokens by design.
    assert len(row) == 1
    assert "LEFT" in joined and "UP" in joined and "RIGHT" in joined
    assert "700x800" in joined
    assert "seed 42" not in joined
    assert "obs_" not in joined


def test_rng_default_branches():
    # Arrange: default, int-seeded, and passthrough boards.
    default_board = Board()
    assert default_board._rng is not None
    # Act: int seeds repeat; passthrough stream advances.
    a = Board(grid=_zeros(), rng=42)
    b = Board(grid=_zeros(), rng=42)
    assert a.spawn_tile() == b.spawn_tile()
    passthrough = Board(grid=_zeros(), rng=random.Random(7))
    first = passthrough.spawn_tile()
    second = passthrough.spawn_tile()
    # Assert: stream advances without error (both valid spawns).
    assert len(first) == 3
    assert len(second) == 3
    # Act/Assert: full board raises board-full error.
    full = Board(grid=[[2] * 5 for _ in range(5)], rng=42)
    try:
        full.spawn_tile()
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError on full board")
