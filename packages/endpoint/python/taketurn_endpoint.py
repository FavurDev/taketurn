# TakeTurn endpoint 1.0.0 for Python and Pygame. MIT license. Does nothing unless the game is started with ?taketurn=1.
"""Lets TakeTurn (https://github.com/FavurDev/taketurn) read your running game and act in it. Put this file beside your game.

    import taketurn_endpoint as taketurn

    def see():                       # what a good player looks at
        return {"player": player.pos, "score": score, "over": over}

    def reset(seed: int = 1):
        "A new run. The same seed gives the same run"
        random.seed(seed)
        new_game()

    taketurn.connect("My Game", see, about={"player": "z is the height on screen"},
        actions={"move": taketurn.stick(pygame.K_LEFT, pygame.K_RIGHT), "jump": taketurn.button(pygame.K_SPACE, "Jump")},
        tools={"reset": reset})
    while running:
        for event in pygame.event.get(): ...
        keys = taketurn.pressed()    # in place of pygame.key.get_pressed()
        taketurn.frame()             # once a frame

Why pressed(): stick() and button() post KEYDOWN and KEYUP, but Pygame has no way to change what pygame.key.get_pressed()
says. pressed() is that, and the keys held here too. A game that reads only events needs no change.

An action is a function: its text, its arguments and their defaults are shown to the player. If it has a yield in it, each
yield waits for the next frame, so a reset can take many. When it cannot be done, it answers {"error": "why"}.
If your game catches its own errors, call taketurn.crashed(error) there. The others are found without it.
arcade, pyglet, Ursina, Panda3D: write actions as functions of your own, call frame() in your update, and connect with the
title of your window as the name. When a reset or the end of the connection must let go, your action named "move" is called
with its defaults, so let them mean "stand still". Python 3.9 or newer. It talks to 127.0.0.1 only, and only answers what it is asked.
"""

import base64
import dataclasses
import enum
import http.client
import inspect
import json
import math
import os
import socket
import sys
import threading
import time
import traceback
from collections import deque
from types import SimpleNamespace
from urllib.parse import urlencode, urlsplit

HOST = "127.0.0.1"
PORTS = range(47800, 47810)  # taketurn-host listens on the first free one of these
WAIT = 5  # seconds that one step of connecting may take
LONGEST = 1 << 22  # bytes in one message
_game = None
_held = {}  # key: when it comes up


def connect(name, state, version="1.0.0", about=None, actions=None, tools=None):
    """Start, if the game was started for TakeTurn. about says what the values of the state mean. tools are for a tester."""
    global _game
    if _game is None and ("?taketurn=1" in sys.argv[1:] or "TAKETURN_TTIC_URL" in os.environ):
        _game = _Game(name, state, version, about or {}, actions or {}, tools or {})


def frame():
    """Once a frame: runs what was asked, looks at the state, then answers."""
    if _game:
        _game.frame()


def crashed(error):
    """For a game that catches its own errors: tell this one."""
    if _game:
        _game.crashed(error)


def pressed():
    """pygame.key.get_pressed(), and the keys that stick() and button() hold."""
    real = sys.modules["pygame"].key.get_pressed()
    return _Keys(real) if _game else real


def stick(left, right, up=None, down=None):
    """Walking, by the keys of your game. up and down are for a game seen from above: z grows down the screen."""
    def run(x, z=0):
        for key, on in ((left, x < 0), (right, x > 0), (up, z < 0), (down, z > 0)):
            if key is not None:
                _hold(key, on, math.inf)
    number = {"type": "number", "default": 0}
    return {"about": "Walk. Holds until changed. 0 stops. A key has no half speed", "example": {"x": 1}, "run": run,
            "args": {"x": number} if up is None else {"x": number, "z": number}}


def button(key, about, seconds=0.1):
    """One press of a key. seconds: how long it stays down, when a rule does not say."""
    def run(seconds):
        if key not in _held:  # asked again while it is down: it is the same press
            _hold(key, True, time.monotonic() + seconds)
    return {"about": about, "args": {"seconds": {"type": "number", "default": seconds, "minimum": 0.02, "maximum": 10}}, "run": run}


class _Keys:
    __iter__ = None  # as in Pygame, a key is looked up and the list is not walked

    def __init__(self, real):
        self.real = real

    def __getitem__(self, key):
        return key in _held or self.real[key]


