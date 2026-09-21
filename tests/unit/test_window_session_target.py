"""Red-phase unit tests for WindowSessionTarget (Phase 3 Sprint 1 Task 6).

Expected to FAIL (red) until src/taketurn/window/target.py exists.
Headless: FakeWindowAdapter only, no GUI, no sleeps, no wall-clock assertions.
"""

from __future__ import annotations

import asyncio

import pytest

from taketurn.capabilities import Capability, CapabilityRecord
from taketurn.errors import CapabilityUnavailableError, WindowOwnershipError
from taketurn.models import SessionId
from taketurn.session import SessionRegistry, SessionTarget
from taketurn.window.adapters.base import (
    AdapterCapabilityProfile,
    BoundsPair,
    WindowAdapterError,
)
from taketurn.window.adapters.fake import FakeWindowAdapter
from taketurn.window.models import (
    Bounds,
    CoordinateSpace,
    MonitorInfo,
    Size,
    WindowInfo,
    WindowSelector,
)
from taketurn.window.registry import WindowRegistry
from taketurn.window.target import (
    WindowSessionTarget,
    format_window_target_key,
    parse_window_target_key,
)


def _info(handle: str, title: str, pid: int) -> WindowInfo:
    return WindowInfo(
        handle=handle,
        process_id=pid,
        process_name="proc",
        title=title,
        client_size=Size(width=100, height=100),
        is_visible=True,
        is_minimized=False,
    )


def _bounds_pair(
    cx: int, cy: int, cw: int, ch: int, wx: int, wy: int, ww: int, wh: int
) -> BoundsPair:
    client = Bounds(x=cx, y=cy, width=cw, height=ch, space=CoordinateSpace.CLIENT)
    window = Bounds(x=wx, y=wy, width=ww, height=wh, space=CoordinateSpace.SCREEN)
    return BoundsPair(client=client, window=window)


def _monitor() -> MonitorInfo:
    return MonitorInfo(
        monitor_id="m0",
        bounds=Bounds(x=0, y=0, width=800, height=600, space=CoordinateSpace.SCREEN),
    )


def _script(
    adapter: FakeWindowAdapter, handle: str, title: str, pid: int, pair: BoundsPair
) -> None:
    adapter.add_window(_info(handle, title, pid), pair, dpi=1.0, monitor=_monitor())


def test_target_key_format_and_stability() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    registry = WindowRegistry(adapter=adapter)
    session_id = SessionId("sess_01")
    target1 = WindowSessionTarget(session_id, "win32", 1234, "5678", registry, adapter)
    target2 = WindowSessionTarget(session_id, "win32", 1234, "5678", registry, adapter)
    # Act
    key1 = target1.target_key()
    key2 = target2.target_key()
    # Assert
    assert key1 == "window:win32:1234:5678"
    assert key2 == key1
    assert hash(key1) == hash(key2)


def test_parse_target_key_round_trip() -> None:
    # Arrange
    key = format_window_target_key("linux", 9876, "0x3a0001")
    # Act
    parsed_platform, parsed_pid, parsed_handle = parse_window_target_key(key)
    # Assert
    assert parsed_platform == "linux"
    assert parsed_pid == 9876
    assert parsed_handle == "0x3a0001"


def test_parse_target_key_malformed_rejections() -> None:
    # Arrange
    invalid_keys = [
        "",
        "window",
        "window:win32:1234",
        "wrong:win32:1234:5678",
        "window::1234:5678",
        "window:win32:not_a_pid:5678",
        "window:win32:-1:5678",
        "window:win32:0:5678",
        "window:win32:1234:",
    ]
    # Act & Assert
    for bad_key in invalid_keys:
        with pytest.raises(ValueError):
            parse_window_target_key(bad_key)


