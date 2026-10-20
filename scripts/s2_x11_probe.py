"""Throwaway helper: probe container python env (not a product utility)."""

import subprocess

PROBES = [
    ["docker", "exec", "tt-x11", "which", "python3.13"],
    ["docker", "exec", "tt-x11", "ls", "/root/.local/share/uv/python"],
    [
        "docker",
        "exec",
        "-w",
        "/workspace/demos/2048game/taketurn-demo",
        "tt-x11",
        "poetry",
        "env",
        "list",
    ],
    [
        "docker",
        "exec",
        "-w",
        "/workspace/demos/2048game/taketurn-demo",
        "tt-x11",
        "poetry",
        "env",
        "info",
        "-p",
    ],
]

for cmd in PROBES:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    print("$", " ".join(cmd))
    print("RC=", proc.returncode)
    print((proc.stdout or "").strip()[:800])
    print((proc.stderr or "").strip()[-400:])
    print("=" * 60)
