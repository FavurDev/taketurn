"""The script language: https://taketurn.favur.dev/docs/scripts.md, or `taketurn-host help rules`. A script is plain Python
that imports these names.

Standard library only, so a script loads in a moment.
"""

import ast
import ctypes
import math
import os
import random
import re
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from types import CodeType
from typing import NamedTuple

from taketurn_host.stay import Stay, place_of

LONGEST_SENTENCE = 45
LOOKS_BACK = re.compile(r"\b(before|speed|still_for|ahead)\b")  # a script with one of these needs the states of the last second
MEMORY, SAMPLE = 1.0, 0.05  # seconds. How far back a rule can look, and how far apart the states we keep are
MISS_AGAIN = 1.0  # seconds. A rule with `miss` that goes on asking gets a new chance after this long

# What the code that runs on this thread can see: the list that @rule adds to while a file loads, the last way
# the hero moved, what the game was like a moment ago, and where log() writes.
_now = threading.local()


class ScriptStopped(BaseException):
    """Raised inside a script that runs too long. Not an Exception, so a rule's own `except` lets it through."""


class ScriptError(Exception):
    """A mistake in a script, in words for the person or the agent that wrote it."""

    def __init__(self, words: str, line: int | None = None, rule: str | None = None, half: bool = False,
                 slow: bool = False, type: str = "wrong action"):
        self.words, self.line, self.rule = words, line, rule
        self.half = half  # it does not parse, so it may be only half written
        self.slow = slow  # it ran out of time, which may be the PC's fault
        self.type = type  # Python's own name for it, such as KeyError
        super().__init__(f"Line {line}: {words}" if line else words)

    @classmethod
    def of(cls, error: BaseException, name: str, rule: str | None = None) -> "ScriptError":
        if isinstance(error, SyntaxError) and error.filename == name:
            return cls(error.msg, error.lineno, rule, half=True, type="SyntaxError")
        line, trace = None, error.__traceback__
        while trace:  # the last place in the script itself, not in a helper it called
            if trace.tb_frame.f_code.co_filename == name:
                line = trace.tb_lineno
            trace = trace.tb_next
        name = type(error).__name__
        return cls(f"{name}: {error}" if isinstance(error, KeyError) else str(error) or name, line, rule, type=name)


# Rules


@dataclass
class Rule:
    text: str
    run: Callable
    every: float
    code: str = ""  # its source without line numbers, to tell if a save changed it
    late: float = 0  # seconds from what it sees to what it does
    miss: float = 0  # how often it does nothing, from 0 to 1
    fired: int = 0
    firing: bool = False
    last: float | None = None  # when it fired last, for `every`
    last_at: float = 0  # and on our clock, for a game whose own clock stands still
    quiet: dict = field(default_factory=dict)  # what it read the last time it ran and did not fire
    reads: dict = field(default_factory=dict)  # what it read the last time it ran
    errors: int = 0  # in a row
    off: bool = False
    slow: bool = False
    later: list = field(default_factory=list)  # what it asked for with after() or late: when, the action, its words, what it read
    asking: bool = False  # for `miss`: it asked the last time too, so this is the same occasion
    moving: bool = False  # for a move with `late`: it asked for one the last time too
    held: dict | None = None  # and the one that goes on now
    missed: bool = False
    chance_at: float = 0


@dataclass
class Script:
    source: str
    name: str
    rules: list[Rule]
    names: frozenset = frozenset()  # what its functions can use
    looks_back: bool = False
    file: str = ""  # its whole path, for its own `__file__`. Its name is what people read