def _hold(key, down, until=0.0):
    if down != (key in _held):
        pygame = sys.modules["pygame"]
        letter = chr(key) if 32 <= key < 127 else ""
        pygame.event.post(pygame.event.Event(pygame.KEYDOWN if down else pygame.KEYUP, key=key, mod=0, unicode=letter, scancode=0))
    _held.pop(key, None)
    if down:
        _held[key] = until


class _Game:
    def __init__(self, name, state, version, about, actions, tools):
        self.name, self.state, self.version = name, state, version
        actions = {key: _tool(one) for key, one in actions.items()}
        tools = {key: _tool(one) for key, one in {"reset": NO_RESET, **tools}.items()}
        self.reset_tool = tools["reset"]
        self.description = _plain({
            "name": name, "version": version, "about": about, "profile": ["taketurn.readiness", "taketurn.state", "taketurn.reset"],
            **{word: {key: {part: one[part] for part in one if part != "run"} for key, one in some.items()}
               for word, some in (("actions", actions), ("tools", tools))},
            "notes": ["State moves between two reads unless the game is paused or over."]})
        # These need nothing but the last frame's copy, so the socket's thread answers them.
        def look():
            return {**(self.now or {}), "crash": self.crash}
        self.quick = {
            "get_state": _tool(look, "The game now. describe explains it"),
            "describe": _tool(lambda: self.description, "What each value and action means"),
            "set_acts": {"about": "Who presses", "args": {"acts": {"type": "string", "enum": ["driver", "keys", "both"]}},
                         "run": lambda acts: {"acts": acts}},
            "taketurn.state": _tool(lambda: {"state": look()}, "get_state, under state")}
        self.all = {**tools, **actions, **self.quick, "reset": {**self.reset_tool, "run": self.reset},
                    "taketurn.reset": _tool(self.reset_by_seed, "reset, by seed"),
                    "taketurn.readiness": _tool(lambda: {"ready": True}, "Can it take a reset?")}  # answered in a frame, so it can
        self.now = self.crash = None  # the last frame's copy of the state, and the first error
        self.told = threading.Event()  # a get_state has read the crash
        self.waiting = deque()  # calls that wait for a frame, in order
        self.line = None  # the connection, once registered
        self.moved = self.ended = False  # move was asked for. A connection ended, and its keys are still down
        self.title, self.mark, self.marked = None, "", ""
        self.hook, sys.excepthook = sys.excepthook, self.uncaught
        hook = threading.excepthook
        threading.excepthook = lambda one: (one.exc_type is SystemExit or self.crashed(one.exc_value), hook(one))
        threading.Thread(target=self.serve, name="TakeTurn", daemon=True).start()

    def frame(self):  # from here to show_title: the game's thread
        self.show_title()
        for key in [key for key, until in _held.items() if time.monotonic() >= until]:
            _hold(key, False)
        if self.ended:
            self.ended = False
            self.let_go()
        done, busy = [], False
        for call in tuple(self.waiting):
            busy = call.in_frame and not self.run(call)
            if busy:
                break
            done.append(call)
        if self.line and (done or not busy):  # in the middle of a long reset there may be nothing to look at
            try:
                self.now = {**_plain(self.state())}
            except Exception as error:
                if not self.crash:
                    traceback.print_exc()
                self.now = self.now or {}
                self.crashed(error)
        for call in done:  # after the copy, so that a read after this answer sees what the call did
            self.answer(call)
            self.waiting.popleft()

    def run(self, call):
        """One frame's worth of a call. True when it is finished."""
        if call.line.closed and not call.work:
            return True  # nobody waits for it
        self.moved = self.moved or call.name == "move"
        call.work = call.work or _steps(self.all[call.name]["run"], call.args)
        try:
            next(call.work)
            return False
        except StopIteration as end:
            call.body = end.value
        except Exception as error:
            traceback.print_exc()
            call.body = {"error": f"{type(error).__name__}: {error}, at {_where(error)}"}
        return True

    def let_go(self):
        for key in list(_held):
            _hold(key, False)
        if self.moved:
            self.moved = False
            try:
                self.all["move"]["run"](**_check(self.all["move"]["args"], {})[0])
            except Exception:
                traceback.print_exc()

    def reset(self, **args):
        self.let_go()
        answer = yield from _steps(self.reset_tool["run"], args)
        self.crash = None
        return answer

    def reset_by_seed(self, seed: int = 0):
        args, wrong = _check(self.reset_tool["args"], {"seed": seed})
        answer = {"error": wrong} if wrong else (yield from self.reset(**args))
        return answer if isinstance(answer, dict) and "error" in answer else {"reset": True}

    def crashed(self, error):
        """The first error wins. Later ones are counted."""
        self.told.clear()
        now = self.now or {}
        self.crash = {**self.crash, "more": self.crash.get("more", 0) + 1} if self.crash else {
            "message": f"{type(error).__name__}: {error}", "where": _where(error), "step": now.get("step"), "t": now.get("time")}

    def uncaught(self, kind, error, trace):
        """This error ends the program. The end waits until it was read, one second at most."""
        line, until = self.line, time.monotonic() + 1
        if issubclass(kind, Exception):  # Ctrl+C is not a crash
            self.crashed(error)
        self.hook(kind, error, trace)
        while self.crash and line and not (line.closed or self.told.is_set()) and time.monotonic() < until:
            while self.waiting:  # no frame will come to answer these
                call = self.waiting.popleft()
                call.body = {"error": "the game ended with an error"}
                self.answer(call)
            self.told.wait(0.01)

    def show_title(self):
        """The window's title, with the host's mark at its end while two windows have the same one."""
        pygame = sys.modules.get("pygame")
        caption = pygame.display.get_caption() if pygame else ()
        title = caption[0] if caption else self.name
        if self.marked and title.endswith(self.marked):
            title = title[:-len(self.marked)]
        self.marked, self.title = self.mark, title + self.mark
        if caption and caption[0] != self.title:
            pygame.display.set_caption(self.title)

    def serve(self):  # from here on: the socket's thread
        if "TAKETURN_TTIC_URL" in os.environ:  # the TakeTurn library says where to connect in this way
            self.talk({key.lower(): os.environ.get("TAKETURN_TTIC_" + key) for key in ("URL", "SESSION", "TOKEN")})
            return
        while self.title is None:  # only the game's thread may ask for the window's title, so the first frame comes first
            time.sleep(0.05)
        page, tries = os.urandom(8).hex(), 1
        while True:
            found = _find_host({"name": self.name, "title": self.title, "page": page, "try": tries, "pid": os.getpid()})
            pause = 1
            if found.get("error") == "replaced":
                return  # a newer window of the game has the connection
            if found.get("error") == "ambiguous":  # two windows have the same title, so the host asks for a mark in ours
                self.mark, pause = f" {found.get('code')}", 0.25
            if "url" in found:
                how = self.talk(found)
                if how == "refused":
                    return
                pause = 2 if how == "failed" and tries == 3 else 0.25
                tries = 1 if how == "served" else min(tries + 1, 3)
            time.sleep(pause)

    def talk(self, found):
        """One connection, from dialing to its end: "served", "failed" or "refused"."""
        line = None
        try:
            line = _Line(found["url"])
            line.send({"id": 1, "method": "taketurn/register", "params": {
                "sessionId": found["session"], "token": found["token"], "protocolVersion": [1],
                "application": {"name": self.name, "version": self.version, "language": "python"}}})
            while True:
                message = line.receive()
                if "method" in message:
                    if message.get("id") is not None:
                        self.asked(line, message)
                elif not self.line:
                    if (message.get("result") or {}).get("status") != "registered":
                        error = message.get("error") or {}
                        print(f"TakeTurn: the host refused this game: {error}", file=sys.stderr)
                        return "refused" if error.get("code") == -32600 else "failed"
                    line.socket.settimeout(None)  # from here on, silence is no trouble
                    self.mark, self.now, self.line = "", None, line
        except (OSError, KeyError, ValueError):
            return "served" if self.line else "failed"
        finally:
            if line:
                line.close()
            self.line, self.ended = None, True

    def asked(self, line, message):
        method, params = message["method"], message.get("params") or {}
        # reply: what goes back when no tool has to run. work: the tool while it runs. body: what it answered.
        call = SimpleNamespace(line=line, number=message["id"], name="", args={}, in_frame=False, reply=None, work=None, body=None)
        if method == "tools/list":
            call.reply = {"result": {"tools": [{"name": key, "description": one["about"], "inputSchema": {
                "type": "object", "properties": one["args"], "required": [arg for arg in one["args"] if "default" not in one["args"][arg]]}}
                for key, one in self.all.items()]}}
        elif method == "resources/list":
            call.reply = {"result": {"resources": []}}
        elif method != "tools/call":
            call.reply = {"error": {"code": -32601, "message": f"Method not found: {method}"}}
        elif params.get("name") not in self.all:
            call.reply = {"error": {"code": -32601, "message": f"Tool not found: {params.get('name')}"}}
        else:
            call.name = params["name"]
            call.args, wrong = _check(self.all[call.name]["args"], params.get("arguments") or {})
            if wrong:
                call.reply = {"error": {"code": -32602, "message": f"Invalid params: {wrong}"}}
            call.in_frame = not wrong and call.name not in self.quick
        # Answers go out in order. A call that waits for its frame makes the ones after it wait.
        if self.waiting or call.in_frame or self.now is None:
            self.waiting.append(call)
        else:
            self.answer(call)

    def answer(self, call):
        crash, reply = self.crash, call.reply
        if reply is None:
            body = call.body if call.in_frame else self.all[call.name]["run"](**call.args)
            body = {} if body is None else body if isinstance(body, dict) else {"value": body}
            text = str(body["error"]) if "error" in body else json.dumps(body, separators=(",", ":"))
            reply = {"result": {"content": [{"type": "text", "text": text}], "structuredContent": body, "isError": "error" in body}}
        try:
            call.line.send({"id": call.number, **reply})
        except OSError:
            call.line.close()  # its reader finds the end, and the game plays on
        if crash and call.name in ("get_state", "taketurn.state"):
            self.told.set()


