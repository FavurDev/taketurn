"""`test watch`: every saved test again after each change to the game. https://taketurn.favur.dev/docs/howto.md.

It lives in the host, so a terminal and an agent get the same rounds. A round takes its turn with the other commands, so
two never overlap. It only looks: it never changes a file of the game, and never fixes one.
"""

import logging
import os
import re
import threading
import time
from collections import deque
from pathlib import Path

from watchfiles import Change, DefaultFilter, watch

from taketurn_host import saved, system
from taketurn_host.project import HostError

log = logging.getLogger("taketurn_host")

SKIP = {"node_modules", "dist", "taketurn"}  # and every folder with a dot in front
KEEP = 50  # rounds
WAIT = 100  # seconds. What test_results waits at most
NOTICE = 0.4  # seconds. A save made just before someone asks is seen first
COLORS = re.compile(r"\x1b\[[0-9;]*m")
CLOCK = re.compile(r"^[\d:]+( [AP]M)? ")
BROKEN = re.compile(r"\berror\b", re.IGNORECASE)


class Ours(DefaultFilter):
    """The files of the game: not what a build, a tool or this host writes."""

    def __init__(self, folders: list[Path]):
        super().__init__()
        self.folders = folders

    def __call__(self, change: Change, path: str) -> bool:
        # Only what is below a watched folder can rule a file out: the folder itself may lie anywhere, .claude/worktrees too.
        below = [Path(path).relative_to(one) for one in self.folders if Path(path).is_relative_to(one)]
        return any(not any(part in SKIP or part.startswith(".") for part in one.parts) for one in below) and (
            super().__call__(change, path)) and not os.path.isdir(path)


