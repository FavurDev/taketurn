"""Says which of the longer checks a pull request needs: git diff --name-only HEAD^1 HEAD | python tools/touched.py

It reads the changed files and prints lines for GITHUB_OUTPUT. .github/workflows/ci.yml runs it. With --all it is not about a pull
request: then the host's tests run, and the window does not, because gate.yml builds it beside.

host    The tests of taketurn-host. They run unless each file is one that the host cannot know of.
window  TakeTurn's own window: built, packed, installed and played with on every system, Macs too. Only for the files that it is
        made of, or that build, get or start it.
"""

from __future__ import annotations

import sys
from collections.abc import Iterable
from fnmatch import fnmatch

NOT_THE_HOST = (
    "*.md",
    "ci/*",
    "demos/*",
    "docs/*",
    "docs-site/*",
    "examples/*",
    "fixtures/*",
    "tests/*",
    ".github/ISSUE_TEMPLATE/*",
)
YET_THE_HOST = ("packages/*", "protocol/*", "docs-site/docs/scripts.md")  # its tests read that page
WINDOW = (
    ".github/actions/build-check-host/*",
    ".github/workflows/release.yml",
    ".github/workflows/window.yml",
    "packages/host/hatch_build.py",
    "packages/host/native/*",
    "packages/host/src/taketurn_host/fetch.py",
    "packages/host/src/taketurn_host/helper.py",
    "packages/host/src/taketurn_host/own.py",
    "packages/host/src/taketurn_host/webview.py",
    "packages/host/tests/test_field.py",
    "packages/host/tests/test_webview.py",
    "packages/host/tests/windows.py",
    "packages/host/tools/*",
)


def fits(file: str, patterns: tuple[str, ...]) -> bool:
    return any(fnmatch(file, one) for one in patterns)


def needs(files: Iterable[str]) -> dict[str, bool]:
    files = list(files)
    return {
        "host": any(fits(file, YET_THE_HOST) or not fits(file, NOT_THE_HOST) for file in files),
        "window": any(fits(file, WINDOW) and not file.endswith(".md") for file in files),
    }


if __name__ == "__main__":
    everything = sys.argv[1:] == ["--all"]
    found = {"host": True, "window": False} if everything else needs(sys.stdin.read().splitlines())
    for name, needed in found.items():
        print(f"{name}={str(needed).lower()}")
