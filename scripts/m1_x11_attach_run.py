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
COPY_IN_TIMEOUT_S = 300
# Scoped copy-in subtrees of demos/2048game: excludes bulk .venv-spike tree
# plus __pycache__/.git-style cache noise by never copying the whole tree.
COPY_IN_SUBTREES = [
    "demos/2048game/src",
    "demos/2048game/tests",
    "demos/2048game/conftest.py",
    "demos/2048game/taketurn-demo/spikes",
    "demos/2048game/taketurn-demo/tests",
    "demos/2048game/taketurn-demo/pyproject.toml",
]
HARNESS = "-m spikes.s2_blackbox_attach --platform linux --assert --evidence-name s2_x11.json"
RUN_ID_RE = re.compile(r"^RUN_ID=(\S+)", re.MULTILINE)


DEMO = "/workspace/demos/2048game/taketurn-demo"


def build_exec_script() -> str:
    lines = [
        "set -u",
        "if ! pgrep -x Xvfb >/dev/null 2>&1; then Xvfb :1 -screen 0 1280x1024x24 & sleep 2; fi",
        "if ! pgrep -x openbox >/dev/null 2>&1; then DISPLAY=:1 openbox & sleep 1; fi",
        "xrandr --display :1 -s 1280x1024 || true",
        "export DISPLAY=:1 SDL_VIDEODRIVER=x11 SDL_AUDIODRIVER=dummy",
        "export PYTHONPATH=" + DEMO + ":/workspace/src",
        "cd " + DEMO,
        "/lsiopy/bin/python -V",
        "test -f spikes/s2_blackbox_attach.py || { echo NO_HARNESS; exit 3; }",
        "set +e",
        "timeout 220 /lsiopy/bin/python "
        + HARNESS
        + " >/tmp/s2_x11_stdout.log 2>/tmp/s2_x11_stderr.log",
        "EC=$?",
        "set -u",
        "echo EXIT=$EC",
        "tail -c 4000 /tmp/s2_x11_stderr.log",
        "tail -c 2000 /tmp/s2_x11_stdout.log",
        "echo RUN_ID=$(ls -t .taketurn/runs 2>/dev/null | head -1)",
        "exit $EC",
    ]
    return "\n".join(lines) + "\n"


def _cp_dest_parent(sub):
    """Return the parent directory of a copy source (trailing-slash safe)."""
    norm = sub.replace("\\", "/").rstrip("/")
    parent = norm.rsplit("/", 1)[0] if "/" in norm else "."
    return parent


def build_plan(container=CONTAINER, run_id="<RUN_ID>"):
    script = build_exec_script()
    # IMPLEMENTATION DECISION: every docker cp destination uses the parent +
    # "/." form. Rationale: docker cp copies a source directory INTO an
    # existing destination directory, so leaf-form destinations nest on re-run.
    # Alternatives: pre-copy cleanup exec (forbidden by single-exec invariant).
    copy_in = [["docker", "cp", "src/taketurn", f"{container}:/workspace/src/."]]
    copy_in += [
        ["docker", "cp", sub, f"{container}:/workspace/{_cp_dest_parent(sub)}/."]
        for sub in COPY_IN_SUBTREES
    ]
    return copy_in + [
        ["docker", "exec", container, "sh", "-c", script],
        [
            "docker",
            "cp",
            f"{container}:/workspace/demos/2048game/taketurn-demo/.taketurn/runs/{run_id}",
            "demos/2048game/taketurn-demo/.taketurn/runs/.",
        ],
        [
            "docker",
            "cp",
            f"{container}:/workspace/demos/2048game/taketurn-demo/spikes/out/s2_x11.json",
            "demos/2048game/taketurn-demo/spikes/out/.",
        ],
        [
            "docker",
            "cp",
            f"{container}:/workspace/demos/2048game/taketurn-demo/docs/img/s2-x11.png",
            "demos/2048game/taketurn-demo/docs/img/.",
        ],
        ["docker", "inspect", "--format", "{{.Image}}", container],
        ["docker", "image", "inspect", "--format", "{{json .RepoDigests}}", container],
    ]


def parse_run_id(text):
    m = RUN_ID_RE.search(text or "")
    return m.group(1) if m else None


def _reap_timed_out_child(proc, budget_s):
    """Best-effort kill()+wait() reap of a timed-out child; never raises."""
    try:
        proc.kill()
    except (OSError, AttributeError):
        pass
    try:
        proc.wait(timeout=30)
    except (OSError, AttributeError, subprocess.TimeoutExpired):
        pass


def _run_exec_step(run, exec_argv, timeout_s):
    """Run the single exec step; on timeout reap the child, then re-raise.

    The default runner is driven via Popen+communicate so the timed-out child
    object is available for kill()+wait() reaping (R2.4). Injected runners keep
    the run() call shape. The timeout budget is unchanged.
    """
    if run is subprocess.run:
        child = subprocess.Popen(
            exec_argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        try:
            stdout, stderr = child.communicate(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            _reap_timed_out_child(child, timeout_s)
            raise
        return subprocess.CompletedProcess(exec_argv, child.returncode, stdout, stderr)
    return run(exec_argv, capture_output=True, text=True, timeout=timeout_s)


def main(runner=None):
    run = runner or subprocess.run
    start = datetime.datetime.now(datetime.UTC).isoformat()
    plan = build_plan()
    exec_idx = next(i for i, a in enumerate(plan) if len(a) > 1 and a[1] == "exec")
    # copy-in (scoped subtrees only; never the whole demos/2048game tree)
    for argv in plan[:exec_idx]:
        run(argv, capture_output=True, text=True, timeout=COPY_IN_TIMEOUT_S)
    exec_argv = plan[exec_idx]
    proc = _run_exec_step(run, exec_argv, RUN_TIMEOUT_S + 60)
    rc = proc.returncode
    run_id = parse_run_id(getattr(proc, "stdout", ""))
    copied = []
    if rc == 0 and run_id:
        # docker cp does not create missing parents; ensure the run-package
        # destination parent exists so the "/." form works on clean checkouts.
        Path("demos/2048game/taketurn-demo/.taketurn/runs").mkdir(parents=True, exist_ok=True)
        _full = build_plan(run_id=run_id)
        _ex = next(i for i, a in enumerate(_full) if len(a) > 1 and a[1] == "exec")
        for argv in _full[_ex + 1 : _ex + 4]:
            r = run(argv, capture_output=True, text=True, timeout=120)
            copied.append({"argv": argv, "rc": r.returncode})
    insp = run(plan[exec_idx + 4], capture_output=True, text=True, timeout=30)
    dig = run(plan[exec_idx + 5], capture_output=True, text=True, timeout=30)
    summary = {
        "container": CONTAINER,
        "exec_argv": exec_argv,
        "exec_exit": rc,
        "run_id": run_id,
        "image": (insp.stdout or "").strip(),
        "digests": (dig.stdout or "").strip(),
        "copied": copied,
        "start": start,
        "end": datetime.datetime.now(datetime.UTC).isoformat(),
    }
    Path("tmp").mkdir(exist_ok=True)
    Path("tmp/m1_x11_driver_summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    print(f"RUN_ID={run_id}" if run_id else "RUN_ID=")
    return 0 if (rc == 0 and run_id) else 1


if __name__ == "__main__":
    raise SystemExit(main())
