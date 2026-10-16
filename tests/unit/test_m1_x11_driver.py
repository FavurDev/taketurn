"""Headless tests for scripts/m1_x11_attach_run.py (fake runner, no docker)."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location("m1_x11_attach_run", str(ROOT / "scripts" / "m1_x11_attach_run.py"))
assert _SPEC is not None and _SPEC.loader is not None
drv = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(drv)


class FakeProc:
    def __init__(self, rc=0, out="", err=""):
        self.returncode = rc
        self.stdout = out
        self.stderr = err


def test_single_noninteractive_exec_ordering():
    plan = drv.build_plan()
    execs = [a for a in plan if len(a) > 1 and a[0] == "docker" and a[1] == "exec"]
    assert len(execs) == 1
    assert "-i" not in execs[0] and "-t" not in execs[0] and "-it" not in execs[0]
    idx = plan.index(execs[0])
    assert all(a[1] == "cp" for a in plan[:idx][:2])
    assert all(a[1] in ("cp", "inspect", "image") for a in plan[idx + 1:])


def test_script_lf_and_flags():
    s = drv.build_exec_script()
    assert "\r" not in s
    assert "-m spikes.s2_blackbox_attach --platform linux --assert --evidence-name s2_x11.json" in s
    assert "DISPLAY=:1" in s and "SDL_VIDEODRIVER=x11" in s and "SDL_AUDIODRIVER=dummy" in s
    assert "pgrep" in s


def test_run_id_copyout_and_summary(tmp_path, monkeypatch):
    monkeypatch.chdir(ROOT)
    calls = []

    def fake(argv, **kw):
        calls.append(argv)
        if argv[1] == "exec":
            return FakeProc(0, "RUN_ID=run_abc\n")
        if argv[1] == "inspect":
            return FakeProc(0, "sha256:img\n")
        if argv[1] == "image":
            return FakeProc(0, '["digest"]\n')
        return FakeProc(0, "")

    assert drv.main(runner=fake) == 0
    assert any(".taketurn/runs/run_abc" in " ".join(a) for a in calls)
    summary = json.loads((ROOT / "tmp/m1_x11_driver_summary.json").read_text())
    assert summary["run_id"] == "run_abc" and "digest" in summary["digests"]


def test_failure_no_copyout_no_retry(tmp_path, monkeypatch):
    monkeypatch.chdir(ROOT)
    calls = []

    def fake(argv, **kw):
        calls.append(argv)
        if argv[1] == "exec":
            return FakeProc(1, "boom\n")
        if argv[1] in ("inspect", "image"):
            return FakeProc(0, "x\n")
        return FakeProc(0, "")

    assert drv.main(runner=fake) != 0
    assert not [a for a in calls if a[1] == "cp" and ".taketurn/runs" in " ".join(a)]
    assert [a for a in calls if a[1] == "exec"].__len__() == 1
    summary = json.loads((ROOT / "tmp/m1_x11_driver_summary.json").read_text())
    assert summary["run_id"] is None and summary["exec_exit"] == 1


def test_missing_run_id_no_copyout(monkeypatch):
    monkeypatch.chdir(ROOT)
    calls = []

    def fake(argv, **kw):
        calls.append(argv)
        if argv[1] == "exec":
            return FakeProc(0, "no id here\n")
        if argv[1] in ("inspect", "image"):
            return FakeProc(0, "x\n")
        return FakeProc(0, "")

    assert drv.main(runner=fake) != 0
    assert not [a for a in calls if a[1] == "cp" and ".taketurn/runs" in " ".join(a)]

def test_copyin_excludes_venv_spike_and_cache_noise():
    plan = drv.build_plan()
    exec_idx = next(i for i, a in enumerate(plan) if len(a) > 1 and a[1] == "exec")
    copy_ins = [a for a in plan[:exec_idx] if len(a) > 1 and a[1] == "cp"]
    assert len(copy_ins) >= 2
    allowed = {"src/taketurn"} | set(drv.COPY_IN_SUBTREES)
    for argv in copy_ins:
        src = argv[2]
        assert ".venv-spike" not in src
        assert "__pycache__" not in src
        assert "/.git" not in src and not src.endswith(".git")
        assert src in allowed, f"unexpected copy-in source: {src}"
    assert not any(
        len(a) > 2 and a[1] == "cp" and a[2] == "demos/2048game" for a in plan
    )
    assert not any(
        len(a) > 2 and a[1] == "cp" and a[2] == "demos/2048game/taketurn-demo" for a in plan
    )
    assert drv.COPY_IN_TIMEOUT_S == 300
    assert drv.RUN_TIMEOUT_S == 220
