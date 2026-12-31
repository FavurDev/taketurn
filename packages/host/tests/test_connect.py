"""The connection and its three tries, with stub pages."""

import json
import socket
import threading
import time
from dataclasses import replace

import pytest
from loguru import logger

from taketurn_host import system
from taketurn_host.cli import main
from taketurn_host.project import HostError, Waits
from tests.conftest import PORTS, QUICK
from tests.stub_page import PUBLIC, StubPage, ask
from tools.stage import Running, until


def lines(host):
    file = host.link.project.data / "connect.jsonl"
    return [json.loads(line) for line in file.read_text().splitlines()] if file.exists() else []


def connected(host, page):
    return until(lambda: (game := host.link.game) and game.page.id == page.id and not game.page.trying and game)


def sessions(host):
    return [str(one.session_id) for one in host.link.tt.sessions.list()]


def test_a_dropped_first_socket_connects_on_try_2(host, open_page, capsys):
    page = open_page(drop=1)
    connected(host, page)
    assert main(["check"]) == 0
    assert capsys.readouterr().out.startswith("Connected on try 2 of 3.\nplayer.x went from 0.00 to ")
    assert [(one["try"], one["ok"], one["code"]) for one in lines(host)] == [(1, False, "TT-137"), (2, True, None)]
    assert set(lines(host)[0]) == {"at", "page", "try", "ok", "ms", "code", "origin"}
    assert page.sessions[0] != page.sessions[1] and page.tokens[0] != page.tokens[1]
    assert sessions(host) == [page.sessions[1]]
    assert main(["check", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["connectTries"] == 2


def test_a_page_that_never_registers_fails_after_3_tries_and_leaves_no_session(host, open_page, capsys):
    page = open_page(mute=True)
    until(lambda: len(lines(host)) >= 3)
    page.close()
    assert main(["state"]) == 1
    assert capsys.readouterr().err == (
        "The game opened but did not connect after 3 tries.\nTry: reload the game\n")
    until(lambda: not sessions(host))
    assert [(one["try"], one["code"]) for one in lines(host)[:3]] == [(1, "TT-137"), (2, "TT-137"), (3, "TT-137")]
    with capsys.disabled():
        print(f"\nsessions left open after 3 failed tries: {sessions(host)}")
    assert sessions(host) == []


def test_a_page_that_registers_a_moment_too_late_is_hung_up_on(host, open_page):
    # The library would tell it "registered", on a session the host has given up.
    page = open_page(slow=QUICK.register * 1.4)
    until(lambda: len(page.sessions) == 1 and page.registered.is_set())
    page.slow = 0
    connected(host, page)
    assert [one["ok"] for one in lines(host)] == [False, True]
    until(lambda: sessions(host) == page.sessions[1:])


def test_a_page_that_failed_3_times_may_still_connect(host, open_page):
    page = open_page(drop=4)
    connected(host, page)
    assert [one["ok"] for one in lines(host)] == [False] * 4 + [True]


def test_a_wait_for_the_prompt_is_logged_and_not_counted(host, open_page):
    page = open_page(stuck=True, origin=PUBLIC)
    until(lambda: len(lines(host)) >= 4)
    assert {(one["try"], one["ok"], one["code"]) for one in lines(host)} == {(1, False, "prompt")}
    assert host.link.failure() is None
    page.stuck = False  # the person chose Allow
    assert connected(host, page).page.tries == 1


def test_a_public_page_may_dial_late(host, open_page):
    # Chrome holds the socket until Allow, so a public page can register long after the wait of one try.
    page = open_page(origin=PUBLIC, slow=QUICK.register * 1.5)
    assert connected(host, page).page.tries == 1
    assert len(page.sessions) == 1


def test_a_dropped_page_comes_back_on_the_same_session(host, open_page):
    page = open_page()
    connected(host, page)
    for _ in range(3):
        had = len(page.sessions)
        page.hang_up()
        until(lambda had=had: len(page.sessions) > had)
        connected(host, page)
        assert host.run("state")["ok"]
    assert len(page.sessions) == 4
    assert len(set(page.sessions)) == len(set(page.tokens)) == 1
    assert sessions(host) == [page.sessions[0]]


def test_the_newest_page_wins(host, open_page):
    old = open_page()
    connected(host, old)
    new = open_page()
    connected(host, new)
    until(lambda: old.replaced)
    assert host.run("do", action="move", args={"x": 1, "z": 0})["ok"]
    assert "move" in new.calls and "move" not in old.calls
    assert sessions(host) == new.sessions


def test_two_windows_with_one_title_are_told_apart_by_a_code(host, windows):
    windows["2"] = "Stub"
    status, answer, _ = ask(host.host.port, "p1")
    assert (status, answer["error"]) == (409, "ambiguous")
    assert answer["code"].startswith("tt-")
    windows["2"] = f"Stub {answer['code']}"
    assert ask(host.host.port, "p1", title=windows["2"])[0] == 200


def test_no_window_yet_is_starting(host, windows):
    windows.clear()
    began = time.monotonic()
    assert ask(host.host.port, "p1")[:2] == (503, {"error": "starting"})
    assert time.monotonic() - began >= host.host.waits.window


def test_a_host_with_no_game_lets_the_page_ask_the_next_one(host):
    link, host.host.link = host.host.link, None
    try:
        status, answer, _ = ask(host.host.port, "p1")
    finally:
        host.host.link = link
    assert status == 503 and not {"url", "error"} & set(answer)


def test_who_may_ask(host, folder):
    port = host.host.port
    for origin in ("http://localhost:1", "http://127.0.0.1:5173", PUBLIC):
        status, _, headers = ask(port, "p" + origin, origin=origin)
        assert (status, headers["Access-Control-Allow-Origin"]) == (200, origin)
    for origin in ("https://evil.example", "http://localhost.evil.example", "https://localhost:5173", "null"):
        status, answer, headers = ask(port, "p", origin=origin)
        assert (status, answer) == (403, {"error": "origin_not_allowed", "fix": f"taketurn-host allow {origin}"})
        assert headers["Access-Control-Allow-Origin"] == origin
    assert host.link.refused[0] == "null"
    assert ask(port, "p", origin=None)[0] == 403
    assert ask(port, "p", headers={"Host": f"localhost:{port}"})[0] == 403
    assert ask(port, "p", headers={"Host": "evil.example"})[0] == 403
    status, _, headers = ask(port, "p", method="OPTIONS")
    assert (status, headers["Access-Control-Allow-Private-Network"]) == (204, "true")
    (folder / "taketurn.json").write_text('{"allowOrigins": ["https://mine.example"]}')
    assert ask(port, "p", origin="https://mine.example")[0] == 200


def test_the_token_is_in_the_answer_and_nowhere_else(host, open_page, home, capfd, caplog):
    said = []  # every line the library logs, of any level
    sink = logger.add(lambda line: said.append(str(line)), level=0)
    caplog.set_level(0)
    failed = open_page(drop=1)
    connected(host, failed)
    page = open_page()
    connected(host, page)
    host.run("check")
    host.run("do", action="jmp")
    page.hang_up()
    until(lambda: len(page.sessions) == 2)
    connected(host, page)
    tokens = {*failed.tokens, *page.tokens}
    host.stop()  # the library writes a file for each session it closes
    files = [file for file in home.rglob("*") if file.is_file()]
    everything = b"".join(file.read_bytes() for file in files)
    logger.remove(sink)
    printed = "".join([*capfd.readouterr(), *said, caplog.text])
    assert said and caplog.text
    for token in tokens:
        assert token.encode() not in everything
        assert token not in printed
    with capfd.disabled():
        names = sorted({file.name if file.name.startswith("connect") else file.parent.name for file in files})
        print(f"\n{len(tokens)} tokens looked for in {len(files)} files ({', '.join(names)}), "
              f"{len(everything)} bytes, and {len(printed)} characters printed or logged: 0 found")
    assert any(file.name == "connect.jsonl" for file in files)


def test_a_taken_port_moves_the_host_to_the_next(start, windows):
    with socket.socket() as taken:
        try:
            if not system.WINDOWS:  # the test before used this port. There, a port rests for a minute, and this takes it all the same
                taken.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            taken.bind(("127.0.0.1", PORTS[0]))
            taken.listen()
        except OSError:
            pass  # another program has it, which serves as well
        assert PORTS[0] < start().host.port <= PORTS[-1]


def test_one_try_at_the_real_numbers(start, windows):
    host = start(Waits())
    page = StubPage(host.host.port, mute=True)
    until(lambda: page.sessions)
    page.over = True  # it asks once, and never again
    line = until(lambda: lines(host))[0]
    page.close()
    assert line["code"] == "TT-137"
    assert 4900 <= line["ms"] <= 6000


def test_a_second_host_gives_way(host, home):
    with pytest.raises(HostError, match="already running"):
        Running(home, host.folder, QUICK)
    assert json.loads((home / "host.json").read_text())["port"] == host.host.port


def test_a_program_names_its_own_window(host, windows, monkeypatch):
    """However it was started, an editor's Play button too. A web page may not: real keys go to that window."""
    windows["2"] = "Stub"
    monkeypatch.setattr("taketurn_host.link.program_name", lambda pid: "godot.exe")
    page = ask(host.host.port, "p1", pid=4002, headers={"Sec-Fetch-Site": "cross-site"})
    assert page[:2] == (503, {"error": "starting"})
    assert ask(host.host.port, "p2", pid=4002)[0] == 200
    assert host.link.pages["p2"].handle == "2"


def test_a_game_with_no_window_is_told_between_two_asks_too(host, windows):
    """The search for its window takes time. From its answer on, not from its ask, the game may wait a moment and ask again."""
    windows.clear()
    host.link.waits = replace(host.link.waits, window=0.5, back=0.7)  # `late` is 0.6
    assert ask(host.host.port, "p1")[:2] == (503, {"error": "starting"})
    threading.Timer(0.3, ask, (host.host.port, "p1")).start()
    assert "I cannot find its window" in host.run("state")["error"]


def test_a_page_that_comes_back_answers_the_same_command(host, open_page):
    page = open_page()
    connected(host, page)
    page.hang_up()
    assert host.run("state")["ok"]


@pytest.mark.flaky(reruns=3)
def test_a_command_does_not_wait_for_ever_for_a_game_with_no_window(host, windows, open_page):
    windows.clear()
    host.link.waits = replace(host.link.waits, late=3, back=4)  # on a slow Mac more than 0.6 s can go by between two asks
    page = open_page()
    until(lambda: page.answers)
    began = time.monotonic()
    answer = host.run("state")
    assert answer["error"] == 'A game asks to connect, but I cannot find its window: no Chrome window has the title "Stub".'
    assert time.monotonic() - began < host.link.waits.back + 6
