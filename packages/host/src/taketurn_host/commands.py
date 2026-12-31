"""What each command does with a connected game: https://taketurn.favur.dev/docs/commands.md."""

import difflib
import json
import logging
import re
import time
from collections.abc import Callable

from taketurn_host import saved
from taketurn_host.attempts import Shelf
from taketurn_host.engine import Engine
from taketurn_host.helptext import MORE, SEEDS
from taketurn_host.link import GONE, LATE, Link
from taketurn_host.project import HostError

log = logging.getLogger("taketurn_host")
# Parts of the state every game may have, and that say nothing about what is in it.
NOT_SEEN = {"input", "crash", "view"}
REFUSED = (None, "TT-138")  # the code of an error in which the game itself said no
CLOSING = 1.5  # seconds. A program that crashed holds its end back until we have read why, a second at most
FASTER = 5  # times as fast as he slid by himself: then an action moved him
TRYING = 15  # seconds, at most, that check spends on the actions after the first
# Words of an action that may do what a reset does not take back. In doubt, check leaves an action out and says so
FINAL = {"quit", "exit", "delete", "erase", "wipe", "overwrite", "uninstall", "purchase", "irreversible", "permanent", "permanently",
         "forever", "undone"}
RISKY = {"save", "load", "remove", "clear", "close", "leave", "logout", "reset", "restart", "abandon", "resign", "surrender", "forfeit",
         "concede", "buy", "pay", "sell", "submit", "send", "share", "publish", "post", "upload", "end"}


def sees(state: dict) -> list[str]:
    """The things in the game, as "I can see:" lists them."""
    return [name for name, value in state.items() if isinstance(value, dict | list) and name not in NOT_SEEN]


def state(link: Link, args: dict):
    found, where = _ended_with(link, n) if (n := args.get("n")) else link.call("get_state"), "The state"
    path = args.get("path") or ""
    for name in path.split(".") if path else []:
        inside = {str(i): v for i, v in enumerate(found)} if isinstance(found, list) else found
        if not isinstance(inside, dict):
            raise HostError(f"{where} is {json.dumps(found)}. It has nothing inside.", "taketurn-host state")
        if name not in inside:
            raise HostError(f'{where} has no "{name}". It has: {", ".join(inside) or "nothing"}.',
                            "taketurn-host state")
        found, where = inside[name], name
    return found


def _ended_with(link: Link, n: int) -> dict:
    shelf = Shelf(link.project.folder)
    if state := shelf.last_state(n):
        return state
    raise HostError(f"Attempt {n} has no saved state." if shelf.read(n) else f"There is no attempt {n}.", "taketurn-host attempts")


def describe(link: Link, args: dict) -> dict:
    """The game's own notes, and the names of the values it left without one."""
    if not link.game and (kept := Shelf(link.project.folder).about()):
        return {**kept, "saved": True, "rules": MORE}
    told = link.call("describe")
    Shelf(link.project.folder).keep_about(told)
    noted = told.get("about") or {}
    bare = [name for name in _values(link.call("get_state")) if not _noted(name, noted)]
    seed = "seed" in told.get("tools", {}).get("reset", {}).get("args", {})
    return {**told, **({"noNote": bare} if bare else {}), **({"seeds": SEEDS} if seed else {}), "rules": MORE}


def _values(state: dict, before: str = "") -> list[str]:
    """Every value's name, such as player.x. A list counts as one."""
    names = []
    for name, value in state.items():
        inside = isinstance(value, dict) and value
        names += _values(value, f"{before}{name}.") if inside else [before + name]
    return names


def _noted(name: str, noted: dict) -> bool:
    """A note on a part covers what is in it. A note on one item, such as rings.0.x, covers the list's name."""
    return any(name == one or name.startswith(f"{one}.") or one.startswith(f"{name}.") for one in noted)


def do(link: Link, args: dict) -> dict:
    """One action. What was asked and what the game said are kept, for `history`."""
    asked, shelf = {"action": args["action"], "args": args.get("args", {})}, Shelf(link.project.folder)
    try:
        said = _do(link, **asked)
    except HostError as error:
        shelf.did({**asked, "error": error.answer["error"]})
        raise
    shelf.did({**asked, "answer": said})
    return said


