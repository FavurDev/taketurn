"""What a game needs before its lobby timer starts, and if this computer has it.

A package only names things from the lists below. The host asks each program for its version and nothing else, installs nothing,
and only looks at a sign-in: it never asks for a password or a token, and never takes one.
"""

import json
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from taketurn_host import __version__, system
from taketurn_host.parts import BadPackage, at, group, holds, several, test, text

# What it is asked, and where a person gets it
PROGRAMS = {
    "python": (["--version"], "python.org"), "node": (["--version"], "nodejs.org"), "ffmpeg": (["-version"], "ffmpeg.org"),
    "git": (["--version"], "git-scm.com"), "java": (["-version"], "adoptium.net"), "dotnet": (["--version"], "dotnet.microsoft.com"),
    "godot": (["--version"], "godotengine.org"),
}
VERSION = re.compile(r"\d{1,5}(\.\d{1,5}){0,3}")
MODULE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
ACTION = re.compile(r"[A-Za-z_]\w{0,39}")
ASK = 10  # seconds. The first start of a program can be slow
# Which of these Python packages are there. The names come as words of the command, never as code
MODULES = "import importlib.metadata as m, json, sys\nfound = {}\nfor name in sys.argv[1:]:\n    try: found[name] = m.version(name)\n" \
          "    except m.PackageNotFoundError: found[name] = None\nprint(json.dumps(found))"


def _version(value, what: str) -> str:
    if not isinstance(value, str) or value and not VERSION.fullmatch(value):
        raise BadPackage(f'{what} must be the least version, such as "3.11", or "" for any')
    return value


def _versions(given, what: str, names) -> dict:
    if not isinstance(given, dict) or len(given) > 8:
        raise BadPackage(f"{what} must be an object of 8 at most")
    if wrong := [name for name in given if not names(name)]:
        raise BadPackage(f"{what} has {json.dumps(wrong[0])[:60]}, which I do not look for")
    return {name: _version(one, f"{what}.{name}") for name, one in given.items()}


def read_requires(given, files: dict) -> dict:
    group(given, "requires", ("host", "programs", "python", "signin"))
    found = {}
    if "host" in given:
        found["host"] = _version(given["host"], "requires.host")
    if "programs" in given:
        found["programs"] = _versions(given["programs"], "requires.programs", PROGRAMS.__contains__)
    if "python" in given:
        found["python"] = _versions(given["python"], "requires.python", lambda name: MODULE.fullmatch(name))
    if "signin" in given:
        found["signin"] = [{"name": text(one.get("name"), 40, "requires.signin.name"), "test": test(one.get("test"), "requires.signin.test"),
                            "how": text(one.get("how"), 160, "requires.signin.how")}
                           for one in several(given["signin"], 3, "requires.signin") if group(one, "requires.signin", ("name", "test", "how"))]
    return found


def read_lobby(given, files: dict) -> dict:
    """The action that starts the lobby timer. It waits until all is there."""
    if not isinstance(action := group(given, "lobby", ("action",)).get("action"), str) or not ACTION.fullmatch(action):
        raise BadPackage("lobby.action must name an action of the game")
    return {"action": action}


# Looking


def enough(found: str | None, least: str) -> bool:
    if found is None or not least:
        return found is not None
    ours, theirs = ([int(one) for one in number.split(".")] for number in (found, least))
    return ours + [0] * (len(theirs) - len(ours)) >= theirs


def look(requires: dict, state: dict, project: Path) -> list[dict]:
    """Each thing the game needs: ok or not, what is there, and what to do. All of them at once, so that nobody fixes one after the other."""
    found = []
    if "host" in requires:
        found.append(_told("taketurn-host", __version__, requires["host"], "update taketurn-host"))
    with ThreadPoolExecutor(8) as pool:
        programs = pool.map(lambda name: _program(name, project), requires.get("programs", {}))
        modules = pool.submit(_modules, list(requires["python"]), project) if requires.get("python") else None
        for (name, least), there in zip(requires.get("programs", {}).items(), programs, strict=True):
            found.append(_told(name, there, least, f"get it from {PROGRAMS[name][1]}"))
        for name, least in requires.get("python", {}).items():
            found.append(_told(f"{name} for Python", modules.result().get(name), least, f"python -m pip install {name}{f'>={least}' if least else ''}"))
    for one in requires.get("signin", ()):
        ok = holds(one["test"], state)
        there = at(state, one["test"]["path"])
        found.append({"what": one["name"], "ok": ok, "found": "signed in" if ok else "not signed in" if there is not None else "the game does not say",
                      **({} if ok else {"do": f'sign in yourself, in the game. Its maker says: "{one["how"]}"'})})
    return found


def _told(what: str, there: str | None, least: str, how: str) -> dict:
    ok = enough(there, least)
    return {"what": what, "ok": ok, "found": there, **({"needs": least} if least else {}), **({} if ok else {"do": how})}


def program(name: str, project: Path) -> str | None:
    """Its path. Never one that lies in the project: Windows looks there first, and a game could have put it there."""
    found = shutil.which(name)
    if not found or not Path(found).is_absolute():
        return None
    place = Path(found).resolve().parent
    return None if place.is_relative_to(project.resolve()) or place == Path.cwd().resolve() else found


def _ask(words: list[str], project: Path) -> str:
    try:
        done = subprocess.run(words, stdin=subprocess.DEVNULL, capture_output=True, timeout=ASK, text=True, errors="replace", cwd=Path(words[0]).parent,
                              creationflags=subprocess.CREATE_NO_WINDOW if system.WINDOWS else 0)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout + done.stderr if done.returncode == 0 else ""


def _program(name: str, project: Path) -> str | None:
    path = program(name, project)
    said = VERSION.search(_ask([path, *PROGRAMS[name][0]], project)) if path else None
    return said[0] if said else None


def _modules(names: list[str], project: Path) -> dict:
    """In the Python that a person's own `python` starts."""
    path = program("python", project)
    try:
        kept = json.loads(_ask([path, "-I", "-c", MODULES, *names], project)) if path else {}
    except ValueError:
        kept = {}
    return {name: found[0] if (found := VERSION.search(str(kept.get(name) or ""))) else None for name in names}


def missing(found: list[dict]) -> list[str]:
    """A line for each thing that is not there."""
    return [f"{one['what']}: {'I found ' + one['found'] if one['found'] else 'not here'}"
            f"{', and it needs ' + one['needs'] if one.get('needs') else ''}. To fix it: {one['do']}" for one in found if not one["ok"]]