KINDS = {"number": (int, float), "integer": int, "string": str, "boolean": bool, "array": list, "object": dict}
HINTS = {"float": "number", "int": "integer", "str": "string", "bool": "boolean", "list": "array", "dict": "object"}
NO_RESET = {"about": "Start a new run. This game has not said how yet",
            "run": lambda: {"error": "no reset yet: give connect() tools={'reset': your function}"}}


def _tool(given, about=""):
    """A function, or {"about", "args": {name: type or JSON schema}, "run"}, as one shape."""
    if isinstance(given, dict):
        args = {key: {"type": one} if isinstance(one, str) else one for key, one in given.get("args", {}).items()}
        return {"about": about, **given, "args": args}
    args = {}
    for key, one in inspect.signature(given).parameters.items():
        # f(speed=1) may be asked for 1.5, so only a hint says "whole numbers"
        usual = "float" if type(one.default) is int else type(one.default).__name__
        kind = HINTS.get(getattr(one.annotation, "__name__", one.annotation)) or HINTS.get(usual)
        args[key] = {**({"type": kind} if kind else {}), **({} if one.default is one.empty else {"default": one.default})}
    return {"about": about or inspect.getdoc(given) or "", "args": args, "run": given}


def _steps(run, args):
    """A tool as a generator, with or without a yield of its own."""
    answer = run(**args)
    return _plain((yield from answer) if inspect.isgenerator(answer) else answer)


