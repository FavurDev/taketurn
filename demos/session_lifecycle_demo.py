"""Session lifecycle demo carrier (Phase 2 Sprint 2 Task 7).

Drives the real public API end-to-end: StorageManager, SessionRegistry,
FakeTarget, ledger failing-releaser CleanupWarning, double-close idempotence,
and post-close target responsiveness. Emits deterministic evidence artifacts.
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from taketurn.artifacts import StorageManager
from taketurn.models import CloseReport, ResourceKind
from taketurn.session import SessionRegistry
from tests.fixtures.fake_target import FakeTarget


@dataclass
class DemoResult:
    """Result of a demo run.

    Attributes:
        session_id: Opaque session identifier issued by the registry.
        report_1: CloseReport from the first close.
        report_2: CloseReport from the idempotent second close.
        target_alive: Whether the target remains alive after close.
        target_release_count: Number of target release calls observed.
        transcript: Deterministic lifecycle transcript lines.
        tree_entries: Storage-relative tree entries.
    """

    session_id: str
    report_1: CloseReport
    report_2: CloseReport
    target_alive: bool
    target_release_count: int
    transcript: list[str] = field(default_factory=list)
    tree_entries: list[str] = field(default_factory=list)


def run_demo(storage_root: Path, output_dir: Path | None = None) -> DemoResult:
    """Execute the complete session lifecycle and optionally persist evidence.

    Args:
        storage_root: Root directory for StorageManager persistence.
        output_dir: Optional directory for evidence artifact files.

    Returns:
        DemoResult with session id, close reports, liveness, transcript, tree.
    """
    storage_root = Path(storage_root)
    storage_root.mkdir(parents=True, exist_ok=True)
    transcript: list[str] = []

    # Step 1: Initialize Storage and Registry
    storage = StorageManager(storage_root)
    registry = SessionRegistry(storage_manager=storage)
    transcript.append(
        "[INIT] StorageManager and SessionRegistry initialized over storage_root"
    )

    # Step 2: Target Creation and Session Creation
    target = FakeTarget(target_key="demo_target_1")
    transcript.append(
        f"[TARGET] FakeTarget created (alive={target.alive}, release_count={target.release_count})"
    )
    session_id = registry.create(target)
    transcript.append(
        f"[CREATE] Session created: id={session_id}, prefix_valid={str(session_id).startswith('ses_')}"
    )

    # Step 3: Register Cleanup Warning Resource
    async def failing_releaser() -> None:
        raise RuntimeError("Simulated external resource lock release timeout")

    registry._ledgers[session_id].register(
        ResourceKind.LOCK, "demo_lock_res", failing_releaser
    )
    transcript.append(
        "[LEDGER] Registered resource 'demo_lock_res' with simulated failing releaser"
    )

    # Step 4: Execute Target Operation
    exec_result = registry.execute(
        session_id, "process_task", {"task_type": "demo_validation", "items": 3}
    )
    transcript.append(
        f"[EXECUTE] Status={exec_result['status']}, op={exec_result['op']}, call_index={exec_result['call_index']}"
    )

    # Step 5: List Active Sessions
    active_summaries = registry.list_active()
    transcript.append(
        f"[LIST_ACTIVE] Active count={len(active_summaries)}, active_ids={[s.session_id for s in active_summaries]}"
    )

    # Step 6: First Close
    report_1 = registry.close(session_id)
    transcript.append(
        f"[CLOSE 1] already_closed={report_1.already_closed}, warning_count={len(report_1.warnings)}"
    )
    for warning in report_1.warnings:
        transcript.append(
            f"  [WARNING] kind={warning.kind.name}, handle={warning.handle}, message={warning.message}"
        )
    transcript.append(
        f"[TARGET POST-CLOSE] alive={target.alive}, release_count={target.release_count}"
    )

    # Step 7: Second Close
    report_2 = registry.close(session_id)
    transcript.append(
        f"[CLOSE 2] already_closed={report_2.already_closed}, warning_count={len(report_2.warnings)}"
    )

    # Step 8: Post-Close Target Responsiveness
    post_res = asyncio.run(target.execute("heartbeat", {"ping": True}))
    transcript.append(
        f"[TARGET RESPONSIVENESS] post_exec status={post_res['status']}, alive={target.alive}"
    )

    # Step 9: Storage Tree Enumeration
    tree_lines: list[str] = []
    for p in sorted(storage_root.rglob("*")):
        tree_lines.append(p.relative_to(storage_root).as_posix())

    # Step 10: Persist Evidence Artifacts
    if output_dir is not None:
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "session_lifecycle_transcript.txt").write_text(
            "\n".join(transcript) + "\n", encoding="utf-8"
        )
        (output_dir / "session_storage_tree.txt").write_text(
            "\n".join(tree_lines) + "\n", encoding="utf-8"
        )

    return DemoResult(
        session_id=str(session_id),
        report_1=report_1,
        report_2=report_2,
        target_alive=target.alive,
        target_release_count=target.release_count,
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
