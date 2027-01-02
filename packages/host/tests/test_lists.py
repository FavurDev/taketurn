"""Many runs in one table, a script tried on a saved attempt, and how rules work, offline."""

import inspect
import json
import re
from pathlib import Path

import pytest

import taketurn_host
from taketurn_host import helptext
from taketurn_host.attempts import Shelf
from taketurn_host.cli import main, parser
from taketurn_host.link import LATE
from taketurn_host.project import HostError
from taketurn_host.table import numbers, table, told
from tests.test_connector import use
from tests.test_engine import IMPORT, WALK, play  # noqa: F401
from tools.stage import until

PAGE = Path(__file__).parents[3] / "docs-site" / "docs" / "scripts.md"
DASH = IMPORT + '@rule("Dash all the time")\ndef dash(s): return do.dash()\n'
TURN = IMPORT + 'WAY = 1\n@rule(f"Go {WAY}")\ndef go(s): return do.move(WAY, 0)\n'


@pytest.fixture
def two(play):  # noqa: F811
    for name, text in (("a.py", WALK), ("b.py", DASH)):
        (play.folder / name).write_text(text)
    return play


# A list of runs


def test_a_page_that_loads_again_costs_a_list_one_run(two):
    first = two.open(ends=100_000)
    two.say("run", scripts=["a.py", "b.py"], seeds=[1, 2], live=True)
    until(lambda: two.fight and two.fight.started)
    first.ends = 30
    first.close()
    two.open(ends=30)
    until(lambda: two.engine.plan.done.is_set(), 20)
    assert [one["result"] for one in two.engine.shelf.list()] == ["stopped", "died", "died", "died"] and not two.engine.plan.error


def test_an_answer_that_comes_late_costs_a_list_one_start(two, monkeypatch):
    two.open(ends=6)
    begin, late = two.engine._begin, [1, 1]

    def slow():
        if two.engine.plan.ended and late:
            raise HostError(f"The game stopped answering{late.pop() and ''}.", "", LATE)
        begin()

    monkeypatch.setattr(two.engine, "_begin", slow)
    data = two.say("run", scripts=["a.py", "b.py"], seeds=[1], wait=True)
    assert len(data["attempts"]) == 2 and not late


def test_a_game_that_stays_away_ends_the_list(two):
    game = two.open(ends=100_000)
    two.say("run", scripts=["a.py", "b.py"], seeds=[1, 2], live=True)
    until(lambda: two.fight and two.fight.started)
    game.close()
    until(lambda: two.engine.plan.done.is_set(), 20)
    assert len(two.engine.plan.ended) == 1 and "No game plugged in" in str(two.engine.plan.error)


def test_two_scripts_play_in_turns_on_each_seed(two, capsys):
    two.open(ends=6, result="won", levels=True)
    assert main(["run", "a.py", "b.py", "--seeds", "1-2", "--levels", "1,3", "--wait"]) == 0
    out, err = capsys.readouterr()
    records = two.engine.shelf.list()
    assert [(one["scriptFile"], one["seed"], one["level"]) for one in records] == [
        ("a.py", 1, 1), ("b.py", 1, 1), ("a.py", 2, 1), ("b.py", 2, 1), ("a.py", 1, 3), ("b.py", 1, 3), ("a.py", 2, 3), ("b.py", 2, 3)]
    assert [one["versions"] for one in records] == [[1], [2]] * 4, "each text keeps its number"
    lines = out.splitlines()
    assert lines[0].split() == ["attempt", "script", "level", "seed", "result", "seconds", "ended", "by"]
    assert lines[1].split()[:5] == ["1", "a.py", "1", "1", "won"] and len(lines) == 12
    assert lines[10].startswith("a.py, version 1: won 4 of 4. Wins took 0.1") and lines[11].startswith("b.py, version 2: won 4 of 4.")
    assert "until the last one" in err
    assert not (two.engine.shelf.root / "tries.jsonl").read_text().count("Dash all the time\"]"), "not told as a change of the other script"


