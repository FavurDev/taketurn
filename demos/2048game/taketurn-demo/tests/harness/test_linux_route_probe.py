"""Headless unit tests for scripts.linux_route_probe (Phase 5 Sprint 1 Task 6, ADR-510)."""

from __future__ import annotations

import io
import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from harness.secret_scan import CONTROL_TOKEN, mask_value
from scripts import linux_route_probe as lrp

_FIXED_NOW = datetime(2026, 12, 18, 12, 0, 0, tzinfo=UTC)
_UBUNTU_WSL_LIST = "* Ubuntu   Running   2\n  docker-desktop   Stopped   2\n"


class FakeRunner:
    """Scriptable fake runner recording every RouteStep invocation."""

    def __init__(
        self,
        outcomes: dict[str, lrp.StepOutcome] | None = None,
        default: lrp.StepOutcome | None = None,
        argv_outcomes: dict[tuple[str, ...], lrp.StepOutcome] | None = None,
    ) -> None:
        self.outcomes = dict(outcomes or {})
        self.default = default or lrp.StepOutcome(0, "ok\n", "", 0.01)
        self.argv_outcomes = dict(argv_outcomes or {})
        self.calls: list[lrp.RouteStep] = []

    def __call__(self, step: lrp.RouteStep) -> lrp.StepOutcome:
        self.calls.append(step)
        if step.argv in self.argv_outcomes:
            return self.argv_outcomes[step.argv]
        return self.outcomes.get(step.id, self.default)


def fixed_now() -> datetime:
    """Return a fixed UTC timestamp for deterministic probe tests."""
    return _FIXED_NOW


def make_probe(
    runner: FakeRunner,
    tmp_path: Path,
    **kwargs: Any,
) -> tuple[lrp.LinuxRouteProbe, list[str]]:
    """Construct a LinuxRouteProbe with fixed clock and captured emit lines."""
    lines: list[str] = []
    probe = lrp.LinuxRouteProbe(
        run_step=runner,
        known_secrets=kwargs.pop("known_secrets", ()),
        repo_root=kwargs.pop("repo_root", tmp_path),
        now=kwargs.pop("now", fixed_now),
        emit=kwargs.pop("emit", lines.append),
        **kwargs,
    )
    return probe, lines


def written_record(tmp_path: Path, record: lrp.LinuxRouteRecord) -> dict[str, Any]:
    """Write record to tmp_path and return the parsed JSON dictionary."""
    json_path, _md_path = lrp.write_linux_route_record(record, tmp_path)
    return json.loads(json_path.read_text(encoding="utf-8"))


# TEST 1 — AC-1
def test_d1_failure_closes_docker_and_probe_attempts_w1(tmp_path: Path) -> None:
    # Arrange
    runner = FakeRunner(
        outcomes={
            "D1": lrp.StepOutcome(
                1,
                "",
                "failed to connect to the docker API at npipe:////./pipe/docker_engine",
                0.2,
            ),
            "W1": lrp.StepOutcome(1, "", "wsl subsystem unavailable", 0.1),
        }
    )
    probe, _lines = make_probe(runner, tmp_path)
    # Act
    record = probe.probe()
    # Assert
    docker_route = record.routes[0]
    wsl2_route = record.routes[1]
    assert docker_route.route == "docker"
    assert docker_route.verdict == "closed"
    assert docker_route.closed_at_step == "D1"
    assert [step.id for step in docker_route.steps] == ["D1"]
    assert docker_route.steps[0].ok is False
    assert "failed to connect to the docker API" in docker_route.steps[0].stderr_excerpt
    assert wsl2_route.route == "wsl2"
    assert runner.calls[1].id == "W1"
    assert wsl2_route.steps[0].id == "W1"
    assert record.ac7_verdict == "b"


# TEST 2 — AC-2
def test_all_docker_steps_succeed_stops_with_wsl2_not_attempted(tmp_path: Path) -> None:
    # Arrange
    runner = FakeRunner(
        outcomes={
            "D1": lrp.StepOutcome(0, "27.1.0\n", "", 0.1),
            "D4": lrp.StepOutcome(0, "RUN_ID=run_x\nRUN_STATUS=passed\n", "", 1.0),
        }
    )
    probe, _lines = make_probe(runner, tmp_path)
    # Act
    record = probe.probe()
    # Assert
    assert record.routes[0].verdict == "open"
    assert record.routes[0].closed_at_step is None
    assert [step.id for step in record.routes[0].steps] == ["D1", "D2", "D3", "D4"]
    assert record.routes[1].verdict == "not_attempted"
    assert record.routes[1].steps == ()
    assert not any(call.id.startswith("W") for call in runner.calls)
    assert record.ac7_verdict == "pending"


# TEST 3 — AC-3
def test_timeout_records_exit_minus_one_and_ok_false_quoting_timeout(tmp_path: Path) -> None:
    # Arrange
    runner = FakeRunner(outcomes={"D1": lrp.StepOutcome(-1, "", "timeout after 120s", 120.0)})
    probe, lines = make_probe(runner, tmp_path)
    # Act
    record = probe.probe(routes=("docker",))
    # Assert
    step = record.routes[0].steps[0]
    assert step.exit_code == -1
    assert step.ok is False
    assert "timeout after 120s" in step.stderr_excerpt
    assert record.routes[0].closed_at_step == "D1"
    assert any("STEP=D1 EXIT=-1 OK=false" in line for line in lines)


