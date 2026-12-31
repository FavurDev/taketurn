"""Plays the host for one test game and checks what ENGINES.md asks of its endpoint file, from outside.

    uv run python ../endpoint/test/engines/conform.py [--dies] [--quiet-seconds 3] -- <program> <arguments>

--dies: an error ends this program, so the crash must be told before the end. Exit code 0 when every check passes.
"""

import argparse
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from queue import Empty, Queue
from urllib.parse import parse_qsl, urlsplit

from websockets.exceptions import ConnectionClosed
from websockets.sync.server import serve

SESSION, TOKEN = "session-1", "secret-token-1"
OURS = {"get_state", "describe", "set_acts", "taketurn.state", "taketurn.readiness", "taketurn.reset", "reset", "move", "jump", "trip"}
passed, failed = [], []


def check(what: str, right, saw="") -> bool:
    (passed if right else failed).append(what)
    print(f"{'ok  ' if right else 'FAIL'} {what}{'' if right else f'   saw: {str(saw)[:300]}'}", flush=True)
    return bool(right)


class Host:
    """Answers /connect with what the test put in `answers`, or {"idle": true}. Takes sockets on a port of its own."""

    def __init__(self):
        self.asked, self.answers, self.sockets = Queue(), Queue(), Queue()
        host = self

        class Asked(BaseHTTPRequestHandler):
            def do_GET(self):
                parts = urlsplit(self.path)
                one = {"path": parts.path, "query": dict(parse_qsl(parts.query)), "at": time.monotonic(),
                       "origin": self.headers.get("Origin"), "host": self.headers.get("Host")}
                try:
                    status, answer = host.answers.get_nowait()
                except Empty:
                    status, answer = 503, {"idle": True}
                host.asked.put(one)
                body = json.dumps(answer).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        self.web = ThreadingHTTPServer(("127.0.0.1", 0), Asked)
        self.port = self.web.server_port
        threading.Thread(target=self.web.serve_forever, daemon=True).start()
        self.listener = serve(self._socket, "127.0.0.1", 0, max_size=1 << 22, compression=None)
        self.url = f"ws://127.0.0.1:{self.listener.socket.getsockname()[1]}/ttic"
        threading.Thread(target=self.listener.serve_forever, daemon=True).start()

    def _socket(self, socket):
        one = Line(socket)
        self.sockets.put(one)
        one.over.wait()

    def ask(self, within: float):
        try:
            return self.asked.get(timeout=within)
        except Empty:
            return None

    def drain(self) -> None:
        while not self.asked.empty():
            self.asked.get()

    def invite(self) -> None:
        self.answers.put((200, {"url": self.url, "session": SESSION, "token": TOKEN}))

    def line(self, within: float = 8):
        try:
            return self.sockets.get(timeout=within)
        except Empty:
            return None


class Line:
    """One socket, from the host's side."""

    def __init__(self, socket):
        self.socket, self.over, self.count = socket, threading.Event(), 1

    def hear(self, within: float = 6):
        return json.loads(self.socket.recv(timeout=within))

    def register(self) -> dict:
        hello = self.hear()
        self.say({"jsonrpc": "2.0", "id": hello.get("id"), "result": {"status": "registered", "protocolVersion": 1}})
        return hello

    def say(self, message: dict) -> None:
        self.socket.send(json.dumps(message))

    def ask(self, method: str, params=None, number=None, within: float = 6) -> dict:
        self.count += 1
        number = self.count if number is None else number
        self.say({"jsonrpc": "2.0", "id": number, "method": method, "params": params or {}})
        answer = self.hear(within)
        if answer.get("id") != number or type(answer.get("id")) is not type(number):
            raise ValueError(f"asked with id {number!r}, answered with {answer.get('id')!r}")
        return answer

    def call(self, tool: str, within: float = 6, **args) -> dict:
        answer = self.ask("tools/call", {"name": tool, "arguments": args}, within=within)
        if "result" not in answer:
            raise ValueError(f"{tool}: {answer}")
        return answer["result"]["structuredContent"]

    def state(self) -> dict:
        return self.call("get_state")

    def until(self, right, within: float = 4):
        """The first state for which this is so, or the last one."""
        end = time.monotonic() + within
        while not right(now := self.state()) and time.monotonic() < end:
            time.sleep(0.01)
        return now

    def close(self) -> None:
        self.socket.close()
        self.over.set()


