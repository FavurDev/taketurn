"""The host's own window: what it is told, and who may ask."""

import json
import re
import threading
import time
import urllib.error
import urllib.request

import pytest
from websockets.exceptions import InvalidStatus
from websockets.sync.client import connect

from taketurn_host.cli import DEMOS
from taketurn_host.host import BUTTONS, PAGES
from tests.test_engine import IMPORT, WALK, play  # noqa: F401
from tools.stage import until

DODGE = IMPORT + '''@rule("Dash when it is near")
def near(s):
    if s.boss.hitsIn < 0.5 and s.player.dashReady:
        return do.dash()


@rule("Otherwise walk")
def walk(s):
    return do.move(1, 0)
'''


class Page:
    """A page of ours that writes down all it is told."""

    def __init__(self, host, token=None, origin=None):
        port = host.host.port
        self.socket = connect(f"ws://127.0.0.1:{port}/live?token={token or host.host.view}",
                              origin=origin or f"http://127.0.0.1:{port}")
        self.told = []
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for text in self.socket:
            self.told.append(json.loads(text) | {"at": time.perf_counter()})

    def of(self, type_, /, **has):
        return [one for one in list(self.told) if one["type"] == type_ and has.items() <= one.items()]


def post(host, command, token, **args):
    asked = urllib.request.Request(f"http://127.0.0.1:{host.host.port}/api/{command}", method="POST",
                                   data=json.dumps({"project": ".", "args": args}).encode(),
                                   headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(asked, timeout=10) as answer:
            return answer.status, json.load(answer)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)


def test_who_may_look_and_press(play):  # noqa: F811
    play.open()
    host = play.host
    for token, origin in (("wrong", None), (host.host.view, "https://evil.example")):
        with pytest.raises(InvalidStatus):
            Page(host, token, origin)
    assert post(host, "acts", "wrong", acts="keys")[0] == 401
    assert post(host, "shutdown", host.host.view)[0] == 401, "the window's token presses its buttons and no more"
    assert "do" not in BUTTONS and "allow" not in BUTTONS
    status, answer = post(host, "acts", host.host.view, acts="keys")
    assert status == 200 and answer["ok"], answer
    for name in ("", "input", "window/window.js", "window/tokens.css", "window/wordmark.svg"):
        with urllib.request.urlopen(f"http://127.0.0.1:{host.host.port}/{name}") as answer:
            assert answer.status == 200 and host.host.token not in answer.read().decode()
    for name in ("window/nothing.js", "window/..%2Fhost.py", "window/host.py"):
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(f"http://127.0.0.1:{host.host.port}/{name}")


def test_the_page_hears_a_fight_as_it_happens(play):  # noqa: F811
    play.open(ends=90)
    page = Page(play.host)
    play.save(DODGE)
    record = play.say("run", seed=3)
    until(lambda: page.of("attempt", state="died"))
    script = page.of("script")[-1]
    assert [one["text"] for one in script["rules"]] == ["Dash when it is near", "Otherwise walk"]
    assert script["rules"][0]["line"] == "if s.boss.hitsIn < 0.5 and s.player.dashReady:"
    for kind in ("rule", "action", "lit"):
        told = [{k: v for k, v in one.items() if k not in ("type", "at")} for one in page.of("line", kind=kind)]
        assert told == play.log(kind, record["n"]), kind
    ticks = page.of("tick")
    assert ticks and ticks[-1]["readMs"] > 0 and ticks[-1]["values"]
    # Each press the log has was told, down and up, with the same cap
    assert {(one["control"], one["key"]) for one in page.of("input")} >= {("d", "right")}, "the caps have the game's keys"
    told = [(one["control"], one["down"]) for one in page.of("input")]
    lines = play.log("input", record["n"])
    assert sorted(told) == sorted((one["control"], down) for one in lines for down in (True, False))


