"""The connection to one project's game.

The page asks /connect. The host finds its window, attaches, and hands over an address and a token.
The page dials the library's listener. From then on the host asks and the game answers.
"""

import json
import logging
import os
import random
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from taketurn import TakeTurn
from taketurn.errors import InputRejectedError, InstrumentTimeoutError, TakeTurnError, ToolCallFailedError
from taketurn.window.adapters import KeyAction
from taketurn.window.models import WindowSelector

from taketurn_host import packages, system
from taketurn_host.browsers import Browser, Surface, named
from taketurn_host.field import Field
from taketurn_host.project import HostError, Project, Waits, endpoint_in
from taketurn_host.system import polite_adapter, program_name

log = logging.getLogger("taketurn_host")

LOCAL = re.compile(r"http://(localhost|127\.0\.0\.1)(:\d+)?")
OURS = "https://taketurn.favur.dev"
TRIES = 3
NOBODY = ("No game plugged in.", "taketurn-host open")
LOOKS = {"get_state", "describe"}
GONE = "TT-130"  # its socket is closed
OURS_IN_ADDRESS = ("taketurn", "taketurn_port")  # what open adds to the address of a page
LATE = InstrumentTimeoutError.code  # the game is there, and did not answer in time


@dataclass
class Try:
    sid: str
    asked: int  # the number the page sent
    number: int  # the number we counted
    answer: dict = field(repr=False)  # holds the token
    began: float = field(default_factory=time.monotonic)
    done: bool = False


@dataclass
class Page:
    """One load of a game's page."""

    id: str
    origin: str
    seen: float = field(default_factory=time.monotonic)
    lock: threading.RLock = field(default_factory=threading.RLock)
    trying: Try | None = None
    failed: int = 0
    sid: str | None = None  # set while it is connected, and kept when its socket drops
    tries: int = 0  # the try it connected on
    code: str = ""  # added to its title when two windows look the same
    title: str = ""
    handle: str = ""  # its window
    keys_to: str | None = None  # the session that may press keys in it
    replaced: bool = False
    pid: int | None = None  # a program says its own, so its window is found however it was started
    broken: HostError | None = None  # it connected, but the game answers with an error


@dataclass
class Game:
    page: Page
    about: dict  # its describe answer
    tools: set  # the names it answers to
    package: packages.Package | None = None  # what it brought for the host
    packed: dict = field(default_factory=lambda: {"status": "none"})  # how that went