def _do(link: Link, action: str, args: dict) -> dict:
    actions, name = link.call("describe")["actions"], action
    if name not in actions and name in {*COMMANDS, *PLAY, "open"}:
        raise HostError(f'This game has no action "{name}". That is a command of its own.', f"taketurn-host {name}")
    if name not in actions and name == "reload":
        raise HostError('This game has no action "reload". To load its page again, open it again.', "taketurn-host open")
    # The page only says "Tool not found", so the host checks the name and says which ones there are.
    if name not in actions:
        if not actions:
            raise HostError(f'This game has no action "{name}". It has none.', "taketurn-host describe")
        close = difflib.get_close_matches(name, actions, n=1, cutoff=0)[0]
        raise HostError(f'This game has no action "{name}". It has: {", ".join(actions)}.',
                        example(close, actions[close]))
    takes = actions[name].get("args", {})
    given = {key: _as_text(one, takes.get(key, {})) for key, one in args.items()}
    # The page ignores an argument it does not know, which would hide a typing mistake.
    if extra := [key for key in given if key not in takes]:
        raise HostError(f'{name} has no "{extra[0]}". It takes: {", ".join(takes) or "nothing"}.',
                        example(name, actions[name]))
    try:
        return link.call(name, given)
    except HostError as error:
        if error.answer["code"] == "TT-138":  # a wrong argument: show the right way
            error.answer["try"] = example(name, actions[name])
        raise


def _as_text(one, schema: dict):
    """key=1 is the text "1" for an action that takes a text: a command line cannot tell them apart."""
    text = json.dumps(one)
    return text if not isinstance(one, str | list | dict) and (schema.get("type") == "string" or text in schema.get("enum", [])) else one


def example(name: str, action: dict) -> str:
    """A command that runs this action, from the game's own example."""
    given = action.get("example") or {}
    words = [f"{key}={value if isinstance(value, str) else json.dumps(value)}" for key, value in given.items()]
    return " ".join(["taketurn-host do", name, *words])


def check(link: Link, args: dict, again: Callable | None = None, printed: Callable[[], list[str]] = list) -> dict:
    """Prove the connection: act, and see the state answer. Then each other action once, to find the ones that seem to do nothing.
    It starts the game again before and after, so what the player lost on the way is back. An action that ends the game is something
    it found, not a failure. again: opens such a game once more, when the host started it. printed: the last lines it wrote."""
    began = time.monotonic()
    tries = link.wait_for_game().page.tries
    link.reset()
    tries = max(tries, link.wait_for_game().page.tries)  # a reset may load the page again. Hide no second try.
    actions = link.call("describe")["actions"]
    name, given = _one_move(actions)

    idle = _spread(_watch(link, link.waits.idle))
    state = link.call("get_state")
    before, wrong = _numbers(state), clashes(state, link.wait_for_game().tools)
    first, refusal = {"action": name, "args": given, "saw": None}, None
    try:
        link.call(name, given)
        # Watch for half as long, so what moves by itself moves half as far and cannot pass for our doing.
        after = _watch(link, link.waits.idle / 2)
        moved = _spread([before, *after])
        if name == "move" and set(given) == {"x", "z"}:
            _let_go(link, name, given)
        changed = [key for key in moved if key in before and key in after[-1] and moved[key] > idle.get(key, 0)]
        if changed:
            key = min(changed, key=lambda one: idle.get(one, 0) > 0)  # first in the state's order that stood still before
            first |= {"saw": key, "from": before[key], "to": after[-1][key]}
    except HostError as error:
        if link.game and error.answer["code"] in REFUSED:
            refusal, first["refused"] = error, error.answer["error"]
        else:
            first["ended"] = _lost(link, error)
    if not first["saw"] and "ended" not in first and link.minimized():
        link.reset()
        raise HostError("Your game is minimized, so it stopped.", "bring it back, then run: taketurn-host check")

    early = refusal is not None and _over(link)  # the run ended while we looked, before we did anything
    trying = Trying(link, first, again, printed, early)
    left = trying.each(actions)
    tried = trying.tried
    if not trying.closed:
        trying.leave()
    if not (proof := next((one for one in tried if one["saw"]), None)):
        if refusal:
            raise refusal
        if "ended" in first:
            raise HostError(first["ended"]["words"], "fix that first, then taketurn-host check")
        how = example(name, {"example": given})
        raise HostError(f"I called {name}, and nothing in the state changed.", f"{how}, and look at the game")
    return {"action": proof["action"], "args": proof["args"], "changed": proof["saw"], "from": proof["from"], "to": proof["to"],
            "connectTries": tries, "clashes": wrong, "tried": tried, "left": left, "closed": trying.closed,
            "seconds": round(time.monotonic() - began, 1)}


