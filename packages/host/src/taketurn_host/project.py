"""One project: its folder, its taketurn.json, and the host's folder for it."""

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

# For each kind of game: its files in packages/endpoint, and the folder of the game that they go to
ENDPOINTS = {
    "web": (["taketurn-endpoint.js"], "src?"),
    "helpers": (["taketurn-helpers.js"], "src?"),  # beside the web one, for a game that wants keys or a tape from us
    "field": (["taketurn-field.js"], "src?"),  # in place of the web one, for a game in a sandbox with no network
    "platform": (["taketurn-platform.js"], "src?"),  # the same, for a game with no page of its own, such as one on a game platform's server
    "godot": (["godot/taketurn_endpoint.gd"], "taketurn"),
    "unity": (["csharp/TakeTurnEndpoint.cs", "unity/TakeTurnUnity.cs"], "Assets/TakeTurn"),
    "unreal": (["cpp/taketurn.hpp", "unreal/TakeTurnSubsystem.h", "unreal/TakeTurnSubsystem.cpp"], "Source/*"),
    "rust": (["rust/taketurn.rs"], "src?"),
    "python": (["python/taketurn_endpoint.py"], ""),
    "csharp": (["csharp/TakeTurnEndpoint.cs"], ""),
    "cpp": (["cpp/taketurn.hpp"], "src?"),
    "java": (["java/TakeTurnEndpoint.java"], ""),
    "go": (["go/taketurn.go"], "taketurn"),
    "lua": (["lua/taketurn.lua"], ""),
    "gamemaker": (["gamemaker/taketurn.gml"], ""),
    "rpgmaker": (["rpgmaker/TakeTurn.js"], "js/plugins"),
    "gdevelop": (["gdevelop/taketurn.js"], ""),
    "construct": (["construct/taketurn.js", "taketurn-endpoint.js"], ""),
}
# What TypeScript reads beside each: without it, it guesses from the small file that every option is needed. The types of the others use the first
TYPES = {
    "taketurn-endpoint.js": ["taketurn-endpoint.d.ts"],
    "taketurn-helpers.js": ["taketurn-helpers.d.ts", "taketurn-endpoint.d.ts"],
    "taketurn-field.js": ["taketurn-field.d.ts", "taketurn-endpoint.d.ts"],
    "taketurn-platform.js": ["taketurn-platform.d.ts", "taketurn-endpoint.d.ts"],
}
# The first line that fits decides. A Rust or Python game with a page beside it is most often played in that page.
MARKS = [
    ("godot", ["project.godot"]), ("unity", ["ProjectSettings/ProjectVersion.txt"]), ("unreal", ["*.uproject"]),
    ("gamemaker", ["*.yyp"]), ("rpgmaker", ["game.rmmzproject"]),
    ("web", ["package.json", "index.html"]), ("rust", ["Cargo.toml"]), ("csharp", ["*.csproj", "*.sln"]),
    ("java", ["build.gradle*", "pom.xml"]), ("go", ["go.mod"]), ("lua", ["main.lua"]),
    ("cpp", ["CMakeLists.txt", "*.vcxproj"]), ("python", ["pyproject.toml", "requirements.txt", "*.py"]),
]


class HostError(Exception):
    """What went wrong, in plain words, and what to try."""

    def __init__(self, error: str, attempt: str, code: str | None = None, **more):
        super().__init__(error)
        self.answer = {"ok": False, "error": error, "try": attempt, "code": code, **more}