class Watcher:
    """The rounds of one project, and the thread that sees its files change."""

    def __init__(self, host):
        self.host = host
        self.news = threading.Condition()  # guards what follows
        self.rounds: deque[dict] = deque(maxlen=KEEP)
        self.last = 0  # the number of the last round
        self.running = False
        self.pending: dict[str, set[Change]] = {}  # saved since the last round began
        self.saved_at = 0.0
        self.began = 0.0  # when we began to watch, by the PC's clock
        self.since: dict[str | None, set[str]] = {}  # for each test, the files changed since it passed. None: the load
        self.stopped: threading.Event | None = None  # None while nobody watches
        self.thread: threading.Thread | None = None
        self.dead = None  # the page that did not come back
        self.told: int | None = None  # how much of the dev server's log we have read

    @property
    def on(self) -> bool:
        return bool(self.stopped)

    # Asked by a command

    def turn(self, args: dict) -> dict:
        """Watch, and play one round now, so it is known what passes before anyone changes a thing. Or stop."""
        self.off()
        if not args.get("on", True):
            return {"on": False}
        names, folders = self._names(args.get("name")), self._folders()
        self.stopped, self.pending, self.began = threading.Event(), {}, time.time()
        self.thread = threading.Thread(target=self._look, args=(folders, args.get("name"), self.stopped), daemon=True,
                                       name="watch")
        self.thread.start()
        return {"on": True, "watching": [self.folder.name if one == self.folder else name_of(self.folder, one) for one in folders],
                "tests": names,
                **(self.play(args.get("name")) or {"round": None, "results": []})}

    def off(self) -> None:
        if not self.stopped:
            return
        self.stopped.set()
        self.thread.join(2)
        with self.news:
            self.stopped, self.pending = None, {}
            self.news.notify_all()

    def results(self, after: int | None = None, wait_s: float | None = None, each: bool = False) -> dict:
        """The newest round after that one, once no save waits for its own round. Each: the next one, whatever waits."""
        until = time.monotonic() + min(WAIT, WAIT if wait_s is None else max(0, wait_s))
        time.sleep(NOTICE)
        with self.news:
            if after is None or after > self.last:  # a number from a host that is gone
                after = 0
            while True:
                there = [one for one in self.rounds if one["round"] > after]
                if there and (each or not (self.pending or self.running)):
                    return there[0 if each else -1]
                if not self.on and not self.running:
                    raise HostError("Nobody watches the game's files.", "taketurn-host test watch")
                if (left := until - time.monotonic()) <= 0:
                    return {"round": None}
                self.news.wait(min(left, 1))

    # One round

    def play(self, name: str | None = None, changed: set[str] | None = None) -> dict | None:
        """Load the newest build and play the tests. None when a later save made this round worth nothing."""
        names, began = self._names(name), time.monotonic()
        with self.news:
            self.running, number = True, self.last + 1
        try:
            for one in (None, *names):
                self.since.setdefault(one, set()).update(changed or ())
            self.host.engine.wait_for_picture()
            if self.told is None:
                self._complaint()  # what it said before is old
            if why := self._load():
                if self._overtaken():
                    return None
                results = [{"test": None, "name": None, "result": "failed", "loaded": False, "failures": [why],
                            "changed": sorted(self.since[None]), "round": number}]
            else:
                self.since[None] = set()
                results = []
                for one in names:
                    try:
                        found = saved.check(self.host.engine, one, changed=sorted(self.since[one]), round=number)
                    except HostError as error:
                        if self._overtaken():  # the page went to load a newer build
                            return None
                        found = {"test": f"test_{one}", "name": one, "result": "failed", "failures": [said(error)],
                                 "changed": sorted(self.since[one]), "round": number}
                    if found["result"] == "passed":
                        self.since[one] = set()
                    results.append(found)
            passed = sum(one["result"] == "passed" for one in results)
            done = {"round": number, "passed": passed, "failed": len(results) - passed,
                    "seconds": round(time.monotonic() - began, 1), "results": results}
            with self.news:
                self.last = number
                self.rounds.append(done)
            return done
        finally:
            with self.news:
                self.running = False
                self.news.notify_all()

    def _load(self) -> str | None:
        """The page loads the newest build. Answers why not, when no game comes back."""
        link, waits = self.host.link, self.host.waits
        self.host.engine.stop()
        game = link.game
        try:
            if not game or game.page is self.dead or "reload" not in game.tools:  # nobody to ask, so open it again
                if game and game.page is not self.dead and not (link.url or link.project.config().get("url")):
                    raise HostError("I cannot start your game again with its newest build.",
                                    'add "url" to taketurn.json: its address, or its program')
                if callable(self.host.open(self.folder, link.url or None, who="agent" if self.host.account else "player")):  # it would wait for somebody to start it
                    raise HostError("I do not know the game's address.", "start your game, then taketurn-host open")
                return None
            try:
                link.call("reload")
            except HostError as error:  # a dev server may have told the page first
                log.info("reload: %s", error)
            until = time.monotonic() + waits.back
            while not link.game or link.game.page is game.page:
                if time.monotonic() > until or link.closed:
                    self.dead = game.page
                    raise HostError(f"The page did not come back in {waits.back:g} s.", "look at the page's console")
                if self._overtaken():
                    self.dead = game.page
                    return "A newer save came."
                time.sleep(0.02)
            return None
        except HostError as error:
            return self._complaint() or said(error)
        finally:
            self._complaint()  # what it says from here on belongs to the next round

    def _complaint(self) -> str | None:
        """What the dev server said is wrong, when we started it: the file, the line and the mistake."""
        try:
            with (self.host.link.project.data / "start.log").open("rb") as file:
                file.seek(self.told or 0)
                new = file.read()
                self.told = file.tell()
        except OSError:
            self.told = 0
            return None
        said = COLORS.sub("", new.decode(errors="replace")).replace(f"{self.folder.as_posix()}/", "")
        lines = [line for line in said.splitlines() if not line.lstrip().startswith("Plugin:")]
        first = next((i for i, line in enumerate(lines) if BROKEN.search(line)), None)
        return None if first is None else CLOCK.sub("", " ".join(" ".join(lines[first:first + 2]).split()))[:400]

    # The files

    @property
    def folder(self) -> Path:
        return self.host.link.project.folder

    def _names(self, name: str | None) -> list[str]:
        there = saved.names(self.host.engine)
        if not there:
            raise HostError("There is no saved test yet.", "taketurn-host test save <name>")
        if name and name not in there:
            raise HostError(f'There is no test called "{name}". There are: {", ".join(there)}.', "taketurn-host test")
        return [name] if name else there

    def _folders(self) -> list[Path]:
        folders = [(self.folder / one).resolve() for one in self.host.link.project.config().get("watch") or ["."]]
        if gone := [one for one in folders if not one.exists()]:
            raise HostError(f'taketurn.json says to watch {name_of(self.folder, gone[0])}, and it is not there.',
                            'fix "watch" in taketurn.json')
        return folders

    def _overtaken(self) -> bool:
        with self.news:
            return bool(self.pending)

    def _look(self, folders: list[Path], name: str | None, stopped: threading.Event) -> None:
        """See each save. A round starts when nothing has changed for a while, and no other round runs."""
        for saves in watch(*folders, watch_filter=Ours(folders), stop_event=stopped, step=50, debounce=200,
                           rust_timeout=100, yield_on_timeout=True, raise_interrupt=False):
            if stopped.is_set():
                return
            with self.news:
                saves = {(change, path) for change, path in saves if not _old(path, self.began)}
                for change, path in saves:
                    self.pending.setdefault(path, set()).add(change)
                if saves:
                    self.saved_at = time.monotonic()
                if self.running or not self.pending or time.monotonic() - self.saved_at < self.host.waits.settle:
                    continue
                # An editor writes a file beside the real one and moves it there. That one is no change of the game.
                changed = {name_of(self.folder, path) for path, how in self.pending.items()
                           if Change.added not in how or os.path.exists(path)}
                self.pending, self.running = {}, bool(changed)
            if changed:
                self.host.commands.submit(self._again, name, changed, stopped)

    def _again(self, name: str | None, changed: set[str], stopped: threading.Event) -> None:
        try:
            if not stopped.is_set():
                self.play(name, changed)
        except Exception as error:  # the next save gets its round all the same
            log.log(logging.INFO if stopped.is_set() or isinstance(error, HostError) else logging.ERROR,
                    "round: %s", error, exc_info=not isinstance(error, HostError))
        finally:
            with self.news:
                self.running = False
                self.news.notify_all()


def _old(path: str, began: float) -> bool:
    """A save from before we watched. macOS tells of those too, and the first round has them already."""
    try:
        return system.MAC and os.stat(path).st_ctime < began  # not its own time: a file that is moved here keeps an old one
    except OSError:  # it is gone, and that is news
        return False


def name_of(folder: Path, path) -> str:
    """A path as a person writes it, from the project's folder."""
    try:
        return Path(os.path.relpath(path, folder)).as_posix()
    except ValueError:  # another drive
        return Path(path).as_posix()


def said(error: HostError) -> str:
    return f"{error.answer['error']} Try: {error.answer['try']}"