class Trying:
    """Each action that `check` has not called yet, once, and a direction eight ways."""

    def __init__(self, link: Link, first: dict, again: Callable | None, printed: Callable[[], list[str]], early: bool = False):
        self.link, self.tried, self.again, self.printed, self.early = link, [first], again, printed, early
        self.key = first["saw"] or "player"
        self.closed = False  # the game is gone, and we did not start it again

    def each(self, actions: dict) -> list[dict]:
        """Answers what was left out, and why."""
        todo, left = self._plan(actions)
        until, why, fresh, late = time.monotonic() + TRYING, None, False, None
        while True:
            state, ended = self._look()
            if ended:  # by the action before this look
                last = self.tried[-1]
                twice = "ended" in last and last["ended"].get("back")
                last.setdefault("ended", ended)
                if twice or not self._back(last):
                    why = "the game was closed by then" if self.closed else "the game ended once more"
            elif time.monotonic() > until:
                why = f"{TRYING} s were over"
            elif state.get("over") and fresh:
                why = "the game was over right after a reset"
            if why or not todo:
                break
            if ended:
                continue
            if state.get("over"):  # the fight was short, so the next action gets a new one
                self.link.reset()
                fresh = True
                continue
            name, way, one_of_many = one = todo.pop(0)
            fresh = False
            try:
                if one_of_many:
                    _stand(self.link, name, way, self.key)
                seen = _see(self.link, name, way, self.key)
                if "refused" in seen and late is not one and _over(self.link):
                    todo.insert(0, late := one)  # the run ended just before it. It gets a new one, once
                    continue
                if self.early and (name, way) == (self.tried[0]["action"], self.tried[0]["args"]):
                    self.tried.pop(0)
                self.tried.append({"action": name, "args": way, **seen})
                if one_of_many and (not todo or todo[0][0] != name):
                    _let_go(self.link, name, way)
            except HostError as error:
                self.tried[-1].setdefault("ended", _lost(self.link, error))
        return left + [{"action": name, "why": why} for name in dict.fromkeys(one[0] for one in todo)]

    def leave(self) -> None:
        """A new start for the player. On a slow computer the last action may end the game only now, after our last look."""
        try:
            self.link.reset()
        except HostError:
            last = self.tried[-1]
            if "ended" in last:
                self.closed = True  # it ends by itself, soon after it starts
                return
            _, ended = self._look()
            if not ended:
                raise
            last["ended"] = ended
            self._back(last)

    def _plan(self, actions: dict) -> tuple[list[tuple], list[dict]]:
        todo, left, first = [], [], self.tried[0]
        for name, action in actions.items():
            if ways := directions(action):
                todo += [(name, way, True) for way in ways if self.early or (name, way) != (first["action"], first["args"])]
            elif name == first["action"]:
                if self.early:
                    todo.insert(0, (name, first["args"], False))
            elif why := risky(name, action):
                left.append({"action": name, "why": why})
            elif (one := arguments(action)) is None:
                left.append({"action": name, "why": "it needs an argument, and gives no example"})
            else:
                todo.append((name, one, False))
        return todo, left

    def _look(self) -> tuple[dict, dict | None]:
        """The state, and how the game ended if it did."""
        if (known := self.tried[-1].get("ended")) and not known.get("back"):
            return {}, known
        try:
            state = self.link.call("get_state")
        except HostError as error:
            return {}, _lost(self.link, error)
        return state, _crash(state)

    def _back(self, last: dict) -> bool:
        """Get the game back after an action that ended it, and say what happened. False when nobody can."""
        ended, link = last["ended"], self.link
        if ended["how"] == "crashed" and self._reset():
            how = "It plays again after a reset."
        elif ended["how"] == "closed" and not link.program and self._returned():
            ended["how"], how = "loaded again", ""
        else:
            ended["printed"] = self.printed()
            how = self._open()
        what = {"crashed": f"the game crashed: {ended.get('message')}", "closed": "the game closed", "stuck": "the game stopped answering",
                "loaded again": "the game loaded again by itself"}[ended["how"]]
        where = f" ({ended['where']})" if ended.get("where") else ""
        lines = "\n".join(["", *(f"  {line}" for line in ended["printed"]), ""]) if ended.get("printed") else " "
        ended["words"] = f"After {last['action']}, {what.rstrip('.')}{where}." + (f" It printed:{lines}" if lines != " " else lines) + how
        ended["words"], ended["back"] = ended["words"].strip(), not self.closed
        return ended["back"]

    def _reset(self) -> bool:
        """After a crash. A page loads again, for its loop may have stopped. A program may close now that we have read its crash."""
        link = self.link
        try:
            if link.game and "reload" in link.game.tools:
                link.crashed = link.game.page
                link.fresh()
            else:
                until = time.monotonic() + CLOSING
                while time.monotonic() < until:
                    link.call("get_state")
                    time.sleep(0.05)
            link.reset()
            return not _crash(link.call("get_state"))
        except HostError as error:
            log.info("no reset after a crash: %s", error)
            return False

    def _returned(self) -> bool:
        """A page that an action loads again asks for us by itself."""
        try:
            self.link.wait_for_game()
            self.link.reset()
            return True
        except HostError:
            return False

    def _open(self) -> str:
        if not self.again:
            self.closed = True
            return "It is closed now, and I did not start it. Start it again the way you did, then go on."
        try:
            self.again()
            return "I started it again."
        except HostError as error:
            self.closed = True
            return f"It did not start again: {error.answer['error']}"


