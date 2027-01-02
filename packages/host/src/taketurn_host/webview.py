"""A window of our own around a web view. On Windows that is Microsoft Edge WebView2, and native/windows is the program. On Linux and
macOS it is the Chromium Embedded Framework, and native/cef is the program. Both speak the same way over the pipe.

The page in it belongs to a site, and the player may sign in there. So this window says which site it shows, and while that is not
the game (another site, a page for signing in, a second window, an error) nobody plays, types or takes a picture. The program behind
the window keeps the same rules by itself: it hears of each new page before we do.
"""

import hashlib
import logging
import os
import subprocess
import time
from contextlib import suppress
from dataclasses import replace
from pathlib import Path

from taketurn.errors import ObservationError

from taketurn_host import fetch, system
from taketurn_host.browsers import Surface
from taketurn_host.field import LONG, Field, origin, taken
from taketurn_host.helper import VERSION, Helper
from taketurn_host.link import first_page
from taketurn_host.pipe import Gone, Refused
from taketurn_host.project import HostError

log = logging.getLogger("taketurn_host")
FORMAT = "taketurn-profile/1"
# The kind of browser, the first letters of its profiles, and its program with the folder that has the source
BACKEND, LETTERS, PROGRAM, SOURCE = ("webview2", "w1", "TakeTurnWindow.exe", "windows") if system.WINDOWS else (
    "cef", "c1", "TakeTurn.app/Contents/MacOS/taketurn-window" if system.MAC else "taketurn-window", "cef")
# In an installed host, and in a checkout after native/README.md. Then the one that fetch.py got. Never one that the settings name: it sees sign-ins
PLACES = Path(__file__).parent / "native", Path(__file__).parents[2] / "native" / SOURCE / "out" / "release"
OPENS, CLOSES = 60.0, 12.0  # seconds. The first start of a runtime can be slow, and a browser writes its files at the end
PATIENCE = 3000  # ms to wait for a window of the same site that closes now
WITHIN = 800  # ms. Text that would go in later than this does not go in
CHROME = "taketurn-host open --browser chrome"
WRONG = {
    "runtime": ("TakeTurn's own window needs Microsoft Edge WebView2, and it is not here.",
                f"get the Evergreen Runtime from developer.microsoft.com/microsoft-edge/webview2, then the same once more. Or: {CHROME}"),
    "older": ("A newer WebView2 used the saved browser for this site before, and an older one could damage it.",
              f"let Windows update Microsoft Edge WebView2, then the same once more. Or: {CHROME}"),
    "folder": ("I cannot write into the folder of the saved browser for this site.", f"look at the end of webview.log in the host's folder. Or: {CHROME}"),
    "long": ("The path of the host's folder is too long for Windows, and a browser there would forget what you sign in to.",
             f"set TAKETURN_HOST_DATA to a folder with a short path. Or: {CHROME}"),
    "profile": ("The folder of the saved browser for this site says that it belongs to something else, so I do not use it.",
                f"move that folder away: {{0}}. Or: {CHROME}"),
    "address": ("TakeTurn's own window opens https, and http only on this computer.", f"an address with https. Or: {CHROME}"),
}
if not system.WINDOWS:
    WRONG |= {
        "older": ("A newer version of TakeTurn's own window used the saved browser for this site before, and an older one could damage it.",
                  f"the newer version of the window once more. Or: {CHROME}"),
        "sandbox": ("This computer does not let TakeTurn's own window lock a page in, and I do not open one without that.",
                    "in a terminal: {1}"),
    }
BROKEN = "TakeTurn's own window did not start.", f"the same once more. If it stays so, look at the end of webview.log in the host's folder. Or: {CHROME}"
if system.OWN:  # there is no other way here
    WRONG = {why: (what, do.replace(f" Or: {CHROME}", "")) for why, (what, do) in WRONG.items()}
    BROKEN = BROKEN[0], BROKEN[1].replace(f" Or: {CHROME}", "")


