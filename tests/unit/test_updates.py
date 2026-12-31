"""What tools/ does for a release every two weeks: which browser is the newest, what is due today, and the next version. No network."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from tools import newest, next_release, touched

_KINDS = ("linux64", "macosx64", "macosarm64")


def _index(*versions: tuple[str, str, tuple[str, ...]]) -> dict:
    """CEF's list: version, channel, and the systems that have it."""
    return {
        kind: {
            "versions": [
                {
                    "cef_version": version,
                    "channel": channel,
                    "files": [{"type": "minimal", "name": f"{version}_{kind}", "sha1": "0"}],
                }
                for version, channel, kinds in versions
                if kind in kinds
            ]
        }
        for kind in _KINDS
    }


def test_the_browser_follows_the_line_that_chrome_keeps_safe() -> None:
    # Arrange: as it was in December 2026. 158 was given up, 150 is old and for Linux alone, and 160 is not ready
    index = _index(
        ("150.0.26+g3+chromium-150.0.7871.323", "stable", ("linux64",)),
        ("160.1.0+g2+chromium-160.0.8195.19", "beta", _KINDS),
        ("158.0.7+g8+chromium-158.0.8127.108", "stable", _KINDS),
        ("156.0.35+ge+chromium-156.0.8078.149", "stable", _KINDS),
        ("156.0.9+gf+chromium-156.0.8078.48", "stable", _KINDS),
    )
    extended = [{"version": "160.0.8195.45"}, {"version": "156.0.8078.159"}]
    # Act & Assert
    ours = "156.0.9+gf+chromium-156.0.8078.48"
    assert newest.newest(index, extended, ours) == "156.0.35+ge+chromium-156.0.8078.149"
    # Never an older one, and never one that a system does not have yet
    ahead = "160.0.1+ga+chromium-160.0.8195.60"
    assert newest.newest(index, extended, ahead) == ahead
    index["linux64"]["versions"].append(
        {**index["linux64"]["versions"][0], "cef_version": ahead, "channel": "stable"}
    )
    assert newest.newest(index, extended, ours) == "156.0.35+ge+chromium-156.0.8078.149"


def test_a_hole_counts_when_our_browser_may_have_it() -> None:
    # Arrange
    def hole(name: str, added: str, product: str = "Chromium V8") -> dict:
        return {"cveID": name, "dateAdded": added, "product": product}

    known = {
        "vulnerabilities": [
            hole("CVE-2026-1", "2026-12-16"),
            hole(
                "CVE-2026-2", "2026-12-08"
            ),  # CEF built ours on the 14th, from a Chromium that was days old
            hole("CVE-2026-3", "2026-11-10"),
            hole("CVE-2024-4", "2026-12-16"),  # closed long ago. It came onto the list late
            hole("CVE-2026-5", "2026-12-16", "Windows"),
        ]
    }
    # Act & Assert
    assert newest.attacked(known, date(2026, 12, 14)) == ["CVE-2026-1", "CVE-2026-2"]


def test_every_second_monday_is_due_over_the_end_of_a_year() -> None:
    # Arrange
    days = [newest.FIRST + timedelta(one) for one in range(-30, 800)]
    # Act
    due = [day for day in days if newest.due(day)]
    # Assert
    assert due[0] == newest.FIRST and {day.weekday() for day in due} == {0}
    assert {later - day for day, later in zip(due, due[1:], strict=False)} == {timedelta(14)}


def test_what_happens_on_a_day() -> None:
    # Arrange
    monday, between = newest.FIRST, newest.FIRST + timedelta(7)
    tuesday = monday + timedelta(1)
    what = newest.what
    # Act & Assert
    assert what(monday, "", False, []) == "all"
    assert what(between, "", True, []) == "say" and what(between, "", False, []) == "nothing"
    assert what(tuesday, "", True, []) == "nothing"
    assert what(tuesday, "", True, ["CVE-2026-1"]) == "browser"
    assert what(tuesday, "", False, ["CVE-2026-1"]) == "nothing", "there is nothing to take yet"
    assert what(tuesday, "browser", False, []) == "browser"


