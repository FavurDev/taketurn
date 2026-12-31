"""The engine against a small game with no picture: design/04-scripts.md. Real sockets, real time, make-believe keys."""

import itertools
import _thread
import json
import os
import re
import threading
import time
from contextlib import suppress
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from taketurn.window.adapters import KeyAction
from taketurn.window.adapters.fake import FakeWindowAdapter

from taketurn_host import script, system
from taketurn_host.attempts import spread
from taketurn_host.cli import ask, line, main, parser, words
from taketurn_host.engine import BEHIND, LEFT
from taketurn_host.table import table
from tests.conftest import QUICK
from tests.steady import about_the_game, exact
from tests.stub_game import StubGame
from tests.stub_page import ACTIONS
from tools.stage import until

DESIGN = Path(__file__).parents[1] / "design" / "04-scripts.md"
KEYS = {"move": {"axes": {"x": ["left", "right"], "z": ["up", "down"]}, "relativeTo": "view.yaw"},
        "dash": {"button": "space"}, "strike": {"button": "enter"}}
FAST = replace(QUICK, still=1, call=0.4, rule=0.3, writing=0.5, again=0.1, ending=0.2, answer=5, back=1, front=0.2, behind=0.2)
IMPORT = "from taketurn_host import *\n"
WALK = IMPORT + '@rule("Walk")\ndef walk(s): return do.move(1, 0)\n'
# On GitHub's free Windows runner the test, the game and the host share two processors, and the host then does less in a second. `exact` does
# not see that: its program sleeps well. So two limits are wider there, and only there
TWO = system.WINDOWS and (os.process_cpu_count() or 1) <= 2


class Play:
    """A host with the stub game plugged in, and what a test wants to know about it."""

    def __init__(self, host, folder, front):
        self.host, self.folder, self.front = host, folder, front
        self.script = folder / "taketurn" / "script.py"
        self.script.parent.mkdir()
        (folder / "taketurn.json").write_text(json.dumps({"name": "Stub", "keys": KEYS}))
        self.game = None

    @property
    def engine(self):
        return self.host.host.engine

    @property
    def fight(self):
        return self.engine.fight

    def open(self, **options):
        self.game = StubGame(self.host.host.port, **options)
        until(lambda: self.host.link.game)
        return self.game

    def save(self, code):
        self.script.write_text(code, encoding="utf-8", newline="\n")

    def say(self, command, **args):
        answer = self.host.run(command, **args)
        assert answer["ok"], answer
        return answer["data"]

    def live(self, code=None, **args):
        if code is not None:
            self.save(code)
        answer = self.say("run", live=True, **args)
        until(lambda: self.fight and self.fight.started)  # a short one may be over, and the next one not here yet
        return answer

    def log(self, kind=None, n=None):
        file = self.folder / ".taketurn" / "attempts" / f"{n or self.engine.shelf.numbers()[-1]}.log.jsonl"
        if self.fight:
            with suppress(ValueError):  # it ended just now, and closed its file
                self.fight.log.file.flush()
        lines = [json.loads(line) for line in file.read_text().splitlines()]
        return [line for line in lines if kind in (None, line["kind"])]

    def keys(self):
        """Every real press so far: the key, and if it went down."""
        return [(one.arguments["key"], one.arguments["action"] is KeyAction.DOWN)
                for one in list(self.host.link.windows._dispatch_log) if one.operation == "send_key"]

    def down(self):
        """The keys that are down now."""
        held = set()
        for key, down in self.keys():
            (held.add if down else held.discard)(key)
        return held

    def replays_the_same(self, n=None):
        answer = self.say("replay", n=n, fast=True)
        assert answer["hash"] == answer["was"], answer
        return answer["hash"]


@pytest.fixture
def play(start, windows, folder, monkeypatch):
    front = {"is": True}
    monkeypatch.setattr(system, "in_front", lambda handle: front["is"])
    monkeypatch.setattr(system, "front_title", lambda: "Notes")
    made = Play(start(FAST), folder, front)
    yield made
    if made.game:
        made.game.close()
    if made.engine:
        made.engine.stop()
        assert made.down() == set(), "a key was still down at the end of a test"


# The rules


def test_the_example_on_a_state_feed(play, capsys):
    """Check B: the example at the top of the design page. Each step changes the state as a fight would."""
    code = re.search(r"```python\n(.*?)```", DESIGN.read_text(encoding="utf-8"), re.S)[1]
    game = play.open()
    play.live(code)
    boss, player = game.world["boss"], game.world["player"]
    feed = [
        ("nothing happens", lambda: None, "Otherwise, keep moving", None, ["move"]),
        ("a foot is coming, far off", lambda: boss.update(hitsIn=0.36, inDanger=True), None, None, None),
        ("it is close", lambda: boss.update(hitsIn=0.34), "When danger is close, dash away from it",
         {"name": "boss.hitsIn", "was": 0.36, "now": 0.34}, ["move", "dash"]),
        ("he dashed", lambda: player.update(dashReady=False), "Otherwise, keep moving", None, ["move"]),
        ("the weak spot opens", lambda: boss.update(open=True, hitsIn=9), "When the weak spot is open, hit it",
         {"name": "boss.open", "was": False, "now": True}, ["move", "strike"]),
        ("health gets low", lambda: player.update(health=35), "When health is low, get a health pack",
         {"name": "player.health", "was": 80, "now": 35}, ["move"]),
        ("the spot is still open", lambda: None, None, None, ["strike"]),
        ("all is well", lambda: (player.update(health=80), boss.update(open=False)), "Otherwise, keep moving", None,
         ["move"]),
    ]
    with capsys.disabled():
        print()
        for what, change, rule, value, does in feed:
            before = 0 if what == "nothing happens" else len(play.log())
            change()
            time.sleep(0.15)
            lines = play.log()[before:]
            rules = [line for line in lines if line["kind"] == "rule"]
            acts = list(dict.fromkeys(line["action"] for line in lines if line["kind"] == "action"))
            acts += [name for name, one in play.fight.asked.items() if one["times"] and name not in acts]  # it goes on
            fired = "; ".join(f'"{line["rule"]}" because {line["value"]}' for line in rules) or "no new rule"
            print(f"{what}: {fired}. Actions: {acts}")
            assert [line["rule"] for line in rules] == ([rule] if rule else [])
            if value:
                assert rules[0]["value"] == value
            if does:
                assert set(does) <= set(acts)
    assert play.replays_the_same() if game.done else True


def test_actions_go_to_the_first_rule_and_move_goes_first(play):
    game = play.open()
    play.live(IMPORT + """
@rule("a")
def a(s): return do.dash()
@rule("b")
def b(s): return do.dash(), do.strike(), do.move(1, 0)
@rule("c")
def c(s): return do.move(-1, 0)
@rule("d", every=0.2)
def d(s): return None
""")
    until(lambda: play.fight and play.fight.t > 0.2)
    marks = {one.text: one.firing for one in play.engine.script.rules}
    assert marks == {"a": True, "b": True, "c": False, "d": False}
    names = [name for name, _, _ in game.given if name in ("move", "dash", "strike")]
    assert names[0] == "move" and names.count("move") == 1, "the same move is sent once"
    assert ("move", {"x": 1, "z": 0}) == next((n, a) for n, a, _ in game.given if n == "move")


@pytest.mark.exact
def test_every_is_the_time_between_two_firings(play):
    game = play.open()
    play.live(IMPORT + '@rule("a", every=0.25)\ndef a(s): return do.dash()\n')
    until(lambda: play.fight.t > 1.1)
    times = [at for name, _, at in game.given if name == "dash"]
    assert 4 <= len(times) <= 5
    gaps = sorted(b - a for a, b in zip(times, times[1:], strict=False))
    assert gaps[1] > 0.2, "one may come early after a late one: a busy PC can stop any program for a moment"