class Link:
    def __init__(self, project: Project, waits: Waits):
        self.project = project
        self.waits = waits
        self.began = time.monotonic()
        self.lock = threading.Lock()
        self.pages: dict[str, Page] = {}
        self.page: Page | None = None  # the last page that connected
        self.game: Game | None = None  # set while that page can be called
        self.crashed: Page | None = None  # the page of the last crash. Its loop may have stopped for good
        self.last_ask = 0.0
        self.refused: tuple[str, float] | None = None
        self.no_window: str | None = None  # why the last search for the window failed
        self.url = ""  # the address that open used, whole
        self.address = ""  # the switches in the address that open used, such as ?late=0
        self.pid: int | None = None  # its Chrome, when several windows of one game are open: soak
        self.surface: Surface | None = None  # TakeTurn's own window with the game, from before its page asks for us. None in Chrome
        self.program = ""  # the file name of the game's own program, when open started that and not Chrome
        self.field: Field | None = None  # the way into a game that cannot open a socket
        self.sound = False  # a web game starts muted, unless the player asked to hear it
        self.saved = project.home  # the folder with the saved browsers: the player's, or the agent's
        self.door = ""  # where the window goes first, when that signs it in. It works once, and nobody hears of it
        self.closed = False
        self.windows = polite_adapter(lambda handle: self.surface if self.surface and self.surface.handle == handle else None)
        self.packages = packages.Store(project.home)
        self.tt = TakeTurn(storage_root=project.data / "library")
        self.tt.instrument.start_ttic_listener()

    def close(self) -> None:
        self.closed = True
        self.game = None
        self.let_go()
        self.tt.shutdown()

    def let_go(self) -> None:
        """Forget the Chrome that an earlier open started."""
        if self.field:
            self.field.close()
        self.field = self.pid = self.surface = None

    # The page asks

    def allows(self, origin: str) -> bool:
        if LOCAL.fullmatch(origin) or origin == OURS:
            return True
        return self.lists(origin)

    def lists(self, origin: str) -> bool:
        """A person allowed this very address."""
        try:
            return origin in self.project.config().get("allowOrigins", [])
        except HostError:
            return False

    def ask(self, page_id: str, title: str, origin: str, asked: int, waiting: bool,
            pid: int | None = None) -> tuple[int, dict]:
        """Answer one GET /connect from an allowed origin."""
        with self.lock:
            self.last_ask = time.monotonic()
            page = self.pages.setdefault(page_id, Page(page_id, origin))
        with page.lock:
            page.title, page.pid = title, pid
            if page.replaced:
                return 409, {"error": "replaced"}
            old = page.trying
            if old:
                young = time.monotonic() - old.began < self.waits.register
                if young and asked == old.asked and not waiting and not LOCAL.fullmatch(origin):
                    return 200, old.answer  # Chrome held this request, and the page sent it twice. Not a new try.
                self._settle(page, old, "prompt" if waiting else "TT-137")
                self._drop(old.sid)
            if self.game and self.game.page is page:
                self.game = None
            if page.sid:
                sid = page.sid  # The same page, back again. Detach first, so it holds one connection.
                self.tt.instrument.detach(sid)
            else:
                sid, refusal = self._attach(page, title)
                if refusal:
                    with self.lock:  # to look for the window took a while. The page asks again after this answer, not after its own ask
                        self.last_ask = time.monotonic()
                    return refusal
            place = self.tt.instrument.ttic_endpoint(sid)
            answer = {"url": place.url, "session": str(place.session_id), "token": place.reveal_token()}
            page.trying = Try(sid, asked, max(asked, page.failed + 1), answer)
            threading.Thread(target=self._wait, args=(page, page.trying), daemon=True).start()
            return 200, answer

    def _attach(self, page: Page, title: str) -> tuple[str | None, tuple[int, dict] | None]:
        """Find the page's window and make a session on it. Answers the session, or why not."""
        starting = 503, {"error": "starting"}
        if surface := self.surface:  # there is nothing to look for
            if not surface.handle or surface.held() or self.closed:
                return None, starting
            try:
                page.handle = surface.handle
                return self.tt.window.attach(platform=self.windows.capability_profile().platform, pid=surface.pid, handle=surface.handle,
                                             adapter=self.windows, required_caps=frozenset()), None
            except TakeTurnError as error:
                self.no_window = error.message
                log.warning("window: %s", error)
                return None, starting
        until = time.monotonic() + self.waits.window
        while title and not self.closed:
            try:
                windows = self._windows(title, page.pid)
                if len(windows) == 1:
                    self.no_window, page.handle = None, windows[0].handle
                    return self.tt.window.attach_window(
                        title_contains=title, process_id=windows[0].process_id, adapter=self.windows,
                        assume_ownership=True), None
            except TakeTurnError as error:
                self.no_window = error.message
                log.warning("window: %s", error)
                return None, starting
            if windows:
                break
            if time.monotonic() > until:
                self.no_window = f'no {self.program or "Chrome"} window has the title "{title}"'
                return None, starting
            time.sleep(0.1)
        if self.closed:
            return None, starting
        # We cannot tell which window is asking, even when one title is exact. The page puts this code in its title.
        page.code = page.code or f"tt-{random.randint(1000, 9999)}"
        return None, (409, {"error": "ambiguous", "code": page.code})

    def _wait(self, page: Page, this: Try) -> None:
        """One try, from the answer until the page registers."""
        while True:
            try:
                self.tt.instrument.await_ttic(this.sid, timeout_ms=round(self.waits.register * 1000))
                break
            except InstrumentTimeoutError as late:
                with page.lock:
                    if this.done:
                        return
                    # On a public page Chrome may still be asking the user, and the page dials for as long as that
                    # takes. So keep listening. The page's next ask says what became of this try.
                    if not LOCAL.fullmatch(page.origin):
                        continue
                    self._settle(page, this, late.code)
                self._hang_up_if_late(this.sid)
                return
            except Exception as error:  # the host is closing, or the session is gone
                log.info("try %s ended: %s", this.number, type(error).__name__)
                return
        with page.lock:
            if this.done:
                return
            self._settle(page, this)
            if page.replaced:  # a newer page came while this one was dialing
                self._drop(this.sid)
                return
            page.sid, page.tries, page.failed = this.sid, this.number, 0
        self._plug_in(page)

    def _settle(self, page: Page, this: Try, code: str | None = None) -> None:
        """Write a try down, once. A code means it did not connect, and says why."""
        if this.done:
            return
        this.done, page.trying = True, None
        line = {
            "at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "page": page.id,
            "try": this.number, "ok": code is None, "ms": round((time.monotonic() - this.began) * 1000),
            "code": code, "origin": page.origin,
        }
        with self.lock, (self.project.data / "connect.jsonl").open("a", encoding="utf-8") as file:
            file.write(json.dumps(line) + "\n")
        if code:
            page.failed += code != "prompt"
            page.sid = None

    def _hang_up_if_late(self, sid: str) -> None:
        """Close the session of a try that took too long.

        The library still takes the token of a closed session. So a page that was busy loading, and registered a
        moment too late, would think it is connected for ever. The page gives up 10 s after our answer. Until then
        listen, and hang up on it: then it asks again.
        """
        try:
            self.tt.instrument.await_ttic(sid, timeout_ms=round(self.waits.register * 1200))
        except Exception as error:  # it never came, as most do not. Or the host is closing
            log.info("late: %s", type(error).__name__)
        self._drop(sid)

    def _drop(self, sid: str) -> None:
        if self.closed:
            return  # close() ends every session by itself
        # Closing a session misses a socket that came back after a detach, so detach again first.
        for end in (self.tt.instrument.detach, self.tt.sessions.close):
            try:
                end(sid)
            except Exception as error:  # gone already, or the host is closing
                log.info("drop: %s", type(error).__name__)

    def _plug_in(self, page: Page) -> None:
        """The page registered. The newest page wins, then we learn the game."""
        with self.lock:
            old, self.page = self.page, page
            self.game = None
        if old and old is not page:
            with old.lock:
                old.replaced = True
                if old.sid:
                    self._drop(old.sid)
                    old.sid = None
        while not self.closed:
            try:
                game = self._learn(page)
                break
            except (TakeTurnError, HostError) as error:
                code = getattr(error, "code", None) or getattr(error, "answer", {}).get("code")
                if code == LATE and not page.trying:
                    continue  # still busy loading, and still on the line
                log.warning("connected, then lost: %s", error)
                if isinstance(error, HostError) and code != "TT-130":
                    page.broken = error
                return
        else:
            return
        with self.lock:
            if self.page is page and not page.trying and not self.closed and not self.held():
                page.broken = None
                self.game = game

    def _learn(self, page: Page) -> Game:
        """Wait until the game is ready, then ask what it is."""
        tools = {tool.name for tool in self.tt.instrument.list_tools(page.sid, timeout_ms=self._call_ms)}
        while "taketurn.readiness" in tools and not self._call(page, "taketurn.readiness", {})["ready"]:
            time.sleep(0.1)
        about = self._call(page, "describe", {})
        self._call(page, "set_acts", {"acts": "driver"})
        if "show_rules" in tools:
            self._call(page, "show_rules", {"rules": [], "lit": []})
        self._call(page, "get_state", {})
        return Game(page, about, tools, *packages.find(self.tt.instrument, page.sid, self.project, self.packages))

    # The window that we opened

    def held(self) -> HostError | None:
        return self.surface.held() if self.surface else None

    def hold(self) -> None:
        """The window shows something that is not the game. Whoever plays lets go of every key, as when the page is lost."""
        with self.lock:
            self.game = None

    def go_on(self) -> None:
        """It shows the game again. That alone proves nothing, so ask the page anew what it is, if it is still the same one."""
        with self.lock:
            page = self.page
            if self.game or not page or not page.sid or page.trying or page.replaced:
                return
            self.last_ask = time.monotonic()
        threading.Thread(target=self._plug_in, args=(page,), daemon=True).start()

    # The host asks

    @property
    def _call_ms(self) -> int:
        return round(self.waits.call * 1000)

    def call(self, name: str, args: dict | None = None) -> dict:
        """Call one tool of the game. A refusal and a lost game both raise HostError.

        A look changes nothing, so it may take longer, and it is asked once more when the page went away and comes back,
        as it does after a save.
        """
        game = self.wait_for_game()
        if name not in LOOKS:
            return self._call(game.page, name, args or {})
        ms = round(self.waits.look * 1000)
        try:
            return self._call(game.page, name, args or {}, ms)
        except HostError as error:
            if error.answer["code"] != GONE:
                raise
            self.lost(game)
            try:
                game = self.wait_for_game()
            except HostError:
                raise error from None  # it did not come back, so the first words say it best
            return self._call(game.page, name, args or {}, ms)

    def _call(self, page: Page, name: str, args: dict, ms: int | None = None) -> dict:
        if wrong := self.held():
            raise HostError(wrong.answer["error"], wrong.answer["try"], GONE)
        try:
            result = self.tt.instrument.call(page.sid, name, args, timeout_ms=ms or self._call_ms)
        except ToolCallFailedError as error:
            # "[-32602] Invalid params: missing 'z'" without the number and the first words
            words = re.sub(r"^\[-?\d+\] (Invalid params: )?", "", error.content)
            raise HostError(f"{name} did not run: {words}.", "taketurn-host describe", error.code) from None
        except TakeTurnError as error:
            log.warning("%s: %s", name, error)
            if error.code == LATE:
                if self.field:
                    self.field.gave_up(name, args)
                raise HostError(f"The game stopped answering: {name} took more than {(ms or self._call_ms) / 1000:g} s, and I wait no longer "
                                "for it.", "look at the game's window. A long load or an endless loop holds it up. Then the same once more",
                                error.code) from None
            raise HostError("The game stopped answering.", "taketurn-host open", error.code) from None
        if result.is_error:
            words = result.content[0].text if result.content else f"{name} failed"
            raise HostError(words.rstrip(".") + ".", f"taketurn-host state, to see if {name} can work now. describe says when it does")
        return result.structured

    def wait_for_game(self) -> Game:
        """The game, after a short wait if its page may be on its way."""
        asked = time.monotonic()
        while not (game := self.game):
            now = time.monotonic()
            if self.no_window and now - asked > self.waits.back:  # it asks for ever, and nobody here can say yes
                raise HostError(f"A game asks to connect, but I cannot find its window: {self.no_window}.",
                                "taketurn-host open")
            on_its_way = max(self.began, self.last_ask) + self.waits.late > now
            if self.closed or not on_its_way or self.failure():
                raise self.failure() or (self.field.silent() if self.field else HostError(*NOBODY))  # its window is there, so do not open another
            time.sleep(0.02)
        return game

    def failure(self, since: float = 0) -> HostError | None:
        """Why the pages seen since then are not connected, when we know."""
        with self.lock:
            pages = [page for page in self.pages.values() if page.seen >= since and not page.replaced]
        for one in (self.surface, self.field):
            if one and (wrong := one.failure()):
                return wrong
        if self.refused and self.refused[1] >= since and not pages:
            origin = self.refused[0]
            return HostError(f"{origin} wants to connect.", f"taketurn-host allow {origin}")
        if pages and pages[-1].broken:
            return pages[-1].broken
        if pages and pages[-1].failed >= TRIES:
            return HostError(f"The game opened but did not connect after {TRIES} tries.", "reload the game",
                             "TT-137", connectTries=pages[-1].failed)
        return None

    def lost(self, game: Game) -> None:
        """Its socket is gone. The page asks again in a moment, so the next command waits for that."""
        with self.lock:
            if self.game is game:
                self.game, self.last_ask = None, time.monotonic()

    def press(self, page: Page, key: str, down: bool) -> None:
        """Press or let go of one real key. Down only works while the game's window is in front."""
        try:
            if page.keys_to != page.sid:  # to attach is not enough: the library wants a bound window for keys
                self.tt.window.bind(page.sid, {"handle": page.handle})
                page.keys_to = page.sid
            self.tt.window.key(page.sid, key, "down" if down else "up")
        except InputRejectedError:  # another window is in front
            raise
        except Exception as error:
            if down:
                log.warning("key: %s", error)
                raise HostError("The game stopped answering.", "taketurn-host open", "TT-130") from None
            # The window or its session is gone, and the key must still come up.
            self.windows.send_key(page.handle, key, KeyAction.UP)

    def in_front(self, page: Page) -> bool:
        return self.windows.focus_once(page.handle)

    def to_front(self, page: Page) -> bool:
        """Put the game's window in front, so that real keys reach it. False when another window stays there."""
        until = time.monotonic() + self.waits.front
        while not self.windows.bring(page.handle):
            if time.monotonic() > until:
                return False
            time.sleep(0.05)
        return True

    def reset(self, args: dict | None = None) -> None:
        """Start the game again. Without a reset of its own the page reloads, and we wait for the new one."""
        old, ms = self.fresh().page, round(self.waits.reset * 1000)
        try:
            if self._call(old, "reset", args or {}, ms).get("reloading"):
                return self._come_back(old)
            self._call(old, "get_state", {}, ms)  # it may answer first, and load after that
        except HostError as error:
            if error.answer["code"] != LATE:
                raise
            raise HostError(f"The game took more than {self.waits.reset:g} s to reset.", "look at the game", LATE) from None

    def fresh(self) -> Game:
        """The game, ready for a new attempt. After a crash its page loads again: its loop may have stopped."""
        game = self.wait_for_game()
        if game.page is self.crashed and "reload" in game.tools:
            self.call("reload")
            self._come_back(game.page)
            return self.wait_for_game()
        return game

    def _come_back(self, old: Page) -> None:
        until = time.monotonic() + self.waits.back
        while not self.game or self.game.page is old:
            if time.monotonic() > until or self.closed:
                raise HostError("The game did not come back after a reset.", "taketurn-host open")
            time.sleep(0.02)

    def minimized(self) -> bool:
        """True when every Chrome window with the game's title is minimized."""
        windows = self._windows(self.game.page.title, self.game.page.pid, self.game.page.handle) if self.game else []
        return bool(windows) and all(window.is_minimized for window in windows)

    def glance(self, handle: str):
        """What a window shows now, not packed yet: to pack it takes a second. None when the window gives nothing."""
        try:
            seen = self.windows.capture_client_area(handle)
            return seen if seen.pixels != bytes(len(seen.pixels)) else None  # all black
        except Exception as error:  # each system has its own
            log.info("no look at the window: %s", error)
            return None

    def _windows(self, title: str, pid: int | None = None, handle: str = "") -> list:
        if handle and self.surface and self.surface.handle == handle:  # its title is ours and not the page's
            return self.windows.enumerate_windows(WindowSelector(handle=handle))
        if pid:
            return self.tt.window.find_windows(title_contains=title, process_id=pid)
        mine = (lambda name: name == self.program) if self.program else (lambda name: "chrom" in name)
        return [window for window in self.tt.window.find_windows(title_contains=title)
                if self.pid in (None, window.process_id) and mine(program_name(window.process_id))]


