"""What happened in one attempt, a line for each thing: `attempts N --timeline`. All of it is read from the attempt's own log and
its record."""

from taketurn_host.attempts import Shelf
from taketurn_host.live import key_of, runs_down
from taketurn_host.script import titles
from taketurn_host.story import ended, lines, spelled_out

TOGETHER = 0.5  # seconds. The same rule or key again within this time stays one line, with a count
MISTAKES = {"error": "error", "off": "rule is off", "bad save": "this save does not work"}


def timeline(shelf: Shelf, record: dict, project: dict | None = None) -> list[dict]:
    """Rows of t, until, what and text. project: taketurn.json, for the names of its keys. A rule and a key have both times: when it began, and when it ended. times: how often, when
    it came again at once."""
    log, rows, newest = spelled_out(lines(shelf, record["n"])), [], {}
    keyed = {line["action"] for line in log if line["kind"] == "input"}

    def add(t: float, until: float | None, what: str, text: str, more: str = "") -> dict:
        row = newest.get((what, text))
        if until is not None and row and t - (row["until"] or t) <= TOGETHER:
            row["until"], row["times"] = max(until, row["until"] or 0), row.get("times", 1) + 1
            return row
        row = newest[what, text] = {"t": t, "until": until, "what": what, "text": text, **({"because": more} if more else {})}
        rows.append(row)
        return row

    names, lit, why = [], {}, {}
    for line in log:
        kind, t = line["kind"], line["t"]
        if kind in ("start", "script"):
            names = line.get("rules") or _names(shelf, line["version"])
        if kind == "rule":
            why[line["rule"]] = because(line.get("value"))
        elif kind == "lit":
            now = {names[i] if i < len(names) else f"rule {i + 1}" for i in line["rules"]}
            for name in lit.keys() - now:
                lit.pop(name)["until"] = t
            for name in sorted(now - lit.keys()):
                lit[name] = add(t, t, "rule", name, why.get(name, ""))
        elif kind == "input":
            key = key_of(line["action"], line["control"], project or {})
            add(line["down"], line["up"], "key", f"{key} for {line['action']}" if key else line["action"])
        elif kind == "action" and line["action"] not in keyed:
            add(t, t, "action", line["action"])
        elif kind != "key" and (text := _said(line)):
            add(t, None, "end" if kind == "end" else "start" if kind == "start" else "note", text)
        if kind == "end":
            for row in lit.values():
                row["until"] = t
    for one in record.get("losses") or []:
        if runs_down(one):  # an attempt from before 26 December 2026 has these too
            continue
        where = ", ".join(f"{name} {at:g}" for name, at in (one.get("player") or {}).items())
        add(one["t"], None, "lost", f"{one.get('lost', one['from'] - one['to']):g} of {one['value']}, {one['from']:g} to {one['to']:g}"
            + f", at {where}" * bool(where))
    order = {"start": 0, "end": 2}
    return sorted(rows, key=lambda row: (order.get(row["what"], 1), row["t"]))


def _names(shelf: Shelf, version: int) -> list[str]:
    """The sentences of a script, in the order the log counts them. For a log from before 25 December 2026, which has no names."""
    try:
        return [one.text for one in titles((shelf.versions / f"{version}.py").read_text(encoding="utf-8"), "").rules]
    except (OSError, SyntaxError, ValueError):
        return []


def because(value: dict | None) -> str:
    if not value:
        return ""
    was, now = (f"{one:.4g}" if isinstance(one, float) else str(one) for one in (value["was"], value["now"]))
    return f"{value['name']} {f'{was} -> ' if value['was'] is not None and was != now else ''}{now}"


def _said(line: dict) -> str:
    """What a line of the log says to a person. Nothing for the ones that have no news."""
    kind, rule = line["kind"], line.get("rule")
    if kind == "start":
        seed = f"seed {line['seed']}, " if line.get("seed") is not None else ""
        return f"{seed}level {line['level']}, {line['acts']}"
    if kind == "end":
        return ended(line["result"]) + (f", by {line['killedBy']}" if line.get("killedBy") else "")
    if kind == "script":
        changed = "; ".join(line.get("changed") or [])
        return f"script version {line['version']} plays{f'. Changed: {changed}' if changed else ''}"
    if kind in ("note", "log"):
        return line["text"]
    if kind in MISTAKES:
        return f"{MISTAKES[kind]}: {f'{rule}: ' if rule else ''}{line['error']}"
    if kind == "said":
        return f'the agent said: "{line["text"]}"'
    if kind == "call":
        verdict = {"right": "It was right", "wrong": "It was wrong", "told": "It is settled"}.get(line["state"])
        return f'the agent called: "{line["text"]}"' + (f". {verdict}: {line.get('how')}" if verdict else "")
    if kind == "plugged":
        return "the game answers again" if line["on"] else "the game stopped answering"
    if kind == "hold":
        return "the world stands still" if line["on"] else f"the world goes on, after {line['seconds']} s"
    if kind == "control":
        return f"{line['control']} plays"
    if kind == "acts":
        return f"acts by {line['acts']}"
    if kind == "slow reads":
        return f"slow reads: middle {line['middle']} ms, slowest {line['worst']} ms"
    if kind in ("slow rule", "stuck"):
        return f"{'a slow rule' if kind == 'slow rule' else 'a stuck rule'}: {rule}"
    return ""


def told(rows: list[dict]) -> str:
    """The same, for a person."""
    said = []
    for row in rows:
        until = f"{row['until']:8.2f}" if row["until"] is not None else " " * 8
        times = f", {row['times']} times" if row.get("times", 1) > 1 else ""
        because = f"  ({row['because']})" if row.get("because") else ""
        said.append(f"{row['t']:8.2f} {until}  {row['what']:6} {row['text']}{times}{because}")
    return "\n".join(said)
