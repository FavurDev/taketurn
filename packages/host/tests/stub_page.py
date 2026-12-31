"""A page with no browser: it asks /connect, dials and answers, as taketurn-endpoint.js does."""

import json
import threading
import time
import urllib.error
import urllib.request
import uuid
from urllib.parse import urlencode

from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect

LOCAL = "http://localhost:5173"
PUBLIC = "https://taketurn.favur.dev"

ACTIONS = {
    "move": {"about": "Walk", "args": {"x": {"type": "number"}, "z": {"type": "number"}},
             "example": {"x": 1, "z": 0}},
    "dash": {"about": "Leap", "args": {}},
    "strike": {"about": "Hit", "args": {}},
}


def ask(port, page, attempt=1, origin=LOCAL, title="Stub", method="GET", headers=None, **query):
    """One /connect. Answers the status, the body and the headers."""
    query = urlencode({"name": "Stub", "title": title, "page": page, "try": attempt, **query})
    sent = {**({"Origin": origin} if origin else {}), **(headers or {})}
    request = urllib.request.Request(f"http://127.0.0.1:{port}/connect?{query}", headers=sent, method=method)
    try:
        with urllib.request.urlopen(request, timeout=20) as answer:
            return answer.status, json.loads(answer.read() or "{}"), answer.headers
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or "{}"), error.headers


class StubPage:
    """One page load.

    drop: how many sockets it drops before it registers. mute: it dials and never registers.
    stuck: Chrome's prompt holds it, so its next ask says waiting=prompt. slow: seconds before it registers.
    busy: seconds before its first answer. broken: a tool that fails.
    """

    @property
    def actions(self):
        return ACTIONS

    def __init__(self, port, drop=0, mute=False, stuck=False, origin=LOCAL, title="Stub", own_reset=True,
                 slow=0, busy=0, broken=None, agent=None, pid=None, offers=None):
        self.port, self.drop, self.mute, self.stuck = port, drop, mute, stuck
        self.origin, self.title, self.own_reset = origin, title, own_reset
        self.slow, self.busy, self.broken = slow, busy, broken
        self.headers = {"User-Agent": agent} if agent else None
        self.pid = {"pid": pid} if pid else {}
        self.offers, self.read = offers or {}, []  # its resources: a text for each name, or an error. And which were read
        self.id = uuid.uuid4().hex[:8]
        self.answers, self.calls = [], []
        self.sessions, self.tokens = [], []
        self.socket = None
        self.registered = threading.Event()
        self.replaced = self.open = False
        self.x, self.speed, self.still, self.born = 0.0, 0.0, False, time.monotonic()
        self.over = False
        self.thread = threading.Thread(target=self._live, daemon=True)
        self.thread.start()

    def close(self):
        self.over = True
        self.hang_up()
        self.thread.join(5)

    def hang_up(self):
        if self.socket:
            self.socket.close()

    def _live(self):
        attempt, code, waiting = 1, "", {}
        while not self.over:
            try:
                status, body, _ = ask(self.port, self.id, attempt, self.origin, self.title + code,
                                      headers=self.headers, **self.pid, **waiting)
            except OSError:
                time.sleep(0.05)  # no host yet
                continue
            self.answers.append((status, body.get("error")))
            if body.get("error") == "replaced":
                self.replaced = True
                return
            if body.get("error") == "ambiguous":
                code = " " + body["code"]
            if "url" not in body:
                time.sleep(0.05)
                continue
            self.sessions.append(body["session"])
            self.tokens.append(body["token"])
            stuck = self.stuck
            served = self._dial(body, stuck)
            waiting = {"waiting": "prompt"} if stuck else {}
            attempt = 1 if served else attempt if stuck else min(attempt + 1, 3)
            time.sleep(0.05)

    def _dial(self, answer, stuck):
        with connect(answer["url"]) as socket:
            self.socket = socket
            if self.drop:
                self.drop -= 1
                return False
            if self.mute or stuck:
                time.sleep(0.2)
                return False
            time.sleep(self.slow)
            socket.send(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "taketurn/register", "params": {
                "sessionId": answer["session"], "token": answer["token"], "protocolVersion": [1],
                "application": {"name": "Stub"}}}))
            try:
                for text in socket:
                    message = json.loads(text)
                    if "method" in message:
                        time.sleep(self.busy)
                        self.busy = 0
                        socket.send(json.dumps({"jsonrpc": "2.0", "id": message["id"], **self._answer(message)}))
                        if self.calls[-1:] == ["reset"] and not self.own_reset:
                            self.over = True  # the page reloads: this one is gone
                            return True
                    elif message.get("result", {}).get("status") == "registered":
                        self.registered.set()
            except ConnectionClosed:
                pass
            return self.registered.is_set()

    def _answer(self, message):
        if message["method"] == "tools/list":
            names = [*self.actions, "get_state", "describe", "set_acts", "reset", "taketurn.readiness"]
            return {"result": {"tools": [{"name": n, "inputSchema": {"type": "object"}} for n in names]}}
        if message["method"] != "tools/call":
            return self._offer(message)
        name, args = message["params"]["name"], message["params"].get("arguments", {})
        self.calls.append(name)
        if name == self.broken:
            return {"result": {"content": [{"type": "text", "text": "about is not defined"}],
                               "structuredContent": {}, "isError": True}}
        if name == "move":
            for key in ("x", "z"):
                if key not in args:
                    return {"error": {"code": -32602, "message": f"Invalid params: missing '{key}'"}}
            self.speed = args["x"]
        if name == "dash":
            words = "Dash is not ready. Ready in 0.7 s"
            return {"result": {"content": [{"type": "text", "text": words}],
                               "structuredContent": {"error": words}, "isError": True}}
        if name not in self.actions and name not in ("get_state", "describe", "set_acts", "reset", "taketurn.readiness"):
            return {"error": {"code": -32601, "message": f"Tool not found: {name}"}}
        body = {
            "get_state": self._state, "describe": lambda: {"name": "Stub", "actions": self.actions},
            "reset": lambda: {} if self.own_reset else {"reloading": True},
            "taketurn.readiness": lambda: {"ready": True},
        }.get(name, dict)()
        return {"result": {"content": [{"type": "text", "text": json.dumps(body)}],
                           "structuredContent": body, "isError": False}}

    def _offer(self, message):
        if message["method"] == "resources/list":
            return {"result": {"resources": [{"uri": uri, "name": uri} for uri in self.offers]}}
        self.read.append(uri := message["params"]["uri"])
        said = self.offers[uri]
        return said if isinstance(said, dict) else {"result": {"contents": [{"uri": uri, "text": said}]}}

    def _state(self):
        if not self.still:
            self.x += 0.1 * self.speed
        return {"time": round(time.monotonic() - self.born, 3), "player": {"x": self.x, "z": 0, "health": 80},
                "packs": [{"x": 3, "z": 4}], "won": False, "input": {}, "crash": None}