def test_a_move_from_a_rule_with_every_holds_until_its_next_turn(play):
    game = play.open()
    play.live(IMPORT + """
turns = 0
@rule("a", every=0.3)
def a(s):
    global turns
    turns += 1
    if turns < 3: return do.move(turns, 0)
""")
    until(lambda: play.fight.t > 1)
    moves = [(args["x"], at) for name, args, at in game.given if name == "move"]
    order = [x for i, (x, _) in enumerate(moves) if i == 0 or x != moves[i - 1][0]]
    assert order == [1, 2, 0], "it lets go only when its own turn asks for nothing"
    first = {x: next(at for y, at in moves if y == x) for x in order}
    assert first[2] - first[1] > 0.2 and first[0] - first[2] > 0.2


def test_another_rule_takes_the_move_from_a_rule_with_every(play):
    game = play.open()
    play.live(IMPORT + """
@rule("a", every=9)
def a(s): return do.move(1, 0)
@rule("b")
def b(s): return do.move(-1, 0)
""")
    until(lambda: play.fight.t > 0.3)
    assert [args["x"] for name, args, _ in game.given if name == "move"][:2] == [1, -1]


def test_every_goes_on_while_the_games_clock_stands_still(play):
    """A menu stops the game's time. A rule that presses a button in it must fire more than once."""
    game = play.open()
    game.frozen = True
    play.save(IMPORT + '@rule("a", every=0.3)\ndef a(s): return do.dash()\n')
    play.say("run", live=True)
    until(lambda: game.dashes >= 4)
    times = [at for name, _, at in game.given if name == "dash"]
    assert times[3] - times[0] > 0.75, "and it still waits its time"
    assert play.fight.t < 0.1


def test_a_world_we_hold_does_not_count_as_a_clock_that_stands_still(play):
    game = play.open()
    play.live(IMPORT + '@rule("a", every=1.5)\ndef a(s): return do.dash()\n')
    until(lambda: game.dashes == 1)
    play.say("hold", on=True)
    time.sleep(1.6)
    play.say("hold", on=False)
    time.sleep(0.2)
    assert game.dashes == 1


def test_a_clock_that_never_moves_is_said_once(play):
    game = play.open()
    game.frozen = True
    play.save(WALK)
    play.say("run", live=True)
    until(lambda: play.say("attempts")[-1].get("notes"))
    time.sleep(0.2)
    assert about_the_game(play.say("attempts")[-1]["notes"]) == [
        "The game's time stood still. A menu may be open, or the game may have stopped."]


def test_a_clock_that_starts_at_the_first_press_is_no_menu(play):
    """The game's own time waits, and its world goes on."""
    game = play.open()
    game.frozen = True
    play.save(WALK)
    play.say("run", live=True)
    for x in range(30):
        game.world["boss"] = {"x": x}
        time.sleep(0.05)
    assert not about_the_game(play.fight.notes)


def test_an_attempt_says_when_no_rule_acted(play):
    play.open()
    play.engine.waits = replace(play.engine.waits, quiet=0.4)
    play.save(IMPORT + '@rule("Late", every=0.2)\ndef a(s): return do.dash() if s.time > 0.8 else None\n')
    one = play.say("run", limit=1.6)
    said = next(note for note in one["notes"] if note.startswith("No rule acted"))
    assert re.fullmatch(r"No rule acted for 1 s of play, from 0 s on\.", said), said


def test_an_attempt_says_that_its_rules_did_not_change(play):
    play.open(ends=20)
    play.save(WALK)
    first, second = play.say("run"), play.say("run")
    assert "sameRulesAs" not in first and second["sameRulesAs"] == first["n"]
    assert first["losses"] == []
    play.save(WALK + "# another\n")
    assert "sameRulesAs" not in play.say("run")


def test_no_move_asked_for_stops_the_hero(play):
    game = play.open()
    play.live(IMPORT + '@rule("a")\ndef a(s):\n    if s.player.health > 50: return do.move(1, 0)\n')
    until(lambda: game.way == (1, 0))
    game.world["player"]["health"] = 10
    until(lambda: game.way == (0, 0))


def test_the_rules_light_in_a_game_that_can_show_them(play):
    game = play.open()
    play.live(WALK)
    order = until(lambda: len(found := [name for name, args, _ in game.given if name == "move" or args.get("lit") == ["0"]]) > 1 and found)
    assert order[:2] == ["show_rules", "move"], "the light comes before the action"


# The first Trouble table


def test_a_rule_that_raises_is_skipped_marked_and_then_off(play):
    game = play.open()
    play.live(IMPORT + """
@rule("breaks")
def a(s):
    if s.player.health < 50: s.player.hp
@rule("walks")
def b(s): return do.move(1, 0)
""")
    until(lambda: game.way == (1, 0))
    game.world["player"]["health"] = 10
    until(lambda: play.log("error"))
    assert 'Line 5: player has no "hp"' in play.log("error")[0]["error"]
    assert not play.engine.script.rules[0].off
    until(lambda: play.log("off"))
    assert play.engine.script.rules[0].errors == 60
    assert game.way == (1, 0) and len(play.log("error")) == 1
    mark = play.say("attempts")[-1]["marks"]
    assert mark == [{"rule": "breaks", "off": True, "slow": False, "errors": 60}]


def test_a_refused_action_counts_as_an_error_of_its_rule(play):
    game = play.open()
    game.refuse = "dash"
    play.live(IMPORT + '@rule("a")\ndef a(s): return do.dash()\n')
    until(lambda: play.log("off"))
    assert play.log("error")[0]["error"].startswith("Dash is not ready. Ready in 0.7 s")
    game.ends = game.step + 5
    record = until(lambda: play.engine.shelf.read(1))
    asks = record["asks"]["dash"]
    assert asks["times"] == asks["refused"] > 2
    assert f"The game said no to dash each of the {asks['times']} times: Dash is not ready. Ready in 0.7 s." in record["notes"]


def test_a_slow_rule_is_marked(play):
    play.open()
    play.live(IMPORT + 'import time\n@rule("a")\ndef a(s): time.sleep(0.03)\n')
    until(lambda: play.log("slow rule"))
    assert play.log("slow rule")[0]["ms"] > 20 and play.engine.script.rules[0].slow
    assert len(play.log("slow rule")) == 1


@pytest.mark.parametrize("stuck", [
    "while True: pass", "import time; time.sleep(8)",
    "while True:\n            try: 1 / 0\n            except Exception: pass"])
@pytest.mark.parametrize("acts", ["driver", "keys"])
@pytest.mark.exact
def test_a_stuck_rule_is_stopped_and_the_keys_come_up(play, stuck, acts):
    game = play.open()
    play.live(IMPORT + f"""
@rule("walks")
def a(s): return do.move(1, 0)
@rule("sticks")
def b(s):
    if s.player.health < 50:
        {stuck}
""", acts=acts)
    until(lambda: play.down() == {"right"} if acts == "keys" else game.way == (1, 0))
    n = play.fight.n
    game.world["player"]["health"] = 10
    began = time.monotonic()
    until(lambda: play.log("stuck"))
    assert time.monotonic() - began < 6, "the host stops it, it does not wait until the rule ends"
    until(lambda: play.down() == set() and (acts == "keys" or game.way == (0, 0)), 3)
    assert "took over 1 s" in about_the_game(play.say("attempts")[-1]["notes"])[-1]
    # The fight goes on, and the next save plays in it.
    game.world["player"]["health"] = 80
    play.save(WALK)
    until(lambda: play.down() == {"right"} if acts == "keys" else game.way == (1, 0))
    assert play.fight.n == n


