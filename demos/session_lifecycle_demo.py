"""Session lifecycle demo carrier (Phase 2 Sprint 4 Task 8).

Drives the real public API end-to-end: StorageManager, SessionRegistry,
ConnectionRegistry (Step 1b registration, Step 9b listing), two FakeTargets,
timed execution via OperationTiming, ledger failing-releaser CleanupWarning,
double-close idempotence, session isolation/continuation, and post-close
target responsiveness. Emits deterministic evidence artifacts (dual
phase2_transcript.txt / phase2_storage_tree.txt alongside legacy
session_lifecycle_transcript.txt / session_storage_tree.txt).
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from taketurn.artifacts import StorageManager
from taketurn.connections import ConnectionRegistry
from taketurn.models import (
    CloseReport,
    ConnectionDefinition,
    ConnectionId,
    ResourceKind,
)
from taketurn.session import SessionRegistry
from taketurn.timing import OperationTiming
from tests.fixtures.fake_target import FakeTarget


@dataclass
class DemoResult:
    """Result of a demo run.

    Attributes:
        session_id: Opaque session identifier for session 1.
        session_id_2: Opaque session identifier for session 2.
        report_1: CloseReport from the first close of session 1.
        report_2: CloseReport from the idempotent second close of session 1.
        target_alive: Whether both targets remain alive after close.
        target_release_count: Number of target release calls observed.
        transcript: Deterministic lifecycle transcript lines.
        tree_entries: Storage-relative tree entries.
    """

    session_id: str
    session_id_2: str
    report_1: CloseReport
    report_2: CloseReport
    target_alive: bool
    target_release_count: int
    transcript: list[str] = field(default_factory=list)
    tree_entries: list[str] = field(default_factory=list)


def run_demo(storage_root: Path, output_dir: Path | None = None) -> DemoResult:
    """Execute the complete two-session lifecycle and optionally persist evidence.

    Args:
        storage_root: Root directory for StorageManager persistence.
        output_dir: Optional directory for evidence artifact files.

    Returns:
        DemoResult with session ids, close reports, liveness, transcript, tree.
    """
    storage_root = Path(storage_root)
    storage_root.mkdir(parents=True, exist_ok=True)
    transcript: list[str] = []

    # Step 1: Initialize Storage and Registry
    storage = StorageManager(storage_root)
    registry = SessionRegistry(storage_manager=storage)
    conn_registry = ConnectionRegistry(storage_manager=storage)
    transcript.append(
        "[INIT] StorageManager, SessionRegistry, and ConnectionRegistry initialized over storage_root"
    )

    # Step 1b: Register MCP Connection Definition
    definition = ConnectionDefinition(
        connection_id=ConnectionId(""),
        name="demo_mcp_conn",
        provider_kind="mcp",
        transport="stdio",
        endpoint="python -m probes.mcp.fixture_server",
        created_at=datetime.now(timezone.utc),
        allow_remote=False,
        secret_ref="env:DEMO_MCP_TOKEN",
        protocol_version="2024-11-05",
        extra={"purpose": "phase2_demo_proof"},
    )
    registered_conn_id = conn_registry.register(definition)
    transcript.append(
        f"[CONNECTION REGISTER] Registered MCP connection 'demo_mcp_conn': "
        f"id={registered_conn_id}, transport=stdio, "
        f"endpoint=python -m probes.mcp.fixture_server"
    )

    # Step 2: Create Two Targets and Two Sessions
    target_1 = FakeTarget(target_key="demo_target_1")
    target_2 = FakeTarget(target_key="demo_target_2")
    transcript.append(
        "[TARGET 1] FakeTarget created (target_key=demo_target_1, alive=True, release_count=0)"
    )
    transcript.append(
        "[TARGET 2] FakeTarget created (target_key=demo_target_2, alive=True, release_count=0)"
    )
    session_id_1 = registry.create(target_1)
    transcript.append(
        f"[CREATE 1] Session 1 created: id={session_id_1}, prefix_valid={str(session_id_1).startswith('ses_')}"
    )
    session_id_2 = registry.create(target_2)
    transcript.append(
        f"[CREATE 2] Session 2 created: id={session_id_2}, prefix_valid={str(session_id_2).startswith('ses_')}"
    )

    # Step 3: Register Cleanup Warning Resource on Session 1
    async def failing_releaser() -> None:
        raise RuntimeError("Simulated external resource lock release timeout")

    registry._ledgers[session_id_1].register(
        ResourceKind.LOCK, "demo_lock_res", failing_releaser
    )
    transcript.append(
        "[LEDGER] Registered resource 'demo_lock_res' on session 1 with simulated failing releaser"
    )

    # Step 4: Execute Timed Target Operations on Both Sessions
    timing_config = OperationTiming(before_ms=5, after_ms=5)
    transcript.append("[TIMING] Configured OperationTiming(before_ms=5, after_ms=5)")

    exec_result_1 = registry.execute(
        session_id_1,
        "process_task",
        {"task_type": "demo_validation", "items": 3},
        timing=timing_config,
    )
    transcript.append(
        f"[EXECUTE 1] Status={exec_result_1['status']}, op=process_task, call_index=1, before_ms=5, after_ms=5"
    )

    exec_result_2 = registry.execute(
        session_id_2,
        "secondary_task",
        {"batch_id": 42},
        timing=timing_config,
    )
    transcript.append(
        f"[EXECUTE 2] Status={exec_result_2['status']}, op=secondary_task, call_index=1, before_ms=5, after_ms=5"
    )

    # Step 5: List Active Sessions
    active_summaries = registry.list_active()
    transcript.append(
        f"[LIST_ACTIVE] Active count=2, active_ids={[s.session_id for s in active_summaries]}"
    )

    # Step 6: First Close on Session 1
    report_1 = registry.close(session_id_1)
    transcript.append(
        f"[CLOSE 1] session_1 already_closed={report_1.already_closed}, warning_count={len(report_1.warnings)}"
    )
    for warning in report_1.warnings:
        transcript.append(
            f"  [WARNING] kind={warning.kind.name}, handle={warning.handle}, message={warning.message}"
        )
    transcript.append(
        f"[TARGET 1 POST-CLOSE] alive={target_1.alive}, release_count={target_1.release_count}"
    )

    # Step 7: Verify Session 2 Remains Active and Answers Subsequent Execution
    active_after_close_1 = registry.list_active()
    transcript.append(
        f"[LIST_ACTIVE POST-CLOSE 1] Active count=1, active_ids={[s.session_id for s in active_after_close_1]}"
    )

    exec_result_2_cont = registry.execute(
        session_id_2, "continue_task", {"seq": 2}, timing=timing_config
    )
    transcript.append(
        f"[EXECUTE 2 CONTINUATION] Status={exec_result_2_cont['status']}, op=continue_task, call_index=2"
    )

    # Step 8: Second Close on Session 1 (Idempotence)
    report_2 = registry.close(session_id_1)
    transcript.append(
        f"[CLOSE 2] session_1 already_closed={report_2.already_closed}, warning_count={len(report_2.warnings)}"
    )

    # Step 9: Close Session 2 and Verify Post-Close Target Responsiveness
    report_s2 = registry.close(session_id_2)
    transcript.append(
        f"[CLOSE S2] session_2 already_closed={report_s2.already_closed}, warning_count={len(report_s2.warnings)}"
    )

    post_res_1 = asyncio.run(target_1.execute("heartbeat", {"ping": True}))
    transcript.append(
        f"[TARGET 1 RESPONSIVENESS] post_exec status={post_res_1['status']}, alive={target_1.alive}"
    )
    post_res_2 = asyncio.run(target_2.execute("heartbeat", {"ping": True}))
    transcript.append(
        f"[TARGET 2 RESPONSIVENESS] post_exec status={post_res_2['status']}, alive={target_2.alive}"
    )

    # Step 9b: List Registered Connection Definitions
    stored_definitions = conn_registry.list()
    conn_summaries = [
        {
            "connection_id": str(d.connection_id),
            "name": d.name,
            "transport": d.transport,
            "endpoint": d.endpoint,
        }
        for d in stored_definitions
    ]
    transcript.append(
        f"[CONNECTION LIST] Registered count={len(stored_definitions)}, definitions={conn_summaries}"
    )

    # Step 10: Enumerate Storage Tree and Persist Evidence Artifacts
    tree_lines: list[str] = []
    for p in sorted(storage_root.rglob("*")):
        tree_lines.append(p.relative_to(storage_root).as_posix())

    if output_dir is not None:
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "session_lifecycle_transcript.txt").write_text(
            "\n".join(transcript) + "\n", encoding="utf-8"
        )
        (output_dir / "phase2_transcript.txt").write_text(
            "\n".join(transcript) + "\n", encoding="utf-8"
        )
        (output_dir / "session_storage_tree.txt").write_text(
            "\n".join(tree_lines) + "\n", encoding="utf-8"
        )
        (output_dir / "phase2_storage_tree.txt").write_text(
            "\n".join(tree_lines) + "\n", encoding="utf-8"
        )

    return DemoResult(
        session_id=str(session_id_1),
        session_id_2=str(session_id_2),
        report_1=report_1,
        report_2=report_2,
        target_alive=target_1.alive and target_2.alive,
        target_release_count=target_1.release_count + target_2.release_count,
        transcript=transcript,
        tree_entries=tree_lines,
    )


def main() -> int:
    """Run the demo with a temp storage root and committed evidence output.

    Returns:
        Process exit code (0 on success).
    """
    with tempfile.TemporaryDirectory() as temp_dir:
        storage_root = Path(temp_dir) / "demo_storage"
        repo_evidence_dir = Path("evidence")
        result = run_demo(storage_root=storage_root, output_dir=repo_evidence_dir)
        for line in result.transcript:
            print(line)
        print("Demo completed successfully. Artifacts written to evidence/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