# TEST 4 — AC-4
def test_seeded_token_in_stdout_is_masked_in_written_record(tmp_path: Path) -> None:
    # Arrange
    seed = CONTROL_TOKEN
    runner = FakeRunner(
        outcomes={
            "D1": lrp.StepOutcome(0, f"server version ok token={seed}\n", "", 0.1),
            "D4": lrp.StepOutcome(0, "RUN_ID=run_x\nRUN_STATUS=passed\n", "", 0.5),
        }
    )
    probe, _lines = make_probe(runner, tmp_path)
    record = probe.probe(routes=("docker",))
    # Act
    payload = written_record(tmp_path, record)
    json_text = (tmp_path / lrp.RECORD_JSON_NAME).read_text(encoding="utf-8")
    md_text = (tmp_path / lrp.RECORD_MD_NAME).read_text(encoding="utf-8")
    # Assert
    masked = mask_value(seed)
    assert seed not in json_text
    assert masked in json_text
    assert masked in payload["routes"][0]["steps"][0]["stdout_excerpt"]
    assert seed not in payload["routes"][0]["steps"][0]["stdout_excerpt"]
    assert seed not in md_text
    assert masked in md_text


# TEST 5 — TR-2
def test_excerpts_over_twenty_lines_are_truncated_per_stream(tmp_path: Path) -> None:
    # Arrange
    stdout_text = "\n".join(f"out-{i}" for i in range(1, 31))
    stderr_text = "\n".join(f"err-{i}" for i in range(1, 26))
    runner = FakeRunner(outcomes={"D1": lrp.StepOutcome(0, stdout_text, stderr_text, 0.1)})
    probe, _lines = make_probe(runner, tmp_path)
    # Act
    record = probe.probe(routes=("docker",))
    # Assert
    step = record.routes[0].steps[0]
    stdout_lines = step.stdout_excerpt.splitlines()
    stderr_lines = step.stderr_excerpt.splitlines()
    assert len(stdout_lines) == 20
    assert stdout_lines[0] == "out-1"
    assert stdout_lines[-1] == "out-20"
    assert "out-21" not in step.stdout_excerpt
    assert len(stderr_lines) == 20
    assert "err-21" not in step.stderr_excerpt


# TEST 6 — TR-3
def test_ac7_verdict_is_b_with_no_open_route() -> None:
    # Arrange
    routes = (
        lrp.RouteRecord("docker", "closed", (), "D1", None),
        lrp.RouteRecord("wsl2", "closed", (), "W1", lrp.WSL2_DEVIATION),
    )
    # Act
    verdict = lrp.compute_ac7_verdict(routes, ())
    empty_verdict = lrp.compute_ac7_verdict((), ())
    # Assert
    assert verdict == "b"
    assert empty_verdict == "b"


# TEST 7 — TR-3
def test_ac7_verdict_is_pending_with_open_route_and_missing_runs() -> None:
    # Arrange
    routes = (
        lrp.RouteRecord("docker", "open", (), None, None),
        lrp.RouteRecord("wsl2", "not_attempted", (), None, lrp.WSL2_DEVIATION),
    )
    runs = (
        lrp.RouteRun(
            "clip_01_blackbox",
            "cmd",
            "linux-x11",
            "tt-x11",
            0,
            "run_1",
            "passed",
            ("index.json",),
        ),
    )
    # Act
    partial_verdict = lrp.compute_ac7_verdict(routes, runs)
    empty_runs_verdict = lrp.compute_ac7_verdict(routes, ())
    # Assert
    assert partial_verdict == "pending"
    assert empty_runs_verdict == "pending"


# TEST 8 — TR-3
def test_ac7_verdict_is_a_only_when_all_required_runs_are_present() -> None:
    # Arrange
    routes = (
        lrp.RouteRecord("docker", "open", (), None, None),
        lrp.RouteRecord("wsl2", "not_attempted", (), None, lrp.WSL2_DEVIATION),
    )
    all_runs = tuple(
        lrp.RouteRun(
            name,
            "cmd",
            "linux-x11",
            "tt-x11",
            0,
            f"run_{i}",
            "passed",
            ("index.json",),
        )
        for i, name in enumerate(lrp.REQUIRED_RUN_SCRIPTS)
    )
    empty_listing_runs = (
        lrp.RouteRun(
            lrp.REQUIRED_RUN_SCRIPTS[0],
            "cmd",
            "linux-x11",
            "tt-x11",
            0,
            "run_0",
            "passed",
            (),
        ),
        *all_runs[1:],
    )
    # Act
    full_verdict = lrp.compute_ac7_verdict(routes, all_runs)
    missing_one_verdict = lrp.compute_ac7_verdict(routes, all_runs[:-1])
    empty_listing_verdict = lrp.compute_ac7_verdict(routes, empty_listing_runs)
    # Assert
    assert full_verdict == "a"
    assert missing_one_verdict == "pending"
    assert empty_listing_verdict == "pending"


# TEST 9 — AC-5
def test_dry_run_prints_ordered_plan_and_executes_no_step(tmp_path: Path) -> None:
    # Arrange
    runner = FakeRunner()
    buf = io.StringIO()
    expected_ids = [
        "D1",
        "D2",
        "D2",
        "D3",
        "D4",
        "W1",
        "W2",
        "W3",
        "W4",
        "W4",
        "W5",
        "W5",
        "W6",
        "W6",
        "W6",
        "W7",
        "W8",
    ]
    # Act
    code = lrp.main(
        ["--dry-run"],
        run_step=runner,
        record_dir=tmp_path,
        now=fixed_now,
        stdout=buf,
    )
    # Assert
    lines = buf.getvalue().splitlines()
    assert code == 0
    assert runner.calls == []
    assert lines[-1] == "DRY_RUN=1"
    plan_lines = lines[:-1]
    assert all(
        line.startswith("ROUTE=") and " STEP=" in line and " COMMAND=" in line
        for line in plan_lines
    )
    step_ids = [line.split(" STEP=", 1)[1].split(" COMMAND=", 1)[0] for line in plan_lines]
    assert step_ids == expected_ids
    assert list(tmp_path.iterdir()) == []