def rule(sentence: str, first: bool = False, every: float = 0, late: float = 0, miss: float = 0) -> Callable:
    """Mark a rule. The sentence is what people read while it plays, 45 characters at most.

    first=True: put it on top. every=3: at most once in 3 seconds.
    late=0.3, miss=0.2: play like a person, who acts 0.3 s after he sees it, and misses one time in five.
    """
    if not isinstance(sentence, str) or not sentence.strip():
        raise ValueError('A rule starts with its sentence: @rule("When health is low, get a health pack")')
    if len(sentence) > LONGEST_SENTENCE:
        raise ValueError(f"This sentence has {len(sentence)} characters. The limit is {LONGEST_SENTENCE}.")
    if late < 0 or not 0 <= miss < 1:
        raise ValueError("late is a number of seconds, such as 0.3. miss goes from 0 to 1, and 0.2 is one time in five")

    def mark(function: Callable) -> Callable:
        rules = getattr(_now, "rules", None)
        if rules is not None:
            if any(sentence == one.text for one, _ in rules):
                raise ValueError(f'Two rules say "{sentence}". Each needs its own sentence.')
            rules.append((Rule(sentence, function, every, late=late, miss=miss), first))
        return function

    return mark


def load(source: str, name: str, file: Path | str = "") -> Script:
    """Run a script's text and collect its rules, the first=True ones on top. name: for messages. file: its whole path, so that it
    finds the files beside it, wherever the host was started."""
    _now.rules = found = []
    forget(Path(file).parent if file else None)
    try:
        tree = ast.parse(source, name)
        code: CodeType = compile(tree, name, "exec")
        exec(code, inside := {"__name__": "script", "__file__": str(file or name)})
    except ScriptStopped:
        raise
    except BaseException as error:  # a script may even call exit()
        raise ScriptError.of(error, name) from None
    finally:
        del _now.rules
    written = {one.decorator_list[0].lineno: ast.dump(one) for one in ast.walk(tree)
               if isinstance(one, ast.FunctionDef) and one.decorator_list}
    for one, _ in found:
        one.code = written.get(getattr(getattr(one.run, "__code__", None), "co_firstlineno", None), "")
    return Script(source, name, [one for one, first in found if first] + [one for one, first in found if not first],
                  frozenset(inside), bool(LOOKS_BACK.search(source)), str(file))


def forget(folder: Path | None) -> None:
    """Python reads a file it imports once. Drop the ones in the script's folder, so that a change in a file that two scripts share
    counts at the next run, and not only once the host starts again."""
    if not folder or not folder.is_absolute():
        return
    inside = os.path.normcase(str(folder)) + os.sep
    for name, module in list(sys.modules.items()):
        file = os.path.normcase(getattr(module, "__file__", None) or "")
        if file.startswith(inside) and "site-packages" not in file and name.partition(".")[0] not in ("taketurn", "taketurn_host", "__main__"):
            del sys.modules[name]


def with_values(source: str, values: dict, name: str) -> str:
    """The script's text with these numbers in it, for `run --set bank_at=5`. Each stands at the top: bank_at = 3."""
    try:
        tree = ast.parse(source, name)
    except (SyntaxError, ValueError):
        return source  # to load it says what is wrong
    there: dict[str, list] = {}
    for one in tree.body:
        target = one.targets[0] if isinstance(one, ast.Assign) and len(one.targets) == 1 else getattr(one, "target", None)
        if isinstance(one, ast.Assign | ast.AnnAssign) and one.value and isinstance(target, ast.Name):
            there.setdefault(target.id, []).append(one.value)
    if missing := [key for key in values if key not in there]:
        raise ScriptError(f'{name} has no "{missing[0]}" at the top. It has: {", ".join(there) or "none"}. '
                          f"Write {missing[0]} = 3 there, outside the rules.")
    text = source.encode()
    starts = [0, *(found.end() for found in re.finditer(rb"\n", text))]
    cuts = [(starts[at.lineno - 1] + at.col_offset, starts[at.end_lineno - 1] + at.end_col_offset, repr(values[key]).encode())
            for key in values for at in there[key]]
    for begin, end, new in sorted(cuts, reverse=True):
        text = text[:begin] + new + text[end:]
    return text.decode()


