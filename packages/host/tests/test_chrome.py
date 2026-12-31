"""The host with the spike game in real Chrome. It opens windows, one test at a time.

In parts of about a minute, one after the other: they share the ports and the window titles.

    uv run pytest -q -m chrome tests/test_chrome.py -k "not opens"
    uv run pytest -q -m chrome tests/test_chrome.py -k first
    uv run pytest -q -m chrome tests/test_chrome.py -k second
    uv run pytest -q -m chrome tests/test_chrome_engine.py
"""

import importlib.util
import json
import os
import shutil
import statistics
import subprocess
import sys
import threading
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from taketurn_host import system
from taketurn_host.cli import main
from taketurn_host.project import HostError, Waits
from tools.stage import GAMES, Quiet, site, until

pytestmark = pytest.mark.chrome

SPIKE = GAMES / "spike" / "dist"
LIBRARY = Path(os.environ.get("TAKETURN_SOURCE", Path(__file__).parents[3]))  # the library is two folders up

# The library's example calls echo and add before it reads the state. No game has them, so this page adds
# them in front of the endpoint. The game and the endpoint are as built.
ECHO_AND_ADD = """<script>
const say = Object.getOwnPropertyDescriptor(WebSocket.prototype, "onmessage");
Object.defineProperty(WebSocket.prototype, "onmessage", { set(next) {
  say.set.call(this, next && ((event) => {
    const { id, method, params: { name, arguments: a } = {} } = JSON.parse(event.data);
    const body = method === "tools/call" && { echo: () => ({ text: a.text }), add: () => ({ sum: a.a + a.b }) }[name]?.();
    if (!body) return next.call(this, event);
    this.send(JSON.stringify({ jsonrpc: "2.0", id, result: { structuredContent: body, isError: false,
      content: [{ type: "text", text: name === "echo" ? a.text : JSON.stringify(body) }] } }));
  }));
} });
</script>"""


class WithEcho(Quiet):
    def do_GET(self):
        if not self.path.startswith("/echo.html"):
            return super().do_GET()
        body = (SPIKE / "index.html").read_text().replace("<script", ECHO_AND_ADD + "<script", 1).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture(scope="module")
def spike():
    """The address of the built spike game."""
    server = site(SPIKE, WithEcho)
    yield f"http://127.0.0.1:{server.server_port}/"
    server.shutdown()
    server.server_close()


@pytest.fixture
def program(home, folder):
    """The host as a program of its own, as a person runs it."""
    yield main
    assert main(["shutdown"]) == 0


@pytest.fixture
def window(tmp_path):
    """Chrome windows that this test opens itself, all with one throwaway profile."""
    opened = []

    def window(url):
        opened.append(system.start([
            system.find_chrome(), f"--app={url}", f"--user-data-dir={tmp_path / 'profile'}", "--no-first-run",
            "--no-default-browser-check", "--disable-backgrounding-occluded-windows",
            "--disable-renderer-backgrounding", "--disable-features=CalculateNativeWinOcclusion",
        ], tmp_path / "window.log"))
        return opened[-1]

    yield window
    for one in opened:
        system.stop(one)
    shutil.rmtree(tmp_path / "profile", ignore_errors=True)


def tries(home):
    return [json.loads(line) for file in home.glob("*/connect.jsonl") for line in file.read_text().splitlines()]