def game_program(folder: Path, given: str | None) -> Path | None:
    """The game's own program, when open was given a file such as build/Swarm.exe and not an address.

    On Mac and Linux a program has no .exe, so there any file counts. One project may be used on all of them, so the name
    is also tried with .exe on Windows, and without it elsewhere.
    """
    if not given or "://" in given:
        return None
    program, exe = (folder / given).resolve(), given.lower().endswith(".exe")
    if not program.is_file():
        other = program.with_suffix("") if exe else program.with_name(f"{program.name}.exe")
        if exe != system.WINDOWS and other.is_file():
            program, exe = other, not exe
    if not (exe or not system.WINDOWS and program.is_file()):
        return None
    if not program.is_file():
        raise HostError(f"There is no program at {program}.", "build the game, then run this again")
    if not os.access(program, os.X_OK):
        raise HostError(f"{program} may not run as a program.", f'chmod +x "{program}"')
    return program


def first_page(link: Link, url: str) -> str:
    """What the window opens: the game, or the door that leads there."""
    door, link.door = link.door, ""
    return door or with_taketurn(url, os.environ.get("TAKETURN_PORT"))


def start_game(link: Link, url: str, *more: str, program: Path | None = None, browser: Browser | None = None) -> Surface:
    """Open the game's window: in this browser, or in Chrome, or as a program of its own. more: flags for Chrome."""
    link.let_go()
    if program:
        command = [str(program), *map(str, link.project.config().get("args", [])), "?taketurn=1"]
        return Surface(system.start(command, link.project.data / "game.log", cwd=link.project.folder))
    return (browser or named("chrome")).open(link, url, *more)


