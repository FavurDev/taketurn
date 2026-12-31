"""The host's connector, and the log of tries. A real MCP client, once over real stdio."""

import asyncio
import json
import os
import subprocess
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path

from mcp import Client

from taketurn_host import story
from taketurn_host.cli import words
from taketurn_host.connector import connector
from tests.test_engine import IMPORT, WALK, play  # noqa: F401
from tests.test_window import DODGE

HOST = Path(__file__).parents[1]


def use(*calls):
    """Call tools, one after the other: the text of each answer, and if it failed."""
    async def go():
        async with Client(connector()) as host:
            answers = [await host.call_tool(name, args) for name, args in calls]
            return [("".join(getattr(part, "text", "[picture]") for part in one.content), bool(one.is_error)) for one in answers]

    return asyncio.run(go())


def test_an_agent_plays_through_the_connector(play):  # noqa: F811
    play.open(ends=20, result="won")
    about, state, wrote, ran, listed, saved, tested = use(
        ("describe", {}), ("get_state", {"path": "player.health"}), ("write_script", {"text": DODGE}), ("run", {"seed": 3}),
        ("attempts", {}), ("save_test", {"name": "walk"}), ("run_tests", {}))
    for text, failed in (about, state, wrote, ran, listed, saved, tested):
        assert not failed, text
    assert "dash" in json.loads(about[0])["actions"] and state[0] == "80"
    assert play.script.read_text() == DODGE
    assert json.loads(wrote[0])["rules"] == ["Dash when it is near", "Otherwise walk"]
    assert (json.loads(ran[0])["result"], json.loads(ran[0])["seed"]) == ("won", 3)
    assert json.loads(listed[0])[-1]["n"] == json.loads(ran[0])["n"]
    assert (json.loads(tested[0])["passed"], json.loads(tested[0])["failed"]) == (1, 0)


def test_an_agent_acts_many_times_and_looks_back(play):  # noqa: F811
    play.open()
    many, one, back, seen = use(("act_many", {"lines": ["move x=1 z=0", "fly"]}), ("act", {"action": "strike", "state": True}),
                                ("history", {"last": 2}), ("get_state", {"picture": True}))
    first, second = map(json.loads, many[0].splitlines())
    assert (first["line"], first["ok"], second["ok"]) == ("move x=1 z=0", True, False) and "fly" in second["error"]
    assert json.loads(one[0])["state"]["player"]["health"] == 80
    assert "fly: This game has no action" in back[0] and "strike" in back[0]
    assert seen[0].endswith("window.png[picture]")


def test_a_failure_says_the_same_as_the_command(play):  # noqa: F811
    play.open()
    play.save(WALK)
    command = play.host.run("do", action="fly")
    (act, failed), (write, bad) = use(("act", {"action": "fly"}), ("write_script", {"text": IMPORT + "def broken(:\n"}))
    assert failed and act.endswith(f"{command['error']}\nTry: {command['try']}")
    assert bad and "did not save it" in write
    assert play.script.read_text() == WALK, "a script that does not load never replaces one that does"


def test_the_commands_for_a_person_are_not_tools():
    names = {one.name for one in asyncio.run(connector().list_tools())}
    assert not names & {"allow", "associate", "shutdown"}


def test_what_changed_between_two_scripts():
    other = DODGE.replace("0.5", "0.4")
    assert story.changed(DODGE, other) == {"changed": ["Dash when it is near"]}
    assert story.changed(WALK, DODGE) == {"new": ["Dash when it is near", "Otherwise walk"], "gone": ["Walk"]}
    assert story.changed(DODGE, DODGE + "# a note\n") == {}
    assert story.changed(DODGE, DODGE + "FAR = 3\n") == {"other": True}


def test_a_stand_in_agent_keeps_trying(play, tmp_path, monkeypatch):  # noqa: F811
    """Over stdio, as a harness does it: it loses, changes a rule, and tries again while the host keeps trying."""
    game = play.open(ends=30)
    # The next try begins as soon as the save is there. On a busy PC a fixed pause may end before that.
    engine, over = play.engine, threading.Event()
    monkeypatch.setattr(engine, "waits", replace(engine.waits, again=30))

    def go_on():
        while not over.wait(0.02):
            if engine.again_at and engine.next:
                engine.again_at = time.monotonic()

    threading.Thread(target=go_on, daemon=True).start()
    game.world["boss"]["hitsIn"] = 0.3
    scripts = [tmp_path / name for name in ("first.py", "second.py", "third.py")]
    for file, near in zip(scripts, ("0.1", "0.2", "0.5"), strict=True):
        file.write_text(DODGE.replace("0.5", near), encoding="utf-8")
    done = subprocess.run([sys.executable, "-m", "tools.stand_in", *map(str, scripts)], capture_output=True, text=True,
                          cwd=play.folder, timeout=60,
                          env=os.environ | {"PYTHONPATH": str(HOST)})
    over.set()
    assert done.returncode == 0, done.stderr
    tries = [json.loads(line) for line in (play.engine.shelf.root / "tries.jsonl").read_text().splitlines()]
    assert [one["try"] for one in tries] == [{"n": n, "of": 3} for n in (1, 2, 3)]
    assert [one["seed"] for one in tries] == [1, 1, 1]
    assert tries[0]["changed"] == {}
    assert [one["changed"] for one in tries[1:]] == [{"changed": ["Dash when it is near"]}] * 2
    assert [one["versions"][-1] for one in tries] == [1, 2, 3], "each try says which script it ended with"


def test_what_keep_trying_prints():
    attempt = {"n": 2, "seed": 5, "result": "won", "seconds": 9.1, "killedBy": None, "changed": {"new": ["Jump"]}}
    assert words("run", {"data": {"attempts": [attempt], "result": "done"}}) == \
        "Attempt 2, seed 5: won at 9.1 s. New rule: Jump."


def test_attempts_are_one_line_each_and_one_alone_is_whole():
    lost = {"n": 1, "seed": 5, "result": "died", "seconds": 3.0, "lastRule": "Guard", "notes": ["It was slow."],
            "killedBy": "The dead thing is cold, and then everything is. In a while you get up again, and the fire is low."}
    won = {"n": 2, "seed": 5, "result": "won", "seconds": 9.1, "killedBy": None, "lastRule": None}
    assert words("attempts", {"data": [lost, won]}).splitlines() == [
        "Attempt 1, seed 5: lost at 3.0 s, by The dead thing is cold, and then everything is. In a.... Last rule: Guard.",
        "  It was slow.", "Attempt 2, seed 5: won at 9.1 s."]
    assert json.loads(words("attempts", {"data": [won]})) == [won]


def test_do_shows_what_the_game_answered():
    assert words("do", {"data": {"ok": True}}) == words("do", {"data": {}}) == "ok"
    assert words("do", {"data": "Hello."}) == "Hello."
    assert json.loads(words("do", {"data": {"said": ["Hello."]}})) == {"said": ["Hello."]}
