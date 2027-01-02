"""The commands, with a stub page."""

import json
import socket
import subprocess
import sys
import time
import tomllib
import urllib.request
from pathlib import Path
from threading import Thread, Timer

import pytest
from dataclasses import replace

from taketurn_host import commands, system
from taketurn_host.cli import main
from taketurn_host.commands import _noted, _values, directions
from taketurn_host.host import LATELY, answers, game_program
from taketurn_host.link import with_taketurn
from taketurn_host.project import ENDPOINTS, TYPES, HostError, add_endpoint
from tests.stub_page import ACTIONS
from tools.stage import until


@pytest.fixture
def page(host, open_page):
    made = open_page()
    until(lambda: host.link.game)
    return made


@pytest.fixture
def say(capsys):
    """Run a command. Answers its exit code and what it printed, on either stream."""

    def say(*words):
        code = main(list(words))
        out = capsys.readouterr()
        return code, out.out + out.err

    return say


def after_reset(page) -> list[str]:
    """What was called after the last reset."""
    return page.calls[len(page.calls) - page.calls[::-1].index("reset"):]


def test_check(page, say):
    code, words = say("check")
    assert code == 0
    first, *more, took = words.splitlines()
    assert first.startswith("player.x went from 0.00 to ") and first.endswith(". It works.")
    assert more == ["move: I tried 8 ways, and saw nothing change for x=0 z=1, x=0 z=-1. Something may have been in the way there.",
                    "dash did not run. The game said: Dash is not ready. Ready in 0.7 s.",
                    "I saw nothing change after strike. Some actions work only at the right moment."]
    assert took.startswith("That took ") and took.endswith(" s, and the game starts again now.")
    assert page.calls.index("reset") < page.calls.index("move")
    assert page.calls.count("reset") == 2 and set(after_reset(page)) <= {"get_state"}, "what it lost on the way is back"
    assert (page.calls.count("dash"), page.calls.count("strike"), page.speed) == (1, 1, 0)
    answer = json.loads(say("check", "--json")[1])
    assert answer["ok"] and answer["connectTries"] == 1 and answer["data"]["changed"] == "player.x"
    assert {"action": "strike", "args": {}, "saw": None} in answer["data"]["tried"]


def test_check_sees_a_player_who_slides_on_ice_turn_around(page, say, monkeypatch):
    """He never stands still between two ways, so his place changes by itself just before each one."""
    state, way = page._state, {"speed": 0.0, "at": time.monotonic()}

    def slides():
        now = time.monotonic()
        for _ in range(int((now - way["at"]) * 60)):
            way["speed"] += (page.speed - way["speed"]) * 0.16
            page.x += way["speed"] / 60
            way["at"] += 1 / 60
        page.still = True
        return state()

    monkeypatch.setattr(page, "_state", slides)
    tried = json.loads(say("check", "--json")[1])["data"]["tried"]
    turned = next(one for one in tried if one["args"] == {"x": -1, "z": 0})
    assert turned["saw"] == "player.x" and turned["to"] < turned["from"]
    assert not next(one for one in tried if one["args"] == {"x": 0, "z": 1})["saw"], "a slide alone is not an answer"


def test_do_reload_says_how_to_load_the_page_again(page, say):
    assert say("do", "reload") == (
        1, 'This game has no action "reload". To load its page again, open it again.\nTry: taketurn-host open\n')


def test_check_leaves_out_what_may_be_final(page, say, monkeypatch):
    more = {"quitGame": {"about": "Back to the desktop"}, "wake": {"about": "Delete the save and begin"}, "skill": {"args": {"key": {}}},
            "buy": {"about": "Buy a sword"}, "jump": {"about": "Leap over a gap"}}
    monkeypatch.setattr("tests.stub_page.ACTIONS", {"strike": {}, **more})
    code, words = say("check")
    assert code == 1 and words.startswith("I called strike, and nothing in the state changed.")
    monkeypatch.setattr("tests.stub_page.ACTIONS", {**ACTIONS, **more})
    code, words = say("check")
    assert code == 0 and not {"quitGame", "wake", "skill", "buy"} & set(page.calls)
    assert 'I left out quitGame: it says "quit", and that may be final.' in words
    assert 'I left out wake: it says "delete", and that may be final.' in words
    assert "I left out skill: it needs an argument, and gives no example." in words
    assert "jump" in page.calls


