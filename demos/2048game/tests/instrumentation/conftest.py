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

DEFAULT_SEED = 12345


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
