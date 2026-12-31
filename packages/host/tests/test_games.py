"""Each game's taketurn.json, checked without a browser."""

import json
from pathlib import Path

import pytest

from taketurn_host.project import Project

GAMES = Path(__file__).resolve().parents[3] / "games"


@pytest.mark.parametrize("file", sorted(GAMES.glob("*/taketurn.json")), ids=lambda file: file.parent.name)
def test_every_key_of_the_game_can_be_pressed(file, tmp_path):
    assert Project(file.parent, tmp_path).config() == json.loads(file.read_text(encoding="utf-8"))