def wait_for_page(link: Link, url: str, began: float) -> Game:
    """The game in a window that opened just now, or why it did not connect."""
    patience = link.project.config().get("wait", link.waits.ask)
    while not (game := link.game) or game.page.seen < began:
        if failure := link.failure(began):
            raise failure
        waited = time.monotonic() - max(began, link.last_ask)
        if link.last_ask < began and waited > patience:
            if link.field:
                raise link.field.silent()
            if not (link.program or LOCAL.fullmatch(origin_of(url))):
                who = "The window" if link.surface else "Chrome"
                raise HostError(f"{who} is asking if the game may reach this computer. Choose Allow in the "
                                "game's window.", "taketurn-host check")
            if link.program:
                raise HostError("The game opened but did not connect. It may not have an endpoint yet, or it closed.",
                                f"taketurn-host add-endpoint {link.project.folder}, or look at the end of "
                                f"{link.project.data / 'game.log'}")
            if has := endpoint_in(link.project.folder):
                raise HostError(f"The game opened but did not connect, and it has {has}. The page may show an error, "
                                "or still be loading.", "look at the game's window, or run taketurn-host shutdown "
                                'and open it again. For a game that loads slowly, "wait": 60 in taketurn.json')
            raise HostError("The game opened but did not connect. It may still be loading, or it may not "
                            "have taketurn-endpoint.js yet.",
                            f"taketurn-host add-endpoint {link.project.folder}, or for a game that loads slowly, "
                            '"wait": 60 in taketurn.json')
        if link.no_window and time.monotonic() - began > patience + link.waits.window:
            raise HostError("The game asked to connect, but I could not find its window.", "reload the game")
        if link.last_ask >= began and waited > link.waits.ask + link.waits.register:  # it asked, and then nothing came of it
            raise HostError(f"The game stopped answering. It asked to connect, and then nothing came for {waited:.0f} s.",
                            f"taketurn-host open {url}")
        time.sleep(0.02)
    return game


