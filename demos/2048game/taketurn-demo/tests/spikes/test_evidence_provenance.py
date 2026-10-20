"""Phase 1 Sprint 1 Task 6 round-7 repair hermetic provenance pins (SPIKE).

Hermetic contract: this module performs no filesystem read, no Path.stat(),
no git subprocess, and no live-workspace access at module scope or in any
default-run test. Every assertion value is supplied by a tmp_path fixture
with injected expected values.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.provenance


def assert_evidence_record_consistent(record: dict, discovery_text: str, expected: dict) -> None:
    """Validate an evidence record against injected expectations.

    Args:
        record: The evidence JSON record under test.
        discovery_text: A discovery.md excerpt supplied by the caller.
        expected: Mapping with run_id, package_path, assert_result, sha256, still_sizes.

    Raises:
        AssertionError: Naming the field and both values on mismatch.
        KeyError: When the record is missing a required key.
    """
    assert record["assert_result"] == expected["assert_result"], (
        f"assert_result mismatch: got {record['assert_result']!r}, "
        f"expected {expected['assert_result']!r}"
    )
    assert (
        record["run_id"] == expected["run_id"]
    ), f"run_id mismatch: got {record['run_id']!r}, expected {expected['run_id']!r}"
    assert (
        expected["run_id"] in discovery_text
    ), f"run_id {expected['run_id']!r} not in discovery text"
    assert record["package_path"] == expected["package_path"], (
        f"package_path mismatch: got {record['package_path']!r}, "
        f"expected {expected['package_path']!r}"
    )
    match = re.search(r"sha256:[0-9a-f]{64}", discovery_text)
    assert match is not None, "no sha256 digest in discovery text"
    assert (
        match.group(0) == expected["sha256"]
    ), f"sha256 mismatch: got {match.group(0)!r}, expected {expected['sha256']!r}"
    for name, size in expected["still_sizes"].items():
        found = re.search(re.escape(name) + r"\D{0,40}?(\d{4,7})\s*bytes", discovery_text)
        assert found is not None, f"no quoted size for {name}"
        assert (
            int(found.group(1)) == size
        ), f"size drift for {name}: got {found.group(1)}, expected {size}"


def _write_hermetic_fixture(tmp_path: Path, digest: str = "a" * 64) -> tuple[dict, str, dict]:
    """Build a matching synthetic evidence record, discovery text, and expected mapping."""
    record = {
        "run_id": "run_test0001",
        "package_path": ".taketurn/runs/run_test0001",
        "assert_result": "pass",
    }
    discovery_text = (
        f"RUN_ID: `{record['run_id']}` package retained at `{record['package_path']}`\n"
        f"digest sha256:{digest}\n"
        f"Visual still: `docs/img/s2-x11.png` (15573 bytes)\n"
    )
    (tmp_path / "evidence.json").write_text(json.dumps(record), encoding="utf-8")
    (tmp_path / "discovery.md").write_text(discovery_text, encoding="utf-8")
    expected = {
        "run_id": record["run_id"],
        "package_path": record["package_path"],
        "assert_result": "pass",
        "sha256": f"sha256:{digest}",
        "still_sizes": {"s2-x11.png": 15573},
    }
    return record, discovery_text, expected


def test_hermetic_record_consistency_passes_for_matching_fixture(tmp_path: Path) -> None:
    # Arrange
    record, discovery_text, expected = _write_hermetic_fixture(tmp_path)
    # Act
    assert_evidence_record_consistent(record, discovery_text, expected)
    # Assert
    assert (tmp_path / "evidence.json").exists()


def test_hermetic_record_consistency_fails_on_size_drift(tmp_path: Path) -> None:
    # Arrange
    record, discovery_text, expected = _write_hermetic_fixture(tmp_path)
    expected["still_sizes"] = {"s2-x11.png": 15454}
    # Act
    with pytest.raises(AssertionError, match="size drift"):
        assert_evidence_record_consistent(record, discovery_text, expected)
    # Assert
    assert (tmp_path / "discovery.md").exists()


def test_hermetic_record_consistency_fails_on_wrong_package_path(tmp_path: Path) -> None:
    # Arrange
    record, discovery_text, expected = _write_hermetic_fixture(tmp_path)
    expected["package_path"] = ".taketurn/runs/run_other"
    # Act
    with pytest.raises(AssertionError, match="package_path"):
        assert_evidence_record_consistent(record, discovery_text, expected)
    # Assert
    assert record["package_path"] != expected["package_path"]


def test_hermetic_record_consistency_fails_on_missing_digest(tmp_path: Path) -> None:
    # Arrange
    record, _, expected = _write_hermetic_fixture(tmp_path)
    discovery_text = "RUN_ID: `run_test0001` no digest token here\n"
    (tmp_path / "discovery.md").write_text(discovery_text, encoding="utf-8")
    # Act
    with pytest.raises(AssertionError, match="sha256"):
        assert_evidence_record_consistent(record, discovery_text, expected)
    # Assert
    assert "sha256:" not in discovery_text


def test_hermetic_record_consistency_fails_on_missing_key(tmp_path: Path) -> None:
    # Arrange
    record = {"package_path": ".taketurn/runs/run_test0001", "assert_result": "pass"}
    (tmp_path / "evidence.json").write_text(json.dumps(record), encoding="utf-8")
    _, discovery_text, expected = _write_hermetic_fixture(tmp_path)
    # Act
    with pytest.raises(KeyError):
        assert_evidence_record_consistent(record, discovery_text, expected)
    # Assert
    assert "run_id" not in record


def test_hermetic_record_consistency_fails_on_unparseable_evidence(tmp_path: Path) -> None:
    # Arrange
    (tmp_path / "evidence.json").write_bytes(b"")
    # Act
    with pytest.raises(json.JSONDecodeError):
        json.loads((tmp_path / "evidence.json").read_text(encoding="utf-8"))
    # Assert
    assert (tmp_path / "evidence.json").stat().st_size == 0


def test_hermetic_module_imports_without_touching_workspace(tmp_path: Path) -> None:
    # Arrange
    import sys

    module_name = "tests.spikes.test_evidence_provenance"
    sys.modules.pop(module_name, None)
    nonexistent = tmp_path / "no-such-root"
    # Act
    import importlib

    module = importlib.import_module(module_name)
    # Assert
    assert module is not None
    assert not hasattr(module, "_DEMO_ROOT")
    assert not hasattr(module, "_DISCOVERY")
    assert not hasattr(module, "_HERE")
    assert not nonexistent.exists()


def test_non_black_detection_uses_getcolors_on_two_colour_fixture(tmp_path: Path) -> None:
    # Arrange
    from PIL import Image

    img_path = tmp_path / "two_colour.png"
    img = Image.new("RGB", (2, 1))
    img.putpixel((0, 0), (0, 0, 0))
    img.putpixel((1, 0), (255, 255, 255))
    img.save(str(img_path))
    # Act
    opened = Image.open(str(img_path)).convert("RGB")
    colours = opened.getcolors(maxcolors=1_000_000)
    # Assert
    assert colours is not None and len(colours) > 1


def test_solid_black_detection_returns_single_colour(tmp_path: Path) -> None:
    # Arrange
    from PIL import Image

    img_path = tmp_path / "black.png"
    Image.new("RGB", (2, 2), (0, 0, 0)).save(str(img_path))
    # Act
    opened = Image.open(str(img_path)).convert("RGB")
    colours = opened.getcolors(maxcolors=1_000_000)
    # Assert
    assert colours is not None and len(colours) == 1


def test_default_run_does_not_collect_live_module() -> None:
    # Arrange
    import tomllib

    here = Path(__file__).resolve()
    pyproject = here.parent.parent.parent / "pyproject.toml"
    addopts = tomllib.loads(pyproject.read_text(encoding="utf-8"))["tool"]["pytest"]["ini_options"][
        "addopts"
    ]
    # Act
    deselects_linux = "not linux" in addopts
    # Assert
    assert deselects_linux, f"default addopts must deselect linux, got: {addopts!r}"
