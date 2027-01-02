"""A program that does not end in time, as on a busy PC. Whoever closes it has more to close, and must get to all of it."""

import subprocess

import pytest

from taketurn_host import cli, system
from taketurn_host.cli import main


class Stuck:
    """A window's program that is told to end, and is still there."""

    pid, returncode = 999_999, None

    def poll(self):
        return None

    def wait(self, seconds=None):
        raise subprocess.TimeoutExpired("chrome", seconds)


@pytest.fixture
def stuck(monkeypatch):
    monkeypatch.setattr(system.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0))
    monkeypatch.setattr(system.os, "killpg", lambda *_: None, raising=False)
    return Stuck()


def test_to_stop_a_program_that_stays_is_no_error(stuck):
    assert system.stop(stuck) is False


def test_shutdown_gets_to_its_end_all_the_same(host, home, stuck):
    host.host.windows["side"] = stuck
    host.stop()
    assert not (home / "host.json").exists(), "or every command after it would still ask this host"


def test_shutdown_gets_to_its_end_when_something_breaks(host, home, monkeypatch):
    monkeypatch.setattr(host.host, "_unplug", lambda: 1 / 0)
    host.stop()
    assert isinstance(host.failed, ZeroDivisionError) and not (home / "host.json").exists()


def test_a_host_that_does_not_stop_is_named(home, monkeypatch, capsys):
    (home / "host.json").write_text('{"pid": 4711, "port": 1, "token": "x"}')
    monkeypatch.setattr(cli, "STOPS", 0.1, raising=False)
    monkeypatch.setattr(cli, "ask", lambda *_: {"ok": True, "data": {}})
    assert main(["shutdown"]) == 1
    assert "process 4711" in capsys.readouterr().err