def soak_address(url: str, more: str) -> tuple[str, str]:
    """The address for a soak's windows, with the game's own switches for it, and those switches alone."""
    parts = urlsplit(url)
    added = parse_qsl(more, keep_blank_values=True)
    query = [pair for pair in parse_qsl(parts.query, keep_blank_values=True) if pair[0] not in dict(added)]
    whole = urlunsplit(parts._replace(query=urlencode([*query, *added])))
    return whole, switches(whole)


def origin_of(url: str) -> str:
    return "{0.scheme}://{0.netloc}".format(urlsplit(url))


def with_taketurn(url: str, port: str | None = None) -> str:
    """The address with taketurn=1, which wakes the endpoint. Every other switch stays. port: ours, so that the page asks this
    host and no other. An endpoint file from before that looks on the usual ports."""
    parts = urlsplit(url)
    query = [pair for pair in parse_qsl(parts.query, keep_blank_values=True) if pair[0] not in OURS_IN_ADDRESS]
    ours = [("taketurn", "1"), *([("taketurn_port", port)] if port else [])]
    return urlunsplit(parts._replace(query=urlencode([*query, *ours])))


def switches(url: str) -> str:
    """The address's own switches, such as ?late=0. Each attempt saves them."""
    query = urlencode([pair for pair in parse_qsl(urlsplit(url).query, keep_blank_values=True)
                       if pair[0] not in OURS_IN_ADDRESS])
    return f"?{query}" if query else ""