def titles(source: str, name: str) -> Script:
    """The rules of a script from somebody else's file, in order. To read only: none of its code runs, and no rule acts."""
    first, others = [], []
    for one in ast.walk(ast.parse(source, name)):
        for mark in one.decorator_list if isinstance(one, ast.FunctionDef) else ():
            if not (isinstance(mark, ast.Call) and isinstance(mark.func, ast.Name) and mark.func.id == "rule" and mark.args
                    and isinstance(mark.args[0], ast.Constant) and isinstance(mark.args[0].value, str)):
                continue
            on_top = any(key.arg == "first" and getattr(key.value, "value", False) is True for key in mark.keywords)
            # An empty function on the same line, so the card finds the rule's own text
            empty = compile("\n" * (mark.lineno - 1) + "def rule(s): pass", name, "exec")
            made: dict = {}
            exec(empty, made)  # our own line, not the file's
            (first if on_top else others).append(Rule(mark.args[0].value[:LONGEST_SENTENCE], made["rule"], 0, ast.dump(one)))
    return Script(source, name, first + others)


def check(source: str, name: str, state: dict | None, actions: dict, moved: "Place | None", limit: float,
          file: Path | str = "") -> Script:
    """Load a script and run each rule once against this state, on a thread of its own, inside the limit. With no state, only
    load it: that needs no game.

    What the rules ask for and what they log is thrown away. The answer is loaded again, so its variables are fresh.
    """
    done: list = []

    def work() -> None:
        try:
            tried = load(source, name, file)
            for one in tried.rules if state is not None else ():
                with seeing(moved, lambda _: None):
                    for action in run_rule(one, state, tried.name)[0]:
                        arguments(action, actions, one)
            done.append(load(source, name, file))
        except ScriptError as error:
            done.append(error)
        except ScriptStopped:
            pass

    thread = threading.Thread(target=work, name="script check", daemon=True)
    thread.start()
    thread.join(limit)
    if thread.is_alive() and not done:
        stop_thread(thread)
        raise ScriptError(f"The script took over {limit:g} s to try, so I did not use it.", slow=True)
    if isinstance(done[0], ScriptError):
        raise done[0]
    return done[0]


def stop_thread(thread: threading.Thread) -> None:
    """Raise ScriptStopped in a thread. It ends a busy loop, but not a sleep."""
    ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(thread.ident), ctypes.py_object(ScriptStopped))


class seeing:
    """What helpers and log() use while a rule runs on this thread."""

    def __init__(self, moved: "Place | None", say: Callable[[str], None], past: "Past | None" = None):
        self.moved, self.say, self.past = moved, say, past

    def __enter__(self) -> None:
        _now.moved, _now.say, _now.past = self.moved, self.say, self.past

    def __exit__(self, *_) -> None:
        _now.moved = _now.say = _now.past = None


def run_rule(one: Rule, state: dict, name: str) -> tuple[list["Action"], dict]:
    """Run a rule once. Answers the actions it asks for, and each value it read, in order."""
    reads: dict = {}
    try:
        answer = one.run(Seen(state, "", reads))
        asked = [action for action in (answer if isinstance(answer, tuple | list) else [answer]) if action is not None]
        for action in asked:
            if not isinstance(action, Action):
                raise TypeError(f"A rule returns actions, such as do.move(...), or nothing. This one returned {action!r}")
    except ScriptStopped:
        raise
    except BaseException as error:
        raise ScriptError.of(error, name, one.text) from None
    return asked, reads


def deciding(reads: dict, quiet: dict) -> dict | None:
    """The first value read that changed since the rule last ran without firing. If none did, the first one read."""
    for key, value in reads.items():
        if key in quiet and quiet[key] != value:
            return {"name": key, "was": quiet[key], "now": value}
    for key, value in reads.items():
        return {"name": key, "was": quiet.get(key), "now": value}
    return None


