"""What is kept of each attempt, in .taketurn/ in the project: https://taketurn.favur.dev/docs/attempts.md."""

import json
import logging
import queue
import statistics
import threading
import time
from contextlib import suppress
from pathlib import Path

log = logging.getLogger("taketurn_host")
MANY = 5_000_000  # bytes of `do` lines. After this many a new file begins, and one old one is kept
LARGE = 20_000_000  # bytes. After this much, the states of one attempt are kept once a second


class Shelf:
    """.taketurn/ in one project."""

    def __init__(self, project: Path):
        self.root = project / ".taketurn"
        self.attempts, self.versions = self.root / "attempts", self.root / "versions"

    def open(self) -> None:
        for folder in (self.attempts, self.versions):
            folder.mkdir(parents=True, exist_ok=True)
        # Git leaves this folder out by itself, so the user's own .gitignore stays as it is.
        if not (self.root / ".gitignore").exists():
            (self.root / ".gitignore").write_text("*\n")

    def numbers(self) -> list[int]:
        """The attempts there are, oldest first. A log with no record is an attempt that a dead host left."""
        names = {file.name.split(".")[0] for file in self.attempts.glob("*.json*")}
        return sorted(int(name) for name in names if name.isdecimal())

    def read(self, n: int) -> dict | None:
        return _json(self.attempts / f"{n}.json")

    def tape(self, n: int) -> dict | None:
        return _json(self.attempts / f"{n}.tape.json")

    def states(self, n: int) -> Path:
        """What the game shared on the way, about 10 times a second. The last line is how it ended."""
        return self.attempts / f"{n}.states.jsonl"

    def last_state(self, n: int) -> dict | None:
        """The whole state the attempt ended with."""
        return found[0][1] if (found := self.all_states(n, last=1)) else None

    def all_states(self, n: int, last: int | None = None) -> list[tuple[float, dict]]:
        """Every (t, state) of an attempt, or the last few. A dead host may have left half a line at the end."""
        try:
            lines = self.states(n).read_bytes().splitlines()
        except OSError:
            return []
        found = []
        for line in reversed(lines):
            if last and len(found) == last:
                break
            try:
                one = json.loads(line)
            except ValueError:
                continue
            found.append((one["t"], one["state"]))
        return found[::-1]

    def write(self, n: int, kind: str, what: dict) -> None:
        (self.attempts / f"{n}{kind}").write_text(json.dumps(what), encoding="utf-8")

    def did(self, line: dict) -> None:
        """Write down one `do`, or a reset, with what the game answered."""
        self.open()
        file = self.root / "did.jsonl"
        if file.is_file() and file.stat().st_size > MANY:
            file.replace(self.root / "did.old.jsonl")
        with file.open("a", encoding="utf-8", newline="\n") as out:
            out.write(json.dumps({"at": round(time.time(), 1), **line}) + "\n")

    def history(self) -> list[dict]:
        """Every line that did() wrote, oldest first, with its number."""
        try:
            lines = (self.root / "did.jsonl").read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        found = []
        for n, line in enumerate(lines, 1):
            with suppress(ValueError):  # a host that died left half a line, and the next one may stand behind it
                found.append({"n": n, **json.loads(line)})
        return found

    def list(self, last: int | None = None) -> list[dict]:
        """Every attempt, oldest first. The best one of each level says so."""
        found = [one for n in self.numbers() if (one := self.read(n))]
        for best in best_of(found):
            best["best"] = True
        return found[-last:] if last else found

    def last(self) -> dict:
        return next((one for n in reversed(self.numbers()) if (one := self.read(n))), {})

    def version(self, source: str) -> int:
        """The number of this script. A new text gets a new number, and is kept. An older text keeps its own: two scripts that play
        in turns are two versions."""
        self.open()
        files, text = self._scripts(), source.encode()
        for n in sorted(files, reverse=True):
            if files[n].stat().st_size == len(text) and files[n].read_bytes() == text:
                return n
        n = max(files, default=0) + 1
        (self.versions / f"{n}.py").write_bytes(text)
        return n

    def _scripts(self) -> dict[int, Path]:
        return {int(file.stem): file for file in self.versions.glob("*.py") if file.stem.isdecimal()}

    def same_versions(self) -> dict[int, int]:
        """For each version the first one with the same text. An older host kept a text again when another one was in between."""
        first: dict[bytes, int] = {}
        return {n: first.setdefault(file.read_bytes(), n) for n, file in sorted(self._scripts().items())}

    def keep_about(self, about: dict) -> None:
        """What the game says of itself, for a command that has no game open."""
        text, file = json.dumps(about), self.root / "describe.json"
        if not file.is_file() or file.read_text(encoding="utf-8") != text:
            self.open()
            file.write_text(text, encoding="utf-8")

    def keep_mode(self, mode: str) -> None:
        """If this game is played with a script or live, for the next agent's introduction."""
        if mode != self.mode():
            self.open()
            (self.root / "mode").write_text(mode, encoding="utf-8")

    def mode(self) -> str:
        try:
            return (self.root / "mode").read_text(encoding="utf-8").strip()
        except OSError:
            return "script"

    def about(self) -> dict | None:
        return _json(self.root / "describe.json")