def _check(schemas, given):
    """The arguments with their defaults, and what is wrong with them, or ""."""
    args = {}
    for key, schema in schemas.items():
        if key not in given:
            if "default" not in schema:
                return args, f"missing '{key}'"
            args[key] = schema["default"]
            continue
        value, kind = given[key], schema.get("type")
        if kind == "integer" and isinstance(value, float) and value.is_integer():
            value = int(value)
        right = isinstance(value, KINDS.get(kind, object)) and (kind in ("boolean", None) or not isinstance(value, bool))
        wrong = (f"of type {kind}" if not right else
                 f"one of {', '.join(map(str, schema['enum']))}" if "enum" in schema and value not in schema["enum"] else
                 f"{schema['minimum']} or more" if "minimum" in schema and value < schema["minimum"] else
                 f"{schema['maximum']} or less" if "maximum" in schema and value > schema["maximum"] else "")
        if wrong:
            return args, f"'{key}' must be {wrong}"
        args[key] = value
    return args, ""


def _plain(value):
    """A game's own values, as JSON has them. A vector is told as x and z, a rectangle with w and h too."""
    if isinstance(value, enum.Enum):
        return value.value if isinstance(value.value, str) else value.name
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return round(value, 4) if math.isfinite(value) else None
    if isinstance(value, dict):
        return {str(key): _plain(one) for key, one in value.items()}
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {one.name: _plain(getattr(value, one.name)) for one in dataclasses.fields(value)}
    if hasattr(value, "x") and hasattr(value, "y"):
        names = "xyz" if hasattr(value, "z") else "xywh" if hasattr(value, "w") and hasattr(value, "h") else "xy"
        return {"z" if name == "y" and names != "xyz" else name: _plain(getattr(value, name)) for name in names}
    if isinstance(value, (list, tuple, set, frozenset, deque)):
        return [_plain(one) for one in value]
    return str(value)


