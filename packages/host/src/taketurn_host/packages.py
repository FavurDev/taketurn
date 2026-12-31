"""A game's own package for the host: one ZIP that the game hands over. protocol/game-package.md has the file and the wire.

A package comes from a game, so nothing in it is trusted. To install one writes files and nothing else: no code is run or imported here.
The host reads its parts from the ZIP, whose SHA-256 it checks each time, and never from the unpacked copy, which is for people and agents.
"""

import base64
import binascii
import hashlib
import io
import json
import logging
import ntpath
import os
import re
import secrets
import shutil
import stat
import threading
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from taketurn.errors import TakeTurnError

from taketurn_host.guide import read_guide, read_mode, read_playbook, read_rules, read_turn
from taketurn_host.look import read_look, read_moments, read_panel
from taketurn_host.parts import BadPackage, text
from taketurn_host.preflight import read_lobby, read_requires
from taketurn_host.tools import read_tools

log = logging.getLogger("taketurn_host")

MANIFEST, ARCHIVE = "taketurn://package/v1/manifest", "taketurn://package/v1/archive"
ABOUT = "taketurn-package.json"  # at the root of the ZIP: what each part is
LIST_MS, MANIFEST_MS, ARCHIVE_MS = 1000, 3000, 5000  # the game loads its ZIP before it can answer the second
MOST_BYTES = 512 * 1024  # of the ZIP. As base64 it still fits in one message
MOST_FILES, MOST_UNPACKED, MOST_ABOUT = 256, 4 * 1024 * 1024, 64 * 1024
MOST_PATH, MOST_DEEP = 120, 8  # so a path fits on Windows, under the host's own folder
KEEP = 32  # packages. After that, the one that was used longest ago goes
PART = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.+-]*")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}")
PARTS = {"mode": read_mode, "rules": read_rules, "turn": read_turn, "guide": read_guide, "playbook": read_playbook,
         "look": read_look, "panel": read_panel, "moments": read_moments,
         "requires": read_requires, "lobby": read_lobby, "tools": read_tools}  # each part, and what checks it
SHA = re.compile(r"[0-9a-f]{64}")
_writing = threading.Lock()


@dataclass(frozen=True)
class Package:
    id: str
    name: str
    version: str
    sha256: str
    files: dict = field(repr=False)  # each path in the ZIP, with its bytes
    size: int = 0
    notes: tuple = ()  # what the host left out, and why
    parts: dict = field(default_factory=dict, repr=False)  # the rest of its first file, checked

    def says(self) -> dict:
        """What names it, for an answer."""
        return {"id": self.id, "name": self.name, "version": self.version, "sha256": self.sha256}

    def names(self) -> dict:
        """What names it in a saved run, with the rules that the game had."""
        return {"id": self.id, "version": self.version, "sha256": self.sha256, "rules": self.parts.get("rules")}


# The ZIP


def unpacked(data: bytes) -> dict[str, bytes]:
    """Every file in the ZIP. One path that could leave the folder, or that two systems would read in two ways, refuses all of it."""
    if not 0 < len(data) <= MOST_BYTES:
        raise BadPackage(f"The ZIP has {len(data):,} bytes, and {MOST_BYTES:,} is the most")
    files, seen, left = {}, {}, MOST_UNPACKED
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > MOST_FILES:
                raise BadPackage(f"The ZIP has {len(entries)} entries, and {MOST_FILES} is the most")
            for one in entries:
                parts = _parts(one.orig_filename, one.is_dir())
                for end in range(1, len(parts) + 1):
                    start = "/".join(parts[:end])
                    if seen.setdefault(start.lower(), start) != start:
                        raise BadPackage(f"{start} and {seen[start.lower()]} are one file on Windows")
                kind = stat.S_IFMT(one.external_attr >> 16)
                if kind not in (0, stat.S_IFDIR if one.is_dir() else stat.S_IFREG) or one.flag_bits & 1:
                    raise BadPackage(f"{'/'.join(parts)} is a link, or it has a password")
                if one.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    raise BadPackage(f"{'/'.join(parts)} is packed in a way I do not read. Use deflate")
                if one.is_dir():
                    continue
                if (path := "/".join(parts)) in files:
                    raise BadPackage(f"{path} is in the ZIP twice")
                with archive.open(one) as stream:  # what the ZIP says of a size may be wrong, so count what comes out
                    files[path] = stream.read(left + 1)
                if (left := left - len(files[path])) < 0:
                    raise BadPackage(f"The files are more than {MOST_UNPACKED:,} bytes when they are unpacked")
    except (zipfile.BadZipFile, zipfile.LargeZipFile, EOFError, NotImplementedError, OSError, RuntimeError, ValueError) as error:
        raise error if isinstance(error, BadPackage) else BadPackage(f"This is not a ZIP that I can read: {type(error).__name__}") from None
    if any("/".join(path.split("/")[:end]) in files for path in files for end in range(1, path.count("/") + 1)):
        raise BadPackage("One name in the ZIP is a file and a folder")
    return files


