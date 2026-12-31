"""One attempt in one file, and playing it somewhere else."""

import json
import time
import urllib.request
import zipfile
from pathlib import Path

import pytest

from taketurn_host import system
from taketurn_host.attempts import Shelf
from taketurn_host.bundle import ending, pack, unpack
from taketurn_host.cli import words
from taketurn_host.live import cards
from taketurn_host.project import HostError
from taketurn_host.script import titles

SCRIPT = '''from taketurn_host import rule, do
Path = __import__("pathlib").Path
Path("ran.txt").write_text("this ran")

@rule("When a foot comes, walk")
def walk(s):
    if s.boss.attack == "stomp":
        return do.move(x=1)

@rule("When it is on top of me, dash", first=True)
def dash(s):
    if s.boss.hitsIn < 0.2:
        return do.dash()
'''
CONFIG = {"name": "Stub", "allowOrigins": ["https://secret.example"], "keys": {"dash": {"button": "space"}},
          "build": {"command": "python make.py", "out": "dist"}}


@pytest.fixture
def ended(folder, home):
    """A project with one attempt that ended in a death."""
    (folder / "taketurn.json").write_text(json.dumps(CONFIG))
    (folder / "make.py").write_text(
        "import pathlib\nmade = pathlib.Path('dist/assets')\nmade.mkdir(parents=True, exist_ok=True)\n"
        "(made.parent / 'index.html').write_text('<h1>the game</h1>')\n(made / 'main.js').write_text('let a = 1')\n")
    shelf = Shelf(folder)
    shelf.version(SCRIPT)
    shelf.write(1, ".json", {"n": 1, "versions": [1], "seed": 7, "level": 1, "acts": ["keys"], "seconds": 2.4,
                             "result": "died", "killedBy": "foot", "address": "?late=0", "hash": "9f3c21aa"})
    shelf.write(1, ".tape.json", {"game": "stub", "build": "1", "seed": 7, "level": 1, "steps": 144, "inputs": []})
    (shelf.attempts / "1.log.jsonl").write_text('{"t": 0, "kind": "start"}\n')
    return folder


def config(folder: Path) -> dict:
    return json.loads((folder / "taketurn.json").read_text())


def test_a_run_packs_and_unpacks_to_the_same_run(ended):
    packed = pack(ended, config(ended))
    assert packed["name"] == "stub-1.ttrun" and packed["steps"] == 144
    with zipfile.ZipFile(packed["file"]) as zipped:
        assert zipped.namelist()[0] == "ttrun.json"
        everything = "".join(zipped.read(one).decode() for one in zipped.namelist())
    assert "secret.example" not in everything and str(ended) not in everything

    there, about = unpack(Path(packed["file"]))
    assert there.is_relative_to(system.data_folder())
    assert (about["seed"], about["hash"], about["address"]) == (7, "9f3c21aa", "?late=0")
    for was, now in ((Shelf(ended), Shelf(there)),):
        assert now.read(1) == was.read(1) and now.tape(1) == was.tape(1)
        assert (now.versions / "1.py").read_bytes() == (was.versions / "1.py").read_bytes()
    made = config(there)
    assert made["played"] == "stub-1.ttrun" and made["url"].endswith("/?late=0") and made["keys"] == CONFIG["keys"]

    served = system.start(made["start"], there / "start.log", there)
    try:
        for name, kind in (("index.html", "text/html"), ("assets/main.js", "text/javascript")):
            end = time.monotonic() + 20  # it is a program of its own, and takes a moment to start
            while time.monotonic() < end:
                try:
                    with urllib.request.urlopen(f"{made['url'].split('?')[0]}{name}", timeout=2) as answer:
                        assert answer.headers["Content-Type"].startswith(kind)
                    break
                except OSError:
                    time.sleep(0.05)
            else:
                pytest.fail("the game is not served")
    finally:
        system.stop(served)


