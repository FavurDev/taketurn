"""`try`: what would these rules do? It gives them the states of a saved attempt, and plays nothing. No game has to be open."""

import ast
import builtins
import contextlib
import dis
import sys
import threading
import time
from pathlib import Path
from types import CodeType

from taketurn_host.attempts import Shelf
from taketurn_host.project import HostError
from taketurn_host.script import Past, Place, Rule, Script, ScriptError, ScriptStopped, check, run_rule, seeing, stop_thread, turn
from taketurn_host.timeline import TOGETHER, because

LOOKS = 120  # times a second that a run looks at the game
OFF_AFTER = 0.5  # seconds of mistakes in a row. Then a run turns the rule off
OLD = ("I know the game's actions from the last time it was opened. If you added one since, or changed what it takes, open the game again and "
       "try once more: taketurn-host open")
CANNOT = ("These states are from attempt {n}. The game in them does not react to what your rules ask for here. They are about 0.1 s "
          "apart, and in a run the rules look 120 times a second.")


def tryout(folder: Path, name: str, text: str | None = None, n: int | None = None, start: float | None = None, stop: float | None = None,
           limit: float = 1) -> dict:
    """Without an attempt: load the script, and check its sentences and names. limit: the seconds one rule may take."""
    shelf = Shelf(folder)
    if text is None:
        file = folder / name
        if not file.is_file():
            raise HostError(f"There is no {name} yet.", "write one, then taketurn-host try")
        text = file.read_text(encoding="utf-8-sig", errors="replace")
    if n is None and (start is not None or stop is not None):
        raise HostError("From when to when in which attempt?", "taketurn-host try --attempt 12 --from 51 --to 53")
    actions = (shelf.about() or {}).get("actions")
    with contextlib.redirect_stdout(sys.stderr):  # the script may print, and our answer goes to stdout
        try:
            script = check(text, name, None, {}, None, limit, folder / name)
        except ScriptError as error:
            return {"script": name, "attempt": n, "rules": [], "mistakes": [_told(error, None)]}
        found = {"script": name, "attempt": n, "rules": [one.text for one in script.rules], "knowsActions": actions is not None}
        if n is None:
            mistakes = wrong_names(script, actions)
            return found | {"mistakes": mistakes} | _old(mistakes)
        states = _states(shelf, n)
        if actions is None:
            raise HostError("I do not know the actions of this game yet.", "taketurn-host open, once")
        first, last = states[0][0], states[-1][0]
        start, stop = first if start is None else start, last if stop is None else stop
        if not any(start <= t <= stop for t, _ in states):
            raise HostError(f"Attempt {n} has states from {first:g} to {last:g} s.", f"taketurn-host try --attempt {n} --from {first:g}")
        looked = _Look(script, actions, start, stop)
        _inside(looked, states, limit)
    acted = {row["text"] for row in looked.rows if row["what"] == "rule"}
    return found | {
        "from": round(start, 2), "to": round(stop, 2), "states": sum(start <= t <= stop for t, _ in states), "rows": looked.rows,
        "mistakes": looked.mistakes, "never": [one.text for one in script.rules if one.text not in acted],
        "note": CANNOT.format(n=n) + " It leaves miss out: here no rule misses." * any(looked.misses)} | _old(looked.mistakes)


def _old(mistakes: list[dict]) -> dict:
    """A mistake with an action is one against the list of the last open, and the game may have more by now."""
    return {"actionsFrom": OLD} if any(one["type"] == "wrong action" for one in mistakes) else {}


def _states(shelf: Shelf, n: int) -> list[tuple[float, dict]]:
    states = shelf.all_states(n)
    if states:
        return states
    if not (shelf.attempts / f"{n}.log.jsonl").is_file():
        raise HostError(f"There is no attempt {n}.", "taketurn-host attempts")
    raise HostError(f"Attempt {n} has no saved states. The host keeps them only since this version, for each new run.",
                    "taketurn-host run, then try with that attempt")


