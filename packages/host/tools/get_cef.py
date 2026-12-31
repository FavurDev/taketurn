"""Gets the browser that native/cef is built with, for this computer: python tools/get_cef.py <folder>

native/cef/cef.lock names the file and its SHA-256. The folder then has what CMake wants as CEF_ROOT. A folder that has it already is left as it is.
"""

import hashlib
import platform
import sys
import tarfile
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

LOCK = Path(__file__).parents[1] / "native" / "cef" / "cef.lock"


def main(to: Path) -> None:
    lock = {line.split()[0]: line.split()[1:] for line in LOCK.read_text(encoding="utf-8").splitlines()}
    chip = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64"}.get(platform.machine().lower(), platform.machine().lower())
    name, wanted = lock[f"{'macos' if sys.platform == 'darwin' else 'linux'}-{chip}"]
    if (to / "cmake").is_dir():
        return print(f"{to} has it already")
    to.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=to.parent) as work:
        packed = Path(work) / "cef.tar.xz"
        with urllib.request.urlopen(lock["from"][0] + urllib.parse.quote(name), timeout=60) as answer, packed.open("wb") as out:
            while data := answer.read(1 << 20):
                out.write(data)
        with packed.open("rb") as data:
            found = hashlib.file_digest(data, "sha256").hexdigest()
        if found != wanted:
            raise SystemExit(f"{name} has the SHA-256 {found}, and cef.lock names {wanted}")
        with tarfile.open(packed) as archive:
            archive.extractall(Path(work) / "out", filter="data")
        next((Path(work) / "out").iterdir()).rename(to)
    print(f"{name} is in {to}")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
