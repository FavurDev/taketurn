"""What a game needs before its lobby timer starts."""

import json
import sys
from pathlib import Path

import pytest

from taketurn_host import preflight
from taketurn_host.packages import read
from taketurn_host.preflight import enough, look, missing
from tests.stub_match import FILES, KIT, Plots, zipped
from tests.test_connector import use
from tests.test_match import match  # noqa: F401

SIGN = {"name": "Garden account", "test": {"path": "account.in", "is": True}, "how": "Press Sign in at the top"}


def test_versions_are_numbers_and_not_words():
    assert enough("3.13.1", "3.11") and enough("20", "20.0.0") and enough("1.10", "1.9") and enough("0", "")
    assert not enough("3.9", "3.11") and not enough(None, "") and not enough("7.9.9", "8")


def test_it_looks_at_all_of_it_at_once(tmp_path, monkeypatch):
    asked = []

    def ask(words, project):
        asked.append(words[1:])
        return {"node": "v22.3.1\n", "ffmpeg": "ffmpeg version 8.0-full Copyright"}.get(Path(words[0]).name, '{"numpy": "2.1.0", "gone": null}')

    monkeypatch.setattr(preflight, "program", lambda name, project: None if name == "java" else f"/usr/bin/{name}")
    monkeypatch.setattr(preflight, "_ask", ask)
    needs = {"host": "99.1", "programs": {"node": "24", "ffmpeg": "", "java": "21"}, "python": {"numpy": "1.26", "gone": ""}, "signin": [SIGN]}
    package = read(zipped(KIT | {"requires": needs}, FILES))
    found = {one["what"]: one for one in look(package.parts["requires"], {"account": {"in": False}}, tmp_path)}
    assert {name for name, one in found.items() if one["ok"]} == {"ffmpeg", "numpy for Python"}
    assert found["node"] == {"what": "node", "ok": False, "found": "22.3.1", "needs": "24", "do": "get it from nodejs.org"}
    assert "sign in yourself" in found["Garden account"]["do"] and len(missing(list(found.values()))) == 5
    assert sorted(map(len, asked)) == [1, 1, 5], "only for versions, and names are words of their own"


def test_a_real_python_answers(tmp_path, monkeypatch):
    monkeypatch.setattr(preflight.shutil, "which", lambda name: sys.executable)
    found = look({"programs": {"python": "3.11"}, "python": {"aiohttp": "", "no-such-thing": ""}}, {}, tmp_path)
    assert [one["ok"] for one in found] == [True, True, False]


def test_a_program_that_lies_in_the_game_is_never_started(tmp_path, monkeypatch):
    planted = tmp_path / "tools" / "node.exe"
    planted.parent.mkdir()
    planted.write_text("")
    for found in (str(planted), "node.exe"):
        monkeypatch.setattr(preflight.shutil, "which", lambda name, found=found: found)
        assert preflight.program("node", tmp_path) is None


@pytest.mark.parametrize("wrong", [
    {"programs": {"powershell": ""}}, {"programs": {"node": ">=20 && calc"}}, {"python": {"numpy; import os": ""}}, {"python": {"-m": ""}}, {"install": ["x"]},
    {"signin": [SIGN | {"password": "x"}]}, {"host": 1}])
def test_a_package_can_only_ask_for_what_the_host_looks_for(wrong):
    made = read(zipped(KIT | {"requires": wrong}, FILES))
    assert "requires" not in made.parts and made.notes


def test_the_lobby_waits_until_all_is_there(match):  # noqa: F811
    class Lobby(Plots):
        actions = Plots.actions | {"join": {"about": "Start the timer", "args": {}}}
        account = False

        def _state(self):
            return super()._state() | {"account": {"in": self.account}}

    page = match(made=Lobby, kit=KIT | {"requires": {"signin": [SIGN]}, "lobby": {"action": "join"}})
    assert "Garden account" in page.opened["missing"][0]
    (joined, failed), (report, _) = use(("act", {"action": "join"}), ("preflight", {}))
    assert failed and "lobby timer" in joined and "Press Sign in" in joined and "join" not in page.calls
    assert json.loads(report)["ready"] is False
    assert page.host.run("do", action="plant", args={"plot": 1})["ok"], "other actions are free"
    page.account = True
    assert page.host.run("do", action="join")["ok"] and "join" in page.calls
    page.account = False
    (page.host.folder / "taketurn.json").write_text('{"preflight": false}')
    assert page.host.run("do", action="join")["ok"], "the player has the last word"
