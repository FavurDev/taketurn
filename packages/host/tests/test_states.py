"""The record of a run: its states, its timeline, and why it ended. design/04-scripts.md, Attempts."""

import itertools
import json
import re
import threading
import time
from dataclasses import replace

import pytest
from taketurn.window.models import CapturedImage
from taketurn.window.png import encode_png

from taketurn_host import __version__, story, timeline
from taketurn_host.attempts import Shelf, States, spread
from taketurn_host.cli import ask, line, main, parser, words
from taketurn_host.stay import Stay
from tests.steady import about_the_game, exact
from tests.test_connector import use
from tests.test_engine import FAST, IMPORT, WALK, Play, play  # noqa: F401
from tools.stage import until

DASH = IMPORT + '@rule("Dash all the time")\ndef dash(s): return do.dash()\n'


def states(play, n=1):  # noqa: F811
    return [json.loads(line) for line in play.engine.shelf.states(n).read_text().splitlines()]


# The states


@pytest.mark.exact
def test_an_attempt_keeps_the_state_ten_times_a_second_and_at_each_loss(play):  # noqa: F811
    game = play.open(ends=90)
    game.hurt = {33: 70, 34: 65}
    play.save(WALK)
    record = play.say("run")
    kept = states(play)
    assert 13 <= len(kept) <= 20 and record["states"] == ".taketurn/attempts/1.states.jsonl"
    assert [one["t"] for one in kept] == sorted(one["t"] for one in kept) and all(one["state"]["packs"] for one in kept)
    assert [loss["t"] for loss in record["losses"]][0] in [round(one["t"], 2) for one in kept], "the moment of the loss is there"
    assert kept[-1]["state"]["over"] and kept[-1]["state"] == game._state(), "the last line is how it ended"
    size = len(kept)
    time.sleep(0.3)
    assert len(states(play)) == size, "nothing more once it is over"


def test_a_state_that_does_not_change_is_kept_once(play):  # noqa: F811
    play.open(tape=False).frozen = True
    play.live(WALK)
    until(lambda: len(play.fight.reads) > 60)
    play.say("stop")
    assert len(states(play)) == 1


def test_the_whole_last_state_needs_no_game(play, capsys):  # noqa: F811
    game = play.open(ends=20)
    play.save(WALK)
    play.say("run")
    game.close()
    assert play.say("state", n=1, path="packs") == [{"x": 3, "z": 4}], "a list too"
    assert main(["state", "player.health", "--attempt", "1"]) == 0
    assert capsys.readouterr() == ("80\n", "")
    assert play.host.run("state", n=7)["error"] == "There is no attempt 7."
    play.engine.shelf.states(1).unlink()
    assert play.host.run("state", n=1)["error"] == "Attempt 1 has no saved state.", "one from an older host"


def test_a_long_attempt_keeps_one_state_a_second(tmp_path, monkeypatch):
    monkeypatch.setattr("taketurn_host.attempts.LARGE", 300)
    kept = States(tmp_path / "1.states.jsonl")
    for tick in range(600):  # 5 s
        kept.keep(tick / 120, {"time": tick, "text": "x" * 80}, 100 + tick / 120)
        time.sleep(0.0005)
    kept.keep(5, {"time": "a loss"}, 105, must=True)
    kept.close()
    lines = [json.loads(line) for line in kept.file.read_text().splitlines()]
    assert 7 <= len(lines) <= 12 and lines[-1]["state"] == {"time": "a loss"}


def test_half_a_line_at_the_end_costs_nothing(tmp_path):
    shelf = Shelf(tmp_path)
    shelf.open()
    shelf.states(3).write_text('{"t":1,"state":{"a":1}}\n{"t":2,"sta')
    assert shelf.last_state(3) == {"a": 1} and shelf.last_state(4) is None


@pytest.mark.exact
def test_the_states_do_not_slow_the_tick(play, monkeypatch, capsys):  # noqa: F811
    """A crowd of 100: each state is 6 KB."""
    game = play.open()
    game.world["crowd"] = [{"id": n, "x": n / 7, "z": n / 3, "health": 100} for n in range(100)]
    found = {}
    for name in ("without", "with"):
        with monkeypatch.context() as patch:
            if name == "without":
                patch.setattr(type(play.engine), "_keep_state", lambda *_: None)
            play.live(WALK)
            until(lambda: len(play.fight.ticks) > 480, 15)
            found[name] = spread(play.fight.ticks[100:])
            play.say("stop")
    with capsys.disabled():
        print(f"\ntick in ms: {found}")
    assert found["with"]["middle"] < found["without"]["middle"] + 1