def profile_name(site: str) -> str:
    """The folder of a site's saved browser. The program makes the same name, and refuses another. It is short, because Windows
    counts the letters of a whole path, and profile.json in it says which site it is."""
    return f"{LETTERS}-{hashlib.sha256(f'{FORMAT}\n{BACKEND}\n{site}'.encode()).hexdigest()[:20]}"


def profile_for(home: Path, url: str) -> Path:
    return home / "browsers" / profile_name(origin(url))


class WebView:
    name = "webview"
    extra: dict = {}  # noqa: RUF012  more words for open. The tests put a window out of the way with it

    @staticmethod
    def program() -> Path | None:
        return next((place / PROGRAM for place in (*PLACES, fetch.place()) if place and (place / PROGRAM).is_file()), None)

    def missing(self) -> HostError | None:
        if not self.program() and not system.WINDOWS:
            file = fetch.its()
            return HostError(f"TakeTurn's own window is not here yet. It is a download of {file['size'] / 1e6:.0f} MB.", fetch.AGAIN) if file else fetch.none()
        if not self.program():
            return HostError("This copy of taketurn-host came without TakeTurn's own window.",
                             f"uv tool install --reinstall taketurn-host, on Windows with an x64 processor. Or: {CHROME}")
        if not system.WINDOWS and not system.OWN and not os.environ.get("DISPLAY"):
            return HostError("I find no window on this desktop, because it has neither X11 nor XWayland.", "a session with X11")
        return None

    def profile_for(self, home: Path, url: str) -> Path:
        return profile_for(home, url)

    def open(self, link, url: str, *more: str) -> Surface:
        return self._open(link, url, "field" if link.project.config().get("link") == "field" else "socket")

    def sign_in(self, link, url: str, *more: str) -> Surface:
        return self._open(link, url, "signin")

    def _open(self, link, url: str, mode: str) -> Surface:
        if wrong := self.missing():
            raise wrong
        window = Window(self.program(), link, url, mode)
        try:
            window.open(self.extra)
        except HostError:
            window.stop()
            raise
        return window