@dataclass(frozen=True)
class Waits:
    """Every wait, in seconds. Tests shorten them."""

    register: float = 5  # one try to connect
    window: float = 2  # look for the game's window
    ask: float = 15  # after open, for the page to ask /connect
    start: float = 30  # for the project's own start command to answer
    left: float = 15  # a start command that ended well may have left a server behind, which still has to come up
    join: float = 60  # open with no address, for a game that somebody starts by hand
    back: float = 15  # for a page to come back after it reloads itself
    late: float = 3  # a command waits this long for a page that is on its way. An idle page asks every 2 s
    call: float = 1  # one call to the game
    look: float = 5  # a read that a person asked for. Nothing plays meanwhile, so it may take longer
    reset: float = 15  # a new level may take this long to load
    front: float = 3  # for the game's window to come to the front, before real keys
    behind: float = 0.5  # a click in our own window may cover the game this long. After it, a run with real keys stops
    still: float = 5  # the game's clock has not moved for this long, so say so
    quiet: float = 10  # no rule acted for this long, so the attempt says so
    stuck: float = 20  # the player got nowhere for this long, so the attempt says so
    idle: float = 1  # check watches the game do nothing for this long
    rule: float = 1  # a rule that takes longer is stuck
    writing: float = 3  # a half written save may be finished in this time
    again: float = 1.5  # keep trying: from a loss to the next attempt
    ending: float = 6  # keep trying: from a win to the next attempt
    answer: float = 100  # run answers "running" after this long
    settle: float = 1  # test watch: no file changed for this long, so a save of ten files is one round


# The library's key names. It also takes any single character.
KEYS = ("left right up down space enter escape esc shift tab backspace delete ctrl control alt").split()


def data_of(folder: Path, home: Path) -> Path:
    """What the host keeps for this project, in its own folder."""
    return home / hashlib.sha256(str(folder).lower().encode()).hexdigest()[:16]


def own_host(folder: Path, home: Path) -> Path:
    """Where the host that serves this project alone says how to reach it. There is one while another project's game was open first."""
    return data_of(folder, home) / "host"


class Project:
    def __init__(self, folder: Path, home: Path):
        self.folder, self.home = folder, home
        self.data = data_of(folder, home)
        self.data.mkdir(parents=True, exist_ok=True)

    def config(self) -> dict:
        """taketurn.json, read again each time, so a change needs no restart."""
        file = self.folder / "taketurn.json"
        if not file.is_file():
            return {}
        try:
            found = json.loads(file.read_text(encoding="utf-8-sig"))
        except ValueError as error:
            raise HostError(f"taketurn.json has a mistake: {error}", "fix it, then run this again") from None
        if not isinstance(found, dict):
            raise HostError("taketurn.json has a mistake: it must be an object", "fix it, then run this again")
        check_keys(found.get("keys", {}))
        rate = found.get("rate", 60)
        if isinstance(rate, bool) or not isinstance(rate, int | float) or not 1 <= rate <= 1000:
            raise HostError("taketurn.json has a mistake: rate is how often a second your game's state changes, such as 60",
                            "fix it, then run this again")
        wait = found.get("wait", 15)
        if isinstance(wait, bool) or not isinstance(wait, int | float) or not 1 <= wait <= 90:
            raise HostError("taketurn.json has a mistake: wait is how many seconds your game may take to load, from 1 to 90",
                            "fix it, then run this again")
        if found.get("mode", "script") not in ("script", "live"):
            raise HostError('taketurn.json has a mistake: mode is "script" or "live"', "fix it, then run this again")
        if found.get("link", "socket") not in ("socket", "field"):
            raise HostError('taketurn.json has a mistake: link is "socket", or "field" for a game that cannot open a socket',
                            "fix it, then run this again")
        if found.get("account", "player") not in ("player", "agent"):
            raise HostError('taketurn.json has a mistake: account is "player", or "agent" for an account of the agent\'s own',
                            "fix it, then run this again")
        args = found.get("args", [])
        if not isinstance(args, list) or not all(isinstance(one, str) for one in args):
            raise HostError('taketurn.json has a mistake: args is a list of words, such as ["--path", "."]',
                            "fix it, then run this again")
        return found

    def allow(self, origin: str) -> None:
        """Let a public address connect."""
        parts = urlsplit(origin)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.path.strip("/") or parts.query:
            raise HostError(f"{origin} is not an address like https://example.com.",
                            "taketurn-host allow https://example.com")
        config, origin = self.config(), f"{parts.scheme}://{parts.netloc}".lower()
        if origin not in (there := config.get("allowOrigins", [])):
            config["allowOrigins"] = [*there, origin]
            (self.folder / "taketurn.json").write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")