# The log


def test_the_log_has_an_action_once_while_a_rule_goes_on(play):  # noqa: F811
    game = play.open()
    play.live(DASH)
    until(lambda: game.dashes > 45)
    play.say("stop")
    log = play.log()
    assert [one["kind"] for one in log if one["kind"] in ("action", "again")] == ["action", "again"]
    assert log.index(play.log("again")[0]) < len(log) - 1, "before the end line"
    dashes = [one for one in story.spelled_out(log) if one["kind"] == "action"]
    assert len(dashes) == game.dashes > 40 and dashes[-1]["t"] == play.log("again")[0]["t"]
    assert "actMs" in dashes[0] and not any("actMs" in one for one in dashes[1:])


@pytest.mark.exact
def test_an_action_of_another_rule_or_with_other_words_is_a_new_line(play):  # noqa: F811
    play.open()
    play.live(IMPORT + '@rule("Now and then", every=0.1)\ndef a(s): return do.dash()\n')
    until(lambda: len(play.log("action")) >= 4)
    play.say("stop")
    assert not play.log("again")


@pytest.mark.exact
def test_a_tape_made_from_the_log_has_every_action(play):  # noqa: F811
    game = play.open()
    play.live(DASH)
    until(lambda: game.dashes > 35)
    game.deaf.set()
    until(lambda: not play.fight)
    tape = play.engine.shelf.tape(1)
    assert tape["from"] == "log" and abs(len(tape["inputs"]) - game.dashes) <= 1 and game.dashes > 30
    steps, was = [one[0] for one in tape["inputs"]], [one[0] for one in game.inputs]
    assert steps == sorted(steps) and abs(steps[-1] - was[-1]) <= 3
    game.deaf.clear()
    assert play.say("state")["seed"] == 1, "it answers again"


# The timeline


@pytest.mark.exact
def test_the_timeline_of_an_attempt(play, capsys):  # noqa: F811
    game = play.open(ends=90)
    game.hurt = {30: 60}
    play.save(IMPORT + '@rule("Dash when it is hurt")\ndef hurt(s):\n    if 40 < s.player.health < 70 and s.time < 0.8: return do.dash()\n'
              '@rule("Otherwise walk")\ndef walk(s): return do.move(1, 0)\n')
    play.say("run", acts="driver")
    assert main(["attempts", "1", "--timeline"]) == 0
    said = capsys.readouterr().out.splitlines()
    for same in (["--timeline", "--attempt", "1"], ["--attempt", "1", "--timeline"], ["--timeline", "1"]):
        assert main(["attempts", *same]) == 0 and capsys.readouterr().out.splitlines() == said
    assert main(["attempts", "--timeline", "--attempt", "9"]) == 1 and "There is no attempt 9." in capsys.readouterr().err
    assert said[0].startswith("Attempt 1, seed 1: lost at 1.5 s, by ring.")
    rows = play.say("attempts", timeline=True)["timeline"]
    assert len(said) == len(rows) + 1 and [one["t"] for one in rows] == sorted(one["t"] for one in rows)
    by = {}
    for one in rows:
        by.setdefault(one["what"], []).append(one)
    walk, dash = by["rule"]
    assert (walk["text"], dash["text"]) == ("Otherwise walk", "Dash when it is hurt")
    assert walk["until"] == 1.5 and 0.45 < dash["t"] < 0.6 and 0.75 < dash["until"] < 0.9
    assert dash["because"] == "player.health 80 -> 60"
    assert {one["text"] for one in by["key"]} == {"right for move", "space for dash"}, "the names in taketurn.json"
    assert by["lost"][0]["text"].startswith("20 of player.health, 80 to 60, at x ")
    assert rows[0]["text"] == "seed 1, level 1, driver" and rows[-1]["text"] == "lost, by ring"
    assert play.host.run("attempts", n=9, timeline=True)["error"] == "There is no attempt 9."
    assert [one["n"] for one in play.say("attempts", n=1)] == [1]


