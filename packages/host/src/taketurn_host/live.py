"""What the host tells its own window.

The host talks to its window. The game never talks to the host unasked. The script's thread puts messages in here and
goes on at once. The web server's loop hands them to each page.
"""

import ast
import asyncio
import json
import threading
from collections import Counter

from taketurn_host.script import Script

KEEP = ("hello", "look", "tools", "commentary", "panel", "call", "said", "moment", "status", "script", "list", "loss", "attempt", "lit")  # a page that opens later gets the last of each
LOG_LINES = 12
FULL = 2000  # messages. A page this far behind is not reading
LETTERS = {"up": "w", "left": "a", "down": "s", "right": "d"}
SHORT = {"escape": "ESC", "control": "CTRL", "backspace": "BACK", "delete": "DEL", "mouse.left": "LMB",
         "mouse.right": "RMB"}  # what fits on a key


class Feed:
    def __init__(self):
        self.loop: asyncio.AbstractEventLoop | None = None
        self.pages: set[asyncio.Queue] = set()
        self.kept: dict[str, dict] = {}
        self.lines: list[dict] = []
        self.lock = threading.Lock()

    def put(self, type_: str, /, **what) -> None:
        message = {"type": type_, **what}
        with self.lock:
            if type_ in KEEP:
                self.kept[type_] = message
            elif type_ == "line" and what.get("kind") not in ("rule", "action"):
                self.lines = [*self.lines[-LOG_LINES:], message]
        if self.pages and self.loop:
            try:
                self.loop.call_soon_threadsafe(self._out, json.dumps(message, default=str))
            except RuntimeError:  # the host is closing
                pass

    def _out(self, text: str) -> None:
        for page in list(self.pages):
            if page.qsize() > FULL:
                self.pages.discard(page)
                page.put_nowait(None)  # it hangs up, and the page asks again
            else:
                page.put_nowait(text)

    def join(self) -> asyncio.Queue:
        """A new page, on the loop's own thread. It starts with what every page must know."""
        page: asyncio.Queue = asyncio.Queue()
        with self.lock:
            for message in [*(self.kept[kind] for kind in KEEP if kind in self.kept), *self.lines]:
                page.put_nowait(json.dumps({**message, "old": True}, default=str))
            self.pages.add(page)
        return page

    def forget(self) -> None:
        """Another game, so nothing that was said is true any more."""
        with self.lock:
            self.kept, self.lines = {}, []
        self.put("hello", game=None)


def cards(script: Script, was: list[dict] | None = None) -> list[dict]:
    """One card for each rule: its sentence, its code, and the one line that decides."""
    try:
        tree = ast.parse(script.source)
    except SyntaxError:
        return []
    found = {one.decorator_list[0].lineno: one for one in ast.walk(tree)
             if isinstance(one, ast.FunctionDef) and one.decorator_list}
    lines, old, made = script.source.splitlines(), {one["text"]: one for one in was or []}, []
    for one in script.rules:
        node = found.get(getattr(getattr(one.run, "__code__", None), "co_firstlineno", None))
        card = {"text": one.text, "line": _line(node, script.source) if node else "",
                "code": "\n".join(lines[node.body[0].lineno - 1:node.end_lineno]) if node else ""}
        if was is not None:
            before = old.get(one.text)
            if not before or before["code"] != card["code"]:
                card |= {"new": True, "old": before["line"] if before and before["line"] != card["line"] else None}
        made.append(card)
    return made


def _line(node: ast.FunctionDef, source: str) -> str:
    """The first `if`, or what it always returns."""
    for one in ast.walk(node):
        if isinstance(one, ast.If):
            return f"if {' '.join((ast.get_source_segment(source, one.test) or '').split())}:"
    for one in ast.walk(node):
        if isinstance(one, ast.Return) and one.value:
            return " ".join((ast.get_source_segment(source, one.value) or "").split())
    return ""


def plain(value):
    """A value small enough to show."""
    return round(value, 2) if isinstance(value, float) else value


def marked(about: dict, state: dict) -> dict:
    """The values that the game marks with show: true. First the ones that can be low: those are the ones to watch."""
    show = {path: one for path, one in about.get("about", {}).items() if isinstance(one, dict) and one.get("show")}
    return {path: value_at(state, path) for path in sorted(show, key=lambda path: "low" not in show[path])}


def widen(span: dict, about: dict, state: dict) -> None:
    """Keep the lowest and the highest of each number that the game marks. A win can hide how close it was."""
    for path, value in marked(about, state).items():
        says = about["about"][path].get("says") or {}
        if isinstance(value, bool) or not isinstance(value, int | float) or str(value) in says:  # 99 may stand for "none"
            continue
        one = span.setdefault(path, {"lowest": value, "highest": value})
        one["lowest"], one["highest"] = min(one["lowest"], value), max(one["highest"], value)
        if "low" in about["about"][path]:
            one["watch"] = True  # the number to be careful with, such as health


HEALTH = ("health", "hp", "lives", "hearts")
HIS = {f"{whose}{name}" for whose in ("", "player.") for name in HEALTH}  # never the boss's
TOGETHER = 0.5  # seconds. Poison takes a little every step, and that is one loss
MOST_LOSSES = 200
STEADY = 10  # drops in a row, and in a second. No fight hits that often


