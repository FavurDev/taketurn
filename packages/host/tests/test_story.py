"""What is kept of each run, and the three film views that show it: `list`, `loss` and `log`."""

import json
import time

from taketurn.window.models import CapturedImage

from taketurn_host import engine as engine_
from taketurn_host import story
from taketurn_host.live import caps, key_of, shown
from tests.test_engine import play  # noqa: F401
from tests.test_window import DODGE, Page
from tools.stage import until


def fight(play, **args):  # noqa: F811
    play.save(DODGE)
    record = play.say("run", acts="driver", **args)
    play.engine.picturing.join(5)
    return record


def test_a_run_keeps_all_a_film_needs(play):  # noqa: F811
    game = play.open(ends=40)
    game.world["boss"]["hitsIn"] = 0.3
    n = fight(play)["n"]
    kept = play.engine.shelf.attempts
    for kind in (".json", ".log.jsonl", ".tape.json", ".png"):
        assert (kept / f"{n}{kind}").stat().st_size > 0, kind
    assert (kept / f"{n}.png").read_bytes()[:4] == b"\x89PNG", "the last frame"
    assert (play.engine.shelf.versions / f"{play.engine.shelf.read(n)['versions'][0]}.py").read_text() == DODGE
    assert play.engine.shelf.numbers() == [n], "a picture is not another run"


def test_a_picture_never_shows_the_next_run(play, monkeypatch):  # noqa: F811
    play.open(ends=6)
    monkeypatch.setattr(engine_, "PAINT", 0.5)  # the next one begins after 0.1 s
    looks = []
    monkeypatch.setattr(type(play.host.link.windows), "capture_client_area", lambda *_, **__: looks.append(play.fight) or CapturedImage(
        1, 1, 4, "BGRA32", bytes([len(looks), 1, 1, 255]), "fake", round(time.time() * 1000), 1.0))
    play.save(DODGE)
    play.say("run", keep=True, times=2)
    play.engine.picturing.join(5)
    assert looks == [None] * 3, "one look at the first end, at once, and two at the last one. Never while a run plays"
    assert sorted(file.name for file in play.engine.shelf.attempts.glob("*.png")) == ["1.png", "2.png"]


def test_the_next_command_does_not_cost_the_last_frame(play):  # noqa: F811
    play.open(ends=6)
    play.save(DODGE)
    for command in ("stop", "reset", "run", "replay"):
        play.say("run")
        n = play.engine.shelf.numbers()[-1]
        play.say(command)
        play.engine.picturing.join(5)
        assert (play.engine.shelf.attempts / f"{n}.png").is_file(), command


def test_the_views_show_the_saved_run(play):  # noqa: F811
    game = play.open(ends=40)
    game.world["boss"]["hitsIn"] = 0.3
    page = Page(play.host)
    record = fight(play)
    n = record["n"]
    live = [{key: one[key] for key in ("t", "control", "action", "rule", "value")} for one in page.of("pressed")]
    assert live, "nothing was pressed"

    # list: the run that plays is lit, and then its end is in it
    assert page.of("list")[0]["playing"] == n
    until(lambda: page.of("list", playing=None))
    assert page.of("list", playing=None)[-1]["runs"] == [
        {"n": n, "result": "died", "seconds": record["seconds"], "killedBy": "ring", "level": 1, "seed": 1, "best": True}]

    # loss: its own files say the same
    loss = page.of("loss")[-1]
    last = play.log("rule", n)[-1]
    assert (loss["n"], loss["killedBy"], loss["rule"], loss["value"]) == (n, "ring", last["rule"], last["value"])
    assert loss["step"] == play.engine.shelf.tape(n)["steps"] == 40

    # log: one row for each press, as the file has it, live and in a replay
    log = play.log(n=n)
    told = {}
    for row in live:
        told |= {line["rule"]: line["value"] for line in log if line["kind"] == "rule" and line["t"] <= row["t"]}
        assert row["value"] == told[row["rule"]]
    presses = sorted((one["down"], one["control"], one["rule"]) for one in log if one["kind"] == "input")
    assert sorted((row["t"], row["control"], row["rule"]) for row in live) == presses
    assert sorted(story.pressed(log), key=str) == sorted(live, key=str)
    before = len(page.of("pressed"))
    play.say("replay", n=n)
    until(lambda: page.of("list", playing=None)[-1]["at"] > page.of("list", playing=n)[-1]["at"])
    assert [{key: one[key] for key in live[0]} for one in page.of("pressed")[before:]] == story.pressed(log)


