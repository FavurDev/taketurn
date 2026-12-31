"""A game that cannot open a socket: requests go into a text field that it made, and its answers come out as lines in the console.

protocol/field-link.md has the contract. This stands between the game and the library, and dials the library's listener as a page does.
So the rest of the host sees a game like any other. It knows nothing about any one game or site.

Whatever the page prints is a stranger's. A line counts only when it comes from the game's own frame, under the address that was opened.
"""

import json
import logging
import queue
import re
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol
from urllib.parse import urlsplit

from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

from taketurn_host.pipe import Gone, Refused
from taketurn_host.project import HostError

log = logging.getLogger("taketurn_host")

PREFIX = "taketurn/field/1 "
ANY = re.compile(r"taketurn/field/(\d{1,4}) ")  # a game that is newer than we are
MOST = 1024 * 1024  # bytes, one line or one request, as in TTIC
PAGE = re.compile(r"[A-Za-z0-9-]{8,64}")
READS = {"get_state", "describe", "taketurn.readiness", "taketurn.state"}  # they change nothing, so to ask twice does no harm
FOCUS = 0.8  # seconds to wait for the field to have the focus, before we say so. The library waits 1 s for an action
AGAIN = 1.0  # seconds without a "got", and then the same request goes in once more, under the same number
TRIES = 3
QUICK, MANY = 0.15, 7  # the same two for a field of the platform's. It is emptied a step late, and may take the next request with it
SOON = 0.05
STALE = 6.0  # the library waits for no read longer than 5 s
LONG = 2.0  # what is wrong for less than this may be a page that still loads
CLICK = 10.0  # after open, for the player to click on the game once. A frame may not take the focus by itself before that
NAME = "taketurn-field"

# Runs in a world of its own beside the game's code. To look and to insert is one step, so no click and no key can come between them.
# The browser inserts as if somebody typed, into what has the focus, and that is the field.
INSERT = """(text, name) => {
  const marks = ["name", "id", "data-taketurn-field", "aria-label", "placeholder"];
  const ours = (one) => (one.tagName === "TEXTAREA" || one.tagName === "INPUT" && one.type === "text")
    && !one.readOnly && !one.disabled && marks.some((mark) => one.getAttribute(mark) === name);
  let one = document.activeElement;
  while (one?.shadowRoot?.activeElement) one = one.shadowRoot.activeElement;
  if (!one || !ours(one)) return [...document.querySelectorAll("input, textarea")].some(ours) ? "elsewhere" : "none";
  if (!document.hasFocus()) return "elsewhere";
  one.select();
  document.execCommand("insertText", false, text);
  return one.value === "" || one.value === text ? "in" : "cut";
}"""


FOCUSED = "() => document.hasFocus()"  # true when it is in this frame or in one inside it


def origin(address: str) -> str:
    """The site of an address, in the form that a browser gives to it."""
    parts = urlsplit(address)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return ""
    place = parts.netloc.rpartition("@")[2].lower().removesuffix(":443" if parts.scheme == "https" else ":80")
    try:
        place = place if place.isascii() else place.encode("idna").decode()
    except UnicodeError:
        pass
    return f"{parts.scheme}://{place}"


@dataclass
class Sent:
    """One request of the library's, and what became of it."""

    n: int
    rpc: int
    method: str
    params: dict
    action: str | None  # an action and its arguments. None for a read
    began: float = field(default_factory=time.monotonic)
    due: float = 0  # when it goes in next
    tries: int = 0  # how often it went in. After the first it may have arrived
    got: bool = False
    answer: dict | None = None
    unsure: bool = False  # the library waited no longer, so whoever asked does not know how it went

    @property
    def name(self) -> str:
        return str(self.params.get("name", self.method)) if self.method == "tools/call" else self.method


def taken(home: str) -> HostError:
    return HostError(f"The saved browser for {home} is open already, in a window for signing in or with another taketurn-host. Two cannot "
                     "share one.", "close that window, or stop the other host with taketurn-host shutdown. Then the same once more")


