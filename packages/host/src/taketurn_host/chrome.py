"""Google Chrome, as an app window with a profile of ours, and its way into a game that cannot open a socket."""

import hashlib
import re
import subprocess
import time
from pathlib import Path
from urllib.parse import urlsplit

from taketurn_host import system
from taketurn_host.browsers import Surface
from taketurn_host.field import FOCUSED, INSERT, NAME, Field, origin, taken
from taketurn_host.link import first_page, origin_of
from taketurn_host.pipe import DevTools, Gone, Refused
from taketurn_host.project import HostError

CLOSES = 3.0  # seconds that a Chrome may still write its profile after its window went away
NO_CHROME = "I need Google Chrome and could not find it.", "install it from google.com/chrome"
# Plain colors, the same on every screen. Without it Chrome bends them to fit a wide-color monitor, and a film is dull.
PLAIN = ("--no-first-run", "--force-color-profile=srgb")
IN_USE = 21  # Chrome's own code for a profile that another one has, when it ends


class Window(Surface):
    browser = "chrome"

    def __init__(self, program: subprocess.Popen, url: str, eyes: "Eyes | None" = None):
        super().__init__(program)
        self.home, self.eyes = origin(url), eyes

    def stop(self) -> None:
        """One that our eyes asked to close goes by itself, so it gets the time for that. On Linux a signal goes to all of Chrome's processes
        at once, and so to the one that still writes the sign-in."""
        if self.eyes and self.eyes.asked:
            try:
                self.program.wait(5)
            except subprocess.TimeoutExpired:
                pass
        super().stop()


class Chrome:
    name = "chrome"

    def missing(self) -> HostError | None:
        if system.OWN:
            return HostError("On a Mac I can play a web game only in TakeTurn's own window.", "taketurn-host browser webview")
        return None if system.find_chrome() else HostError(*NO_CHROME)

    def profile_for(self, home: Path, url: str) -> Path:
        return profile_for(home, url)

    def open(self, link, url: str, *more: str) -> Surface:
        if wrong := self.missing():
            raise wrong
        field = link.project.config().get("link") == "field"
        profile = profile_for(link.saved, url) if field or link.saved != link.project.home else link.project.data / "chrome"
        command = [system.find_chrome(), f"--app={first_page(link, url)}", f"--user-data-dir={profile}", *PLAIN,
                   "--no-default-browser-check", "--disable-backgrounding-occluded-windows",
                   "--disable-renderer-backgrounding", "--disable-features=CalculateNativeWinOcclusion", *["--mute-audio"] * (not link.sound), *more]
        out = link.project.data / "chrome.log"
        if not field:
            return Window(system.start(command, out), url)
        free(profile, url)
        link.field = Field(link, url, lambda way: Eyes(way, command, out))
        link.pid = link.field.program.pid
        return Window(link.field.program, url, link.field.eyes)

    def sign_in(self, link, url: str, *more: str) -> Surface:
        """As a normal window: no pipe, no port, and nothing of ours in the address. So a sign-in page has no reason to refuse it,
        and we cannot see what the player types there."""
        if wrong := self.missing():
            raise wrong
        profile = profile_for(link.project.home, url)
        free(profile, url)
        return Window(system.start([system.find_chrome(), f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
                                    "--disable-background-mode", *more, "--new-window", url], link.project.data / "chrome.log"), url)


def free(profile: Path, url: str) -> None:
    """Make sure that nobody has this saved browser open. One that was closed just now takes a moment to write its files."""
    profile.mkdir(mode=0o700, parents=True, exist_ok=True)
    until = time.monotonic() + CLOSES
    while system.in_use(profile):
        if time.monotonic() > until:
            raise taken(origin(url))
        time.sleep(0.05)


def profile_for(home: Path, url: str) -> Path:
    """One saved browser profile for each site, so a player who signed in there once stays signed in, from any project folder."""
    place = origin_of(url).lower()
    return home / "browsers" / f"{re.sub(r'[^a-z0-9.-]', '-', urlsplit(url).hostname or '')[:40]}-{hashlib.sha256(place.encode()).hexdigest()[:12]}"