def test_the_commands_on_the_spike_game(program, spike, home, capsys):
    def say(*words):
        code = program(list(words))
        out = capsys.readouterr()
        with capsys.disabled():
            text = out.out + out.err
            print(f"\n$ taketurn-host {' '.join(words)}\n{text if len(text) < 700 else text[:300] + ' ...'}exit {code}")
        return code, out.out, out.err

    assert say("open", spike) == (0, "Connected to Spike Game. I can see: player, chaser, danger, packs.\n", "")
    code, words, _ = say("check")
    assert code == 0 and words.startswith("player.x went from ") and words.splitlines()[0].endswith("It works.")
    answer = json.loads(say("check", "--json")[1])
    assert answer["ok"] and answer["connectTries"] == 1
    assert json.loads(say("state")[1])["player"]["health"] <= 100
    assert say("state", "player.x")[0] == 0
    assert json.loads(say("state", "player", "--json")[1])["data"].keys() >= {"x", "z", "health"}
    assert set(json.loads(say("describe")[1])["actions"]) == {"move", "dash"}
    assert json.loads(say("describe", "--json")[1])["data"]["name"] == "Spike Game"
    assert say("do", "move", "x=1", "z=0") == (0, "ok\n", "")
    assert json.loads(say("do", "move", "x=0", "z=0", "--json")[1])["ok"]
    assert say("do", "jmp") == (
        1, "", 'This game has no action "jmp". It has: move, dash.\nTry: taketurn-host do move x=1 z=0\n')
    assert say("do", "move", "x=1") == (
        1, "", "move did not run: missing 'z'.\nTry: taketurn-host do move x=1 z=0\n")
    assert say("do", "dash")[0] == 0
    time.sleep(0.1)  # the game takes it in on its next step, and refuses from then on
    code, _, words = say("do", "dash")
    assert code == 1 and words.startswith("Dash is not ready. Ready in 0.") and words.count("\n") == 2
    assert json.loads(say("do", "dash", "--json")[1])["ok"] is False


@pytest.mark.parametrize("half", ["first", "second"])
def test_opens_in_a_row(program, spike, home, capsys, half):
    count = int(os.environ.get("OPENS", "20")) // 2
    seconds = []
    codes = Counter()
    for _ in range(count):
        began = time.monotonic()
        codes[program(["open", spike])] += 1
        seconds.append(time.monotonic() - began)
    pages = {}
    for line in tries(home):
        pages.setdefault(line["page"], []).append(line)
    on = Counter(next((line["try"] for line in lines if line["ok"]), "never") for lines in pages.values())
    ms = sorted(line["ms"] for line in tries(home) if line["ok"])
    with capsys.disabled():
        print(f"\n{count} opens: try 1: {on[1]}, try 2: {on[2]}, try 3: {on[3]}, "
              f"never: {count - on[1] - on[2] - on[3]}. Exit codes: {dict(codes)}")
        print(f"answer to registered: {ms[0]} to {ms[-1]} ms. A whole open: middle {statistics.median(seconds):.1f} s,"
              f" slowest {max(seconds):.1f} s")
        for line in tries(home):
            if not line["ok"]:
                print(line)
    log = next(home.glob("*/connect.jsonl")).parent.parent / "host.log"
    assert codes == {0: count}, log.read_text()[-2000:]


def test_two_windows_do_not_fight(program, spike, home, window):
    window(spike + "?taketurn=1")
    assert program(["state"]) == 0 or until(lambda: program(["state"]) == 0)
    window(spike + "?taketurn=1&seed=5")
    until(lambda: len([line for line in tries(home) if line["ok"]]) == 2)
    time.sleep(6)  # the old page would have asked again by now
    assert [line["ok"] for line in tries(home)] == [True, True]
    assert len({line["page"] for line in tries(home)}) == 2
    for _ in range(5):
        assert program(["check"]) == 0


def test_the_host_starts_late_stops_and_starts_again(program, spike, home, window, capsys):
    window(spike + "?taketurn=1")
    time.sleep(5)  # the page asks, and nobody is there
    for _ in range(2):
        until(lambda: program(["state", "time"]) == 0, 20)
        assert program(["check"]) == 0
        assert program(["shutdown"]) == 0
        time.sleep(2)
    assert [line["ok"] for line in tries(home)] == [True, True]
    assert len({line["page"] for line in tries(home)}) == 1  # the same page, never reloaded


