"""A game's own package: the ZIP, where it is kept, and how it comes from a running game."""

import base64
import hashlib
import io
import json
import stat
import subprocess
import zipfile
from pathlib import Path

import pytest

from taketurn_host import packages
from taketurn_host.cli import main
from taketurn_host.packages import ABOUT, ARCHIVE, MANIFEST, BadPackage, Store, pack, read, unpacked
from tools.stage import until

ENDPOINT = Path(__file__).resolve().parents[2] / "endpoint"
SAYS = {"format": 1, "id": "stub", "name": "Stub Kit", "version": "1.2"}


def zipped(files: dict, about: dict | None = SAYS) -> bytes:
    """about: taketurn-package.json. files: the others, by name or by ZipInfo."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in ({ABOUT: json.dumps(about)} if about else {}).items() | files.items():
            archive.writestr(name, data)
    return out.getvalue()


def offer(data: bytes, **manifest) -> dict:
    said = {"size": len(data), "sha256": hashlib.sha256(data).hexdigest(), **manifest}
    return {MANIFEST: json.dumps(said), ARCHIVE: base64.b64encode(data).decode()}


def named(name: str) -> zipfile.ZipInfo:
    one = zipfile.ZipInfo("x")
    one.filename = name  # as it is: ZipInfo would tidy it on Windows
    return one


@pytest.fixture
def ask(host, capsys):
    """A command as a person types it with --json."""
    def ask(*words) -> dict:
        capsys.readouterr()
        main([*words, "--json"])
        return json.loads(capsys.readouterr().out)

    return ask


def test_a_game_hands_over_its_package_before_it_is_open(host, open_page, ask):
    data = zipped({"play.py": "raise SystemExit('nobody runs this')", "deep/er/notes.md": "hello"})
    page = open_page(offers=offer(data))
    until(lambda: host.link.game)
    assert host.link.game.package.files["deep/er/notes.md"] == b"hello"
    info = ask("package")["data"]
    assert (info["status"], info["id"], info["version"], info["from"]) == ("installed", "stub", "1.2", "game")
    assert info["sha256"] == hashlib.sha256(data).hexdigest()
    there = Path(info["path"])
    assert (there / "deep/er/notes.md").read_text() == "hello" and not there.is_relative_to(host.folder)
    assert ask("state")["ok"], "and it is played as any other game"
    # The same page once more: it is there already, so the game is not asked for it
    page.close()
    again = open_page(offers=offer(data))
    until(lambda: again.registered.is_set() and host.link.game and host.link.game.page.id == again.id)
    assert (ask("package")["data"]["status"], again.read) == ("cached", [MANIFEST])


@pytest.mark.parametrize("wrong", ["no archive", "other bytes", "no json", "too large", "an error", "not base64"])
def test_a_package_that_fails_leaves_the_game_to_be_played(host, open_page, ask, wrong):
    data = zipped({})
    offers = offer(data)
    if wrong == "no archive":
        del offers[ARCHIVE]
    elif wrong == "other bytes":
        offers[ARCHIVE] = base64.b64encode(data + b"!").decode()
    elif wrong == "no json":
        offers[MANIFEST] = "[" * 3000
    elif wrong == "too large":
        offers = offer(data, size=packages.MOST_BYTES + 1)
    elif wrong == "an error":
        offers[MANIFEST] = {"error": {"code": -32603, "message": "no package at ./kit.zip: 404"}}
    else:
        offers[ARCHIVE] = "*" + offers[ARCHIVE][1:]
    open_page(offers=offers)
    until(lambda: host.link.game)
    info = ask("package")["data"]
    assert info["status"] == "failed" and info["error"]
    assert host.link.game.package is None and ask("state")["ok"]
    assert not (host.host.home / "packages").exists(), "nothing is written before all of it is right"


def test_a_kit_of_files_alone_takes_its_name_from_the_manifest(host, open_page, ask):
    """Bloom Wars hands over such a ZIP: a kit for the agent, with nothing for the window."""
    open_page(offers=offer(zipped({"JOIN.md": "Join us"}, None), id="bloom-wars", version="1a2b"))
    until(lambda: host.link.game)
    said = ask("package")["data"]
    assert (said["status"], said["id"], said["version"]) == ("installed", "bloom-wars", "1a2b")
    assert (Path(said["path"]) / "JOIN.md").read_text() == "Join us"
    assert not host.link.game.package.parts


def test_a_game_with_no_package_and_one_that_never_heard_of_it(host, open_page, ask):
    page = open_page()
    until(lambda: host.link.game)
    assert ask("package")["data"] == {"status": "none"}
    page.close()
    assert not ask("package")["ok"], "a closed game has nothing to say"
    old = open_page()
    old._offer = lambda message: {"error": {"code": -32601, "message": "Method not found: resources/list"}}
    until(lambda: host.link.game and host.link.game.page.id == old.id)
    assert ask("package")["data"] == {"status": "none"}


def test_the_web_endpoint_hands_one_over(host, ask):
    """The file that games ship, under Node. Its page is a stand-in, and the sockets are real."""
    data = zipped({"notes.md": bytes(range(256)) * 300})
    script = """
        import { readFileSync } from "node:fs";
        import { connectTakeTurn } from "./taketurn-endpoint.js";
        import { gamePackage } from "./taketurn-helpers.js";
        const zip = readFileSync(0), real = fetch;
        globalThis.document = { title: "Stub" };
        globalThis.location = new URL(`http://localhost/?taketurn=1&taketurn_port=${process.argv[1]}`);
        globalThis.addEventListener = () => {};
        globalThis.fetch = (url, options) => url === "./kit.zip" ? Promise.resolve(new Response(zip)) : real(url, { ...options, headers: { Origin: location.origin } });
        connectTakeTurn({ name: "Stub", state: () => ({ turn: 1 }), resources: gamePackage("./kit.zip") });
    """
    game = subprocess.Popen(["node", "--input-type=module", "-e", script, str(host.host.port)], cwd=ENDPOINT, stdin=subprocess.PIPE)
    try:
        game.communicate(data, timeout=0.1)
    except subprocess.TimeoutExpired:
        pass
    try:
        until(lambda: host.link.game)
        info = ask("package")["data"]
        assert (info["status"], info["size"]) == ("installed", len(data)), info
        assert (Path(info["path"]) / "notes.md").read_bytes() == bytes(range(256)) * 300
    finally:
        game.kill()
        game.wait()


def test_a_folder_in_the_project_goes_first(host, open_page, ask):
    kit = host.folder / "taketurn" / "package"
    (kit / ".git").mkdir(parents=True)
    (kit / ".git" / "config").write_text("mine")
    (kit / ABOUT).write_text(json.dumps(SAYS | {"id": "mine"}))
    (host.folder / "taketurn.json").write_text('{"name": "Stub", "package": "taketurn/package"}')
    page = open_page(offers=offer(zipped({})))
    until(lambda: host.link.game)
    info = ask("package")["data"]
    assert (info["id"], info["from"], page.read) == ("mine", "taketurn.json", [])
    assert [one.name for one in Path(info["path"]).iterdir()] == [ABOUT], "hidden files stay at home"


@pytest.mark.parametrize("name", ["../out", "/root", "C:/drive", "NUL.txt", "a:b", "a\\b", "a/./b", "a//b", "dot.", "-flag", ".hidden", "x" * 121,
                                  "a/" * 9 + "b", "sp ace", "\u00e9"])
def test_a_path_that_could_leave_the_folder_refuses_all_of_it(name):
    with pytest.raises(BadPackage, match="not a path"):
        unpacked(zipped({named(name): b"bad", "good": b"good"}))


def test_what_else_a_zip_may_not_have():
    link, locked = zipfile.ZipInfo("link"), zipfile.ZipInfo("lzma")
    link.external_attr = stat.S_IFLNK << 16
    locked.compress_type = zipfile.ZIP_LZMA
    for files, why in (({link: b"/etc"}, "link"), ({"A": b"", "a": b""}, "one file on Windows"), ({locked: b"x"}, "deflate"),
                       ({"big": bytes(packages.MOST_UNPACKED + 1)}, "when they are unpacked"), ({"a": b"", "a/b": b""}, "a file and a folder"),
                       ({str(n): b"" for n in range(packages.MOST_FILES)}, "is the most")):
        with pytest.raises(BadPackage, match=why):
            unpacked(zipped(files))
    for junk in (b"", b"PK", zipped({"a": b"x" * 999})[:-30], bytes(packages.MOST_BYTES + 1)):
        with pytest.raises(BadPackage):
            unpacked(junk)


def test_a_zip_that_lies_about_a_size_is_counted_as_it_comes_out():
    data = bytearray(zipped({"big": bytes(packages.MOST_UNPACKED * 2)}))
    real, told = (size.to_bytes(4, "little") for size in (packages.MOST_UNPACKED * 2, 10))
    assert data.count(real) == 2
    with pytest.raises(BadPackage):
        unpacked(bytes(data.replace(real, told)))


@pytest.mark.parametrize("about, why", [
    (None, "There is no"), ({**SAYS, "format": 2}, "format"), ([1], "format"), ({**SAYS, "id": "a b"}, "id must"), ({**SAYS, "version": 1}, "version must"),
    ({**SAYS, "name": "x" * 61}, "61 letters"), ({**SAYS, "name": ["x"]}, "must be a text")])
def test_what_the_first_file_must_say(about, why):
    with pytest.raises(BadPackage, match=why):
        read(zipped({} if about else {"a": b""}, about))


def test_a_text_keeps_no_hidden_letters():
    assert read(zipped({}, SAYS | {"name": "St\u202eub\x1b[31m\n Kit\u200b"})).name == "Stub[31m Kit"


def test_the_store_mends_what_was_changed_and_keeps_the_newest(tmp_path, monkeypatch):
    store, data = Store(tmp_path), zipped({"a.txt": b"one"})
    made = read(data)
    store.put(data, made)
    there = store.folder(made.sha256)
    (there / "files" / "a.txt").write_text("two")
    assert store.get(made.sha256) == data, "the copy to look at is not what the host reads"
    (there / "archive.zip").write_bytes(b"junk")
    assert store.get(made.sha256) is None
    store.put(data, made)
    assert store.get(made.sha256) == data and (there / "files" / "a.txt").read_text() == "one"
    monkeypatch.setattr(packages, "KEEP", 3)
    for n in range(5):
        more = zipped({}, SAYS | {"version": str(n)})
        store.put(more, read(more))
    assert len(list(store.root.iterdir())) == 3 and store.get(read(more).sha256)


def test_build_and_check_for_a_maker(tmp_path, monkeypatch, capsys):
    kit = tmp_path / "kit"
    (kit / "guide").mkdir(parents=True)
    (kit / ABOUT).write_text(json.dumps(SAYS))
    (kit / "guide" / "start.md").write_text("Start here")
    monkeypatch.chdir(tmp_path)
    assert main(["package", "build", "kit"]) == 0
    made = (tmp_path / "taketurn-package.zip").read_bytes()
    assert made == pack(kit), "the same files make the same ZIP"
    assert "2 files" in capsys.readouterr().out
    assert main(["package", "check", "taketurn-package.zip"]) == 0 and "It works." in capsys.readouterr().out
    (kit / "guide" / "my notes.md").write_text("")
    assert main(["package", "check", "kit"]) == 1
    assert "my notes.md" in capsys.readouterr().err
    assert main(["package", "check", "nowhere"]) == 1
