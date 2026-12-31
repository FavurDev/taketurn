"""Takes the newest packages, and the newest browser for TakeTurn's own window on Linux and macOS.

    python -m tools.newest look [all | browser]   what there is to do today, as lines for GITHUB_OUTPUT
    python -m tools.newest browser                writes the newest build of CEF into cef.lock
    python -m tools.newest packages               raises the exact pins and the lowest `mcp`, and makes the three lock files anew
    python -m tools.newest make <all | browser> <folder>
                                                  does that and prepares the release (next_release.py). The folder then has the
                                                  change as a patch, and the words for a pull request

.github/workflows/updates.yml runs this. It needs the network, and nothing but Python for `look` and `browser`.

Which browser. CEF builds several lines of Chromium at once, and most of them are given up after two or three weeks. Neither the
highest version nor the newest date is right: a line that was given up can have the highest version, and an old one can get a late
build. So we follow the line that Chrome itself keeps safe for longest, its channel "Extended", and take the highest version of it
that is there for all three systems.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from tools import next_release

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "packages" / "host" / "native" / "cef" / "cef.lock"
ABOUT = ROOT / "packages" / "host" / "native" / "README.md"  # a table there names the build too
HOST = ROOT / "packages" / "host"
KINDS = {"linux-x64": "linux64", "macos-x64": "macosx64", "macos-arm64": "macosarm64"}

CEF = "https://cef-builds.spotifycdn.com/"
CHROME = "https://chromiumdash.appspot.com/fetch_releases?channel=Extended&platform=Windows&num=10&offset=0"
# The holes that attackers use, by the American agency for the safety of computers
ATTACKED = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"

FIRST = date(
    2027, 1, 18
)  # a Monday. The full run and a release are due then, and every second Monday after
BEFORE = timedelta(days=7)  # CEF builds a version of Chromium up to this long after Chrome has it


def due(today: date) -> bool:
    """Is today a Monday with a full run?"""
    return today >= FIRST and (today - FIRST).days % 14 == 0


def number(version: str) -> tuple[int, ...]:
    return tuple(map(int, re.findall(r"\d+", version.partition("+")[0])))


def read(address: str) -> Any:
    ask = urllib.request.Request(address, headers={"User-Agent": "taketurn-updates"})
    with urllib.request.urlopen(ask, timeout=60) as answer:
        return json.loads(answer.read())


def builds(index: dict[str, Any]) -> dict[str, dict[str, dict[str, Any]]]:
    """The stable builds that are there for all three systems: version -> system -> its file."""
    found: dict[str, dict[str, dict[str, Any]]] = {}
    for kind, theirs in KINDS.items():
        for one in index[theirs]["versions"]:
            files = [file for file in one["files"] if file["type"] == "minimal"]
            if one["channel"] == "stable" and files:
                found.setdefault(one["cef_version"], {})[kind] = files[0]
    return {version: files for version, files in found.items() if len(files) == len(KINDS)}


def newest(index: dict[str, Any], extended: list[dict[str, Any]], ours: str) -> str:
    """The build to take. `ours` when there is none that is newer."""
    lines = {number(one["version"])[0] for one in extended}
    fit = [one for one in builds(index) if number(one)[0] in lines and number(one) > number(ours)]
    return max(fit, key=number, default=ours)


def chromium(cef_version: str) -> str:
    return cef_version.rpartition("chromium-")[2]


def attacked(known: dict[str, Any], built: date) -> list[str]:
    """The holes in Chromium that attackers use, and that a browser built on that day may still have.

    The list does not say which version is safe. So this goes by the day a hole came onto it, and leaves out the ones with an old
    number: they were closed long ago, and only came onto the list late.
    """
    return sorted(
        one["cveID"]
        for one in known["vulnerabilities"]
        if "chromium" in one["product"].lower()
        and date.fromisoformat(one["dateAdded"]) >= built - BEFORE
        and int(one["cveID"].split("-")[1]) >= (built - BEFORE).year
    )


def lock() -> dict[str, list[str]]:
    lines = LOCK.read_text(encoding="utf-8").splitlines()
    return {line.split()[0]: line.split()[1:] for line in lines}


def whole_version() -> str:
    """Ours, as CEF writes it: 156.0.35+gee5e2fa+chromium-156.0.8078.149"""
    name = lock()["linux-x64"][0]
    return name.removeprefix("cef_binary_").partition("_linux64")[0]


def what(today: date, asked: str, newer: bool, holes: list[str]) -> str:
    """all: packages, browser and a release. browser: only that, and a release. say: tell that there is a newer one."""
    if asked:
        return asked
    if due(today):
        return "all"
    if newer and holes:
        return "browser"
    return "say" if newer and today.weekday() == 0 else "nothing"


def look(asked: str, today: date) -> dict[str, str]:
    index, ours = read(CEF + "index.json"), whole_version()
    theirs = newest(index, read(CHROME), ours)
    known = builds(index).get(ours)
    built = (
        date.fromisoformat(known["linux-x64"]["last_modified"][:10])
        if known
        else today - timedelta(60)
    )
    holes = attacked(read(ATTACKED), built)
    return {
        "do": what(today, asked, theirs != ours, holes),
        "ours": ours,
        "newest": theirs,
        "holes": " ".join(holes),
        "today": today.isoformat(),
    }


def fetch(file: dict[str, Any]) -> str:
    """Its SHA-256, after its SHA-1 was found to be the one that CEF names."""
    first, second = hashlib.sha1(), hashlib.sha256()
    with urllib.request.urlopen(CEF + urllib.parse.quote(file["name"]), timeout=60) as answer:
        while data := answer.read(1 << 20):
            first.update(data)
            second.update(data)
    if first.hexdigest() != file["sha1"]:
        raise SystemExit(f"{file['name']} is not the file that CEF's list names")
    return second.hexdigest()


def take_browser() -> str:
    """The version of Chromium that is new, or nothing."""
    index, ours = read(CEF + "index.json"), whole_version()
    theirs = newest(index, read(CHROME), ours)
    if theirs == ours:
        return ""
    files = builds(index)[theirs]
    short = theirs.partition("+")[0]
    with ThreadPoolExecutor() as side:  # some hundred megabytes each
        sums = list(side.map(lambda kind: fetch(files[kind]), KINDS))
    lines = [f"version {short}", f"from {CEF}"]
    lines += [
        f"{kind} {files[kind]['name']} {found}" for kind, found in zip(KINDS, sums, strict=True)
    ]
    LOCK.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    said, times = re.subn(
        r"\| [\d.]+, with Chromium [\d.]+ \|",
        f"| {short}, with Chromium {chromium(theirs)} |",
        ABOUT.read_text(encoding="utf-8"),
    )
    if times != 1:
        raise SystemExit(f"{ABOUT} names the browser {times} times, and not once")
    ABOUT.write_text(said, encoding="utf-8", newline="\n")
    return chromium(theirs)


def same_line(old: str, new: str) -> bool:
    """May we go from old to new without a look? As ^ in Poetry and npm: the first number that is not 0 stays."""
    before, after = number(old), number(new)
    leading = next((at for at, one in enumerate(before) if one), len(before) - 1)
    return after > before and after[: leading + 1] == before[: leading + 1]


def best(old: str, versions: list[str]) -> tuple[str, str]:
    """The newest version in the same line, and the newest one of all, for a note when that one is another line."""
    plain = [
        one for one in versions if re.fullmatch(r"\d+(\.\d+)+", one)
    ]  # no release for trying out
    fit = [one for one in plain if same_line(old, one)]
    return max(fit, key=number, default=old), max([old, *plain], key=number)


def on_pypi(name: str) -> list[str]:
    files = read(f"https://pypi.org/pypi/{name}/json")["releases"]
    return [one for one, held in files.items() if held and not all(file["yanked"] for file in held)]


def on_npm(name: str) -> list[str]:
    held = read(f"https://registry.npmjs.org/{urllib.parse.quote(name, safe='@')}")["versions"]
    return [one for one, about in held.items() if not about.get("deprecated")]


# file, what a pin in it looks like, and who knows the versions. For `mcp` it is the lowest version that
# we take, and not a pin. The build tools ([build-system]) go with the versions
# of Poetry and uv that the workflows name, so a person raises those.
PINS = (
    (
        ROOT / "pyproject.toml",
        r'(?m)^(?P<a>    "|)(?P<name>mcp)(?P<b>>=| = ">=)(?P<old>[\d.]+)(?=,<3\.0")',
        on_pypi,
    ),
    (
        ROOT / "src" / "taketurn" / "packaging.py",
        r'(?P<a>")(?P<name>mcp)(?P<b>>=)(?P<old>[\d.]+)(?=,<3\.0")',
        on_pypi,
    ),
    (
        HOST / "pyproject.toml",
        r'(?P<a>")(?P<name>aiohttp|watchfiles|pytest-rerunfailures|pytest|ruff)(?P<b>==)(?P<old>[\d.]+)(?=")',
        on_pypi,
    ),
    (
        ROOT / "packages" / "package.json",
        r'(?P<a>")(?P<name>vite|vitest)(?P<b>": ")(?P<old>[\d.]+)(?=")',
        on_npm,
    ),
)


SHIPPED = (
    "aiohttp",
    "mcp",
    "watchfiles",
)  # a player gets these with taketurn-host. The rest is for work on it


def raise_pins() -> tuple[dict[str, str], list[str]]:
    """The pins that went up, and a line for each newer one that a person has to look at first."""
    known: dict[str, tuple[str, str]] = {}
    up: dict[str, str] = {}
    left: list[str] = []
    for file, pattern, versions in PINS:

        def raised(pin: re.Match[str], versions: Any = versions) -> str:
            name, old = pin["name"], pin["old"]
            if name not in known:
                known[name] = best(old, versions(name))
                new, last = known[name]
                if new != old:
                    up[name] = new
                if last != new:
                    left.append(
                        f"{name} {last} is out. It may need changes here, so this keeps {new}"
                    )
            return f'{pin["a"]}{name}{pin["b"]}{known[name][0]}'

        text, times = re.subn(pattern, raised, file.read_text(encoding="utf-8"))
        if not times:
            raise SystemExit(f"{file} has none of the pins that this looks for")
        file.write_text(text, encoding="utf-8", newline="\n")
    return up, left


def take_packages() -> tuple[dict[str, str], list[str]]:
    up, left = raise_pins()
    npm = "npm.cmd" if sys.platform == "win32" else "npm"
    commands = (
        (["poetry", "lock", "--regenerate", "--no-interaction"], ROOT),
        (["uv", "lock", "--upgrade"], HOST),
        ([npm, "update", "--package-lock-only", "--no-audit", "--no-fund"], ROOT / "packages"),
    )
    running = [
        subprocess.Popen(command, cwd=where, stdout=sys.stderr) for command, where in commands
    ]
    if any([one.wait() for one in running]):
        raise SystemExit("A lock file could not be made anew")
    return up, left


def words(version: str, browser: str, up: dict[str, str], left: list[str], holes: str) -> str:
    """What the pull request says."""
    lines = []
    if holes:
        lines.append(
            f"**Attackers use a hole that this may close: {holes}.** Do not wait for the next Monday.\n"
        )
    if browser:
        lines.append(f"- TakeTurn's own window for Linux and macOS has Chromium {browser}.")
    if up:
        lines.append(
            f"- Newer: {', '.join(f'{name} {new}' for name, new in up.items())}, and what they need."
        )
    lines += [f"- {one}." for one in left]
    if version:
        lines.append(f"""
