"""Prepares the next release in this checkout: python tools/next_release.py [version] [--today 2027-01-18] [--new "a line"]...

It gives both packages the version, and the host its pin on the library. It makes a part of the changelog out of what stands under
Unreleased, and the release notes out of that. It commits, tags and publishes nothing.

Without a version it takes the next one by docs/versioning.md: a breaking change raises the first number, something added or changed
raises the second, and else the third goes up. With nothing under Unreleased and no --new there is nothing to release, and it says so.
--new "Security: Chromium 1.2.3" puts one more line under that heading.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import tomllib
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = "https://github.com/FavurDev/taketurn"
HEADINGS = (
    "Added",
    "Changed",
    "Breaking Changes",
    "Migration Guidance",
    "Deprecated",
    "Removed",
    "Fixed",
    "Security",
)

# Every place that names the version. Each pattern has to be there exactly that often, or this stops: a place that was
# reworded would else keep the old version without a word.
PLACES = (
    ("pyproject.toml", '(?m)^version = "{}"$', 1),
    ("packages/host/pyproject.toml", '(?m)^version = "{}"$', 1),
    ("packages/host/pyproject.toml", r"taketurn\[ttic,mcp\]=={}", 2),
    ("packages/host/src/taketurn_host/__init__.py", '__version__ = "{}"', 1),
    ("README.md", "Version `{}` follows", 1),
    ("docs/index.md", r"\[{} release notes\]\(release-notes/v{}\.md\)", 1),
    ("docs/versioning.md", r"current release line is \*\*{}\*\*", 1),
    ("docs/known-limitations.md", "What TakeTurn `{}` does not do", 1),
    ("docs/platform.md", "support matrix for TakeTurn `{}`", 1),
    ("docs-site/docs/commands.md", "(?m)^taketurn-host {}$", 1),
    ("docs-site/docs/index.md", "(?m)^taketurn-host {}$", 1),
)


def current() -> str:
    whole = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return str(whole["project"]["version"])


def sections(text: str) -> dict[str, str]:
    """The parts of a changelog entry by heading. Two parts with one heading become one."""
    found: dict[str, str] = {}
    before, *parts = re.split(r"(?m)^### +(.+?) *$", text)
    if before.strip():
        raise SystemExit(f"Under Unreleased stands text without a heading: {before.strip()[:80]!r}")
    for name, body in zip(parts[::2], parts[1::2], strict=True):
        if name not in HEADINGS:
            raise SystemExit(f"Under Unreleased stands an unknown heading, {name!r}")
        found[name] = "\n".join(one for one in (found.get(name, ""), body.strip("\n")) if one)
    return {name: found[name] for name in HEADINGS if found.get(name, "").strip()}


def following(version: str, parts: dict[str, str]) -> str:
    major, minor, patch = map(int, version.split("."))
    if "Breaking Changes" in parts:
        return f"{major + 1}.0.0"
    if parts.keys() & {"Added", "Changed", "Deprecated", "Removed"}:
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def prepare(changelog: str, old: str, new: str, today: str, parts: dict[str, str]) -> str:
    """The changelog with that release in it."""
    entry = "\n\n".join(f"### {name}\n\n{body}" for name, body in parts.items())
    start = changelog.index("## [Unreleased]")
    end = changelog.index("\n## [", start) + 1
    text = f"{changelog[:start]}## [Unreleased]\n\n## [{new}] - {today}\n\n{entry}\n\n{changelog[end:]}"
    link = f"[Unreleased]: {REPOSITORY}/compare/v{old}...HEAD"
    if text.count(link) != 1:
        raise SystemExit(f"The changelog has no link {link}")
    return text.replace(
        link,
        f"[Unreleased]: {REPOSITORY}/compare/v{new}...HEAD\n"
        f"[{new}]: {REPOSITORY}/compare/v{old}...v{new}",
    )


def notes(new: str, today: str, parts: dict[str, str]) -> str:
    """GitHub shows them away from the repository, so each link in them is a whole one."""
    body = "\n\n".join(f"## {name}\n\n{text}" for name, text in parts.items())
    body = re.sub(r"\]\((?!https?://|#)", f"]({REPOSITORY}/blob/main/", body)
    return (
        f"# TakeTurn {new}\n\n{today}. Get it with `pip install --upgrade taketurn-host`, or `taketurn` for the library "
        f"alone. The [changelog]({REPOSITORY}/blob/main/CHANGELOG.md) has every release.\n\n{body}\n"
    )


def raise_version(old: str, new: str) -> None:
    for name, pattern, times in PLACES:
        file = ROOT / name
        text = file.read_text(encoding="utf-8")
        found = re.compile(pattern.replace("{}", re.escape(old)))
        text, there = found.subn(lambda hit: hit[0].replace(old, new), text)
        if there != times:
            raise SystemExit(
                f"{name} names version {old} {there} times as {pattern}, and not {times}"
            )
        file.write_text(text, encoding="utf-8", newline="\n")


def release(asked: str | None, today: str, lines: list[str]) -> str:
    """Writes it all, and says the version. Nothing when there is nothing to release."""
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    unreleased = changelog.split("## [Unreleased]", 1)[1].split("\n## [", 1)[0]
    for line in lines:
        heading, _, text = line.partition(": ")
        unreleased += f"\n\n### {heading}\n\n- {text}\n"
    if not (parts := sections(unreleased)):
        return ""
    old = current()
    new = asked or following(old, parts)
    if not re.fullmatch(r"\d+\.\d+\.\d+", new) or tuple(map(int, new.split("."))) <= tuple(
        map(int, old.split("."))
    ):
        raise SystemExit(f"{new} does not come after {old}")
    raise_version(old, new)
    whole = prepare(changelog, old, new, today, parts)
    (ROOT / "CHANGELOG.md").write_text(whole, encoding="utf-8", newline="\n")
    (ROOT / "docs" / "release-notes" / f"v{new}.md").write_text(
        notes(new, today, parts), encoding="utf-8", newline="\n"
    )
    subprocess.run(
        ["uv", "lock", "--quiet"], cwd=ROOT / "packages" / "host", check=True
    )  # it has the version too
    return new


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("version", nargs="?")
    parser.add_argument("--today", default=datetime.now(UTC).date().isoformat())
    parser.add_argument("--new", action="append", default=[])
    asked = parser.parse_args()
    print(release(asked.version, asked.today, asked.new) or "Nothing to release.")


if __name__ == "__main__":
    main()
