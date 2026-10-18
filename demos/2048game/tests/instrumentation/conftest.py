"""Headless seeded App fixtures for instrumentation core-state tests. Stdlib only, no pygame."""

import os
import random

import pytest
from src.game.achievements import Achievements
from src.game.app import App
from src.game.board import Board
from src.game.history import History
from src.game.score import Score
from src.game.twist import Twist

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

_ENV_LEAK_PREFIXES = ("TAKETURN_", "FAVUR2048_")


def _watched_env_snapshot():
    """Snapshot watched enablement vars (keys and values)."""
    return {k: v for k, v in os.environ.items() if k.startswith(_ENV_LEAK_PREFIXES)}


@pytest.fixture(autouse=True)
def _no_env_leak(monkeypatch):
    """Fail any test leaving TAKETURN_*/FAVUR2048_* vars changed.

    monkeypatch-managed changes are explicitly undone before the
    comparison, so legitimate monkeypatch.setenv/delenv use passes.
    Failure message names keys only, never values.
    """
    before = _watched_env_snapshot()
    yield
    monkeypatch.undo()
    after = _watched_env_snapshot()
    leaked = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    if leaked:
        pytest.fail("test leaked environment variables: " + ", ".join(leaked))


DEFAULT_SEED = 12345


def snapshot(app):
    """Capture an alias-free picture of the live game model plus high-score bytes."""
    raw_grid = getattr(getattr(app, "board", None), "_grid", None)
    grid_copy = [list(row) for row in raw_grid] if raw_grid is not None else None
    score_value = getattr(getattr(app, "score", None), "value", None)
    best_value = getattr(app, "best", None)
    move_count_value = getattr(app, "move_count", None)
    game_over_value = getattr(app, "game_over", None)
    running_value = getattr(app, "running", None)
    history = getattr(app, "history", None)
    depth_fn = getattr(history, "depth", None)
    history_depth_value = depth_fn() if callable(depth_fn) else None
    path_value = getattr(app, "high_score_path", None)
    norm_path = None if path_value is None else os.fspath(path_value)
    achievements = getattr(app, "achievements", None)
    unlocked = getattr(achievements, "unlocked", None) if achievements is not None else None
    achievements_value = tuple(sorted(unlocked)) if unlocked is not None else ()
    twist = getattr(app, "twist", None)
    peek_fn = getattr(twist, "peek", None)
    twist_preview_value = peek_fn() if callable(peek_fn) else None
    if path_value is None:
        high_score_bytes = None
    else:
        try:
            with open(path_value, "rb") as handle:
                high_score_bytes = handle.read()
        except FileNotFoundError:
            high_score_bytes = None
        except OSError:
            high_score_bytes = "<unreadable>"
    return {
        "grid": grid_copy,
        "score": score_value,
        "best": best_value,
        "move_count": move_count_value,
        "history_depth": history_depth_value,
        "game_over": game_over_value,
        "running": running_value,
        "high_score_path": norm_path,
        "achievements": achievements_value,
        "twist_preview": twist_preview_value,
        "high_score_bytes": high_score_bytes,
    }


@pytest.fixture(name="snapshot")
def _snapshot_fixture():
    """Return the snapshot helper function."""
    return snapshot


def build_app(seed, high_score_path):
    """Build a headless, seeded App without initialize() or reset_run()."""
    rng = random.Random(seed)
    board = Board(grid=[[0] * 4 for _ in range(4)], rng=rng)
    twist = Twist(rng=rng)
    achievements = Achievements()
    score = Score(0)
    history = History()
    app = App(board, achievements, twist, high_score_path, score=score, history=history)
    board.spawn_tile()
    board.spawn_tile()
    twist.apply(board)
    return app


@pytest.fixture
def seeded_app(tmp_path):
    """Function-scoped headless App with seed 12345 and tmp high-score path."""
    return build_app(DEFAULT_SEED, tmp_path / "high_score.json")


@pytest.fixture
def app_factory():
    """Factory building independent seeded Apps: factory(seed, path) -> App."""

    def _make(seed, path):
        return build_app(seed, path)

    return _make


@pytest.fixture
def seeded_port(seeded_app):
    """ModelPort wrapped around the seeded_app fixture."""
    from src.instrumentation.core.model_port import ModelPort

    return ModelPort(seeded_app)