class Eyes(Protocol):
    """How we look into the game's window and type into it. chrome.py and webview.py each have one. What they hear they hand to a Field,
    with the names that Chrome gives to its events. A session is a connection to the window, to a frame in it or to a worker."""

    program: object

    def look(self, session: str) -> None:
        """Hear a frame that has a process of its own, and what is in it."""

    def work(self, session: str, parent: str | None = None) -> None:
        """Hear a worker, and the workers that it starts."""

    def drop(self, session: str, parent: str | None) -> None:
        """Hear nothing of this one."""

    def leave(self, session: str | None) -> None:
        """Hear nothing at all, until the window shows the game's site again."""

    def title(self) -> str: ...

    def insert(self, session: str, frame: str, text: str) -> str:
        """Into the field that the game marked, when that has the focus: in, cut, elsewhere, none, held when nobody may play now, or bar when our own bar has the focus."""

    def type(self, its: list[tuple[str, str]], text: str) -> str:
        """As if typed, into what has the focus in one of these frames: in, elsewhere, held or bar."""

    def give_up(self) -> None:
        """The game's page went away, and a browser may never answer for it. An insert or a type that still waits ends now, with Gone."""

    def close(self) -> None: ...


class Field:
    """The way to one game's window, and it lives as long as that. begin: opens the window and gives the eyes for it."""

    def __init__(self, link, url: str, begin: Callable[["Field"], Eyes]):
        self.link, self.url, self.home = link, url, origin(url)
        self.lock = threading.RLock()
        self.there = False  # the window shows the address that was opened
        self.session: str | None = None  # set while we look into it, and that is only then
        self.frames: dict[str, tuple[str, str | None]] = {}  # each frame's address, and the frame it is in
        self.contexts: dict[tuple[str, int], str] = {}  # where a page's own code runs: which frame
        self.roots: dict[str, str] = {}  # each connection to a frame with a process of its own: that frame
        self.workers: dict[str, str] = {}  # each connection to a worker: the one to the frame that it works for
        self.game: Talk | None = None
        self.wrong: tuple[HostError, float] | None = None
        self.spoke = False  # a page of the game was there, allowed or not
        self.began = time.monotonic()
        self.ended = False
        self.eyes = begin(self)

    @property
    def program(self):
        return self.eyes.program

    def close(self) -> None:
        self.ended = True
        self.eyes.close()

    # What the eyes say. All of it runs on the one thread that reads

    def hear(self, method: str, params: dict, session: str) -> None:
        with self.lock:
            if handler := getattr(self, "_on_" + method.replace(".", "_"), None):
                handler(params, session)

    def shows(self, address: str) -> bool:
        """The window shows this now. True when it is the site that was opened, so that somebody may look."""
        self.there = origin(address) == self.home
        if not self.there:
            self.leave()
        if self.there or not origin(address):
            self.wrong = None
        else:
            self._say(HostError(
                f"The game's window went from {self.home} to {origin(address)}, so I do not look into it.",
                "if it asks you to sign in, do that in the window, and then taketurn-host state. If that page refuses this browser: "
                "taketurn-host open --sign-in. If the game moved there, open that address"))
        return self.there

    def looks(self, session: str, frame: str) -> None:
        """We are connected to the window. frame: its whole page."""
        self.session, self.roots[session] = session, frame
        self.eyes.look(session)

    def leave(self) -> None:
        """The window shows something else now, and that is none of our business."""
        self.there = False
        self.eyes.leave(self.session)
        self.session = None
        for all_ in (self.frames, self.contexts, self.roots, self.workers):
            all_.clear()
        self._game_left()

    def _on_Target_attachedToTarget(self, params: dict, session: str) -> None:
        its, info = params["sessionId"], params["targetInfo"]
        if info["type"] == "iframe":
            self.roots[its] = info["targetId"]
            self.eyes.look(its)
        elif info["type"] == "worker" and (owner := self.workers.get(session, session)) in self.roots:
            self.workers[its] = owner  # a platform may run the game's code in one, or in a worker of a worker
            self.eyes.work(its, session)
        else:
            self.eyes.drop(its, session)

    def _on_Target_detachedFromTarget(self, params: dict, _) -> None:
        gone = params["sessionId"]
        its = {gone, *(one for one, owner in self.workers.items() if owner == gone)}
        for one in its:
            self.workers.pop(one, None)
        self.roots.pop(gone, None)
        self._forget(lambda key: key[0] in its)

    def tree(self, tree: dict) -> None:
        """All frames of a page, as they are now."""
        with self.lock:
            self._frame(tree["frame"])
            for one in tree.get("childFrames", []):
                self.tree(one)

    def _frame(self, frame: dict) -> None:
        was = self.frames.get(frame["id"], ("", None))
        self.frames[frame["id"]] = frame["url"], frame.get("parentId") or was[1]

    def _on_Page_frameAttached(self, params: dict, _) -> None:
        self.frames[params["frameId"]] = self.frames.get(params["frameId"], ("", None))[0], params["parentFrameId"]

    def _on_Page_frameNavigated(self, params: dict, _) -> None:
        self._frame(params["frame"])

    def _on_Page_frameDetached(self, params: dict, _) -> None:
        if params.get("reason") != "swap":  # else it only moved to another process
            self.frames.pop(params["frameId"], None)

    def _on_Runtime_executionContextCreated(self, params: dict, session: str) -> None:
        one = params["context"]
        if session in self.workers:
            self.contexts[session, one["id"]] = self.roots[self.workers[session]]
        elif one.get("auxData", {}).get("isDefault"):
            self.contexts[session, one["id"]] = one["auxData"]["frameId"]

    def _on_Runtime_executionContextDestroyed(self, params: dict, session: str) -> None:
        self._forget(lambda key: key == (session, params["executionContextId"]))

    def _on_Runtime_executionContextsCleared(self, _, session: str) -> None:
        self._forget(lambda key: key[0] == session)

    def _forget(self, gone) -> None:
        for key in [key for key in self.contexts if gone(key)]:
            del self.contexts[key]
        if self.game and self.game.where not in self.contexts:
            self._game_left()

    def place(self, frame: str | None, deep: int = 0) -> str:
        """The site that a frame's page comes from. One with no address of its own was written by the frame around it."""
        address, parent = self.frames.get(frame, ("", None))
        if found := origin(address.removeprefix("blob:")):
            return found
        return self.place(parent, deep + 1) if parent and deep < 16 and address.startswith(("about:", "blob:")) else ""

    def _on_Runtime_consoleAPICalled(self, params: dict, session: str) -> None:
        args = params["args"]
        if len(args) != 1 or args[0].get("type") != "string" or not args[0]["value"].startswith("taketurn/field/"):
            return
        line, where = args[0]["value"], (session, params["executionContextId"])
        frame = self.contexts.get(where)
        place = self.place(frame)
        if frame is None or not place or not self.session or not self.there:
            return
        self.spoke = True
        if not self._allowed(place):
            return
        if self.game and self.game.where != where:
            log.info("field: a line from another frame")
            return
        if len(line) > MOST or len(line.encode("utf-8", "replace")) > MOST:
            log.warning("field: a line of more than %s bytes", MOST)
            return
        if not line.startswith(PREFIX):
            if found := ANY.match(line):
                self._say(HostError(f"The game speaks version {found[1]} of this link, and I speak version 1.", "a newer taketurn-host"))
            return
        try:
            said = json.loads(line[len(PREFIX):])
        except (ValueError, RecursionError):
            return
        if not isinstance(said, dict) or not isinstance(said.get("page"), str) or not PAGE.fullmatch(said["page"]):
            return
        if said.get("event") == "ready":
            if self.game and self.game.page == said["page"]:
                return self.game.told_focus(said.get("focus"))
            self._game_left()
            self.wrong = None
            self.game = Talk(self, said["page"], where, frame, place, said.get("focus"))
        elif self.game and self.game.page == said["page"]:
            if said.get("event") == "bye":
                self._game_left()
            elif said.get("event") == "focus":
                self.game.told_focus(said.get("on"))
            else:
                self.game.heard(said)

    def _allowed(self, place: str) -> bool:
        """The address that was opened, under the same rule as any page. A frame from another site only when a person allowed that site."""
        for one in (self.home, place):
            if not (self.link.allows(one) if one == self.home else self.link.lists(one)):
                if not self.game:  # any frame can print such a line, so it counts only while no game is there
                    self._say(HostError(f"{one} wants to connect.", f"taketurn-host allow {one}"))
                return False
        return True

    def _game_left(self) -> None:
        if self.game:
            self.game.left()
            self.game = None

    def closed(self, never_began: Callable[[], bool] = lambda: False) -> None:
        """The window is gone. never_began: true when it could not have its saved browser."""
        with self.lock:
            self._game_left()
            self.session, self.there = None, False
            if not self.ended:
                self.wrong = taken(self.home) if never_began() else HostError("The game's window is closed.", "taketurn-host open"), 0

    # For the rest of the host

    def _say(self, wrong: HostError, after: float = LONG) -> None:
        if not self.wrong or self.wrong[0].answer != wrong.answer:
            self.wrong = wrong, time.monotonic() + after

    def failure(self) -> HostError | None:
        """What a person has to do before this can go on, once it has lasted a while."""
        wrong = self.wrong
        if not wrong or time.monotonic() <= wrong[1]:
            return None
        said = wrong[0].answer  # a new one each time, because who reports it writes more into it
        return HostError(said["error"], said["try"], said["code"])

    def silent(self) -> HostError:
        return HostError("The game's window is open, and nothing in its page said that it is ready. It may still be loading or ask you to sign in, or it "
                         "may not have taketurn-field.js yet.", "look at the game's window. Once the game is there: taketurn-host state. If a page refuses to sign you in: "
                         "taketurn-host open --sign-in")

    def gave_up(self, name: str, args: dict) -> None:
        """The library waited no longer for this call. The game may have done it, so the same once more is the same request."""
        if game := self.game:
            game.gave_up(name, args)


