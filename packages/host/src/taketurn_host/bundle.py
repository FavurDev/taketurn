"""One attempt in one file, and playing that file anywhere: https://taketurn.favur.dev/docs/howto.md.

A .ttrun file is a ZIP. Its first entry, ttrun.json, lists every other entry with its hash. `play` checks them all, unpacks
the file into the host's own folder as a small project, and serves the game inside it from this computer to this computer.
The script in a file is text to read: Relive shows its rules with `script.titles`, and nothing ever runs it.
"""

import hashlib
import json
import platform
import shutil
import socket
import subprocess
import sys
import time
import zipfile
from functools import partial
from http.server import SimpleHTTPRequestHandler
from pathlib import Path, PurePosixPath

from taketurn_host import __version__, system
from taketurn_host.attempts import NO_RECORDING, Shelf
from taketurn_host.project import HostError

LARGEST = 200_000_000  # bytes, for the build
UNPACKED = 1_000_000_000  # and for all that a file may unpack to
FIXED = ("attempt.json", "tape.json", "log.jsonl", "keys.json", "poster.png")


def pack(folder: Path, config: dict, n: int | None = None, out: str | None = None) -> dict:
    """Write <game>-<n>.ttrun. Without a number: the last attempt that crashed, or else the last one."""
    shelf = Shelf(folder)
    if n is None:
        n = next((one["n"] for one in reversed(shelf.list()) if one["result"] == "crashed"), None) or shelf.last().get("n")
    record, tape = (shelf.read(n), shelf.tape(n)) if n else (None, None)
    if record and not tape:
        raise HostError(f"Attempt {n} has no recording.", NO_RECORDING)
    if not record:
        raise HostError(f"There is no recording of attempt {n}." if n else "There is no attempt to pack yet.",
                        "taketurn-host attempts" if n else "taketurn-host run")
    built = build(folder, config)
    entries: dict[str, bytes | Path] = {
        "attempt.json": _json(record), "tape.json": _json(tape),
        "log.jsonl": shelf.attempts / f"{n}.log.jsonl", "poster.png": shelf.attempts / f"{n}.png",
        "keys.json": _json({key: config[key] for key in ("keys", "display") if key in config}),  # nothing else of that file
        **{f"script/{version}.py": shelf.versions / f"{version}.py" for version in record.get("versions") or []},
        **{f"build/{file.relative_to(built).as_posix()}": file for file in sorted(built.rglob("*")) if file.is_file()}}
    entries = {name: what for name, what in entries.items() if isinstance(what, bytes) or what.is_file()}
    game = str(tape.get("game") or config.get("name") or folder.name)
    crash = record.get("crash")
    about = {"ttrun": 1, "game": game, "name": config.get("name") or game, "build": tape.get("build"), "attempt": n,
             "seed": record.get("seed"), "level": record.get("level"), "address": record.get("address") or "",
             "result": record.get("result"), **({"crash": crash} if crash else {}),
             "steps": tape.get("steps"), "hash": record.get("hash"), "acts": (record.get("acts") or [None])[-1],
             "made": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
             "with": {"taketurn-host": __version__, "os": f"{platform.system()} {platform.release()}"},
             "carried": {"how": "inside", "entry": "index.html"},
             "files": {name: f"sha256:{hashlib.sha256(_bytes(what)).hexdigest()}" for name, what in entries.items()}}
    plain = "".join(one if one.isalnum() or one in "-_" else "-" for one in game.lower())
    file = Path(out).resolve() if out else folder / f"{plain}-{n}.ttrun"
    file.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(file, "w", zipfile.ZIP_DEFLATED) as zipped:
        zipped.writestr("ttrun.json", json.dumps(about, indent=1))
        for name, what in entries.items():
            zipped.writestr(name, _bytes(what))
    return {"file": str(file), "name": file.name, "bytes": file.stat().st_size, "attempt": n, "steps": tape.get("steps"),
            "result": record.get("result"), "killedBy": record.get("killedBy"), "crash": crash, "hash": record.get("hash")}


