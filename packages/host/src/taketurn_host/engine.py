"""Plays a script against the game, 120 times a second. What a rule may do: https://taketurn.favur.dev/docs/scripts.md.

Three threads. The script's own thread reads, runs the rules and acts. The watchdog stops a rule that is stuck.
The watcher loads a saved script beside the one that plays, and the script's thread swaps them between two ticks.
"""

import json
import logging
import math
import os
import sys
import threading
import time
from collections import Counter, deque
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from taketurn.errors import InputRejectedError, TakeTurnError
from taketurn.window.png import encode_png
from watchfiles import watch

from taketurn_host import __version__, story, system
from taketurn_host.attempts import Log, Shelf, States, rules_of, spread
from taketurn_host.crash import told
from taketurn_host.keys import Keys
from taketurn_host.link import GONE, LATE, Game, Link
from taketurn_host.live import (
    Feed, cards, control_of, key_of, marked, most_read, note_losses, own_key, plain, runs_down, shown, value_at, widen)
from taketurn_host.project import HostError
from taketurn_host.script import (
    Past, Place, Rule, Script, ScriptError, ScriptStopped, check, deciding, load, run_rule, seeing, stop_thread, timed, titles,
    turn, with_values,
)
from taketurn_host.stay import Stay, place_of
from taketurn_host.story import STEPS, steps_a_second
from taketurn_host.table import table
from taketurn_host.timeline import timeline

log = logging.getLogger("taketurn_host")

TICK = 1 / 120
REMIND = 0.5  # seconds. A move that goes on is sent again this often
SLOW_RULE = 20  # ms
OFF_AFTER = 60  # errors in a row
STILL = 0.25  # seconds. A game's clock that has not moved for this long stands still, as in a menu
MATCHED = 0.1  # seconds between two looks for news and for the panel
SHOWN = 1 / 30  # the window hears the numbers this often. What a rule does, it hears at once
TAPE_MS = 50_000  # a fast replay answers when it is done
BLIND = 200  # ms. The script saw nothing for this long, because the PC or the game stood still. That is worth a word
AFTER = 3  # seconds. What ends a run this soon after such a moment may not be the script's doing
SAMPLE = 0.2  # seconds between two looks at which values still move
MOVED = 10  # of those looks. A value that changed in so many of them, and then no more, may say why a run was lost
FROZEN = 10  # seconds that it stood still
MISSES = 3  # times in a row that a run of a list could not begin, because the game gave no answer
PAINT = 0.3  # seconds. The game draws its last step before we take the picture
ACTS = ("driver", "keys", "both")
BEHIND = "Your game is not in front, so I sent no keys."
LEFT = "So I stopped the run, and it does not count as a loss. With taketurn-host acts driver, the game may be behind."
SAID = {"time", "over", "won", "killedBy", "seed", "level", "control", "held", "crash", "input", "view"}  # the record has them, or nobody asks
SLOW = "Many reads were slow, so the rules saw the game a little late. The attempt still counts."
ONCE_A_FRAME = (' If your game answers once a frame, add "rate": 60 to taketurn.json, with its own number. If not, the PC '
                "was busy.")
LOADED = "The game's page was loaded again."
STOOD = "The game's time stood still. A menu may be open, or the game may have stopped."
FIX = "fix it, then taketurn-host run. How rules work: taketurn-host help rules"
NEW_VALUE = ("fix it. If you have just added that to your game, open the game again: taketurn-host open. "
             "How rules work: taketurn-host help rules")
NOT_SAVED = "This script does not work yet, so I did not save it. "
WRITE_AGAIN = "fix it, and write it again. How rules work: taketurn-host help rules"
NO_TAPE = ("This game cannot repeat a run: it has no get_tape and play_tape.",
           "https://taketurn.favur.dev/docs/attempts.md")


@dataclass
class Round:
    """One run of a list: this script on this fight."""

    named: str
    source: str  # as it was when the list began, so that each run plays the same rules
    seed: int
    level: int | None


@dataclass
class Plan:
    """What one `run` asked for."""

    file: Path
    seed: int
    level: int | None
    named: str = ""  # the script, as it was asked for
    seed_as_last: bool = False  # nobody asked for this seed: the last attempt had it
    keep: bool = False
    times: int | None = None
    hold_seed: bool = False
    tape: dict | None = None  # start from this recording
    start: dict | None = None  # {"attempt": 12, "at": 31}
    fast: bool = False
    live: bool = False
    limit: float | None = None  # seconds of play. An attempt that still goes on then is stopped
    stall: float | None = None  # seconds of play. An attempt where he stays on one spot for so long is stopped
    values: dict = field(default_factory=dict)  # numbers at the top of the script that this run changes
    rounds: list = field(default_factory=list)  # a list of scripts, seeds and levels, one after the other
    ended: list = field(default_factory=list)  # the records so far
    error: HostError | None = None
    done: threading.Event = field(default_factory=threading.Event)


@dataclass
class Fight:
    """The attempt that plays now."""

    n: int
    game: Game
    seed: int
    level: int
    acts: str
    log: Log
    states: States
    versions: list
    rules: list  # the sentences it began with
    began: float = field(default_factory=time.perf_counter)
    first_step: int | None = None
    started: bool = False  # its start line is written
    steps: float = STEPS  # the game's steps in a second
    state: dict = field(default_factory=dict)
    t: float = 0.0  # seconds since reset, on the game's clock
    clock: tuple = (0.0, 0.0)  # the game's time when it last changed, and ours then
    acts_used: list = field(default_factory=list)
    reads: list = field(default_factory=list)  # ms
    ticks: list = field(default_factory=list)  # ms from one tick to the next
    act_ms: list = field(default_factory=list)
    last_tick: float = 0.0
    played: float = 0.0  # seconds the script has played, on our clock: a game's own may stand still
    played_at: float = 0.0
    spent: float = 0.0  # the same in the game's own time, as long as that runs. For limit and stall
    spent_was: tuple | None = None  # t and played, when we last added to it
    stay: Stay = field(default_factory=Stay)  # how long he is on one spot, in the same seconds
    rested: tuple = (0.0, 0.0, 0.0)  # no rule acted: since when, and the longest such time's start and length, all as played
    changed_at: float = 0.0  # when the state last changed, on our clock
    same_as: int | None = None  # the attempt before this one, when it ended with these very rules
    halted: bool = False  # a rule took too long, so no rule plays until the next save
    read_at: float = 0.0
    sent_at: float = 0
    sent: dict | None = None  # the last move. None: nobody knows, and nothing to undo
    must_stop: bool = False  # we forgot the last move, and the hero may still walk
    steers: Rule | None = None  # the rule that asked for the last move
    asked: dict = field(default_factory=dict)  # for each action: the last ask in the log, and how often it came again
    build: str | None = None  # the game's own word for its version
    way: Place | None = None  # the last way he moved
    asks: dict = field(default_factory=dict)  # for each action: how often a rule asked for it, how often the game said no, and its words
    past: Past = field(default_factory=Past)  # the states of the last second, for a script that looks back
    blind: list = field(default_factory=list)  # each time the script saw nothing for a while: since when on the game's clock, and the ms
    thought: bool = False  # a rule took that long itself
    moved: dict = field(default_factory=dict)  # of each plain number: its value, since when it has that, and in how many looks it was a new one
    sampled: float = -1.0
    time_up: str | None = None  # limit or stall, when that ended it
    control: str = "script"
    held_since: float | None = None
    held_t: float = 0.0
    waiting: bool = False
    behind_at: float | None = None  # since when another window gets the keys that are meant for the game
    lost_at: float | None = None
    silent: bool = False  # the page is there and does not answer
    refused: list = field(default_factory=list)  # actions the game said no to in the last tick
    last_rule: str | None = None
    span: dict = field(default_factory=dict)  # of each number the game marks: the lowest and the highest so far
    losses: list = field(default_factory=list)  # each time health or a life was lost
    recent: deque = field(default_factory=deque)  # (when, ms) of the reads of the last 10 s
    slow_reads: bool = False
    late: float = TICK * 1000  # ms. A read that takes longer is late
    notes: list = field(default_factory=list)
    page_lost: bool = False
    looked: Counter = field(default_factory=Counter)  # how often the rules read each value
    lit: list = field(default_factory=list)  # the rules that fire now, by their place in the script
    shown_at: float = 0.0
    matched_at: float = 0.0