@pytest.mark.parametrize(
    ("old", "versions", "taken", "last"),
    [
        ("3.13.2", ["3.13.3", "3.14.1", "3.15.0rc1", "4.0.0"], "3.14.1", "4.0.0"),
        ("0.14.9", ["0.14.14", "0.17.8"], "0.14.14", "0.17.8"),
        ("1.1.1", ["1.1.0", "1.1.1"], "1.1.1", "1.1.1"),
        ("4.0.9", ["4.0.10"], "4.0.10", "4.0.10"),
    ],
)
def test_a_pin_stays_in_its_line(old: str, versions: list[str], taken: str, last: str) -> None:
    assert newest.best(old, versions) == (taken, last)


def test_every_pin_is_found() -> None:
    # Arrange: a pin that was written another way would never be raised again
    import re

    found = {
        (file.name, pin["name"])
        for file, pattern, _ in newest.PINS
        for pin in re.finditer(pattern, file.read_text(encoding="utf-8"))
    }
    # Act & Assert
    assert found == {
        ("pyproject.toml", "mcp"),
        ("packaging.py", "mcp"),
        ("pyproject.toml", "aiohttp"),
        ("pyproject.toml", "watchfiles"),
        ("pyproject.toml", "pytest"),
        ("pyproject.toml", "pytest-rerunfailures"),
        ("pyproject.toml", "ruff"),
        ("package.json", "vite"),
        ("package.json", "vitest"),
    }


def test_every_place_names_the_version() -> None:
    # Arrange
    import re

    version = re.escape(next_release.current())
    # Act & Assert
    for name, pattern, times in next_release.PLACES:
        text = (next_release.ROOT / name).read_text(encoding="utf-8")
        assert len(re.findall(pattern.replace("{}", version), text)) == times, f"{name}: {pattern}"


def test_the_next_version_follows_from_the_changelog() -> None:
    # Act & Assert: docs/versioning.md
    assert next_release.following("1.2.3", {"Fixed": "- a", "Security": "- b"}) == "1.2.4"
    assert next_release.following("1.2.3", {"Fixed": "- a", "Added": "- b"}) == "1.3.0"
    assert next_release.following("1.2.3", {"Breaking Changes": "- a"}) == "2.0.0"


def test_a_release_moves_what_is_unreleased() -> None:
    # Arrange
    compare = "https://github.com/FavurDev/taketurn/compare"
    changelog = (
        "# Changelog\n\n## [Unreleased]\n\n### Fixed\n\n- One\n\n### Added\n\n- [Two](docs/a.md)\n\n### Fixed\n\n- Three\n\n"
        f"## [1.0.0] - 2027-01-01\n\n- Old\n\n[Unreleased]: {compare}/v1.0.0...HEAD\n[1.0.0]: x\n"
    )
    parts = next_release.sections(changelog.split("## [Unreleased]")[1].split("\n## [")[0])
    # Act
    text = next_release.prepare(changelog, "1.0.0", "1.1.0", "2027-01-18", parts)
    notes = next_release.notes("1.1.0", "2027-01-18", parts)
    # Assert
    assert "## [Unreleased]\n\n## [1.1.0] - 2027-01-18\n\n### Added\n\n- [Two](docs/a.md)\n" in text
    assert "### Fixed\n\n- One\n- Three\n\n## [1.0.0] - 2027-01-01\n\n- Old\n" in text
    assert (
        f"[Unreleased]: {compare}/v1.1.0...HEAD\n[1.1.0]: {compare}/v1.0.0...v1.1.0\n[1.0.0]: x"
        in text
    )
    assert "[Two](https://github.com/FavurDev/taketurn/blob/main/docs/a.md)" in notes
    assert notes.startswith("# TakeTurn 1.1.0\n")


@pytest.mark.parametrize(
    ("files", "host", "window"),
    [
        (["docs/index.md", "README.md", "tests/unit/test_facade.py"], False, False),
        (["docs-site/docs/scripts.md"], True, False),
        (["src/taketurn/cli.py"], True, False),
        (["packages/host/src/taketurn_host/engine.py"], True, False),
        (["packages/host/native/README.md"], True, False),
        (["packages/host/native/cef/cef.lock"], True, True),
        (["docs/index.md", "packages/host/src/taketurn_host/own.py"], True, True),
        (["something/new.txt"], True, False),
        ([], False, False),
    ],
)
def test_what_a_pull_request_needs(files: list[str], host: bool, window: bool) -> None:
    assert touched.needs(files) == {"host": host, "window": window}