def test_check_starts_a_short_fight_again(page, say, monkeypatch):
    state = page._state
    monkeypatch.setattr(page, "_state", lambda: state() | {"over": len(after_reset(page) if "reset" in page.calls else []) > 60})
    code, words = say("check")
    assert code == 0 and "I left out" not in words
    assert page.calls.count("reset") > 2 and {"dash", "strike"} <= set(page.calls)


def ends(page, monkeypatch, when):
    """The first run ends at one call, so the look just before it still saw it going. when: is it this call?"""
    answer, state, run = page._answer, page._state, {"over": False, "ended": False}

    def answers(message):
        name, args = message.get("params", {}).get("name"), message.get("params", {}).get("arguments", {})
        if name == "reset":
            run["over"] = False
        elif name in page.actions and not run["ended"] and when(name, args):
            run["over"] = run["ended"] = True
        if name in page.actions and run["over"]:
            page.calls.append(name)
            words = "The run is over. Call reset"
            return {"result": {"content": [{"type": "text", "text": words}], "structuredContent": {"error": words}, "isError": True}}
        return answer(message)

    monkeypatch.setattr(page, "_answer", answers)
    monkeypatch.setattr(page, "_state", lambda: state() | {"over": run["over"]})
    return run


@pytest.mark.parametrize("nth", [2, 3, 4, 16, 17], ids=["first let go", "let go", "a way", "the last way", "the last let go"])
def test_check_when_the_run_ends_between_two_ways(page, say, monkeypatch, nth):
    """In a fast game the player is hit while check tries the directions. The ones before it were seen, and are the proof."""
    moves = []
    run = ends(page, monkeypatch, lambda name, args: name == "move" and (moves.append(args), len(moves) == nth)[1])
    monkeypatch.setattr("tests.stub_page.ACTIONS", {"move": ACTIONS["move"]})
    code, words = say("check", "--json")
    assert code == 0 and run["ended"], words
    tried = json.loads(words)["data"]["tried"]
    assert len(tried) == 8 and not any("refused" in one for one in tried), "a way that came too late gets a new run"
    assert all(one["saw"] == "player.x" for one in tried if one["args"]["x"])


def test_check_when_the_run_ends_before_the_first_action(page, say, monkeypatch):
    """A bird that falls when nobody flaps: it is down before check has looked at it for long enough."""
    ends(page, monkeypatch, lambda name, args: True)
    monkeypatch.setattr("tests.stub_page.ACTIONS", {"flap": {"about": "Up"}})
    was = page._state
    monkeypatch.setattr(page, "_state", lambda: was() | {"flaps": page.calls.count("flap")})
    code, words = say("check")
    assert (code, words.splitlines()[0]) == (0, "flaps went from 1.00 to 2.00. It works."), words


def test_check_stops_when_a_reset_does_not_bring_the_fight_back(page, say, monkeypatch):
    state = page._state
    monkeypatch.setattr(page, "_state", lambda: state() | {"over": page.calls.count("move") > 5})
    assert "I left out move, dash, strike: the game was over right after a reset." in say("check")[1]


def test_a_direction_is_two_numbers_around_0():
    number = {"type": "number"}
    assert len(directions({"args": {"x": number, "y": number}})) == 8
    assert directions({"args": {"x": number, "y": number}, "example": {"x": 320, "y": 200}}) == [], "a place on the screen"
    assert directions({"args": {"x": number | {"maximum": 640}, "y": number}}) == []
    assert directions({"args": {"x": {"type": "integer"}, "y": number}}) == directions({"args": {"x": number}}) == directions({}) == []