To release it as {version}, when the full run is green:

1. Read the changelog here, and merge.
2. `git fetch && git tag v{version} origin/main && git push origin v{version}`
3. The release runs everything once more, and then waits for your yes at `pypi`: docs/releasing.md.""")
    return (
        "\n".join(
            lines
            or ["Newer packages in the lock files. None of them goes out, so this is no release."]
        )
        + "\n"
    )


def git(*words: str) -> str:
    return subprocess.run(
        ["git", *words], cwd=ROOT, check=True, capture_output=True, text=True, encoding="utf-8"
    ).stdout


def make(asked: str, to: Path, holes: str, today: date) -> None:
    browser = take_browser()
    up, left = take_packages() if asked == "all" else ({}, [])
    new = []
    if browser:
        new.append(f"Security: TakeTurn's own window for Linux and macOS has Chromium {browser}.")
    if shipped := [f"{name} {up[name]}" for name in SHIPPED if name in up]:
        new.append(f"Security: `taketurn-host` takes newer packages: {', '.join(shipped)}.")
    version = ""
    if browser or asked == "all":
        version = next_release.release(None, today.isoformat(), new)
    git("add", "--all")
    to.mkdir(parents=True, exist_ok=True)
    for name, text in {
        "change.patch": git("diff", "--cached", "--binary"),
        "title": f"TakeTurn {version}" if version else "Newer packages",
        "branch": f"updates-{today}" if asked == "all" else f"browser-{browser or 'none'}",
        "words.md": words(version, browser, up, left, holes),
    }.items():
        (to / name).write_text(text, encoding="utf-8", newline="\n")
        if name != "change.patch":
            print(text)


def main(asked: list[str]) -> None:
    today = datetime.now(UTC).date()
    if asked[:1] == ["look"]:
        for name, value in look(asked[1] if asked[1:] else "", today).items():
            print(f"{name}={value}")
    elif asked == ["browser"]:
        print(take_browser() or "It is the newest")
    elif asked == ["packages"]:
        print(*take_packages())
    elif len(asked) == 3 and asked[0] == "make" and asked[1] in ("all", "browser"):
        make(asked[1], Path(asked[2]).resolve(), os.environ.get("HOLES", ""), today)
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
