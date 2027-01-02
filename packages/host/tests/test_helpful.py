"""The host says what happened, and does what people typed: the lessons of the first forty games."""

import io
import json
import os
import socket
import subprocess
import sys
import time
from dataclasses import replace
from threading import Thread, Timer

import pytest

from taketurn_host import system
from taketurn_host.cli import did, elsewhere, parser, value
from taketurn_host.host import answers, last_lines
from taketurn_host.link import switches, with_taketurn
from taketurn_host.browsers import Surface
from taketurn_host.project import HostError
from tests.stub_page import ACTIONS
from tests.test_commands import no_window, page, say, site  # noqa: F401
from tools.stage import until


def free_port() -> int:
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        return free.getsockname()[1]


# Start commands


def starts(folder, code: str) -> str:
    """A project whose start command runs this Python. Answers its address."""
    url = f"http://127.0.0.1:{free_port()}"
    (folder / "begin.py").write_text(code.replace("PORT", url.rpartition(":")[2]), encoding="utf-8")
    (folder / "taketurn.json").write_text(json.dumps({"name": "Stub", "url": url, "start": f'"{sys.executable}" begin.py'}))
    return url


@pytest.mark.flaky(reruns=3)
def test_a_start_command_that_fails_shows_its_last_lines(host, folder, say, no_window):  # noqa: F811
    log = host.link.project.data / "start.log"
    log.write_text("from yesterday\n")
    url = starts(folder, 'print("\\x1b[31mline one\\x1b[0m"); print("vite: not found"); raise SystemExit(3)')
    host.link.waits = replace(host.link.waits, start=15)
    began = time.monotonic()
    code, words = say("open")
    assert code == 1 and time.monotonic() - began < 13.5, "it does not wait the 15 s that a start command may take here"
    first, *lines, last = words.splitlines()
    assert first.startswith(f"Nothing is running at {url}. The start command ended after ")
    assert first.endswith(" s, with exit code 3. Its last lines:")
    assert lines == ["  line one", "  vite: not found"]
    assert last.startswith("Try: ") and last.endswith(f"All it printed: {log}")


def test_a_start_command_that_leaves_a_server_behind(host, folder, open_page, say, no_window, monkeypatch):  # noqa: F811
    """As docker compose up -d does: it ends well, and the server comes up a little later."""
    url = starts(folder, 'print("started")')
    port, serving = int(url.rpartition(":")[2]), []

    def later():
        until(lambda: host.host.game and host.host.game.poll() is not None)
        serving.append(socket.create_server(("127.0.0.1", port)))
        until(lambda: host.host.surface)
        open_page()

    Thread(target=later).start()
    try:
        assert say("open") == (0, "Connected to Stub. I can see: player, packs.\nIt is muted. To hear it: taketurn-host open --sound\n")
        assert host.host._leave(False) == {"server": url}
        assert words_of_shutdown({"server": url}) == f"Unplugged.\n{url} still answers. Your start command left something behind, " \
                                                     "such as a container. Stop it the way you do by hand."
    finally:
        serving[0].close()
    assert not answers(url)


def test_the_last_lines_of_a_log(tmp_path):
    log = tmp_path / "start.log"
    log.write_bytes(b"old\n" + b"".join(b"%d\n\n" % n for n in range(20)) + b"\xff" + b"x" * 500)
    lines = last_lines(log, 4)
    assert len(lines) == 8 and lines[0] == "13" and len(lines[-1]) == 200


# Games that join by themselves


def test_open_waits_for_a_game_that_somebody_starts(host, open_page, say):  # noqa: F811
    Timer(0.6, open_page).start()
    assert say("open") == (0, "Connected to Stub. I can see: player, packs.\n"
                              "I know no address for this game, so I wait for one that joins by itself. "
                              "If your game runs already, that takes a few seconds. If not, start it now.\n")


def words_of_shutdown(found: dict) -> str:
    from taketurn_host.cli import words

    return words("shutdown", {"data": found})