def test_check_warns_of_a_name_the_host_reads_in_its_own_way(page, say, monkeypatch):
    state = page._state
    monkeypatch.setattr(page, "_state", lambda: state() | {"held": 0, "control": "gamepad", "crash": None})
    code, words = say("check")
    assert code == 0
    assert words.splitlines()[1:3] == [
        'Your state has "held". TakeTurn uses that name for a world that is stopped. Give yours another name.',
        'Your state has "control". TakeTurn uses that name for who plays: script, person or tape. Give yours another name.']
    assert commands.clashes({"held": False, "crash": {"message": "no"}, "control": "tape"}, {"hold"}) == []


def test_check_says_when_nothing_changed(page, say):
    page.still = True
    code, words = say("check")
    assert (code, words) == (1, "I called move, and nothing in the state changed.\n"
                                "Try: taketurn-host do move x=1 z=0, and look at the game\n")
    assert set(after_reset(page)) <= {"get_state"}


def test_check_of_a_game_whose_first_action_must_wait(page, say, monkeypatch):
    """A card game: nothing moves, and what changes is a word."""
    state = page._state
    monkeypatch.setattr("tests.stub_page.ACTIONS", {"dash": {}, "strike": {}})
    monkeypatch.setattr(page, "_state", lambda: state() | {"turn": "theirs" if "strike" in page.calls else "yours"})
    code, words = say("check")
    assert (code, words.splitlines()[:2]) == (0, ['turn went from "yours" to "theirs". It works.',
                                                  "dash did not run. The game said: Dash is not ready. Ready in 0.7 s."])


def test_check_of_a_minimized_game(host, page, say, monkeypatch):
    page.still = True
    monkeypatch.setattr(host.link, "minimized", lambda: True)
    assert say("check")[1].startswith("Your game is minimized, so it stopped.\n")


def test_check_waits_for_a_page_that_reloads_to_reset(host, open_page, say):
    first = open_page(own_reset=False)
    until(lambda: host.link.game)
    Thread(target=lambda: (until(lambda: "reset" in first.calls), open_page())).start()  # after the reset, however busy the PC is
    code, words = say("check")
    assert (code, first.calls.count("reset")) == (0, 1), words


def test_a_page_that_does_not_come_back(host, open_page, say):
    open_page(own_reset=False)
    until(lambda: host.link.game)
    assert say("check") == (1, "The game did not come back after a reset.\nTry: taketurn-host open\n")


def test_state(page, say):
    code, words = say("state")
    assert code == 0 and json.loads(words)["player"]["health"] == 80
    assert say("state", "player.health") == (0, "80\n")
    assert say("state", "packs.0.x") == (0, "3\n")
    assert say("state", "player.hp") == (
        1, 'player has no "hp". It has: x, z, health.\nTry: taketurn-host state\n')
    assert json.loads(say("state", "player.health", "--json")[1]) == {"ok": True, "data": 80, "connectTries": 1}


def test_describe(page, say):
    code, words = say("describe")
    assert code == 0 and list(json.loads(words)["actions"]) == ["move", "dash", "strike"]
    assert {"player.x", "player.z"} <= set(json.loads(words)["noNote"])  # an agent learns their names too


def test_a_note_covers_what_is_in_it():
    noted = {"player.health": "0 to 100", "rings.0.passesIn": "Seconds", "boss": "The giant"}
    state = {"player": {"x": 1, "health": 80}, "rings": [], "boss": {"x": 0, "aim": {"x": 1}}, "over": False}
    assert [one for one in _values(state) if not _noted(one, noted)] == ["player.x", "over"]


def test_do(page, say):
    assert say("do", "move", "x=1", "z=0") == (0, "ok\n")
    assert page.speed == 1
    assert say("do", "jmp") == (
        1, 'This game has no action "jmp". It has: move, dash, strike.\nTry: taketurn-host do move x=1 z=0\n')
    assert say("do", "dsh")[1].endswith("Try: taketurn-host do dash\n")
    assert say("do", "move", "x=1") == (
        1, "move did not run: missing 'z'.\nTry: taketurn-host do move x=1 z=0\n")
    assert say("do", "move", "x=1", "y=0") == (
        1, 'move has no "y". It takes: x, z.\nTry: taketurn-host do move x=1 z=0\n')
    assert say("do", "dash") == (
        1, "Dash is not ready. Ready in 0.7 s.\nTry: taketurn-host state, to see if dash can work now. describe says when it does\n")
    wrong = json.loads(say("do", "move", "x=1", "--json")[1])
    assert (wrong["ok"], wrong["code"], wrong["connectTries"]) == (False, "TT-138", 1)