def test_the_timeline_of_an_attempt_from_before(tmp_path):
    """Its files stay as they are: "died", W A S D for the arrow keys, and a loss for each number that is marked low."""
    from taketurn_host.attempts import Shelf
    shelf = Shelf(tmp_path)
    shelf.open()
    log = [{"t": 0, "kind": "start", "seed": 1, "level": 1, "acts": "driver", "rules": ["Creep"]},
           {"t": 1, "kind": "input", "control": "d", "action": "move", "down": 0, "up": 1},
           {"t": 2, "kind": "input", "control": "s", "action": "bluff", "down": 2, "up": 2.1},
           {"t": 9, "kind": "end", "result": "died", "killedBy": "too keen"}]
    (shelf.attempts / "1.log.jsonl").write_text("".join(json.dumps(line) + "\n" for line in log))
    record = {"n": 1, "losses": [{"t": 0.1, "until": 9, "value": "daisy.open", "from": 100, "to": 52, "lost": 48, "hits": 530},
                                 {"t": 3, "until": 3, "value": "player.hearts", "from": 3, "to": 2, "lost": 1, "hits": 1}]}
    keys = {"move": {"axes": {"x": ["left", "right"]}}, "bluff": {"button": "down"}}
    said = [(row["what"], row["text"]) for row in timeline.timeline(shelf, record, {"keys": keys})]
    assert said[1:] == [("key", "right for move"), ("key", "down for bluff"), ("lost", "1 of player.hearts, 3 to 2"), ("end", "lost, by too keen")]
    assert ("key", "d for move") in [(row["what"], row["text"]) for row in timeline.timeline(shelf, record)], "no map, no change"


@pytest.mark.exact
def test_the_timeline_of_a_game_with_no_keys_and_of_an_old_log(play):  # noqa: F811
    (play.folder / "taketurn.json").write_text('{"name": "Stub"}')
    play.open(ends=30)
    play.save(DASH)
    play.say("run")
    log = play.engine.shelf.attempts / "1.log.jsonl"
    old = [json.loads(line) for line in log.read_text().splitlines()]
    old[0].pop("rules")  # as before 25 December 2026: every ask has its line, and no line names the rules
    log.write_text("".join(json.dumps(line) + "\n" for line in story.spelled_out(old)))
    rows = play.say("attempts", timeline=True)["timeline"]
    assert [one["text"] for one in rows if one["what"] == "rule"] == ["Dash all the time"]
    action = next(one for one in rows if one["what"] == "action")
    assert action["text"] == "dash" and action["times"] > 20 and action["until"] > 0.4


def test_a_change_of_the_script_is_in_the_timeline(play):  # noqa: F811
    play.open()
    play.live(WALK)
    until(lambda: play.fight.t > 0.2)
    play.save(DASH)
    until(lambda: play.log("script"))
    until(lambda: play.fight.lit == [0])
    time.sleep(0.1)
    rows = play.say("attempts", timeline=True)["timeline"]
    told = [one["text"] for one in rows]  # a save empties the file first, and the host may read it then: that is a version too
    assert any(re.fullmatch(r"script version \d+ plays\. Changed: Dash all the time", one) for one in told), told
    assert [one["text"] for one in rows if one["what"] == "rule"] == ["Walk", "Dash all the time"], "while it plays, too"
    assert timeline.told(rows).count("\n") == len(rows) - 1
    play.say("stop")


# An attempt that gets nowhere


def stay(places, step=1 / 60):
    seen = Stay()
    for n, (x, y) in enumerate(places):
        seen.see({"x": x, "y": y}, n * step, n * step)
    return seen.longest[0]


def test_what_counts_as_getting_nowhere():
    walk = [(n * 3, 0) for n in range(600)]  # 10 s, 1800 wide
    jump = [abs((n % 60) - 30) * (1 + n % 7 / 1000) for n in range(1800)]  # 30 s, no two jumps quite the same
    assert stay(walk) < 1
    assert stay(walk + [(1800, y) for y in jump]) > 28, "he jumps on the spot"
    assert stay(walk + [(1800 + n % 40, 0) for n in range(1800)]) > 28, "he walks to and fro at a wall"
    assert stay(walk + [(1800 - abs(n % 400 - 200), 0) for n in range(1800)]) < 3, "a fight in an arena is no spot"
    assert stay(walk + [(1800, n) for n in range(1800)]) < 3, "he climbs"
    empty = Stay()
    empty.see({"health": 3}, 60, 60)
    assert empty.longest[0] == 0, "a game that does not say where he is"


