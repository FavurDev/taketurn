"""A good run saved as a test, on the stub game. The same with Colossus in real Chrome is in test_chrome_saved.py."""

import json
import time

import pytest

from taketurn_host.cli import main, words
from taketurn_host.saved import _play, differs
from tests.test_engine import WALK, play  # noqa: F401


@pytest.fixture
def won(play):  # noqa: F811
    """A game with one won run of 2.5 s, saved as the test `dodge`."""
    play.stub = play.open(ends=150)
    play.stub.result = "won"
    play.save(WALK)
    play.record = play.say("run", seed=7)
    play.saved = play.say("test", words=["save", "dodge"])
    return play


def test_it_passes_then_fails_at_the_step_that_changed_then_passes(won):
    ending = won.record["hash"]
    assert words("test", {"data": won.saved}) == (
        f"Saved attempt 1 as taketurn/tests/test_dodge.py. It ends at {ending}.")
    made = (won.folder / "taketurn/tests/test_dodge.py").read_text(encoding="utf-8")
    assert "tt.regression.generate" in made and f"== '{ending}'" in made, "the library wrote the file"
    assert words("test", {"data": won.say("test")}) == f"PASSED test_dodge, {ending}"

    won.stub.slow_from, won.stub.build = 70, "2"  # someone changes the game
    answer = won.say("test", words=["dodge"])
    one = answer["tests"][0]
    assert not answer["passed"] and one["result"] == "failed" and one["failures"][0].startswith("test_dodge: Assert")
    assert one["step"] == 70 and one["state"]["at"] == 120
    began = won.engine.shelf.tape(1)["inputs"][0][0]  # the step on which he began to walk, from 0.7. A busy PC needs a few for that
    assert began < 60, "before the change"
    walked = pytest.approx(0.7 + (120 - began) * 0.1)
    assert one["state"]["differs"] == [{"path": "player.x", "saved": walked, "now": pytest.approx(walked.expected - 50 * 0.05)}]
    said = words("test", {"data": answer}).splitlines()
    assert said[0] == "FAILED test_dodge, step 70"
    assert said[1] == f"  1.17 s in. Saved ending {ending}. This run {one['hash']['now']}."
    assert said[-1] == "  The game changed since: it is build 2, and it was 1."
    one["lastInput"] = [47, "keyDown", ["Space"]]
    assert "  Last input before it: step 47, keyDown Space." in words("test", {"data": answer}).splitlines()
    kept = json.loads((won.folder / ".taketurn/tests/dodge/failure.json").read_text())
    assert kept["step"] == 70 and kept["lastInput"][1] == "move"

    won.stub.slow_from, won.stub.build = None, "1"  # and puts it right
    assert won.say("test")["passed"]


def test_a_game_with_20_steps_a_second_gets_its_own_seconds(play):  # noqa: F811
    stub = play.stub = play.open(ends=40, rate=20)
    stub.result = "won"
    play.save(WALK)
    first = play.say("run")
    assert first["seconds"] == 2
    play.say("test", words=["save", "dodge"])
    kept = json.loads((play.folder / "taketurn/tests/dodge.tape.json").read_text(encoding="utf-8"))
    assert [step for step, _ in kept["states"]][:2] == [20, 40], "one state a second"

    stub.slow_from = 21
    why = play.say("test")["tests"][0]
    assert (why["step"], why["t"], why["state"]["at"]) == (21, 1.05, 40) and why["state"]["differs"]
    stub.slow_from = None

    joined = play.say("run", **{"from": first["n"]}, at=1.5)
    assert joined["from"] == {"attempt": first["n"], "at": 1.5} and joined["seconds"] == 2
    assert next(args["until"] for name, args, _ in reversed(stub.given) if name == "play_tape") == 30
    assert play.host.run("run", **{"from": first["n"]}, at=3)["error"] == f"Attempt {first['n']} lasted 2.0 s."


