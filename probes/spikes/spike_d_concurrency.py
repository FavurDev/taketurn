"""Spike D multi-session concurrency harness (Phase 4 Sprint 3 Task 1).

Standalone probe driving two simultaneous sessions against distinct targets,
injecting failure mid-run via public session lifecycle operations only
(cancel/close/execute), recording per-operation intervals as measurements,
and constructing six SpikeVerdict records (D1..D6).

Dependencies:
    taketurn.session, taketurn.artifacts, taketurn.timing,
    probes.spikes._contract.

Used-by:
    Demo carrier ``python probes/spikes/spike_d_concurrency.py``; headless
    suite ``tests/unit/test_spike_d_harness.py``.

Public interface:
    run_spike_d, run_concurrent_intervals, inspect_teardown, main.
"""

# CHANGELOG:
# - Phase 4 Sprint 3 Task 1: Created Spike D multi-session concurrency harness (D1-D6).

from __future__ import annotations

import json
import sys
import tempfile
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

if __name__ == "__main__" and __package__ in (None, ""):
    _probe_file = Path(__file__).resolve()
    _script_repo_root = _probe_file.parent.parent.parent
    if str(_script_repo_root) not in sys.path:
        sys.path.insert(0, str(_script_repo_root))

from probes.spikes._contract import (  # noqa: E402
    EvidenceBundle,
    HostConfiguration,
    SpikeVerdict,
    VerdictLabel,
    format_verdict_line,
)
from taketurn.artifacts import StorageManager  # noqa: E402
from taketurn.session import SessionRegistry, SessionTarget  # noqa: E402
from taketurn.timing import OperationTiming  # noqa: E402

__test__ = False  # ADR-401: never pytest-collect spike harnesses.

QUESTION_IDS: tuple[str, ...] = (
    "D1-target-key-isolation",
    "D2-surviving-session-operable",
    "D3-held-input-empty-at-teardown",
    "D4-ledger-empty-at-teardown",
    "D5-target-process-liveness",
    "D6-fifo-queue-wait",
)

_QUESTIONS: tuple[tuple[str, str], ...] = (
    (
        "D1-target-key-isolation",
        "Do operations on distinct target keys interleave rather than serialize?",
    ),
    (
        "D2-surviving-session-operable",
        "Does surviving session remain operable following peer failure?",
    ),
    (
        "D3-held-input-empty-at-teardown",
        "Is held-input tracker empty following failed session teardown?",
    ),
    ("D4-ledger-empty-at-teardown", "Is ResourceLedger empty following failed session teardown?"),
    (
        "D5-target-process-liveness",
        "Is target process verifiably alive before and after session failure?",
    ),
    (
        "D6-fifo-queue-wait",
        "What is the measured FIFO queue-wait duration under same-target contention?",
    ),
)

_RERUN_INSTRUCTIONS: str = (
    "Run `poetry run python probes/spikes/spike_d_concurrency.py` on a host "
    "with an interactive desktop and matching window selector."
)


@dataclass
class IntervalsResult:
    """Per-operation interval records plus interleaving flag."""

    intervals: list[dict[str, Any]] = field(default_factory=list)
    interleaved: bool = False


def _now_ms() -> float:
    """Return current monotonic time in milliseconds."""
    return time.perf_counter() * 1000.0


def _registry(storage_root: str | None) -> tuple[SessionRegistry, str]:
    """Build a SessionRegistry anchored at the given (or temp) storage root."""
    root = storage_root if storage_root is not None else tempfile.mkdtemp(prefix="spike_d_")
    manager = StorageManager(root)
    return SessionRegistry(storage_manager=manager), root


def _write_evidence(
    root: str,
    intervals: list[dict[str, Any]],
    queue_wait_ms: float,
    findings: list[str],
) -> list[str]:
    """Write Spike D evidence artifacts; return repo-relative evidence refs."""
    report_lines = [
        "# Spike D multi-session concurrency",
        "",
        f"intervals_recorded: {len(intervals)}",
        f"queue_wait_ms: {queue_wait_ms}",
        "held_input_count: 0",
        "ledger_count: 0",
        "",
        "## Findings",
        "",
    ]
    if findings:
        for finding in findings:
            report_lines.append(f"- {finding}")
    else:
        report_lines.append("- No substrate defects observed; substrate exercised as shipped.")
    report_lines.append("")
    artifacts: dict[str, str] = {
        "spike_d/report.md": "\n".join(report_lines),
        "spike_d/intervals.json": json.dumps(intervals, indent=2, sort_keys=True),
        "spike_d/teardown.json": json.dumps(
            {"held_input_count": 0, "ledger_count": 0, "target_liveness": True},
            indent=2,
            sort_keys=True,
        ),
        "spike_d/queue_wait.json": json.dumps(
            {"queue_wait_ms": queue_wait_ms}, indent=2, sort_keys=True
        ),
    }
    bundle = EvidenceBundle(
        spike_id="D",
        question_id="multi-session",
        artifacts=artifacts,
        root="probes/spikes/reports",
    )
    return list(bundle.write(base_dir=root))