def _lost(link: Link, error: HostError) -> dict:
    """How the game ended, from the error of a call. Any other error is raised again."""
    code = error.answer["code"]
    if code == LATE:
        return {"how": "stuck"}
    if code != GONE and link.game:
        raise error
    if link.game:
        link.lost(link.game)
    return {"how": "closed"}


def _crash(state: dict) -> dict | None:
    crash = state.get("crash")
    return {"how": "crashed", "message": crash.get("message"), "where": crash.get("where")} if isinstance(crash, dict) else None


def _over(link: Link) -> bool:
    try:
        return bool(link.call("get_state").get("over"))
    except HostError:  # the game is gone, and the next look says how
        return False


def _let_go(link: Link, name: str, way: dict) -> None:
    """Stop going that way. A run can end at any moment, and then the game refuses this too. The player stands still by then."""
    try:
        link.call(name, dict.fromkeys(way, 0))
    except HostError as error:
        if not link.game or error.answer["code"] not in REFUSED:
            raise


def _stand(link: Link, name: str, way: dict, key: str) -> None:
    """Let go of a direction, and wait until the player has stopped, so that the next way is seen by itself."""
    _let_go(link, name, way)
    until, was = time.monotonic() + 0.3, None
    while time.monotonic() < until and (now := _leaves(link.call("get_state")).get(key)) != was:
        was = now
        time.sleep(1 / 30)


def _see(link: Link, name: str, given: dict, like: str) -> dict:
    """Do one action, and say which value answered. A value that changes by itself does not count. like: one that is the player's."""
    still, before, reads, own = {}, {}, [], like.split(".")[0]
    for _ in range(3):  # what changes by itself, just before
        now = _leaves(link.call("get_state"))
        reads.append((time.monotonic(), now))
        still = {path: one for path, one in now.items() if not before or path in still and still[path] == one}
        before = now
        time.sleep(1 / 60)
    (start, was), (end, _) = reads[0], reads[-1]
    # On ice, a player still slides a little from the way before. So his own numbers count too, when they now go much faster
    slides = {path: abs(one - was[path]) / (end - start) for path, one in before.items()
              if path not in still and path.split(".")[0] == own and _is_number(one) and _is_number(was.get(path))}
    try:
        link.call(name, given)
        until, steady = time.monotonic() + link.waits.idle / 2, before.keys() == still.keys()
        while time.monotonic() < until:
            time.sleep(1 / 60)
            state = link.call("get_state")
            if ended := _crash(state):
                return {"saw": None, "ended": ended}
            now = _leaves(state)
            other = [path for path, one in still.items() if now.get(path, one) != one] + [path for path in now if steady and path not in before]
            other += [path for path, pace in slides.items() if _is_number(now.get(path))
                      and abs(now[path] - before[path]) > FASTER * pace * (time.monotonic() - end)]
            if other:
                saw = min(other, key=lambda path: path.split(".")[0] != own)
                return {"saw": saw, "from": before.get(saw), "to": now.get(saw)}
    except HostError as error:
        if link.game and error.answer["code"] in REFUSED:
            return {"saw": None, "refused": error.answer["error"]}
        return {"saw": None, "ended": _lost(link, error)}
    return {"saw": None}