class Engine:
    def __init__(self, link: Link, feed: Feed | None = None):
        self.link, self.waits = link, link.waits
        self.feed = feed or Feed()
        self.match = None  # match.py: what a viewer and an agent are told of the game. A soak has none
        self.shelf = Shelf(link.project.folder)
        self.lock = threading.RLock()  # for starting and ending
        self.number = 0  # a thread with an old number sends nothing more
        self.begun = 0.0  # when the last attempt, replay or reset began. After it, the game shows another world
        self.plan: Plan | None = None
        self.fight: Fight | None = None
        self.script = Script("", "", [])
        self.next: tuple[Script, dict] | None = None  # a loaded save that waits for the end of this tick
        self.want_acts: str | None = None
        self.acts: str | None = None
        self.again_at: float | None = None
        self.misses = 0  # runs of a list, one after the other, that could not begin
        self.played = -math.inf  # when the last attempt ended
        self.in_rule: tuple[Rule, float, threading.Thread, int] | None = None
        self.doomed: set = set()  # threads with a ScriptStopped on its way
        self.thread: threading.Thread | None = None
        self.sender: Rule | None = None  # whose action is being sent
        self.real = self.shadow = Keys({}, lambda *_: None, lambda *_: None)
        self.writing: tuple[float, ScriptError] | None = None  # a save that does not parse, and since when
        self.script_error: dict | None = None
        self.answered: float | None = None  # when the host last gave an answer
        self.measuring: list | None = None
        self.paused = False
        self.playing_back: dict | None = None  # the replay that runs now
        self.replaying: tuple[int, int] | None = None  # the same for a fast one, which shows nothing: our number then, and the attempt
        self.picturing: threading.Thread | None = None
        self.runs: list[dict] | None = None  # as the film view `list` last heard them
        self.closed = threading.Event()
        threading.Thread(target=self._guard, name="watchdog", daemon=True).start()

    # What the commands ask for

    def run(self, args: dict) -> Callable[[], dict]:
        """Start playing. Answers a function that waits for the end."""
        link, config, live = self.link, self.link.project.config(), bool(args.get("live"))
        # First all that needs no game, so that nobody waits for one to hear of a typing mistake
        for name, usual in (("limit", 120), ("stall", 20)):
            if args.get(name) is not None and not args[name] > 0:
                raise HostError(f"A {name} is a number of seconds above 0.", f"try taketurn-host run --{name} {usual}")
        named = args.get("scripts") or [args.get("script") or config.get("script") or "taketurn/script.py"]
        listed = len(named) > 1 or bool(args.get("seeds") or args.get("levels"))
        if listed and (args.get("keep") or args.get("from") is not None):
            raise HostError("A list of runs starts each one from the start, and plays them all.",
                            "leave out --keep-trying and --from. --times 2 plays each run twice")
        values = args.get("set") or {}
        texts = {name: self._text(name, values, live and not listed) for name in named}
        acts = self._can_use(args.get("acts") or self.acts or config.get("acts") or "driver", config)
        if args.get("from") is not None and not link.game:
            self._recording(args["from"], args.get("at"))
        game = link.wait_for_game()
        file = link.project.folder / named[0]
        if live and not listed and not file.exists():
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text("", encoding="utf-8")
        last = self._last()
        plan = Plan(file, _first(args.get("seed"), last.get("seed"), 1), self._level(game, args.get("level"), last), named[0],
                    _as_last(args, last, game), bool(args.get("keep")), args.get("times"), bool(args.get("hold_seed")),
                    fast=bool(args.get("fast")), live=live and not listed, limit=args.get("limit"), stall=args.get("stall"), values=values)
        if listed:
            self._list(plan, game, texts, args)
        if args.get("from") is not None:
            self._from(plan, game, args["from"], args.get("at"))
        state = link.call("get_state")
        if plan.stall and not place_of(state.get("player")):
            raise HostError("I cannot see if the player is stuck: the state has no player.x.", "taketurn-host run --limit 120")
        def works(state: dict) -> Script:
            return [self._works(text, name, state, game.about["actions"]) for name, text in texts.items()][0]

        first = plan.rounds[0] if plan.rounds else plan
        asked = args.get("level") is not None or bool(args.get("levels"))
        script = self._on_its_fight(works, state, game, first.seed, first.level, asked)
        self._to_front(game, acts)
        self.stop()
        # A save is checked on a thread of its own. Python lets it hold the others up for 5 ms at a time, which is
        # half a tick. This makes that half a millisecond. On Windows Python counts this wait in whole milliseconds, so below one it
        # does not wait: each thread that has to keeps a processor busy. With three processors that costs nothing, and a fight has 85 reads
        # and not 15 while a save is checked. With two the fight itself has 34 reads a second and not 120. So there it stays at 5 ms.
        if not system.WINDOWS or (os.process_cpu_count() or 1) > 2:
            sys.setswitchinterval(0.0005)
        with self.lock:
            self.plan, self.script, self.next, self.acts = plan, script, None, acts
            self.writing = self.script_error = None
            self._begin()
            self._start_thread()
        if not listed:  # a list plays the scripts as they were when it began
            threading.Thread(target=self._watch, args=(plan,), name="watcher", daemon=True).start()
        n = self.fight.n if self.fight else None
        if plan.live:
            where = self._where(game, plan.seed, plan.level, args.get("level") is None and not plan.tape, plan.seed_as_last)
            return lambda: {"n": n, "result": "running", "live": True, "noKey": self._no_key(game, acts), **where}
        return lambda: self._wait(plan, n, 0 if live else None if args.get("wait") else self.waits.answer)

    def _text(self, named: str, values: dict, may_miss: bool) -> str:
        """A script's text, once it loads. That needs no game."""
        file = self.link.project.folder / named
        if not file.is_file():
            if may_miss:
                return ""
            raise HostError(f"There is no {named} yet.", "write one, then taketurn-host run")
        text = file.read_text(encoding="utf-8-sig", errors="replace")
        try:
            text = with_values(text, values, named)
        except ScriptError as error:
            raise HostError(str(error), FIX) from None
        self._works(text, named, None, {})
        return text

    def _works(self, text: str, named: str, state: dict | None, actions: dict) -> Script:
        try:
            return check(text, named, state, actions, None, self.waits.rule, self._whole(named))
        except ScriptError as error:
            # A value that the game got only now: the page that is open was loaded before that
            fix = NEW_VALUE if state is not None and ' has no "' in str(error) else FIX
            raise HostError(f"{named} does not work yet. {_said(error)}", fix) from None

    def _on_its_fight(self, works: Callable[[dict], Script], state: dict, game: Game, seed: int, level: int | None, asked: bool) -> Script:
        """Try a script on the game as it stands. When that fight is over, or on another level than the one to come, a good rule may
        find nothing there, such as an empty list. Then start the fight to come, and try once more. A fight that somebody plays is
        never reset for this. asked: somebody chose the level now."""
        try:
            return works(state)
        except HostError:
            at = state.get("level")
            elsewhere = level is not None and (asked if at is None else at != level)
            if self.plan and not self.plan.done.is_set() or not (elsewhere or state.get("over") or state.get("crash")):
                raise
        self.link.reset(self._reset_args(game, seed, level))
        self.link.wait_for_game()
        return works(self.link.call("get_state"))

    def _whole(self, named: str) -> Path:
        """The whole path of a script, as it sees it in `__file__`."""
        return self.link.project.folder / named

    def _list(self, plan: Plan, game: Game, texts: dict, args: dict) -> None:
        """Every script on each seed before the next seed comes, so that a list that stops halfway still compares fairly."""
        if args.get("seeds") and "seed" not in _takes(game):
            raise HostError("This game's reset takes no seed, so I cannot choose the fights.",
                            "leave out --seeds. --times 5 plays each script 5 times" if len(texts) > 1
                            else "taketurn-host run --keep-trying --times 5")
        levels = [self._level(game, level, {}) for level in args.get("levels") or ()] or [plan.level]
        plan.rounds = [Round(name, text, seed, level) for _ in range(args.get("times") or 1) for level in levels
                       for seed in args.get("seeds") or [plan.seed] for name, text in texts.items()]
        plan.keep, plan.times = True, len(plan.rounds)
        plan.seed_as_last = plan.seed_as_last and not args.get("seeds")

    def write(self, args: dict) -> dict:
        """Save a whole new script, if it loads. While a run is on, it plays at once, as every save does."""
        plan = self.plan
        playing = bool(plan and not plan.rounds and not plan.done.is_set())
        file = plan.file if playing else self.link.project.folder / (
            self.link.project.config().get("script") or "taketurn/script.py")
        try:
            check(args["text"], file.name, None, {}, None, self.waits.rule, file)  # this needs no game
        except ScriptError as error:
            raise HostError(NOT_SAVED + _said(error), WRITE_AGAIN) from None
        game, last = self.link.wait_for_game(), self._last()

        def works(state: dict) -> Script:
            try:
                return check(args["text"], file.name, state, game.about["actions"], None, self.waits.rule, file)
            except ScriptError as error:
                raise HostError(NOT_SAVED + _said(error), WRITE_AGAIN) from None

        script = self._on_its_fight(works, self.link.call("get_state"), game, _first(last.get("seed"), 1), self._level(game, None, last), False)
        file.parent.mkdir(parents=True, exist_ok=True)
        old = file.read_text(encoding="utf-8-sig", errors="replace") if file.is_file() else ""
        new = file.with_name(f".{file.name}.new")  # whole or not at all
        new.write_text(args["text"], encoding="utf-8", newline="\n")
        new.replace(file)
        return {"file": str(file), "rules": [one.text for one in script.rules], "changed": story.changed(old, args["text"]),
                "playing": playing}

    def _wait(self, plan: Plan, n: int | None, longest: float | None) -> dict:
        ended = plan.done.wait(longest)
        if plan.error and not plan.ended:
            raise plan.error
        why = {"why": plan.error.answer["error"]} if plan.error else {}
        if plan.rounds:
            return {**table(plan.ended), "of": len(plan.rounds), "n": n, "result": "done" if ended else "running", **why}
        if plan.keep:
            return {"attempts": plan.ended, "result": "done" if ended else "running", **why}
        return plan.ended[-1] if ended and plan.ended else {"n": n, "result": "running"}

    def _level(self, game: Game, asked: int | None, last: dict) -> int | None:
        """The level for reset. None when the game has none, or picks its own."""
        has = "level" in _takes(game)
        if asked is not None and not has:
            raise HostError("This game has no levels to choose.", "taketurn-host run. If it does have levels, its reset must take a level: "
                            "with recordTape, say levels: true")
        return asked if asked is not None else last.get("level") if has else None

    def _from(self, plan: Plan, game: Game, n: int, at: float | None) -> None:
        if not {"get_tape", "play_tape"} <= game.tools:
            raise HostError(*NO_TAPE)
        plan.tape, plan.start = self._recording(n, at), {"attempt": n, "at": at}
        plan.seed, plan.level, plan.seed_as_last = plan.tape["seed"], plan.tape.get("level"), False

    def _recording(self, n: int, at: float | None) -> dict:
        """The tape to start from, when it is there and long enough."""
        tape = self.shelf.tape(n)
        if not tape:
            raise HostError(f"There is no recording of attempt {n}.", "taketurn-host attempts")
        long = tape["steps"] / steps_a_second(tape)
        if at is None or not 0 < at <= long:
            raise HostError(f"Attempt {n} lasted {long:.1f} s.",
                            f"taketurn-host run --from {n} --at {max(1, int(long - 5))}")
        return tape

    def _can_use(self, acts: str, config: dict) -> str:
        if acts not in ACTS:
            raise HostError(f'There is no way to act called "{acts}". There are: {", ".join(ACTS)}.',
                            "taketurn-host acts driver")
        if acts != "driver" and not config.get("keys"):
            raise HostError("taketurn.json has no keys, so I do not know what to press.",
                            "see https://taketurn.favur.dev/docs/acts.md")
        return acts

    def _to_front(self, game: Game, acts: str) -> None:
        """Real keys go to the window in front. Without the game there, nothing starts."""
        if acts != "driver" and not self.link.to_front(game.page):
            title = system.front_title()
            raise HostError(f"{f'The window "{title}"' if title else 'Another window'} is in front, and I could not bring your game "
                            "there, so I sent no keys and started nothing.",
                            "click the game, then the same command. Or play without real keys: taketurn-host acts driver")

    def _no_key(self, game: Game, acts: str) -> list[str]:
        """The actions a script cannot do, because they go by real keys and taketurn.json has none for them."""
        keys = self.link.project.config().get("keys", {})
        return [name for name in game.about["actions"]
                if name not in keys and (acts == "keys" or acts == "both" and name == "move")]

    def set_acts(self, acts: str) -> dict:
        """Change how actions are sent. In an attempt it happens between two ticks."""
        self._can_use(acts, self.link.project.config())
        if fight := self.fight:
            self._to_front(fight.game, acts)
        self.acts = acts
        if fight:
            self.want_acts = acts
            until = time.monotonic() + self.waits.call + self.waits.rule
            while self.want_acts and self.fight is fight and time.monotonic() < until:
                time.sleep(0.002)
        game = self.link.game
        return {"acts": acts, "noKey": self._no_key(game, acts) if game else []}

    def stop(self) -> dict:
        """Stop the script and let go of all keys."""
        with self.lock:
            self.number += 1
            thread, plan = self.thread, self.plan
        if thread and thread is not threading.current_thread():
            # A stuck rule ends by the watchdog, a stuck call by its own limit
            thread.join(self.waits.rule + 2 * self.waits.call + 1)
        self._let_go()
        with self.lock:
            if fight := self.fight:
                if self.link.game is fight.game and fight.lost_at is None:
                    self._quietly(fight, "move", self._still(fight))
                self._end("stopped")
            self.again_at, self.paused = None, False
            if plan:
                plan.done.set()
        return {}

    def close(self) -> None:
        self.wait_for_picture()
        self.stop()
        if self.picturing:
            self.picturing.join(2)
        self.closed.set()

    def reset(self, args: dict) -> dict:
        game = self.link.wait_for_game()
        last = self._last()
        seed = _first(args.get("seed"), last.get("seed"), 1)
        level = self._level(game, args.get("level"), last)
        self.stop()
        self.begun = time.time()
        self.link.reset(self._reset_args(game, seed, level))
        self.shelf.did({"action": "reset", "args": self._reset_args(game, seed, level)})
        return self._where(game, seed, level, args.get("level") is None, _as_last(args, last, game))

    def hold(self, args: dict) -> dict:
        if "hold" not in self.link.wait_for_game().tools:
            raise HostError("This game cannot stop its world: it has no hold.",
                            "https://taketurn.favur.dev/docs/attempts.md")
        self._goes_on(args["on"])
        self.link.call("hold", {"on": args["on"]})
        return {"on": args["on"]}

    def pause(self, on: bool) -> dict:
        """Freeze the game and the script. A game that cannot stop its world only loses the script."""
        self._goes_on(on)
        self.paused = on
        for name in ("hold", "pause"):
            if name in self.link.wait_for_game().tools:
                self.link.call(name, {"on": on})
                break
        return {"on": on}

    def _goes_on(self, on: bool) -> None:
        """A click on Resume in our own window left the game behind it."""
        if not on and (fight := self.fight):
            self._to_front(fight.game, fight.acts)

    def _last(self) -> dict:
        """The attempt that plays now, or else the last one."""
        if fight := self.fight:
            return {"seed": fight.seed, "level": fight.level}
        return self.shelf.last()

    def busy(self) -> str | None:
        """What plays now, for a command that would end it. None when nothing does."""
        with self.lock:  # between two attempts of a list too
            if fight := self.fight:
                return f"attempt {fight.n} plays"
            if self.again_at is not None:
                return "the next attempt starts in a moment"
            if self.replaying and self.replaying[0] == self.number:  # stop gives us another number
                return f"attempt {self.replaying[1]} is played again"
        return None

    def at_the_keys(self) -> bool:
        """A run presses real keys now. They go to the window in front, so no other game may come there."""
        with self.lock:
            fight = self.fight
            return (fight.acts if fight else self.acts if self.again_at is not None else "driver") not in ("driver", None)

    def standing(self) -> dict | None:
        """The newest attempt, and if it still plays. Or the one that a replay shows now. The game's own state looks the same after the end."""
        if fight := self.fight:
            return {"n": fight.n, "playing": True}
        if replay := self.playing_back:
            return {"n": replay["n"], "playing": False, "replay": True}
        last = self.shelf.last()
        return {"n": last["n"], "playing": False, "result": last["result"], "seconds": last["seconds"]} if last else None

    def attempts(self, args: dict) -> list[dict] | dict:
        self.wait_for_picture()
        found = self.shelf.list()
        for one in found:
            if (picture := self.shelf.attempts / f"{one['n']}.png").is_file():  # the last frame, taken just after the end
                one["picture"] = picture.relative_to(self.link.project.folder).as_posix()
            if (tape := self.shelf.attempts / f"{one['n']}.tape.json").is_file():  # what replay and test save need
                one["tape"] = tape.relative_to(self.link.project.folder).as_posix()
        with self.lock:
            if self.fight:
                found.append(self._record("running", self.fight))
                self.fight.log.flush()
        if n := args.get("n"):
            found = [one for one in found if one["n"] == n]
            if not found:
                raise HostError(f"There is no attempt {n}.", "taketurn-host attempts")
        if args.get("table"):
            return table(found[-args["last"]:] if args.get("last") else found, self.shelf.same_versions())
        if args.get("timeline"):
            if not found:
                raise HostError("There is no attempt yet.", "taketurn-host run")
            return {"attempt": found[-1], "timeline": timeline(self.shelf, found[-1], self.link.project.config())}
        return found[-args["last"]:] if args.get("last") else found

    def newest_tape(self) -> int:
        for n in reversed(self.shelf.numbers()):
            if self.shelf.tape(n):
                return n
        raise HostError("There is no recording yet.", "taketurn-host attempts")

    def replay(self, args: dict) -> Callable[[], dict]:
        """Play an attempt's tape again. The game says how it ended."""
        game = self.link.wait_for_game()
        if not {"get_tape", "play_tape", "tape_result"} <= game.tools:
            raise HostError(*NO_TAPE)
        self.stop()
        game = self.link.fresh()
        n = args.get("n") or self.newest_tape()
        if not self.shelf.tape(n):
            raise HostError(f"There is no recording of attempt {n}.", "taketurn-host attempts")
        tape, record = self.shelf.tape(n), self.shelf.read(n) or {}
        build = self.link.call("get_tape").get("build")
        fast, speed = bool(args.get("fast")), float(args.get("speed") or 1)
        with self.lock:
            number = self.number
        show = None if fast else Relive(self, n, record, speed)
        self.begun = time.time()
        answer = self.link._call(game.page, "play_tape", self._tape_args(
            tape, fast=fast, **({"speed": speed} if speed != 1 else {})), TAPE_MS)
        self.replaying = number, n

        def wait() -> dict:
            ended, until = answer, time.monotonic() + self.waits.answer + tape["steps"] / steps_a_second(tape) / speed
            try:
                while not ended.get("done"):
                    if self.number != number or time.monotonic() > until:
                        raise HostError(f"The replay of attempt {n} was stopped.", f"taketurn-host replay {n}")
                    if show:
                        show.follow(self.link.call("get_state"))
                    time.sleep(TICK if show else 0.05)
                    ended = self.link.call("tape_result")
                if show:  # it may have ended since our last look, and what happened in those steps belongs to it
                    show.tell(float("inf"))
            finally:
                if self.replaying == (number, n):
                    self.replaying = None
                if show:
                    show.close()
            return {"n": n, "hash": ended["hash"], "was": record.get("hash"), "summary": ended.get("summary"),
                    "build": build, "wasBuild": tape.get("build"),
                    **({"rules": self._rules(), "wasRules": rules_of(record)} if rules_of(record) != self._rules() else {})}

        return wait

    def measure(self, args: dict) -> Callable[[], dict]:
        """Time every read of the attempt that plays now."""
        fight, plan, count = self.fight, self.plan, args.get("count") or 10_000
        if not fight or not plan:
            raise HostError("Nothing is playing, so there are no reads to time.", "taketurn-host run --live")
        self.measuring = reads = []
        before = len(fight.ticks)

        def wait() -> dict:
            until = time.monotonic() + self.waits.answer
            while len(reads) < count and not plan.done.is_set() and time.monotonic() < until:
                time.sleep(0.02)
            self.measuring = None
            del reads[count:]
            self.shelf.write(fight.n, ".reads.json", reads)
            return {"n": fight.n, "readMs": _reads(reads, fight.late), "tickMs": spread(fight.ticks[before:]),
                    "acts": fight.acts}

        return wait

    # An attempt starts

    def _reset_args(self, game: Game, seed: int, level: int | None) -> dict:
        return {key: value for key, value in (("seed", seed), ("level", level))
                if key in _takes(game) and value is not None}

    def _where(self, game: Game, seed: int, level: int | None, chose: bool, seed_as_last: bool) -> dict:
        """The level and the seed for a person: None when the game has none. asLast: a level we took from the last attempt.
        seedAsLast: the same for the seed."""
        return {"level": level, "seed": seed if "seed" in _takes(game) else None, "asLast": chose and level not in (None, 1),
                **({"seedAsLast": True} if seed_as_last else {})}

    @staticmethod
    def _tape_args(tape: dict, **more) -> dict:
        return {"seed": tape["seed"], "level": tape.get("level", 1), "steps": tape["steps"],
                "inputs": tape["inputs"], **more}

    def _begin(self) -> None:
        """Reset the game and start the next attempt of the plan."""
        link, plan, self.again_at = self.link, self.plan, None
        self.begun = time.time()
        game = link.fresh()
        if plan.rounds:
            now = plan.rounds[len(plan.ended)]
            plan.named, plan.seed, plan.level = now.named, now.seed, now.level
            self.script, self.next = Script(now.source, now.named, [], file=str(self._whole(now.named))), None
        if self.next:
            self.script, self.next = self.next[0], None
        else:  # its variables start fresh
            self.script = load(self.script.source, self.script.name, self.script.file)
        if plan.tape:
            link._call(game.page, "play_tape",
                       self._tape_args(plan.tape, until=round(plan.start["at"] * steps_a_second(plan.tape)), fast=plan.fast), TAPE_MS)
        else:
            link.reset(self._reset_args(game, plan.seed, plan.level))
        began, game = time.perf_counter(), link.wait_for_game()
        link._call(game.page, "set_acts", {"acts": self.acts})
        self.shelf.keep_about(game.about)
        self.shelf.open()
        n, before = max(self.shelf.numbers(), default=0) + 1, self.shelf.last()
        self.fight = Fight(
            n, game, plan.seed if "seed" in _takes(game) or plan.tape else None, _first(plan.level, 1), self.acts, Log(self.shelf.attempts / f"{n}.log.jsonl"),
            States(self.shelf.states(n)), [self.shelf.version(self.script.source)], began=began, acts_used=[self.acts], clock=(0.0, began),
            rules=[one.text for one in self.script.rules])
        if (before.get("versions") or [None])[-1] == self.fight.versions[0]:
            self.fight.same_as = before["n"]
        if rate := link.project.config().get("rate"):  # it answers once a frame, so a read may wait for one and a half
            self.fight.late = max(TICK, 1.5 / rate) * 1000
        self._new_keys()
        self._show()
        self.feed.put("list", runs=story.runs(self.shelf) if self.runs is None else self.runs, playing=n)
        self._tell_attempt("running")
        self._tell_script(None)

    def _new_keys(self) -> None:
        how, page = self.link.project.config().get("keys", {}), self.fight.game.page
        self.real = Keys(how, lambda key, down: self.link.press(page, key, down), self._pressed(real=True))
        self.shadow = Keys(shown(self.link.project.config()), lambda *_: None, self._pressed(real=False))

    def _start_thread(self) -> None:
        self.number += 1
        self.thread = threading.Thread(target=self._loop, args=(self.number,), name="script", daemon=True)
        self.thread.start()

    # The loop

    def _loop(self, number: int) -> None:
        due = time.perf_counter()
        while self.number == number:
            try:
                if self.fight:
                    self._tick(number)
                elif self.again_at is None:
                    return
                elif time.monotonic() >= self.again_at:
                    if game := self.link.game:  # somebody may have used another window since the last one
                        self._to_front(game, self.acts)
                    with self.lock:
                        if self.number == number:
                            self._begin()
                            self.misses = 0
            except ScriptStopped:
                return  # the watchdog starts another thread
            except Exception as error:
                if self._skips(number, error):
                    continue
                log.exception("the loop")
                self._let_go()
                with self.lock:
                    if self.number == number:
                        self.plan.error = error if isinstance(error, HostError) else HostError(
                            f"Something broke in the host: {type(error).__name__}.", "look at the end of host.log")
                        self._end("stopped")
                        self.again_at = None
                        self.plan.done.set()
                return
            due, now = due + TICK, time.perf_counter()
            if due < now:  # late: skip, never catch up
                due = now
            time.sleep(due - now)

    def _skips(self, number: int, error: Exception) -> bool:
        """True when a list goes on after this: the game gave one late answer, or its page loads again. That costs one run, and not all
        the others. A game that stays away ends the list."""
        if not isinstance(error, HostError) or error.answer["code"] not in (LATE, GONE):
            return False
        self._let_go()
        with self.lock:
            plan = self.plan
            if self.number != number or not plan.rounds or self.misses >= MISSES:
                return False
            self.misses += 1
            log.warning("a run of the list: %s", error)
            if self.fight:
                self.fight.notes.append(error.answer["error"])
                self._end("stopped")
            if len(plan.ended) >= len(plan.rounds):
                self.again_at = None
                plan.done.set()
            else:
                self.again_at = time.monotonic() + self.waits.again
        return True

    def _tick(self, number: int) -> None:
        fight, link, began = self.fight, self.link, time.perf_counter()
        if fight.last_tick:
            fight.ticks.append((began - fight.last_tick) * 1000)
        fight.last_tick = began
        self.real.due()
        self.shadow.due()
        game = link.game
        if game is not fight.game and not self._back(fight, game):
            return
        began = time.perf_counter()
        try:
            state = link._call(fight.game.page, "get_state", {})
        except HostError as error:
            return self._unplugged(fight, error)
        if self.number != number:
            return
        self._timed_read(fight, (time.perf_counter() - began) * 1000)
        if fight.lost_at is not None:
            fight.lost_at, fight.silent = None, False
            self._write("plugged", on=True)
        if self._ended(fight, state):
            return
        if fight.refused:
            for one, words in fight.refused:
                self._mistake(one, words)
            fight.refused = []
        if self.next:
            self._swap()
        if self.want_acts:
            self._change_acts(fight, self.want_acts)
        if self._must_wait(fight, state):
            return
        self._play(fight, state, began, number)

    def _timed_read(self, fight: Fight, ms: float) -> None:
        fight.reads.append(ms)
        if (stood := max(ms, fight.ticks[-1] if fight.ticks else 0)) > max(BLIND, 2 * fight.late) and not (
                fight.thought or fight.halted):  # a rule that took so long is said already
            fight.blind.append((round(fight.t, 2), round(stood)))
        fight.thought = False
        if self.measuring is not None:
            self.measuring.append(ms)
        now = time.monotonic()
        fight.recent.append((now, ms))
        while fight.recent[0][0] < now - 10:
            fight.recent.popleft()
        enough = len(fight.recent) >= 100 or now - fight.recent[0][0] > 9  # a very slow game gives no 100 reads in 10 s
        if not fight.slow_reads and enough and ms > fight.late:
            late = sum(one > fight.late for _, one in fight.recent)
            if late > len(fight.recent) * 0.05:
                fight.slow_reads = True
                its = spread([one for _, one in fight.recent])
                self._write("slow reads", middle=its["middle"], worst=its["worst"])
                fight.notes.append(SLOW + ONCE_A_FRAME * ("rate" not in self.link.project.config()))

    def _ended(self, fight: Fight, state: dict) -> bool:
        """Take in the new state. Answers True when the attempt is over."""
        time_was, seen = fight.state.get("time"), state.get("time")
        now = time.perf_counter()
        if isinstance(seen, int | float):
            if isinstance(time_was, int | float) and seen < time_was:
                fight.notes.append("The game was reset by something else.")
                self._finish("stopped", tape=False)
                return True
            if seen != fight.clock[0]:
                fight.clock = seen, now
            # A held or finished world has a clock that stands still.
            since = 0 if state.get("held") or state.get("over") else min(now - fight.clock[1], 1 / fight.steps)
            fight.t = max(fight.t, fight.clock[0] + since)
        else:
            fight.t = now - fight.began
        hurt = note_losses(fight.losses, fight.game.about, fight.state, state, fight.t, fight.last_rule)
        self._keep_state(fight, state, now, hurt)
        if state != fight.state:
            fight.changed_at = now
        fight.state, fight.read_at = state, now
        widen(fight.span, fight.game.about, state)
        if fight.t - fight.sampled >= SAMPLE:
            fight.sampled = fight.t
            _see_moves(fight.moved, state, fight.t)
        if not fight.started and not self._write_start(fight):
            return True  # not over, but there is nobody to play with in this moment
        if state.get("crash"):
            self._finish("crashed", crash=state["crash"])
        elif state.get("over"):
            if fight.behind_at is None or state.get("won"):
                self._finish("won" if state.get("won") else "died")
            else:
                self._left(fight)
        return self.fight is not fight

    def _keep_state(self, fight: Fight, state: dict, now: float, must: bool) -> None:
        fight.states.keep(fight.t, state, now, must)

    def _write_start(self, fight: Fight) -> bool:
        """The start line needs the clock time of the first step, which the game knows once it took it. False when its page went away."""
        tape = {}
        if "get_tape" in fight.game.tools:
            try:
                tape = self.link._call(fight.game.page, "get_tape", {}, 5000)
            except HostError as error:
                if error.answer["code"] in (None, "TT-138"):  # its page is there, and refuses
                    raise
                self._unplugged(fight, error)
                return False
            if not tape.get("firstStepAt"):
                return True
        fight.first_step = tape.get("firstStepAt") or round(time.time() * 1000)
        fight.level = tape.get("level", fight.level)
        fight.steps, fight.build = steps_a_second(tape), tape.get("build")
        fight.started = True
        self._start_line(fight)
        return True

    def _start_line(self, fight: Fight) -> None:
        fight.log.write(0, "start", seed=fight.seed, level=fight.level, version=fight.versions[0],
                        acts=fight.acts_used[0], firstStepAt=fight.first_step, rules=fight.rules)

    def _must_wait(self, fight: Fight, state: dict) -> bool:
        """True while the script may not act: the world is held, someone else plays, or the keys cannot land."""
        control, held = state.get("control", "script"), bool(state.get("held")) or self.paused
        if control != fight.control:
            if control == "script" and fight.control == "tape":
                fight.sent, fight.must_stop = None, False  # the last recorded move holds until the script's first
            fight.control = control
            self._write("control", control=control)
        if held and fight.held_since is None:
            fight.held_since, fight.held_t = time.monotonic(), fight.t
            self._write("hold", on=True)
        elif not held and fight.held_since is not None:
            fight.log.write(fight.held_t, "hold", on=False, seconds=round(time.monotonic() - fight.held_since, 1))
            fight.held_since = None
        if held:
            fight.clock = fight.clock[0], time.perf_counter()  # we stopped it, so it does not stand still by itself
        behind = fight.acts != "driver" and not self.link.in_front(fight.game.page)
        if behind and not held and control == "script":
            self._behind(fight)
            if time.monotonic() - fight.behind_at > self.waits.behind:
                self._left(fight)
                return True
        else:
            fight.behind_at = None
        waits = held or control != "script" or behind
        if waits and not fight.waiting:
            self._let_go()
            self._forget(fight)
        if waits:
            for one in self.script.rules:
                one.firing = False
        fight.waiting = waits
        return waits

    def _behind(self, fight: Fight) -> None:
        fight.behind_at = fight.behind_at or time.monotonic()
        if BEHIND not in fight.notes:
            fight.notes.append(BEHIND)
            self._write("note", text=BEHIND)

    def _left(self, fight: Fight) -> None:
        """The keys reach another window, so what happens in the game says nothing about the script."""
        fight.notes.append(LEFT)
        self._finish("stopped")

    def _forget(self, fight: Fight) -> None:
        """The game may not do our last move any more. Send the next one even if it is the same."""
        fight.must_stop = fight.must_stop or fight.sent is not None
        fight.sent = None

    # One tick of the rules

    def _play(self, fight: Fight, state: dict, began: float, number: int) -> None:
        if fight.halted and not self.plan.live and not self.next:  # nobody is there to save a new script
            return self._finish("stopped")
        if fight.played_at:
            fight.played += min(began - fight.played_at, 1)  # a pause, or a world we hold, does not count
        fight.played_at = began
        if self._time_is_up(fight, state):
            return self._finish("stopped", late=True)
        actions = fight.game.about["actions"]
        # Some games start their clock at the first press. Their world goes on, and no menu is open.
        if STOOD not in fight.notes and self._still_for(fight, fight.changed_at) > self.waits.still:
            fight.notes.append(STOOD)
            self._write("note", text=STOOD)
        starts, wrong = [], set()
        if self.script.looks_back:
            fight.past.see(fight.t, state)

        def run(one: Rule) -> tuple:
            asked, reads = self._run(one, state, number)
            fight.looked.update(reads.keys())
            return asked, reads

        def begins(one: Rule, value: dict | None) -> None:
            fight.last_rule = one.text
            starts.append(one)
            self._write("rule", rule=one.text, value=value)

        def fails(one: Rule, error: ScriptError) -> None:
            wrong.add(id(one))
            self._mistake(one, _said(error))

        used, rests = turn(self.script.rules, actions, fight.t, fight.played,
                           lambda one: fight.t - one.last + self._still_for(fight, one.last_at), run, fight.steers, begins, fails)
        if self.number != number:
            return
        since, start, longest = fight.rested
        if fight.played - since > longest:
            start, longest = since, fight.played - since
        # A rule with `every` that steers goes on until its next turn
        acts = rests or any(one.firing for one in self.script.rules)
        fight.rested = fight.played if acts else since, start, longest
        lit = [i for i, one in enumerate(self.script.rules) if one.firing]
        if lit != fight.lit:
            fight.lit = lit
            self._write("lit", rules=lit)
        if starts:
            self._show()
        if "move" in actions and "move" not in used and (fight.must_stop or any((fight.sent or {}).values())):
            # A rule with `every` steers until its next turn, or its move would last one tick.
            used["move"] = (fight.steers, dict(fight.sent)) if rests and fight.sent else (None, self._still(fight))
        for name in sorted(used, key=lambda name: name != "move"):  # move goes first
            one, args = used[name]
            try:
                self._send(fight, state, one, name, args, began if one in starts else None)
            except InputRejectedError:  # the game went behind since this tick began
                self._behind(fight)
            except HostError as error:
                if error.answer["code"] not in (None, "TT-138"):
                    return self._unplugged(fight, error)
                self._count(fight, name, error.answer["error"])
                if one:
                    wrong.add(id(one))
                    fight.refused.append((one, error.answer["error"]))
            if self.number != number:
                return
        for name in fight.asked.keys() - used.keys():
            self._asked_enough(fight, name)
        for one in self.script.rules:
            if id(one) not in wrong and not one.off:
                one.errors = 0
        if self.feed.pages and began - fight.shown_at >= SHOWN:
            fight.shown_at = began
            self._tell_tick(fight, state)
        if self.match and began - fight.matched_at >= MATCHED:
            fight.matched_at = began
            self._follow(state)

    def _time_is_up(self, fight: Fight, state: dict) -> bool:
        """True when limit or stall ends the attempt here. Both count the game's own time, as the attempt's `seconds` does. While
        that stands still, or when the game shares none, they count ours: a stuck run must end."""
        runs = isinstance(state.get("time"), int | float) and not self._still_for(fight)
        now = fight.t, fight.played
        its, ours = (one - was for one, was in zip(now, fight.spent_was or now, strict=True))
        fight.spent, fight.spent_was = fight.spent + min(its if runs else ours, 1), now
        plan, stay = self.plan, fight.stay
        stay.see(state.get("player"), fight.spent, fight.t)
        if plan.limit and fight.spent >= plan.limit:
            fight.time_up = "limit"
            fight.notes.append(f"Its time was up, after {plan.limit:g} s of play.")
        elif plan.stall and stay.now >= plan.stall:
            fight.time_up = "stall"
            fight.notes.append(f"The player stayed near {stay.longest[2]} for {plan.stall:g} s of play, so I stopped the attempt.")
        else:
            return False
        return True

    def _still_for(self, fight: Fight, since: float = 0) -> float:
        """How long the game's clock has stood still, on ours, and no longer than since then. 0 while it runs."""
        if not isinstance(fight.state.get("time"), int | float):
            return 0  # then fight.t is our own clock
        still = time.perf_counter() - max(fight.clock[1], since)
        return still if still > STILL else 0

    def _run(self, one: Rule, state: dict, number: int) -> tuple:
        me, began = threading.current_thread(), time.monotonic()
        self.in_rule = one, began, me, number
        try:
            with seeing(self.fight.way, lambda text: self._say(one, text), self.fight.past):
                return run_rule(one, state, self.script.name)
        finally:
            self.in_rule = None
            # The watchdog may have raised ScriptStopped in us a moment ago. Take it here and nowhere else.
            for _ in range(1000):
                if me not in self.doomed:
                    break
                time.sleep(0.001)
            else:
                raise ScriptStopped
            ms = (time.monotonic() - began) * 1000
            if ms > BLIND and self.fight:
                self.fight.thought = True
            if ms > SLOW_RULE and not one.slow:
                one.slow = True
                self._write("slow rule", rule=one.text, ms=round(ms, 1))

    def _send(self, fight: Fight, state: dict, one: Rule | None, name: str, args: dict, began: float | None) -> None:
        """Send one action. began: when we asked for the state that made its rule start."""
        if name == "move":
            args = {key: round(value, 3) if isinstance(value, float) else value for key, value in args.items()}
            if args == fight.sent:
                # A game may let go of every key by itself, after a message or when its window is left. Then the hero
                # stands still while we think he walks. So say it again now and then. It is no new action.
                if any(args.values()) and fight.acts == "driver" and time.monotonic() - fight.sent_at > REMIND:
                    fight.sent_at = time.monotonic()
                    self.link._call(fight.game.page, name, args)
                return
            fight.sent_at = time.monotonic()
        self.sender = one
        by_keys = fight.acts == "keys" or fight.acts == "both" and name == "move"
        keys = self.real if by_keys else self.shadow
        lasts = _lasts(args, fight.game.about["actions"].get(name, {}).get("args", {}))
        if by_keys:
            if name not in keys.how:
                raise HostError(f'taketurn.json has no key for "{name}".', "add it to keys")
            went = keys.move(args, state) if "axes" in keys.how[name] else keys.tap(name, lasts)
            ms = (time.perf_counter() - began) * 1000 if began and went else None
        else:
            self.link._call(fight.game.page, name, args)
            ms = (time.perf_counter() - began) * 1000 if began else None
            if name in keys.how:  # the same control lights in the input display, in any mode
                keys.move(args, state) if "axes" in keys.how[name] else keys.tap(name, lasts)
            self._acted(fight, one, name, args, ms)
        if ms:
            fight.act_ms.append(ms)
        if name == "move":
            fight.sent, fight.must_stop, fight.steers = args, False, one
            if {"x", "z"} <= args.keys() and (args["x"] or args["z"]):
                fight.way = Place(args["x"], args["z"])

    def _acted(self, fight: Fight, one: Rule | None, name: str, args: dict, ms: float | None) -> None:
        """One line in the log while a rule goes on asking for the same, 120 times a second. The window hears each one."""
        self._count(fight, name)
        said = {"rule": one.text if one else None, "action": name, "args": args}
        last = fight.asked.get(name)
        if last and not ms and last["said"] == said:
            last["times"], last["t"] = last["times"] + 1, fight.t
            self.feed.put("line", t=round(fight.t, 3), kind="action", **said)
            return
        self._asked_enough(fight, name)
        fight.asked[name] = {"said": said, "times": 0}
        self._write("action", **said, **({"actMs": round(ms, 2)} if ms else {}))

    @staticmethod
    def _count(fight: Fight, name: str, refusal: str | None = None) -> None:
        one = fight.asks.setdefault(name, {"times": 0, "refused": 0})
        one["times"] += 1
        if refusal:
            one["refused"], one["words"] = one["refused"] + 1, refusal

    @staticmethod
    def _asked_enough(fight: Fight, name: str) -> None:
        """The rule stopped asking, or asks for something else: say how many more times it asked, until when."""
        last = fight.asked.pop(name, None)
        if last and last["times"]:
            fight.log.write(last["t"], "again", action=name, times=last["times"])

    def _pressed(self, real: bool) -> Callable[[str, str, bool], None]:
        """What to write down when a control goes down and comes up."""
        went: dict = {}
        fight, display = self.fight, self.link.project.config().get("display", {})

        def pressed(action: str, key: str, down: bool) -> None:
            rule = self.sender.text if self.sender else None
            now = fight.t if fight.held_since else fight.t + min(time.perf_counter() - fight.read_at, 0.1)
            control, own = control_of(action, key, display), own_key(action, key, display)
            if down:
                value = deciding(self.sender.reads, self.sender.quiet) if self.sender else None
                went[key] = now, rule, value
                self.feed.put("pressed", t=round(now, 3), control=control, key=own, action=action, rule=rule, value=value)
            if control:
                self.feed.put("input", t=round(now, 3), control=control, key=own, down=down, by="script")
            if real:
                fight.log.write(now, "key", rule=went.get(key, (0, rule))[1], action=action, key=key, down=down)
            if not down and key in went:
                since, rule, value = went.pop(key)
                fight.log.write(now, "input", control=control, action=action, rule=rule, down=round(since, 3),
                                up=round(now, 3), acts=fight.acts, value=value)

        return pressed

    def _mistake(self, one: Rule, words: str) -> None:
        one.errors += 1
        if one.errors == 1:
            self._write("error", rule=one.text, error=words)
        if one.errors >= OFF_AFTER and not one.off:
            one.off, one.firing = True, False
            self._write("off", rule=one.text, error=words)

    def _say(self, one: Rule, text: str) -> None:
        if getattr(one, "said", None) != text:  # not the same line 120 times a second
            one.said = text
            self._write("log", rule=one.text, text=text)

    def _still(self, fight: Fight) -> dict:
        return dict.fromkeys(fight.game.about["actions"].get("move", {}).get("args", {}), 0)

    def _show(self) -> None:
        """Light the rules in the game itself, if it can."""
        game, rules = self.fight.game, self.script.rules
        if "show_rules" in game.tools:
            self._quietly(self.fight, "show_rules", {
                "rules": [{"id": str(i), "text": one.text} for i, one in enumerate(rules)],
                "lit": [str(i) for i, one in enumerate(rules) if one.firing]})

    def _quietly(self, fight: Fight, name: str, args: dict) -> None:
        """A call that may fail without harm."""
        if name in fight.game.tools:
            try:
                self.link._call(fight.game.page, name, args)
            except HostError as error:
                log.info("%s: %s", name, error)

    def _write(self, kind: str, **what) -> None:
        if fight := self.fight:
            fight.log.write(fight.t, kind, **what)
            self.feed.put("line", t=round(fight.t, 3), kind=kind, **what)

    def note(self, kind: str, **what) -> None:
        """Something that was said about this fight. It goes in the log, so that a replay can say it again."""
        if fight := self.fight:
            fight.log.write(fight.t, kind, **what)

    def _follow(self, state: dict) -> None:
        try:
            self.match.see(state)
        except Exception:  # what a package asks for must never stop a fight
            log.exception("the panel")
            self.match = None

    # What the window is told

    def _rules(self) -> str | None:
        return package.parts.get("rules") if (package := self.link.game and self.link.game.package) else None

    def _tell_attempt(self, state: str, **more) -> None:
        fight, plan = self.fight, self.plan
        ended = self.shelf.list()
        best = next((one for one in ended if one.get("best") and one["level"] == fight.level and rules_of(one) == self._rules()), None)
        self.feed.put("attempt", n=fight.n, seed=fight.seed, level=fight.level, state=state,
                      best=best and {"n": best["n"], "seconds": best["seconds"], "won": best["result"] == "won"},
                      start=plan.start, trying=plan.keep and {"n": len(plan.ended) + 1, "of": plan.times},
                      before=[{key: one[key] for key in ("n", "result", "seconds", "killedBy")}
                              for one in ended if one["n"] < fight.n][-2:], **more)

    def _tell_script(self, was: list[dict] | None, **line) -> None:
        self.rule_cards = cards(self.script, was)
        self.feed.put("script", rules=self.rule_cards, name=self.script.name, state="playing", **line)

    def _tell_tick(self, fight: Fight, state: dict) -> None:
        act = fight.act_ms[-1:] and spread(fight.act_ms[-200:])["middle"]
        read = spread([ms for _, ms in fight.recent])["middle"]
        self.feed.put(
            "tick", t=round(fight.t, 3), readMs=read, readsASecond=_a_second(fight.recent), actMs=act or None, slowReads=fight.slow_reads,
            fired=[one.fired for one in self.script.rules],
            off=[i for i, one in enumerate(self.script.rules) if one.off],
            reads=[{key: plain(value) for key, value in one.reads.items()} for one in self.script.rules],
            values={path: value_at(state, path) for path in most_read(fight.looked)},
            shown=marked(fight.game.about, state))

    # Trouble

    def _let_go(self) -> None:
        self.sender = None
        self.real.let_go()
        self.shadow.let_go()

    def _unplugged(self, fight: Fight, error: HostError) -> None:
        """No answer. Let go of the keys, and wait for the game to come back."""
        self._let_go()
        self._forget(fight)
        fight.silent = error.answer["code"] == LATE
        if fight.silent and fight.lost_at is None:
            fight.notes.append(error.answer["error"])
        if fight.lost_at is None:
            fight.lost_at = time.monotonic()
            self._write("plugged", on=False)
        if not fight.silent:
            self.link.lost(fight.game)
        self._give_up(fight)

    def _back(self, fight: Fight, game: Game | None) -> bool:
        """The connection changed. True when the same page is here again, so the attempt goes on."""
        if not game:
            if fight.lost_at is None:  # the page asked again before a read could fail
                self._unplugged(fight, HostError("gone", "", "TT-130"))
            else:
                self._give_up(fight)
            return False
        if game.page is not fight.game.page:
            fight.notes.append(LOADED)
            fight.page_lost = True
            self._finish("stopped", tape=False)
            return False
        self._let_go()
        self._forget(fight)
        fight.game = game
        self.link._call(game.page, "set_acts", {"acts": fight.acts})
        return True

    def _give_up(self, fight: Fight) -> None:
        if time.monotonic() - fight.lost_at < self.waits.back:
            return
        if fight.silent:  # the page is there, and its one thread is stuck
            self._finish("crashed", crash={"message": "The game stopped answering", "step": None})
        else:
            fight.notes.append("The game's page closed, or lost its connection.")
            fight.page_lost = True
            self._picture(fight, 0, time.time())  # first, so that the answer can name it: it may show an error
            if (picture := self.shelf.attempts / f"{fight.n}.png").is_file():
                fight.notes.append(f"What it showed then: {picture.relative_to(self.link.project.folder).as_posix()}")
            self._finish("stopped")

    def _guard(self) -> None:
        """The watchdog."""
        while not self.closed.wait(0.02):
            stuck = self.in_rule
            if not stuck or time.monotonic() - stuck[1] < self.waits.rule:
                continue
            one, _, thread, number = stuck
            self.doomed.add(thread)
            if self.in_rule is not stuck:  # it just ended by itself
                self.doomed.discard(thread)
                continue
            try:
                self.real.let_go(for_good=True)
            except Exception:
                log.exception("let go")
            with self.lock:
                goes_on = self.number == number and self.fight is not None
                if goes_on:
                    self.number += 1
                    self._write("stuck", rule=one.text)
                    self.script_error = {"rule": one.text, "error": "This rule took over 1 s, so I stopped the script."}
                    self.fight.notes.append(f'"{one.text}" took over 1 s, so I stopped the script.')
                    # A live fight goes on with no rules, and the next save plays in it. Any other one ends here.
                    self.fight.halted = True
                    self.script = Script(self.script.source, self.script.name, [], file=self.script.file)
                number = self.number
            stop_thread(thread)
            thread.join(1)
            self.doomed.discard(thread)
            self.in_rule = None if self.in_rule is stuck else self.in_rule
            with self.lock:
                if goes_on and self.number == number and self.fight:
                    self._forget(self.fight)
                    self._new_keys()
                    self._start_thread()

    # Changes in the middle of an attempt

    def _change_acts(self, fight: Fight, acts: str) -> None:
        self._let_go()
        self._quietly(fight, "move", self._still(fight))
        self.link._call(fight.game.page, "set_acts", {"acts": acts})
        fight.acts, fight.sent, fight.must_stop = acts, None, False
        if acts not in fight.acts_used:
            fight.acts_used.append(acts)
        self._write("acts", acts=acts)
        self.want_acts = None

    def _swap(self) -> None:
        """Put the saved script in. Rules with the same sentence keep their count and their timer."""
        (new, line), self.next = self.next, None
        old = {one.text: one for one in self.script.rules}
        for one in new.rules:
            if was := old.get(one.text):
                one.fired, one.last, one.last_at = was.fired, was.last, was.last_at
                one.firing, one.quiet = was.firing, was.quiet
        self.script, self.script_error = new, None
        self.fight.lit, self.fight.halted = [], False
        if self.fight.versions[-1] != line["version"]:
            self.fight.versions.append(line["version"])
        self._write("script", **line, rules=[one.text for one in new.rules])
        self._tell_script(self.rule_cards, **line)
        self._show()

    def _watch(self, plan: Plan) -> None:
        """See each save of the script, until the plan is done."""
        seen = self.script.source
        # step: the file was still for 50 ms. The timeout looks again anyway, and ends the wait of a half written save.
        for _ in watch(plan.file.parent, stop_event=plan.done, step=50, debounce=400, rust_timeout=200,
                       yield_on_timeout=True, recursive=False, raise_interrupt=False):
            if plan.done.is_set():
                return
            try:
                text, at = plan.file.read_text(encoding="utf-8-sig", errors="replace"), plan.file.stat().st_mtime
            except OSError:
                continue  # being replaced
            try:
                text = with_values(text, plan.values, plan.named)
            except ScriptError as error:
                if text != seen:
                    seen = text
                    self._bad_save(error)
                continue
            if text != seen:
                seen = text
                self._saved(text, at)
            elif self.writing and time.monotonic() - self.writing[0] > self.waits.writing:
                error, self.writing = self.writing[1], None
                self._bad_save(error)

    def _saved(self, text: str, at: float) -> None:
        now = self.next[0] if self.next else self.script
        if text == now.source:  # the same text again
            self.writing = self.script_error = None
            return
        fight = self.fight
        state = fight.state if fight and fight.state else self.link.call("get_state")
        actions = (fight.game if fight else self.link.wait_for_game()).about["actions"]
        tried = text, now.name, state, actions, fight.way if fight else None, self.waits.rule, now.file
        try:
            try:
                ms, new = timed(check, *tried)
            except ScriptError as error:
                if not error.slow:
                    raise
                ms, new = timed(check, *tried)  # a PC that stood still for a moment must not cost the user a save
        except ScriptError as error:
            if error.half:
                self.writing = self.writing[0] if self.writing else time.monotonic(), error
            else:
                self.writing = None
                self._bad_save(error)
            return
        self.writing = None
        write_s, self.answered = self.answered and round(at - self.answered, 1), None
        was = {one.text: one.code for one in self.script.rules}
        line = {"version": self.shelf.version(text), "loadMs": round(ms, 1),
                "changed": [one.text for one in new.rules if was.get(one.text) != one.code]}
        if write_s and write_s > 0:
            line["writeS"] = write_s
        self.next = new, line

    def _bad_save(self, error: ScriptError) -> None:
        self.script_error = {"rule": error.rule, "error": _said(error)}
        self._write("bad save", **self.script_error)

    # An attempt ends

    def _finish(self, result: str, tape: bool = True, crash: dict | None = None, late: bool = False) -> None:
        """The script's thread ends the attempt, and plans the next one. late: its time was up, which counts as a try."""
        self._let_go()
        if crash and self.fight:
            crash = told(crash, self.fight.game.page.origin)
        with self.lock:
            fight, plan = self.fight, self.plan
            if not fight:
                return
            self._end(result, tape, crash)
            tried = len(plan.ended)
            more = tried < plan.times if plan.times else result != "won"
            if plan.keep and more and (late or result != "stopped" or plan.rounds and (fight.halted or fight.page_lost)):
                plan.seed += not plan.hold_seed
                self.again_at = time.monotonic() + (self.waits.ending if result == "won" and not plan.rounds else self.waits.again)
            else:
                plan.done.set()

    def _end(self, result: str, tape: bool = True, crash: dict | None = None) -> None:
        """Write the attempt down. The caller holds the lock, and no key is down."""
        fight = self.fight
        if not fight:
            return
        self.want_acts = None
        ending, link = None, self.link
        if result == "crashed":
            link.crashed = fight.game.page
        try:
            if tape and link.game is fight.game and not fight.silent and "get_tape" in fight.game.tools:
                played = link._call(fight.game.page, "get_tape", {}, 5000)
                self.shelf.write(fight.n, ".tape.json", played)
                fight.first_step = fight.first_step or played.get("firstStepAt")
                fight.build = fight.build or played.get("build")
                if "tape_result" in fight.game.tools:
                    ending = self._ending(fight, result in ("won", "died"))
        except HostError as error:
            log.warning("the tape of attempt %s: %s", fight.n, error)
        if not fight.started:
            self._start_line(fight)
        if self.match and fight.state:
            self._follow({**fight.state, "over": True} if result in ("won", "died") else fight.state)
        record = self._record(result, fight) | ({"crash": crash} if crash else {}) | {"hash": ending}
        for name in list(fight.asked):
            self._asked_enough(fight, name)
        self._write("end", result=result, killedBy=record["killedBy"])
        self._tell_attempt(result, seconds=record["seconds"], killedBy=record["killedBy"],
                           **({"crash": crash} if crash else {}))
        fight.log.close()
        self._keep_state(fight, fight.state, 0, True)  # how it ended, whole
        fight.states.close()
        if result == "crashed" and fight.silent:
            self._tape_from_log(fight)
        self.shelf.write(fight.n, ".json", record)
        self.fight, self.played = None, time.monotonic()
        self.plan.ended.append(record | {"changed": self._try(fight, record)})
        self.tell_story(fight.n)
        # On a thread of its own: a picture takes a while, and the next attempt must not wait for it. After a stop the
        # world goes on, so there is no last step to wait for.
        if fight.page_lost:
            return
        picturing = threading.Thread(target=self._picture, daemon=True, name="picture",
                                     args=(fight, 0 if result == "stopped" else PAINT, time.time()))
        picturing.start()
        self.picturing = picturing  # only now: another thread may be about to wait for it

    def _ending(self, fight: Fight, over: bool) -> str | None:
        """The game's hash at the last step of the tape that is kept. After a stop the game plays on, so a step may come between the
        tape and the hash. Then both are read again, until the hash stays the same around a tape. None when it never does."""
        def read() -> str | None:
            return self.link._call(fight.game.page, "tape_result", {}).get("hash")

        ending, until = read(), time.monotonic() + 1
        while not over:
            played, before = self.link._call(fight.game.page, "get_tape", {}, 5000), ending
            if (ending := read()) == before:
                self.shelf.write(fight.n, ".tape.json", played)
                break
            if time.monotonic() > until:
                return None
        return ending

    def _try(self, fight: Fight, record: dict) -> dict:
        """One line in tries.jsonl for each try: how it ended, and what the script had that the try before had not."""
        shelf, plan = self.shelf, self.plan
        last = next((one for n in reversed(shelf.numbers()) if n < fight.n and (one := shelf.read(n))
                     and (not plan.rounds or one.get("scriptFile") == plan.named)), None)  # not the other script of a list
        change = {}
        try:
            if last:
                old, new = ((shelf.versions / f"{one['versions'][-1]}.py").read_text(encoding="utf-8")
                            for one in (last, record))
                change = story.changed(old, new)
            with (shelf.root / "tries.jsonl").open("a", encoding="utf-8", newline="\n") as file:
                file.write(json.dumps({
                    "n": fight.n, "try": plan.keep and {"n": len(plan.ended) + 1, "of": plan.times} or None,
                    "endedAt": round(time.time(), 1), "changed": change,
                    **{key: record[key] for key in ("seed", "level", "result", "seconds", "killedBy", "lastRule",
                                                    "versions")}}) + "\n")
        except (OSError, LookupError) as error:  # the attempt itself is saved already
            log.warning("no line in tries.jsonl for attempt %s: %s", fight.n, error)
        return change

    def wait_for_picture(self) -> None:
        """The last frame of the attempt that just ended comes first: what we do next would paint over it."""
        if self.picturing:
            self.picturing.join(2)

    def _picture(self, fight: Fight, wait: float, ended: float) -> None:
        """<n>.png, the last frame of the attempt. It is extra: without it the attempt is still whole.

        A game may start again by itself a moment after the end. So we look at once, and once more when the last step is
        drawn. The first look counts only when the second one came too late."""
        page = fight.game.page
        first = self.link.glance(page.handle) if wait else None
        if self.closed.wait(wait):
            return
        if not self._look(fight, ended, bool(first)) and first:
            (self.shelf.attempts / f"{fight.n}.png").write_bytes(encode_png(first))

    def _look(self, fight: Fight, ended: float, first: bool) -> bool:
        """Take the picture, unless the game shows something else by now. first: we have an earlier one."""
        page = fight.game.page
        if self.begun > ended or not page.sid or first and not self._shows_the_end(fight):
            return False
        try:
            seen = self.link.tt.observe.capture(page.sid, label=f"the end of attempt {fight.n}")
            # The look is quick. To pack it as PNG takes a second, and the next attempt may begin in that time
            if ended < self.begun <= seen.captured_at_ms / 1000 + 0.1:
                return False
            (self.shelf.attempts / f"{fight.n}.png").write_bytes(seen.image_bytes)
            return True
        except (TakeTurnError, HostError, OSError, TypeError) as error:
            log.warning("no last picture of attempt %s: %s", fight.n, error)
            return False

    def _shows_the_end(self, fight: Fight) -> bool:
        """False when the game has started again by itself. One that stopped answering is not asked: the question would wait
        there, in front of the next reset."""
        if fight.silent:
            return False
        try:
            state = self.link._call(fight.game.page, "get_state", {})
        except HostError:
            return False
        return bool(state.get("over") or state.get("crash"))

    def tell_story(self, n: int | None = None, playing: int | None = None) -> None:
        """The film views `list` and `loss`. n: the run that `loss` is about. Without it, the last one."""
        runs = self.runs = story.runs(self.shelf)
        self.feed.put("list", runs=runs, playing=playing)
        n = n or (runs[-1]["n"] if runs else None)
        if n and (ended := story.ending(self.shelf, n)):
            self.feed.put("loss", **ended)

    def _tape_from_log(self, fight: Fight) -> None:
        """A game that stopped answering gives no tape. Make one from what we sent, at the step its time falls on."""
        inputs = [[int(line["t"] * fight.steps), line["action"], list(line["args"].values())]
                  for line in story.spelled_out(story.lines(self.shelf, fight.n)) if line["kind"] == "action"]
        self.shelf.write(fight.n, ".tape.json", {
            "seed": _first(fight.seed, 1), "level": fight.level, "steps": int(fight.t * fight.steps), "firstStepAt": fight.first_step,
            "inputs": inputs, "stepsPerSecond": fight.steps, "from": "log"})

    def _record(self, result: str, fight: Fight) -> dict:
        seconds = fight.state.get("time")
        act = spread(fight.act_ms)
        record = {
            "n": fight.n, "versions": fight.versions, "seed": fight.seed, "level": fight.level,
            "acts": fight.acts_used, "seconds": round(seconds if isinstance(seconds, int | float) else fight.t, 2),
            "result": result, "killedBy": fight.state.get("killedBy"), "lastRule": fight.last_rule,
            "firstStepAt": fight.first_step, "actMs": {key: act[key] for key in ("middle", "p95", "worst", "count")},
            "readMs": _reads(fight.reads, fight.late), "connectTries": fight.game.page.tries, "from": self.plan.start,
            "address": self.link.address, "ranges": fight.span, "scriptFile": self.plan.named, "hostVersion": __version__,
            "gameVersion": fight.build or _version(fight.game)}
        if fight.game.package:
            record["package"] = fight.game.package.names()
        if self.plan.seed_as_last and not self.plan.ended and fight.seed is not None:
            record["seedAsLast"] = True
        if self.plan.values:
            record["set"] = self.plan.values
        if fight.time_up:
            record["timeUp"] = fight.time_up
        if fight.states.last:
            record["states"] = self.shelf.states(fight.n).relative_to(self.shelf.root.parent).as_posix()
        if fight.slow_reads:
            record["slowReads"] = True
        if fight.page_lost:
            record["pageLost"] = True
        marks = [{"rule": one.text, "off": one.off, "slow": one.slow, "errors": one.errors}
                 for one in self.script.rules if one.off or one.slow or one.errors]
        if fight.same_as and len(fight.versions) == 1:
            record["sameRulesAs"] = fight.same_as
        notes, (_, start, longest) = list(fight.notes), fight.rested
        if longest >= self.waits.quiet:
            notes.append(f"No rule acted for {longest:.0f} s of play, from {start:.0f} s on.")
        long, since, where = fight.stay.longest
        if long >= self.waits.stuck and long > 2 * longest and not self.plan.stall:  # else no rule acted, and that is why
            notes.append(f"The player stayed near {where} for {long:.0f} s of play, from {since:.0f} s on. To end such an attempt: --stall 20.")
        if fight.blind:
            at, ms = max(fight.blind, key=lambda one: one[1])
            times = f"{len(fight.blind)} times, and the longest was" if len(fight.blind) > 1 else "for"
            notes.append(f"The script saw nothing {times} {ms} ms, at {at:g} s: the PC or the game stood still.")
            last, ms = fight.blind[-1]
            if result == "died" and fight.t - last <= AFTER:
                record["blind"] = {"t": last, "ms": ms}
                notes.append(f"The run was lost {max(0, fight.t - last):.1f} s after such a moment, so it may not be the script's fault. "
                             "Play this seed once more.")
        if result == "died" and (still := frozen(fight.moved, fight.t)):
            notes.append("These stood still before the end: " + ", ".join(
                f"{path} stayed at {value:g} for the last {long:.0f} s" for path, value, long in still) + ".")
        for name, one in fight.asks.items():
            if one["refused"] == one["times"] > 2:
                notes.append(f"The game said no to {name} each of the {one['times']} times: {one['words']}")
        record["asks"] = {name: {key: one[key] for key in ("times", "refused")} for name, one in fight.asks.items()}
        if acted := {one.text: one.fired for one in self.script.rules if one.fired}:
            record["acted"] = acted
        record["losses"] = [one for one in fight.losses if not runs_down(one)]
        for key, found in (("marks", marks), ("notes", notes), ("scriptError", self.script_error)):
            if found:
                record[key] = found
        if values := last_values(fight.state):
            record["values"] = values
        if result == "running" and self.writing:
            record["script"] = "Writing..."
        return record