def turn(rules: list[Rule], actions: dict, t: float, now: float, waited: Callable, run: Callable, steers: Rule | None,
         begins: Callable, fails: Callable) -> tuple[dict, bool]:
    """One look of all the rules. Answers who acts: for each action the first rule that asks for it, and its arguments. And True
    when the rule that steers only rests until its next turn. A run and `try` both use this, so both agree on who wins.

    t is the game's time. now is a clock that never stands still, for late and after(). waited: how long ago a rule acted.
    run: run one rule. begins and fails: a rule starts to act, or has a mistake.
    """
    used: dict[str, tuple[Rule, dict]] = {}
    rests = False
    for one in rules:
        resting = one.off or bool(one.every) and one.last is not None and waited(one) < one.every
        rests = rests or resting and one is steers and not one.off
        if resting and (one.off or not one.later):
            one.firing = False
            continue
        wants, reads = [], one.reads
        if not resting:
            try:
                asked, reads = run(one)
                wants = [(action.name, arguments(action, actions, one), action.wait) for action in asked]
            except ScriptError as error:
                fails(one, error)
                continue
        in_time = one.late or one.miss or one.later or any(wait for _, _, wait in wants)
        if in_time:
            if wants:  # its turn begins when it asks, and not when it acts
                one.last, one.last_at = t, time.perf_counter()
            wants, reads = _in_time(one, wants, reads, now)
        if resting and not wants:
            one.firing = False
            continue
        one.reads = reads
        mine = {name: args for name, args, _ in wants if name not in used}
        used |= {name: (one, args) for name, args in mine.items()}
        if not mine:
            one.firing, one.quiet = False, reads
            continue
        if not one.firing:
            one.firing, one.fired = True, one.fired + 1
            begins(one, deciding(reads, one.quiet))
        if not in_time:
            one.last, one.last_at = t, time.perf_counter()
    return used, rests


def _in_time(one: Rule, wants: list, reads: dict, now: float) -> tuple[list, dict]:
    """What a rule with late, miss or after() does now: what it asked for a moment ago, and not all it asks for."""
    if wants and one.miss and (one.every or not one.asking or now >= one.chance_at):
        one.missed, one.chance_at = random.random() < one.miss, now + MISS_AGAIN
    one.asking = bool(wants)
    # A move goes on until the rule asks for another one or for none, each that much later. Else he would let go in every look that
    # has nothing due. A rule with `every` rests in between, and turn() sees to that
    steers = one.late and not one.every
    moves = not (one.missed and one.miss) and any(name == "move" and not wait for name, _, wait in wants)
    if steers and one.moving and not moves:
        one.later.append((now + one.late, None, {}, 0, reads))  # from then on he lets go
    one.moving = moves
    does = []
    for name, args, wait in [] if one.missed and one.miss else wants:
        if not wait + one.late:
            does.append((name, args, 0))
        elif not wait or all(name != other for _, other, _, wait_, _ in one.later if wait_):  # one that waits already is enough
            one.later.append((now + wait + one.late, name, args, wait, reads))
    due = [each for each in one.later if each[0] <= now]
    one.later = [each for each in one.later if each[0] > now]
    for _, name, args, wait, _ in due:
        if steers and not wait and name in ("move", None):
            one.held = args if name else None
        else:
            does.append((name, args, 0))
    if steers and one.held is not None:
        does.append(("move", one.held, 0))
    return does, due[-1][4] if due else reads


# Actions


@dataclass
class Action:
    name: str
    given: tuple
    named: dict
    wait: float = 0  # seconds until it is done, for after()


class _Do:
    """The game's own actions, by name: do.move(x=1, z=0), do.jump(). `taketurn-host describe` lists them. A rule returns one,
    several with commas between them, or nothing. How rules work: `taketurn-host help rules`."""

    def __getattr__(self, name: str) -> Callable[..., Action]:
        if name.startswith("_"):
            raise AttributeError(name)
        return lambda *given, **named: Action(name, given, named)


do = _Do()


def after(seconds: float, action: Action) -> Action:
    """The same action, but this much later. Two keys, one after the other: return do.jump(), after(0.2, do.slide())"""
    if not isinstance(action, Action):
        raise TypeError(f"after takes seconds and an action, such as after(0.2, do.jump()). It got {action!r}")
    return Action(action.name, action.given, action.named, action.wait + seconds)