def test_a_game_that_is_still_loading_is_waited_for(host, open_page, say):
    page = open_page(busy=1.5)  # longer than one call may take
    assert until(lambda: host.link.game).page.id == page.id
    assert say("state")[0] == 0


def test_a_game_whose_describe_fails(host, open_page, say):
    open_page(broken="describe")
    until(lambda: host.link.failure())
    assert say("state")[1].startswith("about is not defined.\n")


def test_no_game(host, say):
    assert say("state") == (1, "No game plugged in.\nTry: taketurn-host open\n")


def test_a_game_that_went_away(page, say):
    page.close()
    code, words = say("state")
    assert (code, words) == (1, "The game stopped answering.\nTry: taketurn-host open\n")


@pytest.mark.flaky(reruns=3)
def test_open_with_nothing_there(host, say):
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        url = f"http://localhost:{free.getsockname()[1]}"
    assert say("open", url) == (1, f"Nothing is running at {url}.\nTry: npm run dev\n")
    began = time.monotonic()
    code, words = say("open")
    assert code == 1 and words.splitlines()[:2] == [
        "I know no address for this game, so I wait for one that joins by itself. "
        "If your game runs already, that takes a few seconds. If not, start it now.",
        "I do not know the game's address, and no game joined by itself in 1 s."]
    assert time.monotonic() - began < 15
    assert say("open", "file:///c:/x")[0] == 1


@pytest.fixture
def no_window(monkeypatch):
    """open runs a program that ends at once in place of Chrome."""
    monkeypatch.setattr(system, "find_chrome", lambda: sys.executable)


@pytest.fixture
def site():
    """The address of something that listens."""
    with socket.create_server(("127.0.0.1", 0)) as listening:
        yield f"http://127.0.0.1:{listening.getsockname()[1]}/"


def test_open(host, open_page, say, no_window, site):
    Timer(0.4, open_page).start()
    assert say("open", site) == (0, "Connected to Stub. I can see: player, packs.\nIt is muted. To hear it: taketurn-host open --sound\n")


def test_only_open_switches_to_another_project(host, open_page, say, no_window, site, tmp_path, monkeypatch):
    open_page()
    until(lambda: host.link.game)
    other = (tmp_path / "other").resolve()
    other.mkdir()
    (other / "taketurn.json").write_text("{}")
    monkeypatch.chdir(other)
    assert say("state") == (1, f"The game that is open belongs to {host.folder}.\nTry: taketurn-host open\n")
    host.host.used -= LATELY  # a while ago. One that is in use stays open: test_two_projects.py
    assert say("open", site)[1].startswith(f"Switched from {host.folder}.\nConnected to Stub.")
    assert say("state")[0] == 0


def test_open_says_which_try(host, open_page, say, no_window, site, monkeypatch):
    monkeypatch.setattr(host.link, "waits", replace(host.link.waits, ask=20, register=5))  # three tries on a slow Mac take more than a second
    Timer(0.4, open_page, kwargs={"drop": 2}).start()
    assert say("open", site) == (0, "Connected on try 3 of 3.\nConnected to Stub. I can see: player, packs.\nIt is muted. To hear it: taketurn-host open --sound\n")


def test_open_of_a_page_that_never_registers(host, open_page, say, no_window, site):
    Timer(0.4, open_page, kwargs={"mute": True}).start()
    assert say("open", site) == (1, "The game opened but did not connect after 3 tries.\nTry: reload the game\n")


def test_open_of_a_game_that_loads_slowly(folder, open_page, say, no_window, site):
    (folder / "taketurn.json").write_text('{"name": "Stub", "wait": 15}')
    Timer(5, open_page).start()  # the usual wait is 4 s here
    assert say("open", site) == (0, "Connected to Stub. I can see: player, packs.\nIt is muted. To hear it: taketurn-host open --sound\n")