def _a_second(recent: deque) -> int | None:
    """How often the script saw the game in a second, over the last 10 s."""
    long = recent[-1][0] - recent[0][0] if recent else 0
    return round((len(recent) - 1) / long) if long > 0.5 else None


def _reads(ms: list[float], late: float) -> dict:
    return {**spread(ms), "late": sum(one > late for one in ms)}


def _version(game: Game) -> str | None:
    """What the game calls itself. The endpoint says "0" for one that gave no version."""
    said = game.about.get("version")
    return said if said not in (None, "", "0") else None


def _as_last(args: dict, last: dict, game: Game) -> bool:
    """Nobody asked for a seed, so it is the one of the last attempt."""
    return args.get("seed") is None and last.get("seed") is not None and "seed" in _takes(game)


def _takes(game: Game) -> dict:
    """What the game's reset takes: a seed, a level, both or neither."""
    return game.about.get("tools", {}).get("reset", {}).get("args", {})


def _lasts(args: dict, takes: dict) -> float | None:
    """How long an action goes on. A rule may leave it out, and then the game uses its own default, so we do too."""
    for name in ("seconds", "over"):
        given = args.get(name, (takes.get(name) or {}).get("default") if isinstance(takes.get(name), dict) else None)
        if isinstance(given, int | float) and given:
            return given
    return None