class Talk:
    """One load of the game's page: it dials the library, and carries what each side says to the other."""

    def __init__(self, way: Field, page: str, where: tuple[str, int], frame: str, place: str, focus: object = None):
        self.way, self.page, self.where, self.frame, self.place = way, page, where, frame, place
        self.session = way.workers.get(where[0], where[0])  # the one to its frame
        # The game's platform made the field, so nothing in the page marks it. Only the game knows when that one has the focus
        self.made_for_it, self.focused = type(focus) is bool or where[0] in way.workers, focus is True
        self.inbox: queue.Queue = queue.Queue()
        self.gone = threading.Event()
        self.n = 0
        self.now: Sent | None = None
        self.last: Sent | None = None  # the last action
        self.socket = None
        threading.Thread(target=self._live, daemon=True, name="field").start()

    # From the thread that reads the window

    def heard(self, said: dict) -> None:
        """An answer, or that a request came. Anything that nobody waits for is dropped here, so the page cannot fill our memory."""
        n = said.get("id")
        one = next((one for one in (self.now, self.last) if one and type(n) is int and one.n == n and one.tries), None)
        if not one or one.answer:
            return
        if said.get("got") is True:
            one.got = True
        elif isinstance(answer := said.get("answer"), dict):
            kind = next((key for key in ("result", "error") if isinstance(answer.get(key), dict)), None)
            if kind:
                one.answer = {kind: answer[kind]}
                self.inbox.put(("answer", one))

    def told_focus(self, on: object) -> None:
        had, self.focused = self.focused, on is True
        if self.focused and not had:  # a game says it again each second until something went in, and that is no new click
            self._clicked()

    def _clicked(self) -> None:
        """The field has the focus, after we said that it had not. The host still has to learn the game, so a command waits for that."""
        if self.way.wrong:
            self.way.wrong, self.way.link.last_ask = None, time.monotonic()

    def left(self) -> None:
        self.gone.set()
        self.inbox.put(("left", None))
        self.way.eyes.give_up()

    def gave_up(self, name: str, args: dict) -> None:
        if (last := self.last) and last.action == _same(name, args):
            last.unsure = True

    # Its own thread

    def _live(self) -> None:
        """Ask as a page asks /connect, and dial. When the library drops us, ask again."""
        link, id_, asked = self.way.link, secrets.token_hex(8), 1
        while not self.gone.is_set() and not link.closed:
            try:
                if not (title := self.way.eyes.title()):  # it still loads
                    self.gone.wait(0.1)
                    continue
                _, answer = link.ask(id_, title, self.place, asked, False)
            except Exception as error:  # the host is closing
                log.info("field: %s", type(error).__name__)
                return
            if answer.get("error") == "replaced":
                return
            if answer.get("error") == "ambiguous":
                self.way._say(HostError(f'Two windows of this game have the title "{title}".', "close the other one"))
            if "url" in answer:
                asked = 1 if self._dial(answer) else asked + 1
            self.gone.wait(0.25)

    def _dial(self, answer: dict) -> bool:
        joined = False
        try:
            with connect(answer["url"], max_size=2 * MOST, compression=None, open_timeout=5) as socket:
                self.socket, self.now = socket, None
                socket.send(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "taketurn/register", "params": {
                    "sessionId": answer["session"], "token": answer["token"], "protocolVersion": [1],
                    "application": {"name": "field", "language": "javascript"}}}))
                said = json.loads(socket.recv(5))
                joined = said.get("result", {}).get("status") == "registered"
                if joined:
                    threading.Thread(target=self._listen, args=(socket,), daemon=True, name="field-listen").start()
                    self._carry(socket)
        except (WebSocketException, OSError, ValueError) as error:
            log.info("field: %s", type(error).__name__)
        return joined

    def _listen(self, socket) -> None:
        try:
            for text in socket:
                self.inbox.put(("ask", text))
        except (WebSocketException, OSError):
            pass
        self.inbox.put(("hung up", socket))

    def _carry(self, socket) -> None:
        while True:
            try:
                what, it = self.inbox.get(timeout=SOON if self._due() else None)
            except queue.Empty:
                what = it = None
            if what == "ask":
                self._begin(json.loads(it))
            elif what == "answer" and it is self.now:
                self._answer(it.answer)
            elif what == "hung up" and it is socket:
                return
            elif self.gone.is_set():
                return self._cut_off()
            if self._due():
                try:
                    self._insert(self.now)
                except (Gone, Refused):  # its page went away in this moment. If it is another reason, the try counts, and there are three
                    log.info("field: could not insert")

    def _due(self) -> bool:
        """Something still has to go in. Not for one that the library has given up: nobody would hear how it went."""
        one = self.now
        return bool(one) and not one.got and not one.unsure and time.monotonic() - one.began < STALE

    def _begin(self, asked: dict) -> None:
        """A request of the library's. It has one at a time, so when a new one comes it waits no longer for the one before."""
        if "method" not in asked:
            return
        method, params, action = asked["method"], asked.get("params", {}), None
        if method == "tools/call" and params["name"] not in READS:
            action, last = _same(params["name"], params.get("arguments", {})), self.last
            if last and last.unsure and last.action == action:  # not known how it went, and asked for again: the same request
                last.rpc, last.unsure, last.got, last.tries, last.due, self.now = asked["id"], False, False, min(last.tries, 1), 0, last
                last.began = time.monotonic()
                if last.answer:  # it came too late, and nobody has seen it
                    self._answer(last.answer)
                return
        self.n += 1
        self.now = Sent(self.n, asked["id"], method, params, action)
        if action:
            self.last = self.now

    def _insert(self, one: Sent) -> None:
        now = time.monotonic()
        if now < one.due or one.tries >= (MANY if self.made_for_it else TRIES):
            return
        text = PREFIX + json.dumps({"page": self.page, "id": one.n, **({"once": True} if one.action else {}), "method": one.method,
                                    "params": one.params}, ensure_ascii=False, separators=(",", ":"))
        if len(text.encode("utf-8", "replace")) > MOST:
            return self._refuse(one, f"{one.name} is more than 1 MB with its arguments, and I sent nothing.")
        one.tries += 1  # before we know: from here on it may be in
        one.due = now + (QUICK if self.made_for_it else AGAIN)
        try:
            said = self._type(text) if self.made_for_it else self.way.eyes.insert(self.session, self.frame, text)
        except TimeoutError:  # the page is busy, and takes it when it can
            return
        if said == "in":
            self._clicked()
        elif said == "cut":
            self._refuse(one, "The game's text field took only a part of the request, so its limit is too low.")
        else:
            one.tries -= 1
            one.due = now + SOON
            if said == "held":  # it did not go in. The window says why, and that lasts as long as a person needs
                one.tries, one.due = one.tries - 1, now + SOON
                return
            words = {"elsewhere": "The game's text field does not have the focus", "none": "The game's page has no text field for me",
                     "bar": "The bar under the game has the focus",
                     "shared": "The browser keeps this game and the site around it in one process, so my text could land outside the game"}[said]
            self.way._say(HostError(f"{words}, so I sent nothing.", "click on the game in its window, and not into a chat or another field. "
                                    "Then taketurn-host state"), LONG if self.way.link.game else CLICK)
            # While the host still learns what the game is, a no would end that for good. Then it waits, and the library asks again
            if not one.tries and now - one.began > FOCUS and self.way.link.game:
                self._refuse(one, f"{words}, so I did not send {one.name}. Click on the game in its window, and not into a chat or another field")

    def _type(self, text: str) -> str:
        """Into what has the focus in the game's frame. A platform may run the code in one frame and draw the field in another. So it is
        any frame of the same address, never the site's."""
        way = self.way
        with way.lock:
            its = [(session, frame) for session, frame in way.roots.items() if session != way.session and way.place(frame) == self.place]
        if not its:
            return "shared"
        return way.eyes.type(its, text) if self.focused else "elsewhere"

    def _refuse(self, one: Sent, words: str) -> None:
        """It never went in, so it did not happen. What is no call has no words for that: the library asks again by itself."""
        if one.method != "tools/call":
            return
        if self.last is one:
            self.last = None
        self._answer(_failed(words))

    def _answer(self, answer: dict) -> None:
        one, self.now = self.now, None
        try:
            self.socket.send(json.dumps({"jsonrpc": "2.0", "id": one.rpc, **answer}, ensure_ascii=False, separators=(",", ":")))
        except WebSocketException:
            log.info("field: nobody waits for the answer")

    def _cut_off(self) -> None:
        """The page went away. A read is simply asked again when it is back. An action is not: it may have arrived."""
        if (one := self.now) and one.action and not one.answer:
            words = f"The game's page loaded again or closed before it answered. {one.name} " + (
                "may have arrived, so look at the state before you do it again" if one.tries else "was not sent")
            self._answer(_failed(words))


def _same(name: str, args: dict) -> str:
    return json.dumps([name, args], sort_keys=True)


def _failed(words: str) -> dict:
    return {"result": {"content": [{"type": "text", "text": words}], "structuredContent": {"error": words}, "isError": True}}
