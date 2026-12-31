"""A real program of each engine that is on this computer, with the real host: open, check, a won attempt. No window
is needed, so the screen is make-believe. What the file itself must do is checked by packages/endpoint/test/engines/conform.py."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import taketurn_host.link
from taketurn_host import system
from taketurn_host.project import Waits, add_endpoint
from tests.steady import exact

GAMES = Path(__file__).parents[2] / "endpoint" / "test" / "engines"
SCRIPT = '''from taketurn_host.script import do, rule


@rule("Jump over a spike")
def jump(s):
    if s.spike is not None and 0 < s.spike < 110:
        return do.jump()
'''


@pytest.fixture
def wins(start, folder, windows, monkeypatch):
    """Open the game with these words, check it, and win it with a script."""
    def play(program: str, *args: str) -> None:
        (folder / "taketurn").mkdir(exist_ok=True)
        (folder / "taketurn" / "script.py").write_text(SCRIPT, encoding="utf-8")
        (folder / "taketurn.json").write_text(json.dumps(
            {"name": "Hop", "url": Path(program).as_posix(), "args": args, "rate": 60, "wait": 30,  # .NET and Java start slowly on a busy computer
             "script": "taketurn/script.py"}))
        windows.clear()
        begin = system.start

        def started(command, log, cwd=None):
            game = begin(command, log, cwd)
            windows[str(game.pid - 4000)] = "Hop"  # the screen gives a window the process id 4000 + its handle
            return game

        monkeypatch.setattr(system, "start", started)
        monkeypatch.setattr(taketurn_host.link, "program_name", lambda pid: Path(program).name.lower())
        host = start(Waits())  # a real game gets as long as it has with a player, and not the short waits of the other tests
        opened = host.run("open")
        assert opened["ok"], (opened, *(file.read_text(encoding="utf-8", errors="replace")[-2000:] for file in host.link.project.data.glob("game.log")))
        assert opened["data"]["name"] == "Hop" and "player" in opened["data"]["sees"]
        checked = host.run("check")
        assert checked["ok"], checked
        with exact():  # a jump that comes 0.1 s late does not clear the spike
            won = host.run("run", seed=3)
            assert not won["ok"] or won["data"]["result"] == "won", won
        assert won["ok"], won
        assert won["data"]["seed"] == 3 and 8 < won["data"]["seconds"] < 25

    return play


def test_a_godot_game(folder, wins):
    godot = shutil.which("godot")
    if not godot:
        pytest.skip("Godot is not on this computer")
    shutil.copytree(GAMES / "godot", folder, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".godot", "taketurn_endpoint.gd"))
    assert add_endpoint(folder)["added"] == ["taketurn/taketurn_endpoint.gd"]
    subprocess.run([godot, "--headless", "--path", str(folder), "--import"], capture_output=True, timeout=90, check=True)
    wins(godot, "--headless", "--path", ".")


def test_a_rust_game(wins):
    if not shutil.which("cargo"):
        pytest.skip("Rust is not on this computer")
    subprocess.run(["cargo", "build", "--locked"], cwd=GAMES / "rust", capture_output=True, timeout=300, check=True)
    wins(str(GAMES / "rust" / "target" / "debug" / ("hop.exe" if system.WINDOWS else "hop")))


def test_a_python_game(wins):
    # Not the venv's own python.exe: on Windows that one only starts another, which is the game's real process.
    wins(sys._base_executable, str(GAMES / "python" / "console.py"))


def test_a_csharp_game(tmp_path, wins):
    if not shutil.which("dotnet"):
        pytest.skip(".NET is not on this computer")
    subprocess.run(["dotnet", "build", "Hop.csproj", "-v", "q", "-o", str(tmp_path / "built")], cwd=GAMES / "csharp",
                   capture_output=True, timeout=300, check=True)
    wins(str(next(file for file in (tmp_path / "built").iterdir() if file.stem == "Hop" and file.suffix in ("", ".exe"))))


def test_a_java_game(tmp_path, wins):
    if not shutil.which("javac"):
        pytest.skip("Java is not on this computer")
    subprocess.run(["javac", "-d", str(tmp_path / "built"), "../../../java/TakeTurnEndpoint.java", "Hop.java"], cwd=GAMES / "java",
                   capture_output=True, timeout=100, check=True)
    wins(shutil.which("java"), "-cp", str(tmp_path / "built"), "Hop")


def test_a_go_game(tmp_path, wins):
    if not shutil.which("go"):
        pytest.skip("Go is not on this computer")
    program = tmp_path / ("hop.exe" if system.WINDOWS else "hop")
    subprocess.run(["go", "build", "-overlay", "overlay.json", "-o", str(program), "."], cwd=GAMES / "go",
                   capture_output=True, timeout=300, check=True)
    wins(str(program))


def test_a_cpp_game(tmp_path, wins):
    if not shutil.which("g++"):
        pytest.skip("g++ is not on this computer")
    program = tmp_path / ("hop.exe" if system.WINDOWS else "hop")
    more = ["-static", "-lws2_32"] if system.WINDOWS else ["-pthread"]
    subprocess.run(["g++", "-std=c++17", "-I../../../cpp", "hop.cpp", "taketurn.cpp", "-o", str(program), *more], cwd=GAMES / "cpp",
                   capture_output=True, timeout=300, check=True)
    wins(str(program))