def arguments(action: Action, actions: dict, one: Rule) -> dict:
    """The action's arguments by name. A direction fills x and z. The rest go in the game's own order."""
    name = action.name
    if name not in actions:
        raise ScriptError(f'This game has no action "{name}". It has: {", ".join(actions) or "none"}.', rule=one.text)
    takes = actions[name].get("args", {})
    args = {}
    for value in action.given:
        if isinstance(value, Seen | tuple | list):
            args["x"], args["z"] = _place(value)
        elif free := [key for key in takes if key not in args and key not in action.named]:
            args[free[0]] = value
        else:
            raise ScriptError(f"{name} got too much. It takes: {', '.join(takes) or 'nothing'}.", rule=one.text)
    args |= action.named
    if extra := [key for key in args if key not in takes]:
        raise ScriptError(f'{name} has no "{extra[0]}". It takes: {", ".join(takes) or "nothing"}.', rule=one.text)
    return args


# State


class Seen:
    """One object in the state. Every plain value read from it is written down, for the host to show."""

    __slots__ = ("_data", "_path", "_reads")

    def __init__(self, data: dict, path: str, reads: dict):
        for name, value in (("_data", data), ("_path", path), ("_reads", reads)):
            object.__setattr__(self, name, value)

    # The game's names win: s.items is the game's, so this class has no plain name of its own.
    def __getattribute__(self, name: str):
        return object.__getattribute__(self, name) if name.startswith("_") else self[name]

    def __getitem__(self, name: str):
        if name not in self._data:
            raise AttributeError(
                f'{self._path or "The state"} has no "{name}". It has: {", ".join(self._data) or "nothing"}')
        value = self._data[name]
        path = f"{self._path}.{name}" if self._path else str(name)
        if isinstance(value, dict):
            return Seen(value, path, self._reads)
        if isinstance(value, list):  # a copy, so changing it changes no state
            self._reads.setdefault(path, len(value))
            return [Seen(one, f"{path}.{i}", self._reads) if isinstance(one, dict) else one
                    for i, one in enumerate(value)]
        self._reads.setdefault(path, value)
        return value

    def __setattr__(self, name: str, value) -> None:
        raise AttributeError("State cannot be changed. Return an action instead")

    def __setitem__(self, name: str, value) -> None:
        raise AttributeError("State cannot be changed. Return an action instead")

    def __contains__(self, name: str) -> bool:
        return name in self._data

    def __iter__(self):
        return iter(self._data)

    def __len__(self) -> int:
        return len(self._data)

    def __bool__(self) -> bool:
        return True

    def __eq__(self, other) -> bool:
        return self._data == (other._data if isinstance(other, Seen) else other)

    __hash__ = None

    def __repr__(self) -> str:
        return repr(self._data)


# What was before


class Past:
    """The states of the last second of an attempt. It starts empty in each one."""

    def __init__(self):
        self.t, self.state = 0.0, {}
        self.kept: deque = deque()  # (t, state), oldest first
        self.still: dict = {}  # for each thing a rule asked about: how long it has not moved
        self.places: dict = {}  # for each list of this look and an older one: its items with their places. A list can be long

    def see(self, t: float, state: dict) -> None:
        time_ = state.get("time")
        self.t, self.state = time_ if isinstance(time_, int | float) else t, state
        self.places.clear()
        if self.kept and self.t < self.kept[-1][0]:  # the game began again
            self.kept.clear()
        if not self.kept or self.t - self.kept[-1][0] >= SAMPLE:
            self.kept.append((self.t, state))
            while self.t - self.kept[0][0] > MEMORY + SAMPLE:
                self.kept.popleft()
        for (path, _), one in self.still.items():
            one.see(_then(path, state, state, self.places), self.t)

    def back(self, seconds: float) -> tuple[float, dict]:
        """The newest state that is this old, or the oldest one there is."""
        return next((one for one in reversed(self.kept) if self.t - one[0] >= seconds - 1e-6), self.kept[0])


class _Still:
    """How long a thing has been on one spot. A thing with no place: how long it has been the same."""

    def __init__(self, within: float | None):
        self.stay, self.was, self.since, self.long = Stay(within), None, 0.0, 0.0

    def see(self, thing, t: float) -> None:
        if place_of(thing):
            self.stay.see(thing, t, t)
            self.long = self.stay.now
            return
        if thing != self.was:
            self.was, self.since = thing, t
        self.long = t - self.since