def _parts(name: str, folder: bool = False) -> list[str]:
    parts = (name.removesuffix("/") if folder else name).split("/")
    if len(name) > MOST_PATH or len(parts) > MOST_DEEP or not all(
            PART.fullmatch(one) and not one.endswith(".") and not ntpath.isreserved(one) for one in parts):
        raise BadPackage(f"{ascii(name[:60])} is not a path I take. Use letters, digits, _ . + - and /, {MOST_PATH} letters at most")
    return parts


def pack(folder: Path) -> bytes:
    """The ZIP of a folder. The same files make the same names in it, in the same order. Hidden files stay out."""
    if not (folder / ABOUT).is_file():
        raise BadPackage(f"There is no {ABOUT} in {folder}")
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for file in sorted(folder.rglob("*"), key=lambda one: one.relative_to(folder).as_posix()):
            path = file.relative_to(folder)
            if not file.is_file() or any(one.startswith(".") or one == "__pycache__" for one in path.parts):
                continue
            if not file.resolve().is_relative_to(folder.resolve()):
                raise BadPackage(f"{path.as_posix()} points out of the folder")
            entry = zipfile.ZipInfo("/".join(_parts(path.as_posix())), (1980, 1, 1, 0, 0, 0))
            entry.compress_type, entry.create_system, entry.external_attr = zipfile.ZIP_DEFLATED, 3, (stat.S_IFREG | 0o644) << 16
            archive.writestr(entry, file.read_bytes())
    unpacked(data := out.getvalue())
    return data


def read(data: bytes, named: dict | None = None) -> Package:
    """What a ZIP holds. A mistake in one part leaves that part out, and notes say so. A ZIP of files alone takes its name from the game's manifest."""
    files = unpacked(data)
    first = files.get(ABOUT)
    if first is None and named and "id" in named:
        first = json.dumps({"format": 1, "id": named["id"], "version": named.get("version")}).encode()
    if first is None:
        raise BadPackage(f"There is no {ABOUT} at the root of the ZIP")
    if len(first) > MOST_ABOUT:
        raise BadPackage(f"{ABOUT} has more than {MOST_ABOUT:,} bytes")
    try:
        about = json.loads(first.decode("utf-8-sig"))
    except (ValueError, RecursionError) as error:
        raise BadPackage(f"{ABOUT} has a mistake: {str(error)[:120]}") from None
    if not isinstance(about, dict) or about.get("format") != 1:
        raise BadPackage(f'{ABOUT} must be an object with "format": 1')
    for key in ("id", "version"):
        if not isinstance(about.get(key), str) or not NAME.fullmatch(about[key]):
            raise BadPackage(f"{key} must be 1 to 64 letters, digits, . _ + or -")
    parts, notes = {}, []
    for name, check in PARTS.items():
        try:
            if name in about:
                parts[name] = check(about[name], files)
        except BadPackage as error:
            notes.append(str(error))
    return Package(about["id"], text(about.get("name", about["id"]), 60, "name"), about["version"], hashlib.sha256(data).hexdigest(), files,
                   len(data), tuple(notes), parts)


# Where they are kept


class Store:
    """The packages on this computer, one folder for each SHA-256: archive.zip, and files/ to look at. All projects share them."""

    def __init__(self, home: Path):
        self.root = home / "packages"

    def folder(self, sha256: str) -> Path:
        return self.root / sha256[:20]  # short, for Windows. What is in it is checked whole

    def get(self, sha256: str) -> bytes | None:
        """The ZIP, if it is still the one it was."""
        file = self.folder(sha256) / "archive.zip"
        try:
            if file.stat().st_size > MOST_BYTES or hashlib.sha256(data := file.read_bytes()).hexdigest() != sha256:
                return None
            os.utime(file)  # used now
        except OSError:
            return None
        return data

    def put(self, data: bytes, package: Package) -> None:
        """Whole, or not at all: a folder of another name gets the files, and then its own name."""
        with _writing:
            if self.get(package.sha256):
                return
            self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
            to, new = self.folder(package.sha256), self.root / f"new-{secrets.token_hex(8)}"
            try:
                for path, inside in package.files.items():
                    file = new / "files" / path
                    file.parent.mkdir(parents=True, exist_ok=True)
                    file.write_bytes(inside)
                (new / "archive.zip").write_bytes(data)
                if to.exists():  # changed since, or half gone
                    shutil.rmtree(to)
                _rename(new, to)
            finally:
                shutil.rmtree(new, ignore_errors=True)
            self._tidy(to)

    def _tidy(self, new: Path) -> None:
        its = []
        for one in self.root.iterdir():
            try:
                its.append(((one / "archive.zip").stat().st_mtime, one))
            except OSError:
                continue
        for _, one in sorted(its)[:-KEEP]:
            if one != new:
                shutil.rmtree(one, ignore_errors=True)


