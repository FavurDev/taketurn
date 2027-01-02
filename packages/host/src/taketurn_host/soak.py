"""`soak`: one script, many seeds, many game windows at once. https://taketurn.favur.dev/docs/howto.md.

Every window has its own page, its own link and its own loop, and plays at real speed, as `run` does. Each is played by a
process of its own: in one process, Python lets only one of eight loops run at a time, and they held 86 reads a second,
not 120. One queue deals the seeds. A fight goes to disk the moment it ends, so a soak that stops can go on with --resume.
"""

import json
import logging
import math
import multiprocessing
import re
import secrets
import shutil
import statistics
import subprocess
import threading
import time
from collections import Counter, deque
from concurrent.futures import Future, ThreadPoolExecutor
from functools import partial
from pathlib import Path

from taketurn_host import system
from taketurn_host.attempts import Shelf
from taketurn_host.engine import LOADED, Engine, Fight
from taketurn_host.link import Link, game_program, soak_address, start_game, wait_for_page
from taketurn_host.live import value_at
from taketurn_host.project import HostError, Project, Waits
from taketurn_host.script import ScriptError, check
from taketurn_host.story import steps_a_second

log = logging.getLogger("taketurn_host")

MOST = 16  # windows
WIDE, HIGH, ACROSS = 480, 270, 4  # each window's page, and how many stand side by side
WITHIN = 1.5  # meters. Fights lost this near to one spot make a heap
HEAP = 5  # fights. A smaller heap says nothing
LONGEST = 600  # seconds. A fight that has not ended by then never will
PAUSE = 100  # ms. The script saw nothing for this long, because the PC stood still. A step of the foot can land in that time. Such a fight
# is thrown out while other windows play too: fewer of them may be all it takes. The last window counts it, as `run` does
GIVE_UP = 3  # failures in a row, and a window stays closed
HOLDS = 0.95  # of the reads we ask for. Below this a window did not keep up
MARK = re.compile(r"TakeTurnSoak/(\S+)")
NO_WAY = ("A soak opens windows of its own, and I do not know how to start your game.",
          'add "url" to taketurn.json: its address, or its program')
GONE = "The window's own process stopped.", "taketurn-host soak --resume"
AGAIN = "The game's page loaded again in the middle of a fight."
STILL = ("A dev server does that when a file is saved. With Vite, put server: { hmr: false } in vite.config, and a save waits "
         "until the game is opened again.")
NEAR = 0.2  # seconds. The same press in two fights that are one and the same can lie this far apart
FEW = 8  # fights. Fewer say nothing about the seed
PLAYED = ("won", "died", "crashed", "stopped")  # a fight that counts. stopped: it was still going after LONGEST


class Fighter(Engine):
    """The engine of `run`, for one window of a soak. No attempt number, no picture, no story, and a script that stays
    as it was at the start."""

    def __init__(self, link: Link):
        super().__init__(link)
        self.shelf = Shelf(link.project.data)  # a place to work in. What we keep goes to the soak's own folder
        self.runs = []
        self.its = ""  # the script in the project. We play a copy of it, and the files beside it are there
        self.alone = False  # no other window plays
        self.stood = 0.0  # ms. The longest that the script saw nothing, in this fight

    def _whole(self, named: str) -> Path:
        return super()._whole(self.its or named)

    def _watch(self, plan) -> None:
        pass

    def _picture(self, fight, wait, ended) -> None:
        pass

    def _keep_state(self, fight, state, now, must) -> None:
        pass

    def _tell_attempt(self, state, **more) -> None:
        pass

    def _try(self, fight, record) -> dict:
        return {}

    def tell_story(self, n=None, playing=None) -> None:
        pass

    def _ended(self, fight: Fight, state: dict) -> bool:
        stood = max(fight.ticks[-1] if fight.ticks else 0, fight.reads[-1])  # the ms since the last read, or in this one
        self.stood = max(self.stood, stood)
        if not self.alone and (fight.slow_reads or stood > PAUSE):  # not a fair fight, so there is no reason to play it to its end
            self._finish("slow", tape=False)
            return True
        return super()._ended(fight, state)

    def _record(self, result: str, fight: Fight) -> dict:
        ticks = list(fight.ticks)
        return super()._record(result, fight) | {
            "state": fight.state, "stood": round(self.stood), "slow": fight.slow_reads or self.stood > PAUSE,
            "readsASecond": round(1000 * len(ticks) / sum(ticks), 1) if ticks else None}


