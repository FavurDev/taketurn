"""Tests of the system calls that some builds of Python leave out."""

from __future__ import annotations

import os
import signal
import subprocess
import sys

import pytest

from taketurn.window.adapters.linux_calls import memory_file, open_process, signal_process

pytestmark = pytest.mark.skipif(
    sys.platform != "linux", reason="ENVIRONMENT_LIMITED:platform - these are Linux system calls"
)


@pytest.fixture(params=["python has them", "python lacks them"], autouse=True)
def build(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    if request.param == "python lacks them":
        monkeypatch.delattr(os, "memfd_create", raising=False)
        monkeypatch.delattr(os, "pidfd_open", raising=False)
        monkeypatch.delattr(signal, "pidfd_send_signal", raising=False)


def test_a_memory_file_holds_what_was_written_and_is_not_inherited() -> None:
    fd = memory_file("taketurn-test")
    try:
        os.write(fd, b"hello")
        assert os.pread(fd, 10, 0) == b"hello"
        assert not os.get_inheritable(fd)
    finally:
        os.close(fd)


def test_a_signal_reaches_exactly_the_process_of_the_handle() -> None:
    process = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    handle = open_process(process.pid)
    try:
        signal_process(handle, signal.SIGTERM)
        assert process.wait(60) == -signal.SIGTERM
        with pytest.raises(ProcessLookupError):  # it has gone, whoever gets its number next
            signal_process(handle, signal.SIGTERM)
    finally:
        os.close(handle)
        if process.poll() is None:
            process.kill()
            process.wait()


def test_a_process_that_is_not_there_has_no_handle() -> None:
    process = subprocess.Popen([sys.executable, "-c", ""])
    process.wait(60)
    with pytest.raises(OSError):
        open_process(process.pid)