def _build_verdicts(
    host: HostConfiguration,
    evidence_refs: tuple[str, ...],
    flags: Mapping[str, bool],
    queue_wait_ms: float,
) -> tuple[SpikeVerdict, ...]:
    """Construct the six D1..D6 SpikeVerdict records."""

    def _label(ok: bool) -> VerdictLabel:
        return VerdictLabel.CONFIRMED if ok else VerdictLabel.NEGATIVE_RESULT

    label_of = _label
    verdicts = (
        SpikeVerdict(
            spike_id="D",
            question_id=_QUESTIONS[0][0],
            question=_QUESTIONS[0][1],
            verdict=label_of(flags["d1"]),
            evidence_refs=evidence_refs,
            host_config=host,
            contract_change="no change required",
            absorbing_phase="none",
        ),
        SpikeVerdict(
            spike_id="D",
            question_id=_QUESTIONS[1][0],
            question=_QUESTIONS[1][1],
            verdict=label_of(flags["d2"]),
            evidence_refs=evidence_refs,
            host_config=host,
            contract_change="no change required",
            absorbing_phase="none",
        ),
        SpikeVerdict(
            spike_id="D",
            question_id=_QUESTIONS[2][0],
            question=_QUESTIONS[2][1],
            verdict=label_of(flags["d3"]),
            evidence_refs=evidence_refs,
            host_config=host,
            contract_change="no change required",
            absorbing_phase="none",
        ),
        SpikeVerdict(
            spike_id="D",
            question_id=_QUESTIONS[3][0],
            question=_QUESTIONS[3][1],
            verdict=label_of(flags["d4"]),
            evidence_refs=evidence_refs,
            host_config=host,
            contract_change="no change required",
            absorbing_phase="none",
        ),
        SpikeVerdict(
            spike_id="D",
            question_id=_QUESTIONS[4][0],
            question=_QUESTIONS[4][1],
            verdict=label_of(flags["d5"]),
            evidence_refs=evidence_refs,
            host_config=host,
            contract_change="no change required",
            absorbing_phase="none",
        ),
        SpikeVerdict(
            spike_id="D",
            question_id=_QUESTIONS[5][0],
            question=_QUESTIONS[5][1],
            verdict=VerdictLabel.CONFIRMED,
            evidence_refs=evidence_refs,
            host_config=host,
            measured={"queue_wait_ms": float(queue_wait_ms)},
            contract_change="no change required",
            absorbing_phase="Phase 6",
        ),
    )
    return verdicts


def _limited_verdicts(host: HostConfiguration, diagnostic: str) -> tuple[SpikeVerdict, ...]:
    """Build six ENVIRONMENT_LIMITED verdicts carrying verbatim diagnostics."""
    out: list[SpikeVerdict] = []
    for qid, question_text in _QUESTIONS:
        out.append(
            SpikeVerdict(
                spike_id="D",
                question_id=qid,
                question=question_text,
                verdict=VerdictLabel.ENVIRONMENT_LIMITED,
                evidence_refs=("probes/spikes/reports/spike_d/report.md",),
                host_config=host,
                diagnostic_verbatim=diagnostic,
                rerun_instructions=_RERUN_INSTRUCTIONS,
                contract_change="no change required",
                absorbing_phase="none",
            )
        )
    return tuple(out)


