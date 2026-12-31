"""What is saved of a run and of a live match: the package it had, and nothing compared across two sets of rules."""

import json

from taketurn_host.attempts import best_of
from taketurn_host.cli import main
from taketurn_host.matches import matches, told
from taketurn_host.table import table, told as table_told
from tests.stub_match import FILES, KIT, offer, zipped
from tests.test_connector import use
from tests.test_engine import WALK, play  # noqa: F401
from tests.test_match import match  # noqa: F401
from tools.stage import until


def a_match(page, line="We go wide."):
    """Four turns by hand, with a call that comes true, one that does not and a comment."""
    page.host.run("wait")
    page.host.run("predict", text="We pass Fern", path="owns.you", test="above", value=3)
    page.host.run("do", action="plant", args={"plot": 3})
    page.host.run("comment", line=line)
    page.grow(you=2)
    page.host.run("wait")
    page.host.run("predict", text="Moss stays home", path="owns.Moss", test="is", value=1)
    page.host.run("do", action="plant", args={"plot": "x", "extra": 1})
    page.grow(Moss=1)
    page.host.run("wait")
    page.grow()
    page.host.run("wait")
    page.grow()
    return page.host.run("wait")["data"]


def test_a_live_match_can_be_followed_turn_by_turn(match, capsys):  # noqa: F811
    page = match(kit=KIT | {"rules": 13})
    assert a_match(page)["why"] == "the match is over"
    page.host.run("comment", line="What a garden.")  # the last word comes after the end
    found = matches(page.host.folder)
    (one,), (rules,) = found["matches"], found["rules"]
    assert one["package"] == {"id": "plots", "version": "1.0", "sha256": page.opened["package"]["sha256"], "rules": "13"}
    assert (one["n"], one["result"], one["turns"], one["actions"], one["comments"], one["calls"]) == (1, "over", 4, 2, 2, {"right": 1, "of": 2})
    assert rules == {"rules": "13", "matches": [1], "won": 0, "of": 1, "callsRight": 1, "calls": 2}
    data = matches(page.host.folder, 1)
    kinds = [line["kind"] for line in data["story"]]
    assert kinds == ["turn", "call", "did", "said", "turn", "call", "call", "did", "turn", "call", "turn", "end", "said"]
    lines = (page.host.folder / data["log"]).read_text(encoding="utf-8").splitlines()
    second = next(line for line in data["story"] if line.get("turn") == 2)
    assert json.loads(lines[second["line"] - 1])["state"]["owns"]["you"] == 4, "what the agent saw then"
    text = told(data)
    for words in ('called: "We pass Fern"', "did: plant plot=3", 'called it: "We pass Fern". you: 2, then 4', 'missed: "Moss stays home"', "The game refused: plant has no",
                  'said: "What a garden."', "rules 13"):
        assert words in text
    assert main(["matches", "1"]) == 0 and "We go wide." in capsys.readouterr().out
    (listed, _), (_, failed) = use(("matches", {}), ("matches", {"match": 7}))
    assert "Under rules 13: won 0 of 1, 1 of 2 calls right." in listed and failed


def test_matches_under_other_rules_are_counted_apart(match):  # noqa: F811
    page = match(kit=KIT | {"rules": "12"})
    a_match(page)
    page.offers = offer(zipped(KIT | {"version": "2.0", "rules": "13"}, FILES))
    page.turn, page.phase = 1, "plan"
    folder = page.host.folder
    page.close()
    again = match(kit=KIT | {"version": "2.0", "rules": "13"})
    a_match(again)
    found = matches(folder)
    assert [(one["rules"], one["matches"]) for one in found["rules"]] == [("12", [1]), ("13", [2])]
    assert "counted apart" in told(found) and "do not compare" in told(matches(folder, 1)) and "do not compare" not in told(matches(folder, 2))


def test_a_match_that_is_left_says_so_and_a_new_one_begins(match):  # noqa: F811
    page = match()
    page.host.run("wait")
    page.host.run("open")
    page.host.run("wait")
    assert [one["result"] for one in matches(page.host.folder)["matches"]] == ["left", "playing"]
    page.phase = "over"
    page.host.run("wait")
    page.turn, page.phase = 1, "plan"
    page.host.run("wait")
    assert [one["result"] for one in matches(page.host.folder)["matches"]] == ["left", "over", "playing"]
    for one in matches(page.host.folder)["rules"]:
        assert one["rules"] is None and one["of"] == 1


def test_looking_at_a_live_game_is_no_match(match):  # noqa: F811
    page = match()
    page.host.run("state")
    page.host.run("describe")
    assert not (page.host.folder / ".taketurn" / "matches").exists()
    assert told(matches(page.host.folder)) == "No match was played live yet."


def ran(n, rules, seconds=10.0, result="won", **more):
    return {"n": n, "level": 1, "result": result, "seconds": seconds, "seed": n, "killedBy": None, "versions": [1], "scriptFile": "play.py",
            **({"package": {"id": "a", "version": "1", "sha256": "0", "rules": rules}} if rules else {}), **more}


def test_the_best_run_and_the_table_stay_with_one_set_of_rules():
    runs = [ran(1, None, 5), ran(2, "1", 6), ran(3, "2", 9), ran(4, "2", 8)]
    assert [one["n"] for one in best_of(runs)] == [4] and [one["n"] for one in best_of(runs[:1])] == [1]
    data = table(runs)
    assert [(one["rules"], one["won"]) for one in data["scripts"]] == [(None, 1), ("1", 1), ("2", 2)]
    assert "Under rules 2." in table_told(data) and "Under rules with no name." in table_told(data)
    same = table(runs[2:])
    assert "rules" not in same["scripts"][0] and "Under" not in table_told(same)


def test_a_run_by_a_script_names_its_package(play):  # noqa: F811
    play.open(ends=2, result="won")
    play.save(WALK)
    play.say("run")
    until(lambda: not play.fight)
    assert "package" not in play.engine.shelf.last(), "a plain game's record stays as it was"
    package = type("Package", (), {"names": lambda self: {"id": "a", "version": "1", "sha256": "0", "rules": "4"}, "parts": {"rules": "4"}})()
    play.host.link.game.package = package
    play.say("run")
    until(lambda: not play.fight)
    assert play.engine.shelf.last()["package"]["rules"] == "4"
