"""`export --sign`: the card that shows the command that made the clip, and the same facts beside the clip and inside it."""

import json
import time
from importlib.metadata import version
from pathlib import Path

from taketurn_host import __version__
from taketurn_host.project import HostError

LINE = "One TakeTurn command made this whole video:"
SECONDS, RISE = 4.0, 0.4  # the whole card, and the panel's way up
SIZES = (62, 54, 45)  # px of the command. The largest that fits
ROWS = 3
PANEL, PAD = {"wide": 1560, "tall": 960, "near-square": 960}, 32
ADVANCE = 0.6  # JetBrains Mono: how wide a letter is, as a share of its size
PROMPT = 2  # "> ", and the lines under it start as far in
NAME = "taketurn-host"


def typed(args: dict) -> str:
    """The command, letter for letter. A tool call has none, so it gets the one that asks for the same."""
    if said := args.get("typed"):
        return said
    words = [NAME, "export", *([str(args["n"])] if args.get("n") else [])]
    for key, flag in (("beside", "--beside"), ("preset", "--preset")):
        if args.get(key) is not None:
            words += [flag, str(args[key])]
    words += ["--plain"] * bool(args.get("plain"))
    return " ".join([*words, *["--any-seed"] * bool(args.get("any_seed")), *["--sign"] * bool(args.get("sign"))])


def fold(command: str, shape: str) -> tuple[int, list[str]]:
    """The size of the command and its lines. A line breaks after taketurn-host, and then only before a --."""
    parts = []
    for word in command.removeprefix(NAME).split():
        if word.startswith("--") or not parts:
            parts.append(word)
        else:  # a flag is never parted from its value
            parts[-1] += f" {word}"

    def lines(size: int) -> list[str] | None:
        room = int((PANEL[shape] - 2 * PAD) / (ADVANCE * size)) - PROMPT
        if len(command) <= room:
            return [command]
        found = [NAME]
        for part in parts:
            if len(found) > 1 and len(found[-1]) + 1 + len(part) <= room:
                found[-1] += f" {part}"
            else:
                found.append(part)
        return found if len(found) <= ROWS and max(map(len, found)) <= room else None

    if shape == "wide":  # one line reads best there
        for size in SIZES[:2]:
            if (one := lines(size)) and len(one) == 1:
                return size, one
    for size in SIZES:
        if found := lines(size):
            return size, found
    raise HostError("That command is too long for the card.", "set the options in taketurn.json")


def note(clip: Path, command: str, sides: list[dict], tape: dict, game: str) -> Path:
    """<clip>.made.json, beside the clip. sides: the attempts, in the order they were typed. game: its name, for a tape that has none."""
    facts = {
        "command": command, "made": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "attempts": [{key: one[key] for key in ("n", "seed", "hash", "result", "seconds")} for one in sides],
        "game": tape.get("game") or game, "build": tape.get("build"),
        "with": {"taketurn": version("taketurn"), NAME: __version__}, "edits": 0}
    file = clip.with_suffix(".made.json")
    file.write_text(json.dumps(facts, indent=1) + "\n", encoding="utf-8")
    return file
