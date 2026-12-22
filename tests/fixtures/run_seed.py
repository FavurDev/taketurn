"""Shared deterministic run-package seeding helper (TD-SP7S3-005).

Canonical helper extracted verbatim from the Phase 7 replay integration
suites, plus domain-oriented aliases.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from taketurn.artifacts import StorageManager
from taketurn.sequence.evidence import RunPackageWriter
from taketurn.sequence.model import (
    EvidencePolicy,
    Interaction,
    Operation,
    RecordingPolicy,
    SequenceLimits,
)
from taketurn.sequence.package import PackageBuilder, WindowTargetSnapshot
from taketurn.sequence.results import SequenceResult, StepResult
from tests.fixtures.spy_replay_doubles import SpyInstrumentationProvider


def seed_replay_package(
    tmp_path: Path,
    run_id: str,
    spy: SpyInstrumentationProvider,
    target_key: str,
) -> StorageManager:
    """Seed a window-click package carrying the spy's binding fingerprints.

    Args:
        tmp_path: Pytest temporary directory hosting the store.
        run_id: Run identifier for the seeded package.
        spy: Provider spy supplying binding fingerprints.
        target_key: Window target key recorded in the snapshot.

    Returns:
        StorageManager rooted at the seeded store.

    Raises:
        OSError: tmp_path is invalid or unwritable via RunPackageWriter.
        AttributeError: spy does not implement snapshot_binding.
    """
    interaction = Interaction(
        interaction_id="int_5eed000100aa",
        session_id="ses_seed_0001",  # type: ignore[arg-type]
        operations=(
            Operation(
                operation_id="op_0001",
                position=1,
                family="window",
                verb="click",
                args={"x": 10, "y": 20},
            ),
        ),
        limits=SequenceLimits(),
        evidence=EvidencePolicy(retention="always"),
        recording=RecordingPolicy(),
    )
    result = SequenceResult(
        interaction_id="int_5eed000100aa",
        run_id=run_id,
        session_id="ses_seed_0001",  # type: ignore[arg-type]
        status="completed",
        steps=(
            StepResult(
                operation_id="op_0001",
                index=0,
                family="window",
                verb="click",
                status="ok",
                started_ms=10,
                ended_ms=40,
                value={
                    "status": "ok",
                    "op": "click",
                    "target_key": target_key,
                    "echo": {"x": 10, "y": 20},
                    "marker": "execute:click:1",
                    "call_index": 1,
                },
            ),
        ),
        failing_operation_id=None,
        failing_index=None,
    )
    window_target = WindowTargetSnapshot(
        target_key=target_key,
        title="Seed Window",
        client_width=800,
        client_height=600,
    )
    package = PackageBuilder.build(
        interaction,
        result,
        "2026-10-03T12:00:00+00:00",
        bindings=(spy.snapshot_binding(),),
        window_target=window_target,
        ended_utc="2026-10-03T12:00:05+00:00",
    )
    store = StorageManager(tmp_path / "store")
    RunPackageWriter(store).write(package, EvidencePolicy(retention="always"))
    return store


seed_mixed_package: Callable[[Path, str, SpyInstrumentationProvider, str], StorageManager] = (
    seed_replay_package
)
seed_window_package: Callable[[Path, str, SpyInstrumentationProvider, str], StorageManager] = (
    seed_replay_package
)

__all__ = ["seed_replay_package", "seed_mixed_package", "seed_window_package"]  # noqa: RUF022
