"""Shared deterministic fixtures for Phase 6 Sprint 2 Task 5 media export tests."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from taketurn import TakeTurn
from taketurn.artifacts import StorageManager
from taketurn.sequence.evidence import RunPackageWriter
from taketurn.sequence.model import (
    EvidencePolicy,
    Interaction,
    Operation,
    RecordingPolicy,
    SequenceLimits,
)
from taketurn.sequence.package import PackageBuilder
from taketurn.sequence.results import SequenceResult, StepResult

_SEEDED_RUN_ID = "run_0123456789ab"
_EMPTY_RUN_ID = "run_000000000001"
_FRAME_SPECS: tuple[tuple[str, str, tuple[int, int, int]], ...] = (
    ("op_0001", "start", (40, 80, 120)),
    ("op_0002", "move-00001", (80, 140, 90)),
    ("op_0003", "game-over", (160, 70, 60)),
)


@pytest.fixture()
def seeded_media_run(tmp_path: Path) -> dict[str, Any]:
    """Seed a synthetic run package with three 700x800 screenshot PNGs.

    Args:
        tmp_path: Pytest temporary directory hosting the storage root.

    Returns:
        Dictionary with ``storage_root``, ``run_id``, and ``frame_labels``.
    """
    storage_root = tmp_path / "store"
    operations = tuple(
        Operation(
            operation_id=op_id,
            position=position,
            family="observe",
            verb="screenshot",
            args={"label": label},
        )
        for position, (op_id, label, _color) in enumerate(_FRAME_SPECS, start=1)
    )
    interaction = Interaction(
        interaction_id="int_5eed000100aa",
        session_id="ses_seed_0001",  # type: ignore[arg-type]
        operations=operations,
        limits=SequenceLimits(),
        evidence=EvidencePolicy(retention="always"),
        recording=RecordingPolicy(),
    )
    steps = tuple(
        StepResult(
            operation_id=op_id,
            index=idx,
            family="observe",
            verb="screenshot",
            status="ok",
            started_ms=10 + idx * 50,
            ended_ms=40 + idx * 50,
            artifact_ref=f"runs/{_SEEDED_RUN_ID}/observations/{op_id}.png",
        )
        for idx, (op_id, _label, _color) in enumerate(_FRAME_SPECS)
    )
    result = SequenceResult(
        interaction_id="int_5eed000100aa",
        run_id=_SEEDED_RUN_ID,
        session_id="ses_seed_0001",  # type: ignore[arg-type]
        status="completed",
        steps=steps,
        failing_operation_id=None,
        failing_index=None,
    )
    package = PackageBuilder.build(
        interaction,
        result,
        "2026-10-03T12:00:00+00:00",
        ended_utc="2026-10-03T12:00:05+00:00",
    )
    store = StorageManager(storage_root)
    RunPackageWriter(store).write(package, EvidencePolicy(retention="always"))

    obs_dir = storage_root / "runs" / _SEEDED_RUN_ID / "observations"
    obs_dir.mkdir(parents=True, exist_ok=True)
    for op_id, _label, color in _FRAME_SPECS:
        image_path = obs_dir / f"{op_id}.png"
        Image.new("RGB", (700, 800), color).save(image_path, format="PNG")

    return {
        "storage_root": storage_root,
        "run_id": _SEEDED_RUN_ID,
        "frame_labels": tuple(label for _op_id, label, _color in _FRAME_SPECS),
    }


@pytest.fixture()
def seeded_media_turn(seeded_media_run: dict[str, Any]) -> Iterator[TakeTurn]:
    """Provide a TakeTurn instance rooted at the seeded media storage root.

    Args:
        seeded_media_run: Fixture dictionary containing ``storage_root``.

    Yields:
        TakeTurn facade instance, shut down cleanly on teardown.
    """
    turn = TakeTurn(storage_root=seeded_media_run["storage_root"])
    try:
        yield turn
    finally:
        turn.shutdown()


@pytest.fixture()
def seeded_empty_run(tmp_path: Path) -> dict[str, Any]:
    """Seed a synthetic run package with zero screenshot operations.

    Args:
        tmp_path: Pytest temporary directory hosting the storage root.

    Returns:
        Dictionary with ``storage_root`` and ``run_id``.
    """
    storage_root = tmp_path / "empty_store"
    interaction = Interaction(
        interaction_id="int_5eed000200bb",
        session_id="ses_seed_0002",  # type: ignore[arg-type]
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
        interaction_id="int_5eed000200bb",
        run_id=_EMPTY_RUN_ID,
        session_id="ses_seed_0002",  # type: ignore[arg-type]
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
            ),
        ),
        failing_operation_id=None,
        failing_index=None,
    )
    package = PackageBuilder.build(
        interaction,
        result,
        "2026-10-03T12:00:00+00:00",
        ended_utc="2026-10-03T12:00:05+00:00",
    )
    store = StorageManager(storage_root)
    RunPackageWriter(store).write(package, EvidencePolicy(retention="always"))

    return {
        "storage_root": storage_root,
        "run_id": _EMPTY_RUN_ID,
    }