def test_shutdown_leaves_a_game_that_it_did_not_start(host, open_page, monkeypatch):
    asked = []
    monkeypatch.setattr(system, "ask_to_close", asked.append)
    open_page(pid=4001)
    until(lambda: host.link.game)
    found = host.host._leave(False)
    assert (found, asked) == ({"game": "Stub", "closed": False, "asked": False}, [])
    assert words_of_shutdown(found) == "Unplugged.\nStub still runs: I did not start it. Close its window, or next time: taketurn-host shutdown --game"


def test_shutdown_closes_it_when_asked(host, open_page, windows, monkeypatch):
    monkeypatch.setattr(system, "ask_to_close", lambda pid: windows.clear() if pid == 4001 else pytest.fail(f"it asked {pid}"))
    open_page(pid=4001)
    until(lambda: host.link.game)
    assert words_of_shutdown(host.host._leave(True)) == "Unplugged.\nStub is closed too."


def test_shutdown_never_asks_a_program_that_took_over_the_number(host, open_page, windows, monkeypatch):
    monkeypatch.setattr(system, "ask_to_close", lambda pid: pytest.fail("that is another program"))
    open_page(pid=4001)
    until(lambda: host.link.game)
    windows.clear()
    assert host.host._leave(True) == {}


def test_shutdown_does_not_ask_a_page_in_a_browser(host, page, monkeypatch):  # noqa: F811
    monkeypatch.setattr(system, "ask_to_close", lambda pid: pytest.fail("a page has no program of its own"))
    assert host.host._leave(True) == {}


# What the window shows


def test_a_page_that_never_connects_shows_its_window(host, folder, windows, say, no_window, site, monkeypatch):  # noqa: F811
    class Chrome(Surface):
        def __init__(self):
            pass

        pid = 4001

        def poll(self):
            return 0

        def stop(self):
            pass

    monkeypatch.setattr("taketurn_host.host.start_game", lambda *a, **k: Chrome())
    monkeypatch.setattr(system, "stop", lambda program: None)
    code, words = say("open", site)
    assert code == 1 and "did not connect" in words and " What its window shows: .taketurn/window.png\n" in words
    assert (folder / ".taketurn" / "window.png").read_bytes().startswith(b"\x89PNG")


def test_a_picture_of_the_game_now(page, folder, windows, say):  # noqa: F811
    assert json.loads(say("state", "--picture")[1]) == {"picture": ".taketurn/window.png"}
    assert (folder / ".taketurn" / "window.png").is_file()


def test_a_call_that_takes_too_long_says_which(host, open_page, say):  # noqa: F811
    made = open_page()
    until(lambda: host.link.game)
    made.busy = 0
    real = made._answer
    made._answer = lambda message: time.sleep(1.3) or real(message) if message.get("params", {}).get("name") == "strike" else real(message)
    code, words = say("do", "strike")
    assert code == 1
    assert words.startswith("The game stopped answering: strike took more than 1 s, and I wait no longer for it.\nTry: look at the game's window.")


# Names


@pytest.mark.parametrize(("typed", "command"), [("picture", "state --picture"), ("status", "state"), ("reload", "open"), ("atempts", "attempts"),
                                                ("xyzzy", "--help")])
def test_a_command_that_does_not_exist(typed, command, say):  # noqa: F811
    assert say(typed) == (2, f"There is no command {typed}.\nTry: taketurn-host {command}\n")
    if command != "--help":
        parser().parse_args(command.split())
    assert elsewhere(["state"]) is elsewhere(["--help"]) is elsewhere([]) is None


def test_do_of_a_command_of_the_host(page, say):  # noqa: F811
    assert say("do", "reset") == (1, 'This game has no action "reset". That is a command of its own.\nTry: taketurn-host reset\n')


def test_a_text_that_looks_like_a_number(page, say, monkeypatch):  # noqa: F811
    monkeypatch.setattr("tests.stub_page.ACTIONS", ACTIONS | {
        "skill": {"args": {"key": {"type": "string"}, "times": {"type": "number"}, "slot": {"enum": ["1", "2"]}}}})
    given, real = [], page._answer
    page._answer = lambda message: given.append(message["params"].get("arguments")) or real(message) \
        if message.get("params", {}).get("name") == "skill" else real(message)
    say("do", "skill", "key=1", "times=2", "slot=2")
    assert given == [{"key": "1", "times": 2, "slot": "2"}]
    assert value("1") == 1