def note_losses(losses: list, about: dict, was: dict, state: dict, t: float, rule: str | None) -> bool:
    """Write down each time health or a life was lost: when, how much, where he was just before, and the rule that had just begun.
    `lost` adds up every drop, so it is more than from minus to when something healed him in between. True when there was one."""
    notes, hurt = about.get("about", {}), False
    for path in sorted(HIS | {path for path, note in notes.items() if isinstance(note, dict) and "low" in note}):
        old, new = value_at(was, path), value_at(state, path)
        if any(isinstance(one, bool) or not isinstance(one, int | float) for one in (old, new)) or new >= old:
            continue
        note = notes.get(path) if isinstance(notes.get(path), dict) else {}
        if note.get("losses") is False:  # it drops for another reason, such as a swap to another hero
            continue
        says = note.get("says") or {}
        if str(old) in says or str(new) in says:
            continue
        last = next((one for one in reversed(losses) if one["value"] == path), None)
        if last and t - last["until"] <= TOGETHER:
            last["to"], last["until"] = new, round(t, 2)
            last["lost"], last["hits"] = round(last["lost"] + old - new, 2), last["hits"] + 1
            hurt = hurt or not runs_down(last)
            continue
        hurt = True
        if len(losses) < MOST_LOSSES:
            # Just before: with the life, many games also put him back at the start
            spot = {name: round(one, 2) for name in "xyz" if isinstance(one := value_at(was, f"player.{name}"), int | float)}
            losses.append({"t": round(t, 2), "until": round(t, 2), "value": path, "from": old, "to": new,
                           "lost": round(old - new, 2), "hits": 1, "rule": rule,
                           **({"player": spot} if spot else {})})
    return hurt


def runs_down(loss: dict) -> bool:
    """True for a number that falls by design, a little on every read, such as a clock or a door that shuts. The game may mark it
    `low` and it is still no loss. Health that falls like that is poison, and that is one."""
    hits = loss.get("hits", 1)
    return loss["value"].split(".")[-1] not in HEALTH and hits >= STEADY * max(1, loss.get("until", loss["t"]) - loss["t"])


def most_read(looked: Counter, count: int = 4) -> list[str]:
    """The values the rules read most. Not the parts of a list: which ring is first changes all the time."""
    names = [name for name, _ in looked.most_common() if not any(part.isdecimal() for part in name.split("."))]
    return names[:count]


def value_at(state: dict, path: str):
    for name in path.split("."):
        if isinstance(state, list) and name.isdecimal():
            state = state[int(name)] if int(name) < len(state) else None
        else:
            state = state.get(name) if isinstance(state, dict) else None
    return len(state) if isinstance(state, list) else plain(state)


def shown(project: dict) -> dict:
    """What the input display lights: the game's `keys`, and each action that only `display` gives a control."""
    keys = project.get("keys", {})
    return {name: {"button": one["control"], "hold": one.get("hold", False)}
            for name, one in project.get("display", {}).items() if isinstance(one, dict) and name not in keys} | keys


def _keys(how: dict) -> list[str]:
    """The keys that `keys` in taketurn.json gives one action."""
    return [*(key for pair in how.get("axes", {}).values() for key in pair), *filter(None, [how.get("button")])]


def caps(project: dict) -> dict:
    """The keys to draw. A game with `keys` in taketurn.json shows those, what its `display` gives a control, and nothing else.
    Without them: W, A, S, D, SPACE and the mouse, and no W, A, S and D when no hero moves."""
    display = project.get("display", {})
    if project.get("keys"):
        its = dict.fromkeys(own_key(name, key, display) for name, one in shown(project).items() for key in _keys(one) or [""])
        return {"keys": [[one, SHORT.get(one, one.upper())] for one in its if one]}
    move, usual = "move" in project.get("keys", {}), {"mouse.left", "mouse.right"}
    lit = dict.fromkeys(control_of(name, one.get("button", ""), display)
                        for name, one in shown(project).items() if name != "move")
    extra = [one for one in lit if one and one not in usual | ({*"wasd", "space"} if move else set())]
    return {"move": move or not lit, "extra": [[one, SHORT.get(one, one.upper())] for one in extra]}


def own_key(action: str, key: str, display: dict) -> str | None:
    """The cap that lights for this key of the game. None when the project says it lights nothing."""
    return (display[action] or {}).get("control") if action in display else key


def key_of(action: str | None, control: str | None, project: dict) -> str | None:
    """The game's own key for a control in the log, where the arrow keys have the names of W, A, S and D."""
    its = [] if action in project.get("display", {}) else _keys(project.get("keys", {}).get(action, {}))
    return control if control in its else next((key for key in its if LETTERS.get(key) == control), control)


def control_of(action: str, key: str, display: dict) -> str | None:
    """What the log calls the cap that lights for this key. None when the project says it lights nothing."""
    if action in display:
        return (display[action] or {}).get("control")
    return LETTERS.get(key, key)