class _Look:
    """The rules, one state after the other, as the loop in engine.py does it."""

    def __init__(self, script: Script, actions: dict, start: float, stop: float):
        self.script, self.actions, self.start, self.stop = script, actions, start, stop
        self.rows, self.mistakes = [], []
        self.newest: dict = {}  # the newest row of each rule and each log line
        self.past, self.way, self.steers = Past(), None, None
        self.t = 0.0
        self.why: dict[int, str] = {}
        self.failing: dict[int, float] = {}  # since when a rule has one mistake after the other
        self.inside: tuple[Rule, float] | None = None  # the rule that runs now, and since when
        self.misses = [one.miss for one in script.rules]
        for one in script.rules:
            one.miss = 0

    def see(self, t: float, state: dict) -> None:
        self.t = t
        if state.get("over") or state.get("crash") or state.get("held"):  # no rule runs then
            for one in self.script.rules:
                one.firing = False
            return
        self.past.see(t, state)
        failed = []
        used, rests = turn(
            self.script.rules, self.actions, t, t, lambda one: t - one.last + 1e-6, lambda one: self._run(one, state), self.steers,
            lambda one, value: self.why.update({id(one): because(value)}), lambda one, error: failed.append((one, error)))
        for one, error in failed:
            self._fail(one, error)
        for key in self.failing.keys() - {id(one) for one, _ in failed}:
            del self.failing[key]
        if "move" in used:
            self.steers, args = used["move"]
            if args.get("x") or args.get("z"):
                self.way = Place(args.get("x", 0), args.get("z", 0))
        elif not rests:
            self.steers = None
        if self.start <= t <= self.stop:
            for one in self.script.rules:
                if mine := {name: args for name, (whose, args) in used.items() if whose is one}:
                    self._acts(one, mine)

    def _run(self, one: Rule, state: dict) -> tuple:
        self.inside = one, time.monotonic()
        try:
            with seeing(self.way, lambda text: self._row("log", text, one.text), self.past):
                return run_rule(one, state, self.script.name)
        finally:
            self.inside = None

    def _row(self, what: str, text: str, rule: str = "") -> dict | None:
        """The row of this rule, or of this log line. One that came again at once goes on, as in a timeline."""
        if not self.start <= self.t <= self.stop:
            return None
        row = self.newest.get((what, text))
        if row and self.t - row["until"] <= TOGETHER:
            row["until"] = round(self.t, 3)
            return row
        row = self.newest[what, text] = {"t": round(self.t, 3), "until": round(self.t, 3), "what": what, "text": text,
                                         **({"rule": rule} if rule else {})}
        self.rows.append(row)
        return row

    def _acts(self, one: Rule, mine: dict) -> None:
        row = self._row("rule", one.text)
        if self.why.get(id(one)):
            row.setdefault("because", self.why[id(one)])
        for name, args in mine.items():
            args = {key: round(value, 3) if isinstance(value, float) else value for key, value in args.items()}
            asks = row.setdefault("asks", {}).setdefault(name, [])
            if args not in asks:
                asks.append(args)

    def _fail(self, one: Rule, error: ScriptError) -> None:
        one.firing = False
        new = _told(error, one)
        row = next((row for row in self.mistakes if all(row[key] == new[key] for key in ("rule", "line", "error"))), None)
        if row:
            row["until"], row["times"] = round(self.t, 3), row["times"] + 1
        else:
            self.mistakes.append(row := {**new, "t": round(self.t, 3), "until": round(self.t, 3), "times": 1})
        if self.t - self.failing.setdefault(id(one), self.t) >= OFF_AFTER:
            one.off = row["off"] = True


def _told(error: ScriptError, one: Rule | None) -> dict:
    line = error.line or (one.run.__code__.co_firstlineno if one and hasattr(one.run, "__code__") else None)
    return {"rule": error.rule, "line": line, "type": error.type, "error": error.words}


def _inside(looked: _Look, states: list, limit: float) -> None:
    """Run it on a thread of its own, so that a rule that never ends ends here."""
    broke: list = []

    def work() -> None:
        try:
            for t, state in states:
                if t > looked.stop:
                    return
                looked.see(t, state)
        except ScriptStopped:
            pass
        except Exception as error:
            broke.append(error)

    thread = threading.Thread(target=work, name="try", daemon=True)
    thread.start()
    while thread.is_alive():
        thread.join(0.05)
        stuck = looked.inside
        if stuck and time.monotonic() - stuck[1] > limit:
            stop_thread(thread)
            thread.join(1)
            looked.mistakes.append({"rule": stuck[0].text, "line": stuck[0].run.__code__.co_firstlineno, "type": "too slow",
                                    "error": f"This rule took over {limit:g} s. A run stops the script there", "t": round(looked.t, 3),
                                    "until": round(looked.t, 3), "times": 1})
            return
    if broke:
        raise broke[0]