def _first(*values):
    """The first one that is there. A level 0 is a level."""
    return next((one for one in values if one is not None), None)


def last_values(state: dict) -> dict:
    """The plain values a game ended with, such as player.coins. No lists: a crowd would fill the record."""
    flat = {}
    for name, value in state.items():
        if name not in SAID:
            flat |= {f"{name}.{key}": one for key, one in value.items()} if isinstance(value, dict) else {name: value}
    return dict([(key, one) for key, one in flat.items() if isinstance(one, str | int | float)][:40])


def _see_moves(moved: dict, state: dict, t: float) -> None:
    """Keep since when each plain number has the value it has now."""
    for path, value in last_values(state).items():
        if isinstance(value, bool) or not isinstance(value, int | float):
            continue
        was = moved.get(path)
        if not was or was[0] != value:
            moved[path] = value, t, (was[2] + 1 if was else 0)


def frozen(moved: dict, t: float) -> list[tuple[str, float, float]]:
    """The numbers that moved for a good while and then stood still up to the end, such as a fuel that nobody fills any more. Where he
    stands is no such number: how long he stayed on one spot is said already."""
    found = [(path, value, t - since) for path, (value, since, times) in moved.items()
             if times >= MOVED and t - since >= FROZEN and path not in ("player.x", "player.y", "player.z")]
    return sorted(found, key=lambda one: -one[2])[:3]