def test_the_profile_reload_reads_and_the_token(start, spike, home, capsys):
    host = start(Waits())
    assert host.run("open", url=spike)["ok"]
    link = host.link
    assert link.call("taketurn.readiness") == {"ready": True}
    assert link.call("taketurn.reset", {"seed": 42}) == {"reset": True}
    state = link.call("taketurn.state")
    assert state.keys() == {"state"} and state["state"]["seed"] == 42
    assert {"player", "packs", "over", "crash"} <= state["state"].keys()

    took = []
    for _ in range(500):
        began = time.perf_counter()
        link.tt.instrument.call(link.game.page.sid, "get_state", {}, timeout_ms=1000)
        took.append((time.perf_counter() - began) * 1000)
    took.sort()
    with capsys.disabled():
        print(f"\n500 reads of get_state: middle {took[250]:.2f} ms, 95% {took[475]:.2f} ms, "
              f"99% {took[495]:.2f} ms, slowest {took[-1]:.2f} ms")

    old = link.game.page
    tokens = [link.tt.instrument.ttic_endpoint(old.sid).reveal_token()]
    assert link.call("reload") == {"reloading": True}
    until(lambda: link.game and link.game.page is not old, 15)
    assert link.game.page.id != old.id and link.game.page.tries == 1
    assert [str(one.session_id) for one in link.tt.sessions.list()] == [link.game.page.sid]
    assert link.call("get_state")["player"]["health"] <= 100
    with pytest.raises(HostError, match="did not run"):
        link.call("no_such_tool")

    tokens.append(link.tt.instrument.ttic_endpoint(link.game.page.sid).reveal_token())
    host.stop()
    files = [file for file in home.rglob("*") if file.is_file()]  # Chrome's own profile is in there too
    found = [file for file in files for token in tokens if token.encode() in file.read_bytes()]
    with capsys.disabled():
        print(f"{len(tokens)} tokens looked for in {len(files)} files, Chrome's profile among them: {len(found)} found")
    assert len(files) > 50 and found == []


@pytest.mark.skipif(not system.WINDOWS, reason="minimizes the window through Windows")
def test_a_minimized_game(start, spike):
    import ctypes

    host = start(Waits())
    assert host.run("open", url=spike)["ok"]
    window = int(host.link._windows("Spike Game")[0].handle)
    minimize, restore = 6, 9
    ctypes.windll.user32.ShowWindow(window, minimize)
    time.sleep(1)
    assert host.run("check")["error"] == "Your game is minimized, so it stopped."
    ctypes.windll.user32.ShowWindow(window, restore)
    time.sleep(1)
    assert host.run("check")["ok"]


@pytest.mark.parametrize(("page", "code"), [("", 2), ("echo.html", 0)])
def test_the_librarys_own_example(spike, window, monkeypatch, capsys, page, code):
    """examples/workflow_9_ttic_reference.py, unchanged. It starts a program and gives it an address, a session and
    a token. Here that program is the game, and a small /connect hands them over."""
    file = LIBRARY / "examples" / "workflow_9_ttic_reference.py"
    if not file.is_file():
        pytest.skip(f"the library's source is not at {LIBRARY}")
    monkeypatch.setattr(sys, "dont_write_bytecode", True)  # leave nothing in the library's folder
    spec = importlib.util.spec_from_file_location("workflow_9", file)
    example = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(example)

    servers = []

    def game_instead(command, env, **_):
        answer = json.dumps({key: env[f"TAKETURN_TTIC_{key.upper()}"] for key in ("url", "session", "token")})

        class Connect(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                self.send_response(200)
                self.send_header("Access-Control-Allow-Origin", self.headers["Origin"])
                self.end_headers()
                self.wfile.write(answer.encode())

        for port in range(47800, 47810):
            try:
                servers.append(ThreadingHTTPServer(("127.0.0.1", port), Connect))
                break
            except OSError:
                continue
        threading.Thread(target=servers[-1].serve_forever, daemon=True).start()
        return window(f"{spike}{page}?taketurn=1")

    monkeypatch.setattr(example, "subprocess", SimpleNamespace(Popen=game_instead, DEVNULL=subprocess.DEVNULL))
    try:
        ended = example.main(["--timeout", "20"])
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()
    out = capsys.readouterr().out
    with capsys.disabled():
        print(f"\nworkflow_9 on /{page}: exit {ended}")
        print("\n".join(line[:200] for line in out.splitlines()))
    assert ended == code
    if code == 0:
        assert "taketurn.state result: {'state': {" in out and "'seed': 42" not in out.split("taketurn.reset")[0]