def test_the_window_counts_down_to_the_hand_over(play):  # noqa: F811
    """The host sends these names. The window and its demo once waited for two others, so it said "attempt undefined"."""
    play.open(ends=90)
    play.save(WALK)
    first = play.say("run")
    page = Page(play.host)
    play.say("run", **{"from": first["n"]}, at=0.75)
    until(lambda: [one for one in page.of("attempt") if one.get("start")])
    start = next(one["start"] for one in page.of("attempt") if one.get("start"))
    assert start == {"attempt": first["n"], "at": 0.75}
    shown = (PAGES / "window.js").read_text(encoding="utf-8")
    assert set(re.findall(r"attempt\??\.start\.(\w+)", shown)) == set(start)
    for given in re.findall(r"start: \{(.*?)\}", (PAGES / "demo.js").read_text(encoding="utf-8")):
        assert set(re.findall(r"(\w+):", given)) == set(start)


def test_a_replay_lights_the_same_rules_and_keys(play):  # noqa: F811
    play.open(ends=90)
    play.save(DODGE)
    record = play.say("run", seed=3)
    page = Page(play.host)
    play.say("replay", n=record["n"])
    until(lambda: page.of("line", kind="lit", rules=[]))
    assert page.of("attempt", state="replay")[0]["n"] == record["n"]
    fires = [(one["rule"], one["value"]) for one in page.of("line", kind="rule")]
    assert fires == [(one["rule"], one["value"]) for one in play.log("rule", record["n"])]
    told = [(one["control"], one["down"]) for one in page.of("input") if not one.get("old")]
    assert sorted(told) == sorted((one["control"], down) for one in play.log("input", record["n"])
                                  for down in (True, False))


def test_a_replay_of_a_run_whose_rules_changed(play):  # noqa: F811
    """It once stopped at the change: the line of the log has a version, and so had the call."""
    play.open(ends=240)
    play.save(WALK)
    play.live(WALK)
    play.save(DODGE)
    until(lambda: play.host.host.engine.shelf.list())
    n = play.host.host.engine.shelf.list()[-1]["n"]
    changed = play.log("script", n)
    assert changed, "the script changed while this run was played"
    page = Page(play.host)
    play.say("replay", n=n)
    until(lambda: page.of("line", kind="script"))
    told = [one for one in page.of("script") if one.get("version") == changed[-1]["version"]]
    assert told and [one["text"] for one in told[-1]["rules"]] == ["Dash when it is near", "Otherwise walk"]


def test_a_save_says_what_is_new(play):  # noqa: F811
    play.open()
    page = Page(play.host)
    play.live(WALK)
    play.save(WALK.replace("do.move(1, 0)", "do.move(0, 1)"))
    until(lambda: len(page.of("script")) > 1 and page.of("script")[-1]["rules"][0].get("new"))
    told = page.of("script")[-1]
    assert told["changed"] == ["Walk"] and told["loadMs"] > 0
    assert told["rules"][0]["old"] == "do.move(1, 0)" and told["rules"][0]["line"] == "do.move(0, 1)"
    play.save("def half(")
    until(lambda: any(one.get("error") or one.get("writing") for one in page.of("status")))


def test_what_stands(play):  # noqa: F811
    """No game, plugged in, playing, held, unplugged: each found by asking, with no message from the game."""
    page = Page(play.host)
    until(lambda: page.of("status", plugged=False))
    game = play.open()
    until(lambda: page.of("status", plugged=True, playing=False))
    play.live(WALK)
    until(lambda: page.of("status", playing=True))
    play.say("pause")
    until(lambda: page.of("status", paused=True))
    play.say("resume")
    until(lambda: page.of("status")[-1]["paused"] is False)
    game.close()
    until(lambda: page.of("status")[-1]["plugged"] is False and page.of("status")[-1]["lost"])


def test_every_state_has_a_demo():
    text = (PAGES / "demo.js").read_text(encoding="utf-8")
    states = text.split("const STATES = {")[1].split("\n};")[0]
    found = re.findall(r'^  "?([a-z-]+)"?: ', states, re.M)
    assert sorted(found) == sorted(DEMOS)