class Window(Surface):
    browser = "webview"

    def __init__(self, program: Path, link, url: str, mode: str):
        self.link, self.url, self.mode, self.home = link, url, mode, origin(url)
        self.shown: dict = {}  # what the window last said of itself
        self.why: tuple[HostError, float] | None = None  # why nobody plays now, and since when that is worth a word
        self.page = 0
        self.game = 0  # the part of the window that the page has. On Windows it is a window too, and has a number
        self.area: tuple[list[int], list[int]] | None = None  # elsewhere it has a place: left, top, width, height, and the size of the inside
        self.browser_pid = 0
        self.front = False  # it has the keyboard. Said by the programs for Linux and macOS
        self.processes: set[int] = set()
        self.ending = False
        self.eyes: Eyes | None = None
        self.helper = Helper(program, link.project.data / "webview.log", self._hear, self._gone)
        super().__init__(self.helper.program)
        if mode != "signin":
            link.surface = self  # before its page can ask for us
        if mode == "field":
            link.field = Field(link, url, self._look)

    def _look(self, way: Field) -> "Eyes":
        self.eyes = Eyes(self, way)
        return self.eyes

    def open(self, extra: dict) -> None:
        home = self.link.project.home if self.mode == "signin" else self.link.saved
        address = self.url if self.mode == "signin" else first_page(self.link, self.url)
        try:
            said = self.helper.ask("hello", version=VERSION, root=str(home))
            if said.get("version") != VERSION:
                raise HostError("TakeTurn's own window is of another version than this host.", "uv tool install --reinstall taketurn-host")
            if not said.get("runtime"):
                raise HostError(*WRONG["runtime"])
            self.version = said["runtime"]
            made = self.helper.ask("open", OPENS, url=address, origin=self.home, mode=self.mode, profile=profile_name(self.home),
                                   patience=PATIENCE, sound=self.link.sound, **{"front": True, **extra})["surface"]
        except Refused as error:
            if str(error) == "busy":
                raise taken(self.home) from None
            words = WRONG.get(str(error), BROKEN)
            raise HostError(words[0], words[1].format(profile_for(home, self.url), fetch.sandbox(Path(self.helper.program.args[0])))) from None
        except (Gone, TimeoutError, OSError):
            raise HostError(*BROKEN) from None
        self.browser_pid, self.handle = made["browser"], str(made["window"] or "")  # on Wayland a window has no number
        if system.WINDOWS:
            self.game, self.view = made["game"], str(made["game"])
        elif not self.area:
            self.area = made["game"], made["inside"]

    # What the window says

    def _hear(self, event: str, said: dict) -> None:
        if event == "shows":
            self.turns += said["how"] == "bar"
            self.shown, self.page = said, said["page"]
            self._judge()
            if self.eyes:
                self.eyes.shows(said)
        elif event == "area":
            self.area = said["game"], said["inside"]
        elif event == "front":
            self.front = said["on"]
        elif event in ("frames", "page"):
            if self.eyes:
                self.eyes.hear(event, said)
        elif event == "ended" and said["what"] == "page":
            self.shown = {**self.shown, "how": "ended"}
            self._judge()
            if self.eyes:
                self.eyes.gone()
        elif event == "closing":
            self.ending = True
            self.link.hold() if self.link.surface is self else None

    def _judge(self) -> None:
        """Does it show the game? The moment it does not, whoever plays lets go. When it does again, the page has to say so itself."""
        was, now = self.why, self._reason()
        if not now and not was or now and was and was[0].answer == now.answer:
            return
        self.why = (now, time.monotonic() + LONG) if now else None
        self.turns += 1
        if self.link.surface is self and bool(was) is not bool(now):
            (self.link.hold if now else self.link.go_on)()

    def _reason(self) -> HostError | None:
        now = self.shown
        if now["how"] == "ended":
            return HostError("The game's page crashed.", "taketurn-host open")
        if now["clearing"]:
            return HostError(f"The player is clearing what {self.home} keeps in this window.", "taketurn-host state, in a moment")
        if now["popups"]:
            return HostError("The game's page opened a second window, and I wait until it is closed.",
                             "if it asks you to sign in, do that there yourself and close it. Then taketurn-host state")
        if now["how"] == "failed" and not now["leaving"]:
            return HostError(f"The game's page did not load: {now['error']}.", "look at the game's window, then taketurn-host open")
        if now["origin"] and now["origin"] != self.home:
            return HostError(f"The game's window went from {self.home} to {now['origin']}, so I do not look into it.",
                             "if it asks you to sign in, do that in the window yourself, and then taketurn-host state. If that page refuses this "
                             f"window: {CHROME}. If the game moved there, open that address")
        if now["signs"]:
            return HostError("The game's window shows a page for signing in, so I do not look into it.",
                             "sign in there yourself, and then taketurn-host state")
        return None

    def _gone(self) -> None:
        self.ending = True
        self.why = None
        if self.link.surface is self:
            self.link.hold()
        if self.eyes:
            self.eyes.way.closed()

    # For the rest of the host

    def stop(self) -> None:
        """Let go of it. It closes its browser, which writes what the player signed in to. If it does not, end all of it."""
        self.helper.close()
        try:
            self.program.wait(CLOSES)
        except subprocess.TimeoutExpired:
            self.program.kill()
            with suppress(subprocess.TimeoutExpired):  # a busy PC ends it later
                self.program.wait(5)

    def listed(self) -> list:
        from taketurn.window.models import Size, WindowInfo

        try:
            now = self.helper.ask("surface")
        except (Gone, Refused, TimeoutError):  # it is closed, or hangs
            return []
        return [WindowInfo(self.handle, self.pid, Path(PROGRAM).name, now["window"], Size(*now["inside"]), not now["small"], now["small"])]

    def held(self) -> HostError | None:
        return self.why[0] if self.why else None

    def failure(self) -> HostError | None:
        why = self.why
        if not why or time.monotonic() <= why[1]:
            return None
        said = why[0].answer
        return HostError(said["error"], said["try"])  # a new one each time, because who reports it writes more into it

    def owns(self, port: int) -> bool:
        pid = system.owner_of(port)
        if pid and pid not in self.processes:
            try:
                self.processes = set(self.helper.ask("surface", 2)["processes"])
            except (Gone, Refused, TimeoutError):
                return False
        return pid in self.processes

    def typing(self) -> bool:
        return not self.held() and (system.focus_in(self.game) if system.WINDOWS else not self.shown.get("bar"))

    @property
    def foot(self) -> int:
        if self.area:
            (_, top, _, high), (_, whole) = self.area
            return max(0, whole - top - high)
        return max(0, system.size_of(int(self.handle))[1] - system.size_of(self.game)[1]) if self.game else 0

    def sight(self) -> int:
        if self.held() or self.shown.get("leaving"):
            raise ObservationError("webview", "the window does not show the game now")
        return self.page

    def see(self, picture, page: int):
        if self.sight() != page:
            raise ObservationError("webview", "the page changed")
        return cut(picture, *self.area) if self.area else picture


