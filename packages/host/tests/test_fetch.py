"""The download of TakeTurn's own window for Linux and macOS, with a small made-up one. Nothing goes over the net: the site is on this computer."""

import hashlib
import http.server
import json
import sys
import tarfile
import threading
from pathlib import Path

import pytest

from taketurn_host import fetch, system, webview
from taketurn_host.project import HostError

sys.path.insert(0, str(Path(__file__).parents[1] / "tools"))
import pack_window  # noqa: E402

KIND = "linux-x64"


@pytest.fixture
def release(tmp_path, monkeypatch):
    """A release with one window in it, and a host that knows its checksum."""
    build, cef, out = tmp_path / "build", tmp_path / "cef", tmp_path / "out"
    (build / "locales").mkdir(parents=True)
    (build / "taketurn-window").write_bytes(b"#!/bin/sh\n")
    (build / "taketurn-window").chmod(0o755)
    (build / "locales" / "en.pak").write_bytes(b"words")
    cef.mkdir()
    for name in ("LICENSE.txt", "CREDITS.html"):
        (cef / name).write_text(name)
    file = pack_window.pack(KIND, build, cef, out)

    class Site(http.server.SimpleHTTPRequestHandler):
        asked = 0

        def __init__(self, *args):
            super().__init__(*args, directory=str(out))

        def log_message(self, *args):
            Site.asked += 1

    site = system.LocalServer(("127.0.0.1", 0), Site)
    threading.Thread(target=site.serve_forever, daemon=True).start()
    names = tmp_path / "downloads.json"
    names.write_text(json.dumps({"from": f"http://127.0.0.1:{site.server_port}/", KIND: json.loads((out / f"{KIND}.json").read_text())}))
    monkeypatch.setattr(fetch, "LIST", names)
    monkeypatch.setattr(fetch, "kind", lambda: KIND)
    monkeypatch.setattr(system, "data_folder", lambda: tmp_path / "data")
    monkeypatch.setattr(system, "WINDOWS", False)
    monkeypatch.setattr(webview, "PLACES", ())
    monkeypatch.setattr(webview, "PROGRAM", "taketurn-window")
    yield type("Release", (), {"file": file, "site": Site, "names": names, "home": tmp_path / "data" / "own"})
    site.shutdown()


def test_the_window_comes_once_and_the_host_finds_it(release):
    said = []
    assert webview.WebView.program() is None
    to = fetch.get(say=said.append)
    assert webview.WebView.program() == to / "taketurn-window" and (to / "locales" / "en.pak").read_bytes() == b"words"
    assert (to / "LICENSE.txt").is_file() and (to / "CREDITS.html").is_file(), "the licenses come along"
    assert "MB, from http://127.0.0.1" in said[0]
    asked = release.site.asked
    assert fetch.get() == to and release.site.asked == asked, "it is there, so nothing is asked again"
    assert [one.name for one in release.home.iterdir()] == [to.name], "nothing half done stays"


def test_a_file_that_is_not_the_one_is_never_opened(release):
    release.file.write_bytes(release.file.read_bytes()[:-1] + b"x")
    with pytest.raises(HostError, match="not the window that belongs"):
        fetch.get()
    assert webview.WebView.program() is None and not list(release.home.iterdir())


def test_a_file_that_somebody_brought_is_checked_too(release, tmp_path):
    other = tmp_path / "other.tar.xz"
    other.write_bytes(b"something else")
    with pytest.raises(HostError, match="not the window"):
        fetch.get(other)
    assert fetch.get(release.file).is_dir() and not release.site.asked


def test_a_new_version_takes_the_place_of_the_old_one(release):
    old, mine = release.home / "0123456789abcdef", release.home / "notes"
    old.mkdir(parents=True), mine.mkdir()
    to = fetch.get()
    assert sorted(one.name for one in release.home.iterdir()) == sorted([to.name, "notes"])


def test_no_internet_is_said(release):
    release.file.unlink()
    with pytest.raises(HostError, match="could not get"):
        fetch.get()


def test_an_archive_cannot_write_beside_its_folder(release, tmp_path):
    evil = tmp_path / "evil.tar.xz"
    with tarfile.open(evil, "w:xz") as archive:
        archive.add(release.names, "../../out.txt")
    known = json.loads(release.names.read_text())
    known[KIND] |= {"sha256": hashlib.sha256(evil.read_bytes()).hexdigest()}
    release.names.write_text(json.dumps(known))
    with pytest.raises(HostError):
        fetch.get(evil)
    assert not list(tmp_path.rglob("out.txt"))


def test_open_says_where_the_window_comes_from(release, monkeypatch):
    monkeypatch.setenv("DISPLAY", ":0")
    said = webview.WebView().missing().answer
    assert "download of" in said["error"] and said["try"] == "taketurn-host browser webview"
    monkeypatch.setattr(fetch, "kind", lambda: "linux-riscv64")
    assert "linux-riscv64" in webview.WebView().missing().answer["error"], "and when there is none for this computer"


def test_the_build_for_tests_is_never_packed(tmp_path):
    (tmp_path / "taketurn-window").write_bytes(b"..devtools..")
    with pytest.raises(SystemExit, match="build for tests"):
        pack_window.pack(KIND, tmp_path, tmp_path, tmp_path / "out")