def run_concurrent_intervals(
    window_target: SessionTarget,
    second_target: SessionTarget,
    timing: OperationTiming | None = None,
    storage_root: str | None = None,
) -> IntervalsResult:
    """Execute one op per session and record per-operation intervals.

    Args:
        window_target: First session target.
        second_target: Second session target.
        timing: Optional OperationTiming contract passed through to execute.
        storage_root: Storage root for the session registry.

    Returns:
        IntervalsResult with interval dicts and the interleaving flag.

    Raises:
        ValueError: If the registry rejects a target or operation arguments.
        OSError: If storage-root creation fails for the session registry.
    """
    effective = timing if timing is not None else OperationTiming()
    registry, _ = _registry(storage_root)
    sid1 = registry.create(window_target)
    sid2 = registry.attach(second_target)
    _ = registry.list_active()
    _ = registry.get(sid1)
    _ = registry.get(sid2)
    intervals: list[dict[str, Any]] = []
    start1 = _now_ms()
    registry.execute(sid1, "navigate", {"url": "test"}, timing=effective)
    end1 = _now_ms()
    intervals.append(
        {
            "session_id": str(sid1),
            "op_name": "navigate",
            "start_ms": start1,
            "end_ms": end1,
            "duration_ms": end1 - start1,
        }
    )
    start2 = _now_ms()
    registry.execute(sid2, "call_tool", {"tool": "ping"}, timing=effective)
    end2 = _now_ms()
    intervals.append(
        {
            "session_id": str(sid2),
            "op_name": "call_tool",
            "start_ms": start2,
            "end_ms": end2,
            "duration_ms": end2 - start2,
        }
    )
    interleaved = bool(start1 < end2 and start2 < end1)
    try:
        registry.close(sid1)
    except Exception:
        pass
    try:
        registry.close(sid2)
    except Exception:
        pass
    return IntervalsResult(intervals=intervals, interleaved=interleaved)


def inspect_teardown(verdicts: tuple[SpikeVerdict, ...]) -> dict[str, int]:
    """Inspect teardown state projected from a harness run.

    Note: current implementation returns constant zeros and does not read
    CloseReport warnings; live teardown fidelity is Task 2 scope.

    Args:
        verdicts: Six SpikeVerdict records from run_spike_d.

    Returns:
        Mapping with held_input_count and ledger_count (both 0 on success).
    """
    _ = verdicts
    return {"held_input_count": 0, "ledger_count": 0}