@pytest.mark.exact
@pytest.mark.parametrize("stuck", ["while True: pass", "import time; time.sleep(3)"])
def test_a_stuck_rule_is_stopped_after_its_time(play, stuck):
    game = play.open()
    play.live(IMPORT + f'@rule("sticks")\ndef b(s):\n    if s.player.health < 50:\n        {stuck}\n')
    until(lambda: play.fight and play.fight.t > 0.1)
    began = time.monotonic()
    game.world["player"]["health"] = 10
    until(lambda: play.log("stuck"))
    assert time.monotonic() - began < 0.3 + 0.6


def test_a_stuck_rule_ends_a_run_that_is_not_live(play):
    play.open()
    play.save(IMPORT + '@rule("sticks")\ndef a(s):\n    while s.time > 0.2: pass\n')
    began = time.monotonic()
    tries = play.say("run", keep=True, times=3, wait=True)["attempts"]
    assert time.monotonic() - began < 18 and len(tries) == 1, "the same script would only get stuck again"
    assert tries[0]["result"] == "stopped" and "took over 1 s" in about_the_game(tries[0]["notes"])[-1]


def test_a_game_that_stops_answering_pauses_the_script_and_lets_go(play):
    game = play.open()
    play.live(WALK, acts="keys")
    until(lambda: play.down() == {"right"})
    n = play.fight.n
    game.deaf.set()
    until(lambda: play.log("plugged"))
    assert play.down() == set()
    game.deaf.clear()
    until(lambda: play.down() == {"right"})
    assert play.fight.n == n and [line["on"] for line in play.log("plugged")] == [False, True]


def test_a_game_that_never_answers_again_is_a_crash(play):
    game = play.open()
    play.live(WALK)
    until(lambda: play.fight.t > 0.3)
    game.deaf.set()
    until(lambda: not play.fight)
    record = play.engine.shelf.list()[-1]
    assert record["result"] == "crashed"
    assert record["crash"] == {"message": "The game stopped answering", "step": None}
    assert any(note.startswith("The game stopped answering: get_state took more than 0.4 s") for note in record["notes"])
    tape = play.engine.shelf.tape(record["n"])
    assert tape["from"] == "log" and tape["inputs"][0][1:] == ["move", [1, 0]]
    game.deaf.clear()
    play.live()
    until(lambda: game.way == (1, 0))


def test_slow_reads_are_marked_once_and_it_plays_on(play):
    game = play.open()
    play.live(WALK)
    until(lambda: play.fight and len(play.fight.reads) > 100)
    read = game._state
    game._state = lambda: (time.sleep(0.012), read())[1]
    until(lambda: play.log("slow reads"))
    time.sleep(0.2)
    line = play.log("slow reads")
    assert len(line) == 1 and line[0]["worst"] > 8.3 and play.fight
    play.say("stop")
    assert play.engine.shelf.list()[-1]["slowReads"] and play.engine.shelf.list()[-1]["readMs"]["late"] > 5


# Changing the script while it plays


@pytest.mark.exact
def test_a_save_goes_in_while_the_fight_goes_on(play):
    game = play.open()
    play.live(IMPORT + 'count = 0\n@rule("Walk")\ndef walk(s):\n    global count; count += 1; return do.move(1, 0)\n')
    until(lambda: play.fight.t > 0.3)
    n, seed, t = play.fight.n, game.seed, play.fight.t
    fired = play.engine.script.rules[0].fired
    play.say("state")  # an answer to the agent, so the change has a writeS
    time.sleep(0.2)
    play.save(play.script.read_text() + '@rule("Leap", every=9)\ndef leap(s): return do.dash()\n')
    until(lambda: game.dashes == 1)
    line = play.log("script")[0]
    assert line["changed"] == ["Leap"] and line["version"] == play.fight.versions[-1] == play.fight.versions[0] + 1
    assert 0.1 <= line["writeS"] <= 1 and line["loadMs"] < 300
    assert play.fight.n == n and game.seed == seed and play.fight.t > t
    assert play.engine.script.rules[0].fired == fired, "the same sentence keeps its count"
    stops = [args for name, args, _ in game.given if name == "move" and args == {"x": 0, "z": 0}]
    assert not stops, "a held move stays held"
    play.save(play.script.read_text() + "# more\n")
    until(lambda: len(play.log("script")) == 2)
    assert "writeS" not in play.log("script")[1] and play.log("script")[1]["changed"] == []
    assert game.dashes == 1, "the same sentence keeps its timer"


def test_a_save_that_does_not_parse_waits_and_then_shows_the_error(play):
    game = play.open()
    play.live(WALK)
    until(lambda: game.way == (1, 0))
    play.save(WALK + '@rule("Le')
    until(lambda: play.engine.writing)
    assert play.say("attempts")[-1]["script"] == "Writing..." and not play.log("bad save")
    until(lambda: play.log("bad save"))
    assert "Line 4" in play.log("bad save")[0]["error"]
    assert game.way == (1, 0) and len(play.fight.versions) == 1
    play.save(WALK + '@rule("Leap", every=9)\ndef leap(s): return do.dash()\n')
    until(lambda: game.dashes == 1)
    assert "scriptError" not in play.say("attempts")[-1]


def test_a_rule_that_breaks_in_the_check_never_reaches_the_fight(play):
    game = play.open()
    play.live(WALK)
    until(lambda: game.way == (1, 0))
    play.save(IMPORT + '@rule("Walk")\ndef walk(s): return do.move(s.player.hp, 0)\n')
    until(lambda: play.log("bad save"))
    line = play.log("bad save")[0]
    assert line["rule"] == "Walk" and 'player has no "hp"' in line["error"]
    assert game.way == (1, 0) and not play.log("error") and len(play.fight.versions) == 1


def test_a_pc_that_stands_still_does_not_cost_a_save(play, monkeypatch):
    game = play.open()
    play.live(WALK)
    until(lambda: game.way == (1, 0))
    real, tries = script.load, []

    def load(source, *named):
        tries.append(source)
        if len(tries) == 1:
            time.sleep(0.4)  # past the limit of 0.3 s
        return real(source, *named)

    monkeypatch.setattr(script, "load", load)
    play.save(WALK + '@rule("Leap", every=9)\ndef leap(s): return do.dash()\n')
    until(lambda: game.dashes == 1, 3)
    assert not play.log("bad save") and play.engine.script_error is None


@pytest.mark.exact
def test_a_save_that_never_ends_never_reaches_the_fight(play):
    game = play.open()
    play.live(WALK)
    until(lambda: game.way == (1, 0))
    reads = len(play.fight.reads)
    play.save(WALK + "while True: pass\n")
    until(lambda: play.log("bad save"))
    assert "took over 0.3 s" in play.log("bad save")[0]["error"]
    # The check takes 0.3 s, which is 36 reads. A fight that waited for it would have none
    assert len(play.fight.reads) - reads > (10 if TWO else 15) and not play.log("stuck")


def test_the_same_text_again_does_nothing(play):
    play.open()
    play.live(WALK)
    until(lambda: play.fight.t > 0.1)
    play.save(WALK)
    time.sleep(0.5)
    assert not play.log("script") and len(play.fight.versions) == 1


def test_a_script_with_no_rules_lets_the_hero_stand(play):
    game = play.open()
    answer = play.live()  # and no file yet: it makes an empty one
    assert play.script.read_text() == "" and words("run", {"data": answer}) == (
        "Playing attempt 1, seed 1. Save the script and it changes at once.")
    until(lambda: play.fight.t > 0.2)
    assert game.way == (0, 0)
    play.save(WALK)
    until(lambda: game.way == (1, 0))
    play.save("")
    until(lambda: game.way == (0, 0))
    assert play.fight


