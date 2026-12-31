"""The matches that an agent played live, in .taketurn/matches: what it saw, called, did and said, turn by turn.

A match has no tape, for the game is not ours to play again. Its log is enough to follow each decision, and it names the package,
so that two matches are compared only when they had the same rules.
"""

import json
import logging
import time
from pathlib import Path

from taketurn_host import __version__
from taketurn_host.attempts import Shelf, other_rules, rules_of
from taketurn_host.project import HostError

log = logging.getLogger("taketurn_host")
LARGE = 20_000_000  # bytes. After this much, a match keeps its story and no more states
ENDED = {"won": "won", "lost": "lost", "over": "over", "left": "left before its end"}


def _folder(project: Path) -> Path:
    return project / ".taketurn" / "matches"


def _numbers(folder: Path) -> list[int]:
    return sorted(int(file.stem) for file in folder.glob("*.json") if file.stem.isdecimal())


class Book:
    """One match, written down as it goes."""

    def __init__(self, project: Path, package, game_version: str | None):
        Shelf(project).open()  # it keeps the folder out of git
        folder = _folder(project)
        folder.mkdir(exist_ok=True)
        self.n, self.began = max(_numbers(folder), default=0) + 1, time.monotonic()
        self.file, self.log = folder / f"{self.n}.json", folder / f"{self.n}.jsonl"
        self.about = {"n": self.n, "at": round(time.time()), "package": package.names() if package else None, "gameVersion": game_version,
                      "hostVersion": __version__}
        self.counts = {"turns": 0, "actions": 0, "comments": 0}
        self.score: dict = {}
        self.result, self.seconds, self.size = "playing", 0.0, 0
        self.save()

    def write(self, kind: str, **what) -> None:
        if name := {"turn": "turns", "did": "actions", "said": "comments"}.get(kind):
            self.counts[name] += 1
        if kind == "call" and what.get("of"):
            self.score = {"right": what["right"], "of": what["of"]}
        if self.size > LARGE:
            what = _short(what)
        line = json.dumps({"t": round(time.monotonic() - self.began, 1), "kind": kind, **what}, ensure_ascii=False, default=str) + "\n"
        self.size += len(line)
        try:
            with self.log.open("a", encoding="utf-8", newline="\n") as out:
                out.write(line)
        except OSError as error:  # a full disk must not stop a match
            log.warning("the match is not written down: %s", error)
        if self.result != "playing":  # the last words come after the end
            self.save()

    def end(self, result: str, state: dict) -> None:
        if self.result == "playing":
            self.seconds = round(time.monotonic() - self.began, 1)
            self.result = result
            self.write("end", result=result, state=state)

    def save(self) -> None:
        about = {**self.about, "result": self.result, "seconds": self.seconds, **self.counts, "calls": self.score or None}
        try:
            self.file.write_text(json.dumps(about), encoding="utf-8")
        except OSError as error:
            log.warning("the match is not written down: %s", error)


def result_of(state: dict) -> str:
    return {True: "won", False: "lost"}.get(state.get("won"), "over")


# Looking back


def matches(project: Path, n: int | None = None) -> dict:
    """All of them with a line on each set of rules, or one with its story. No host is needed for this."""
    folder, found = _folder(project), []
    for number in _numbers(folder):
        try:
            found.append(json.loads((folder / f"{number}.json").read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    if n is None:
        return {"matches": found, "rules": _by_rules(found)}
    one = next((one for one in found if one["n"] == n), None)
    if not one:
        raise HostError(f"There is no match {n}.", "taketurn-host matches")
    newest = found[-1]
    return {"match": one, "story": story(folder / f"{n}.jsonl"), "log": f".taketurn/matches/{n}.jsonl",
            **({"otherRules": other_rules(one, newest)} if rules_of(one) != rules_of(newest) else {})}


def _by_rules(found: list[dict]) -> list[dict]:
    """How the matches went, counted apart for each set of rules."""
    groups: dict = {}
    for one in found:
        groups.setdefault(rules_of(one), []).append(one)
    return [{"rules": rules, "matches": [one["n"] for one in its], "won": sum(one["result"] == "won" for one in its),
             "of": sum(one["result"] in ("won", "lost", "over") for one in its),
             "callsRight": sum((one["calls"] or {}).get("right", 0) for one in its), "calls": sum((one["calls"] or {}).get("of", 0) for one in its)}
            for rules, its in groups.items()]


def story(file: Path) -> list[dict]:
    """The log without its states, which are long: line says where each one is."""
    found = []
    try:
        lines = file.read_text(encoding="utf-8").splitlines()
    except OSError:
        return found
    for number, text in enumerate(lines, 1):
        try:
            one = json.loads(text)
        except ValueError:  # a host that died may have left half a line
            break
        found.append(_short(one) | ({"line": number} if isinstance(one.get("state"), dict) else {}))
    return found


def _short(line: dict) -> dict:
    """Without the game's state. The state of a call is one word, and stays."""
    return {key: one for key, one in line.items() if key != "state" or not isinstance(one, dict)}


def told(data: dict) -> str:
    """The same, for a person."""
    if "matches" in data:
        if not data["matches"]:
            return "No match was played live yet."
        lines = [_line(one) for one in data["matches"]]
        many = len(data["rules"]) > 1
        for one in data["rules"]:
            name = f"Under rules {one['rules']}" if one["rules"] else "With no rules named" if many else "In all"
            calls = f", {one['callsRight']} of {one['calls']} calls right" if one["calls"] else ""
            lines.append(f"{name}: won {one['won']} of {one['of']}{calls}.")
        return "\n".join([*lines, *["The rules differ, so these are counted apart."] * many])
    lines = [_line(data["match"]), *([data["otherRules"]] if "otherRules" in data else [])]
    for one in data["story"]:
        if words := _said(one):
            lines.append(f"{one['t']:8.1f}  {words}")
    return "\n".join([*lines, f"What the agent saw at each turn: {data['log']}"])


def _line(one: dict) -> str:
    package, calls = one.get("package"), one.get("calls")
    its = f", package {package['version']}" + (f", rules {package['rules']}" if package.get("rules") else "") if package else ""
    how = "still plays" if one["result"] == "playing" else f"{ENDED[one['result']]} after {one['seconds']:g} s"
    right = f", {calls['right']} of {calls['of']} calls right" if calls else ""
    turns = f"{one['turns']} turn{'s' * (one['turns'] != 1)}, " if one["turns"] else ""
    return f"Match {one['n']}: {how}. {turns}{one['actions']} action{'s' * (one['actions'] != 1)}{right}{its}."


def _said(one: dict) -> str:
    kind = one["kind"]
    if kind == "turn":
        return f"-- turn {one['turn']}" if one.get("turn") is not None else "-- a turn"
    if kind == "did":
        given = " ".join(f"{key}={value if isinstance(value, str) else json.dumps(value)}" for key, value in one["args"].items())
        return f"did: {one['action']} {given}".rstrip()[:200] + (f". The game refused: {one['error']}" if one.get("error") else "")
    if kind == "call":
        verdict = {"right": "called it", "wrong": "missed", "told": "settled"}.get(one["state"])
        return f'{verdict}: "{one["text"]}". {one.get("how") or ""}'.rstrip() if verdict else f'called: "{one["text"]}"'
    if kind == "end":
        return f"the match: {ENDED[one['result']]}"
    return {"said": f'said: "{one.get("text")}"', "moment": f"happened: {one.get('text')}"}.get(kind, "")