def test_a_change_that_is_over_by_the_next_second_is_still_named(won):
    file = won.folder / "taketurn/tests/dodge.tape.json"
    won.stub.slow_from = 70
    now = _play(won.engine, json.loads(file.read_text(encoding="utf-8")), marks=True)["states"]
    kept = json.loads(file.read_text(encoding="utf-8"))
    kept["states"] = [now[1], *kept["states"][2:]]  # at step 120 both are the same
    assert now[1][0] == 120
    file.write_text(json.dumps(kept), encoding="utf-8")
    state = won.say("test")["tests"][0]["state"]
    assert state["at"] == 150 and state["differs"][0]["path"] == "player.x"


def test_a_long_run_keeps_a_state_every_few_seconds(play):  # noqa: F811
    play.stub = play.open()
    play.save(WALK)
    play.say("run", live=True)
    time.sleep(0.5)
    play.say("stop")
    tape = {"seed": 1, "level": 1, "steps": 300 * 60, "inputs": []}
    asked = _play(play.engine, tape, marks=True)["states"]
    assert [step for step, _ in asked][:3] == [300, 600, 900] and len(asked) <= 62


def test_the_command_ends_with_1_when_a_test_fails(won, capsys):
    assert main(["test"]) == 0
    won.stub.slow_from = 70
    assert main(["test", "dodge"]) == 1
    assert "FAILED test_dodge, step 70" in capsys.readouterr().out


def test_every_saved_test_runs(won):
    won.say("test", words=["save", "again"], attempt=1)
    assert [one["name"] for one in won.say("test")["tests"]] == ["again", "dodge"]


def test_a_loss_is_saved_with_a_warning(play):  # noqa: F811
    play.open(ends=30)
    play.save(WALK)
    play.say("run")
    said = words("test", {"data": play.say("test", words=["save", "lost"])})
    assert said.startswith("Attempt 1 ended in a loss. A test should record a good run. Saved anyway.\nSaved")


@pytest.mark.parametrize("args, error, attempt", [
    ({}, "There is no saved test yet.", "taketurn-host test save <name>"),
    ({"words": ["save"]}, "A saved test needs one name.", "taketurn-host test save <name>"),
    ({"words": ["save", "../out"]}, '"../out" cannot be the name of a test.', "taketurn-host test save dodge"),
    ({"words": ["save", "dodge"]}, "There is no recording yet.", "taketurn-host attempts"),
    ({"words": ["save", "dodge"], "attempt": 4}, "There is no recording of attempt 4.", "taketurn-host attempts"),
])
def test_what_it_says_when_it_cannot(play, args, error, attempt):  # noqa: F811
    play.open()
    answer = play.host.run("test", **args)
    assert not answer["ok"] and answer["error"].startswith(error) and answer["try"] == attempt


def test_a_test_is_saved_with_the_game_open(play):  # noqa: F811
    answer = play.host.run("test", words=["save", "dodge"])
    assert (answer["error"], answer["try"]) == (
        "No game plugged in, and I play the run once more in the game to save it as a test.", "taketurn-host open, and then the same again")


def test_a_name_that_is_not_there(won):
    answer = won.host.run("test", words=["jump"])
    assert answer["error"] == 'There is no test called "jump". There are: dodge.'


def test_a_game_with_no_tape_has_no_tests(play):  # noqa: F811
    play.open(tape=False)
    for name in ("dodge", "Not a name"):  # at once, and not after a better name
        assert play.host.run("test", words=["save", name])["error"].startswith("This game cannot repeat a run")


def test_what_differs_starts_with_how_it_ended():
    was = {"player": {"health": 100, "x": 1}, "over": False, "killedBy": None, "time": 4, "rings": []}
    now = {"player": {"health": 0, "x": 3}, "over": True, "killedBy": "foot", "time": 3, "rings": [{"x": 1}]}
    assert [one["path"] for one in differs(was, now)] == ["over", "killedBy", "player.health", "player.x", "rings.0.x"]