# TEST 10 — TR-1
def test_policy_rejected_step_records_exit_minus_two_with_quoted_rejection(
    tmp_path: Path,
) -> None:
    # Arrange
    runner = FakeRunner(
        outcomes={
            "W2": lrp.StepOutcome(0, _UBUNTU_WSL_LIST, "", 0.1),
            "W4": lrp.StepOutcome(-2, "", "policy rejected: sudo requires a password", 0.0),
        }
    )
    probe, _lines = make_probe(runner, tmp_path)
    # Act
    record = probe.probe(routes=("wsl2",))
    # Assert
    wsl2_route = record.routes[1]
    assert record.routes[0].route == "docker"
    assert record.routes[0].verdict == "not_attempted"
    assert wsl2_route.route == "wsl2"
    step = wsl2_route.steps[-1]
    assert step.id == "W4"
    assert step.exit_code == -2
    assert step.ok is False
    assert "policy rejected: sudo requires a password" in step.stderr_excerpt
    assert wsl2_route.closed_at_step == "W4"
    assert wsl2_route.verdict == "closed"
    assert not any("sudo" in call.argv for call in runner.calls)


# TEST 11
def test_w2_distro_discovery_substitutes_placeholder_in_subsequent_steps(
    tmp_path: Path,
) -> None:
    # Arrange
    runner = FakeRunner(
        outcomes={
            "W2": lrp.StepOutcome(0, _UBUNTU_WSL_LIST, "", 0.1),
            "W8": lrp.StepOutcome(0, "RUN_ID=run_w\nRUN_STATUS=passed\n", "", 0.5),
        }
    )
    probe, _lines = make_probe(runner, tmp_path)
    # Act
    record = probe.probe(routes=("wsl2",))
    # Assert
    wsl2_route = record.routes[1]
    assert wsl2_route.verdict == "open"
    assert [step.id for step in wsl2_route.steps] == [
        "W1",
        "W2",
        "W3",
        "W4",
        "W5",
        "W6",
        "W7",
        "W8",
    ]
    w3_call = next(call for call in runner.calls if call.id == "W3")
    assert "Ubuntu" in w3_call.argv
    assert lrp.DISTRO_PLACEHOLDER not in w3_call.argv
    assert "wsl.exe -d Ubuntu -- uname -a" in wsl2_route.steps[2].command


# TEST 12
def test_w4_falls_back_to_install_command_when_probe_fails(tmp_path: Path) -> None:
    # Arrange
    runner = FakeRunner(
        outcomes={
            "W2": lrp.StepOutcome(0, _UBUNTU_WSL_LIST, "", 0.1),
            "W4": lrp.StepOutcome(1, "", "command -v: Xvfb not found", 0.1),
        }
    )
    probe, _lines = make_probe(runner, tmp_path)
    # Act
    record = probe.probe(routes=("wsl2",))
    # Assert
    w4_calls = [call for call in runner.calls if call.id == "W4"]
    wsl2_route = record.routes[1]
    assert len(w4_calls) == 2
    assert "sudo -n apt-get install -y xvfb openbox" in wsl2_route.steps[3].command
    assert wsl2_route.steps[3].exit_code == 1
    assert wsl2_route.closed_at_step == "W4"


# TEST 13
def test_d2_pulls_image_only_when_inspect_fails(tmp_path: Path) -> None:
    # Arrange
    runner = FakeRunner(outcomes={"D2": lrp.StepOutcome(1, "", "No such image", 0.1)})
    probe, _lines = make_probe(runner, tmp_path)
    # Act
    record = probe.probe(routes=("docker",))
    # Assert
    d2_calls = [call for call in runner.calls if call.id == "D2"]
    assert len(d2_calls) == 2
    assert d2_calls[1].argv[:2] == ("docker", "pull")
    assert "docker pull" in record.routes[0].steps[1].command
    assert record.routes[0].closed_at_step == "D2"


# TEST 14 — AC-6, TR-4
def test_record_json_and_md_are_written_atomically_with_the_linux_route_record_shape(
    tmp_path: Path,
) -> None:
    # Arrange
    runner = FakeRunner(outcomes={"D1": lrp.StepOutcome(1, "", "no docker", 0.1)})
    probe, _lines = make_probe(runner, tmp_path)
    record = probe.probe(routes=("docker",))
    replace_calls: list[tuple[Path, Path]] = []

    def tracking_replace(src: Path, dst: Path) -> None:
        replace_calls.append((src, dst))
        os.replace(src, dst)

    # Act
    json_path, md_path = lrp.write_linux_route_record(record, tmp_path, replace=tracking_replace)
    # Assert
    assert json_path.exists()
    assert md_path.exists()
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert set(payload) == {"schema", "host", "order", "routes", "runs", "ac7_verdict"}
    assert payload["schema"] == "taketurn-demo/linux-route-record/1"
    assert payload["order"] == ["docker", "wsl2"]
    assert len(replace_calls) == 2
    assert not any(".tmp-" in p.name for p in tmp_path.iterdir())
    md_text = md_path.read_text(encoding="utf-8")
    assert "ac7_verdict: b" in md_text
    assert record.routes[0].steps[0].command in md_text


# TEST 15
def test_decode_output_and_parse_ubuntu_distro_handle_utf16_and_nul_padding() -> None:
    # Arrange
    utf16 = "* Ubuntu   Stopped   2\r\n".encode("utf-16-le")
    nul_padded = "* Ubuntu   Stopped   2\x00"
    # Act
    decoded = lrp.decode_output(utf16)
    name_from_utf16 = lrp.parse_ubuntu_distro(decoded)
    name_from_nul = lrp.parse_ubuntu_distro(nul_padded)
    # Assert
    assert name_from_utf16 == "Ubuntu"
    assert name_from_nul == "Ubuntu"
    assert lrp.parse_ubuntu_distro("  docker-desktop   Stopped   2") is None
    assert lrp.parse_ubuntu_distro("") is None
    assert lrp.decode_output(b"") == ""


