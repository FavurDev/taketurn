"""What a run says about why it was lost, and a moment in which the script saw nothing."""

from types import SimpleNamespace

from taketurn_host.cli import main
from taketurn_host.engine import _see_moves, frozen
from taketurn_host.script import load
from tests.test_engine import IMPORT, WALK, play  # noqa: F401
from tools.stage import until


def test_a_pause_of_the_pc_just_before_a_loss_is_said(play):  # noqa: F811
    game = play.open(ends=90)
    play.live(WALK)
    until(lambda: play.fight and play.fight.t > 0.3)
    game.slow_look = 0.35
    until(lambda: play.fight.blind)
    game.slow_look = 0
    until(lambda: play.engine.plan.done.is_set() or not play.fight)
    record = play.engine.shelf.list()[-1]
    assert record["result"] == "died" and record["blind"]["ms"] >= 300
    said = " ".join(record["notes"])
    assert "The script saw nothing" in said and "may not be the script's fault" in said


def test_a_value_that_stood_still_before_a_loss_is_named():
    moved = {}
    for tick in range(600):
        t = tick / 5
        _see_moves(moved, {"time": t, "heat": min(t, 73.0), "lives": 3, "player": {"x": min(t, 20), "fuel": 100 - t}}, t)
    assert frozen(moved, 119.8) == [("heat", 73.0, 119.8 - 73)], "fuel moved to the end, lives never did, and a place is said elsewhere"


def test_a_late_move_goes_on_between_two_looks():
    """The looks come at uneven times, so in some of them no asked move is due. He must not let go in those."""
    from taketurn_host.script import turn

    script = load(IMPORT + '@rule("Walk", late=0.3)\ndef walk(s):\n    if s.go: return do.move(1, 0)\n', "script.py")
    actions = {"move": {"args": {"x": {"type": "number"}, "z": {"type": "number"}}}}
    given = []
    for now, go in ((0, 1), (0.05, 1), (0.2, 1), (0.31, 1), (0.33, 1), (0.36, 1), (0.45, 1), (0.52, 0), (0.7, 0), (0.83, 0)):
        def run(one, go=go):
            return one.run(SimpleNamespace(go=go)) and [one.run(SimpleNamespace(go=go))] or [], {}
        used, _ = turn(script.rules, actions, now, now, lambda one: 0, run, None, lambda *_: None, lambda _, error: (_ for _ in ()).throw(error))
        given.append("move" in used)
    assert given == [False, False, False, True, True, True, True, True, True, False]


def test_a_shared_file_that_changed_counts_at_the_next_run(tmp_path):
    (tmp_path / "shared_by_two.py").write_text("WAY = 1\n")
    text = IMPORT + "import os, sys\nsys.path.insert(0, os.path.dirname(__file__))\nfrom shared_by_two import WAY\n@rule(f'Go {WAY}')\ndef go(s): return None\n"
    assert load(text, "a.py", tmp_path / "a.py").rules[0].text == "Go 1"
    (tmp_path / "shared_by_two.py").write_text("WAY = 22\n")
    assert load(text, "a.py", tmp_path / "a.py").rules[0].text == "Go 22"


def test_a_lost_run_says_where_to_look(play, capsys):  # noqa: F811
    play.save(WALK)
    play.open(ends=6, notes={"player.x": {"about": "How far", "show": True}})
    assert main(["run"]) == 0
    said = capsys.readouterr().out
    assert "What led to it: taketurn-host attempts 1 --timeline." in said and "Highest player.x: " in said


def test_level_0_is_a_level(play, capsys):  # noqa: F811
    play.save(WALK)
    play.open(ends=6, levels=True)
    assert main(["run", "--level", "2"]) == 0
    capsys.readouterr()
    assert main(["run", "--level", "0"]) == 0
    assert "as last time" not in capsys.readouterr().err


def test_a_value_the_open_game_does_not_have_yet(play):  # noqa: F811
    play.save(IMPORT + '@rule("Dust")\ndef dust(s):\n    if s.dust > 1: return do.dash()\n')
    play.open()
    answer = play.host.run("run")
    assert 'has no "dust"' in answer["error"] and "open the game again: taketurn-host open" in answer["try"]
