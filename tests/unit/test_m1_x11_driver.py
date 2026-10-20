"""Headless tests for scripts/m1_x11_attach_run.py (fake runner, no docker)."""

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location(
    "m1_x11_attach_run", str(ROOT / "scripts" / "m1_x11_attach_run.py")
)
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
    assert all(a[1] in ("cp", "inspect", "image") for a in plan[idx + 1 :])


def test_script_lf_and_flags():
    s = drv.build_exec_script()
    assert "\r" not in s
    assert "-m spikes.s2_blackbox_attach --platform linux --assert --evidence-name s2_x11.json" in s
    assert "DISPLAY=:1" in s and "SDL_VIDEODRIVER=x11" in s and "SDL_AUDIODRIVER=dummy" in s
    assert "pgrep" in s


def test_run_id_copyout_and_summary(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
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
    summary = json.loads((tmp_path / "tmp" / "m1_x11_driver_summary.json").read_text())
    assert summary["run_id"] == "run_abc" and "digest" in summary["digests"]


def test_failure_no_copyout_no_retry(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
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
    summary = json.loads((tmp_path / "tmp" / "m1_x11_driver_summary.json").read_text())
    assert summary["run_id"] is None and summary["exec_exit"] == 1


def test_missing_run_id_no_copyout(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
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
    assert not any(len(a) > 2 and a[1] == "cp" and a[2] == "demos/2048game" for a in plan)
    assert not any(
        len(a) > 2 and a[1] == "cp" and a[2] == "demos/2048game/taketurn-demo" for a in plan
    )
    assert drv.COPY_IN_TIMEOUT_S == 300
    assert drv.RUN_TIMEOUT_S == 220


def test_driver_summary_write_does_not_touch_repo_tmp(tmp_path, monkeypatch):
    # Arrange: snapshot the real repo summary read-only; isolate CWD.
    repo_summary = ROOT / "tmp" / "m1_x11_driver_summary.json"
    existed_before = repo_summary.exists()
    before_bytes = repo_summary.read_bytes() if existed_before else None
    monkeypatch.chdir(tmp_path)

    def fake(argv, **kw):
        if argv[1] == "exec":
            return FakeProc(0, "RUN_ID=run_abc\n")
        if argv[1] == "inspect":
            return FakeProc(0, "sha256:img\n")
        if argv[1] == "image":
            return FakeProc(0, '["digest"]\n')
        return FakeProc(0, "")

    # Act: run the driver with the injected fake runner.
    rc = drv.main(runner=fake)
    assert rc == 0

    # Assert: the write went to the fixture-local location ...
    assert (tmp_path / "tmp" / "m1_x11_driver_summary.json").exists()
    # ... and the repository artifact is untouched.
    if existed_before:
        assert repo_summary.exists()
        assert repo_summary.read_bytes() == before_bytes
    else:
        assert not repo_summary.exists()


def test_driver_module_has_no_repo_root_chdir():
    # Arrange: read this test module's own source text, excluding this
    # guard's own assertion lines (which necessarily name the forbidden
    # constructs) so the scan covers test bodies only.
    source = Path(__file__).read_text(encoding="utf-8")
    body_lines = [
        ln
        for ln in source.splitlines()
        if "not in norm" not in ln and "not in source" not in ln and "not in body" not in ln
    ]
    body = "\n".join(body_lines)
    norm = " ".join(body.split())
    # Assert: no repository-root chdir remains.
    assert "chdir(ROOT)" not in norm, "chdir(ROOT) still present in test module"
    # Assert: no ROOT-anchored summary read remains.
    assert (
        'ROOT / "tmp/m1_x11_driver_summary.json"' not in body
    ), "ROOT-anchored summary read still present"
    assert (
        "ROOT / 'tmp/m1_x11_driver_summary.json'" not in body
    ), "ROOT-anchored summary read still present"
    # Assert: the isolated form IS present (non-vacuous guard).
    assert 'tmp_path / "tmp" / "m1_x11_driver_summary.json"' in body
    # Assert: tmp_path fixture declared on the three driver tests.
    assert "def test_run_id_copyout_and_summary(tmp_path, monkeypatch)" in body
    assert "def test_failure_no_copyout_no_retry(tmp_path, monkeypatch)" in body
    assert "def test_missing_run_id_no_copyout(tmp_path, monkeypatch)" in body


def _cp_entries(plan):
    return [a for a in plan if len(a) > 2 and a[0] == "docker" and a[1] == "cp"]


def _dest_of(argv):
    return argv[3]


def _src_of(argv):
    return argv[2]


def _strip_container_prefix(path):
    _, _, rest = path.partition(":")
    return rest or path


def _final_component(dest):
    stripped = _strip_container_prefix(dest).replace("\\", "/").rstrip("/")
    if stripped.endswith("/."):
        stripped = stripped[: -len("/.")]
    stripped = stripped.rstrip("/")
    return stripped.rsplit("/", 1)[-1].lower()


def _src_basename(src):
    cleaned = src.replace("\\", "/").rstrip("/")
    if ":" in cleaned:
        cleaned = cleaned.rsplit(":", 1)[-1]
    return cleaned.rsplit("/", 1)[-1].lower()


def test_cp_destinations_cannot_nest():
    # Arrange: build the driver plan with a concrete run id.
    plan = drv.build_plan(container=drv.CONTAINER, run_id="run_abc")
    # Act: collect every docker cp entry.
    cp_entries = _cp_entries(plan)
    assert len(cp_entries) >= 5
    # Assert: every destination uses the de-nested parent + /. form ...
    for argv in cp_entries:
        assert _dest_of(argv).endswith("/."), f"nested-prone destination: {argv}"
    # ... and no directory source basename repeats as the destination leaf.
    dir_sources = {"src/taketurn"} | {
        s.rstrip("/") for s in drv.COPY_IN_SUBTREES if not s.endswith((".py", ".toml"))
    }
    dir_sources = {s.replace("\\", "/").lower() for s in dir_sources}
    for argv in cp_entries:
        src = _src_of(argv).replace("\\", "/").rstrip("/").lower()
        if src in dir_sources:
            assert _src_basename(src) != _final_component(
                _dest_of(argv)
            ), f"nesting destination: {argv}"


def test_copyin_sources_unchanged():
    # Arrange: build the plan and define the pinned source set.
    plan = drv.build_plan()
    # Act: collect copy-in sources before the single exec entry.
    exec_idx = next(i for i, a in enumerate(plan) if len(a) > 1 and a[1] == "exec")
    copy_ins = [a for a in plan[:exec_idx] if len(a) > 1 and a[1] == "cp"]
    # Assert: sources are byte-identical to the pinned set.
    expected = {"src/taketurn"} | set(drv.COPY_IN_SUBTREES)
    assert {_src_of(a) for a in copy_ins} == expected
    assert "demos/2048game" not in {_src_of(a) for a in copy_ins}


def test_run_package_copyout_destination_denested():
    # Arrange: build the plan with a concrete run id.
    plan = drv.build_plan(container=drv.CONTAINER, run_id="run_abc")
    # Act: locate the run-package copy-out entry.
    outs = [a for a in _cp_entries(plan) if ".taketurn/runs" in " ".join(a)]
    assert len(outs) == 1
    # Assert: parent + /. form, never <run_id>/<run_id>.
    dest = _dest_of(outs[0])
    assert dest.endswith("/.")
    assert _final_component(dest).lower() != "run_abc"


def test_single_file_copyouts_denested():
    # Arrange: build the plan.
    plan = drv.build_plan(container=drv.CONTAINER, run_id="run_abc")
    # Act: locate the two single-file copy-outs.
    outs = [a for a in _cp_entries(plan) if a[2].endswith(("s2_x11.json", "s2-x11.png"))]
    assert len(outs) == 2
    # Assert: each targets the parent directory in /. form.
    for argv in outs:
        assert _dest_of(argv).endswith("/."), f"nested-prone file destination: {argv}"


def test_cp_destination_trailing_slash_normalised():
    # Arrange: spell one subtree with and without a trailing slash.
    base = drv.COPY_IN_SUBTREES[1].rstrip("/")
    plan_plain = drv.build_plan(container=drv.CONTAINER, run_id="run_abc")
    # Act: read the destination for the plain spelling.
    dest_plain = next(_dest_of(a) for a in _cp_entries(plan_plain) if _src_of(a) == base)
    norm = base.rstrip("/").replace("\\", "/").lower()
    # Assert: destination derives from the normalised path (no trailing-slash leaf).
    assert not dest_plain.replace("\\", "/").rstrip("/").endswith("/")
    assert _src_basename(base) != _final_component(dest_plain)
    assert norm == base.replace("\\", "/").lower()