def test_required_capabilities_derived_from_adapter_profile() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    profile = AdapterCapabilityProfile(
        platform="windows",
        backend="fake",
        records={
            Capability.ENUMERATE_WINDOWS: CapabilityRecord(
                Capability.ENUMERATE_WINDOWS, True, "OK", "", ""
            ),
            Capability.FOCUS_WINDOW: CapabilityRecord(
                Capability.FOCUS_WINDOW, False, "BLOCKED", "", ""
            ),
            Capability.INPUT_BASIC: CapabilityRecord(Capability.INPUT_BASIC, True, "OK", "", ""),
        },
    )
    adapter.set_capability_profile(profile)
    registry = WindowRegistry(adapter=adapter)
    target = WindowSessionTarget(SessionId("sess_01"), "win32", 100, "h1", registry, adapter)
    # Act
    caps = target.required_capabilities()
    # Assert
    assert caps == frozenset({"enumerate_windows", "input_basic"})
    assert "focus_window" not in caps


def test_capability_gate_refusal_at_session_birth_with_zero_dispatches() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    registry = WindowRegistry(adapter=adapter)
    session_registry = SessionRegistry()
    target = WindowSessionTarget(
        SessionId("sess_birth"),
        "win32",
        100,
        "h1",
        registry,
        adapter,
        required_caps=frozenset({"unsupported_cap"}),
    )
    adapter.clear_dispatch_log()
    # Act & Assert
    with pytest.raises(CapabilityUnavailableError):
        session_registry.create(target)
    assert len(adapter.dispatch_log()) == 0


def test_execute_unbound_session_raises_ownership_error_with_zero_dispatches() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    registry = WindowRegistry(adapter=adapter)
    target = WindowSessionTarget(SessionId("sess_unbound"), "win32", 100, "h1", registry, adapter)
    adapter.clear_dispatch_log()
    # Act
    with pytest.raises(WindowOwnershipError) as exc_info:
        asyncio.run(target.execute("get_bounds", {}))
    # Assert
    assert exc_info.value.requested_handle == "h1"
    assert exc_info.value.owned_handle is None
    assert len(adapter.dispatch_log()) == 0


def test_execute_foreign_handle_raises_ownership_error_with_zero_dispatches() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    registry = WindowRegistry(adapter=adapter)
    session_id = SessionId("sess_bound")
    _script(
        adapter,
        "h_owned",
        "Owned App",
        100,
        _bounds_pair(0, 0, 100, 100, 0, 0, 120, 130),
    )
    registry.bind(session_id, WindowSelector(handle="h_owned"))
    target = WindowSessionTarget(session_id, "win32", 100, "h_foreign", registry, adapter)
    adapter.clear_dispatch_log()
    # Act
    with pytest.raises(WindowOwnershipError) as exc_info:
        asyncio.run(target.execute("get_bounds", {}))
    # Assert
    assert exc_info.value.requested_handle == "h_foreign"
    assert exc_info.value.owned_handle == "h_owned"
    assert len(adapter.dispatch_log()) == 0


def test_execute_supported_ops_dispatch_successfully() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    registry = WindowRegistry(adapter=adapter)
    session_id = SessionId("sess_exec")
    _script(adapter, "h1", "Exec App", 100, _bounds_pair(10, 20, 100, 100, 0, 0, 120, 130))
    registry.bind(session_id, WindowSelector(handle="h1"))
    target = WindowSessionTarget(session_id, "win32", 100, "h1", registry, adapter)
    # Act & Assert
    bounds_res = asyncio.run(target.execute("get_bounds", {}))
    assert "client" in bounds_res and "window" in bounds_res
    refresh_res = asyncio.run(target.execute("refresh_bounds", {}))
    assert "client" in refresh_res and "window" in refresh_res
    alive_res = asyncio.run(target.execute("is_alive", {}))
    assert alive_res["alive"] is True
    render_res = asyncio.run(target.execute("is_renderable", {}))
    assert render_res["renderable"] is True
    focus_res = asyncio.run(target.execute("focus_once", {}))
    assert focus_res["focused"] is True
    cap_res = asyncio.run(target.execute("capture_client_area", {}))
    assert cap_res["width"] == 100
    assert cap_res["backend"] == "fake"


def test_execute_origin_preserving_error_wrapping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    registry = WindowRegistry(adapter=adapter)
    session_id = SessionId("sess_wrap")
    _script(adapter, "h1", "Wrap App", 100, _bounds_pair(0, 0, 100, 100, 0, 0, 120, 130))
    registry.bind(session_id, WindowSelector(handle="h1"))
    target = WindowSessionTarget(session_id, "win32", 100, "h1", registry, adapter)
    origin = RuntimeError("device driver fault")

    def _boom(handle: str) -> BoundsPair:
        raise origin

    monkeypatch.setattr(adapter, "get_bounds", _boom)
    # Act & Assert
    with pytest.raises(WindowAdapterError) as exc_info:
        asyncio.run(target.execute("get_bounds", {}))
    assert isinstance(exc_info.value, RuntimeError) is True
    assert exc_info.value.origin is origin