# Many at once, and what was done


def test_do_reads_one_action_a_line(page, folder, say, monkeypatch):  # noqa: F811
    monkeypatch.setattr("sys.stdin", io.StringIO("# a note\nmove x=1 z=0\n\ndash\nmove x\nstrike\n"))
    code, words = say("do", "-")
    assert code == 1, "one of them was refused"
    first, second, third, fourth = words.splitlines()
    assert (first, fourth) == ("move x=1 z=0: ok", "strike: ok")
    assert second.startswith("dash: Dash is not ready. Ready in 0.7 s. Try: taketurn-host state")
    assert third.startswith("move x: I cannot read this line: x is not name=value. Try: ")
    monkeypatch.setattr("sys.stdin", io.StringIO("strike\nmove x=0 z=0\n"))
    code, words = say("do", "-", "--state", "--json")
    lines = [json.loads(line) for line in words.splitlines()]
    assert code == 0 and [one["line"] for one in lines] == ["strike", "move x=0 z=0"]
    assert all(one["ok"] and one["state"]["player"]["health"] == 80 for one in lines)


def test_do_with_the_state_after_it(page, say):  # noqa: F811
    code, words = say("do", "strike", "--state")
    assert code == 0 and words.startswith("ok\n") and json.loads(words[3:])["player"]["health"] == 80
    assert "state" not in json.loads(say("do", "strike", "--json")[1])


def test_history(page, folder, say):  # noqa: F811
    assert say("history")[1].startswith("Nobody did an action by hand yet.")
    say("do", "move", "x=1", "z=0")
    say("do", "dash")
    say("do", "strike")
    page.close()  # it needs no game
    lines = [line[4:].split(maxsplit=1)[1] for line in say("history")[1].splitlines()]
    assert lines == ["move x=1 z=0: ok", "dash: Dash is not ready. Ready in 0.7 s.", "strike: ok"]
    assert say("history", "--last", "1")[1].endswith("The last 1 of 3. More: taketurn-host history --last 3\n")
    data = json.loads(say("history", "--json")[1])["data"]
    assert [one["n"] for one in data["did"]] == [1, 2, 3] and data["did"][1]["error"].startswith("Dash is not ready")


def test_history_of_a_reset_and_of_a_long_answer():
    data = {"of": 2, "did": [{"n": 1, "at": 0, "action": "reset", "args": {"seed": 5}}, {"n": 2, "at": 0, "action": "look", "args": {}, "answer": "word " * 99}]}
    first, second = did(data).splitlines()
    assert first.endswith("reset seed=5") and second.endswith("...") and len(second) < 230


def test_the_history_file_does_not_grow_for_ever(tmp_path, monkeypatch):
    from taketurn_host.attempts import Shelf

    monkeypatch.setattr("taketurn_host.attempts.MANY", 200)
    shelf = Shelf(tmp_path)
    for n in range(20):
        shelf.did({"action": "a", "args": {}, "answer": n})
    assert (shelf.root / "did.jsonl").stat().st_size < 300 and (shelf.root / "did.old.jsonl").stat().st_size < 300
    assert shelf.history()[-1]["answer"] == 19


# describe


def test_describe_with_no_game_open(page, say):  # noqa: F811
    told = json.loads(say("describe")[1])
    page.close()
    until(lambda: not page.thread.is_alive())
    say("state")  # so that the host finds out
    code, words = say("describe")
    assert code == 0 and words.endswith("No game is open. This is what it said the last time.\n")
    assert json.loads(words[:words.rindex("No game")])["actions"] == told["actions"]


def test_letters_stay_letters(page, say, monkeypatch):  # noqa: F811
    monkeypatch.setattr("tests.stub_page.ACTIONS", {"strike": {"about": "Golpea al se\u00f1or"}})
    assert "se\u00f1or" in say("describe")[1]
    assert "\\u00f1" in say("describe", "--json")[1], "a program reads this one, whatever its code page"


# The port


def test_the_address_carries_the_port():
    assert with_taketurn("http://a/b?seed=1", "47803") == "http://a/b?seed=1&taketurn=1&taketurn_port=47803"
    assert with_taketurn("http://a/?taketurn_port=1&taketurn=0") == "http://a/?taketurn=1"
    assert switches(with_taketurn("http://a/b?seed=1", "47803")) == switches("http://a/b?seed=1")