@contextmanager
def game(command: list[str], **more):
    env = {key: value for key, value in os.environ.items() if not key.startswith("TAKETURN_")} | more
    with tempfile.TemporaryFile() as log:
        started = subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        try:
            yield started
        finally:
            started.kill()
            started.wait()
            log.seek(0)
            text = log.read().decode("utf-8", "replace")
            check("the token is not in what the game prints", TOKEN not in text)
            if failed:
                print("--- the end of what the game printed ---\n" + text[-3000:] + "\n---", flush=True)


def silent(command, host, seconds):
    with game(command, TAKETURN_PORT=str(host.port)) as started:
        check("without ?taketurn=1 it asks nothing", host.ask(seconds) is None)
        check("and the game plays", started.poll() is None, started.poll())


def finds(command, host, dies):
    with game([*command, "?taketurn=1"], TAKETURN_PORT=str(host.port)) as started:
        first = host.ask(20)
        if not check("it asks /connect", first and first["path"] == "/connect", first):
            return
        query = first["query"]
        check("name, title, page, try and pid", query.get("name") == "Hop" and "Hop" in query.get("title", "") and query.get("page")
              and query.get("try") == "1" and query.get("pid", "").isdecimal(), query)
        check("Host and Origin", first["host"] == f"127.0.0.1:{host.port}" and first["origin"] == "http://127.0.0.1", first)
        again = host.ask(3)
        check("asks again within 2 s, as the same page", again and again["at"] - first["at"] < 2.2 and again["query"]["page"] == query["page"], again)

        host.answers.put((409, {"error": "ambiguous", "code": "#7Q"}))
        host.drain()
        host.ask(3)
        marked = host.ask(1.2)
        check("ambiguous: the code is in the title within 1 s", marked and marked["query"]["title"].endswith(" #7Q"), marked)

        host.drain()
        host.invite()
        line = host.line()
        if not check("dials", line):
            return
        line.close()  # before it could register
        host.drain()
        host.invite()
        second = host.ask(4)
        check("a connection that failed counts: try is 2", second and second["query"]["try"] == "2", second)
        line = host.line()
        hello = line.register()
        params = hello.get("params", {})
        check("taketurn/register", hello.get("method") == "taketurn/register" and params.get("sessionId") == SESSION
              and params.get("token") == TOKEN and params.get("protocolVersion") == [1]
              and {"name", "version", "language"} <= set(params.get("application", {})), hello | {"params": "..."})
        time.sleep(0.2)
        host.drain()
        check("connected, it asks nothing more", host.ask(1.5) is None)
        answers(line)
        plays(line)
        lets_go(host, line)
        line = joins(host)
        if line:
            trips(host, line, started, dies)


def joins(host):
    host.drain()
    host.invite()
    asked, line = host.ask(4), host.line()
    if check("after the end of a connection it comes back within 3 s, with try 1 and a clean title",
             asked and line and asked["query"]["try"] == "1" and "#7Q" not in asked["query"]["title"], asked):
        line.register()
        return line
    return None