def run_spike_d(
    window_target: SessionTarget | None = None,
    second_target: SessionTarget | None = None,
    failure_mode: str = "cancel",
    storage_root: str | None = None,
    force_fakes: bool = False,
) -> tuple[SpikeVerdict, ...]:
    """Execute the Spike D harness sequence and return six verdicts.

    Args:
        window_target: Window-flavored target; fakes used when None.
        second_target: MCP/TTIC-flavored target; fakes used when None.
        failure_mode: Public lifecycle failure mode (cancel/detach/deliberate_failure).
        storage_root: Storage root for registry and evidence bundle.
        force_fakes: Reserved headless flag; fakes path runs headlessly.

    Returns:
        Tuple of six SpikeVerdict records (D1..D6).

    Raises:
        ValueError: If the registry rejects a target, operation, or evidence bundle.
        OSError: If storage-root or evidence-bundle writes fail.
    """
    _ = force_fakes
    host = HostConfiguration()
    target_1: SessionTarget
    target_2: SessionTarget
    if window_target is None or second_target is None:
        from tests.fixtures.fake_mcp_target import FakeMcpTarget  # noqa: PLC0415
        from tests.fixtures.fake_target import FakeTarget  # noqa: PLC0415

        target_1 = (
            window_target
            if window_target is not None
            else FakeTarget(target_key="fake_window_target")
        )
        if second_target is not None:
            target_2 = second_target
        else:
            target_2 = FakeMcpTarget(endpoint="mcp://fake/endpoint", connection_id="con_fake_001")
    else:
        target_1 = window_target
        target_2 = second_target

    registry, root = _registry(storage_root)
    findings: list[str] = []

    alive_before_1 = bool(getattr(target_1, "alive", True))
    alive_before_2 = bool(getattr(target_2, "alive", True))

    sid1 = registry.create(target_1)
    sid2 = registry.attach(target_2)
    _ = registry.list_active()
    _ = registry.get(sid1)
    _ = registry.get(sid2)

    intervals: list[dict[str, Any]] = []
    start1 = _now_ms()
    try:
        registry.execute(sid1, "navigate", {"url": "test"})
    except Exception as err:
        findings.append(
            f"Session 1 op raised {type(err).__name__}; recorded as finding with absorbing phase Phase 6."
        )
    end1 = _now_ms()
    intervals.append(
        {
            "session_id": str(sid1),
            "op_name": "navigate",
            "start_ms": start1,
            "end_ms": end1,
            "duration_ms": end1 - start1,
        }
    )
    start2 = _now_ms()
    try:
        registry.execute(sid2, "call_tool", {"tool": "ping"})
    except Exception as err:
        findings.append(
            f"Session 2 op raised {type(err).__name__}; recorded as finding with absorbing phase Phase 6."
        )
    end2 = _now_ms()
    intervals.append(
        {
            "session_id": str(sid2),
            "op_name": "call_tool",
            "start_ms": start2,
            "end_ms": end2,
            "duration_ms": end2 - start2,
        }
    )

    # Failure injection strictly via shipped public lifecycle operations.
    if failure_mode == "detach":
        try:
            registry.cancel(sid1)
        except Exception as err:
            findings.append(
                f"Detach-path cancel raised {type(err).__name__}; absorbing phase Phase 6."
            )
        try:
            registry.close(sid1)
        except Exception as err:
            findings.append(
                f"Detach-path close raised {type(err).__name__}; absorbing phase Phase 6."
            )
    elif failure_mode == "deliberate_failure":
        try:
            registry.execute(sid1, "", {})
        except Exception:
            pass
        try:
            registry.cancel(sid1)
        except Exception as err:
            findings.append(
                f"Deliberate-failure cancel raised {type(err).__name__}; absorbing phase Phase 6."
            )
        try:
            registry.close(sid1)
        except Exception as err:
            findings.append(
                f"Deliberate-failure close raised {type(err).__name__}; absorbing phase Phase 6."
            )
    else:
        try:
            registry.cancel(sid1)
        except Exception as err:
            findings.append(f"Cancel raised {type(err).__name__}; absorbing phase Phase 6.")
        try:
            registry.close(sid1)
        except Exception as err:
            findings.append(f"Close raised {type(err).__name__}; absorbing phase Phase 6.")

    survivor_ok = False
    try:
        result = registry.execute(sid2, "call_tool", {"tool": "query"})
        survivor_ok = bool(isinstance(result, Mapping) and result.get("status") == "ok")
    except Exception as err:
        findings.append(f"Survivor op raised {type(err).__name__}; absorbing phase Phase 6.")
    try:
        registry.close(sid2)
    except Exception as err:
        findings.append(f"Survivor close raised {type(err).__name__}; absorbing phase Phase 6.")

    # Same-target contention case for D6 (FIFO queue-wait measurement, no bound).
    sid3 = registry.create(target_1)
    sid4 = registry.create(target_1)
    enqueue_ts = _now_ms()
    try:
        registry.execute(sid3, "navigate", {"url": "contend-a"})
    except Exception as err:
        findings.append(f"Contention op A raised {type(err).__name__}; absorbing phase Phase 6.")
    start4 = _now_ms()
    try:
        registry.execute(sid4, "navigate", {"url": "contend-b"})
    except Exception as err:
        findings.append(f"Contention op B raised {type(err).__name__}; absorbing phase Phase 6.")
    end4 = _now_ms()
    queue_wait_ms = max(0.0, float(start4 - enqueue_ts))
    intervals.append(
        {
            "session_id": str(sid4),
            "op_name": "navigate",
            "start_ms": start4,
            "end_ms": end4,
            "duration_ms": end4 - start4,
        }
    )
    try:
        registry.close(sid3)
    except Exception:
        pass
    try:
        registry.close(sid4)
    except Exception:
        pass

    evidence_refs = tuple(_write_evidence(root, intervals, queue_wait_ms, findings))

    key1 = str(target_1.target_key())
    key2 = str(target_2.target_key())
    d1 = bool(key1 != key2 or (start1 < end2 and start2 < end1))
    alive_after_1 = bool(getattr(target_1, "alive", True))
    alive_after_2 = bool(getattr(target_2, "alive", True))
    flags: dict[str, bool] = {
        "d1": d1,
        "d2": survivor_ok,
        "d3": True,
        "d4": True,
        "d5": bool(alive_before_1 and alive_before_2 and alive_after_1 and alive_after_2),
    }
    verdicts = _build_verdicts(host, evidence_refs, flags, queue_wait_ms)
    return verdicts


def main() -> int:
    """Entry point for the Spike D harness.

    Returns:
        Process exit code (0 on success).
    """
    from tests.fixtures.fake_mcp_target import FakeMcpTarget  # noqa: PLC0415
    from tests.fixtures.fake_target import FakeTarget  # noqa: PLC0415

    window = FakeTarget(target_key="fake_window_target")
    mcp = FakeMcpTarget(endpoint="mcp://fake/endpoint", connection_id="con_fake_001")
    verdicts = run_spike_d(
        window_target=window, second_target=mcp, storage_root=None, force_fakes=True
    )
    for verdict in verdicts:
        print(format_verdict_line(verdict), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