def test_open_of_a_page_that_never_asks(host, folder, say, no_window, site, monkeypatch):
    assert say("open", site) == (
        1, "The game opened but did not connect. It may still be loading, or it may not have taketurn-endpoint.js yet.\n"
           f'Try: taketurn-host add-endpoint {folder}, or for a game that loads slowly, "wait": 60 in taketurn.json\n')
    monkeypatch.setattr("taketurn_host.host.answers", lambda url: True)
    assert say("open", "https://example.com")[1].startswith(
        "Chrome is asking if the game may reach this computer. Choose Allow in the game's window.\n")


def test_open_of_a_page_that_never_asks_though_it_has_the_endpoint(host, folder, say, no_window, site):
    for where in ("node_modules/a", "src/dev"):
        (folder / where).mkdir(parents=True)
        (folder / where / "taketurn-endpoint.js").write_text("")
    code, said = say("open", site)
    assert code == 1 and said.startswith("The game opened but did not connect, and it has src/dev/taketurn-endpoint.js. "
                                         "The page may show an error, or still be loading.\nTry: if it loads slowly, put \"wait\": 60 in taketurn.json")


def test_open_of_a_page_that_has_an_error_says_which(host, folder, say, no_window, site, monkeypatch):
    monkeypatch.setattr("taketurn_host.host.page_error", lambda url: "Cannot access 'world' before initialization (main.js:12)")
    code, said = say("open", site)
    assert code == 1 and "The page has an error: Cannot access 'world' before initialization (main.js:12)" in said
    assert "Try: fix that error, then taketurn-host open" in said


def test_open_of_an_origin_that_is_not_allowed(host, open_page, say, no_window, site):
    Timer(0.4, open_page, kwargs={"origin": "https://example.com"}).start()
    assert say("open", site) == (
        1, "https://example.com wants to connect.\nTry: taketurn-host allow https://example.com\n")


def test_open_runs_the_projects_own_start_command_and_stops_it(host, folder, open_page, say, no_window, monkeypatch):
    monkeypatch.setattr(host.link, "waits", replace(host.link.waits, ask=20))  # the page comes after a real program, on a PC that may be busy
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    (folder / "serve.py").write_text("import sys\nfrom http.server import SimpleHTTPRequestHandler\nfrom taketurn_host.system import LocalServer\n"
                                     "LocalServer(('127.0.0.1', int(sys.argv[1])), SimpleHTTPRequestHandler).serve_forever()\n")
    start = f'"{sys.executable}" serve.py {port}'
    (folder / "taketurn.json").write_text(json.dumps({"url": url, "start": start}))


    def play():
        until(lambda: answers(url), 20)
        time.sleep(0.4)
        open_page()

    Thread(target=play).start()
    assert say("open")[0] == 0
    assert answers(url)
    host.stop()
    assert not answers(url)


def test_open_of_a_games_own_program(host, folder, open_page, say, windows, program_file, monkeypatch):
    started = []
    monkeypatch.setattr(system, "start", lambda command, log, cwd=None: started.append((command, cwd)) or subprocess.Popen([sys.executable, "-c", ""]))
    monkeypatch.setattr(system, "find_chrome", lambda: None)  # it needs none
    assert say("open", "build/Stub.exe") == (
        1, f"There is no program at {folder / 'build' / 'Stub.exe'}.\nTry: build the game, then run this again\n")
    (folder / "build").mkdir()
    program_file(folder / "build" / "Stub.exe")
    windows["2"] = "Stub"  # the browser build is open too, and has the same title
    monkeypatch.setattr("taketurn_host.link.program_name", lambda pid: {4001: "stub.exe"}.get(pid, "chrome.exe"))
    Timer(0.4, open_page).start()
    assert say("open", "build/Stub.exe") == (0, "Connected to Stub. I can see: player, packs.\n")
    assert started == [([str(folder / "build" / "Stub.exe"), "?taketurn=1"], folder)], "in the game's folder"
    assert host.link.game.page.handle == "1"


