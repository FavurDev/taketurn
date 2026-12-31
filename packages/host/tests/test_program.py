"""The program itself, as its own process."""

import json
import subprocess
import sys

from taketurn_host import __version__
from taketurn_host.cli import value
from taketurn_host.project import project_folder


def program(*words):
    done = subprocess.run([sys.executable, "-m", "taketurn_host", *words], capture_output=True, text=True, timeout=60)
    return done.returncode, done.stdout, done.stderr


def test_version():
    assert program("--version") == (0, f"taketurn-host {__version__}\n", "")


def test_a_command_starts_the_host_and_shutdown_stops_it(home, folder):
    (home / "host.json").write_text('{"pid": 1, "port": 1, "token": "x"}')  # left by a host that crashed
    code, _, words = program("state")
    assert (code, words) == (1, "No game plugged in.\nTry: taketurn-host open\n")
    host = json.loads((home / "host.json").read_text())
    assert set(host) == {"pid", "port", "token"} and 47800 <= host["port"] <= 47809
    assert program("shutdown") == (0, "Unplugged.\n", "")
    assert not (home / "host.json").exists()
    assert host["token"] not in (home / "host.log").read_text()
    assert program("shutdown") == program("shutdown", "--all") == (0, "No host is running.\n", "")


def test_a_value():
    assert [value(text) for text in ("1", "-0.5", "true", "gold", '"1"')] == [1, -0.5, True, "gold", "1"]


def test_the_project_is_the_folder_with_taketurn_json(folder):
    inside = folder / "a" / "b"
    inside.mkdir(parents=True)
    assert project_folder(inside) == folder
