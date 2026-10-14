"""DR-007 one-shot X11 remediation driver (host-side, stdlib only)."""

import subprocess
import urllib.request


def run(cmd, timeout=120):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    return p.returncode, p.stdout[-4000:], p.stderr[-4000:]


print("=== PREFLIGHT ===")
rc, out, _ = run(["docker", "ps", "--filter", "name=tt-x11"])
print(out)
rc, out, _ = run(["docker", "images", "ghcr.io/linuxserver/baseimage-selkies"])
print(out[:2000])
try:
    with urllib.request.urlopen("http://127.0.0.1:3000/", timeout=10) as r:
        print("VIEWER HTTP:", r.status)
except Exception as e:
    print("VIEWER HTTP FAIL:", e)

print("=== SEED ===")
rc, out, err = run(
    ["docker", "cp", "demos/2048game/taketurn-demo/spikes", "tt-x11:/tmp/s2seed"], timeout=120
)
print("cp spikes rc=", rc, out[-500:], err[-500:])
rc, out, err = run(["docker", "cp", "src", "tt-x11:/tmp/s2seed_src"], timeout=180)
print("cp src rc=", rc, out[-500:], err[-500:])

print("=== SINGLE EXEC RUN ===")
cmd = (
    "cd /tmp && ls s2seed && DISPLAY=:1 "
    "python3 s2seed/s2_blackbox_attach.py --platform linux --assert"
)
rc, out, err = run(["docker", "exec", "tt-x11", "sh", "-c", cmd], timeout=300)
print("RUN rc=", rc)
print("--- stdout ---")
print(out)
print("--- stderr ---")
print(err)