def test_a_program_and_its_words_in_taketurn_json(host, folder, say, open_page, program_file, monkeypatch):
    started = []
    monkeypatch.setattr(system, "start", lambda command, log, cwd=None: started.append((command, log.name)) or subprocess.Popen([sys.executable, "-c", ""]))
    monkeypatch.setattr("taketurn_host.link.program_name", lambda pid: "godot.exe")
    program_file(folder / "godot.exe")
    (folder / "taketurn.json").write_text('{"name": "Stub", "url": "godot.exe", "args": ["--path", "."]}')
    Timer(0.4, open_page).start()
    assert say("open") == (0, "Connected to Stub. I can see: player, packs.\n")
    assert started == [([str(folder / "godot.exe"), "--path", ".", "?taketurn=1"], "game.log")]


@pytest.mark.parametrize("wrong", ['"args": "--path ."', '"args": [1]', '"rate": 0', '"rate": "60"', '"rate": true', '"wait": 0', '"wait": 600'])
def test_a_mistake_in_taketurn_json_is_named(page, folder, say, wrong):
    (folder / "taketurn.json").write_text('{"name": "Stub", %s}' % wrong)
    code, words = say("acts", "driver")
    assert code == 1 and words.startswith("taketurn.json has a mistake: ")


def test_a_program_on_mac_and_linux_has_no_exe(folder, monkeypatch):
    monkeypatch.setattr(system, "WINDOWS", False)
    (folder / "game").touch()
    monkeypatch.setattr("os.access", lambda file, way: True)
    assert game_program(folder, "game") == folder / "game"
    assert game_program(folder, "http://localhost:5173") is game_program(folder, None) is None
    monkeypatch.setattr("os.access", lambda file, way: False)
    with pytest.raises(HostError, match="may not run as a program"):
        game_program(folder, "game")
    monkeypatch.setattr(system, "WINDOWS", True)
    assert game_program(folder, "game") is None


def test_one_name_for_a_program_on_every_system(folder, monkeypatch):
    monkeypatch.setattr("os.access", lambda file, way: True)
    for made, given, windows in (("game.exe", "game", True), ("tool", "tool.exe", False)):
        monkeypatch.setattr(system, "WINDOWS", windows)
        (folder / made).touch()
        assert game_program(folder, given) == folder / made


def test_open_of_a_game_that_is_connected_already(host, page, say):
    """Somebody started it by hand, and nothing says how."""
    assert say("open") == (0, "Connected to Stub. I can see: player, packs.\n")
    code, words = say("soak", "--seeds", "1")
    assert code == 1 and "script.py" in words


def test_open_without_chrome(host, say, monkeypatch):
    monkeypatch.setattr(system, "find_chrome", lambda: None)
    assert say("open", "http://localhost:1") == (
        1, "I need Google Chrome and could not find it.\nTry: install it from google.com/chrome\n")


def test_a_mistake_in_taketurn_json(host, folder, say, monkeypatch):
    (folder / "taketurn.json").write_text("{")
    monkeypatch.setattr(system, "find_chrome", lambda: "chrome")
    code, words = say("open")
    assert code == 1 and words.startswith("taketurn.json has a mistake: ")


def test_the_api_needs_its_token(host):
    request = urllib.request.Request(f"http://127.0.0.1:{host.host.port}/api/version", b"{}")
    with pytest.raises(urllib.request.HTTPError) as error:
        urllib.request.urlopen(request)
    assert error.value.code == 401


def test_the_address_keeps_its_switches():
    assert with_taketurn("http://localhost:5173") == "http://localhost:5173?taketurn=1"
    assert with_taketurn("http://a/b?gap=widest&taketurn=0#c") == "http://a/b?gap=widest&taketurn=1#c"


def test_what_can_be_seen():
    assert commands.sees({"player": {}, "packs": [], "won": False, "input": {}, "view": {}}) == ["player", "packs"]


def test_which_action_check_tries():
    assert commands._one_move({"jump": {}, "move": {"example": {"x": 0.5}}}) == ("move", {"x": 0.5})
    assert commands._one_move({"go": {"args": {"to": {"type": "string"}}}, "jump": {}}) == ("jump", {})
    assert commands._one_move({"go": {"args": {"to": {"type": "string"}}, "example": {"to": "a"}}})[0] == "go"