NO_RECORDING = "to record each run, your game needs a tape: https://taketurn.favur.dev/docs/attempts.md"


def _json(file: Path) -> dict | None:
    try:
        return json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def rules_of(one: dict) -> str | None:
    """The rules that its game had then, as the game's package names them. None for a run from before that, or with no package."""
    return (one.get("package") or {}).get("rules")


def other_rules(one: dict, now: dict) -> str:
    """For two runs that must not be compared."""
    was, new = (f"rules {rules}" if (rules := rules_of(run)) else "rules that have no name" for run in (one, now))
    return f"It was played under {was}, and the newest under {new}, so their numbers do not compare."


def best_of(attempts: list[dict]) -> list[dict]:
    """The best attempt of each level: a win beats a loss, then the shorter win, then the longer loss.
    Only those with the rules of the newest one: under other rules, a time says nothing.

    One that started from a recording, or that a person played, does not count.
    """
    levels: dict = {}
    for one in attempts:
        if rules_of(one) != rules_of(attempts[-1]):
            continue
        if one["result"] not in ("won", "died") or one.get("from") or one.get("by"):
            continue
        won = one["result"] == "won"
        rank = won, -one["seconds"] if won else one["seconds"]
        if one["level"] not in levels or rank > levels[one["level"]][0]:
            levels[one["level"]] = rank, one
    return [one for _, one in levels.values()]


def spread(ms: list[float]) -> dict:
    """The middle, 95 in 100, 99 in 100 and the slowest."""
    in_order = sorted(ms)  # one look: the loop may add to the list while a person asks
    if not in_order:
        return {"middle": None, "p95": None, "p99": None, "worst": None, "count": 0}

    def at(share: float) -> float:
        return round(in_order[min(len(in_order) - 1, int(share * len(in_order)))], 2)

    return {"middle": round(statistics.median(in_order), 2), "p95": at(0.95), "p99": at(0.99),
            "worst": round(in_order[-1], 2), "count": len(in_order)}


class Log:
    """<n>.log.jsonl, one line for each thing that happens. Lines wait until the start line is written."""

    def __init__(self, file: Path):
        self.file = file.open("a", encoding="utf-8")
        self.lock = threading.Lock()
        self.waiting: list[str] | None = []
        self.flushed = time.monotonic()

    def write(self, t: float, kind: str, **what) -> None:
        line = json.dumps({"t": round(t, 3), "kind": kind, **what}, default=str) + "\n"
        with self.lock:
            if self.waiting is not None and kind != "start":
                self.waiting.append(line)
                return
            if self.file.closed:
                return
            self.file.write(line)
            if kind == "start":
                self.file.writelines(self.waiting or [])
                self.waiting = None
            # Not after every line: a slow disk must not hold a tick.
            if time.monotonic() - self.flushed > 0.25:
                self.file.flush()
                self.flushed = time.monotonic()

    def flush(self) -> None:
        with self.lock:
            if not self.file.closed:
                self.file.flush()

    def close(self) -> None:
        with self.lock:
            self.file.close()


class States:
    """<n>.states.jsonl: the whole state as the game gave it, one line each. A thread of its own writes it, so neither
    the text nor a slow disk holds a tick."""

    def __init__(self, file: Path):
        self.file, self.lines = file, queue.SimpleQueue()
        self.thread: threading.Thread | None = None
        self.last: dict | None = None  # the state we kept last, and when
        self.at = 0.0
        self.size = 0

    def keep(self, t: float, state: dict, now: float, must: bool = False) -> None:
        """Keep this state, if it is time for one or it must be there. One that did not change says nothing new."""
        pace = 0.1 if self.size < LARGE else 1
        if not state or not must and now - self.at < pace or state == self.last:
            return
        if not self.thread:
            self.thread = threading.Thread(target=self._write, name="states", daemon=True)
            self.thread.start()
        self.last, self.at = state, now
        self.lines.put((t, state))

    def close(self) -> None:
        if self.thread:
            self.lines.put(None)
            self.thread.join(5)

    def _write(self) -> None:
        file = None
        try:
            file = self.file.open("w", encoding="utf-8", newline="\n")
        except OSError as error:
            log.warning("no states: %s", error)
        while one := self.lines.get():
            if not file:
                continue
            line = json.dumps({"t": round(one[0], 3), "state": one[1]}, separators=(",", ":"), default=str) + "\n"
            try:
                file.write(line)
                file.flush()  # so an agent can read along
            except OSError as error:  # a full disk must not stop the attempt
                log.warning("no more states: %s", error)
                file = None
            self.size += len(line)
        if file:
            file.close()
