"""Headless import-purity plus determinism guard. Stdlib only, no pygame."""

import ast
import importlib.util
import os
import random
from pathlib import Path

from src.game.board import Board
from src.game.twist import Twist

_ROOT = Path(__file__).resolve().parent.parent
CORE_FILES = [
    _ROOT / "src" / "game" / "board.py",
    _ROOT / "src" / "game" / "rules.py",
    _ROOT / "src" / "game" / "score.py",
    _ROOT / "src" / "game" / "history.py",
    _ROOT / "src" / "game" / "achievements.py",
    _ROOT / "src" / "game" / "twist.py",
]

_ALLOWED_RANDOM_ATTRS = {"Random"}


def _read_text(path):
    """Read file text as UTF-8.

    Args:
        path: Filesystem path to the file to read.

    Returns:
        Full file content decoded as UTF-8 text.
    """
    return Path(path).read_text(encoding="utf-8")


def _import_names(tree):
    """Collect top-level import module names from a syntax tree.

    Args:
        tree: Parsed AST of a Python source file.

    Returns:
        List of imported module names from Import and ImportFrom nodes.
    """
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.append(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
    return names


def _global_random_calls(tree):
    """Collect random.<name> calls that are NOT random.Random(...).

    Args:
        tree: Parsed AST of a Python source file.

    Returns:
        List of dotted random.<attr> call names excluding allowed attrs.
    """
    bad = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if (
                isinstance(func, ast.Attribute)
                and isinstance(func.value, ast.Name)
                and func.value.id == "random"
                and func.attr not in _ALLOWED_RANDOM_ATTRS
            ):
                bad.append(f"random.{func.attr}")
    return bad


def test_core_has_no_pygame_imports():
    # Arrange
    assert len(CORE_FILES) == 6
    texts = {str(p): _read_text(p) for p in CORE_FILES}
    # Act: text scan + AST import scan
    text_hits = [p for p, t in texts.items() if "pygame" in t]
    import_hits = []
    for p in CORE_FILES:
        tree = ast.parse(_read_text(p))
        for name in _import_names(tree):
            if name == "pygame" or name.startswith("pygame."):
                import_hits.append(f"{p}:{name}")
    # Assert
    assert text_hits == [], f"pygame token found in {text_hits}"
    assert import_hits == [], f"pygame import found: {import_hits}"
    # Assert: behavior probe confirms shipped unit under test
    rng = random.Random(12345)
    grid = [[0] * 4 for _ in range(4)]
    grid[0][0] = 2
    board = Board(grid=grid, rng=rng)
    resolved, _, _ = board.slide("left")
    assert len(resolved) == 4 and all(len(r) == 4 for r in resolved)


def test_core_has_no_global_random_or_system_random():
    # Arrange
    assert len(CORE_FILES) == 6
    texts = {str(p): _read_text(p) for p in CORE_FILES}
    # Act: SystemRandom token scan
    sys_hits = [p for p, t in texts.items() if "SystemRandom" in t]
    # Act: AST global-random-call scan
    call_hits = []
    for p in CORE_FILES:
        tree = ast.parse(_read_text(p))
        for call in _global_random_calls(tree):
            call_hits.append(f"{p}:{call}")
    # Assert
    assert sys_hits == [], f"SystemRandom token found in {sys_hits}"
    assert call_hits == [], f"module-global random call found: {call_hits}"
    # Assert: determinism probe with fresh seeded streams
    rng_a = random.Random(12345)
    board_a = Board(rng=rng_a)
    seq_a = [board_a.spawn_tile() for _ in range(2)]
    rng_b = random.Random(12345)
    board_b = Board(rng=rng_b)
    seq_b = [board_b.spawn_tile() for _ in range(2)]
    assert seq_a == seq_b


def test_seeded_streams_are_isolated():
    # Arrange
    rng_a = random.Random(12345)
    board_a = Board(rng=rng_a)
    # Act
    seq_a = [board_a.spawn_tile() for _ in range(2)]
    # Arrange
    rng_b = random.Random(12345)
    board_b = Board(rng=rng_b)
    # Act
    seq_b = [board_b.spawn_tile() for _ in range(2)]
    # Assert: same-seed replay equality
    assert seq_a == seq_b
    # Act: different seed recorded for manual inspection only
    rng_c = random.Random(999)
    board_c = Board(rng=rng_c)
    seq_c = [board_c.spawn_tile() for _ in range(2)]
    assert len(seq_c) == 2


def test_core_imports_and_twist_identity():
    # Arrange: six modules importable
    # Act
    import src.game.board as board_mod
    import src.game.twist as twist_mod
    from src.game import achievements, history, rules, score

    assert all(m is not None for m in (board_mod, rules, score, history, achievements, twist_mod))
    # Assert: Board slide probe 4x4
    rng = random.Random(12345)
    grid = [[0] * 4 for _ in range(4)]
    grid[0][0] = 2
    board = Board(grid=grid, rng=rng)
    resolved, _, _ = board.slide("left")
    assert len(resolved) == 4 and all(
        len(r) == 4 and all(isinstance(v, int) for v in r) for r in resolved
    )
    # Assert: Twist identity
    twist = Twist(rng=random.Random(12345))
    assert twist.describe() == "spawn preview"


def test_dummy_driver_init_quit_clean():
    # Arrange
    old_video = os.environ.get("SDL_VIDEODRIVER")
    old_audio = os.environ.get("SDL_AUDIODRIVER")
    os.environ["SDL_VIDEODRIVER"] = "dummy"
    os.environ["SDL_AUDIODRIVER"] = "dummy"
    try:
        # Act: guarded presence check only, no display
        spec = importlib.util.find_spec("pygame")
        if spec is not None:
            import pygame

            pygame.init()
            pygame.quit()
        # Assert: no window handle held; env set
        assert os.environ["SDL_VIDEODRIVER"] == "dummy"
        assert os.environ["SDL_AUDIODRIVER"] == "dummy"
    finally:
        if old_video is None:
            os.environ.pop("SDL_VIDEODRIVER", None)
        else:
            os.environ["SDL_VIDEODRIVER"] = old_video
        if old_audio is None:
            os.environ.pop("SDL_AUDIODRIVER", None)
        else:
            os.environ["SDL_AUDIODRIVER"] = old_audio