class Player:
    """One game window of a soak, and the host's side of it. It lives in a process of its own: see Apart."""

    def __init__(self, folder: Path, data: Path, waits: Waits):
        # A folder of its own for the library, Chrome's profile and the fight that plays
        self.project, self.waits = Project(folder, data), waits
        self.link: Link | None = None
        self.engine: Fighter | None = None
        self.chrome: subprocess.Popen | None = None
        self.halted = threading.Event()

    def open(self, url: str, address: str, *flags: str) -> None:
        self.close()
        link = self.link = Link(self.project, self.waits)
        self.engine = Fighter(link)
        link.url, link.address = url, address
        program = game_program(self.project.folder, url)
        link.program = program.name.lower() if program else ""
        began = time.monotonic()
        self.chrome = start_game(link, url, *flags, program=program)
        link.pid = self.chrome.pid
        try:
            wait_for_page(link, url, began)
        except HostError:
            if program and link.last_ask < began:
                raise HostError(
                    "A window of the soak did not say whose it is. A program must add its process id to /connect, as pid.",
                    f"see https://taketurn.favur.dev/docs/commands.md, or look at {link.project.data / 'game.log'}") from None
            raise

    def started(self) -> int | None:
        """The number of the program we started, before its page has found us."""
        return self.chrome.pid if self.chrome else None

    def ask(self, *asked) -> tuple[int, dict]:
        """The page's own /connect, handed on by the host."""
        link = self.link
        return link.ask(*asked) if link else (503, {"error": "starting"})

    def test(self, text: str, name: str, level: int | None, resumed: bool, its: str = "") -> tuple[str, int | None]:
        """Try the script on the level it will play. its: where it is in the project. Answers the game's name, and the level to
        ask it for."""
        about = self.link.game.about
        if resumed and "level" not in about.get("tools", {}).get("reset", {}).get("args", {}):
            level = None  # nobody asked for one. The first half of the soak only wrote down what its tapes say
        self.engine._level(self.link.game, level, {})
        if level is not None:  # a new window starts on the first one
            self.link.reset({"level": level})
            self.link.wait_for_game()
        try:
            check(text, name, self.link.call("get_state"), about["actions"], None, self.waits.rule, self.project.folder / (its or name))
        except ScriptError as error:
            raise HostError(f"{name} does not work yet. {error}", "fix it, then taketurn-host soak") from None
        return about["name"], level

    def play(self, script: str, seed: int, level: int | None, its: str = "", alone: bool = False) -> dict:
        """One fight, live. its: where the script is in the project. alone: no other window plays, so this fight counts however slow the
        PC is. Answers its record, and where its files are."""
        engine = self.engine
        engine.its, engine.alone, engine.stood = its, alone, 0.0
        for old in engine.shelf.attempts.glob("*"):
            old.unlink()
        engine.run({"script": script, "seed": seed, "level": level, "acts": "driver"})
        plan, until, game = engine.plan, time.monotonic() + LONGEST, self.link.game
        tapes = bool(game) and "get_tape" in game.tools  # its page may have left just now. Then the fight ends as stopped, and says why
        while not plan.done.wait(0.25):
            if self.halted.is_set() or self.chrome.poll() is not None:
                engine.stop()
                raise HostError("The game's window closed.", "taketurn-host soak --resume")
            if time.monotonic() > until:
                engine.stop()
                break
        else:
            if plan.error:
                raise plan.error
            if not plan.ended or plan.ended[-1]["result"] == "stopped":
                if plan.ended and LOADED in plan.ended[-1].get("notes", []):
                    raise HostError(AGAIN, "taketurn-host soak --resume")
                raise HostError("The game's page closed, or lost its connection.", "taketurn-host soak --resume")
        record = plan.ended[-1]
        if tapes and record["result"] != "slow" and not engine.shelf.tape(record["n"]):
            raise HostError("The game gave no recording of the fight.", "taketurn-host soak --resume")
        return record | {"files": str(engine.shelf.attempts / str(record["n"]))}

    def halt(self) -> None:
        """Drop the fight that plays."""
        self.halted.set()

    def close(self) -> None:
        if self.engine:
            self.engine.close()
        if self.chrome:
            system.stop(self.chrome)
        if self.link:
            self.link.close()
        self.link = self.engine = self.chrome = None