def test_a_save_while_the_world_is_held_acts_on_the_first_step_after(play):
    game = play.open()
    play.live(WALK, acts="keys")
    until(lambda: play.down() == {"right"})
    assert words("hold", {"data": play.say("hold", on=True)}) == "World stopped."
    until(lambda: play.fight.held_since and play.down() == set())
    given = len(play.keys())
    play.save(IMPORT + '@rule("Back")\ndef back(s): return do.move(-1, 0)\n')
    until(lambda: play.log("script"))
    time.sleep(0.2)
    assert len(play.keys()) == given, "nothing is sent in a held world"
    with exact():
        step = game.step
        assert words("hold", {"data": play.say("hold", on=False)}) == "Playing."
        until(lambda: play.down() == {"left"})
        assert game.step - step <= (15 if TWO else 3)
    on, off = play.log("hold")
    assert on["t"] == off["t"] and off["seconds"] >= 0.2


def test_fifty_saves_in_one_attempt(play):
    """Check D, small. The real one runs in Chrome."""
    game = play.open()
    play.live(WALK)
    until(lambda: play.fight.t > 0.1)
    n = play.fight.n
    for i in range(50):
        good = f'{IMPORT}@rule("Walk")\ndef walk(s): return do.move({1 if i % 2 else -1}, {i / 100})\n'
        play.save([good, good + "@rule(", good + "    s.nothing\n", good + "x = 1 / 0\n", good][i % 5])
        time.sleep(0.09)
    until(lambda: game.way == (1, 0.49))
    assert play.fight.n == n and not play.log("plugged") and len(play.fight.versions) > 10
    game.ends = game.step + 5
    until(lambda: not play.fight)
    play.replays_the_same(n)


# How actions reach the game