def test_release_idempotent_and_never_terminates() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    registry = WindowRegistry(adapter=adapter)
    target = WindowSessionTarget(SessionId("sess_rel"), "win32", 100, "h1", registry, adapter)
    # Act
    asyncio.run(target.release())
    asyncio.run(target.release())
    # Assert
    assert target._released is True


def test_session_target_structural_conformance() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    registry = WindowRegistry(adapter=adapter)
    target = WindowSessionTarget(SessionId("sess_proto"), "win32", 100, "h1", registry, adapter)
    # Act
    conforms = isinstance(target, SessionTarget)
    # Assert
    assert conforms is True
    assert WindowSessionTarget.__bases__ == (object,)


def _bound_target(
    session_name: str, handle: str = "h1"
) -> tuple[FakeWindowAdapter, WindowRegistry, WindowSessionTarget]:
    """Build a bound target with a scripted window."""
    adapter = FakeWindowAdapter()
    registry = WindowRegistry(adapter=adapter)
    session_id = SessionId(session_name)
    _script(adapter, handle, "App", 100, _bounds_pair(0, 0, 100, 100, 0, 0, 120, 130))
    registry.bind(session_id, WindowSelector(handle=handle))
    target = WindowSessionTarget(session_id, "win32", 100, handle, registry, adapter)
    return adapter, registry, target


def test_execute_descriptor_table_coverage_and_dry_dispatch() -> None:
    # Arrange
    import ast
    from pathlib import Path

    target_file = Path("src/taketurn/window/target.py")
    expected_ops = {
        "get_bounds",
        "refresh_bounds",
        "is_alive",
        "is_renderable",
        "focus_once",
        "capture_client_area",
        "key_press",
        "key_down",
        "key_up",
        "type_text",
        "hotkey",
        "click",
        "double_click",
        "move",
        "pointer_down",
        "pointer_up",
        "drag",
        "scroll",
    }
    # Act
    tree = ast.parse(target_file.read_text(encoding="utf-8"))
    table_keys: set[str] = set()
    try_count = 99
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id == "_OP_DESCRIPTORS":
                    if isinstance(node.value, ast.Dict):
                        for k in node.value.keys:
                            if isinstance(k, ast.Constant) and isinstance(k.value, str):
                                table_keys.add(k.value)
        if isinstance(node, ast.ClassDef) and node.name == "WindowSessionTarget":
            for item in node.body:
                if (
                    isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and item.name == "execute"
                ):
                    try_count = sum(1 for n in ast.walk(item) if isinstance(n, ast.Try))
    # Assert
    assert table_keys == expected_ops
    assert try_count <= 1


def test_execute_key_ops_validation_and_dispatch() -> None:
    # Arrange
    from taketurn.window.adapters.base import KeyAction

    adapter, _, target = _bound_target("sess_key")
    adapter.clear_dispatch_log()
    # Act
    res_press = asyncio.run(target.execute("key_press", {"key": "Enter"}))
    res_down = asyncio.run(target.execute("key_down", {"key": "Shift"}))
    res_up = asyncio.run(target.execute("key_up", {"key": "Shift"}))
    # Assert
    assert res_press == {"dispatched": "key_press"}
    assert res_down == {"dispatched": "key_down"}
    assert res_up == {"dispatched": "key_up"}
    log = [r for r in adapter.dispatch_log() if r.operation == "send_key"]
    assert len(log) == 3
    assert log[0].arguments.get("action") == KeyAction.PRESS
    assert log[1].arguments.get("action") == KeyAction.DOWN
    assert log[2].arguments.get("action") == KeyAction.UP


