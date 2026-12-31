"""What a saved run can show in a film: the list of runs, why one ended, and each key beside its rule.

All of it is read from the run's own files, so what a film shows is what happened.
"""

import ast
import json

from taketurn_host.attempts import Shelf

STEPS = 60  # the game's steps in a second, when its tape does not say


def ended(result: str) -> str:
    """How a run ended, in a word for a person. The files say "died", and in a race or a puzzle nobody does."""
    return "lost" if result == "died" else result


def steps_a_second(tape: dict) -> float:
    """How fast this game steps. One with 20 steps a second says so in its tape."""
    said = tape.get("stepsPerSecond")
    return said if isinstance(said, int | float) and said > 0 else STEPS


def lines(shelf: Shelf, n: int) -> list[dict]:
    """The log of a run. A dead host may have left half a line at its end."""
    found = []
    try:
        text = (shelf.attempts / f"{n}.log.jsonl").read_text(encoding="utf-8")
    except OSError:
        return found
    for line in text.splitlines():
        try:
            found.append(json.loads(line))
        except ValueError:
            break
    return found


def spelled_out(log: list[dict]) -> list[dict]:
    """The log with a line for each time an action was asked for. The file has one while a rule goes on asking for the same, and
    `again` says how many more there were until then."""
    found, last = [], {}
    for line in log:
        if line["kind"] == "action":
            last[line["action"]] = line
        if line["kind"] != "again":
            found.append(line)
        elif first := last.get(line["action"]):
            same = {key: value for key, value in first.items() if key != "actMs"}
            step = (line["t"] - first["t"]) / line["times"]
            found += [{**same, "t": round(first["t"] + step * (i + 1), 3)} for i in range(line["times"])]
    return sorted(found, key=lambda line: line["t"])


def changed(old: str, new: str) -> dict:
    """What one script has that the one before had not, by the sentences of its rules."""
    (was, before), (now, after) = _rules(old), _rules(new)
    found = {"new": [text for text in now if text not in was],
             "changed": [text for text in now if text in was and now[text] != was[text]],
             "gone": [text for text in was if text not in now]}
    found = {key: texts for key, texts in found.items() if texts}
    return found or ({"other": True} if before != after else {})  # a number outside the rules, or their order


def _rules(source: str) -> tuple[dict, str]:
    """Each rule's sentence with its code, and all the code. Read, and never run."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return {}, source
    found = {}
    for one in ast.walk(tree):
        for mark in getattr(one, "decorator_list", []):
            if isinstance(mark, ast.Call) and mark.args and isinstance(mark.args[0], ast.Constant):
                found[mark.args[0].value] = ast.dump(one)
    return found, ast.dump(tree)


def changes(change: dict) -> str:
    """The same, for a person."""
    names = {"new": "New rule", "changed": "Changed", "gone": "Taken out"}
    said = [f"{name}: {'; '.join(change[key])}." for key, name in names.items() if key in change]
    return " ".join(said) or ("The script changed outside its rules." if change else "")


def runs(shelf: Shelf) -> list[dict]:
    """Every run, oldest first."""
    return [{**{key: one.get(key) for key in ("n", "result", "seconds", "killedBy", "level", "seed")},
             "best": bool(one.get("best"))} for one in shelf.list()]


def sentences(log: list[dict]) -> set[str]:
    """Every rule that a run had, from its start to its end."""
    return {text for line in log if line["kind"] in ("start", "script") for text in line.get("rules", ())}


HOLD, FRESH = 0.8, 1.5  # seconds a rule stays to be read, and one that is new


def in_charge(log: list[dict], known: set[str] | None = None) -> list[tuple[float, str, bool]]:
    """For a viewer: from when, which rule, and whether it is new. Rules can take turns faster than a person reads, so each stays
    a moment, and then the one that lit last comes. A rule that is new comes at once. New is one that was added while the
    game ran, or one that `known`, the rules of the run beside it, does not have. One rule that never lit, such as "Never touch the
    brake", was still the whole plan."""
    first = next((set(line.get("rules", ())) for line in log if line["kind"] == "start"), set())
    # Two scripts with no rule in common are two plans. Then the word "new" says nothing
    old = first if known is None or not first & known else first & known
    found: list[tuple[float, str, bool]] = []
    until, waits = 0.0, None
    for t, text in [(line["t"], line["rule"]) for line in log if line["kind"] == "rule"] + [(float("inf"), None)]:
        if waits and until <= t:  # its turn came before this one lit
            found.append((until, waits, waits not in old))
            until, waits = until + HOLD, None
        if text is None:
            break
        shows, fresh = found[-1][1] if found else None, text not in old
        if text == shows:
            waits = None
        elif t >= until or fresh and all(text != one[1] for one in found):
            found.append((t, text, fresh))
            until, waits = t + (FRESH if fresh else HOLD), None
        else:
            waits = text
    if not found and len(plan := sentences(log)) == 1 and not any(
            line.get("control") != "script" if line["kind"] == "control" else line.get("by", "script") != "script" for line in log):
        return [(0.0, *plan, not plan <= old)]
    return found


def pressed(log: list[dict]) -> list[dict]:
    """One row for each press: when, the control, the rule that pressed it, and what that rule had read then. A log from before
    24 December 2026 has no value beside its key, so it gets the one its rule lit with."""
    rules = [line for line in log if line["kind"] == "rule"]
    rows, told, at = [], {}, 0
    for line in sorted((line for line in log if line["kind"] == "input"), key=lambda line: line["down"]):
        while at < len(rules) and rules[at]["t"] <= line["down"] + 1e-6:
            told[rules[at]["rule"]] = rules[at]["value"]
            at += 1
        rows.append({"t": line["down"], "control": line["control"], "action": line["action"], "rule": line["rule"],
                     "value": line["value"] if "value" in line else told.get(line["rule"])})
    return rows


def ending(shelf: Shelf, n: int) -> dict | None:
    """Why a run ended: what ended it, the last rule that lit, the value that rule read, and the step."""
    record = shelf.read(n)
    if not record:
        return None
    lit = next((line for line in reversed(lines(shelf, n)) if line["kind"] == "rule"), None)
    tape = shelf.tape(n) or {}
    return {"n": n, "result": record["result"], "killedBy": record.get("killedBy"), "seconds": record["seconds"],
            "step": tape.get("steps") or round(record["seconds"] * steps_a_second(tape)),
            "rule": lit and lit["rule"], "value": lit and lit["value"]}
