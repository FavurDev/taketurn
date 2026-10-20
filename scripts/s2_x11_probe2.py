"""Throwaway helper: probe container venv + uv pythons (not a product utility)."""

import subprocess

PROBES = [
    [
        "docker",
        "exec",
        "-w",
        "/workspace/demos/2048game/taketurn-demo",
        "tt-x11",
        "poetry",
        "env",
        "info",
    ],
    ["docker", "exec", "tt-x11", "which", "uv"],
    ["docker", "exec", "tt-x11", "uv", "python", "list", "--only-installed"],
    ["docker", "exec", "tt-x11", "ls", "/workspace/demos/2048game/taketurn-demo/.venv/bin"],
]

for cmd in PROBES:
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    print("$", " ".join(cmd))
    print("RC=", proc.returncode)
    print((proc.stdout or "").strip()[:1500])
    print((proc.stderr or "").strip()[-600:])
    print("=" * 60)
