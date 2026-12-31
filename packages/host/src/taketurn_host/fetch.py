"""TakeTurn's own window for Linux and macOS. It brings a whole browser along, which is more than PyPI takes for one file. So it is a file
of its own at the release on GitHub, and `taketurn-host browser webview` gets it once.

native/downloads.json in this package names that file and its SHA-256, and nothing with another one is ever unpacked. A folder that is
there was unpacked to its end.
"""

import hashlib
import json
import os
import platform
import shutil
import tarfile
import tempfile
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path

from taketurn_host import system
from taketurn_host.project import HostError

LIST = Path(__file__).parent / "native" / "downloads.json"
AGAIN = "taketurn-host browser webview"
SLOW = 30  # seconds without a byte


def kind() -> str:
    """This computer, as downloads.json names it: linux-x64, macos-arm64."""
    chip = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64"}.get(name := platform.machine().lower(), name)
    return f"{'windows' if system.WINDOWS else 'macos' if system.MAC else 'linux'}-{chip}"


def its() -> dict | None:
    """The file for this computer: its address, SHA-256 and size. None when this copy of the host names none."""
    try:
        found = json.loads(LIST.read_text(encoding="utf-8"))
        return {"url": found["from"] + found[kind()]["file"], **found[kind()]}
    except (OSError, ValueError, KeyError):
        return None


def place() -> Path | None:
    """The folder that has the window, or gets it. Its name is the checksum, so a new version never mixes with an old one."""
    file = its()
    return system.data_folder() / "own" / file["sha256"][:16] if file else None


def none() -> HostError:
    return HostError(f"TakeTurn's own window does not come for this computer ({kind()}) with this copy of taketurn-host.",
                     "build it: packages/host/native/README.md in the TakeTurn repository")


def get(given: Path | None = None, say: Callable[[str], None] = lambda text: None) -> Path:
    """Get the window, unless it is here. given: the same file, when somebody got it another way."""
    file, to = its(), place()
    if not file:
        raise none()
    if to.is_dir():
        return to
    home, size = to.parent, file["size"]
    home.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=home, prefix="new-", ignore_cleanup_errors=True) as work:
        try:
            if given:
                packed = given
            else:
                packed = Path(work) / "window.tar.xz"
                say(f"Getting TakeTurn's own window, {size / 1e6:.0f} MB, from {file['url']}")
                _load(file["url"], packed, size, say)
            with packed.open("rb") as data:
                found = hashlib.file_digest(data, "sha256").hexdigest()
            if found != file["sha256"]:
                raise HostError("That file is not the window that belongs to this version of taketurn-host, so I did not open it.",
                                f"{AGAIN}, once more. If it stays so: pip install --upgrade taketurn-host")
            say("Unpacking it")
            out = Path(work) / "out"
            with tarfile.open(packed) as archive:
                archive.extractall(out, filter="data")
            if not to.is_dir():
                out.rename(to)
        except (OSError, tarfile.TarError) as error:
            if to.is_dir():  # another terminal was faster
                return to
            raise HostError(f"I could not get TakeTurn's own window: {error}.", f"look at the internet connection and the room on the disk, then {AGAIN}") from None
    for old in home.iterdir():
        if old != to and len(old.name) == 16:  # of the version before
            shutil.rmtree(old, ignore_errors=True)
    return to


def _load(url: str, to: Path, size: int, say: Callable[[str], None]) -> None:
    have, told = 0, time.monotonic()
    with urllib.request.urlopen(url, timeout=SLOW) as answer, to.open("wb") as out:
        while data := answer.read(1 << 18):
            have += len(data)
            if have > size:
                break  # the checksum says no
            out.write(data)
            if time.monotonic() - told > 5:
                told = time.monotonic()
                say(f"{100 * have // size}%")


def sandbox(program: Path) -> str:
    """The one line that lets a Linux lock pages in, when its kernel allows that to known programs only."""
    helper = os.path.join(program.parent, "chrome-sandbox")
    return f"sudo chown root '{helper}' && sudo chmod 4755 '{helper}'"