def test_execute_key_invalid_arguments_raise_value_error() -> None:
    # Arrange
    _, _, target = _bound_target("sess_key_bad")
    # Act & Assert
    with pytest.raises(ValueError, match="key must be a non-empty string"):
        asyncio.run(target.execute("key_press", {"key": ""}))
    with pytest.raises(ValueError, match="key must be a non-empty string"):
        asyncio.run(target.execute("key_press", {"key": 123}))
    with pytest.raises(ValueError, match="key must be a non-empty string"):
        asyncio.run(target.execute("key_press", {}))


def test_execute_type_text_and_hotkey_dispatch_and_validation() -> None:
    # Arrange
    _, _, target = _bound_target("sess_text")
    # Act
    res_type = asyncio.run(target.execute("type_text", {"text": "abc"}))
    res_hotkey = asyncio.run(target.execute("hotkey", {"keys": ["ctrl", "c"]}))
    # Assert
    assert res_type == {"dispatched": "type_text", "length": 3}
    assert res_hotkey == {"dispatched": "hotkey", "keys": ["ctrl", "c"]}
    with pytest.raises(ValueError, match="text must be a string"):
        asyncio.run(target.execute("type_text", {"text": 123}))
    with pytest.raises(ValueError, match="keys must be a non-empty sequence of strings"):
        asyncio.run(target.execute("hotkey", {"keys": []}))
    with pytest.raises(ValueError, match="keys must be a non-empty sequence of strings"):
        asyncio.run(target.execute("hotkey", {"keys": "not-a-list"}))


def test_execute_pointer_ops_coordinate_validation_and_bool_rejection() -> None:
    # Arrange
    _, _, target = _bound_target("sess_ptr")
    # Act
    res_click = asyncio.run(target.execute("click", {"x": 10, "y": 20, "button": "left"}))
    res_move = asyncio.run(target.execute("move", {}))
    # Assert
    assert res_click == {"dispatched": "click"}
    assert res_move == {"dispatched": "move"}
    with pytest.raises(ValueError, match="x and y must be integers"):
        asyncio.run(target.execute("click", {"x": True, "y": 20}))
    with pytest.raises(ValueError, match="x and y must be integers"):
        asyncio.run(target.execute("click", {"x": 10, "y": False}))
    with pytest.raises(ValueError, match="x and y must be integers"):
        asyncio.run(target.execute("click", {"x": "10", "y": 20}))


def test_execute_drag_and_scroll_coordinate_validation() -> None:
    # Arrange
    _, _, target = _bound_target("sess_drag")
    # Act
    res_drag = asyncio.run(
        target.execute("drag", {"start_x": 0, "start_y": 0, "end_x": 50, "end_y": 50})
    )
    res_scroll = asyncio.run(target.execute("scroll", {"x": 10, "y": 10, "delta": 120}))
    # Assert
    assert res_drag == {"dispatched": "drag"}
    assert res_scroll == {"dispatched": "scroll"}
    with pytest.raises(ValueError, match="drag coordinates must be integers"):
        asyncio.run(
            target.execute("drag", {"start_x": True, "start_y": 0, "end_x": 50, "end_y": 50})
        )
    with pytest.raises(ValueError, match="x, y and delta must be integers"):
        asyncio.run(target.execute("scroll", {"x": 10, "y": 10, "delta": True}))


def test_execute_unsupported_op_raises_value_error() -> None:
    # Arrange
    adapter, _, target = _bound_target("sess_unsup")
    adapter.clear_dispatch_log()
    # Act & Assert
    with pytest.raises(ValueError, match="Unsupported operation: non_existent_op"):
        asyncio.run(target.execute("non_existent_op", {}))
    action_ops = [r for r in adapter.dispatch_log() if r.operation in ("send_key", "send_pointer")]
    assert action_ops == []


def test_execute_descriptor_table_extensibility(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    from taketurn.window import target as target_module

    _, _, target = _bound_target("sess_ext")
    op_desc_cls = getattr(target_module, "_OpDescriptor")
    table = getattr(target_module, "_OP_DESCRIPTORS")
    descriptor = op_desc_cls(handler=lambda tgt, payload: {"custom": "ok", "val": payload.get("v")})
    # Act
    monkeypatch.setitem(table, "custom_op", descriptor)
    res = asyncio.run(target.execute("custom_op", {"v": 42}))
    # Assert
    assert res == {"custom": "ok", "val": 42}