def test_a_list_that_takes_long_answers_with_what_ended(two, capsys):
    two.open(ends=130)  # each takes over 2 s, and the test's host answers after 5
    assert main(["run", "a.py", "b.py", "--seeds", "1-3"]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == (
        "2 of 6 runs are done, and the others play on. All of them, later: taketurn-host attempts --table --last 6")
    two.save(DASH)
    (two.folder / "a.py").write_text(DASH)  # a save in the middle changes nothing in this list
    until(lambda: len(two.engine.shelf.list()) == 3, 15)
    assert [one["versions"] for one in two.engine.shelf.list()] == [[1], [2], [1]]
    until(lambda: two.fight and two.fight.started)
    two.say("stop")
    data = two.say("attempts", table=True)
    assert [(one["script"], one["won"], one["of"], one["stopped"]) for one in data["scripts"]] == [("a.py", 0, 2, 0), ("b.py", 0, 1, 1)]


def test_a_list_can_answer_at_once_and_play_each_more_often(two):
    two.open(ends=6)
    data = two.say("run", scripts=["a.py", "b.py"], times=2, live=True)
    assert (data["result"], data["of"], data["attempts"]) == ("running", 4, [])
    until(lambda: two.engine.plan.done.is_set(), 15)
    assert [(one["scriptFile"], one["seed"]) for one in two.engine.shelf.list()] == [("a.py", 1), ("b.py", 1)] * 2


def test_one_rule_that_is_stuck_does_not_end_the_list(two):
    two.open(ends=150)
    (two.folder / "a.py").write_text(IMPORT + '@rule("Think")\ndef a(s):\n    while s.time > 0.2: pass\n')
    data = two.say("run", scripts=["a.py", "b.py"], seeds=[1, 2], wait=True)
    assert [one["result"] for one in data["attempts"]] == ["stopped", "died"] * 2
    assert data["scripts"][0]["stopped"] == 2 and data["scripts"][1]["of"] == 2


def test_a_list_says_no_before_it_starts(two):
    (two.folder / "bad.py").write_text(IMPORT + f'@rule("{"x" * 46}")\ndef a(s): pass\n')
    answer = two.host.run("run", scripts=["a.py", "bad.py"], seeds=[1])
    assert "bad.py does not work yet" in answer["error"] and "The limit is 45" in answer["error"], "with no game open"
    assert answer["try"].endswith("taketurn-host help rules")
    assert "The limit is 45" in two.host.run("soak", script="bad.py", seeds=2)["error"], "and before a window opens"
    two.save(WALK)
    two.open(ends=6, seeds=False)
    assert "takes no seed" in two.host.run("run", seeds=[1, 2])["error"]
    assert "--times 2" in two.host.run("run", scripts=["a.py", "b.py"], keep=True)["try"]
    assert two.engine.shelf.list() == []


def test_a_run_says_the_level_it_takes_from_the_last_one(play, capsys):  # noqa: F811
    play.save(WALK)
    play.open(ends=6, levels=True)
    assert main(["run", "--levels", "1-3", "--seed", "1", "--wait"]) == 0
    assert "as last time" not in capsys.readouterr().err
    assert main(["run", "--seeds", "1-2", "--wait"]) == 0
    assert "Level 3, as last time. To choose: --level 1" in capsys.readouterr().err
    assert main(["run", "--wait"]) == 0
    assert "Level 3, as last time." in capsys.readouterr().err
    assert main(["run", "--level", "1", "--wait"]) == 0
    assert "as last time. To choose" not in capsys.readouterr().err
    assert main(["run", "--wait"]) == 0
    assert "Level" not in capsys.readouterr().err, "level 1 is what anybody expects"


def test_one_run_is_a_few_lines_and_json_has_it_all(play, capsys):  # noqa: F811
    play.save(WALK)
    play.open(ends=40)
    assert main(["run", "--seed", "7", "--wait"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Attempt 1, seed 7: ") and len(out.splitlines()) <= 6
    assert "Rules that acted: Walk." in out and "All of it: taketurn-host attempts --last 1" in out
    assert main(["run", "--seed", "7", "--wait", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["data"]["actMs"]["count"] >= 0


def test_numbers():
    assert numbers("1-3,7") == [1, 2, 3, 7] and numbers("4") == [4]
    for wrong in ("5-1", "a", "1-", ""):
        with pytest.raises(ValueError, match="no list of numbers"):
            numbers(wrong)
    with pytest.raises(SystemExit):
        parser().parse_args(["run", "--seeds", "5"])  # five seeds, or seed five?


def test_a_table_of_old_attempts(capsys):
    def one(n, version, result="died", **more):
        return {"n": n, "versions": [version], "seed": n, "level": 1, "seconds": 10.0 * n, "result": result, "killedBy": None, **more}

    coins = {"coins": {"lowest": 0, "highest": 40}, "player.health": {"lowest": 5, "highest": 100, "watch": True}}
    runs = [one(1, 1, "won", ranges=coins), one(2, 2), one(3, 3), one(4, 2, "stopped", timeUp="stall"), one(5, 2, "stopped"),
            one(6, 2, "crashed"), one(7, 1, "won", **{"from": {"attempt": 1, "at": 3}}), one(8, 1, "running")]
    data = table(runs, {1: 1, 2: 2, 3: 1})
    assert [(each["versions"], each["won"], each["of"], each["stopped"], each["crashed"]) for each in data["scripts"]] == [
        ([1], 1, 2, 0, 0), ([2], 0, 2, 1, 1)], "version 3 has the text of version 1"
    said = told(data)
    assert "highest coins" in said and "lowest player.health" in said and "Highest coins: 40." in said
    assert "version 2: won 0 of 2. The others ended at 30 s. 1 stopped, not counted. 1 crashed, not counted." in said
    assert "  lost  " in said and "died" not in said and data["attempts"][1]["result"] == "died", "a word for people, and the file keeps its own"
    assert "1 left out" in said and told(table([])) == "No run has ended yet."


def test_a_loss_just_after_a_pause_of_the_pc_is_named_in_the_table():
    one = {"n": 3, "versions": [1], "seed": 1, "level": 1, "seconds": 9.0, "result": "died", "killedBy": None, "blind": {"t": 8.4, "ms": 420}}
    assert "Attempt 3 was lost just after the script saw nothing for 420 ms." in told(table([one]))


def test_the_lowest_and_the_highest_of_a_script_are_what_they_say():
    def one(n, low, high):
        return {"n": n, "versions": [1], "seed": n, "level": 1, "seconds": 9.0, "result": "won", "killedBy": None,
                "ranges": {"trust": {"lowest": low, "highest": 3, "watch": True}, "score": {"lowest": 0, "highest": high}}}

    data = table([one(1, 3, 1090), one(2, 2, 4390), one(3, 3, 2110)])
    assert data["scripts"][0]["values"] == {"lowest trust": 2, "highest score": 4390}
    assert "Lowest trust: 2. Highest score: 4390, middle 2110." in told(data)


def test_a_text_that_comes_back_keeps_its_version(tmp_path):
    shelf = Shelf(tmp_path)
    assert [shelf.version(text) for text in ("a", "b", "a", "c", "b")] == [1, 2, 1, 3, 2]
    (shelf.versions / "4.py").write_text("a")  # an older host did this
    assert shelf.same_versions() == {1: 1, 2: 2, 3: 3, 4: 1}


def test_one_run_names_the_list(play, capsys):  # noqa: F811
    play.open(ends=6)
    play.save(WALK)
    assert main(["run"]) == 0
    out, err = capsys.readouterr()
    assert ": lost at " in out and err.endswith("taketurn-host run --seeds 1-5\n"), "apart from the answer"
    (play.folder / "a.py").write_text(WALK)
    assert main(["run", "a.py"]) == 0 and capsys.readouterr().err.endswith("taketurn-host run a.py --seeds 1-5\n")


def test_a_run_in_which_no_rule_acted(play, capsys):  # noqa: F811
    play.open(ends=6)
    play.save(IMPORT + '@rule("Wait for it")\ndef wait(s):\n    if s.player.health < 1: return do.dash()\n')
    assert main(["run"]) == 0
    out = capsys.readouterr().out
    assert ": lost at " in out and "Rules that acted" not in out


# A number at the top of the script


def test_a_number_of_the_script_can_be_set(play):  # noqa: F811
    game = play.open()
    play.live(TURN, set={"WAY": -1})
    until(lambda: game.way == (-1, 0))
    assert play.log("start")[0]["rules"] == ["Go -1"], "and the sentence says so"
    play.save(TURN + "# a save\n")
    until(lambda: play.log("script"))
    until(lambda: play.fight.lit == [0])
    assert game.way == (-1, 0), "a save keeps it"
    play.save(TURN.replace("WAY = 1", "WAY, OTHER = 1, 2"))
    until(lambda: play.engine.script_error)
    assert 'no "WAY" at the top' in play.engine.script_error["error"]
    play.say("stop")
    assert play.engine.shelf.read(1)["set"] == {"WAY": -1}
    answer = play.host.run("run", set={"SPEED": 3})
    assert 'has no "SPEED" at the top' in answer["error"]
    assert play.script.read_text().startswith(IMPORT + "WAY, OTHER"), "the file stays as it is"


# try


@pytest.mark.exact
def test_try_on_a_saved_attempt(play, capsys):  # noqa: F811
    game = play.open(ends=120)
    game.hurt = {60: 30}
    play.save(WALK)
    play.say("run", wait=True)
    game.close()
    play.save(IMPORT + "seen = {}\nlooks = 0\n"
              '@rule("Dash when it is hurt")\ndef hurt(s):\n    if s.player.health < 40: return do.dash()\n'
              '@rule("Look it up")\ndef look(s):\n    if 0.4 < s.time < 0.7: return seen["go"]\n'
              '@rule("Now and then", every=0.5)\ndef then(s): return do.strike(), do.dash()\n'
              '@rule("Count")\ndef count(s):\n    global looks\n    looks += 1\n    log("looks" if looks > 3 else "few")\n'
              '@rule("Otherwise walk")\ndef walk(s): return do.move(1, s.time)\n')
    assert main(["try", "--attempt", "1", "--json"]) == 1, "it found a mistake"
    data = json.loads(capsys.readouterr().out)["data"]
    rows = {row["text"]: row for row in data["rows"]}
    dash = rows["Dash when it is hurt"]
    assert 0.95 <= dash["t"] <= 1.15 and dash["until"] >= 1.8 and dash["because"] == "player.health 80 -> 30"
    assert dash["asks"] == {"dash": [{}]} and len(rows["Otherwise walk"]["asks"]["move"]) > 10
    turns = [row for row in data["rows"] if row["text"] == "Now and then"]
    assert len(turns) == 4 and turns[-1]["asks"] == {"strike": [{}]}, "the rule on top has the dash by then"
    assert "looks" in rows, "a variable goes on from state to state"
    [mistake] = data["mistakes"]
    assert (mistake["rule"], mistake["line"], mistake["type"], mistake["error"]) == ("Look it up", 9, "KeyError", "KeyError: 'go'")
    assert data["never"] == ["Look it up", "Count"] and "does not react" in data["note"]
    assert main(["try", "--attempt", "1", "--from", "0", "--to", "0.3"]) == 0
    said = capsys.readouterr().out
    assert "0 to 0.3 s" in said and "Dash when" not in said.partition("Did not act")[0] and "mistake" not in said


def test_try_agrees_with_the_run_about_every(play, capsys):  # noqa: F811
    play.open(ends=130)
    play.save(IMPORT + '@rule("Strike", every=0.9)\ndef a(s): return do.strike()\n')
    play.say("run", wait=True)
    begun = [round(line["t"], 1) for line in play.log("rule", n=1)]
    main(["try", "--attempt", "1", "--json"])
    tried = [round(row["t"], 1) for row in json.loads(capsys.readouterr().out)["data"]["rows"]]
    assert len(begun) == len(tried) == 3 and all(abs(a - b) <= 0.21 for a, b in zip(begun, tried, strict=True))


def test_try_without_an_attempt_checks_the_names(folder, capsys):
    script = folder / "taketurn" / "script.py"
    script.parent.mkdir()
    script.write_text(IMPORT + "count = 0\n@rule('One')\ndef a(s):\n    global later\n    later = nearest(s, [x for x in s.foes])\n"
                      "    if s.x > 3: return do.jmp(count, later, len([]))\n    return nearst(s)\n")
    assert main(["try"]) == 1
    said = capsys.readouterr().out
    assert "line 8, \"One\", NameError: name 'nearst' is not defined." in said and "jmp" not in said
    assert "did not check them" in said, "no game was open here yet"
    Shelf(folder).keep_about({"actions": {"jump": {}}})
    assert main(["try"]) == 1
    said = capsys.readouterr().out
    assert 'line 7, "One", wrong action: This game has no action "jmp". It has: jump.' in said
    assert "from the last time it was opened" in said and "taketurn-host open" in said, "the game may have a new one by now"
    script.write_text(IMPORT + f'@rule("{"x" * 46}")\ndef a(s): pass\n')
    assert main(["try"]) == 1 and "ValueError: This sentence has 46 characters" in capsys.readouterr().out
    script.write_text(IMPORT + '@rule("One")\ndef a(s): return do.jump()\n')
    assert main(["try"]) == 0
    said = capsys.readouterr().out
    assert "loads. 1 rule, and every" in said and "last time it was opened" not in said


def test_try_says_what_is_missing(play, capsys):  # noqa: F811
    play.open(ends=6)
    play.save(WALK)
    play.say("run")
    play.engine.shelf.states(1).unlink()
    for words, error in ((["--attempt", "1"], "Attempt 1 has no saved states"), (["--attempt", "7"], "There is no attempt 7."),
                         (["--from", "3"], "in which attempt?")):
        assert main(["try", *words]) == 1 and error in capsys.readouterr().err
    play.say("run")
    assert main(["try", "--attempt", "2", "--from", "50"]) == 1 and "has states from 0" in capsys.readouterr().err


def test_try_stops_a_rule_that_never_ends(play, capsys):  # noqa: F811
    play.open(ends=20)
    play.save(WALK)
    play.say("run")
    play.save(IMPORT + '@rule("Think")\ndef a(s):\n    while s.time > 0.1: pass\n')
    assert main(["try", "--attempt", "1"]) == 1
    assert "This rule took over 1 s" in capsys.readouterr().out


# How rules work


def test_the_help_and_the_page_say_the_same(capsys):
    assert main(["help", "rules"]) == 0
    said, page = capsys.readouterr().out, PAGE.read_text(encoding="utf-8")
    bare = re.sub(r"`", "", page)
    for line in said.splitlines():
        if line.startswith("- "):
            assert line in bare, "each line about rules stands on the page, word for word"
    assert helptext.SEEDS in bare and len(said.splitlines()) < 60
    given = {re.match(r"\w+", name)[0]: name for name in helptext.HELPERS}
    assert set(given) == set(taketurn_host.__all__) - {"rule", "do"}
    for name, shown in given.items():
        real = inspect.signature(getattr(taketurn_host, name)).replace(return_annotation=inspect.Signature.empty)
        real = real.replace(parameters=[one.replace(annotation=inspect.Parameter.empty) for one in real.parameters.values()])
        assert shown == f"{name}{real}" and getattr(taketurn_host, name).__doc__
        assert re.search(rf"^\| `{name}\(", page, re.M), f"{name} is on the page"


def test_the_places_where_an_agent_looks_name_the_help(play, capsys):  # noqa: F811
    play.open()
    about = play.say("describe")
    assert list(about)[-2:] == ["seeds", "rules"] and "help rules" in about["rules"] and about["seeds"] == helptext.SEEDS
    play.save(IMPORT + '@rule("One")\ndef a(s): return s.foe\n')
    assert "help rules" in play.host.run("run")["try"]
    with pytest.raises(SystemExit):
        main(["run", "--help"])
    said = " ".join(capsys.readouterr().out.split())
    assert "help rules" in said and helptext.SEEDS in said and "taketurn-host soak" in said
    for file in (Path(taketurn_host.__file__).parent).rglob("*.*"):
        if file.suffix in (".py", ".js"):
            assert "design/0" not in file.read_text(encoding="utf-8"), f"{file.name} names a page that nobody has"


def test_an_agent_has_all_of_it_through_the_connector(two):
    two.open(ends=20)
    two.save(WALK)
    (table_, _), (later, _), (tried, failed), (wrong, bad), (rules, _) = use(
        ("run", {"scripts": ["a.py", "b.py"], "seeds": "1-2"}), ("attempts", {"table": True, "last": 4}),
        ("try_script", {"text": DASH, "attempt": 1}), ("run", {"seeds": "x"}), ("help_rules", {}))
    assert "a.py, version 1: won 0 of 2." in table_ and "b.py, version 2: won 0 of 2." in later
    assert "Dash all the time: dash" in tried and not failed and bad and "no list of numbers" in wrong
    assert rules == helptext.rules()


NEAREST = IMPORT + '@rule("Go to the nearest pack")\ndef go(s):\n    near = min(s.packs, key=lambda one: one.x)\n    return do.move(1, 0)\n'


def packs(game, where):
    """The game has packs only where that says so, of its level and if it is over."""
    usual = game._state
    game._state = lambda: {**usual(), "packs": [{"x": 3, "z": 4}] if where(game.level, game.done) else [], "level": game.level}


def test_a_good_script_is_not_refused_after_a_fight_that_is_over(play):  # noqa: F811
    play.save(NEAREST)
    packs(play.open(ends=6, result="won"), lambda level, over: not over)
    assert [play.say("run", wait=True)["result"] for _ in range(2)] == ["won", "won"]
    assert play.say("write", text=NEAREST.replace("do.move(1, 0)", "do.move(0, 1)"))["rules"] == ["Go to the nearest pack"]
    play.save(NEAREST.replace("s.packs", "s.pakcs"))
    until(lambda: play.game.done or play.game.step)
    assert "does not work yet" in play.host.run("run")["error"], "a mistake is still one"


def test_a_script_is_tried_on_the_level_it_will_play(play):  # noqa: F811
    play.save(NEAREST)
    game = play.open(ends=6, result="won", levels=True)
    packs(game, lambda level, over: level > 1)
    assert play.say("run", level=2, wait=True)["level"] == 2
    play.say("reset", level=1)
    assert [one["level"] for one in play.say("run", levels=[2, 3], wait=True)["attempts"]] == [2, 3]


def test_a_mistake_never_resets_a_fight_that_somebody_plays(play):  # noqa: F811
    game = play.open(ends=6000)
    packs(game, lambda level, over: False)
    play.save(NEAREST)
    assert "does not work yet" in play.host.run("run")["error"], "a person plays"
    play.live(WALK)
    play.save(NEAREST)
    fight = play.fight
    assert "does not work yet" in play.host.run("run")["error"], "a script plays"
    assert play.fight is fight and [name for name, *_ in game.given].count("reset") == 1


def test_files_as_windows_powershell_saves_them(play):  # noqa: F811
    """Set-Content -Encoding utf8 puts a mark before the text."""
    config = play.folder / "taketurn.json"
    config.write_text(config.read_text(encoding="utf-8"), encoding="utf-8-sig")
    play.script.write_text(WALK, encoding="utf-8-sig")
    play.open(ends=6, result="won")
    assert play.say("run", wait=True)["result"] == "won"
    assert main(["try"]) == 0


def test_half_a_line_does_not_end_the_history(tmp_path):
    shelf = Shelf(tmp_path)
    shelf.did({"action": "dash"})
    with (shelf.root / "did.jsonl").open("a", encoding="utf-8") as file:
        file.write('{"at": 1, "act')
    shelf.did({"action": "move"})
    shelf.did({"action": "strike"})
    assert [one["action"] for one in shelf.history()] == ["dash", "strike"]


def test_a_stopped_run_keeps_the_hash_of_its_last_step(play, monkeypatch):  # noqa: F811
    """The game plays on after a stop. A step that comes between the tape and its hash must not count."""
    game = play.open(levels=False)
    play.live(WALK)
    usual, late = game._do, [3]

    def do(name, args):
        answer = usual(name, args)
        if name == "get_tape" and late[0]:
            late[0] -= 1
            game._advance(1)
        return {**answer, "hash": game._hash()} if name == "tape_result" else answer  # as recordTape says it, also in the middle

    monkeypatch.setattr(game, "_do", do)
    play.say("stop")
    n = play.engine.shelf.numbers()[-1]
    kept, tape = play.engine.shelf.read(n), play.engine.shelf.tape(n)
    assert late == [0] and tape["steps"] and kept["hash"]
    assert play.say("replay", n=n, fast=True)["hash"] == kept["hash"]