class Eyes:
    """How field.py looks into the game's window: Chrome's DevTools. The first window is the game's. We attach to no other, and so not
    to a sign-in window either."""

    def __init__(self, way: Field, command: list[str], out: Path):
        self.way = way
        self.asked = False  # to close
        self.target: str | None = None  # the window of the game
        self.at = ""  # what it shows
        self.on = False  # attached to it, or on the way
        self.worlds: dict[tuple[str, str], int] = {}  # where our own functions run, in each frame that we looked into
        self.tools = DevTools(command, out, self._hear, self._closed)
        self.program, self.ask = self.tools.program, self.tools.ask
        self.tools.send("Target.setDiscoverTargets", discover=True)

    def close(self) -> None:
        """Close the window as a person does, so that Chrome saves what the player signed in to."""
        self.asked = True
        try:
            self.tools.send("Browser.close")
        except Gone:
            pass
        self.tools.close()

    # What Chrome says. All of it runs on the one thread that reads

    def _hear(self, method: str, params: dict, session: str | None) -> None:
        with self.way.lock:
            if method in ("Target.targetCreated", "Target.targetInfoChanged"):
                info = params["targetInfo"]
                if self.target is None and info["type"] == "page":  # the window that we opened comes first
                    self.target = info["targetId"]
                if info["targetId"] == self.target and info["url"] != self.at:
                    self.at = info["url"]
                    self._went()
            elif method == "Target.targetDestroyed":
                if params["targetId"] == self.target:
                    self.way.leave()
            elif session is not None or method == "Target.detachedFromTarget":  # what else comes with none answers our own ask to attach
                if method in ("Page.frameNavigated", "Target.detachedFromTarget"):
                    self.worlds.clear()
                self.way.hear(method, params, session)

    def _went(self) -> None:
        if self.way.shows(self.at) and not self.on:
            self.on = True
            self.tools.send("Target.attachToTarget", then=self._attached, targetId=self.target, flatten=True)

    def _attached(self, said: dict | None) -> None:
        with self.way.lock:
            if not said or "error" in said:
                self.on = False
                return
            session = said["result"]["sessionId"]
            if not self.on or not self.way.there:  # it went on meanwhile
                self.tools.send("Target.detachFromTarget", sessionId=session)
                return
            self.way.looks(session, self.target)

    def _closed(self) -> None:
        self.way.closed(self._never_began)

    def _never_began(self) -> bool:
        """Another Chrome took the profile in the moment after we looked. Then ours goes away and says so with its last number."""
        try:
            return self.target is None and self.tools.program.wait(2) == IN_USE
        except subprocess.TimeoutExpired:
            return False

    # What field.py asks for

    def look(self, session: str) -> None:
        """Into the window, or into a frame in it with a process of its own."""
        send = self.tools.send
        send("Page.enable", session)
        send("Page.getFrameTree", session, lambda said: said and "result" in said and self.way.tree(said["result"]["frameTree"]))
        # A game often stops when its window is covered or another one is in front. An agent plays on then
        send("Emulation.setFocusEmulationEnabled", session, enabled=True)
        self.work(session)

    def work(self, session: str, parent: str | None = None) -> None:
        """Into a worker: its lines, and the workers that it starts."""
        self.tools.send("Runtime.enable", session)  # it also says again what was printed before we came
        self.tools.send("Target.setAutoAttach", session, autoAttach=True, waitForDebuggerOnStart=False, flatten=True)

    def drop(self, session: str, parent: str | None) -> None:
        self.tools.send("Target.detachFromTarget", parent, sessionId=session)

    def leave(self, session: str | None) -> None:
        """Look away from the whole window."""
        self.on = False
        self.worlds.clear()
        if session:
            try:
                self.tools.send("Target.detachFromTarget", sessionId=session)
            except Gone:
                pass

    def give_up(self) -> None:
        self.tools.give_up()

    def title(self) -> str:
        """Chrome tells of a new address, and not of a new title. So ask."""
        return self.tools.ask("Target.getTargetInfo", targetId=self.target)["targetInfo"]["title"]

    def insert(self, session: str, frame: str, text: str) -> str:
        """Into the game's own field, which it marked. To look and to insert is one step."""
        return self._run(INSERT, session, frame, text, NAME)

    def type(self, its: list[tuple[str, str]], text: str) -> str:
        """Into what has the focus in one of these frames, as if typed. Here the look and the insert are two steps. When a click comes
        between them, nothing lands outside the game: Chrome takes text for this frame's process, and drops it when the focus is in another."""
        for session, frame in its:
            try:
                if self._focused(session, frame):
                    self.ask("Input.insertText", session, typing=True, text=text)
                    return "in"
            except Refused:  # that frame loads again
                self.worlds.pop((session, frame), None)
        return "elsewhere"

    def _focused(self, session: str, frame: str) -> bool:
        return self._run(FOCUSED, session, frame) is True

    def _run(self, code: str, session: str, frame: str, *given: str):
        """Run one of our own functions beside the page's code."""
        where = session, frame
        if not (world := self.worlds.get(where)):
            world = self.worlds[where] = self.ask("Page.createIsolatedWorld", session, typing=True, frameId=frame,
                                                      worldName="taketurn")["executionContextId"]
        return self.ask("Runtime.callFunctionOn", session, typing=True, functionDeclaration=code, executionContextId=world,
                        returnByValue=True, arguments=[{"value": one} for one in given])["result"].get("value")