# TEST 16 — TR-4, TR-5
def test_main_returns_two_when_record_cannot_be_written(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Arrange
    blocker = tmp_path / "blocked"
    blocker.write_text("x", encoding="utf-8")
    runner = FakeRunner(outcomes={"D1": lrp.StepOutcome(1, "", "boom", 0.1)})
    buf = io.StringIO()
    # Act
    code = lrp.main(
        ["--route", "docker"],
        run_step=runner,
        record_dir=blocker,
        now=fixed_now,
        stdout=buf,
    )
    # Assert
    captured = capsys.readouterr()
    assert code == 2
    assert "AC7=b" in buf.getvalue()
    assert "harness: LinuxRouteProbe(write_failed):" in captured.err


# TEST 17
def test_step_lines_are_emitted_in_order_with_lowercase_booleans(tmp_path: Path) -> None:
    # Arrange
    runner = FakeRunner(
        outcomes={
            "D1": lrp.StepOutcome(1, "", "no engine", 0.1),
            "W1": lrp.StepOutcome(1, "", "wsl error", 0.1),
        }
    )
    probe, lines = make_probe(runner, tmp_path)
    # Act
    record = probe.probe()
    # Assert
    assert lines == [
        "ROUTE=docker STEP=D1 EXIT=1 OK=false",
        "ROUTE=wsl2 STEP=W1 EXIT=1 OK=false",
    ]
    assert record.ac7_verdict == "b"


# TEST 18
def test_evaluate_step_rules_and_error_paths() -> None:
    # Arrange
    ok = lrp.StepOutcome(0, "27.1.0\n", "", 0.1)
    blank = lrp.StepOutcome(0, "  \n", "", 0.1)
    passed = lrp.StepOutcome(0, "RUN_STATUS=passed\n", "", 0.1)
    timeout = lrp.StepOutcome(-1, "RUN_STATUS=passed\n", "timeout after 120s", 120.0)
    rejected = lrp.StepOutcome(-2, "", "policy rejected: denied", 0.0)
    nonzero = lrp.StepOutcome(1, "", "err", 0.1)
    # Act & Assert
    assert lrp.evaluate_step("D1", ok) is True
    assert lrp.evaluate_step("D1", blank) is False
    assert lrp.evaluate_step("D4", passed) is True
    assert lrp.evaluate_step("D4", ok) is False
    assert lrp.evaluate_step("W2", ok) is False
    assert lrp.evaluate_step("W1", timeout) is False
    assert lrp.evaluate_step("W8", rejected) is False
    assert lrp.evaluate_step("D3", nonzero) is False
    with pytest.raises(ValueError, match="unknown step id"):
        lrp.evaluate_step("X9", ok)


# TEST 19
def test_resolve_step_and_load_known_secrets() -> None:
    # Arrange
    step = lrp.RouteStep("W3", ("wsl.exe", "-d", "<distro>", "--", "uname", "-a"), 120.0)
    plain = lrp.RouteStep("D1", ("docker", "version"), 120.0)
    # Act
    resolved = lrp.resolve_step(step, "Ubuntu")
    same = lrp.resolve_step(plain, None)
    # Assert
    assert resolved.argv == ("wsl.exe", "-d", "Ubuntu", "--", "uname", "-a")
    assert same is plain
    with pytest.raises(ValueError, match="distro"):
        lrp.resolve_step(step, None)
    assert lrp.load_known_secrets({"TAKETURN_SCAN_SECRET": "s3cr3t-value"}) == ("s3cr3t-value",)
    assert lrp.load_known_secrets({}) == ()
    assert lrp.load_known_secrets({"TAKETURN_SCAN_SECRET": "   "}) == ()


# TEST 20 — AC-4
def test_redact_excerpt_masks_several_secrets_on_one_line() -> None:
    # Arrange
    line = f"a={CONTROL_TOKEN} b={CONTROL_TOKEN} c=Authorization: Bearer abcdefgh12345678"
    short = "token=abc"
    text = f"{line}\n{short}"
    # Act
    out = lrp.redact_excerpt(text, ())
    # Assert
    assert CONTROL_TOKEN not in out
    assert "abcdefgh12345678" not in out
    assert out.count(mask_value(CONTROL_TOKEN)) >= 2
    assert out.splitlines()[1] == short
    assert lrp.redact_excerpt("", ()) == ""


# TEST 21 — AC-3, TR-1
def test_subprocess_run_step_maps_timeout_and_policy_rejection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    step = lrp.RouteStep("D1", ("docker", "version"), 120.0)

    def raise_timeout(*_args: Any, **_kwargs: Any) -> Any:
        raise subprocess.TimeoutExpired(cmd="docker", timeout=120.0, output=b"", stderr=b"")

    def raise_permission(*_args: Any, **_kwargs: Any) -> Any:
        raise PermissionError("Access is denied")

    def raise_not_found(*_args: Any, **_kwargs: Any) -> Any:
        raise FileNotFoundError("no docker")

    # Act & Assert — timeout
    monkeypatch.setattr(lrp.subprocess, "run", raise_timeout)
    timeout_outcome = lrp.subprocess_run_step(step)
    assert timeout_outcome.exit_code == -1
    assert "timeout after 120s" in timeout_outcome.stderr

    # Act & Assert — policy rejection
    monkeypatch.setattr(lrp.subprocess, "run", raise_permission)
    rejected_outcome = lrp.subprocess_run_step(step)
    assert rejected_outcome.exit_code == -2
    assert "policy rejected: Access is denied" in rejected_outcome.stderr

    # Act & Assert — command not found
    monkeypatch.setattr(lrp.subprocess, "run", raise_not_found)
    missing_outcome = lrp.subprocess_run_step(step)
    assert missing_outcome.exit_code == 127


# ---------------------------------------------------------------------------
# Phase 6 Sprint 1 Task 8 — helpers and red-first headless tests (M7, AC-9)
# ---------------------------------------------------------------------------

_PHASE6_DIGEST = "ghcr.io/linuxserver/baseimage-selkies@sha256:abc123"
_PHASE6_WSL_LIST = "* Ubuntu-24.04   Running   2\n  docker-desktop   Stopped   2\n"


def seeded_secret_env(monkeypatch: pytest.MonkeyPatch) -> tuple[str, ...]:
    """Seed a deterministic test secret into the environment and return it."""
    secret = "s3cr3t-token-value"
    monkeypatch.setenv("TAKETURN_TEST_TOKEN", secret)
    return (secret,)


def phase6_record_fixture(tmp_path: Path) -> tuple[Path, bytes]:
    """Write a hermetic pre-Phase-6 v1 route record into tmp_path and return (dir, bytes)."""
    record = lrp.LinuxRouteRecord(
        schema=lrp.SCHEMA,
        host={
            "os": "Windows 11",
            "machine": "AMD64",
            "python": "3.13.17",
            "hostname": "test-host",
        },
        order=("docker", "wsl2"),
        routes=(
            lrp.RouteRecord(
                route="docker",
                verdict="closed",
                steps=(
                    lrp.StepRecord(
                        id="D1",
                        command="docker version --format '{{.Server.Version}}'",
                        exit_code=0,
                        stdout_excerpt="27.1.0",
                        stderr_excerpt="",
                        started_utc="2026-12-18T12:00:00Z",
                        elapsed_s=0.1,
                        ok=True,
                    ),
                    lrp.StepRecord(
                        id="D2",
                        command="docker pull ghcr.io/linuxserver/baseimage-selkies:ubunturesolute@sha256:old",
                        exit_code=1,
                        stdout_excerpt="",
                        stderr_excerpt="Error response from daemon: manifest unknown",
                        started_utc="2026-12-18T12:00:01Z",
                        elapsed_s=0.2,
                        ok=False,
                    ),
                ),
                closed_at_step="D2",
                deviation=None,
            ),
            lrp.RouteRecord(
                route="wsl2",
                verdict="closed",
                steps=(
                    lrp.StepRecord(
                        id="W4",
                        command="wsl.exe -d Ubuntu -- sudo -n apt-get install -y xvfb openbox",
                        exit_code=1,
                        stdout_excerpt="",
                        stderr_excerpt="sudo: a password is required",
                        started_utc="2026-12-18T12:00:02Z",
                        elapsed_s=0.1,
                        ok=False,
                    ),
                ),
                closed_at_step="W4",
                deviation=None,
            ),
        ),
        runs=(),
        ac7_verdict="b",
    )
    original_bytes = (
        json.dumps(lrp.record_to_dict(record), indent=2, sort_keys=False, ensure_ascii=False) + "\n"
    ).encode("utf-8")
    target = tmp_path / lrp.RECORD_JSON_NAME
    target.write_bytes(original_bytes)
    return tmp_path, original_bytes


# Route order and stop rules (AC-1 / QAC-1.1000031, R-4)
def test_phase6_route_order_docker_repin_then_wsl2_root(tmp_path: Path) -> None:
    # Arrange — docker-repin closes at R1 so wsl2-root runs second and opens
    runner = FakeRunner(
        outcomes={
            "R1": lrp.StepOutcome(1, "", "docker daemon unavailable", 0.1),
            "W1": lrp.StepOutcome(0, _PHASE6_WSL_LIST, "", 0.1),
            "W7": lrp.StepOutcome(0, "RUN_ID=run_p6\nRUN_STATUS=passed\n", "", 0.5),
        }
    )
    probe = lrp.LinuxRouteProbe(
        run_step=runner,
        repo_root=tmp_path,
        now=fixed_now,
        stdout=io.StringIO(),
    )
    # Act
    attempt = probe.probe_phase6()
    # Assert
    assert [r.route for r in attempt.routes] == ["docker-repin", "wsl2-root"]
    assert runner.calls[0].id == "R1"
    assert runner.calls[1].id == "W1"
    assert attempt.routes[0].verdict == "closed"
    assert attempt.routes[1].verdict == "open"
    assert attempt.runs == ()
    assert attempt.phase == 6
    assert attempt.ac9_verdict == "pending"


def test_phase6_r2_failure_runs_wsl2_root_and_minus_two_is_data(tmp_path: Path) -> None:
    # Arrange
    runner = FakeRunner(
        outcomes={
            "R1": lrp.StepOutcome(0, "27.1.0\n", "", 0.1),
            "R2": lrp.StepOutcome(1, "", "manifest unknown", 0.1),
            "W1": lrp.StepOutcome(0, _PHASE6_WSL_LIST, "", 0.1),
            "W2": lrp.StepOutcome(-2, "", "policy refused", 0.0),
        }
    )
    probe = lrp.LinuxRouteProbe(
        run_step=runner,
        repo_root=tmp_path,
        now=fixed_now,
        stdout=io.StringIO(),
    )
    # Act
    attempt = probe.probe_phase6()
    # Assert
    docker_repin = attempt.routes[0]
    wsl2_root = attempt.routes[1]
    assert docker_repin.route == "docker-repin"
    assert docker_repin.verdict == "closed"
    assert docker_repin.closed_at_step == "R2"
    assert [s.id for s in docker_repin.steps] == ["R1", "R2"]
    assert wsl2_root.route == "wsl2-root"
    assert wsl2_root.verdict == "closed"
    assert wsl2_root.closed_at_step == "W2"
    w2_step = wsl2_root.steps[-1]
    assert w2_step.id == "W2"
    assert w2_step.exit_code == -2
    assert w2_step.ok is False
    assert attempt.ac9_verdict == "b"


def test_phase6_open_first_route_skips_second(tmp_path: Path) -> None:
    # Arrange
    base = FakeRunner(
        outcomes={
            "R1": lrp.StepOutcome(0, "27.1.0\n", "", 0.1),
            "R2": lrp.StepOutcome(0, f"{_PHASE6_DIGEST}\n", "", 0.1),
            "R3": lrp.StepOutcome(0, "container-id\n", "", 0.1),
            "R4": lrp.StepOutcome(0, "RUN_ID=run_p6\nRUN_STATUS=passed\n", "", 0.5),
        }
    )

    def guarded_runner(step: lrp.RouteStep) -> lrp.StepOutcome:
        if step.id.startswith("W"):
            raise AssertionError("wsl2-root must not run")
        return base(step)

    probe = lrp.LinuxRouteProbe(
        run_step=guarded_runner,
        repo_root=tmp_path,
        now=fixed_now,
        stdout=io.StringIO(),
    )
    # Act
    attempt = probe.probe_phase6()
    # Assert
    assert attempt.routes[0].verdict == "open"
    assert attempt.routes[1].verdict == "not_attempted"
    assert attempt.routes[1].steps == ()
    assert attempt.routes[1].closed_at_step is None
    assert attempt.ac9_verdict == "pending"


def test_phase6_timeout_and_policy_exit_codes_recorded_as_data(tmp_path: Path) -> None:
    # Arrange
    runner = FakeRunner(
        outcomes={
            "R1": lrp.StepOutcome(0, "27.1.0\n", "", 0.1),
            "R2": lrp.StepOutcome(-1, "", "timeout", 120.0),
        }
    )
    probe = lrp.LinuxRouteProbe(
        run_step=runner,
        repo_root=tmp_path,
        now=fixed_now,
        stdout=io.StringIO(),
    )
    # Act
    attempt = probe.probe_phase6(routes=("docker-repin",))
    # Assert
    docker_repin = attempt.routes[0]
    assert docker_repin.verdict == "closed"
    assert docker_repin.closed_at_step == "R2"
    r2_step = docker_repin.steps[-1]
    assert r2_step.exit_code == -1
    assert r2_step.ok is False
    assert attempt.ac9_verdict == "b"


# Route tables (R-1, R-2)
def test_docker_repin_plans_order_and_repin_deviation() -> None:
    # Arrange
    plans = lrp.docker_repin_step_plans(Path("/repo"))
    # Act
    plan_ids = [p.id for p in plans]
    r1, r2, r3, r4 = plans
    deviation = lrp.docker_repin_deviation("ghcr.io/x@sha256:abc")
    # Assert
    assert plan_ids == ["R1", "R2", "R3", "R4"]
    assert r1.commands[0].argv[:2] == ("docker", "version")
    assert len(r2.commands) == 2
    assert r2.commands[0].argv == ("docker", "pull", lrp.DOCKER_REPIN_TAG)
    assert r2.commands[1].argv == (
        "docker",
        "image",
        "inspect",
        "--format",
        "{{index .RepoDigests 0}}",
        lrp.DOCKER_REPIN_TAG,
    )
    assert lrp.REPIN_PLACEHOLDER in r3.commands[0].argv
    assert any("clip_01_blackbox" in arg for arg in r4.commands[0].argv)
    assert lrp.DOCKER_REPIN_TAG in deviation
    assert "ghcr.io/x@sha256:abc" in deviation


def test_wsl2_root_plans_order_and_no_sudo() -> None:
    # Arrange
    plans = lrp.wsl2_root_step_plans()
    phase5_wsl2 = lrp.wsl2_step_plans()
    # Act
    plan_ids = [p.id for p in plans]
    all_argvs = [cmd.argv for plan in plans for cmd in plan.commands]
    # Assert
    assert plan_ids == ["W1", "W2", "W3", "W4", "W5", "W6", "W7"]
    assert plans[0].commands[0].argv == ("wsl.exe", "--list", "--verbose")
    w2_argv = plans[1].commands[0].argv
    w3_argv = plans[2].commands[0].argv
    assert "-u" in w2_argv and "root" in w2_argv
    assert "apt-get" in w2_argv and "update" in w2_argv
    assert "-u" in w3_argv and "root" in w3_argv
    assert ("apt-get", "install", "-y", "xvfb", "openbox", "git") == w3_argv[-6:]
    assert all("sudo" not in argv for argv in all_argvs)
    for new_plan, p5_plan in zip(plans[3:], phase5_wsl2[4:], strict=True):
        assert [c.argv for c in new_plan.commands] == [c.argv for c in p5_plan.commands]


def test_extract_repin_digest_edges() -> None:
    # Arrange & Act & Assert
    assert lrp.extract_repin_digest("") is None
    assert lrp.extract_repin_digest("   \n") is None
    assert lrp.extract_repin_digest("no-digest-here\n") is None
    assert lrp.extract_repin_digest("ghcr.io/x@sha256:abc123\n") == "ghcr.io/x@sha256:abc123"
    assert (
        lrp.extract_repin_digest("  ghcr.io/x@sha256:abc123  \nsecond\n")
        == "ghcr.io/x@sha256:abc123"
    )


# v2 append and v1 reader (AC-2 / QAC-1.1000032, R-3, R-4)
def test_append_phase6_attempt_preserves_phase5_keys_byte_identical(tmp_path: Path) -> None:
    # Arrange
    fixture_dir, original_bytes = phase6_record_fixture(tmp_path)
    original_text = original_bytes.decode("utf-8")
    original = json.loads(original_text)
    runner = FakeRunner(
        outcomes={
            "R1": lrp.StepOutcome(1, "", "no docker", 0.1),
            "W1": lrp.StepOutcome(1, "", "no wsl", 0.1),
        }
    )
    probe = lrp.LinuxRouteProbe(
        run_step=runner,
        repo_root=tmp_path,
        now=fixed_now,
        stdout=io.StringIO(),
    )
    attempt = probe.probe_phase6()
    # Act
    path = lrp.append_phase6_attempt(attempt, fixture_dir)
    new_text = path.read_text(encoding="utf-8")
    new = json.loads(new_text)
    # Assert
    assert new["schema"] == lrp.SCHEMA_V2
    assert len(new["attempts"]) == 1
    for key in ("host", "order", "routes", "runs", "ac7_verdict"):
        dumped_new = json.dumps(new[key], indent=2, sort_keys=False, ensure_ascii=False)
        dumped_orig = json.dumps(original[key], indent=2, sort_keys=False, ensure_ascii=False)
        assert dumped_new == dumped_orig
        indented_block = "\n".join(
            f"  {line}" if idx > 0 else f'  "{key}": {line}'
            for idx, line in enumerate(dumped_orig.splitlines())
        )
        assert indented_block in original_text
        assert indented_block in new_text
    entry = new["attempts"][0]
    assert set(entry) == {"phase", "started_utc", "routes", "runs", "ac9_verdict"}
    assert entry["phase"] == 6
    assert entry["runs"] == []


def test_v1_reader_parses_appended_v2_record(tmp_path: Path) -> None:
    # Arrange
    fixture_dir, original_bytes = phase6_record_fixture(tmp_path)
    pristine_v1_path = tmp_path / "pristine-v1.json"
    pristine_v1_path.write_bytes(original_bytes)
    runner = FakeRunner(
        outcomes={
            "R1": lrp.StepOutcome(1, "", "no docker", 0.1),
            "W1": lrp.StepOutcome(1, "", "no wsl", 0.1),
        }
    )
    probe = lrp.LinuxRouteProbe(
        run_step=runner,
        repo_root=tmp_path,
        now=fixed_now,
        stdout=io.StringIO(),
    )
    attempt = probe.probe_phase6()
    v2_path = lrp.append_phase6_attempt(attempt, fixture_dir)
    # Act
    record = lrp.load_linux_route_record(v2_path)
    attempts = lrp.load_phase6_attempts(v2_path)
    v1_attempts = lrp.load_phase6_attempts(pristine_v1_path)
    # Assert
    assert record.ac7_verdict == "b"
    assert record.order == ("docker", "wsl2")
    assert len(record.routes) == 2
    assert len(attempts) == 1
    assert attempts[0].phase == 6
    assert v1_attempts == ()


def test_append_phase6_attempt_refuses_second_phase6_attempt(tmp_path: Path) -> None:
    # Arrange
    fixture_dir, _ = phase6_record_fixture(tmp_path)
    runner = FakeRunner(
        outcomes={
            "R1": lrp.StepOutcome(1, "", "no docker", 0.1),
            "W1": lrp.StepOutcome(1, "", "no wsl", 0.1),
        }
    )
    probe = lrp.LinuxRouteProbe(
        run_step=runner,
        repo_root=tmp_path,
        now=fixed_now,
        stdout=io.StringIO(),
    )
    first = probe.probe_phase6()
    path = lrp.append_phase6_attempt(first, fixture_dir)
    before = path.read_bytes()
    second = probe.probe_phase6()
    # Act & Assert
    with pytest.raises(ValueError, match="already recorded"):
        lrp.append_phase6_attempt(second, fixture_dir)
    assert path.read_bytes() == before


def test_append_phase6_attempt_missing_record_raises(tmp_path: Path) -> None:
    # Arrange
    attempt = lrp.Phase6Attempt(
        phase=6,
        started_utc="2026-12-18T12:00:00Z",
        routes=(),
        runs=(),
        ac9_verdict="b",
    )
    # Act & Assert
    with pytest.raises(FileNotFoundError):
        lrp.append_phase6_attempt(attempt, tmp_path)
    assert list(tmp_path.iterdir()) == []


# Masking (R-6)
def test_phase6_seeded_secret_masked_in_persisted_tail(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    fixture_dir, _ = phase6_record_fixture(tmp_path)
    secrets = seeded_secret_env(monkeypatch)
    runner = FakeRunner(
        outcomes={
            "R1": lrp.StepOutcome(0, "27.1.0\n", "", 0.1),
            "R2": lrp.StepOutcome(
                0,
                "ghcr.io/x@sha256:abc123\n",
                f"token={secrets[0]}\n",
                0.1,
            ),
            "R3": lrp.StepOutcome(0, "cid\n", "", 0.1),
            "R4": lrp.StepOutcome(0, "RUN_ID=run_p6\nRUN_STATUS=passed\n", "", 0.5),
        }
    )
    probe = lrp.LinuxRouteProbe(
        run_step=runner,
        repo_root=tmp_path,
        known_secrets=secrets,
        now=fixed_now,
        stdout=io.StringIO(),
    )
    # Act
    attempt = probe.probe_phase6(routes=("docker-repin",))
    path = lrp.append_phase6_attempt(attempt, fixture_dir)
    persisted_text = path.read_text(encoding="utf-8")
    payload = json.loads(persisted_text)
    # Assert
    masked = mask_value(secrets[0])
    assert secrets[0] not in persisted_text
    r2_stderr = payload["attempts"][0]["routes"][0]["steps"][1]["stderr_excerpt"]
    assert masked in r2_stderr


# CLI over a fake runner (AC-3 / QAC-1.1000033, R-5)
def test_cli_phase6_writes_schema_valid_v2_record_with_ac9_verdict(tmp_path: Path) -> None:
    # Arrange
    fixture_dir, _ = phase6_record_fixture(tmp_path)
    runner = FakeRunner(
        outcomes={
            "R1": lrp.StepOutcome(1, "", "no docker", 0.1),
            "W1": lrp.StepOutcome(1, "", "no wsl", 0.1),
        }
    )
    out = io.StringIO()
    err = io.StringIO()
    # Act
    code = lrp.main(
        ["--route", "phase6", "--output-dir", str(fixture_dir)],
        run_step=runner,
        now=fixed_now,
        stdout=out,
        stderr=err,
    )
    # Assert
    assert code == 0
    assert "AC9=b\n" in out.getvalue()
    assert err.getvalue() == ""
    json_path = fixture_dir / lrp.RECORD_JSON_NAME
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["schema"] == lrp.SCHEMA_V2
    assert len(payload["attempts"]) == 1
    routes = payload["attempts"][0]["routes"]
    assert [r["route"] for r in routes] == ["docker-repin", "wsl2-root"]
    for route in routes:
        for step in route["steps"]:
            assert {"command", "exit_code", "stdout_excerpt", "stderr_excerpt"} <= set(step)
    parsed_v1 = lrp.load_linux_route_record(json_path)
    assert parsed_v1.ac7_verdict == "b"


def test_cli_phase6_open_route_reports_pending(tmp_path: Path) -> None:
    # Arrange
    fixture_dir, _ = phase6_record_fixture(tmp_path)
    base = FakeRunner(
        outcomes={
            "R1": lrp.StepOutcome(0, "27.1.0\n", "", 0.1),
            "R2": lrp.StepOutcome(0, f"{_PHASE6_DIGEST}\n", "", 0.1),
            "R3": lrp.StepOutcome(0, "cid\n", "", 0.1),
            "R4": lrp.StepOutcome(0, "RUN_ID=run_p6\nRUN_STATUS=passed\n", "", 0.5),
        }
    )

    def guarded_runner(step: lrp.RouteStep) -> lrp.StepOutcome:
        if step.id.startswith("W"):
            raise AssertionError("wsl2-root must not run")
        return base(step)

    out = io.StringIO()
    err = io.StringIO()
    # Act
    code = lrp.main(
        ["--route", "phase6", "--output-dir", str(fixture_dir)],
        run_step=guarded_runner,
        now=fixed_now,
        stdout=out,
        stderr=err,
    )
    # Assert
    assert code == 0
    assert "AC9=pending\n" in out.getvalue()
    assert err.getvalue() == ""
    payload = json.loads((fixture_dir / lrp.RECORD_JSON_NAME).read_text(encoding="utf-8"))
    assert payload["attempts"][0]["ac9_verdict"] == "pending"
    assert payload["attempts"][0]["routes"][1]["verdict"] == "not_attempted"


def test_compute_ac9_verdict_pending_and_b() -> None:
    # Arrange
    open_routes = (
        lrp.RouteRecord("docker-repin", "open", (), None, None),
        lrp.RouteRecord("wsl2-root", "not_attempted", (), None, lrp.WSL2_ROOT_DEVIATION),
    )
    closed_routes = (
        lrp.RouteRecord("docker-repin", "closed", (), "R2", None),
        lrp.RouteRecord("wsl2-root", "closed", (), "W2", None),
    )
    # Act
    open_verdict = lrp.compute_ac9_verdict(open_routes)
    closed_verdict = lrp.compute_ac9_verdict(closed_routes)
    # Assert
    assert open_verdict == "pending"
    assert closed_verdict == "b"
    assert open_verdict != "a"


# Regression pins — Phase 5 preservation
def test_phase5_route_plans_unchanged() -> None:
    # Arrange & Act
    docker_plans = lrp.docker_step_plans(Path("/repo"))
    wsl2_plans = lrp.wsl2_step_plans()
    # Assert
    assert [p.id for p in docker_plans] == ["D1", "D2", "D3", "D4"]
    assert docker_plans[0].commands[0].argv == (
        "docker",
        "version",
        "--format",
        "{{.Server.Version}}",
    )
    assert [p.id for p in wsl2_plans] == ["W1", "W2", "W3", "W4", "W5", "W6", "W7", "W8"]
    assert wsl2_plans[1].commands[0].argv == ("wsl.exe", "--list", "--verbose")


def test_route_plans_unknown_raises(tmp_path: Path) -> None:
    # Arrange & Act & Assert
    with pytest.raises(ValueError, match="unknown route: nope"):
        lrp.route_plans("nope", tmp_path)


def test_evaluate_step_phase5_default_path_unchanged() -> None:
    # Arrange
    outcome = lrp.StepOutcome(0, "Docker version 27.0", "", 0.1)
    # Act & Assert
    assert lrp.evaluate_step("D1", outcome) is True
    assert lrp.evaluate_step("D1", lrp.StepOutcome(1, "", "err", 0.1)) is False
    with pytest.raises(ValueError, match="unknown step id"):
        lrp.evaluate_step("Z9", outcome)


def test_evaluate_step_route_scoped_ids() -> None:
    # Arrange
    outcome = lrp.StepOutcome(0, "ok", "", 0.1)
    # Act & Assert
    assert lrp.evaluate_step("R1", outcome, route="docker-repin") is True
    with pytest.raises(ValueError, match="unknown step id: R1"):
        lrp.evaluate_step("R1", outcome, route="wsl2-root")
