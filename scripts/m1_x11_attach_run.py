# Phase 1 Sprint 4 one-shot X11 driver; not a product utility (throwaway-helper header).
"""M1 X11 attach one-shot driver (host-side, stdlib only)."""
from __future__ import annotations

import datetime
import json
import re
import subprocess
from pathlib import Path

CONTAINER = "tt-x11"
WORKDIR = "/workspace"
RUN_TIMEOUT_S = 220
HARNESS = "-m spikes.s2_blackbox_attach --platform linux --assert --evidence-name s2_x11.json"
RUN_ID_RE = re.compile(r"^RUN_ID=(\S+)", re.MULTILINE)


def build_exec_script() -> str:
    lines = [
        "set -e",
        "if ! pgrep -x Xvfb >/dev/null 2>&1; then Xvfb :1 -screen 0 1280x1024x24 & sleep 2; fi",
        "if ! pgrep -x openbox >/dev/null 2>&1; then DISPLAY=:1 openbox & sleep 1; fi",
        "xrandr --display :1 -s 1280x1024 || true",
        "export DISPLAY=:1 SDL_VIDEODRIVER=x11 SDL_AUDIODRIVER=dummy PYTHONPATH=/workspace",
        "cd /workspace",
        "timeout 220 /lsiopy/bin/python " + HARNESS,
        "EC=$?",
        "echo EXIT=$EC",
        "exit $EC",
    ]
    return "\n".join(lines) + "\n"


def build_plan(container=CONTAINER, run_id="<RUN_ID>"):
    script = build_exec_script()
    return [
        ["docker", "cp", "src/taketurn", f"{container}:/workspace/src/taketurn"],
        ["docker", "cp", "demos/2048game", f"{container}:/workspace/demos/2048game"],
        ["docker", "exec", container, "sh", "-c", script],
        ["docker", "cp", f"{container}:/workspace/.taketurn/runs/{run_id}", f"demos/2048game/taketurn-demo/.taketurn/runs/{run_id}"],
        ["docker", "cp", f"{container}:/workspace/spikes/out/s2_x11.json", "demos/2048game/taketurn-demo/spikes/out/s2_x11.json"],
        ["docker", "cp", f"{container}:/workspace/docs/img/s2-x11.png", "demos/2048game/taketurn-demo/docs/img/s2-x11.png"],
        ["docker", "inspect", "--format", "{{.Image}}", container],
        ["docker", "image", "inspect", "--format", "{{json .RepoDigests}}", container],
    ]


def parse_run_id(text):
    m = RUN_ID_RE.search(text or "")
    return m.group(1) if m else None


def main(runner=None):
    run = runner or subprocess.run
    start = datetime.datetime.now(datetime.timezone.utc).isoformat()
    plan = build_plan()
    # copy-in
    for argv in plan[:2]:
        run(argv, capture_output=True, text=True, timeout=120)
    exec_argv = plan[2]
    proc = run(exec_argv, capture_output=True, text=True, timeout=RUN_TIMEOUT_S + 60)
    rc = proc.returncode
    run_id = parse_run_id(getattr(proc, "stdout", ""))
    copied = []
    if rc == 0 and run_id:
        for argv in build_plan(run_id=run_id)[3:6]:
            r = run(argv, capture_output=True, text=True, timeout=120)
            copied.append({"argv": argv, "rc": r.returncode})
    insp = run(plan[6], capture_output=True, text=True, timeout=30)
    dig = run(plan[7], capture_output=True, text=True, timeout=30)
    summary = {"container": CONTAINER, "exec_argv": exec_argv, "exec_exit": rc,
               "run_id": run_id, "image": (insp.stdout or "").strip(),
               "digests": (dig.stdout or "").strip(), "copied": copied,
               "start": start, "end": datetime.datetime.now(datetime.timezone.utc).isoformat()}
    Path("tmp").mkdir(exist_ok=True)
    Path("tmp/m1_x11_driver_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"RUN_ID={run_id}" if run_id else "RUN_ID=")
    return 0 if (rc == 0 and run_id) else 1


if __name__ == "__main__":
    raise SystemExit(main())