class Apart:
    """A Player in a process of its own. Its methods are the Player's: each call is a message there and one back."""

    def __init__(self, *given):
        apart = multiprocessing.get_context("spawn")
        self.line, there = apart.Pipe()
        self.process = apart.Process(target=serve, args=(there, *given), daemon=True)
        self.process.start()
        there.close()  # so that the line ends when the process does
        self.lock, self.count, self.waiting, self.gone = threading.Lock(), 0, {}, False
        threading.Thread(target=self._hear, name="soak line", daemon=True).start()

    def __getattr__(self, name: str):
        if name.startswith("_"):
            raise AttributeError(name)
        return partial(self._ask, name)

    def _ask(self, name: str, *args):
        answer: Future = Future()
        with self.lock:
            if self.gone:
                raise HostError(*GONE)
            self.count += 1
            self.waiting[self.count] = answer
            try:
                self.line.send((self.count, name, args))
            except OSError:
                raise HostError(*GONE) from None
        return answer.result()

    def _hear(self) -> None:
        try:
            while True:
                number, answer, wrong = self.line.recv()
                asked = self.waiting.pop(number)
                asked.set_exception(HostError(*wrong)) if wrong else asked.set_result(answer)
        except (EOFError, OSError):
            with self.lock:
                self.gone = True
                for asked in self.waiting.values():
                    asked.set_exception(HostError(*GONE))

    def end(self) -> None:
        with self.lock:
            if not self.gone:
                try:
                    self.line.send(None)
                except OSError:
                    pass
        self.process.join(20)  # it closes its game first
        self.process.kill()


def serve(line, *given) -> None:
    """The other end of Apart. When the host is gone, its line ends, and the game's window closes too."""
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    player, hands = Player(*given), ThreadPoolExecutor(8)

    def do(number: int, name: str, args: tuple) -> None:
        try:
            line.send((number, getattr(player, name)(*args), None))
        except HostError as error:
            line.send((number, None, (error.answer["error"], error.answer["try"], error.answer["code"])))
        except Exception as error:
            log.exception("soak: %s", name)
            line.send((number, None, (f"Something broke in the host: {type(error).__name__}.", "look at the end of host.log")))

    try:
        while asked := line.recv():
            hands.submit(do, *asked)
    except (EOFError, OSError):
        pass
    player.halt()
    player.close()


class Window:
    """Which window it is, and the player in it."""

    def __init__(self, soak: "Soak", number: int):
        self.soak, self.number, self.player = soak, number, None
        self.key = f"{number}-{secrets.token_hex(6)}"  # its page says this when it asks for us

    def open(self) -> None:
        self.close()
        host, at = self.soak.host, self.number - 1
        self.player = Apart(self.soak.folder, host.place / "soak" / str(self.number), host.waits)
        self.player.open(
            self.soak.url, self.soak.address, f"--window-size={WIDE + 16},{HIGH + 39}",
            f"--window-position={at % ACROSS * (WIDE + 16)},{at // ACROSS * (HIGH + 39)}",
            f"--user-agent=Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36 TakeTurnSoak/{self.key}")

    def close(self) -> None:
        player, self.player = self.player, None
        if player:
            try:
                player.close()
            except HostError as error:  # its process is gone already
                log.warning("soak window %s: %s", self.number, error)
            finally:
                player.end()