def wrong_names(script: Script, actions: dict | None) -> list[dict]:
    """Names that nothing has, also in a branch that no run has reached: an action, or a helper with a typing mistake."""
    tree, found = ast.parse(script.source), []
    rules = {one.run.__code__.co_firstlineno: one.text for one in script.rules if hasattr(one.run, "__code__")}
    spans = [(one.lineno, one.end_lineno, rules.get(min([one.lineno, *(mark.lineno for mark in one.decorator_list)])))
             for one in ast.walk(tree) if isinstance(one, ast.FunctionDef)]

    def add(line: int, type_: str, error: str) -> None:
        rule = next((text for first, last, text in spans if text and first <= line <= last), None)
        found.append({"rule": rule, "line": line, "type": type_, "error": error})

    for one in ast.walk(tree):
        if actions is not None and isinstance(one, ast.Attribute) and isinstance(one.value, ast.Name) and one.value.id == "do" \
                and one.attr not in actions:
            add(one.lineno, "wrong action", f'This game has no action "{one.attr}". It has: {", ".join(actions) or "none"}')
    uses = [each for code in _codes(compile(tree, script.name, "exec")) for each in dis.get_instructions(code)]
    known = script.names | set(dir(builtins)) | {each.argval for each in uses if each.opname == "STORE_GLOBAL"}
    for each in uses:
        if each.opname == "LOAD_GLOBAL" and each.argval not in known:
            add(each.positions.lineno, "NameError", f"name '{each.argval}' is not defined")
    return sorted(({**one} for one in {(one["line"], one["error"]): one for one in found}.values()), key=lambda one: one["line"])


def _codes(code: CodeType) -> list[CodeType]:
    return [code, *(inner for one in code.co_consts if isinstance(one, CodeType) for inner in _codes(one))]


def told(data: dict) -> str:
    """What a person reads."""
    lines = []
    if data.get("rows") is not None:
        lines.append(f"What {data['script']} would do in attempt {data['attempt']}, {data['from']:g} to {data['to']:g} s, "
                     f"{data['states']} states:")
        for row in data["rows"]:
            asks = "; ".join(_asked(name, args) for name, args in row.get("asks", {}).items())
            lines.append(f"{row['t']:8.2f} {row['until']:8.2f}  {row['what']:6} {row['text']}"
                         f"{f'  ({row["because"]})' if row.get('because') else ''}{f': {asks}' if asks else ''}")
        lines += ["No rule acted."] * (not data["rows"])
        if data["never"] and data["rows"]:
            lines.append(f"Did not act: {'; '.join(data['never'])}.")
    many = len(data["mistakes"])
    if many:
        lines.append(f"{many} mistake{'s' * (many > 1)}:")
    for one in data["mistakes"]:
        when = f"{one['t']:8.2f}  " if "t" in one else "  "
        times = f" {one['times']} times." if one.get("times", 1) > 1 else ""
        off = " A run turns the rule off after half a second of it." * bool(one.get("off"))
        lines.append(f"{when}{f'line {one["line"]}, ' if one['line'] else ''}{f'"{one["rule"]}", ' if one['rule'] else ''}"
                     f"{one['type']}: {one['error'].removeprefix(one['type'] + ': ').rstrip('.')}.{times}{off}")
    if data.get("actionsFrom"):
        lines.append(data["actionsFrom"])
    if data.get("note"):
        return "\n".join([*lines, data["note"]])
    if not many:
        rules = len(data["rules"])
        lines.append(f"{data['script']} loads. {rules} rule{'s' * (rules != 1)}, and every sentence and name is fine.")
    if data.get("knowsActions") is False:
        lines.append("I do not know the game's actions yet, so I did not check them. Open the game once: taketurn-host open")
    return "\n".join([*lines, *["To see what the rules do: taketurn-host try --attempt N"] * (not many)])


def _asked(name: str, ways: list[dict]) -> str:
    first = ", ".join(f"{key} {value}" for key, value in ways[0].items())
    return f"{name}{f' {first}' if first else ''}{f', then {len(ways) - 1} more' if len(ways) > 1 else ''}"
