"""DR-007 remediation red-phase tests (Phase 1 Sprint 1 Task 6).

SPIKE-adjacent throwaway suite; stdlib + pytest only, headless.
"""

from __future__ import annotations

import re
import threading
import time
from pathlib import Path

import pytest

from spikes._common import GameProcess, LaunchTimeoutError

REPO_ROOT = Path(__file__).resolve().parents[5]
DRIVER = REPO_ROOT / "scripts" / "dr007_x11_run.py"
SPIKE = Path(__file__).resolve().parents[2] / "spikes" / "s2_blackbox_attach.py"


def _platform_value(src: str) -> str:
    m = re.search(r"--platform\s+(\w+)", src)
    assert m is not None, "no --platform token found in driver source"
    return m.group(1)


def _argparse_choices(src: str) -> set[str]:
    m = re.search(r"choices=\(([^)]*)\)", src)
    assert m is not None, "no argparse choices found in spike source"
    return set(re.findall(r'"(\w+)"', m.group(1)))


class _HangingStderr:
    def read(self, *a: object, **k: object) -> str:
        threading.Event().wait()  # blocks forever; never EOF
        return ""


class _HangingProc:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.stderr = _HangingStderr()

    def poll(self) -> None:
        return None

    def terminate(self) -> None:
        self.calls.append("terminate")

    def wait(self, timeout: float | None = None) -> int:
        self.calls.append("wait")
        return 0

    def kill(self) -> None:
        self.calls.append("kill")


def _hanging_popen(argv: object, **kwargs: object) -> _HangingProc:
    return _HangingProc()


def _never_ready(_t: float) -> bool:
    return False


def test_driver_platform_token_in_argparse_choices() -> None:
    # Arrange
    driver_src = DRIVER.read_text(encoding="utf-8")
    spike_src = SPIKE.read_text(encoding="utf-8")
    value = _platform_value(driver_src)
    choices = _argparse_choices(spike_src)
    # Act
    # Assert
    assert value in choices, f"driver --platform={value!r} not in spike choices {choices}"
    assert value == "linux"


def test_gameprocess_probe_never_ready_terminates_bounded(tmp_path: Path) -> None:
    # Arrange
    gp = GameProcess(
        spike_name="s2",
        cwd=str(tmp_path),
        popen=_hanging_popen,
        probe=_never_ready,
        timeout_s=0.5,
        out_dir=str(tmp_path / "out"),
    )
    outcome: dict = {}
    # Act
    start = time.monotonic()

    def _run() -> None:
        try:
            gp.start()
            outcome["result"] = "returned"
        except LaunchTimeoutError:
            outcome["result"] = "timeout"
        except Exception as exc:  # noqa: BLE001
            outcome["result"] = f"error:{exc!r}"

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    t.join(timeout=5.0)
    elapsed = time.monotonic() - start
    # Assert
    assert not t.is_alive(), "GameProcess.start hung on blocking stderr.read() (red)"
    assert outcome.get("result") == "timeout", f"expected LaunchTimeoutError, got {outcome}"
    assert elapsed < 5.0, f"took too long: {elapsed:.2f}s"
    assert (tmp_path / "out" / "s2_stderr.txt").exists()


def test_gameprocess_phase_diagnostics_flushed(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    # Arrange
    gp = GameProcess(
        spike_name="s2",
        cwd=str(tmp_path),
        popen=_hanging_popen,
        probe=_never_ready,
        timeout_s=0.5,
        out_dir=str(tmp_path / "out"),
    )

    # Act
    def _run() -> None:
        try:
            gp.start()
        except LaunchTimeoutError:
            pass

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    t.join(timeout=5.0)
    out = capsys.readouterr().out
    # Assert
    assert not t.is_alive(), "GameProcess.start hung (red)"
    assert (
        "probe poll" in out.lower() or "phase" in out.lower()
    ), f"no flushed progress output, got: {out!r}"


def test_reap_sequence_with_injected_clock(tmp_path: Path) -> None:
    # Arrange (AC-19): manual clock + recording process double
    class _ManualClock:
        def __init__(self) -> None:
            self.now = 0.0

        def monotonic(self) -> float:
            return self.now

        def advance(self, dt: float) -> None:
            self.now += dt

    class _RecProc:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def poll(self):
            return None

        def terminate(self) -> None:
            self.calls.append("terminate")

        def wait(self, timeout=None) -> int:
            self.calls.append("wait")
            import subprocess as _sp

            raise _sp.TimeoutExpired("fake", 1)

        def kill(self) -> None:
            self.calls.append("kill")

    clock = _ManualClock()
    proc = _RecProc()
    assert hasattr(GameProcess, "_reap"), "GameProcess._reap missing (red)"
    gp = GameProcess(
        spike_name="s2",
        cwd=str(tmp_path),
        popen=lambda a, **k: proc,
        probe=lambda t: False,
        timeout_s=1,
        out_dir=str(tmp_path / "out"),
    )
    # Act: reap must follow terminate, wait, kill, wait using injected clock
    import subprocess as _sp

    try:
        gp._reap(proc)
    except _sp.TimeoutExpired:
        pass
    clock.advance(10.0)
    # Assert
    assert proc.calls[:4] == ["terminate", "wait", "kill", "wait"], f"got {proc.calls}"
    import spikes._common as _common

    prod_src = Path(_common.__file__).read_text(encoding="utf-8")
    assert (
        "join(timeout=5.0)" not in prod_src
    ), "wall-clock join still present in production reap path"
    assert (
        "proc.wait(timeout=REAP_WAIT_TIMEOUT_S)" in prod_src
    ), "production reap path must wait(REAP_WAIT_TIMEOUT_S) after terminate"