def test_the_script_in_a_file_is_only_read(ended, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    script = titles(SCRIPT, "1.py")
    assert [one.text for one in script.rules] == ["When it is on top of me, dash", "When a foot comes, walk"]
    assert 'if s.boss.hitsIn < 0.2:' in cards(script)[0]["code"], "a card shows the real rule"
    assert script.rules[0].run(None) is None and not (tmp_path / "ran.txt").exists()


@pytest.mark.parametrize("entry", ("tape.json", "build/assets/main.js", "script/1.py"))
def test_one_changed_byte_is_refused(ended, tmp_path, entry):
    good, bad = Path(pack(ended, config(ended))["file"]), tmp_path / "bad.ttrun"
    _again(good, bad, {entry: lambda was: was.replace(b"1", b"2", 1)})
    with pytest.raises(HostError, match=f"bad.ttrun is damaged: {entry} does not match"):
        unpack(bad)


@pytest.mark.parametrize("name", ("build/../../evil.py", "../evil.py", "/evil.py", "build/C:/evil.py", "build\\..\\evil", "taketurn.json"))
def test_nothing_else_may_be_in_a_file(ended, tmp_path, name):
    bad = tmp_path / "bad.ttrun"
    _again(Path(pack(ended, config(ended))["file"]), bad, {}, extra=name)
    with pytest.raises(HostError, match="does not belong in it|does not match"):
        unpack(bad)
    assert not list(tmp_path.rglob("evil*"))


def test_a_file_that_is_no_file_of_ours(tmp_path, home):
    (tmp_path / "x.ttrun").write_text("hello")
    with pytest.raises(HostError, match="x.ttrun is damaged"):
        unpack(tmp_path / "x.ttrun")
    with pytest.raises(HostError, match="There is no file"):
        unpack(tmp_path / "y.ttrun")


def test_a_project_that_does_not_say_how_it_is_built(ended):
    with pytest.raises(HostError, match="how this game is built"):
        pack(ended, {"name": "Stub"})
    with pytest.raises(HostError, match="The build failed"):
        pack(ended, CONFIG | {"build": {"command": "python -c \"raise SystemExit('no')\"", "out": "dist"}})


def test_the_last_crash_is_packed_first(ended):
    shelf, crash = Shelf(ended), {"message": "TypeError: ring is undefined", "step": 60}
    shelf.write(2, ".json", shelf.read(1) | {"n": 2, "result": "crashed", "crash": crash})
    shelf.write(2, ".tape.json", shelf.tape(1))
    shelf.write(3, ".json", shelf.read(1) | {"n": 3})
    assert pack(ended, config(ended))["attempt"] == 2


def test_the_ending_is_the_hash_and_the_crash():
    crash = {"message": "TypeError: ring is undefined", "step": 1503}
    died = {"attempt": 1, "name": "Stub", "result": "died", "hash": "9f3c21aa"}
    assert ending(died, {"hash": "9f3c21aa"}, None)["same"] and not ending(died, {"hash": "41be07d2"}, None)["same"]
    crashed = died | {"result": "crashed", "crash": crash}
    assert ending(crashed, {"hash": "9f3c21aa"}, crash)["same"]
    assert not ending(crashed, {"hash": "9f3c21aa"}, None)["same"]
    assert not ending(crashed, {"hash": "9f3c21aa"}, crash | {"step": 1504})["same"]


def _again(good: Path, bad: Path, changed: dict, extra: str | None = None) -> None:
    """The same file with an entry changed, or with one more in it that the manifest lists too."""
    with zipfile.ZipFile(good) as was, zipfile.ZipFile(bad, "w") as now:
        for one in was.namelist():
            text = was.read(one)
            if one == "ttrun.json" and extra:
                about = json.loads(text)
                about["files"][extra] = "sha256:0"
                text = json.dumps(about).encode()
            now.writestr(one, changed.get(one, lambda same: same)(text))
        if extra:
            made = zipfile.ZipInfo("x")
            made.filename = extra
            now.writestr(made, b"evil")


def test_what_the_two_commands_say():
    crash = {"message": "TypeError: ring is undefined", "step": 1503}
    data = {"name": "colossus-14.ttrun", "bytes": 6_210_000, "steps": 1503, "result": "crashed", "crash": crash}
    assert words("bundle", {"data": data}) == (
        "Packed colossus-14.ttrun, 6.2 MB. It crashed at step 1503.\n"
        "Play it anywhere with: taketurn-host play colossus-14.ttrun")
    assert "It was lost at step 144." in words("bundle", {"data": data | {
        "result": "died", "crash": None, "steps": 144}})
    played = {"same": True, "hash": "9f3c21aa", "was": "9f3c21aa", "crash": crash, "wasCrash": crash}
    assert words("play", {"data": played}) == (
        "Same crash, step 1503: TypeError: ring is undefined. Same ending: 9f3c21aa.")
    assert words("play", {"data": played | {"wasCrash": None}}) == "Same ending: 9f3c21aa."
    assert words("play", {"data": played | {"same": False, "hash": "41be07d2"}}) == (
        "A different ending: 41be07d2, not 9f3c21aa.")