def program(*words, **more):
    done = subprocess.run([sys.executable, "-m", "taketurn_host", *words], capture_output=True, text=True, timeout=60,
                          env=os.environ | {key: str(value) for key, value in more.items()})
    return done.returncode, done.stdout + done.stderr


def test_a_host_on_a_port_of_its_own(home, folder):
    port = free_port()
    try:
        assert program("state", TAKETURN_PORT=port) == (1, "No game plugged in.\nTry: taketurn-host open\n")
        assert json.loads((home / "host.json").read_text())["port"] == port
    finally:
        assert program("shutdown", TAKETURN_PORT=port) == (0, "Unplugged.\n")


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows gives an app a private copy of the folder")
def test_a_host_that_was_started_in_another_app(tmp_path, folder, monkeypatch):
    """Codex and Claude come from the store of Windows, so a host that an agent started there is not where a terminal looks."""
    codex = tmp_path / "Packages" / "OpenAI.Codex_2p2nqsd0c76g0" / "LocalCache" / "Local" / "taketurn-host"
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    ports = free_port(), free_port()
    homes = codex, codex / f"port-{ports[1]}"
    try:
        for home, port in zip(homes, ports, strict=True):
            assert program("state", TAKETURN_HOST_DATA=home, TAKETURN_PORT=port)[0] == 1
        monkeypatch.delenv("TAKETURN_HOST_DATA")
        assert program("shutdown") == (0, "No host runs for this project, so I stopped nothing. 2 hosts run elsewhere, started in OpenAI.Codex.\n"
                                          "To stop every host on this computer, and the games in them: taketurn-host shutdown --all\n")
        assert all((home / "host.json").exists() for home in homes), "another app may be playing there"
        assert program("shutdown", "--all", TAKETURN_PORT=ports[1]) == (0, "Unplugged 2 hosts.\n"), "from the folder of any host"
        assert not any((home / "host.json").exists() for home in homes)
    finally:
        for home in homes:
            program("shutdown", TAKETURN_HOST_DATA=home)


def test_a_port_that_is_taken_or_is_none(home, folder):
    with socket.create_server(("127.0.0.1", 0)) as taken:
        port = taken.getsockname()[1]
        code, words = program("state", TAKETURN_PORT=port)
    assert code == 1 and words.startswith(f"Port {port} is in use.\nTry: another number in TAKETURN_PORT")
    code, words = program("state", TAKETURN_PORT="blue")
    assert code == 1 and words.startswith("TAKETURN_PORT is blue, and a port is a number from 1024 to 65535.")


def test_two_hosts_have_a_folder_each(monkeypatch):
    monkeypatch.delenv("TAKETURN_HOST_DATA")
    monkeypatch.delenv("TAKETURN_PORT", raising=False)
    usual = system.data_folder()
    monkeypatch.setenv("TAKETURN_PORT", "47801")
    assert system.data_folder() == usual, "people set this for a game before a host read it"
    monkeypatch.setenv("TAKETURN_PORT", "47900")
    assert system.data_folder() == usual / "port-47900"
    monkeypatch.setenv("TAKETURN_PORT", "0")
    with pytest.raises(HostError, match="TAKETURN_PORT is 0"):
        system.data_folder()


# An action that ends the game


def breaks(page, monkeypatch, how: str):  # noqa: F811
    """The game has one more action, trip. It ends the game: its page says so, or is gone."""
    monkeypatch.setattr("tests.stub_page.ACTIONS", {"move": ACTIONS["move"], "trip": {}, "strike": {}})
    state, answer = page._state, page._answer

    def crashed():
        since = page.calls[::-1].index("reset") if "reset" in page.calls else len(page.calls)
        return {"message": "TypeError: ring is undefined", "where": "rings.ts:88"} if "trip" in page.calls[len(page.calls) - since:] else None

    def gone(message):
        if message.get("params", {}).get("name") == "trip":
            page.over = True
            page.hang_up()
        return answer(message)

    if how == "crash":
        monkeypatch.setattr(page, "_state", lambda: state() | {"crash": crashed()})
    else:
        monkeypatch.setattr(page, "_answer", gone)