@pytest.mark.exact
def test_a_stall_ends_an_attempt_and_the_next_one_starts(play):  # noqa: F811
    play.open()
    play.save(IMPORT + '@rule("Walk, and then hit the wall")\ndef a(s): return do.move(1 if s.time < 0.3 else 0, 0), do.strike()\n')
    tries = play.say("run", keep=True, times=2, stall=0.5, wait=True)["attempts"]
    assert [one["result"] for one in tries] == ["stopped", "stopped"] and all(0.7 < one["seconds"] < 1.2 for one in tries)
    stood = play.say("state", n=1, path="player.x")
    assert 1.5 < stood < 4 and tries[0]["notes"][0].startswith(f"The player stayed near x {stood:.4g}, z 0 for 0.5 s of play, so I stopped")


def test_a_stall_needs_to_know_where_he_is(play):  # noqa: F811
    game = play.open()
    play.save(WALK)
    assert "above 0" in play.host.run("run", stall=0)["error"]
    state = game._state
    game._state = lambda: {**state(), "player": {"health": 1}}
    answer = play.host.run("run", stall=20)
    assert "no player.x" in answer["error"] and answer["try"] == "taketurn-host run --limit 120"


def test_an_attempt_says_when_the_player_got_nowhere(start, windows, folder):
    play = Play(start(replace(FAST, stuck=0.5)), folder, {})  # noqa: F811
    game = play.open(ends=80)
    play.save(IMPORT + '@rule("Strike")\ndef a(s): return do.strike()\n')
    with exact():
        [note] = about_the_game(play.say("run").get("notes", [])) or ["none"]
        assert note.startswith("The player stayed near x 0.1, z 0 for 1 s of play, from 0 s on.") and "--stall 20" in note
    play.save(WALK)
    assert not about_the_game(play.say("run").get("notes", [])), "he walks"
    play.engine.stop()
    game.close()


@pytest.mark.exact
def test_a_limit_counts_the_games_own_time(play):  # noqa: F811
    """A game at half speed, as on a slow PC. Its own clock runs, so that one counts, and the attempt's seconds say the same."""
    game = play.open(tape=False)
    state, looks = game._state, []

    def half():
        now = state()
        if looks and now["time"] / 2 < looks[-1]:  # a new run
            looks.clear()
        looks.append(now["time"] / 2)
        return {**now, "time": looks[-1]}

    game._state = half
    play.save(WALK)
    began = time.monotonic()
    one = play.say("run", limit=0.6)
    late = max(after - before for before, after in itertools.pairwise(looks))
    assert 0.55 <= one["seconds"] <= 0.65 + late, "it ends at the first look after that"
    assert time.monotonic() - began > 1.1


# What an attempt says of itself


def test_an_attempt_names_its_script_and_its_versions(play):  # noqa: F811
    play.open(ends=6)
    (play.folder / "taketurn" / "other.py").write_text(WALK)
    record = play.say("run", script="taketurn/other.py")
    assert (record["scriptFile"], record["hostVersion"], record["gameVersion"]) == ("taketurn/other.py", __version__, "1")


@pytest.mark.parametrize("said, kept", [("2.4", "2.4"), ("0", None)])
def test_a_game_with_no_tape_may_give_its_version(play, said, kept):  # noqa: F811
    play.open(ends=6, tape=False)
    play.host.link.game.about["version"] = said
    play.save(WALK)
    assert play.say("run")["gameVersion"] == kept


def test_the_seed_of_last_time_is_said(play):  # noqa: F811
    play.open(ends=6)
    play.save(WALK)
    first, second = play.say("run", seed=7), play.say("run")
    assert "seedAsLast" not in first and second["seedAsLast"] is True and second["seed"] == 7
    assert line(second).startswith("Attempt 2, seed 7 as last time: lost at ")
    tries = play.say("run", keep=True, times=2)["attempts"]
    assert [(one["seed"], one.get("seedAsLast")) for one in tries] == [(7, True), (8, None)]
    assert words("reset", {"data": play.say("reset")}) == "Ready. Seed 8, as last time."