def _rename(new: Path, to: Path) -> None:
    for wait in (0.05, 0.1, 0.2, 0.4, None):  # on Windows a virus scanner may still hold a file that was written just now
        try:
            return new.rename(to)
        except PermissionError:
            if wait is None:
                raise
            time.sleep(wait)


# Where they come from


def find(instrument, session: str, project, store: Store) -> tuple[Package | None, dict]:
    """The package of the game that connected just now, and how that went. Whatever goes wrong here, the game can still be played."""
    try:
        if place := project.config().get("package"):
            return _keep(_from_folder(project.folder, place), store, "taketurn.json")
        listed = _offered(instrument, session)
        return _keep(_from_game(instrument, session, listed, store), store, "game") if listed else (None, {"status": "none"})
    except BadPackage as error:
        why = str(error)
    except TakeTurnError as error:
        why = f"The game did not hand it over: {error.message[:200]}"
    except Exception as error:  # an odd ZIP or JSON breaks its reader in more ways than one list can name
        log.exception("package")
        why = f"I could not read it: {type(error).__name__}"
    log.warning("package: %s", why)
    return None, {"status": "failed", "error": why}


def _offered(instrument, session: str) -> list[str]:
    """The names of what the game shares. An endpoint that has never heard of this has nothing."""
    try:
        listed = [one.uri for one in instrument.list_resources(session, timeout_ms=LIST_MS)]
    except TakeTurnError as error:
        log.info("no resources: %s", error)
        return []
    return listed if MANIFEST in listed else []


def _from_game(instrument, session: str, listed: list[str], store: Store) -> tuple[bytes, str, dict]:
    if ARCHIVE not in listed:
        raise BadPackage("The game names a manifest and no archive")
    said = instrument.read(session, MANIFEST, timeout_ms=MANIFEST_MS).text
    try:
        manifest = json.loads(said) if len(said) <= 2048 else None
        size, sha256 = manifest["size"], manifest["sha256"]
        if type(size) is not int or not SHA.fullmatch(sha256):
            raise ValueError
    except (KeyError, RecursionError, TypeError, ValueError):
        raise BadPackage("The manifest must be a JSON object with size, in bytes, and sha256, 64 small letters and digits") from None
    if not 0 < size <= MOST_BYTES:
        raise BadPackage(f"The ZIP has {size:,} bytes, and {MOST_BYTES:,} is the most")
    if data := store.get(sha256):
        return data, "cached", manifest
    try:
        data = base64.b64decode(instrument.read(session, ARCHIVE, timeout_ms=ARCHIVE_MS).text, validate=True)
    except (binascii.Error, ValueError):
        raise BadPackage("The archive is not base64") from None
    if len(data) != size or hashlib.sha256(data).hexdigest() != sha256:
        raise BadPackage("The archive is not the one that the manifest names: its size or its SHA-256 differs")
    return data, "installed", manifest


def _from_folder(project: Path, place) -> tuple[bytes, str, None]:
    """A package that lies in the project: while its maker works on it, or for an engine whose endpoint has no resources."""
    where = project / place if isinstance(place, str) else None
    if where and where.is_dir():
        return pack(where), "installed", None
    if where and where.is_file() and where.stat().st_size <= MOST_BYTES:
        return where.read_bytes(), "installed", None
    raise BadPackage(f"package in taketurn.json must be a folder with a {ABOUT}, or its ZIP. I looked at {str(place)[:80]}")


def _keep(found: tuple[bytes, str, dict | None], store: Store, source: str) -> tuple[Package, dict]:
    data, status, named = found
    package = read(data, named)
    store.put(data, package)
    return package, told(package, status, source, store)


def told(package: Package, status: str, source: str, store: Store) -> dict:
    return {"status": status, **package.says(), "size": package.size, "from": source,
            "path": str(store.folder(package.sha256) / "files"), **({"tools": package.parts["tools"]["has"]} if "tools" in package.parts else {}),
            **({"notes": list(package.notes)} if package.notes else {})}