@pytest.mark.exact
def test_keys_go_down_and_up(play):
    game = play.open()
    game.world["view"]["yaw"] = 1.5708  # a quarter turn: the world's x is the screen's z
    play.live(IMPORT + '@rule("a")\ndef a(s): return do.move(1, 0), do.dash()\n', acts="keys")
    until(lambda: play.fight.t > 0.5)
    assert game.acts == "keys" and game.way == (0, 0) and game.dashes == 0, "nothing went by driver"
    keys = play.keys()
    assert keys[0] == ("down", True) and keys.count(("down", True)) == 1
    taps = [line for line in play.log("input") if line["control"] == "space"]
    assert len(taps) >= 5
    held = sorted(line["up"] - line["down"] for line in taps)
    gaps = sorted(b["down"] - a["up"] for a, b in zip(taps, taps[1:], strict=False))
    # A busy PC can stop any program for 50 ms and more, so one press and one gap may be off. The middle one may not
    assert 0.02 <= held[len(held) // 2] <= 0.045 and held[1] >= 0.02 and held[-2] <= 0.06, "a button is held for 30 ms"
    assert gaps[len(gaps) // 2] >= 0.025 and gaps[1] >= 0.02, "and let alone for 30 ms"
    first = play.log("key")[0]
    assert first["key"] == "down" and first["down"] is True and first["rule"] == "a" and first["action"] == "move"
    play.say("stop")
    assert play.down() == set()
    assert play.engine.shelf.list()[-1]["actMs"]["count"] >= 1


@pytest.mark.exact
@pytest.mark.parametrize(("hold", "asks", "seconds"), [
    (True, "seconds=0.3", 0.3), (0.2, "", 0.2), (0.2, "seconds=0.3", 0.3), (True, "", 0.03), (False, "seconds=0.3", 0.03)])
def test_a_real_key_is_held(play, monkeypatch, hold, asks, seconds):
    keys = KEYS | {"jump": {"button": "space", "hold": hold}}
    (play.folder / "taketurn.json").write_text(json.dumps({"name": "Stub", "keys": keys}))
    monkeypatch.setitem(ACTIONS, "jump", {"about": "Jump", "args": {"seconds": {"type": "number", "default": 0}}})
    play.open()
    play.live(IMPORT + f'@rule("a", every=0.5)\ndef a(s): return do.jump({asks})\n', acts="keys")
    until(lambda: len(play.log("input")) >= 3)
    held = sorted(line["up"] - line["down"] for line in play.log("input"))
    assert abs(held[1] - seconds) < 0.03


def test_both_sends_move_by_keys_and_the_rest_by_driver(play):
    game = play.open()
    play.live(IMPORT + '@rule("a")\ndef a(s): return do.move(1, 0), do.dash()\n', acts="both")
    until(lambda: game.dashes > 3)
    assert play.down() == {"right"} and {key for key, _ in play.keys()} == {"right"} and game.way == (0, 0)


def test_a_run_with_real_keys_brings_the_game_to_the_front_first(play, monkeypatch):
    game = play.open()
    play.front["is"] = False
    pulled = []

    def pull(self, handle):
        pulled.append(game.acts)
        play.front["is"] = True
        return True

    monkeypatch.setattr(FakeWindowAdapter, "focus_once", pull)
    play.live(WALK, acts="keys")
    until(lambda: play.down() == {"right"})
    assert pulled == ["driver"], "once, before the run, and never for a key"


def test_no_run_starts_behind_another_window(play):
    game = play.open()
    play.front["is"] = False
    play.save(WALK)
    given = len(game.given)
    answer = play.host.run("run", acts="keys")
    assert answer["error"] == ('The window "Notes" is in front, and I could not bring your game there, so I sent no keys and started nothing.')
    assert answer["try"].startswith("click the game, then the same command.")
    assert not play.fight and not play.engine.shelf.numbers() and play.keys() == []
    assert "reset" not in [name for name, _, _ in game.given[given:]]
    play.live(WALK, acts="driver")
    until(lambda: game.way == (1, 0))


def test_a_run_that_loses_the_window_in_front_is_no_loss(play):
    play.open()
    play.live(WALK, acts="keys", keep=True, times=3)
    until(lambda: play.down() == {"right"})
    play.front["is"] = False
    until(play.engine.plan.done.is_set)
    assert play.down() == set() and not play.fight and not play.engine.again_at, "and no other run starts"
    [one] = play.engine.shelf.list()
    assert one["result"] == "stopped" and [BEHIND, LEFT] == about_the_game(one["notes"])
    assert table([one])["scripts"][0]["of"] == 0


def test_a_death_while_no_key_arrives_is_no_loss(play):
    game = play.open()
    play.live(WALK, acts="keys")
    until(lambda: play.down() == {"right"})
    play.engine.waits = replace(FAST, behind=60)
    play.front["is"] = False
    until(lambda: play.fight.behind_at)
    game.ends = game.step + 5
    until(lambda: not play.fight)
    assert play.engine.shelf.list()[-1]["result"] == "stopped"


def test_a_short_look_away_does_not_end_the_run(play):
    """As a click on Pause in our own window does."""
    play.open()
    play.live(WALK, acts="keys")
    until(lambda: play.down() == {"right"})
    play.front["is"] = False
    until(lambda: play.down() == set())
    play.say("pause")
    time.sleep(0.4)
    assert play.fight, "nothing plays in a pause, so nothing is lost"
    assert '"Notes" is in front' in play.host.run("resume")["error"] and play.engine.paused
    play.front["is"] = True
    play.say("resume")
    until(lambda: play.down() == {"right"})


def test_the_next_of_many_runs_waits_for_the_front_too(play):
    game = play.open(ends=6)
    play.live(WALK, acts="keys", keep=True, times=3)
    until(lambda: play.engine.again_at)
    play.front["is"] = False
    plan = play.engine.plan
    until(plan.done.is_set)
    said = words("run", {"data": play.engine._wait(plan, 1, 0)}).splitlines()
    assert len(play.engine.shelf.numbers()) == len(said) - 1 < 3 and game.done
    assert said[-1].startswith('It stopped there. The window "Notes" is in front')


def test_the_ways_to_act_change_in_the_middle(play):
    game = play.open()
    play.live(WALK)
    until(lambda: game.way == (1, 0))
    n = play.fight.n
    assert words("acts", {"data": play.say("acts", acts="keys")}) == "Using keys."
    calls = [(name, args) for name, args, _ in game.given][-2:]
    assert calls == [("move", {"x": 0, "z": 0}), ("set_acts", {"acts": "keys"})]
    until(lambda: play.down() == {"right"})
    assert play.say("acts", acts="driver") == {"acts": "driver", "noKey": []}
    assert play.down() == set()
    until(lambda: game.way == (1, 0))
    play.front["is"] = False
    assert '"Notes" is in front' in play.host.run("acts", acts="both")["error"]
    assert play.engine.acts == play.fight.acts == "driver", "it plays on as it did"
    play.front["is"] = True
    play.say("acts", acts="both")
    assert [line["acts"] for line in play.log("acts")] == ["keys", "driver", "both"]
    game.ends = game.step + 5
    until(lambda: not play.fight)
    assert play.engine.shelf.read(n)["acts"] == ["driver", "keys", "both"]
    play.replays_the_same(n)


def test_a_person_who_takes_over_keeps_control(play):
    game = play.open()
    play.live(WALK)
    until(lambda: game.way == (1, 0))
    game.person = True
    until(lambda: play.log("control"))
    given = len(game.given)
    time.sleep(0.2)
    assert len(game.given) == given
    game.person = False
    play.live()
    until(lambda: game.way == (1, 0))


@pytest.mark.parametrize("keys, words", [
    ({"dash": {"button": "f55"}}, 'TakeTurn has no key named "f55".'),
    ({"move": {"axes": {"x": ["left", "Right"]}}}, 'TakeTurn has no key named "Right".'),
    ({"move": {"axes": {"x": ["left"]}}}, "each action in keys needs a button"),
    ({"dash": "space"}, "each action in keys needs a button"),
])
def test_a_key_the_library_lacks_is_refused_when_the_file_loads(play, keys, words):
    play.open()
    play.save(WALK)
    (play.folder / "taketurn.json").write_text(json.dumps({"keys": keys}))
    answer = play.host.run("run", acts="keys")
    assert not answer["ok"] and words in answer["error"]
    assert not play.fight


def test_keys_without_a_map(play):
    play.open()
    play.save(WALK)
    (play.folder / "taketurn.json").write_text("{}")
    assert "has no keys" in play.host.run("run", acts="keys")["error"]


# Every way out leaves no key down. The fixture checks it once more after each test.


@pytest.mark.parametrize("way", ["stop", "died", "crash", "closed tab", "reloaded page", "shutdown", "ctrl+c",
                                 "ctrl+c on run", "reset", "run"])
def test_every_way_out_lets_go(play, way, capsys):
    game = play.open()
    play.live(IMPORT + '@rule("a")\ndef a(s): return do.move(1, 1), do.dash()\n', acts="keys")
    until(lambda: {"right", "down", "space"} == play.down())
    n, windows = play.fight.n, play.host.link.windows
    if way == "stop":
        assert words("stop", {"data": play.say("stop")}) == "Stopped."
    elif way == "died":
        game.ends = game.step + 1
    elif way == "crash":
        game.crash = {"message": "TypeError: ring is undefined", "where": "rings.ts:88", "step": 1503, "t": 25.05}
    elif way == "closed tab":
        game.close()
    elif way == "reloaded page":
        play.open()
        game.close()
    elif way in ("shutdown", "ctrl+c"):
        play.host.stop(ctrl_c=way == "ctrl+c")
    elif way == "ctrl+c on run":
        play.save(play.script.read_text() + "# again\n")
        n += 1
        threading.Timer(1, _thread.interrupt_main).start()
        assert main(["run"]) == 0 and capsys.readouterr().out == "Stopped.\n"
    elif way == "reset":
        assert words("reset", {"data": play.say("reset", seed=4)}) == "Ready. Seed 4."
    elif way == "run":
        play.save(IMPORT)
        play.live()
    end = time.monotonic() + 3
    held = {"?"}
    while held and time.monotonic() < end:
        held = set()
        for one in list(windows._dispatch_log):
            if one.operation == "send_key":
                (held.add if one.arguments["action"] is KeyAction.DOWN else held.discard)(one.arguments["key"])
        time.sleep(0.01)
    assert held == set()
    file = play.folder / ".taketurn" / "attempts" / f"{n}.json"
    until(file.exists)
    record = json.loads(file.read_text())
    result = record["result"]
    if way in ("closed tab", "reloaded page"):
        assert any("page" in note for note in record["notes"])
    assert result == {"died": "died", "crash": "crashed"}.get(way, "stopped")
    if way == "crash":
        assert json.loads(file.read_text())["crash"]["step"] == 1503


def test_a_socket_pulled_in_the_middle_of_a_read(play):
    """Check J. The same page comes back, and the attempt goes on. Then a page that stays away ends it."""
    game = play.open()
    play.live(WALK, acts="keys")
    until(lambda: play.down() == {"right"})
    n = play.fight.n
    game.deaf.set()  # it holds a read
    time.sleep(0.05)
    game.hang_up()
    until(lambda: play.down() == set())
    game.deaf.clear()
    until(lambda: play.down() == {"right"})
    assert play.fight.n == n and game.acts == "keys"
    game.close()
    until(lambda: not play.fight)
    assert play.down() == set() and play.engine.shelf.read(n)["result"] == "stopped"
    play.open()
    play.live()
    until(lambda: play.down() == {"right"})
    assert play.fight.n == n + 1


def test_a_run_that_loses_its_page_names_the_last_picture_and_fails(play, monkeypatch, capsys):
    """A page that breaks may show why, and nothing else does."""
    game = play.open()
    play.save(WALK)
    seen = SimpleNamespace(image_bytes=b"a picture", captured_at_ms=time.time() * 1000 + 60_000)
    monkeypatch.setattr(play.engine.link.tt.observe, "capture", lambda sid, label: seen)
    threading.Timer(0.5, game.close).start()
    assert main(["run"]) == 1
    said = capsys.readouterr().out
    assert "The game's page closed, or lost its connection." in said
    assert "What it showed then: .taketurn/attempts/1.png" in said
    assert (play.folder / ".taketurn" / "attempts" / "1.png").read_bytes() == b"a picture"
    assert play.engine.shelf.read(1)["pageLost"] is True


def test_a_game_with_a_broken_tape_is_not_a_lost_page(play, monkeypatch):
    """It refuses one question, and it is still there."""
    game = play.open()
    does = game._do
    monkeypatch.setattr(game, "_do", lambda name, args: "tape is undefined" if name == "get_tape" else does(name, args))
    play.save(WALK)
    play.host.run("run")
    assert play.engine.plan.error.answer["error"] == "tape is undefined."
    assert not play.engine.shelf.read(1).get("notes"), "nothing says that its page closed"
    assert play.say("state")["player"], "the next command finds the game"


def test_a_page_that_cannot_be_seen_any_more_has_no_picture_to_name(play, monkeypatch):
    game = play.open()
    play.save(WALK)

    def gone(sid, label):
        raise OSError("no window")

    monkeypatch.setattr(play.engine.link.tt.observe, "capture", gone)
    threading.Timer(0.5, game.close).start()
    assert about_the_game(play.say("run")["notes"]) == ["The game's page closed, or lost its connection."]


# Attempts


def test_attempts_name_the_last_picture_when_there_is_one(play):
    play.open(ends=20)
    play.save(WALK)
    play.say("run", keep=True, times=2, wait=True)
    play.engine.wait_for_picture()
    (play.engine.shelf.attempts / "1.png").unlink(missing_ok=True)
    (play.engine.shelf.attempts / "2.png").write_bytes(b"a picture")
    assert [one.get("picture") for one in play.say("attempts")] == [None, ".taketurn/attempts/2.png"]


@pytest.mark.exact
def test_one_attempt_as_json(play):
    game = play.open(ends=60)
    play.save(WALK)
    play.host.link.address = "?late=0"
    record = play.say("run", seed=7)
    assert record["n"] == 1 and record["versions"] == [1] and record["seed"] == 7 and record["level"] == 1
    assert record["acts"] == ["driver"] and record["seconds"] == 1.0 and record["result"] == "died"
    assert record["killedBy"] == "ring" and record["lastRule"] == "Walk" and record["address"] == "?late=0"
    assert record["firstStepAt"] == game.first_step and record["from"] is None and record["connectTries"] == 1
    assert record["actMs"]["count"] == 1 and 80 < record["readMs"]["count"] < 130
    start, rule, lit, action = play.log()[:4]
    assert start == {"t": 0, "kind": "start", "seed": 7, "level": 1, "version": 1, "acts": "driver",
                     "firstStepAt": game.first_step, "rules": ["Walk"]}
    assert rule["kind"] == "rule" and rule["rule"] == "Walk"
    assert lit["kind"] == "lit" and lit["rules"] == [0]
    assert action["action"] == "move" and action["args"] == {"x": 1, "z": 0} and action["actMs"] > 0
    assert play.log("input")[0]["control"] == "d" and play.log("input")[0]["acts"] == "driver"
    assert play.log()[-1] == {"t": 1.0, "kind": "end", "result": "died", "killedBy": "ring"}
    assert play.say("run")["seed"] == 7, "the last one used"
    play.replays_the_same()
    ends = words("replay", {"data": play.say("replay", n=1)})
    assert ends == f"Replayed attempt 1. Same ending: {record['hash']}."
    game.build = "2"
    assert "build 2, and it was 1" in words("replay", {"data": play.say("replay", n=1, fast=True)})
    assert (play.folder / ".taketurn" / ".gitignore").read_text() == "*\n"
    assert (play.folder / ".taketurn" / "versions" / "1.py").read_text() == WALK


def test_run_answers_after_a_while_and_the_attempt_goes_on(start, windows, folder):
    play = Play(start(replace(FAST, answer=0.3)), folder, {})
    game = play.open()
    play.save(WALK)
    assert play.say("run") == {"n": 1, "result": "running"}
    assert play.fight
    play.host.host.engine.stop()
    game.close()


def test_other_commands_have_their_turn_while_run_waits(play):
    play.open()
    play.save(WALK)
    got = []
    thread = threading.Thread(target=lambda: got.append(ask("run", {}, 10)))
    thread.start()
    until(lambda: play.fight)
    assert ask("state", {"path": "seed"}, 2)["data"] == 1
    assert ask("stop", {}, 5)["ok"]
    thread.join(3)
    assert got[0]["data"]["result"] == "stopped"


@pytest.mark.parametrize("args, seeds", [
    ({"times": 3, "seed": 7}, [7, 8, 9]), ({"times": 3, "seed": 7, "hold_seed": True}, [7, 7, 7])])
def test_keep_trying(play, args, seeds):
    play.open(ends=6)
    play.save(WALK)
    answer = play.say("run", keep=True, **args)
    assert [one["seed"] for one in answer["attempts"]] == seeds and answer["result"] == "done"
    assert words("run", {"data": answer}).splitlines()[0] == "Attempt 1, seed 7: lost at 0.1 s, by ring."


def test_a_level_that_loads_slowly_is_not_a_dead_game(play):
    game = play.open()
    game.slow_reset, game.loads_for = 0.7, 0.7  # each longer than one call may take
    play.live(WALK)
    until(lambda: game.way == (1, 0))
    assert not play.log("plugged") and play.fight.n == 1
    assert play.say("reset") == {"level": None, "seed": 1, "asLast": False, "seedAsLast": True}


def test_a_reset_that_never_ends_says_so(start, windows, folder, monkeypatch):
    monkeypatch.setattr(system, "in_front", lambda handle: True)
    play = Play(start(replace(FAST, reset=0.5)), folder, {})
    game = play.open()
    game.slow_reset = 1
    answer = play.host.run("reset")
    assert answer["error"] == "The game took more than 0.5 s to reset."
    game.close()


def test_after_a_crash_the_page_loads_again(play):
    """The error stopped the game's loop. Its page still answers, and a reset alone would wait at 0 s for ever."""
    game = play.open()
    play.live(WALK, keep=True, times=2)
    game.crash, game.frozen = {"message": "TypeError: ring is undefined", "step": 9}, True
    until(lambda: play.engine.shelf.numbers() and play.fight and play.fight.t > 0.3)
    assert [name for name, _, _ in game.given].count("reload") == 1
    assert play.engine.shelf.list()[0]["result"] == "crashed"


def test_wait_answers_when_the_last_one_has_ended(start, folder, windows, monkeypatch):
    monkeypatch.setattr(system, "in_front", lambda handle: True)
    play = Play(start(replace(FAST, answer=0.1)), folder, {})
    game = play.open(ends=30)
    play.save(WALK)
    assert play.say("run", keep=True, times=2)["result"] == "running"
    answer = play.say("run", keep=True, times=2, wait=True)
    assert answer["result"] == "done" and len(answer["attempts"]) == 2
    game.close()  # or it connects to the next test's host


def test_a_limit_stops_a_stuck_attempt_and_the_next_one_starts(play):
    """The game's clock stands still, as it does when a hero is stuck in a world that moves only with him."""
    play.open().frozen = True
    play.save(WALK)
    tries = play.say("run", keep=True, times=2, limit=0.4, wait=True)["attempts"]
    assert [one["result"] for one in tries] == ["stopped", "stopped"]
    assert all("Its time was up, after 0.4 s of play." in one["notes"] for one in tries)


def test_a_limit_does_not_count_a_world_we_hold(play):
    play.open()
    play.live(WALK, limit=1.5)
    until(lambda: play.fight.t > 0.2)
    play.say("hold", on=True)
    time.sleep(1.6)
    play.say("hold", on=False)
    time.sleep(0.1)
    assert play.fight, "it plays on"
    until(lambda: not play.fight)


def test_a_limit_is_above_zero(play):
    play.open()
    play.save(WALK)
    assert "above 0" in play.host.run("run", limit=0)["error"]


def test_keep_trying_stops_at_a_win(play):
    game = play.open(ends=6)
    play.save(WALK)
    game.result = "won"
    assert [one["result"] for one in play.say("run", keep=True)["attempts"]] == ["won"]
    assert len(play.say("run", keep=True, times=2)["attempts"]) == 2, "with times it plays them all"
    said = next(one.help for one in parser()._subparsers._group_actions[0].choices["run"]._actions if one.dest == "keep")
    assert said == "attempts in a row, until a win. With --times N: all N"


def test_levels(play):
    play.open(ends=6, levels=True)
    play.save(WALK)
    assert play.say("run", level=3)["level"] == 3
    assert play.say("run")["level"] == 3, "the last level used"
    assert words("reset", {"data": play.say("reset", level=2, seed=5)}) == "Ready. Level 2, seed 5."


def test_the_best_attempt_of_each_level(play):
    from taketurn_host.attempts import best_of
    tries = [{"n": n, "level": level, "result": result, "seconds": seconds, **more} for n, level, result, seconds, more
             in [(1, 1, "died", 20, {}), (2, 1, "died", 40, {}), (3, 1, "stopped", 90, {}), (4, 1, "crashed", 95, {}),
                 (5, 2, "won", 60, {}), (6, 2, "won", 50, {}), (7, 2, "died", 80, {}),
                 (8, 2, "won", 10, {"from": {"attempt": 1, "at": 3}}), (9, 2, "won", 5, {"by": "person"})]]
    assert [one["n"] for one in best_of(tries)] == [2, 6]


def test_an_attempt_says_when_health_was_lost(play):
    """50 to 62 is poison: one loss. The one at 110 comes later, and the gain at 75 is none."""
    game = play.open(ends=120)
    game.hurt = {50: 70, 56: 65, 62: 60, 75: 100, 110: 75}  # late enough, and far enough apart, that a slow PC sees each one
    play.save(WALK)
    losses = play.say("run")["losses"]
    assert [(one["value"], one["from"], one["to"], one["rule"]) for one in losses] == [
        ("player.health", 80, 60, "Walk"), ("player.health", 100, 75, "Walk")]
    assert losses[0]["t"] < losses[0]["until"] < losses[1]["t"] and losses[1]["player"]["x"] > losses[0]["player"]["x"]


def test_losses_leave_out_the_boss_and_what_stands_for_none():
    from taketurn_host.live import note_losses
    losses, about = [], {"about": {"armor": {"low": 1, "says": {"99": "--"}}}}
    was = {"boss": {"health": 50}, "lives": 3, "armor": 99, "over": True}
    note_losses(losses, about, was, {"boss": {"health": 10}, "lives": 2, "armor": 0, "over": False}, 4.2, None)
    assert losses == [{"t": 4.2, "until": 4.2, "value": "lives", "from": 3, "to": 2, "lost": 1, "hits": 1, "rule": None}]


def test_a_loss_says_where_he_was_before_the_game_put_him_back():
    from taketurn_host.live import note_losses
    losses = []
    note_losses(losses, {}, {"lives": 3, "player": {"x": 4, "y": 6.128}}, {"lives": 2, "player": {"x": 0, "y": 0}}, 9, "Hop")
    assert losses[0]["player"] == {"x": 4, "y": 6.13}


def test_a_loss_counts_every_hit_when_a_potion_heals_in_between():
    from taketurn_host.live import note_losses
    losses, health = [], [300, 200, 280, 150, 150, 100]
    for n, (was, now) in enumerate(itertools.pairwise(health)):
        note_losses(losses, {}, {"player": {"health": was}}, {"player": {"health": now}}, n * 0.2, None)
    assert [(one["from"], one["to"], one["lost"], one["hits"]) for one in losses] == [(300, 100, 280, 3)]


def test_a_game_can_switch_the_losses_of_a_number_off():
    """In a game with a party, player.health is the health of whoever plays now, and a swap is no loss."""
    from taketurn_host.live import note_losses
    losses, about = [], {"about": {"player.health": {"losses": False}, "party.0.health": {"low": 20}}}
    note_losses(losses, about, {"player": {"health": 90}, "party": [{"health": 90}]},
                {"player": {"health": 40}, "party": [{"health": 80}]}, 3, "Swap")
    assert [(one["value"], one["to"]) for one in losses] == [("party.0.health", 80)]


def test_a_number_that_falls_by_design_is_no_loss():
    """The game may mark a clock or a door that shuts as low. Only a fall a little on every read is left out: a hit is not, and
    neither is poison."""
    from taketurn_host.live import note_losses, runs_down
    about, losses, hurt = {"about": {"daisy.open": {"low": 30}, "tower.wall": {"low": 30}}}, [], []
    was = {"daisy": {"open": 100}, "tower": {"wall": 100}, "player": {"hearts": 3, "health": 100}}
    for step in range(1, 301):
        now = {"daisy": {"open": 100 - step / 10}, "tower": {"wall": 100 - step // 101 * 20},
               "player": {"hearts": 3 - (step >= 150), "health": 100 - step / 10}}
        hurt.append(note_losses(losses, about, was, now, step / 60, None))
        was = now
    real = [one for one in losses if not runs_down(one)]
    assert [(one["value"], one["from"], one["to"]) for one in real] == [
        ("player.health", 100, 70), ("tower.wall", 100, 80), ("player.hearts", 3, 2), ("tower.wall", 80, 60)]
    assert runs_down({"value": "daisy.open", "t": 0.07, "until": 10.43, "hits": 613})


def test_an_attempt_leaves_out_what_falls_by_design(play):
    game = play.open(ends=90, notes={"boss.hitsIn": {"low": 0.5}})
    game.hurt, game.shuts = {30: 60}, True
    play.save(WALK)
    assert {one["value"] for one in play.say("run")["losses"]} == {"player.health"}


def test_an_attempt_keeps_the_lowest_and_the_highest(play):
    game = play.open(ends=60, notes={
        "player.health": {"low": 40, "show": True}, "boss.hitsIn": {"show": True, "says": {"9": "--"}},
        "boss.open": {"show": True}, "player.x": {"low": 0}})
    game.result, game.hurt = "won", {20: 5, 40: 95}  # nearly lost, and well again at the end
    play.save(WALK)
    record = play.say("run")
    assert record["ranges"] == {"player.health": {"lowest": 5, "highest": 95, "watch": True}}, "9 stands for none, and yes or no is no number"
    assert line(record) == "Attempt 1, seed 1: won at 1.0 s. Lowest player.health: 5."


def test_a_script_takes_over_a_recording(play):
    game = play.open(ends=90)
    play.save(IMPORT + '@rule("a")\ndef a(s): return do.move(0.5 + s.time / 9, 0.1)\n')
    first = play.say("run", seed=3)
    play.save(IMPORT + '@rule("b")\ndef b(s): return do.move(-1, 0)\n')
    for fast in (False, True):
        with exact():
            joined = play.say("run", **{"from": first["n"]}, at=0.75, fast=fast)
            old, new = play.engine.shelf.tape(first["n"]), play.engine.shelf.tape(joined["n"])
            same = [line for line in old["inputs"] if line[0] < 45]
            late = new["inputs"][len(same)][0] - 45
            assert late <= 9, "the script goes on at once"
        assert joined["from"] == {"attempt": first["n"], "at": 0.75} and joined["seed"] == 3
        assert new["inputs"][:len(same)] == same and new["inputs"][len(same)][2] == [-1, 0] and late >= 0
        rules = play.log("rule", joined["n"])
        assert rules[0]["t"] >= 0.75
        if not fast:  # it may skip the whole recording before the first read
            assert [line["control"] for line in play.log("control", joined["n"])] == ["tape", "script"]
        play.replays_the_same(joined["n"])
    assert not play.engine.shelf.read(joined["n"]).get("best") and game.done
    answer = play.host.run("run", **{"from": first["n"]}, at=31)
    assert answer["error"] == "Attempt 1 lasted 1.5 s." and answer["try"] == "taketurn-host run --from 1 --at 1"


def test_measure_reads(play):
    play.open()
    play.live(WALK)
    answer = play.say("measure", what="reads", count=60)
    assert answer["readMs"]["count"] == 60
    assert re.fullmatch(r"60 reads\. Middle [\d.]+ ms\. 95%: [\d.]+\. 99%: [\d.]+\. Slowest [\d.]+\. Late: \d+\.",
                        words("measure", {"data": answer}))
    saved = json.loads((play.folder / ".taketurn" / "attempts" / f"{answer['n']}.reads.json").read_text())
    assert len(saved) == 60


@pytest.mark.parametrize("command, args, error, attempt", [
    ("run", {}, "There is no taketurn/script.py yet.", "write one, then taketurn-host run"),
    ("run", {"level": 3, "script": "taketurn/x.py"}, "This game has no levels to choose.",
     "taketurn-host run. If it does have levels, its reset must take a level: with recordTape, say levels: true"),
    ("measure", {"what": "reads"}, "Nothing is playing", "taketurn-host run --live"),
    ("replay", {"n": 5}, "There is no recording of attempt 5.", "taketurn-host attempts"),
    ("run", {"from": 5, "at": 3, "script": "taketurn/x.py"}, "There is no recording of attempt 5.",
     "taketurn-host attempts"),
    ("allow", {"origin": "example.com"}, "example.com is not an address", "taketurn-host allow https://example.com"),
])
def test_what_a_command_says_when_it_cannot(play, command, args, error, attempt):
    play.open()
    (play.folder / "taketurn" / "x.py").write_text(WALK)
    answer = play.host.run(command, **args)
    assert not answer["ok"] and answer["error"].startswith(error) and answer["try"] == attempt


def test_a_game_with_no_tape(play):
    play.open(tape=False, ends=12)
    play.save(WALK)
    record = play.say("run")
    assert record["result"] == "died" and record["firstStepAt"] > 1e12 and not play.engine.shelf.tape(1)
    for command, args in (("replay", {}), ("run", {"from": 1, "at": 1})):
        assert play.host.run(command, **args)["error"] == (
            "This game cannot repeat a run: it has no get_tape and play_tape.")


def test_a_script_that_does_not_load_starts_nothing(play):
    game = play.open()
    play.save(IMPORT + '@rule("' + "x" * 52 + '")\ndef r(s): pass\n')
    answer = play.host.run("run")
    assert "This sentence has 52 characters. The limit is 45." in answer["error"]
    assert not play.fight and "reset" not in [name for name, _, _ in game.given]


def test_allow_and_add_endpoint(play, tmp_path):
    play.open()
    assert words("allow", {"data": play.say("allow", origin="https://Example.com/")}) == "Added."
    play.say("allow", origin="https://example.com")
    config = json.loads((play.folder / "taketurn.json").read_text())
    assert config["allowOrigins"] == ["https://example.com"] and config["keys"] == KEYS
    assert play.host.link.allows("https://example.com") and not play.host.link.allows("https://example.org")
    (tmp_path / "mine" / "src").mkdir(parents=True)
    added = play.say("add-endpoint", folder=str(tmp_path / "mine"))
    assert words("add-endpoint", {"data": added}) == "Added src/taketurn-endpoint.js."
    assert added["for"] == "web"
    assert (tmp_path / "mine" / "src" / "taketurn-endpoint.js").read_text(encoding="utf-8").startswith("// TakeTurn")
    (tmp_path / "mine" / "src" / "taketurn-endpoint.js").write_text("mine")
    assert not play.host.run("add-endpoint", folder=str(tmp_path / "mine"))["ok"]


def test_times_can_grow_while_they_are_read():
    class Growing(list):
        def __len__(self):  # the loop adds one at every look
            self.append(1.0)
            return super().__len__()

    assert spread(Growing([1.0] * 10))["p99"] == 1.0


def test_the_last_level_is_said(play):
    play.open(ends=6, levels=True)
    play.save(WALK)
    assert play.say("run", level=3)["level"] == 3
    assert words("reset", {"data": play.say("reset", seed=4)}) == "Ready. Level 3, as last time, seed 4."
    assert words("run", {"data": play.say("run", live=True)}).startswith(
        "Playing attempt 2, level 3 and seed 1, as last time. Save the script")
    play.say("stop")
    assert words("run", {"data": play.say("run", live=True, level=1, seed=4)}).startswith("Playing attempt 3, seed 4. Save the script")
    assert words("reset", {"data": play.say("reset", level=1)}) == "Ready. Level 1, seed 4, as last time.", "the one that still plays"


def test_level_0_is_a_level(play):
    play.open(ends=6, levels=True)
    play.save(WALK)
    one = play.say("run", level=0)
    assert one["level"] == 0 and line(one).startswith("Attempt 1, level 0, seed 1: lost at ")
    assert play.say("reset")["level"] == 0


def test_a_game_with_no_seed_gets_none(play):
    game = play.open(ends=6, seeds=False)
    play.save(WALK)
    tries = play.say("run", keep=True, times=2)["attempts"]
    assert [one["seed"] for one in tries] == [None, None] and line(tries[0]).startswith("Attempt 1: lost at ")
    assert play.say("reset")["seed"] is None
    assert all("seed" not in args for name, args, _ in game.given if name == "reset")
    assert play.say("replay", n=1, fast=True)["hash"] == tries[0]["hash"]


def test_an_attempt_keeps_the_values_it_ended_with(play):
    game = play.open(ends=6)
    game.world |= {"player": {"coins": 85, "health": 0}, "wave": 4, "note": "last stand"}
    play.save(WALK)
    kept = play.say("run")["values"]
    assert (kept["player.coins"], kept["wave"], kept["note"]) == (85, 4, "last stand")
    assert not {"packs", "time", "over", "killedBy", "seed"} & set(kept), "no lists, and nothing said twice"


@pytest.mark.exact
def test_a_game_says_how_often_its_state_changes(play):
    game = play.open()
    (play.folder / "taketurn.json").write_text(json.dumps({"name": "Stub", "keys": KEYS, "rate": 60}))
    game.slow_look = 0.014  # one answer a frame
    play.live(WALK)
    until(lambda: len(play.fight.reads) > 150)
    assert not play.fight.slow_reads
    game.slow_look = 0.04
    until(lambda: play.fight.slow_reads, 10)
    play.say("stop")


def test_a_look_may_take_longer_than_a_call(play):
    game = play.open()
    game.slow_look = 0.7  # a call has 0.4 s here
    assert play.say("state")["seed"] == 1


def test_actions_with_no_key_are_said(play):
    play.open()
    (play.folder / "taketurn.json").write_text(json.dumps({"name": "Stub", "keys": {"dash": KEYS["dash"]}}))
    assert "taketurn.json has no key for: move, strike. With real keys" in words("acts", {"data": play.say("acts", acts="keys")})
    assert play.say("acts", acts="both")["noKey"] == ["move"]
    assert words("acts", {"data": play.say("acts", acts="driver")}) == "Using driver."


@pytest.mark.exact
def test_a_move_that_goes_on_is_sent_again(play):
    """Some games let go of every key by themselves. The log still has it as one action."""
    game = play.open()
    play.live(WALK)
    until(lambda: play.fight.t > 0.2)
    game.way = 0, 0  # the game forgot it
    until(lambda: game.way == (1, 0), 2)
    time.sleep(1.2)
    moves = [args for name, args, _ in game.given if name == "move"]
    assert 3 <= len(moves) <= 8 and len(play.log("action")) == 1
    play.say("stop")


@pytest.mark.exact
def test_a_key_is_held_for_the_actions_own_length(play, monkeypatch):
    """A rule may leave the length out. The driver uses the game's own then, and so do real keys."""
    guard = {"about": "Guard", "args": {"seconds": {"type": "number", "default": 0.4}}}
    monkeypatch.setitem(ACTIONS, "guard", guard)
    (play.folder / "taketurn.json").write_text(json.dumps(
        {"name": "Stub", "keys": {**KEYS, "guard": {"button": "g", "hold": True}}}))
    play.open()
    play.live(IMPORT + '@rule("Guard", every=5)\ndef guard(s): return do.guard()\n', acts="keys")
    until(lambda: len(play.log("input")) == 1)
    one = play.log("input")[0]
    assert 0.35 <= one["up"] - one["down"] <= 0.6
    play.say("stop")


def test_slow_reads_name_the_setting(play):
    game = play.open()
    play.live(WALK)
    game.slow_look = 0.014
    until(lambda: play.fight.slow_reads)
    play.say("stop")
    assert any('"rate": 60' in note for note in play.engine.shelf.list()[-1]["notes"])
