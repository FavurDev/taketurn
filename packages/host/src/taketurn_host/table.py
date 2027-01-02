"""Many runs in one table: `run a.py b.py --seeds 1-5` and `attempts --table`. A line for each run, and for each script how many it won."""

import statistics

from taketurn_host.attempts import rules_of
from taketurn_host.story import ended

MOST_NUMBERS = 3  # columns for the numbers that the game marks. More would not fit on a line


def numbers(text: str) -> list[int]:
    """1-5 or 1,3 or both: 1-3,7."""
    found = []
    try:
        for part in text.split(","):
            first, to, last = part.partition("-")
            found += range(int(first), int(last) + 1) if to else [int(first)]
    except ValueError:
        found = []
    if not found:
        raise ValueError(f'"{text}" is no list of numbers, such as 1-5 or 1,3')
    return found


def counts(one: dict) -> bool:
    """True for a run that is a try: it ended by itself, or --limit or --stall ended it. A stop by hand and a crash say nothing
    about the script."""
    return one["result"] in ("won", "died") or bool(one.get("timeUp"))


def table(records: list[dict], same: dict | None = None) -> dict:
    """The runs, and each script with its numbers. same: for a version, the first one with the same text."""
    runs = [one for one in records if one["result"] != "running" and not one.get("from") and not one.get("by")]
    groups: dict[tuple, list] = {}
    for one in runs:
        versions = tuple((same or {}).get(version, version) for version in one["versions"])
        groups.setdefault((one.get("scriptFile"), versions, rules_of(one)), []).append(one)
    scripts = []
    several = len({rules for _, _, rules in groups}) > 1
    for (file, versions, rules), its in groups.items():
        tries = [one for one in its if counts(one)]
        won = [one for one in tries if one["result"] == "won"]
        scripts.append({
            "script": file, "versions": list(versions), **({"rules": rules} if several else {}), **({"set": its[-1]["set"]} if its[-1].get("set") else {}),
            "won": len(won), "of": len(tries), "stopped": sum(one["result"] == "stopped" and not counts(one) for one in its),
            "crashed": sum(one["result"] == "crashed" for one in its), "wonAt": _middle([one["seconds"] for one in won]),
            "lostAt": _middle([one["seconds"] for one in tries if one["result"] != "won"]),
            "values": {name: (min if which == "lowest" else max)(
                [one["ranges"][path][which] for one in tries if path in (one.get("ranges") or {})], default=None)
                for name, path, which in _marked(runs)},
            "middles": {name: _middle([one["ranges"][path][which] for one in tries if path in (one.get("ranges") or {})])
                        for name, path, which in _marked(runs) if which == "highest"},  # of a score, one good run says little
            "attempts": [one["n"] for one in its]})
    return {"attempts": runs, "scripts": scripts, "leftOut": sum(one["result"] != "running" for one in records) - len(runs)}


def _middle(values: list) -> float | None:
    return round(statistics.median(values), 2) if values else None


def _marked(runs: list[dict]) -> list[tuple[str, str, str]]:
    """The numbers that the game marks with show: the lowest of one that can be low, such as health, and the highest of any other."""
    found = {path: "lowest" if one.get("watch") else "highest" for run in runs for path, one in (run.get("ranges") or {}).items()}
    return [(f"{which} {path}", path, which) for path, which in list(found.items())[:MOST_NUMBERS]]


def told(data: dict) -> str:
    """The same, for a person."""
    runs, scripts = data["attempts"], data["scripts"]
    if not runs:
        return "No run has ended yet."
    level = any(one.get("level") not in (None, 1) for one in runs)
    seed = any(one["seed"] is not None for one in runs)
    its = {n: one for one in scripts for n in one["attempts"]}
    marks = _marked(runs)
    rows = [["attempt", *["script"] * (len(scripts) > 1), *["level"] * level, *["seed"] * seed, "result", "seconds",
             *(name for name, _, _ in marks), "ended by"]]
    for one in runs:
        numbers_ = ((one.get("ranges") or {}).get(path, {}).get(which) for _, path, which in marks)
        rows.append([one["n"], *[_name(its[one["n"]], scripts)] * (len(scripts) > 1), *[one.get("level")] * level, *[one["seed"]] * seed,
                     ended(one["result"]), one["seconds"], *("" if number is None else f"{number:g}" for number in numbers_),
                     str(one["killedBy"] or one.get("timeUp") or "")[:40]])
    rows = [["" if cell is None else str(cell) for cell in row] for row in rows]
    wide = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    lines = ["  ".join(cell.ljust(width) for cell, width in zip(row, wide, strict=True)).rstrip() for row in rows]
    left = data.get("leftOut")
    blind = [f"Attempt {one['n']} was lost just after the script saw nothing for {one['blind']['ms']} ms. That may not be its fault."
             for one in runs if one.get("blind")]
    return "\n".join([*lines, "", *(_sum(one) for one in scripts), *blind,
                      *[f"{left} left out: a person played, or it began from a recording."] * bool(left)])


def _name(one: dict, scripts: list[dict]) -> str:
    """The file, and its version when the table has the file twice."""
    versions = "version " + ", ".join(str(version) for version in one["versions"])
    if not one["script"]:
        return versions
    return f"{one['script']}, {versions}" if sum(one["script"] == other["script"] for other in scripts) > 1 else one["script"]


def _sum(one: dict) -> str:
    versions = "version " + ", ".join(str(version) for version in one["versions"])
    given = "".join(f", {name}={value}" for name, value in (one.get("set") or {}).items())
    said = f"{f'{one["script"]}, ' if one['script'] else ''}{versions}{given}: won {one['won']} of {one['of']}."
    for words, key in (("Wins took", "wonAt"), ("The others ended at", "lostAt")):
        if one[key] is not None:
            said += f" {words} {one[key]:g} s."
    middles = one.get("middles") or {}
    said += "".join(f" {name.capitalize()}: {value:g}{f', middle {middles[name]:g}' if middles.get(name, value) != value else ''}."
                    for name, value in one["values"].items() if value is not None)
    if "rules" in one:  # there are runs under other rules too, and those do not compare
        said += f" Under {f'rules {one["rules"]}' if one['rules'] else 'rules with no name'}."
    return said + "".join(f" {one[key]} {key}, not counted." for key in ("stopped", "crashed") if one[key])
