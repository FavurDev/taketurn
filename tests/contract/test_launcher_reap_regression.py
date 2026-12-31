"""Regression tests for TD-521 (CRLF SHA-gate) and TD-522 (launcher reap).

Covers compute_vector_sha1 CRLF normalization and the infallible
launcher _reap cleanup paths with bounded, headless tests.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import cast

import pytest

from tests.contract.launcher import FixtureLauncher, _reap
from tests.contract.test_ttic_matrix import _VECTOR_PATH, _VECTOR_SHA1, compute_vector_sha1

_PINNED_SHA1 = "e9afce6151964bce028916d1af94e7262d570ed5"


def test_vector_sha1_gate_crlf_normalized(tmp_path: Path) -> None:
    # Arrange
    canonical = _VECTOR_PATH.read_bytes().replace(b"\r\n", b"\n")
    crlf_bytes = canonical.replace(b"\n", b"\r\n")
    target = tmp_path / "ttic-vector-crlf.json"
    target.write_bytes(crlf_bytes)
    # Act
    digest = compute_vector_sha1(target)
    # Assert
    assert digest == _VECTOR_SHA1
    assert digest == _PINNED_SHA1


def test_vector_sha1_raw_fails_on_crlf(tmp_path: Path) -> None:
    # Arrange
    canonical = _VECTOR_PATH.read_bytes().replace(b"\r\n", b"\n")
    crlf_bytes = canonical.replace(b"\n", b"\r\n")
    target = tmp_path / "ttic-vector-crlf.json"
    target.write_bytes(crlf_bytes)
    # Act
    raw_digest = hashlib.sha1(target.read_bytes()).hexdigest()
    # Assert
    assert raw_digest != _VECTOR_SHA1


@pytest.mark.flaky(reruns=3)
def test_fixture_launcher_reaps_nonterminating_stub(tmp_path: Path) -> None:
    # Arrange
    run_spec = {"run": [sys.executable, "-c", "import time; time.sleep(60)"]}
    (tmp_path / "run.json").write_text(json.dumps(run_spec), encoding="utf-8")
    launcher = FixtureLauncher(timeout_seconds=0.25)
    # Act
    start = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        launcher.launch_and_reap(tmp_path, env_vars={}, timeout_override=0.25)
    elapsed = time.monotonic() - start
    # Assert
    assert elapsed < 15.0, f"reap took too long: {elapsed:.2f}s"


class _StubProc:
    def __init__(self) -> None:
        self.kill_calls = 0
        self.wait_calls = 0

    def poll(self) -> None:
        return None

    def kill(self) -> None:
        self.kill_calls += 1

    def wait(self, timeout: float | None = None) -> int:
        self.wait_calls += 1
        raise subprocess.TimeoutExpired(cmd="stub", timeout=timeout or 0.0)


class _CompletedProc:
    def __init__(self) -> None:
        self.kill_calls = 0

    def poll(self) -> int:
        return 0

    def kill(self) -> None:
        self.kill_calls += 1

    def wait(self, timeout: float | None = None) -> int:
        return 0


def test_reap_infallible_when_wait_times_out() -> None:
    # Arrange
    proc = _StubProc()
    # Act
    _reap(cast("subprocess.Popen[str]", proc), wait_timeout=0.05)
    # Assert
    assert proc.kill_calls >= 2
    assert proc.wait_calls >= 2


def test_reap_noop_on_none_or_completed_proc() -> None:
    # Arrange
    completed = _CompletedProc()
    # Act
    _reap(None)
    _reap(cast("subprocess.Popen[str]", completed))
    # Assert
    assert completed.kill_calls == 0