def by_field(config: dict, what: str) -> None:
    """Refuse what opens windows of its own, where a game with no socket cannot be reached."""
    if config.get("link") == "field":
        raise HostError(f"{what} needs a game that can open a socket, and this one is played through a text field.", "taketurn-host run")


def check_keys(keys: dict) -> None:
    """Refuse a key the library cannot press, before a fight needs it."""
    try:
        used = [key for how in keys.values()
                for key in ([how["button"]] if "button" in how else [k for pair in how["axes"].values() for k in pair])]
        if any(len(pair) != 2 for how in keys.values() for pair in how.get("axes", {}).values()):
            raise ValueError
        holds = [how.get("hold", False) for how in keys.values()]
        if any(not isinstance(hold, bool) and not 0 < hold <= 60 for hold in holds):
            raise HostError("taketurn.json has a mistake: hold is true, or the seconds a button stays down, such as 0.2",
                            "see https://taketurn.favur.dev/docs/acts.md")
    except (AttributeError, KeyError, TypeError, ValueError):
        raise HostError("taketurn.json has a mistake: each action in keys needs a button, or axes with two keys each",
                        "see https://taketurn.favur.dev/docs/acts.md") from None
    for key in used:
        if key not in KEYS and not (isinstance(key, str) and len(key) == 1 and key.isprintable() and key != " "):
            raise HostError(f'TakeTurn has no key named "{key}".',
                            "a key name from https://taketurn.favur.dev/docs/acts.md")


def add_endpoint(folder: Path, kind: str | None = None) -> dict:
    """Copy the endpoint file for this kind of game into it. Answers the kind, and where each file went."""
    if not folder.is_dir():
        raise HostError(f"There is no folder {folder}.", "taketurn-host add-endpoint <the game's folder>")
    kind = kind or kind_of(folder)
    files, to = ENDPOINTS[kind]
    if (folder / "tsconfig.json").is_file():
        files = files + [one for file in files for one in TYPES.get(file, [])]
    if to == "src?":
        to = "src" if (folder / "src").is_dir() else ""
    if "*" in to:  # Unreal keeps a game's code in a folder with the game's name
        name = next(folder.glob("*.uproject"), folder).stem
        to = to.replace("*", name)
    # Inside the installed package, or beside us in the repository
    here = Path(__file__).parent
    home = next(one for one in (here / "endpoints", here.parents[2] / "endpoint") if one.is_dir())
    copies = [(home / file, folder / to / Path(file).name) for file in files]
    for _, copy in copies:
        if copy.is_file() and "TakeTurn endpoint" not in copy.read_text(encoding="utf-8", errors="replace").partition("\n")[0]:
            raise HostError(f"{copy} is there already, and it is not ours.", "move it, then run this again")
    for file, copy in copies:
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes(file.read_bytes())
    return {"for": kind, "added": [copy.relative_to(folder).as_posix() for _, copy in copies]}


def endpoint_in(folder: Path) -> str | None:
    """Where a page's game keeps taketurn-endpoint.js, when it has one. Built and installed files do not count."""
    for looked, (at, folders, files) in enumerate(os.walk(folder)):
        if "taketurn-endpoint.js" in files:
            return (Path(at) / "taketurn-endpoint.js").relative_to(folder).as_posix()
        if looked > 2000:  # a very large project: do not keep a person waiting
            return None
        folders[:] = [one for one in folders if one[0] != "." and one not in ("node_modules", "dist", "build", "target")]
    return None


def kind_of(folder: Path) -> str:
    """What the game is made with, from the files in its folder. A page is the most common, so it is also the guess."""
    return next((kind for kind, marks in MARKS if any(any(folder.glob(mark)) for mark in marks)), "web")


def project_folder(start: Path) -> Path:
    """The nearest folder that holds taketurn.json, or the one we are in."""
    start = start.resolve()
    return next((folder for folder in (start, *start.parents) if (folder / "taketurn.json").is_file()), start)