def _where(error):
    """file.py:88, the last line of the game's own files."""
    frames = traceback.extract_tb(error.__traceback__)
    others = (__file__, os.path.dirname(os.__file__), "<")
    own = [one for one in frames if not one.filename.startswith(others) and "site-packages" not in one.filename]
    last = (own or frames or [None])[-1]
    return last and f"{os.path.basename(last.filename)}:{last.lineno}"


def _find_host(query):
    """What the first port says that answers with url or error, or {}."""
    given = os.environ.get("TAKETURN_PORT")
    for port in [int(given)] if given else PORTS:
        web = http.client.HTTPConnection(HOST, port, timeout=0.1)
        try:
            web.connect()  # Windows takes two seconds to say that a port is closed. An open one answers at once
            web.sock.settimeout(2 * WAIT)
            web.request("GET", "/connect?" + urlencode(query), headers={"Origin": "http://" + HOST})
            found = json.loads(web.getresponse().read(LONGEST))
            if isinstance(found, dict) and ("url" in found or "error" in found):
                return found
        except (OSError, ValueError, http.client.HTTPException):
            pass
        finally:
            web.close()
    return {}


class _Line:
    """A WebSocket to this computer. Any trouble is an OSError or a ValueError."""

    def __init__(self, url):
        parts = urlsplit(url)
        if parts.scheme != "ws" or parts.hostname != HOST or not parts.port:
            raise ValueError("not an address on this computer")
        self.closed, self.lock = False, threading.Lock()
        self.socket = socket.create_connection((HOST, parts.port), WAIT)
        self.socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.file = self.socket.makefile("rb")
        path = (parts.path or "/") + ("?" + parts.query if parts.query else "")
        self.socket.sendall((
            f"GET {path} HTTP/1.1\r\nHost: {HOST}:{parts.port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {base64.b64encode(os.urandom(16)).decode()}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        if b" 101 " not in self.file.readline(LONGEST):
            raise ValueError("not a WebSocket")
        while self.file.readline(LONGEST).strip():
            pass

    def read(self, count):
        data = self.file.read(count)
        if len(data) < count:
            raise OSError("the connection ended")
        return data

    def receive(self):
        """The next message."""
        whole, last = b"", False
        while not last:
            first, size = self.read(2)
            if size > 125:
                size = int.from_bytes(self.read(2 if size == 126 else 8), "big")
            if size + len(whole) > LONGEST:
                raise ValueError("a long message")
            data, kind = self.read(size), first & 15
            if kind == 8:
                raise OSError("the host closed the connection")
            if kind == 9:  # a ping
                self.send(data, 10)
            if kind < 3:  # text, or more of it
                whole, last = whole + data, first & 128
        return json.loads(whole)

    def send(self, message, kind=1):
        data = message if isinstance(message, bytes) else json.dumps(
            {"jsonrpc": "2.0", **message}, separators=(",", ":"), default=str).encode()
        size, mask = len(data), os.urandom(4)
        length = (bytes([128 | size]) if size < 126 else
                  b"\xfe" + size.to_bytes(2, "big") if size < 1 << 16 else b"\xff" + size.to_bytes(8, "big"))
        over = (mask * (size // 4 + 1))[:size]
        hidden = (int.from_bytes(data, "big") ^ int.from_bytes(over, "big")).to_bytes(size, "big")
        with self.lock:  # both threads send
            self.socket.sendall(bytes([128 | kind]) + length + mask + hidden)

    def close(self):
        if not self.closed:
            self.closed = True
            try:
                self.send(b"", 8)
                self.socket.shutdown(socket.SHUT_RDWR)  # this also wakes the thread that reads
            except OSError:
                pass
            self.socket.close()