def answers(line):
    listed = line.ask("tools/list")["result"]["tools"]
    names = {tool["name"]: tool for tool in listed}
    check("tools/list has every tool", set(names) >= OURS, OURS - set(names))
    check("no reload", "reload" not in names)
    check("each has a description and a schema", all(isinstance(tool.get("description"), str) and tool["inputSchema"]["type"] == "object"
          and isinstance(tool["inputSchema"].get("properties"), dict) and isinstance(tool["inputSchema"].get("required"), list) for tool in listed), listed)
    check("resources/list is empty", line.ask("resources/list")["result"] == {"resources": []})
    check("a text id goes back as it came", line.ask("resources/list", number="a-1")["id"] == "a-1")
    line.say({"jsonrpc": "2.0", "method": "taketurn/hello"})  # a notification: no answer
    check("no answer to a message without an id", line.ask("resources/list")["result"] == {"resources": []})
    check("an unknown method: -32601", line.ask("no/such")["error"]["code"] == -32601)
    check("an unknown tool: -32601", line.ask("tools/call", {"name": "no_such", "arguments": {}})["error"]["code"] == -32601)
    wrong = line.ask("tools/call", {"name": "move", "arguments": {"x": "left"}})
    check("a wrong argument: -32602 with its name", wrong.get("error", {}).get("code") == -32602 and re.search(r"\bx\b", wrong["error"]["message"]), wrong)
    check("a call with no arguments at all", "structuredContent" in line.ask("tools/call", {"name": "get_state"})["result"])
    whole = line.ask("tools/call", {"name": "get_state", "arguments": {}})["result"]
    check("content, structuredContent, isError", whole["isError"] is False and whole["content"][0]["type"] == "text"
          and json.loads(whole["content"][0]["text"]).keys() == whole["structuredContent"].keys(), whole)
    told = line.call("describe")
    check("describe", told["name"] == "Hop" and told["version"] and isinstance(told["about"], dict) and {"move", "jump", "trip"} <= set(told["actions"])
          and "reset" in told["tools"] and told["profile"] == ["taketurn.readiness", "taketurn.state", "taketurn.reset"], told)
    check("describe gives each action about and args with their defaults", told["actions"]["jump"]["args"]["seconds"]["default"] == 0.1
          and told["actions"]["move"]["args"]["x"]["type"] == "number" and told["actions"]["move"]["about"], told["actions"])
    check("set_acts", line.call("set_acts", acts="keys") == {"acts": "keys"})
    check("set_acts refuses another word", "error" in line.ask("tools/call", {"name": "set_acts", "arguments": {"acts": "feet"}}))
    check("taketurn.readiness", line.call("taketurn.readiness").get("ready") is True)
    state = line.call("taketurn.state")["state"]
    check("taketurn.state is the state", {"player", "time", "over", "won", "crash"} <= set(state) and state["crash"] is None, state)
    check("taketurn.reset", line.call("taketurn.reset", within=15) == {"reset": True})


def plays(line):
    line.call("reset", within=15, seed=3)
    now = line.state()
    check("the first state after a reset is the new run", now["time"] < 0.5 and not now["over"] and now["passed"] == 0, now)
    check("the player stands at the start", abs(now["player"]["x"] - 200) < 1 and abs(now["player"]["z"] - 420) < 1, now)
    line.call("reset", within=15, seed=4)
    other = line.state()["gaps"]
    line.call("reset", within=15, seed=3)
    check("the same seed makes the same run, another one another", line.state()["gaps"] == now["gaps"] != other and len(other) == 8, other)
    line.call("move", x=1)
    far = line.until(lambda s: s["player"]["x"] > 260)
    check("move holds", far["player"]["x"] > 260, far)
    line.call("move")
    time.sleep(0.05)
    stood, later = line.state(), (time.sleep(0.3), line.state())[1]
    check("move 0 stops", abs(stood["player"]["x"] - later["player"]["x"]) < 1 and later["time"] > stood["time"], (stood, later))
    began = time.monotonic()
    line.call("jump")
    line.call("jump")
    check("a jump answers at once and does not wait for its end", time.monotonic() - began < 0.1, time.monotonic() - began)
    air = line.until(lambda s: s["player"]["z"] < 400, 1)
    check("jump", air["player"]["z"] < 400, air)
    line.call("reset", within=15, seed=3)
    line.call("move", x=1)
    line.until(lambda s: s["player"]["x"] > 220)
    line.call("reset", within=15, seed=3)
    time.sleep(0.3)
    check("a reset lets go", abs(line.state()["player"]["x"] - 200) < 1, line.state())

    line.call("reset", within=15, seed=5)
    lost = line.until(lambda s: s["over"], 12)
    check("standing still loses, by a spike", lost["over"] and not lost["won"] and lost["killedBy"] == "spike", lost)
    line.call("reset", within=15, seed=5)
    end, now = time.monotonic() + 40, line.state()
    while not now["over"] and time.monotonic() < end:
        if now["spike"] is not None and 0 < now["spike"] < 110:
            line.call("jump")
        time.sleep(0.005)
        now = line.state()
    check("a rule of one line wins", now["won"] and now["passed"] == 8 and now["killedBy"] is None, now)

    line.call("reset", within=15)
    took = []
    for _ in range(200):
        began = time.perf_counter()
        line.state()
        took.append((time.perf_counter() - began) * 1000)
    print(f"     200 reads: middle {statistics.median(took):.2f} ms, slowest {max(took):.1f}", flush=True)
    check("a read takes a frame at most", statistics.median(took) < 20, statistics.median(took))


