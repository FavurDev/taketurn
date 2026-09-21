"""Window scaffold verification suite (Phase 3 Sprint 1 Task 7).

Verifies pure-data builders in tests.unit.window_fixtures. Red phase:
expected to FAIL at collection until window_fixtures.py is implemented.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from tests.unit.window_fixtures import (
    ManualClock,
    SizeDict,
    create_temp_storage_manager,
    make_bounds_dict,
    make_decoration_delta_dict,
    make_fake_topology,
    make_monitor_info_dict,
    make_session_id,
    make_window_info_dict,
    make_window_selector_dict,
)


def test_make_window_info_dict_defaults_and_overrides() -> None:
    # Arrange
    client_size = SizeDict(width=1024, height=768)
    # Act
    default_win = make_window_info_dict()
    custom_win = make_window_info_dict(
        handle="2002",
        process_id=9999,
        process_name="custom.exe",
        title="Custom Title",
        client_size=client_size,
        is_visible=False,
        is_minimized=True,
    )
    # Assert
    assert default_win["handle"] == "1001"
    assert default_win["process_id"] == 1234
    assert default_win["client_size"] == {"width": 800, "height": 600}
    assert default_win["is_visible"] is True
    assert default_win["is_minimized"] is False
    assert custom_win["handle"] == "2002"
    assert custom_win["process_id"] == 9999
    assert custom_win["title"] == "Custom Title"
    assert custom_win["client_size"] == {"width": 1024, "height": 768}
    assert custom_win["is_visible"] is False
    assert custom_win["is_minimized"] is True


def test_make_bounds_dict_validation_and_spaces() -> None:
    # Arrange
    # Act
    client_bounds = make_bounds_dict(x=10, y=20, width=800, height=600, space="CLIENT")
    screen_bounds = make_bounds_dict(x=0, y=0, width=1920, height=1080, space="SCREEN")
    window_bounds = make_bounds_dict(x=5, y=5, width=500, height=400, space="WINDOW")
    # Assert
    assert client_bounds == {
        "x": 10,
        "y": 20,
        "width": 800,
        "height": 600,
        "space": "CLIENT",
    }
    assert screen_bounds["space"] == "SCREEN"
    assert window_bounds["space"] == "WINDOW"
    with pytest.raises(ValueError, match="positive"):
        make_bounds_dict(width=0)
    with pytest.raises(ValueError, match="positive"):
        make_bounds_dict(height=-10)
    with pytest.raises(ValueError, match="CLIENT, WINDOW, or SCREEN"):
        make_bounds_dict(space="DESKTOP")


def test_make_monitor_info_dict_multi_monitor() -> None:
    # Arrange
    primary_bounds = make_bounds_dict(x=0, y=0, width=1920, height=1080, space="SCREEN")
    secondary_bounds = make_bounds_dict(x=1920, y=0, width=1920, height=1080, space="SCREEN")
    # Act
    primary = make_monitor_info_dict(
        monitor_id="mon_0", bounds=primary_bounds, dpi_scale=1.0, is_primary=True
    )
    secondary = make_monitor_info_dict(
        monitor_id="mon_1", bounds=secondary_bounds, dpi_scale=1.5, is_primary=False
    )
    # Assert
    assert primary["bounds"]["x"] == 0
    assert primary["bounds"]["space"] == "SCREEN"
    assert primary["is_primary"] is True
    assert secondary["bounds"]["x"] == 1920
    assert secondary["dpi_scale"] == 1.5
    assert secondary["is_primary"] is False


def test_make_decoration_delta_dict_values() -> None:
    # Arrange
    # Act
    default_delta = make_decoration_delta_dict()
    custom_delta = make_decoration_delta_dict(
        dx=20, dy=50, border_x=10, titlebar_y=40, derived_at_ms=5000
    )
    # Assert
    assert default_delta["dx"] == 22
    assert default_delta["dy"] == 56
    assert default_delta["border_x"] == 11
    assert default_delta["titlebar_y"] == 45
    assert custom_delta["dx"] == 20
    assert custom_delta["derived_at_ms"] == 5000


def test_make_window_selector_dict_validation() -> None:
    # Arrange
    pid = 1234
    # Act
    by_pid = make_window_selector_dict(process_id=pid)
    by_handle = make_window_selector_dict(handle="0x1001")
    by_title = make_window_selector_dict(title_contains="Notepad")
    by_name = make_window_selector_dict(process_name="notepad.exe")
    # Assert
    assert by_pid["process_id"] == 1234
    assert by_handle["handle"] == "0x1001"
    assert by_title["title_contains"] == "Notepad"
    assert by_name["process_name"] == "notepad.exe"
    with pytest.raises(ValueError, match="at least one selector criterion"):
        make_window_selector_dict()


def test_make_fake_topology_multi_window_and_dpi() -> None:
    # Arrange
    window_count = 4
    monitor_count = 2
    # Act
    topo = make_fake_topology(
        window_count=window_count,
        monitor_count=monitor_count,
        base_pid=2000,
        base_handle=5000,
        dpi_scales=[1.0, 2.0],
    )
    empty_topo = make_fake_topology(window_count=0, monitor_count=0)
    # Assert
    assert len(topo["windows"]) == 4
    assert len(topo["monitors"]) == 2
    assert topo["windows"][0]["handle"] == "5000"
    assert topo["windows"][3]["handle"] == "5003"
    assert topo["monitors"][0]["dpi_scale"] == 1.0
    assert topo["monitors"][1]["dpi_scale"] == 2.0
    assert topo["monitors"][1]["bounds"]["x"] == 1920
    assert len(empty_topo["windows"]) == 0
    assert len(empty_topo["monitors"]) == 0


def test_make_session_id_contract() -> None:
    # Arrange
    fixed_suffix = "0123456789abcdef0123456789abcdef"
    # Act
    auto_id = make_session_id()
    fixed_id = make_session_id(hex_suffix=fixed_suffix)
    # Assert
    assert str(auto_id).startswith("ses_")
    assert len(str(auto_id)) == 36
    assert str(auto_id).startswith("ses_")
    assert str(fixed_id) == "ses_0123456789abcdef0123456789abcdef"
    with pytest.raises(ValueError):
        make_session_id(hex_suffix="short")


def test_reexports_and_temp_storage_manager(tmp_path: Path) -> None:
    # Arrange
    payload = {"status": "ok"}
    # Act
    clock = ManualClock(current_ms=100)
    storage_mgr = create_temp_storage_manager(tmp_path)
    storage_mgr.write_json("test.json", payload)
    loaded = storage_mgr.read_json("test.json")
    # Assert
    assert clock.monotonic_ms() == 100
    assert loaded == {"status": "ok"}
    assert (tmp_path / "test.json").is_file()


def test_no_platform_imports_in_fixtures_module() -> None:
    # Arrange
    fixture_path = Path("tests/unit/window_fixtures.py")
    banned = {"ctypes", "win32gui", "win32con", "Xlib"}
    # Act
    tree = ast.parse(fixture_path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module is not None:
                found.add(node.module.split(".")[0])
                if node.module.startswith("taketurn.window"):
                    found.add("taketurn.window")
    # Assert
    assert not (found & banned), f"Banned platform imports found: {found & banned}"
    assert "taketurn.window" not in found