def build(folder: Path, config: dict) -> Path:
    """The game, built with the project's own command, so the same game travels with the run."""
    how = config.get("build")
    if not isinstance(how, dict) or not how.get("out"):
        raise HostError("I do not know how this game is built.",
                        'add "build": {"command": "npm run build", "out": "dist"} to taketurn.json')
    if how.get("command"):
        done = subprocess.run(how["command"], shell=True, cwd=folder, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        if done.returncode:
            last = "\n".join((done.stderr or done.stdout).strip().splitlines()[-3:])
            raise HostError(f"The build failed: {last}", how["command"])
    out = (folder / how["out"]).resolve()
    if not (out / "index.html").is_file():
        raise HostError(f"The build left no index.html in {how['out']}.", 'set "out" in "build", in taketurn.json')
    size = sum(file.stat().st_size for file in out.rglob("*") if file.is_file())
    if size > LARGEST:
        raise HostError(f"The build is {size / 1e6:.0f} MB. A file may carry {LARGEST // 10 ** 6} MB.",
                        "leave large files out of the build")
    return out


def unpack(file: Path, home: Path | None = None) -> tuple[Path, dict]:
    """Check every byte of a file, then make a project of it in the host's folder. Answers that folder and the manifest."""
    damaged = partial(HostError, attempt="ask for the file again")
    if not file.is_file():
        raise HostError(f"There is no file {file}.", "taketurn-host play <file>")
    try:
        with zipfile.ZipFile(file) as zipped:
            if sum(one.file_size for one in zipped.infolist()) > UNPACKED:
                raise damaged(f"{file.name} unpacks to more than a gigabyte.")
            about, names = json.loads(zipped.read("ttrun.json")), zipped.namelist()
            files = about["files"]
            if about["ttrun"] != 1:
                raise HostError(f"{file.name} was made by a newer taketurn-host.", "update taketurn-host")
            odd = [name for name in {*names, *files} if name != "ttrun.json" and not (name in files and _allowed(name))]
            if odd or len(names) != len(set(names)):
                raise damaged(f"{file.name} is damaged: {sorted(odd)[0] if odd else 'an entry'} does not belong in it.")
            read = {}
            for name, saved in files.items():
                read[name] = zipped.read(name) if name in names else b""
                if saved != f"sha256:{hashlib.sha256(read[name]).hexdigest()}":
                    raise damaged(f"{file.name} is damaged: {name} does not match.")
            record, keys, n = json.loads(read["attempt.json"]), json.loads(read["keys.json"]), int(about["attempt"])
            tape, address = json.loads(read["tape.json"]), str(about["address"])
            if address and not address.startswith("?"):
                raise damaged(f"{file.name} is damaged: {address} is not part of an address.")
    except (zipfile.BadZipFile, KeyError, TypeError, ValueError, AttributeError, OSError, EOFError) as error:
        raise damaged(f"{file.name} is damaged: {str(error) or type(error).__name__}") from None

    folder = (home or system.data_folder()) / "played" / hashlib.sha256(file.read_bytes()).hexdigest()[:12]
    shutil.rmtree(folder, ignore_errors=True)
    shelf = Shelf(folder)
    shelf.open()
    shelf.write(n, ".json", record)
    shelf.write(n, ".tape.json", tape)
    where = {"log.jsonl": shelf.attempts / f"{n}.log.jsonl", "poster.png": shelf.attempts / f"{n}.png"}
    for name, what in read.items():
        first, _, rest = name.partition("/")
        to = where.get(name) or (shelf.versions / rest if first == "script" else folder / name if first == "build" else None)
        if to:
            to.parent.mkdir(parents=True, exist_ok=True)
            to.write_bytes(what)
    port = _free_port()
    (folder / "taketurn.json").write_text(json.dumps({
        "name": str(about["name"]), "played": file.name, "url": f"http://127.0.0.1:{port}/{address}",
        "start": [sys.executable, "-m", "taketurn_host.bundle", str(folder / "build"), str(port)],
        **{key: keys[key] for key in ("keys", "display") if key in keys}}, indent=2), encoding="utf-8")
    return folder, about


def ending(about: dict, now: dict, crash: dict | None) -> dict:
    """How the run ended here, beside how it ended there."""
    was = about.get("crash")
    if not about.get("hash"):  # it was stopped by hand, so the game gave no hash then
        return {"attempt": about["attempt"], "game": about["name"], "result": about["result"], "same": None,
                "hash": now["hash"], "was": None, "crash": crash, "wasCrash": was, "madeWith": about.get("with")}
    same = now["hash"] == about["hash"] and (
        not was or bool(crash) and (crash.get("step"), crash.get("message")) == (was.get("step"), was.get("message")))
    return {"attempt": about["attempt"], "game": about["name"], "result": about["result"], "same": same,
            "hash": now["hash"], "was": about["hash"], "crash": crash, "wasCrash": was, "madeWith": about.get("with")}


def _allowed(name: str) -> bool:
    """An entry that may be in a file. Its path stays inside the folder it is unpacked to."""
    parts = PurePosixPath(name).parts
    if "\\" in name or ":" in name or name != "/".join(parts) or not {"..", ".", "/"}.isdisjoint(parts):
        return False
    return name in FIXED or parts[0] == "build" and len(parts) > 1 or (
        parts[0] == "script" and len(parts) == 2 and parts[1].removesuffix(".py").isdecimal() and name.endswith(".py"))


def _json(what: dict) -> bytes:
    return json.dumps(what).encode()


def _bytes(what: bytes | Path) -> bytes:
    return what if isinstance(what, bytes) else what.read_bytes()


def _free_port() -> int:
    with socket.socket() as one:
        one.bind(("127.0.0.1", 0))
        return one.getsockname()[1]


class Files(SimpleHTTPRequestHandler):
    """A built game. The types are ours: a Windows PC may call a .js file plain text, and Chrome refuses to run that."""

    extensions_map = {".html": "text/html", ".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css",
                      ".json": "application/json", ".wasm": "application/wasm", ".svg": "image/svg+xml", ".png": "image/png",
                      ".jpg": "image/jpeg", ".webp": "image/webp", ".woff2": "font/woff2", ".mp3": "audio/mpeg",
                      ".ogg": "audio/ogg", ".wav": "audio/wav", "": "application/octet-stream"}

    def log_message(self, *_) -> None:
        pass


if __name__ == "__main__":
    system.LocalServer(("127.0.0.1", int(sys.argv[2])), partial(Files, directory=sys.argv[1])).serve_forever()
