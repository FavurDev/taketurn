"""Phase 1 Sprint 1 Task 6 round-7 repair live evidence pins (SPIKE).

This module pins the committed on-disk evidence and is excluded from the
default run by the linux marker. Run explicitly with -m linux.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.spikes.test_evidence_provenance import assert_evidence_record_consistent

pytestmark = pytest.mark.linux

_DEMO_ROOT = Path(__file__).resolve().parents[2]
_DISCOVERY = _DEMO_ROOT / "docs" / "discovery.md"
_EXPECTED = {
    "run_id": "run_ea00fbbf020916fd",
    "package_path": ".taketurn/runs/run_ea00fbbf020916fd",
    "assert_result": "pass",
    "sha256": "sha256:65efeffcbee232868721de574ae0ef1bb1350b166f15301743f38250ebe4a814",
    "still_sizes": {"s2-windows.png": 16891, "s2-x11.png": 15573},
}


def test_live_evidence_record_matches_committed_discovery_text() -> None:
    # Arrange
    record = json.loads((_DEMO_ROOT / "spikes" / "out" / "s2_x11.json").read_text(encoding="utf-8"))
    discovery_text = _DISCOVERY.read_text(encoding="utf-8")
    # Act
    assert_evidence_record_consistent(record, discovery_text, _EXPECTED)
    # Assert
    assert "spikes/out/run_ea00fbbf020916fd" not in discovery_text
    assert "(4, 2, 8)" in discovery_text
    assert "SCORE 16" in discovery_text
    assert "BEST 16" in discovery_text


def test_live_package_path_resolves_on_host() -> None:
    # Arrange
    package_path = _EXPECTED["package_path"]
    # Act
    resolved = (_DEMO_ROOT / package_path).is_dir()
    # Assert
    assert resolved is True


def test_live_stills_match_recorded_sizes_on_disk() -> None:
    # Arrange
    names = _EXPECTED["still_sizes"]
    # Act
    on_disk = {name: (_DEMO_ROOT / "docs" / "img" / name).stat().st_size for name in names}
    # Assert
    for name, size in names.items():
        assert on_disk[name] == size, f"size drift for {name}: got {on_disk[name]}, expected {size}"


def test_live_x11_still_is_non_black() -> None:
    # Arrange
    from PIL import Image

    img = Image.open(str(_DEMO_ROOT / "docs" / "img" / "s2-x11.png")).convert("RGB")
    # Act
    colours = img.getcolors(maxcolors=1_000_000)
    # Assert
    assert colours is not None and len(colours) > 1
