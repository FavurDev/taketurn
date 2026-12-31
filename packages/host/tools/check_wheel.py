"""Checks a built taketurn-host: python tools/check_wheel.py dist

The wheel takes files from outside src/: the endpoint files, the brand's files and the fonts. A build that
leaves one out still installs, and then fails in a game. So this names each one and fails when it is missing.
It also holds the wheel to the library beside it: the same version, and a dependency on exactly that one.
When the source archive is there too, it may hold only what a build needs.

Beside the wheel for every system there may be one for Windows on x64. It has the program of TakeTurn's own window, in the build that
we ship and not in the one for tests, and else the very same files. With --windows it has to be there.

Both may have the list of the windows for Linux and macOS, with a checksum for each. With --downloads they must.
"""

import json
import re
import sys
import tarfile
import tomllib
import zipfile
from pathlib import Path

ENDPOINTS = ("construct/taketurn.js", "cpp/taketurn.hpp", "csharp/TakeTurnEndpoint.cs", "gamemaker/taketurn.gml",
             "gdevelop/taketurn.js", "go/taketurn.go", "godot/taketurn_endpoint.gd", "java/TakeTurnEndpoint.java",
             "lua/taketurn.lua", "python/taketurn_endpoint.py", "rpgmaker/TakeTurn.js", "rust/taketurn.rs",
             "taketurn-endpoint.d.ts", "taketurn-endpoint.js", "taketurn-field.d.ts", "taketurn-field.js", "taketurn-helpers.d.ts",
             "taketurn-helpers.js", "taketurn-platform.js", "unity/TakeTurnUnity.cs",
             "unreal/TakeTurnSubsystem.cpp", "unreal/TakeTurnSubsystem.h")
WINDOW = ("index.html", "window.js", "window.css", "tokens.css", "wordmark.svg", "favicon.svg", "mark.svg",
          "archivo.woff2", "archivo-license.txt", "jetbrains-mono.woff2", "jetbrains-mono-license.txt")
SOURCE = ("src/taketurn_host/", "assets/", "endpoint/")
ABOUT = {"pyproject.toml", "hatch_build.py", "README.md", "LICENSE", "PKG-INFO", ".gitignore"}  # hatchling adds .gitignore
PROGRAM = ("Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll", "TakeTurnWindow.exe", "TakeTurnWindow.exe.config",
           "WebView2-LICENSE.txt", "WebView2-NOTICE.txt", "WebView2Loader.dll")
TRIAL = "devtools".encode("utf-16-le")  # a word that only the build for tests knows
DOWNLOADS = "taketurn_host/native/downloads.json"
KINDS = "linux-x64", "macos-arm64", "macos-x64"
LIBRARY = Path(__file__).resolve().parents[3] / "pyproject.toml"


def program(plain: Path, windows: Path) -> list[str]:
    """What is wrong with the wheel for Windows, next to the plain one."""
    with zipfile.ZipFile(plain) as one, zipfile.ZipFile(windows) as two:
        ours = {name: two.getinfo(name).CRC for name in two.namelist() if ".dist-info/" not in name}
        same = {name: one.getinfo(name).CRC for name in one.namelist() if ".dist-info/" not in name}
        its = {f"taketurn_host/native/{name}" for name in PROGRAM}
        wrong = [f"missing: {name}" for name in sorted(its - ours.keys())]
        wrong += [f"holds {name}, and the plain wheel does not" for name in sorted(ours.keys() - same.keys() - its)]
        wrong += [f"{name} is not as in the plain wheel" for name in sorted(same) if ours.get(name) != same[name]]
        if "taketurn_host/native/TakeTurnWindow.exe" in ours and TRIAL in two.read("taketurn_host/native/TakeTurnWindow.exe"):
            wrong.append("TakeTurnWindow.exe is the build for tests, which must never go out")
    return wrong


def listed(text: bytes, version: str) -> list[str]:
    """What is wrong with the list of the windows for Linux and macOS."""
    known = json.loads(text)
    wrong = [] if known.get("from") == f"https://github.com/FavurDev/taketurn/releases/download/v{version}/" else [f"{DOWNLOADS} is not for v{version}"]
    for kind in KINDS:
        one = known.get(kind, {})
        if one.get("file") != f"taketurn-window-{version}-{kind}.tar.xz" or not re.fullmatch("[0-9a-f]{64}", one.get("sha256", "")) or not one.get("size", 0) > 0:
            wrong.append(f"{DOWNLOADS} has no whole entry for {kind}")
    return wrong


def main(folder: str, needs_windows: bool = False, needs_downloads: bool = False) -> int:
    wheels = sorted(Path(folder).glob("taketurn_host-*-py3-none-any.whl"))
    others = [one for one in sorted(Path(folder).glob("taketurn_host-*.whl")) if one not in wheels]
    if len(wheels) != 1 or len(others) > 1 or needs_windows and not others or any(not one.name.endswith("-py3-none-win_amd64.whl") for one in others):
        print(f"expected one taketurn_host wheel for every system in {folder}, and {'one' if needs_windows else 'at most one'} for Windows, "
              f"found {[one.name for one in wheels + others]}")
        return 1
    version = tomllib.loads(LIBRARY.read_text(encoding="utf-8"))["project"]["version"]
    with zipfile.ZipFile(wheels[0]) as wheel:
        names = set(wheel.namelist())
        about = wheel.read(next(name for name in names if name.endswith(".dist-info/METADATA"))).decode("utf-8").splitlines()
        downloads = wheel.read(DOWNLOADS) if DOWNLOADS in names else None
    wanted = [f"taketurn_host/endpoints/{name}" for name in ENDPOINTS] + [f"taketurn_host/window/{name}" for name in WINDOW]
    wrong = [f"missing: {name}" for name in wanted if name not in names]
    if not any(name.endswith(".dist-info/licenses/LICENSE") for name in names):
        wrong.append("missing: the LICENSE file")
    if f"Version: {version}" not in about:
        wrong.append(f"its version is not the library's, {version}")
    if f"Requires-Dist: taketurn[mcp,ttic]=={version}" not in about:
        wrong.append(f"it does not depend on exactly taketurn[ttic,mcp]=={version}")
    for source in Path(folder).glob("taketurn_host-*.tar.gz"):
        with tarfile.open(source) as archive:
            held = [name.partition("/")[2] for name in archive.getnames()]
        wrong += [f"{source.name} holds {name}" for name in held if name not in ABOUT and not name.startswith(SOURCE)]
        wrong += [f"{source.name} is missing endpoint/{name}" for name in ENDPOINTS if f"endpoint/{name}" not in held]
    if downloads:
        wrong += listed(downloads, version)
    elif needs_downloads:
        wrong.append(f"missing: {DOWNLOADS}")
    for name in [one for one in names if one.startswith("taketurn_host/native/") and one != DOWNLOADS]:
        wrong.append(f"it holds {name}, which is for the wheel for Windows")
    bad = len(wrong)
    for windows in others:
        if not (more := program(wheels[0], windows)):
            print(f"{windows.name}: the same files, and TakeTurn's own window")
        for one in more:
            print(f"{windows.name}: {one}")
        bad += len(more)
    for one in wrong:
        print(f"{wheels[0].name}: {one}")
    if not wrong:
        print(f"{wheels[0].name}: {len(names)} files, and all {len(wanted)} bundled files are there")
    return 1 if bad else 0


if __name__ == "__main__":
    given = [one for one in sys.argv[1:] if not one.startswith("--")]
    sys.exit(main(given[0] if given else "dist", "--windows" in sys.argv, "--downloads" in sys.argv))