class Kinds:
    """Which fights were one and the same: the same actions in the same order, each at almost the same moment."""

    def __init__(self):
        self.first: list[tuple[int, list]] = []  # of each kind: its first seed, and the inputs

    def like(self, seed: int, inputs: list, rate: float = 60) -> int:
        """The first seed that played as this one did, or this one."""
        near = NEAR * rate
        for first, its in self.first:
            if len(its) == len(inputs) and all(one[1:] == two[1:] and abs(one[0] - two[0]) <= near
                                               for one, two in zip(its, inputs, strict=True)):
                return first
        self.first.append((seed, inputs))
        return seed


class Soak:
    def __init__(self, host, folder: Path, args: dict):
        """A new soak, or with args["resume"] an old one that goes on. Nothing opens yet."""
        self.host, self.folder = host, folder
        config = host.link.project.config()
        self.watched = config.get("soak", {})
        if args.get("resume"):
            self.place = find(folder, args["resume"])
            self.head, self.fights = read(self.place)
            self.head |= {"sessions": args.get("sessions") or self.head.pop("fewest", None) or self.head["sessions"], "problems": []}
            self.head.pop("fewest", None)
            self.script = self.place / "script.py"
            runs = self.place / "runs.jsonl"
            if runs.is_file() and not runs.read_bytes().endswith(b"\n"):  # a host that died left half a line. Its seed is played again
                runs.write_text("".join(json.dumps(one) + "\n" for one in self.fights), encoding="utf-8", newline="\n")
        else:
            named = args.get("script") or config.get("script") or "taketurn/script.py"
            if not (folder / named).is_file():
                raise HostError(f"There is no {named} yet.", "write one, then taketurn-host soak")
            try:  # before a window opens
                check((folder / named).read_text(encoding="utf-8-sig", errors="replace"), named, None, {}, None, host.waits.rule, folder / named)
            except ScriptError as error:
                raise HostError(f"{named} does not work yet. {error}", "fix it, then taketurn-host soak") from None
            self.place, self.script, self.fights = None, folder / named, []
            self.head = {
                "soak": 1, "id": None, "game": None, "build": None, "script": Path(named).as_posix(), "version": None,
                "acts": "driver", "address": None, "level": args.get("level"),
                "seeds": {"from": args.get("from_seed") or 1, "count": args.get("seeds") or 0},
                "sessions": args.get("sessions") or 8, "started": round(time.time() * 1000), "ended": None, "hours": 0, "rate": config.get("rate"),
                "again": 0, "late": 0, "stood": 0, "problems": []}
        if self.head["seeds"]["count"] < 1:
            raise HostError("How many seeds should I play?", "taketurn-host soak --seeds 40 --sessions 4")
        if not 1 <= self.head["sessions"] <= MOST:
            raise HostError(f"I can open 1 to {MOST} windows, not {self.head['sessions']}.", "taketurn-host soak --seeds 1000 --sessions 8")
        first, count = self.head["seeds"]["from"], self.head["seeds"]["count"]
        played = {one["seed"] for one in self.fights}
        self.queue = deque(seed for seed in range(first, first + count) if seed not in played)
        if not self.queue:
            raise HostError(f"Soak {self.head['id']} is done: each seed was played.", f"taketurn-host soak --report {self.head['id']}")
        if args.get("resume"):
            self.url, self.address = self.head["url"], self.head["address"]
        else:
            given = host.link.url or config.get("url")
            if not given:
                raise HostError(*(NO_WAY if host.link.game else (
                    "I do not know the game's address.", "taketurn-host open http://localhost:5173")))
            if game_program(folder, given):
                self.url, self.address = given, ""
            else:
                self.url, self.address = soak_address(given, self.watched.get("switches", ""))
            self.head |= {"url": self.url, "address": self.address}
        self.hours, self.level, self.began = args.get("hours"), None, time.time()
        self.lock = threading.RLock()
        self.played_before = self.head["hours"]
        self.kinds = Kinds()
        for one in self.fights:  # a soak that goes on
            if one.get("like") == one["seed"] and (old := self._tape(one["seed"])):
                self.kinds.like(one["seed"], old["inputs"], steps_a_second(old))
        self.most = self.live = 0  # windows: how many may play, and how many do. Fewer once the PC is too slow for them
        self.in_a_row = 0  # fights thrown out, with none that counted in between
        self.playing: dict[int, int] = {}  # window: seed
        self.stopping = False
        self.done = threading.Event()
        self.windows: list[Window] = []

    def begin(self) -> dict:
        """Open the first window and try the script there, so a mistake is told at once. Then all of them play."""
        if not game_program(self.folder, self.url):
            self.host._wait_for_address(self.url, self.host.link.project.config().get("start"), self.host.link)
        self.windows = [Window(self, 1 + i) for i in range(min(self.head["sessions"], len(self.queue)))]
        first = self.windows[0]
        try:
            first.open()
            text = self.script.read_text(encoding="utf-8-sig", errors="replace")
            game, self.level = first.player.test(text, self.script.name, self.head["level"], bool(self.place), self.head["script"])
        except BaseException:
            first.close()
            self.done.set()
            raise
        if not self.place:
            self._make_folder(text, game)
        self.began = time.time()
        self.most = self.live = len(self.windows)
        self._save()
        threads = [threading.Thread(target=self._live, args=(one,), name=f"soak {one.number}", daemon=True)
                   for one in self.windows]
        for thread in threads:
            thread.start()
        threading.Thread(target=self._finish, args=(threads,), name="soak", daemon=True).start()
        return {"id": self.head["id"], "seeds": self.head["seeds"]["count"], "left": len(self.queue) + len(self.playing),
                "sessions": len(self.windows), "folder": str(self.place), "running": True}

    def _make_folder(self, text: str, game: str) -> None:
        shelf = Shelf(self.folder)
        self.head |= {"version": shelf.version(text), "game": game}
        root, day = shelf.root / "soaks", time.strftime("%Y-%m-%d")
        number = 1
        while (root / f"{day}-{number:02}").exists():
            number += 1
        self.head["id"] = f"{day}-{number:02}"
        self.place = root / self.head["id"]
        for name in ("tapes", "lost"):
            (self.place / name).mkdir(parents=True)
        self.script = self.place / "script.py"  # a save while it runs must not change half of the fights
        self.script.write_text(text, encoding="utf-8", newline="\n")

    # One window's thread

    def _live(self, window: Window) -> None:
        failed = 0
        while (seed := self._deal(window)) is not None:
            try:
                if not window.player:
                    window.open()
                if self.done.is_set():  # close came while the window opened, and did not see its player
                    break
                self._keep(window, seed, window.player.play(str(self.script), seed, self.level, self.head["script"], self.live == 1))
                failed = 0
            except Exception as error:
                words = error.answer["error"] if isinstance(error, HostError) else f"Something broke in the host: {type(error).__name__}."
                if self.done.is_set():
                    break
                failed += 1
                log.warning("soak window %s, seed %s: %s", window.number, seed, words, exc_info=not isinstance(error, HostError))
                with self.lock:
                    self.queue.appendleft(seed)  # nobody saw how it ends, so it is played from the start
                    self.playing.pop(window.number, None)
                    if failed == GIVE_UP:
                        self.head["problems"].append(f"Window {window.number} stopped. {words}")
                        self.live -= 1
                        break
                window.close()
        with self.lock:
            self.playing.pop(window.number, None)
        window.close()

    def _deal(self, window: Window) -> int | None:
        with self.lock:
            late = self.hours and time.time() - self.began > self.hours * 3600
            if self.stopping or late or not self.queue or self.live > self.most:
                self.live -= 1
                return None
            self.playing[window.number] = self.queue.popleft()
            return self.playing[window.number]

    def _keep(self, window: Window, seed: int, record: dict) -> None:
        """Write a fight down, or give its seed back when the PC was too slow for it. When all that the windows play is thrown out, half
        of them close. The last one plays on alone, and there each fight counts, so a soak always gets to its end."""
        if record["result"] == "slow":
            with self.lock:
                self.head["again"] += 1
                self.head["late"] = self.head.get("late", 0) + (record["stood"] <= PAUSE)
                self.head["stood"] = max(self.head.get("stood", 0), record["stood"])
                self.queue.append(seed)
                self.in_a_row += 1
                if self.in_a_row >= self.most > 1:
                    self.most, self.in_a_row = self.most // 2, 0
                    self.head["fewest"] = self.most
                self._save()
            return
        state, place = record["state"], self.watched.get("place")
        line = {"seed": seed, "won": record["result"] == "won", "result": record["result"], "seconds": record["seconds"],
                "killedBy": record["killedBy"]}
        if self.watched.get("stage"):
            line["stage"] = value_at(state, self.watched["stage"])
        if place:
            line["end"] = [value_at(state, path) for path in place]
        line |= {"endedAt": round(time.time() * 1000), "session": window.number, "hash": record["hash"],
                 "readsASecond": record["readsASecond"], "lateReads": record["readMs"]["late"]}
        if record["slow"]:
            line["slow"] = True
        if record.get("crash"):
            line["crash"] = record["crash"]
        tape, kept = {}, Path(f"{record['files']}.tape.json")
        if kept.is_file():  # moved, not renamed: the project may be on another disk
            tape = json.loads(kept.read_text(encoding="utf-8"))
            with self.lock:
                line["like"] = self.kinds.like(seed, tape["inputs"], steps_a_second(tape))
            shutil.move(kept, self.place / "tapes" / f"{seed}.json")
        if not line["won"]:
            shutil.move(f"{record['files']}.log.jsonl", self.place / "lost" / f"{seed}.log.jsonl")
        with self.lock:
            with (self.place / "runs.jsonl").open("a", encoding="utf-8", newline="\n") as file:
                file.write(json.dumps(line) + "\n")
            self.fights.append(line)
            self.in_a_row = 0
            if tape:
                self.head |= {"game": tape.get("game") or self.head["game"], "build": tape.get("build"), "level": tape.get("level")}
            self._save()

    def _tape(self, seed: int) -> dict | None:
        try:
            return json.loads((self.place / "tapes" / f"{seed}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    # The whole soak

    def _save(self, whole: bool = False) -> None:
        with self.lock:
            now = time.time()
            self.head |= {"hours": round(self.played_before + (now - self.began) / 3600, 3), "ended": round(now * 1000) if whole else None}
            write(self.place, summary(self.head, self.fights) if whole else self.head)

    def _finish(self, threads: list[threading.Thread]) -> None:
        for thread in threads:
            thread.join()
        try:
            self._save(whole=True)
        finally:
            self.done.set()

    def stop(self) -> dict:
        """No new fight. The ones in play go on to their end."""
        with self.lock:
            self.stopping = True
            return {"soak": self.head["id"], "playing": len(self.playing)}

    def close(self) -> None:
        """Now. The fights in play are dropped, and --resume plays them from the start."""
        self.stopping = True
        if self.done.is_set():
            return
        self.done.set()
        for window in self.windows:
            if player := window.player:
                threading.Thread(target=self._halt, args=(player,), daemon=True).start()
        until = time.monotonic() + 30  # each window's thread sees it, and shuts it
        while any(one.player for one in self.windows) and time.monotonic() < until:
            time.sleep(0.05)
        if self.place:
            self._save(whole=True)

    @staticmethod
    def _halt(player) -> None:
        try:
            player.halt()
        except HostError:  # gone already
            pass

    def asker(self, agent: str):
        """What answers the page that asks, by the window it is in."""
        found = MARK.search(agent)
        return next((one.player.ask for one in self.windows if one.player and found and one.key == found[1]), None)

    def ask_program(self, otherwise, *asked) -> tuple[int, dict]:
        """The same for a program, by its number: the last thing in asked. otherwise: when it is not one of ours."""
        for one in self.windows:
            try:
                if (player := one.player) and player.started() == asked[-1]:
                    return player.ask(*asked)
            except HostError:  # that window has just closed
                continue
        return otherwise(*asked)

    def report(self) -> dict:
        with self.lock:
            return summary(self.head, self.fights) | {"running": not self.done.is_set(), "playing": dict(self.playing)}


# What a soak found. All of it is worked out from soak.json's head and runs.jsonl


def summary(head: dict, fights: list[dict]) -> dict:
    lost = [one for one in fights if one["result"] == "died"]
    rates = [one["readsASecond"] for one in fights if one.get("readsASecond")]
    ended = Counter(one["result"] for one in fights)
    found = head | {
        "runs": len(fights), **{result: ended[result] for result in PLAYED}, "left": head["seeds"]["count"] - len(fights),
        "slow": [one["seed"] for one in fights if one.get("slow")],
        "byCause": dict(Counter(str(one["killedBy"]) for one in lost).most_common())}
    if fights and all("like" in one for one in fights):
        found["different"] = len({one["like"] for one in fights})
    if any("stage" in one for one in fights):
        found["byStage"] = {str(stage): count for stage, count in sorted(Counter(one.get("stage") for one in lost).items(), key=str)}
    if any("end" in one for one in fights):
        found["worst"] = heap(lost, len(fights))
    return found | {
        "seconds": {result: {"middle": round(statistics.median(times), 1), "shortest": min(times), "longest": max(times)}
                    for result in ("won", "died") if (times := [one["seconds"] for one in fights if one["result"] == result])},
        "readsASecond": {"middle": round(statistics.median(rates), 1), "lowest": min(rates)} if rates else None,
        "fights": fights}


def heap(lost: list[dict], runs: int) -> dict | None:
    """The spot with the most lost fights within WITHIN meters of it. The spot is where one of them ended, the first when two are as
    bad, so anyone can count the heap again."""
    placed = [one for one in lost if None not in (one.get("end") or [None])]
    best: list[dict] = []
    for spot in placed:
        near = [one for one in placed if math.dist(one["end"], spot["end"]) <= WITHIN]
        if len(near) > len(best):
            best, at = near, spot["end"]
    if not best:
        return None
    return {"at": at, "within": WITHIN, "count": len(best), "share": round(len(best) / runs, 3),
            **{key: Counter(one.get(key) for one in best).most_common(1)[0][0] for key in ("killedBy", "stage")},
            "seconds": round(statistics.median(one["seconds"] for one in best), 1)}


def write(place: Path, what: dict) -> None:
    new = place / ".soak.json.new"  # whole or not at all
    new.write_text(json.dumps(what), encoding="utf-8")
    for _ in range(20):
        try:
            new.replace(place / "soak.json")
            return
        except PermissionError:  # Windows: somebody reads it now
            time.sleep(0.05)
    log.warning("soak.json is held by another program")


def read(place: Path) -> tuple[dict, list[dict]]:
    """The head, and each fight that was played. A host that died in the middle may leave half a last line."""
    fights = []
    if (file := place / "runs.jsonl").is_file():
        for line in file.read_text(encoding="utf-8").splitlines():
            try:
                fights.append(json.loads(line))
            except ValueError:
                log.warning("half a line in %s", file)
    return json.loads((place / "soak.json").read_text(encoding="utf-8")), fights


def find(folder: Path, id_: str) -> Path:
    """The folder of a soak. "last" is the newest one."""
    there = sorted(one.name for one in (folder / ".taketurn" / "soaks").glob("*") if (one / "soak.json").is_file())
    if id_ == "last" and there:
        id_ = there[-1]
    if id_ not in there:
        raise HostError(f"There is no soak {id_}." if there else "There is no soak yet.",
                        f"taketurn-host soak --report {there[-1]}" if there else "taketurn-host soak --seeds 40 --sessions 4")
    return folder / ".taketurn" / "soaks" / id_


def report(folder: Path, id_: str) -> dict:
    """An old soak, from its files."""
    place = find(folder, id_)
    maker = next((file for up in folder.parents if (file := up / "core" / "make-map.ts").is_file()), None)
    found = summary(*read(place)) | {"running": False, "playing": {}, "folder": str(place)}
    if maker and found.get("worst"):  # our own games have a map
        found["map"] = f"node {maker.as_posix()} {found['game']} {place.as_posix()} --soak --grow"
    return found


def words(data: dict) -> str:
    """The report, for a person."""
    runs, hours = data["runs"], data["hours"]
    long = f"{hours:.1f} h" if hours >= 1 else f"{max(1, round(hours * 60))} min"
    more = "".join(f" {name} {data[key]}." for key, name in (("crashed", "Crashed"), ("stopped", "Never ended")) if data[key])
    lines = [f"{runs:,} fight{'s' * (runs != 1)} on {data['sessions']} window{'s' * (data['sessions'] != 1)} in {long}. "
             f"Won {data['won']:,}. Lost {data['died']:,}.{more}"]
    worst = data.get("worst")
    if worst and worst["count"] >= HEAP:
        stage = f", phase {worst['stage']}" if worst["stage"] is not None else ""
        cause = str(worst["killedBy"] or "no cause").capitalize()
        lines.append(f"{worst['count']} ended on one spot: {worst['share']:.0%} of all fights. {cause}{stage}, about {worst['seconds']:.0f} s in.")
    elif "worst" in data and data["died"]:
        lines.append("No one spot stands out.")
    if runs >= FEW and data.get("different", runs) * 2 <= runs:
        lines.append(f"Only {data['different']} of these {runs:,} fights {'was' if data['different'] == 1 else 'were'} different. In the others the "
                     "script did the same things at the same moments. Let a seed change what comes, when, and how much.")
    if data["again"]:
        why = f" It stood still for {data['stood']} ms, and {PAUSE} is the most." if data.get("stood", 0) > PAUSE else ""
        lines.append(f"{data['again']} thrown out, because the PC was too slow for a fair fight.{why}")
    if fewest := data.get("fewest"):
        lines.append(f"So I went down from {data['sessions']} windows to {fewest}. Next time: --sessions {fewest}")
    if many := len(data.get("slow") or ()):
        lines.append(f"{many} of the fights had such a moment too. {'They count' if many > 1 else 'It counts'}, as with taketurn-host run, because "
                     "only one window was left.")
    if data.get("late", data["again"]) and not data.get("rate"):
        lines.append('If your game answers once a frame, add "rate": 60 to taketurn.json, with its own number.')
    wanted = min(120, data.get("rate") or 120)  # a game that answers once a frame gives no more than that
    if (rate := data["readsASecond"]) and rate["middle"] < HOLDS * wanted:
        many = data["sessions"]
        fewer = f" Try fewer: --sessions {many // 2}" if many > 1 and not data.get("fewest") else ""
        lines.append(f"This PC held {rate['middle']:.0f} reads a second on {many} window{'s' * (many != 1)}, not {wanted:g}.{fewer}")
    lines += [*data["problems"], *[STILL] * any(AGAIN in one for one in data["problems"])]
    if data["left"] and not data["running"]:
        lines.append(f"{data['left']:,} seed{'s' * (data['left'] != 1)} left. Go on: taketurn-host soak --resume {data['id']}")
    if data.get("map"):
        lines.append(f"Map it: {data['map']}")
    return "\n".join(lines)


def progress(data: dict) -> str:
    """How far a soak is. The fights in play and the ones thrown out tell a soak that goes on from one that hangs."""
    playing = f" {len(data['playing'])} in play." if data.get("playing") else ""
    return (f"SOAK: {data['runs']:,} of {data['seeds']['count']:,}. {data['died']:,} lost.{playing}"
            + (f" {data['again']:,} thrown out: the PC was too slow." if data["again"] else ""))
