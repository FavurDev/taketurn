"""Packs TakeTurn's own window for Linux or macOS: python tools/pack_window.py <kind> <folder with the build> <CEF's folder> <out>

It writes taketurn-window-<version>-<kind>.tar.xz, and <kind>.json with its SHA-256 and size. python tools/pack_window.py list <out> makes
downloads.json of those, which hatch_build.py puts into the host's wheel.
"""

import hashlib
import json
import sys
import tarfile
import tomllib
from pathlib import Path

VERSION = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
FROM = f"https://github.com/FavurDev/taketurn/releases/download/v{VERSION}/"
KINDS = "linux-x64", "macos-arm64", "macos-x64"
PROGRAM = {"linux": "taketurn-window", "macos": "TakeTurn.app/Contents/MacOS/taketurn-window"}
TRIAL = b"devtools"  # a word that only the build for tests knows


def pack(kind: str, build: Path, cef: Path, out: Path) -> Path:
    program = build / PROGRAM[kind.partition("-")[0]]
    if TRIAL in program.read_bytes():
        raise SystemExit(f"{program} is the build for tests, which must never go out")
    out.mkdir(parents=True, exist_ok=True)
    file = out / f"taketurn-window-{VERSION}-{kind}.tar.xz"

    def plain(one: tarfile.TarInfo) -> tarfile.TarInfo:
        one.uid = one.gid = one.mtime = 0
        one.uname = one.gname = ""
        return one

    # The build for Linux links to the browser's files, and a bundle for a Mac has them. In the archive all are files
    with tarfile.open(file, "w:xz", dereference=kind.startswith("linux"), preset=6) as archive:
        for one in sorted(build.iterdir()):
            archive.add(one, one.name, filter=plain)
        for name in ("LICENSE.txt", "CREDITS.html"):  # of the browser, and of all that is in it
            archive.add(cef / name, name, filter=plain)
    with file.open("rb") as data:
        about = {"file": file.name, "sha256": hashlib.file_digest(data, "sha256").hexdigest(), "size": file.stat().st_size}
    (out / f"{kind}.json").write_text(json.dumps(about, indent=2) + "\n", encoding="utf-8")
    print(f"{file.name}: {about['size'] / 1e6:.0f} MB, {about['sha256']}")
    return file


def make_list(out: Path) -> None:
    whole = {"from": FROM, **{kind: json.loads((out / f"{kind}.json").read_text(encoding="utf-8")) for kind in KINDS}}
    for kind in KINDS:
        file = out / whole[kind]["file"]
        with file.open("rb") as data:
            if hashlib.file_digest(data, "sha256").hexdigest() != whole[kind]["sha256"] or file.stat().st_size != whole[kind]["size"]:
                raise SystemExit(f"{file.name} is not the file that {kind}.json names")
    (out / "downloads.json").write_text(json.dumps(whole, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    if sys.argv[1] == "list":
        make_list(Path(sys.argv[2]))
    else:
        pack(sys.argv[1], *map(Path, sys.argv[2:5]))