def cut(picture, part: list[int], whole: list[int]):
    """The game's part of a picture of the whole window."""
    (left, top, wide, high), each = part, 4  # bytes of a pixel
    if [picture.width, picture.height] != whole or wide <= 0 or high <= 0:
        raise ObservationError("webview", "the window changed its size")
    rows = (picture.pixels[at + left * each:][:wide * each] for at in range(top * picture.stride, (top + high) * picture.stride, picture.stride))
    return replace(picture, width=wide, height=high, stride=wide * each, pixels=b"".join(rows))


class Eyes:
    """How field.py looks into this window. The program there runs the two functions that we need in a page, and no others."""

    ROOT = "root"  # the connection to the whole page

    def __init__(self, window: Window, way: Field):
        self.window, self.way, self.helper, self.program = window, way, window.helper, window.program
        self.looking = False
        self.last: tuple | None = None  # the page that field.py knows of, and if it was the game's

    def close(self) -> None:
        self.helper.close()

    def shows(self, said: dict) -> None:
        with self.way.lock:
            if said["leaving"] and (said["how"] == "leaving" or self.looking):
                return  # what comes next says where it went
            here = said["origin"] == self.way.home and not (said["signs"] or said["clearing"] or said["how"] == "failed")
            if self.last != (now := (said["page"], here)):
                self.last = now
                self.way.shows(self.way.home if here else "")
            if self.way.there and not self.looking and not said["leaving"]:
                self.looking = True
                self.helper.send("look", self._begun, page=said["page"])

    def _begun(self, said: dict | None) -> None:
        if not said or said.get("said") != "ok":
            with self.way.lock:
                self.looking = False

    def hear(self, event: str, said: dict) -> None:
        way, session = self.way, said["session"]
        with way.lock:
            if not self.looking or not way.there:
                return
            if event == "frames":
                if session == self.ROOT:
                    way.session, way.roots[session] = session, said["tree"]["frame"]["id"]
                way.tree(said["tree"])
            else:
                way.hear(said["method"], said["params"], session)

    def gone(self) -> None:
        with self.way.lock:
            self.way.leave()

    # What field.py asks for

    def look(self, session: str) -> None:
        self.helper.send("child", session=session, kind="frame")

    def work(self, session: str, parent: str | None = None) -> None:
        self.helper.send("child", session=session, parent=parent, kind="worker")

    def drop(self, session: str, parent: str | None) -> None:
        self.helper.send("child", session=session, parent=parent, kind="no")

    def leave(self, session: str | None) -> None:
        self.looking = False  # the program looked away by itself, before it told us

    def give_up(self) -> None:
        self.helper.give_up()

    def title(self) -> str:
        return self.helper.ask("surface")["title"]

    def insert(self, session: str, frame: str, text: str) -> str:
        return self._said("insert", session=session, frame=frame, text=text)

    def type(self, its: list[tuple[str, str]], text: str) -> str:
        return self._said("type", frames=its, text=text)

    def _said(self, do: str, **more) -> str:
        said = self.helper.ask(do, typing=True, page=self.window.page, within=WITHIN, **more)["said"]
        if said == "gone":  # the page went away in the middle, so it may be in
            raise Gone
        return "held" if said in ("left", "late", "mode") else said
