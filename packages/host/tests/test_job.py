"""The host outlives the shell of an agent app that runs each command in a job of Windows, and ends every program in it with the command."""

import contextlib
import ctypes
import json
import subprocess
import sys

import pytest

from taketurn_host import system
from tests.test_helpful import free_port, program
from tools.stage import until

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="only Windows has jobs")
ENDS_WITH_IT, MAY_LEAVE = 0x2000, 0x800  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE and _BREAKAWAY_OK
# Like the shell of an agent: it waits for a command, runs it, and stays until the app ends it
SHELL = """
import subprocess, sys
for line in sys.stdin:
    done = subprocess.run([sys.executable, "-m", "taketurn_host", *line.split()], capture_output=True, text=True)
    print(done.returncode, done.stderr.partition("\\n")[0], flush=True)
"""


@contextlib.contextmanager
def shell_in_a_job(flags: int):
    """A shell in a job of its own. At the end the job is closed, as such an app does it, and the shell is gone."""
    from ctypes import wintypes

    class Limits(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        _fields_ = [("times", ctypes.c_int64 * 2), ("flags", wintypes.DWORD), ("rest", ctypes.c_size_t * 15)]

    kernel = ctypes.WinDLL("kernel32")
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    job, limits = kernel.CreateJobObjectW(None, None), Limits(flags=flags)
    assert ctypes.sizeof(limits) == 144 and kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
    shell = subprocess.Popen([sys.executable, "-c", SHELL], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert kernel.AssignProcessToJobObject(job, int(shell._handle))  # it has started nothing yet: it waits for a line

        def type_(command: str) -> str:
            shell.stdin.write(command + "\n")
            shell.stdin.flush()
            return shell.stdout.readline().strip()

        yield type_
    finally:
        kernel.CloseHandle(job)
        shell.wait(30)
        shell.stdin.close()
        shell.stdout.close()


def test_the_host_outlives_a_shell_in_a_job(home, folder, monkeypatch):
    monkeypatch.setenv("TAKETURN_PORT", str(free_port()))
    with shell_in_a_job(ENDS_WITH_IT | MAY_LEAVE) as say:
        assert say("state") == "1 No game plugged in."
        host = json.loads((home / "host.json").read_text())
    try:
        assert program("state")[0] == 1
        assert json.loads((home / "host.json").read_text()) == host, "the same host answers, and no new one"
    finally:
        assert program("shutdown") == (0, "Unplugged.\n")


def test_a_job_that_lets_nobody_leave(home, folder, monkeypatch):
    """The host starts all the same, and ends with the shell. One that was started outside stays, and is found from inside."""
    monkeypatch.setenv("TAKETURN_PORT", str(free_port()))
    with shell_in_a_job(ENDS_WITH_IT) as say:
        assert say("state") == say("state") == "1 No game plugged in."
        host = json.loads((home / "host.json").read_text())
    until(lambda: not system.program_name(host["pid"]), 30)
    try:
        assert program("state") == (1, "No game plugged in.\nTry: taketurn-host open\n")
        outside = json.loads((home / "host.json").read_text())
        assert outside["token"] != host["token"]
        with shell_in_a_job(ENDS_WITH_IT) as say:
            assert say("state") == "1 No game plugged in."
        assert program("state")[0] == 1 and json.loads((home / "host.json").read_text()) == outside
    finally:
        assert program("shutdown") == (0, "Unplugged.\n")