def test_check_goes_on_after_an_action_that_crashes_the_page(page, say, monkeypatch):  # noqa: F811
    breaks(page, monkeypatch, "crash")
    code, words = say("check")
    assert code == 0 and words.startswith("player.x went from 0.00 to ")
    assert "\nAfter trip, the game crashed: TypeError: ring is undefined (rings.ts:88). It plays again after a reset.\n" in words
    assert "I saw nothing change after strike." in words and page.calls.count("strike") == 1, "it went on with the others"
    assert say("state")[0] == 0


def test_check_sees_a_crash_that_comes_after_its_last_look(page, say, monkeypatch):  # noqa: F811
    """On a slow computer the last action crashes the game only when check puts it back, and that is no failure of check."""
    monkeypatch.setattr("tests.stub_page.ACTIONS", {"move": ACTIONS["move"], "trip": {}})
    state, answer, crashes = page._state, page._answer, []

    def late(message):
        if message.get("params", {}).get("name") == "reset" and "trip" in page.calls:
            crashes.append(not crashes)  # the first reset after it meets the crash, and the next one mends the game
            if crashes[-1]:
                return {"result": {"content": [{"type": "text", "text": "the game ended with an error"}], "structuredContent": {}, "isError": True}}
        return answer(message)

    monkeypatch.setattr(page, "_answer", late)
    monkeypatch.setattr(page, "_state", lambda: state() | {
        "crash": {"message": "TypeError: ring is undefined", "where": "rings.ts:88"} if crashes and crashes[-1] else None})
    code, words = say("check")
    assert code == 0 and words.startswith("player.x went from 0.00 to "), words
    assert "\nAfter trip, the game crashed: TypeError: ring is undefined (rings.ts:88). It plays again after a reset.\n" in words
    assert crashes == [True, False] and say("state")[0] == 0


def test_check_opens_a_game_again_that_the_host_started(host, page, open_page, folder, say, monkeypatch):  # noqa: F811
    breaks(page, monkeypatch, "close")
    link, opened = host.link, []

    class Program(Surface):
        def __init__(self):
            pass

        def poll(self):
            return None

        def stop(self):
            pass

    def again(folder, url):
        opened.append(url)
        open_page()
        until(lambda: link.game)

    monkeypatch.setattr(host.host, "surface", Program())
    monkeypatch.setattr(link, "url", "build/Stub.exe")
    monkeypatch.setattr(link, "program", "stub.exe")
    monkeypatch.setattr("taketurn_host.link.program_name", lambda pid: "stub.exe")
    monkeypatch.setattr(host.host, "open", again)
    monkeypatch.setattr(system, "stop", lambda program: None)
    (link.project.data / "game.log").write_text("panic: no ring\n  at rings.go:88\n")
    code, words = say("check")
    assert code == 0 and opened == ["build/Stub.exe"]
    assert "\nAfter trip, the game closed. It printed:\n  panic: no ring\n    at rings.go:88\nI started it again.\n" in words
    assert "I saw nothing change after strike." in words
    assert say("state")[0] == 0, "the next command finds a game"


def test_check_says_that_a_game_of_yours_is_closed(page, say, monkeypatch):  # noqa: F811
    breaks(page, monkeypatch, "close")
    code, words = say("check")
    assert code == 0 and words.startswith("player.x went from 0.00 to "), "what was proven stays proven"
    assert words.endswith("\nAfter trip, the game closed. It is closed now, and I did not start it. Start it again the way you did, then go on.\n"
                          "I left out strike: the game was closed by then.\n")


def test_check_of_a_game_whose_only_action_ends_it(page, say, monkeypatch):  # noqa: F811
    breaks(page, monkeypatch, "close")
    monkeypatch.setattr("tests.stub_page.ACTIONS", {"trip": {}})
    code, words = say("check")
    assert code == 1 and words.startswith("After trip, the game closed. ")


def test_help_keys(say):  # noqa: F811
    code, said = say("help", "keys")
    assert code == 0 and '"axes": { "x": ["a", "d"]' in said and said.endswith("when your game takes two for it.\n")
