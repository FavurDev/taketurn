"""Tests of starting a program and of ending it with everything it started."""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest

import taketurn
from taketurn.errors import CapabilityUnavailableError
from taketurn.window.launch import ManagedApp

linux_only = pytest.mark.skipif(
    not sys.platform.startswith("linux"),
    reason="ENVIRONMENT_LIMITED:platform - launching reads /proc",
)
CHILD = "import subprocess,sys,time; "
SLEEP = "import time; time.sleep(120)"


def until(ready: Callable[[], bool], timeout_s: float = 30.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline and not ready():
        time.sleep(0.02)
    return ready()


def start(code: str, **env: str) -> ManagedApp:
    return ManagedApp([sys.executable, "-c", code], {**os.environ, **env})


def test_the_accessibility_settings_are_a_fresh_plain_mapping() -> None:
    settings = taketurn.a11y_env()
    assert settings["QT_LINUX_ACCESSIBILITY_ALWAYS_ON"] == "1"
    settings.clear()
    assert taketurn.a11y_env()


@pytest.mark.skipif(
    sys.platform.startswith("linux"), reason="ENVIRONMENT_LIMITED:platform - Linux can do it"
)
def test_other_systems_refuse_before_they_start_anything() -> None:
    with pytest.raises(CapabilityUnavailableError):
        start(SLEEP)


@linux_only
def test_close_ends_children_in_other_sessions_and_orphans_too() -> None:
    app = start(
        CHILD + f"subprocess.Popen([sys.executable,'-c',{SLEEP!r}],start_new_session=True); "
        f"subprocess.Popen([sys.executable,'-c',{SLEEP!r}]); sys.exit(0)"
    )
    assert until(lambda: app.exit_code == 0 and len(app.members()) == 2)
    members = set(app.members())
    report = app.close()
    assert report.complete and set(report.ended) == members and report.killed == ()
    assert report.exit_code == 0
    assert app.close() is report


@linux_only
def test_a_program_that_ignores_the_request_is_killed(tmp_path: Path) -> None:
    sign = tmp_path / "up"
    app = start(
        "import pathlib,signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        f"pathlib.Path({str(sign)!r}).touch(); time.sleep(120)"
    )
    assert until(sign.exists)
    report = app.close(timeout_s=0.3)
    assert report.complete and report.killed == (app.process_id,)


@linux_only
def test_a_program_that_was_not_started_here_is_never_a_member() -> None:
    first, second = start(SLEEP), start(SLEEP)
    try:
        assert os.getpid() not in first.members()
        assert second.process_id not in first.members()
        first.close()
        assert second.exit_code is None
    finally:
        first.close()
        second.close()


@linux_only
def test_a_helper_that_hides_and_ignores_the_request_is_still_killed(tmp_path: Path) -> None:
    sign = tmp_path / "up"
    stubborn = (
        "import pathlib,signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
        f"pathlib.Path({str(sign)!r}).touch(); time.sleep(120)"
    )
    app = start(
        CHILD + f"subprocess.Popen([sys.executable,'-c',{stubborn!r}],start_new_session=True,"
        "env={}); time.sleep(120)"
    )
    assert until(sign.exists)
    report = app.close(timeout_s=0.5)
    assert report.complete and len(report.killed) == 1
    assert (
        not Path(f"/proc/{report.killed[0]}").exists()
        or "Z" in (Path(f"/proc/{report.killed[0]}/stat").read_text().rpartition(")")[2].split()[0])
    )


@linux_only
def test_the_process_id_stays_taken_until_everything_is_over() -> None:
    app = start("import sys; sys.exit(3)")
    assert until(lambda: app.exit_code == 3)
    stat = Path(f"/proc/{app.process_id}/stat")
    assert stat.read_text().rpartition(")")[2].split()[0] == "Z", "nobody else can get the id"
    report = app.close()
    assert report.complete and report.exit_code == 3
    assert not stat.exists()


@linux_only
def test_a_program_ended_by_a_signal_says_which() -> None:
    app = start(SLEEP)
    app.close()
    assert app.exit_code == -15
