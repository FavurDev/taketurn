"""Throwaway helper: run the S2 X11 harness inside tt-x11 (not a product utility)."""

import subprocess

CMD = [
    "docker",
    "exec",
    "-e",
    "DISPLAY=:1",
    "-w",
    "/workspace/demos/2048game/taketurn-demo",
    "tt-x11",
    "poetry",
    "run",
    "python",
    "spikes/s2_blackbox_attach.py",
    "--platform",
    "linux",
    "--assert",
]

proc = subprocess.run(CMD, capture_output=True, text=True, timeout=280)
print("RC=", proc.returncode)
out = proc.stdout or ""
err = proc.stderr or ""
print("--- STDOUT (last 60 lines) ---")
print("\n".join(out.splitlines()[-60:]))
print("--- STDERR (last 30 lines) ---")
print("\n".join(err.splitlines()[-30:]))