def lets_go(host, line):
    """The socket ends while the player walks."""
    line.call("reset", within=15, seed=3)
    line.call("move", x=1)
    line.close()
    time.sleep(0.4)
    line = joins(host)
    if line:
        one = line.state()["player"]["x"]
        time.sleep(0.3)
        check("the end of a connection lets go", line.state()["player"]["x"] == one, one)
        line.close()


def trips(host, line, started, dies):
    line.call("reset", within=15)
    check("crash is null before", line.state()["crash"] is None)
    try:
        line.call("trip")
        now = line.until(lambda s: s["crash"], 2)
    except (ConnectionClosed, TimeoutError, OSError) as error:
        check("a crash is told", False, f"the connection ended first: {error}")
        return
    crash = now["crash"] or {}
    check("a crash is told, with its file and line", crash.get("message") and re.fullmatch(r"[^/\\]+\.\w+:\d+", str(crash.get("where")))
          and {"step", "t"} <= set(crash), now)
    if dies:
        try:
            started.wait(4)
        except subprocess.TimeoutExpired:
            pass
        check("then the program ends", started.poll() is not None)
        return
    line.call("reset", within=15)
    check("reset clears it, and the game plays on", line.until(lambda s: s["time"] > 0.1, 2)["crash"] is None, line.state())
    line.close()
    host.drain()
    host.answers.put((409, {"error": "replaced"}))
    host.ask(4)
    check("replaced: it asks no more, and the game plays on", host.ask(3) is None and started.poll() is None)


def given_address(command, host):
    """The library's own way: the address is in the environment."""
    with game([*command, "?taketurn=1"], TAKETURN_TTIC_URL=host.url, TAKETURN_TTIC_SESSION=SESSION, TAKETURN_TTIC_TOKEN=TOKEN,
              TAKETURN_PORT=str(host.port)):
        line = host.line(20)
        if check("with TAKETURN_TTIC_URL it dials that", line):
            line.register()
            check("and answers", "player" in line.state())
            check("and does not ask /connect", host.asked.empty())
            line.close()
    # Before the @ is a name and a password, not the address. This one leads elsewhere, so nobody may come.
    trick = host.url.replace("ws://", "ws://127.0.0.1:80@").replace("@127.0.0.1", "@localhost")
    with game([*command, "?taketurn=1"], TAKETURN_TTIC_URL=trick, TAKETURN_TTIC_SESSION=SESSION, TAKETURN_TTIC_TOKEN=TOKEN,
              TAKETURN_PORT=str(host.port)):
        check("an address that only looks like this computer's is not dialed", host.line(4) is None)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dies", action="store_true")
    parser.add_argument("--quiet-seconds", type=float, default=3)
    parser.add_argument("command", nargs="+")
    given = parser.parse_args()
    began = time.monotonic()
    for part in (lambda: silent(given.command, Host(), given.quiet_seconds), lambda: finds(given.command, Host(), given.dies),
                 lambda: given_address(given.command, Host())):
        try:
            part()
        except Exception as error:  # a check that could not even be made
            check(f"no surprise: {type(error).__name__}", False, error)
    print(f"{len(passed)} passed, {len(failed)} failed, {time.monotonic() - began:.0f} s")
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