def _said(error: ScriptError) -> str:
    rule = f'In "{error.rule}": ' if error.rule else ""
    return f"{rule}{error}".rstrip(".") + "."


class Relive:
    """A replay in the window. The game plays its tape, and the rules, the values and the keys come from the log."""

    def __init__(self, engine: Engine, n: int, record: dict, speed: float):
        self.engine, self.feed, self.n = engine, engine.feed, n
        shelf = engine.shelf
        lines, project = story.spelled_out(story.lines(shelf, n)), engine.link.project.config()
        self.due: list[tuple[float, str, dict]] = [
            (row["t"], "pressed", {**row, "key": key_of(row["action"], row["control"], project)}) for row in story.pressed(lines)]
        for line in lines:
            if line["kind"] == "input":
                by = line.get("by", "script")
                if line["control"]:
                    key = key_of(line["action"], line["control"], project)
                    self.due += [(line[way], "input", {"t": line[way], "control": line["control"], "key": key, "down": way == "down",
                                                       "by": by}) for way in ("down", "up")]
            elif line["kind"] not in ("start", "end", "key"):
                self.due.append((line["t"], "line", line))
        self.due.sort(key=lambda one: one[0])
        self.fired: Counter = Counter()
        self.looked: Counter = Counter()
        self.acts: list[float] = []
        self.reads: list[float] = []
        self.step, self.steps = -1, steps_a_second(shelf.tape(n) or {})
        engine.playing_back = {"n": n, "speed": speed}
        ended = shelf.list()
        best = next((one for one in ended if one.get("best") and one["level"] == record.get("level") and rules_of(one) == rules_of(record)), None)
        self.feed.put("attempt", n=n, seed=record.get("seed"), level=record.get("level"), state="replay", speed=speed,
                      best=best and {"n": best["n"], "seconds": best["seconds"], "won": best["result"] == "won"},
                      start=record.get("from"), before=[
                          {key: one[key] for key in ("n", "result", "seconds", "killedBy")}
                          for one in ended if one["n"] < n][-2:])
        engine.tell_story(n, playing=n)
        self.cards: list[dict] | None = None
        self.script = Script("", "", [])
        self.file = engine._whole(record.get("scriptFile") or project.get("script") or "taketurn/script.py")  # we show a saved copy of it
        self._load((record.get("versions") or [None])[0])
        self.match = None
        if engine.match and engine.link.game:  # one of its own: the agent must not hear of old news
            self.match = type(engine.match)(self.feed, engine.match.home)
            self.match.use(engine.link.game, project)

    def _load(self, version: int | None, /, **line) -> None:  # the line of a log has a version too
        file = self.engine.shelf.versions / f"{version}.py"
        if file.is_file():
            text = file.read_text(encoding="utf-8")  # another's script is only shown
            self.script = titles(text, file.name) if self.engine.link.project.config().get("played") else load(text, file.name, self.file)
            was, self.cards = self.cards, cards(self.script, self.cards)
            self.feed.put("script", rules=self.cards, name=file.name, state="playing", **line if was else {})

    def tell(self, t: float) -> None:
        """Every line and every key of the log, up to this moment."""
        while self.due and self.due[0][0] <= t + 1e-6:
            _, kind, line = self.due.pop(0)
            if line.get("kind") in ("call", "said"):
                self.feed.put(line["kind"], **{key: one for key, one in line.items() if key not in ("kind", "t")})
                continue
            if kind != "line":
                self.feed.put(kind, **line)
                continue
            if line["kind"] == "script":
                self._load(line["version"], **{key: line[key] for key in ("version", "writeS", "loadMs", "changed")
                                               if key in line})
            if line["kind"] == "rule":
                self.fired[line["rule"]] += 1
            if line.get("actMs"):
                self.acts.append(line["actMs"])
            self.feed.put("line", **line)

    def follow(self, state: dict) -> None:
        """Say all that had happened by this step."""
        t = state.get("time") or 0
        if round(t * self.steps) == self.step:
            return
        self.step, began = round(t * self.steps), time.perf_counter()
        self.tell(t)
        if self.match:
            self.match.see(state)
        found = []
        for one in self.script.rules:  # only to see what each one reads. Nothing they ask for is sent
            try:
                with seeing(None, lambda _: None):
                    found.append(run_rule(one, state, self.script.name)[1])
            except ScriptError:
                found.append({})
            self.looked.update(found[-1].keys())
        self.feed.put("tick", t=t, readMs=None, actMs=spread(self.acts)["middle"], slowReads=False,
                      fired=[self.fired[one.text] for one in self.script.rules], off=[],
                      reads=[{key: plain(value) for key, value in one.items()} for one in found],
                      values={path: value_at(state, path) for path in most_read(self.looked)},
                      shown=marked(self.engine.link.game.about, state) if self.engine.link.game else {},
                      step=self.step, ms=round((time.perf_counter() - began) * 1000, 2))

    def close(self) -> None:
        self.engine.playing_back = None
        if self.engine.match:
            self.engine.match.show()
        for _, kind, line in self.due:  # no cap may stay lit
            if kind == "input" and not line["down"]:
                self.feed.put("input", **line)
        self.feed.put("line", kind="lit", rules=[], t=0)
        record = self.engine.shelf.read(self.n) or {}
        last = {key: value for key, value in self.feed.kept["attempt"].items() if key != "type"}
        self.engine.tell_story(self.n)
        self.feed.put("attempt", **{**last, "state": record.get(
            "result", "stopped"), "seconds": record.get("seconds"), "killedBy": record.get("killedBy")})
