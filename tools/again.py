"""Runs a command that downloads, and once more when it fails or takes too long: python tools/again.py <seconds> <command...>

For the workflows. Now and then a download stands still on a runner, or comes at a hundredth of its speed. A new try is
mostly fast, and a job that waits for the old one is only ended with all of its minutes.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys


def end(running: subprocess.Popen[bytes]) -> None:
    """End it, with what it has started."""
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(running.pid)], capture_output=True)
    else:
        os.killpg(running.pid, signal.SIGKILL)
    running.wait()


def once(command: list[str], seconds: float) -> int:
    wait = seconds
    if command[0] == "sudo":  # only root may end what root runs
        command, wait = ["sudo", "timeout", "-k", "5", f"{seconds:g}", *command[1:]], seconds + 15
    program = shutil.which(command[0])  # on Windows npm is npm.cmd
    if not program:
        raise SystemExit(f"There is no {command[0]} here")
    running = subprocess.Popen([program, *command[1:]], start_new_session=sys.platform != "win32")
    try:
        return running.wait(timeout=wait)
    except subprocess.TimeoutExpired:
        end(running)
        return 124  # as `timeout` says it


def main(seconds: float, command: list[str]) -> int:
    for left in (1, 0):
        code = once(command, seconds)
        if code == 0:
            return 0
        why = f"took more than {seconds:g} s" if code in (124, 137) else f"ended with {code}"
        print(
            f"{command[0]} {why}. {'Once more' if left else 'That was the second try'}", flush=True
        )
    return code


if __name__ == "__main__":
    raise SystemExit(main(float(sys.argv[1]), sys.argv[2:]))
