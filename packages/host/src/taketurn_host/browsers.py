"""Which browser shows a web game, and what every one of them answers to.

There are two: Chrome, and a window of our own around a web view. The rest of the host knows only what is in this file.
A browser opens a window and gives a Surface. Which browser it is: what the command asks for, or else what the player chose once, or
else auto. A choice that does not work says why. It never becomes the other one by itself.
"""

import json
import logging
import subprocess
from pathlib import Path
from typing import Protocol

from taketurn_host import system
from taketurn_host.project import HostError

log = logging.getLogger("taketurn_host")
NAMES = ("auto", "webview", "chrome")
# The systems where auto opens our own window. A person puts one in after that system passed every check, on real computers.
# On a Mac it does so in any case, because the host cannot play in Chrome there
QUALIFIED: frozenset[str] = frozenset()


class Surface:
    """One open window, and the program behind it. This one is any program with a window. A game that runs by itself needs no more."""

    browser = ""  # its name, as in NAMES. Empty for a game's own program
    version: str | None = None  # of the browser
    handle = ""  # its window, when we know it from the start. Else the title tells
    home = ""  # the site that it was opened for
    view = ""  # the part of the window that is the page, when a picture is taken of that part alone
    foot = 0  # rows of its inside, from the bottom, that are not the game's
    turns = 0  # how often it showed something that is not the game, or changed its own part

    def __init__(self, program: subprocess.Popen):
        self.program = program

    @property
    def pid(self) -> int:
        return self.program.pid

    @property
    def args(self):
        return self.program.args

    def poll(self) -> int | None:
        return self.program.poll()

    def wait(self, seconds: float | None = None) -> int:
        return self.program.wait(seconds)

    def kill(self) -> None:
        self.program.kill()

    def stop(self) -> None:
        """Close it as a person does, so that it saves what it has to. If it does not go, end it."""
        system.stop(self.program)

    def listed(self) -> list:
        """This window as the library lists one, where the library cannot. Empty when it is closed."""
        return []

    def held(self) -> HostError | None:
        """Why nobody plays or looks in this window now: it shows something that is not the game."""
        return None

    def failure(self) -> HostError | None:
        """The same, once it has lasted a while. A page that loads goes through some of it."""
        return None

    def owns(self, port: int) -> bool:
        """True when a page in this window made the connection from this local port. A browser that cannot tell says yes."""
        return True

    def typing(self) -> bool:
        """Real keys go into the game, as far as the inside of this window decides that."""
        return True

    def sight(self) -> int:
        """Which page the window shows now. Raises when nobody may look at it."""
        return 0

    def see(self, picture, page: int):
        """The game's part of a picture of this window. page: what sight said before it was taken."""
        return picture


class Browser(Protocol):
    name: str

    def missing(self) -> HostError | None:
        """What this computer lacks for it. It only looks, and starts nothing."""

    def open(self, link, url: str, *more: str) -> Surface:
        """Open the game. more: flags for the browser, which only Chrome takes."""

    def profile_for(self, home: Path, url: str) -> Path:
        """The saved browser for this site, in the folder of whoever plays."""

    def sign_in(self, link, url: str, *more: str) -> Surface:
        """Open the game's site for the player alone, in the profile that open uses. We look into nothing there."""


def named(name: str) -> Browser:
    if name == "webview":
        from taketurn_host.webview import WebView

        return WebView()
    from taketurn_host.chrome import Chrome

    return Chrome()


def _file(home: Path) -> Path:
    return home / "settings.json"


def _settings(home: Path) -> dict:
    try:
        found = json.loads(_file(home).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        log.warning("settings.json is not readable, so I go on without it")
        return {}
    return found if isinstance(found, dict) else {}


def chosen(home: Path) -> str:
    """What the player chose for every game, or auto."""
    found = _settings(home).get("browser")
    return found if found in NAMES else "auto"


def choose(home: Path, name: str) -> None:
    check(name)
    whole = {**_settings(home), "browser": name}
    new = _file(home).with_suffix(".new")
    new.write_text(json.dumps(whole, indent=2) + "\n", encoding="utf-8")
    new.replace(_file(home))


def check(name: str) -> None:
    if name not in NAMES:
        raise HostError(f'There is no browser called "{str(name)[:40]}". There are: {", ".join(NAMES)}.', "taketurn-host browser")


def pick(home: Path, asked: str | None = None) -> Browser:
    """The browser for this open."""
    if asked:
        check(asked)
    name = asked or chosen(home)
    if name == "auto":
        name = "webview" if system.OWN or system.name() in QUALIFIED else "chrome"
    return named(name)


def about(home: Path) -> dict:
    """What `taketurn-host browser` says: the choice, what it means here, and what each one lacks."""
    ours = {}
    for name in NAMES[1:]:
        wrong = named(name).missing()
        ours[name] = {"ready": wrong is None, **({} if wrong is None else {"error": wrong.answer["error"], "try": wrong.answer["try"]})}
    return {"chosen": chosen(home), "opens": pick(home).name, "browsers": ours}
