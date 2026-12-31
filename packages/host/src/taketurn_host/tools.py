"""A package's own tools: legal_moves, preview_plan and explain_result. They are code, so a person says yes first.

The yes is for one SHA-256, so a package that changed asks again. It is given at a terminal or in the host's window. A tool runs
in a process of its own, from the ZIP that the host checked, with a time limit and nothing of the player's environment.
That keeps mistakes away. It is no cage: a program that a person allowed can do what any program can, and the question says so.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from taketurn_host import system
from taketurn_host.parts import BadPackage, group, one_of, several
from taketurn_host.preflight import program
from taketurn_host.project import HostError

NAMES = {
    "legal_moves": "every move that is allowed now",
    "preview_plan": "what a plan would do, before you do it. args is the plan",
    "explain_result": "why the last turn went as it did",
}
FILE = re.compile(r".+\.(py|mjs|js)")
LONGEST = 10  # seconds
MOST_ANSWER = 64 * 1024  # bytes. An agent reads all of it
KEPT = ("SYSTEMROOT", "WINDIR", "LANG")  # what a program needs to start at all
ASKS = ("This game brings tools: small programs that work out moves and results for your agent. They come from the game's maker, not from "
        "TakeTurn. Each runs by itself and for 10 seconds at most, but it can do what any program on this computer can. "
        "Allow them only if you trust the maker.")


def read_tools(given, files: dict) -> dict:
    group(given, "tools", ("run", "has"))
    if not isinstance(given.get("run"), str) or not FILE.fullmatch(given["run"]) or given["run"] not in files:
        raise BadPackage("tools.run must name a .py, .mjs or .js file of the package")
    names = [one_of(one, tuple(NAMES), "tools.has") for one in several(given.get("has"), len(NAMES), "tools.has")]
    if not names:
        raise BadPackage("tools.has names no tool")
    return {"run": given["run"], "has": names}


class Allowed:
    """The packages whose tools a person has allowed, by SHA-256."""

    def __init__(self, home: Path | None):
        self.file = home / "allowed-tools.json" if home else None

    def _all(self) -> dict:
        try:
            kept = json.loads(self.file.read_text(encoding="utf-8")) if self.file else {}
            return kept if isinstance(kept, dict) else {}
        except (OSError, ValueError):
            return {}

    def has(self, package) -> bool:
        return package.sha256 in self._all()

    def add(self, says: dict) -> None:
        self._write(self._all() | {says["sha256"]: {key: says[key] for key in ("id", "name", "version")} | {"at": round(time.time())}})

    def drop(self, sha256: str) -> bool:
        kept = self._all()
        there = kept.pop(sha256, None) is not None
        self._write(kept)
        return there

    def _write(self, kept: dict) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        new = self.file.with_suffix(".new")
        new.write_text(json.dumps(kept, indent=1), encoding="utf-8")
        new.replace(self.file)


def says(package, allowed: Allowed) -> dict:
    """For `describe`: which tools there are, and if they may run."""
    if not (tools := package.parts.get("tools")):
        return {}
    return {"gameTools": {"names": {name: NAMES[name] for name in tools["has"]}, "allowed": (yes := allowed.has(package)),
                          "how": "call game_tool" if yes else "The player has to allow them first, in TakeTurn's window or with: taketurn-host package trust. "
                                 "You cannot do that for the player. Play without them until then."}}


def run(package, allowed: Allowed, name: str, args: dict, state: dict, before: dict | None, project: Path) -> dict:
    """One question to the package's program: a line of JSON in, JSON out."""
    tools = package.parts.get("tools") if package else None
    if not tools or name not in tools["has"]:
        has = f"It has: {', '.join(tools['has'])}." if tools else "It has none."
        raise HostError(f"This game has no tool {str(name)[:40]}. {has}", "describe")
    if not allowed.has(package):
        raise HostError("The player has not allowed this game's tools.", "ask the player to allow them in TakeTurn's window, or to run: "
                        "taketurn-host package trust. Until then, play without them")
    folder = Path(tempfile.mkdtemp(prefix="taketurn-tool-")).resolve()  # on a Mac its path goes through a link, and Node lets nobody read through one
    try:
        for path, data in package.files.items():
            file = folder / "package" / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(data)
        (folder / "in.json").write_text(json.dumps({"tool": name, "args": args, "state": state, "before": before}), encoding="utf-8")
        return {"fromTheGame": _answer(_words(folder / "package", tools["run"], project), folder)}
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _words(place: Path, file: str, project: Path) -> list[str]:
    if file.endswith(".py"):
        return [sys.executable, "-I", "-S", "-B", str(place / file)]  # plain Python: no packages, and nothing from the player's folders
    if not (node := program("node", project)):
        raise HostError("This game's tools need Node, and I could not find it.", "get it from nodejs.org")
    return [node, "--permission", f"--allow-fs-read={place}", str(place / file)]


def _answer(words: list[str], folder: Path) -> dict | list:
    kept = {name: os.environ[name] for name in KEPT if name in os.environ} | {"TEMP": str(folder), "TMP": str(folder), "PYTHONIOENCODING": "utf-8"}
    apart = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} if system.WINDOWS else {"start_new_session": True}
    out, errors = folder / "out.json", folder / "errors.txt"
    with (folder / "in.json").open("rb") as given, out.open("wb") as said, errors.open("wb") as wrong:
        running = subprocess.Popen(words, stdin=given, stdout=said, stderr=wrong, cwd=folder, env=kept, **apart)
    until, why = time.monotonic() + LONGEST, None
    while running.poll() is None:
        if time.monotonic() > until:
            why = f"It took more than {LONGEST} s"
        elif max(out.stat().st_size, errors.stat().st_size) > MOST_ANSWER:
            why = f"It said more than {MOST_ANSWER // 1024} KB"
        if why:
            system.end(running)  # and all that it started
            try:
                running.wait(5)
            except subprocess.TimeoutExpired:
                pass
            break
        time.sleep(0.02)
    if not why and running.returncode:
        last = errors.read_text(encoding="utf-8", errors="replace")[-2000:].strip().splitlines()[-1:]
        why = f"It ended with an error{f': {last[0][:200]}' if last else ''}"
    if not why:
        try:
            data = out.read_bytes()
            answer = json.loads(data) if len(data) <= MOST_ANSWER else None
        except (RecursionError, ValueError):
            answer = None
        if isinstance(answer, dict | list):
            return answer
        why = f"Its answer is no JSON object or list of {MOST_ANSWER // 1024} KB at most"
    raise HostError(f"The game's tool did not work. {why.rstrip('.')}.", "play without it, and tell the player")