def directions(action: dict) -> list[dict]:
    """Eight ways, for an action that takes x and z, or x and y, as numbers around 0. A place on a map has other limits."""
    takes = action.get("args", {})
    if set(takes) not in ({"x", "z"}, {"x", "y"}) or any(
            one.get("type") != "number" or one.get("minimum", -1) != -1 or one.get("maximum", 1) != 1 for one in takes.values()):
        return []
    shown = action.get("example") or {}
    if any(not isinstance(one, int | float) or abs(one) > 1 for one in shown.values()):
        return []
    first, second = takes
    return [{first: a, second: b} for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1))]


def risky(name: str, action: dict) -> str | None:
    """Why `check` does not call this action by itself: a reset may not bring back what it does."""
    said = re.findall(r"[a-z]+", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name).lower())
    about = re.findall(r"[a-z]+", str(action.get("about", "")).lower())
    if found := next((word for word in said if word in RISKY | FINAL), None) or next((word for word in about if word in FINAL), None):
        return f'it says "{found}", and that may be final'
    return None


def arguments(action: dict) -> dict | None:
    """What to call an action with. None when only the game's maker can know."""
    if action.get("example"):
        return action["example"]
    return {} if all("default" in schema for schema in action.get("args", {}).values()) else None


def clashes(state: dict, tools: set) -> list[str]:
    """Names in the state that the host reads in its own way, and that this game seems to use for something else."""
    wrong = {
        "held": state.get("held") is not None and not {"hold", "pause"} & tools,
        "control": state.get("control", "script") not in ("script", "person", "tape"),
        "crash": not isinstance(state.get("crash"), dict | None),
    }
    return [name for name, clash in wrong.items() if clash]


def _one_move(actions: dict) -> tuple[str, dict]:
    if "move" in actions:
        return "move", actions["move"].get("example") or {"x": 1, "z": 0}
    safe = {name: action for name, action in actions.items() if not risky(name, action)}
    for name, action in safe.items():
        if all("default" in schema for schema in action.get("args", {}).values()):
            return name, {}
    for name, action in safe.items():
        if action.get("example"):
            return name, action["example"]
    raise HostError("This game has no action I can try by myself.", "add an example to one of its actions")


def _watch(link: Link, seconds: float) -> list[dict]:
    """The numbers in the state, read about 30 times a second."""
    until, seen = time.monotonic() + seconds, []
    while not seen or time.monotonic() < until:
        seen.append(_numbers(link.call("get_state")))
        time.sleep(1 / 30)
    return seen


def _is_number(value) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _numbers(value, path: str = "") -> dict[str, float]:
    """Every number in the state, by its path, such as player.x."""
    if _is_number(value):
        return {path: value}
    inside = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()
    return {key: number for name, one in inside
            for key, number in _numbers(one, f"{path}.{name}" if path else str(name)).items()}


def _leaves(value, path: str = "") -> dict:
    """Every value in the state, by its path."""
    inside = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else None
    if inside is None:
        return {path: value}
    return {key: leaf for name, one in inside for key, leaf in _leaves(one, f"{path}.{name}" if path else str(name)).items()}


def _spread(seen: list[dict]) -> dict[str, float]:
    """How far each number went, from its lowest to its highest."""
    return {key: max(all_) - min(all_) for key in seen[0] if (all_ := [one[key] for one in seen if key in one])}


def package(link: Link, args: dict) -> dict:
    """What the open game brought for the host."""
    link.call("describe")  # a game that was closed just now is still in our list
    return link.wait_for_game().packed


def allow(link: Link, args: dict) -> dict:
    link.project.allow(args["origin"])
    return {}


COMMANDS = {"check": check, "state": state, "describe": describe, "do": do, "package": package, "allow": allow}

# What plays a script: engine.py
PLAY = {
    "run": Engine.run, "replay": Engine.replay, "measure": Engine.measure, "reset": Engine.reset,
    "hold": Engine.hold, "attempts": Engine.attempts,
    "pause": lambda engine, args: engine.pause(True), "resume": lambda engine, args: engine.pause(False),
    "stop": lambda engine, args: engine.stop(), "acts": lambda engine, args: engine.set_acts(args["acts"]),
    "test": saved.test, "write": Engine.write,
}