def test_a_replay_shows_what_happened_in_the_last_steps(play, monkeypatch):  # noqa: F811
    """The game may end between two looks at it. Then the last look came before the last keys."""
    game = play.open(ends=40)
    game.world["boss"]["hitsIn"] = 0.3
    page = Page(play.host)
    n = fight(play)["n"]
    before, follow = len(page.of("pressed")), engine_.Relive.follow
    monkeypatch.setattr(engine_.Relive, "follow", lambda self, state: follow(self, state) if state["time"] < 0.3 else None)
    play.say("replay", n=n)
    pressed = story.pressed(play.log(n=n))
    assert pressed[-1]["t"] > 0.35
    until(lambda: len(page.of("pressed")) >= before + len(pressed))
    assert [one["t"] for one in page.of("pressed")[before:]] == [one["t"] for one in pressed]


def test_a_log_cut_short_still_shows(tmp_path):
    shelf = engine_.Shelf(tmp_path)
    shelf.open()
    line = json.dumps({"t": 0, "kind": "start"})
    (shelf.attempts / "3.log.jsonl").write_text(line + '\n{"t": 1, "ki', encoding="utf-8")
    assert len(story.lines(shelf, 3)) == 1 and story.lines(shelf, 9) == [] and story.ending(shelf, 3) is None


def test_a_game_with_no_keys_lights_what_its_display_says(play):  # noqa: F811
    play.open(ends=40).world["boss"]["hitsIn"] = 0.3
    project = play.folder / "taketurn.json"
    config = json.loads(project.read_text()) | {"display": {"dash": {"control": "mouse.left"}, "corner": "left"}}
    config.pop("keys", None)
    project.write_text(json.dumps(config))
    play.save(DODGE)
    play.say("run")
    n = play.engine.shelf.numbers()[-1]
    rows = story.pressed(story.lines(play.engine.shelf, n))
    assert rows and {(row["control"], row["rule"]) for row in rows} == {("mouse.left", "Dash when it is near")}


def test_the_caps_are_the_keys_the_game_uses():
    island = {"display": {"rain_on": {"control": "mouse.left"}, "umbrella": {"control": "q"}, "yarn": {"control": "w"},
                          "set": {"control": "mouse.right", "hold": True}, "say": None, "corner": "left"}}
    assert caps(island) == {"move": False, "extra": [["q", "Q"], ["w", "W"]]}
    assert shown(island)["set"] == {"button": "mouse.right", "hold": True}
    assert caps({}) == {"move": True, "extra": []}
    assert caps({"keys": {"swing": {"button": "space"}, "back": {"button": "escape"}}}) == {"keys": [["space", "SPACE"], ["escape", "ESC"]]}
    snails = {"keys": {"move": {"axes": {"x": ["left", "right"]}}, "lunge": {"button": "space"}, "bluff": {"button": "down"}}}
    assert caps(snails) == {"keys": [["left", "LEFT"], ["right", "RIGHT"], ["space", "SPACE"], ["down", "DOWN"]]}, "and no mouse"
    both = snails | {"display": {"wave": {"control": "mouse.left"}, "lunge": None, "corner": "left"}}
    assert caps(both) == {"keys": [["mouse.left", "LMB"], ["left", "LEFT"], ["right", "RIGHT"], ["down", "DOWN"]]}


def test_a_control_of_the_log_has_the_name_of_the_games_own_key():
    game = {"keys": {"move": {"axes": {"x": ["left", "right"]}}, "attack": {"button": "a"}}, "display": {"wave": {"control": "w"}}}
    assert [key_of("move", "a", game), key_of("attack", "a", game), key_of("wave", "w", game)] == ["left", "a", "w"]
    assert key_of("move", "d", {}) == "d" and key_of("move", None, game) is None