def test_a_random_seed():
    seeds = {parser().parse_args(["run", "--seed", "random"]).seed for _ in range(20)}
    assert len(seeds) > 10 and all(isinstance(one, int) and one > 0 for one in seeds)
    assert parser().parse_args(["reset", "--seed", "7"]).seed == 7
    with pytest.raises(SystemExit):
        parser().parse_args(["run", "--seed", "lucky"])


def test_the_state_says_which_attempt_it_belongs_to(play, capsys):  # noqa: F811
    play.open()
    assert "attempt" not in ask("state", {}, 5), "no attempt yet"
    play.live(WALK)
    assert ask("state", {}, 5)["attempt"] == {"n": 1, "playing": True}
    play.say("stop")
    assert main(["state", "player.health"]) == 0
    out, err = capsys.readouterr()
    assert out == "80\n" and err.startswith("Attempt 1 is over: stopped at "), "apart, so a program can still read the state"
    assert main(["state", "--json"]) == 0
    out, err = capsys.readouterr()
    assert json.loads(out)["attempt"]["result"] == "stopped" and not err


def test_the_state_of_a_replay_does_not_say_that_the_attempt_is_over(play, capsys):  # noqa: F811
    play.save(WALK)
    play.open(ends=90)
    play.say("run")
    seen = []
    replay = threading.Thread(target=lambda: play.say("replay", n=1))
    replay.start()
    until(lambda: play.engine.playing_back)
    assert main(["state", "player.health"]) == 0
    seen.append(capsys.readouterr().err)
    assert ask("state", {}, 5)["attempt"] == {"n": 1, "playing": False, "replay": True}
    replay.join()
    assert seen == ["This is a replay of attempt 1.\n"]
    assert main(["state", "player.health"]) == 0
    assert capsys.readouterr().err.startswith("Attempt 1 is over: "), "and after it, the attempt again"


def test_a_game_too_slow_for_a_hundred_reads_is_slow_too(play):  # noqa: F811
    play.open()
    play.live(WALK)
    fight = play.fight
    play.say("stop")
    fight.recent.clear()
    fight.slow_reads, now = False, time.monotonic()
    fight.recent.extend((now - 9.5 + n / 5, 180) for n in range(47))  # five a second
    play.engine._timed_read(fight, 180)
    assert fight.slow_reads
    fight.slow_reads = False
    fight.recent.clear()
    play.engine._timed_read(fight, 180)
    assert not fight.slow_reads, "one read says nothing"


def test_slow_reads_say_that_the_attempt_counts(play):  # noqa: F811
    config = json.loads((play.folder / "taketurn.json").read_text()) | {"rate": 60}
    (play.folder / "taketurn.json").write_text(json.dumps(config))
    game = play.open()
    play.live(WALK)
    game.slow_look = 0.04
    until(lambda: play.fight.slow_reads, 15)
    play.say("stop")
    assert play.engine.shelf.read(1)["notes"] == [
        "Many reads were slow, so the rules saw the game a little late. The attempt still counts."]


def test_an_agent_reads_the_record_through_the_connector(play):  # noqa: F811
    play.open(ends=20)
    play.save(WALK)
    play.say("run")
    (state, _), (old, _), (told, failed) = use(
        ("get_state", {"path": "player.health"}), ("get_state", {"path": "over", "attempt": 1}), ("attempts", {"timeline": True}))
    assert state.startswith("80Attempt 1 is over: lost at ") and old == "true"
    assert not failed and "rule   Walk" in told


# The picture of the end


def test_the_picture_of_a_game_that_starts_again_at_once(play, monkeypatch):  # noqa: F811
    """It shows the end for a moment, and then the next round. Ours is taken 0.3 s later, so the first look counts."""
    game = play.open(ends=20)

    def shot(color):
        return CapturedImage(1, 1, 4, "BGRA32", bytes([color, 1, 1, 255]), "fake", round(time.time() * 1000), 1.0)

    monkeypatch.setattr(play.host.link.windows, "capture_client_area", lambda handle, region=None: shot(9 if game.done else 5))
    play.save(WALK)
    play.live()
    until(lambda: play.engine.picturing)
    time.sleep(0.1)
    with game.guard:
        game._new(1, 1)
    play.engine.picturing.join(5)
    assert (play.engine.shelf.attempts / "1.png").read_bytes() == encode_png(shot(9))