def _then(path: str, now, old, places: dict):
    """What stood at this path in an older state. One of a list is found again by its id, or by where it was."""
    for name in path.split(".") if path else ():
        if isinstance(now, list) and isinstance(old, list) and name.isdecimal() and int(name) < len(now):
            now, old = now[int(name)], _found_again(now[int(name)], now, old, places)
        elif isinstance(now, dict) and isinstance(old, dict):
            now, old = now.get(name), old.get(name)
        else:
            return None
    return old


def _found_again(one, now: list, old: list, places: dict):
    """This one of a list, in an older list. The list may have changed: a shot is gone, and all behind it moved up."""
    if isinstance(one, dict) and "id" in one:
        return next((was for was in old if isinstance(was, dict) and was.get("id") == one["id"]), None)
    if not place_of(one):
        return old[now.index(one)] if len(old) == len(now) else None
    names = tuple(place_of(one))
    was = _closest(one, old, names, places)
    return was if was and _closest(was, now, names, places) is one else None  # else it is new, and that was another one


def _closest(one: dict, items: list, names: tuple, places: dict):
    if (id(items), names) not in places:
        there = [each for each in items if set(names) <= place_of(each).keys()]
        places[id(items), names] = there, [tuple(each[name] for name in names) for each in there]
    there, points = places[id(items), names]
    if not there:
        return None
    far = list(map(partial(math.dist, tuple(one[name] for name in names)), points))
    return there[far.index(min(far))]


def _part(thing, helper: str) -> dict:
    if not isinstance(thing, Seen):
        raise TypeError(f"{helper} needs a part of the state, such as s.player. It got {thing!r}")
    return thing._data


def _older(thing, seconds: float, helper: str) -> tuple[dict, float]:
    data, past = _part(thing, helper), getattr(_now, "past", None)
    if not 0 < seconds <= MEMORY:
        raise ValueError(f"{helper} looks back {MEMORY:g} second at most")
    if past and past.kept:
        t, state = past.back(seconds)
        if isinstance(was := _then(thing._path, past.state, state, past.places), dict):
            return was, past.t - t
    return data, 0


def before(thing, seconds: float = 0.1):
    """What a part of the state was a moment ago: if s.player.health < before(s.player).health. It takes s itself too. When it is
    new, or the run has just begun, it is what it is now."""
    return Seen(_older(thing, seconds, "before")[0], thing._path, {})


def speed(thing, seconds: float = 0.1):
    """How fast a thing goes, a second, from where it was: speed(shot).x. 0 for one that is new."""
    was, took = _older(thing, seconds, "speed")
    now, then = place_of(thing._data), place_of(was)
    return Seen({name: (at - then.get(name, at)) / took if took else 0.0 for name, at in now.items()}, thing._path, {})


def still_for(thing, within: float | None = None) -> float:
    """How many seconds a thing has stayed on one spot: if still_for(s.player) > 1. A spot is 5% of the ground it covered so far,
    or `within`, in the game's units. To jump up and down on it is to stay. A thing with no place: since when nothing in it
    changed."""
    _part(thing, "still_for")
    if any(name.isdecimal() for name in thing._path.split(".")):
        raise ValueError("still_for follows one thing, such as s.player, and not one of a list")
    past = getattr(_now, "past", None)
    if past is None:
        return 0.0
    if (thing._path, within) not in past.still:
        past.still[thing._path, within] = _Still(within)
        past.still[thing._path, within].see(thing._data, past.t)
    return past.still[thing._path, within].long


# Helpers. They read x and z straight from the data, so what they read is not written down.


class Place(NamedTuple):
    """A place, or a direction."""

    x: float
    z: float


def _place(a) -> Place:
    data = a._data if isinstance(a, Seen) else a
    if isinstance(data, dict):
        data = data.get("x"), data.get("z")
    elif not isinstance(data, tuple | list):
        data = getattr(data, "x", None), getattr(data, "z", None)
    if len(data) != 2 or any(not isinstance(one, int | float) for one in data):
        raise ValueError(f"This needs a place with x and z. It got {a!r}")
    return Place(*data)


