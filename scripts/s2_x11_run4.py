"""Throwaway helper: rerun S2 X11 harness with generous launch timeout (not a product utility)."""

import subprocess

CMD = [
    "docker",
    "exec",
    "-e",
    "DISPLAY=:1",
    "-w",
    "/workspace/demos/2048game/taketurn-demo",
    "tt-x11",
    ".venv/bin/python",
    "-u",
    "-m",
    "spikes.s2_blackbox_attach",
    "--platform",
    "linux",
    "--assert",
    "--launch-timeout",
    "120",
]

proc = subprocess.run(CMD, capture_output=True, text=True, timeout=280)
print("RC=", proc.returncode)
out = proc.stdout or ""
err = proc.stderr or ""
print("--- STDOUT (last 60 lines) ---")
print("\n".join(out.splitlines()[-60:]))
print("--- STDERR (last 30 lines) ---")
print("\n".join(err.splitlines()[-30:]))