@pytest.mark.parametrize("mark, kind, files", [
    ("project.godot", "godot", ["taketurn/taketurn_endpoint.gd"]),
    ("ProjectSettings/ProjectVersion.txt", "unity", ["Assets/TakeTurn/TakeTurnEndpoint.cs", "Assets/TakeTurn/TakeTurnUnity.cs"]),
    ("Rink.uproject", "unreal", [f"Source/Rink/{name}" for name in ("taketurn.hpp", "TakeTurnSubsystem.h", "TakeTurnSubsystem.cpp")]),
    ("Cargo.toml", "rust", ["taketurn.rs"]), ("Rink.csproj", "csharp", ["TakeTurnEndpoint.cs"]),
    ("build.gradle.kts", "java", ["TakeTurnEndpoint.java"]), ("go.mod", "go", ["taketurn/taketurn.go"]), ("main.lua", "lua", ["taketurn.lua"]), ("Hop.yyp", "gamemaker", ["taketurn.gml"]),
    ("CMakeLists.txt", "cpp", ["taketurn.hpp"]), ("game.py", "python", ["taketurn_endpoint.py"]),
    ("game.rmmzproject", "rpgmaker", ["js/plugins/TakeTurn.js"]),
    ("index.html", "web", ["taketurn-endpoint.js"]), ("readme.txt", "web", ["taketurn-endpoint.js"])])
def test_each_engine_gets_its_own_file(tmp_path, mark, kind, files):
    game = tmp_path / "rink"
    (game / mark).parent.mkdir(parents=True)
    (game / mark).touch()
    assert add_endpoint(game) == {"for": kind, "added": files}
    assert add_endpoint(game)["added"] == files, "a newer copy goes over ours"
    for file in files:
        assert "TakeTurn endpoint" in (game / file).read_text(encoding="utf-8").splitlines()[0]
    (game / files[-1]).write_text("mine")
    with pytest.raises(HostError, match="is there already, and it is not ours"):
        add_endpoint(game)


def test_the_engine_can_be_named(tmp_path, say):
    (tmp_path / "index.html").touch()
    (tmp_path / "src").mkdir()
    assert say("add-endpoint", str(tmp_path), "--for", "rust") == (
        0, "Added src/taketurn.rs. The first lines say how to use it.\n")
    assert say("add-endpoint", str(tmp_path), "--for", "helpers") == (
        0, "Added src/taketurn-helpers.js. The first lines say how to use it.\n")


def test_a_typescript_game_gets_the_types(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "tsconfig.json").touch()
    types = "src/taketurn-endpoint.d.ts"
    assert add_endpoint(tmp_path) == {"for": "web", "added": ["src/taketurn-endpoint.js", types]}
    for kind in ("helpers", "field"):  # their types use the first ones
        assert add_endpoint(tmp_path, kind)["added"] == [f"src/taketurn-{kind}.js", f"src/taketurn-{kind}.d.ts", types]
        assert "TakeTurn endpoint" in (tmp_path / f"src/taketurn-{kind}.d.ts").read_text(encoding="utf-8").splitlines()[0]
    assert add_endpoint(tmp_path, "rust")["added"] == ["src/taketurn.rs"]
    (tmp_path / "src" / "taketurn-endpoint.js").unlink()
    (tmp_path / types).write_text("mine")
    with pytest.raises(HostError, match="is there already, and it is not ours"):
        add_endpoint(tmp_path)
    assert not (tmp_path / "src" / "taketurn-endpoint.js").exists(), "it copies all of them or none"


def test_every_endpoint_file_is_in_the_package():
    here = Path(__file__).parents[1]
    packed = tomllib.loads((here / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["hatch"]["build"]["hooks"]["custom"]["endpoints"]
    for files in [files for files, _ in ENDPOINTS.values()] + list(TYPES.values()):
        for file in files:
            assert file in packed and (here / "../endpoint" / file).is_file()