def _unit(x: float, z: float) -> Place:
    long = math.hypot(x, z)
    return Place(x / long, z / long)


def spot(x: float, z: float) -> Place:
    """A fixed place, such as a door: DOOR = spot(4, 0)"""
    return Place(x, z)


def dist(a, b) -> float:
    """How far apart two things are: if dist(s.player, s.boss) < 3"""
    a, b = _place(a), _place(b)
    return math.hypot(a.x - b.x, a.z - b.z)


def nearest(a, items):
    """The closest item, or None when there is none: foe = nearest(s.player, s.foes)"""
    return min(items, key=lambda one: dist(a, one), default=None)


def count_near(a, items, r: float) -> int:
    """How many items are within r of a: if count_near(s.player, s.foes, 5) > 2"""
    return sum(dist(a, one) <= r for one in items)


def toward(a, b) -> Place:
    """A direction from a to b, 1 long: do.move(toward(s.player, s.pack)). 0, 0 when they are at the same spot."""
    if dist(a, b) < 0.01:
        return Place(0, 0)
    a, b = _place(a), _place(b)
    return _unit(b.x - a.x, b.z - a.z)


def away(a, b) -> Place:
    """The opposite. At the same spot: the last way he moved. A stomp marks where you stand, so this happens."""
    if dist(a, b) < 0.01:
        return getattr(_now, "moved", None) or Place(1, 0)
    return toward(b, a)


def around(a, b, keep: float, way: int = 1) -> Place:
    """Circle b at this distance. way -1 turns the other way. 0 keeps turning the way he already moves."""
    out = away(a, b)
    side = Place(-out.z, out.x)
    if way == 0:
        moved = getattr(_now, "moved", None) or side
        way = 1 if moved.x * side.x + moved.z * side.z >= 0 else -1
    pull = max(-1.0, min(1.0, (keep - dist(a, b)) / 3))  # 3 m off the circle, go straight back to it
    turn = (1 - abs(pull)) * (1 if way > 0 else -1)
    return _unit(out.x * pull + side.x * turn, out.z * pull + side.z * turn)


def safest(a, threats, r: float = 6, step: float = 2, ahead: float = 0, free: Callable | None = None) -> Place:
    """The direction, out of 16, that ends farthest from the nearest threat after one step. 0, 0 with none inside r.

    step: how far he gets, in the game's units. ahead=0.5: the threats fly, so count where each is on the way, for the half second
    that the step takes. free: for walls. It gets a place, and says False when he cannot be there:
    safest(s.player, s.shots, ahead=0.5, free=lambda p: abs(p.x) < 14)
    """
    a, parts = _place(a), (1, 2, 3, 4) if ahead or free else (4,)
    flying = []  # where each threat is, now and at each part of the way
    for one in threats:
        at, goes = _place(one), speed(one) if ahead and isinstance(one, Seen) else None
        by = (goes.x * ahead, goes.z * ahead) if goes else (0, 0)
        way = [Place(at.x + by[0] * part / 4, at.z + by[1] * part / 4) for part in (0, *parts)]
        if any(dist(a, there) <= r for there in way):
            flying.append(way[1:])
    if not flying:
        return Place(0, 0)
    ways = {}
    for i in range(16):
        way = Place(math.cos(i * math.pi / 8), math.sin(i * math.pi / 8))
        ways[way] = [Place(a.x + step * way.x * part / 4, a.z + step * way.z * part / 4) for part in parts]
    if free:  # with a wall on every side, any way is as good
        ways = {way: places for way, places in ways.items() if all(free(place) for place in places)} or ways
    return max(ways, key=lambda way: min(dist(mine, its) for one in flying for mine, its in zip(ways[way], one, strict=True)))


def log(*words) -> None:
    """Write a line in the host's window and in the attempt's timeline: log("near", s.player.x)"""
    if say := getattr(_now, "say", None):
        say(" ".join(str(one) for one in words))


def timed(function: Callable, *args) -> tuple[float, object]:
    """How many milliseconds it took, and its answer."""
    began = time.perf_counter()
    answer = function(*args)
    return (time.perf_counter() - began) * 1000, answer
