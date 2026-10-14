"""Phase 1 Sprint 1 Task 6 R6 repair red-phase provenance pins."""

from __future__ import annotations

import json
import re
from pathlib import Path

_HERE = Path(__file__).resolve()
_DEMO_ROOT = _HERE.parent.parent.parent
_DISCOVERY = _DEMO_ROOT / "docs" / "discovery.md"


def _discovery_text() -> str:
    return _DISCOVERY.read_text(encoding="utf-8")


def test_discovery_records_sha256_digest() -> None:
    # Arrange
    text = _discovery_text()
    # Act
    match = re.search(r"sha256:[0-9a-f]{64}", text)
    # Assert
    assert match is not None


def test_discovery_still_sizes_match_disk() -> None:
    # Arrange
    text = _discovery_text()
    sizes = {
        "s2-windows.png": (_DEMO_ROOT / "docs" / "img" / "s2-windows.png").stat().st_size,
        "s2-x11.png": (_DEMO_ROOT / "docs" / "img" / "s2-x11.png").stat().st_size,
    }
    # Act
    quoted = {name: re.search(re.escape(name) + r"\D{0,40}?(\d{4,7})\s*bytes", text) for name in sizes}
    # Assert
    for name, on_disk in sizes.items():
        assert quoted[name] is not None, f"no quoted size for {name}"
        assert int(quoted[name].group(1)) == on_disk, f"size drift for {name}"


def test_s2_x11_json_internal_consistency() -> None:
    # Arrange
    record = json.loads((_DEMO_ROOT / "spikes" / "out" / "s2_x11.json").read_text(encoding="utf-8"))
    text = _discovery_text()
    # Act
    run_id = record["run_id"]
    package_path = record["package_path"]
    assert_result = record["assert_result"]
    # Assert
    assert assert_result == "pass"
    assert isinstance(run_id, str) and run_id != ""
    assert isinstance(package_path, str) and package_path != ""
    assert run_id in text


def test_s2_windows_png_byte_exact() -> None:
    # Arrange
    size = (_DEMO_ROOT / "docs" / "img" / "s2-windows.png").stat().st_size
    # Act
    result = size == 16891
    # Assert
    assert result, f"expected 16891, got {size}"


def test_s2_x11_png_is_non_black() -> None:
    # Arrange
    from PIL import Image

    img = Image.open(str(_DEMO_ROOT / "docs" / "img" / "s2-x11.png")).convert("RGB")
    # Act
    colours = set(img.getdata())
    # Assert
    assert len(colours) > 1
