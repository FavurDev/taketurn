"""Red-phase unit tests for WindowSessionTarget (Phase 3 Sprint 1 Task 6).

Expected to FAIL (red) until src/taketurn/window/target.py exists.
Headless: FakeWindowAdapter only, no GUI, no sleeps, no wall-clock assertions.
"""

from __future__ import annotations

import ast
import asyncio
from pathlib import Path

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

    # Phase 4 Sprint 3 Task 5 reason: move-only split relocated the
    # WindowSessionTarget class and its _OP_DESCRIPTORS table verbatim into
    # src/taketurn/window/target/_session.py; the deleted single-file path no
    # longer exists, so scan the table's post-split home. Assertion unchanged.
    target_file = Path("src/taketurn/window/target/_session.py")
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
        # Task 7 designed additive observe-op routing extension (18 -> 21 ops).
        "observe",
        "crop_observation",
        "grid_cell_bounds",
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


def _make_observe_target(tmp_path):  # type: ignore[no-untyped-def]
    # Arrange helper: headless FakeWindowAdapter + real StorageManager/Observer.
    from pathlib import Path  # noqa: F401

    from taketurn.artifacts import StorageManager
    from taketurn.window.management import WindowManagementService
    from taketurn.window.observer import WindowObserver

    adapter = FakeWindowAdapter()
    registry = WindowRegistry(adapter=adapter)
    session_id = SessionId("sess_obs")
    _script(
        adapter,
        "w-100",
        "Obs App",
        100,
        _bounds_pair(0, 0, 100, 100, 0, 0, 120, 130),
    )
    registry.bind(session_id, WindowSelector(handle="w-100"))
    storage_manager = StorageManager(tmp_path)
    management = WindowManagementService(registry, adapter)
    observer = WindowObserver(registry, management, adapter, storage_manager)
    target = WindowSessionTarget(
        session_id,
        "win32",
        100,
        "w-100",
        registry,
        adapter,
        observer=observer,  # type: ignore[call-arg]
        storage_manager=storage_manager,  # type: ignore[call-arg]
    )
    return adapter, registry, target


def test_execute_observe_op_dispatches_to_observer_and_returns_canonical_mapping(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Arrange
    _, _, target = _make_observe_target(tmp_path)
    # Act
    result = asyncio.run(target.execute("observe", {"inline_bytes": True, "label": "test_shot"}))
    # Assert
    assert str(result["observation_id"]).startswith("obs_")
    assert result["session_id"] == "sess_obs"
    assert result["backend"] == "fake"
    assert bytes(result["image_bytes"]).startswith(b"\x89PNG\r\n\x1a\n")
    assert result["client_bounds"]["space"] == "client"
    assert result["window_bounds"]["space"] == "screen"
    assert result["decoration"]["dx"] >= 0
    assert "derived_at_ms" in result["decoration"]
    assert result["label"] == "test_shot"


def test_execute_crop_observation_op_dispatches_and_returns_cropped_mapping(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Arrange
    _, _, target = _make_observe_target(tmp_path)
    base_obs_dict = asyncio.run(target.execute("observe", {"inline_bytes": True}))
    crop_region = {"x": 10, "y": 10, "width": 50, "height": 50, "space": "client"}
    # Act
    result = asyncio.run(
        target.execute("crop_observation", {"observation": base_obs_dict, "region": crop_region})
    )
    # Assert
    assert result["region"]["x"] == 10 and result["region"]["y"] == 10
    assert result["region"]["width"] == 50 and result["region"]["height"] == 50
    assert result["session_id"] == "sess_obs"
    assert result["observation_id"] == base_obs_dict["observation_id"]


def test_execute_grid_cell_bounds_op_resolves_and_returns_bounds_mapping(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Arrange
    _, _, target = _make_observe_target(tmp_path)
    # Act
    result = asyncio.run(
        target.execute("grid_cell_bounds", {"cell": "A1", "grid": {"columns": 2, "rows": 2}})
    )
    # Assert
    assert result["x"] == 0 and result["y"] == 0
    assert result["width"] == 50 and result["height"] == 50
    assert result["space"] == "client"


def test_observe_ops_coordinate_conversion_uses_integer_arithmetic(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Arrange
    _, _, target = _make_observe_target(tmp_path)
    # Act
    cell_res = asyncio.run(
        target.execute("grid_cell_bounds", {"cell": "B2", "grid": {"columns": 3, "rows": 3}})
    )
    # Assert
    for key in ("x", "y", "width", "height"):
        assert isinstance(cell_res[key], int)
        assert not isinstance(cell_res[key], bool)
        assert not isinstance(cell_res[key], float)


def test_observe_ops_invalid_arguments_raise_bare_value_error(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Arrange
    _, _, target = _make_observe_target(tmp_path)
    # Act & Assert
    with pytest.raises(ValueError, match="inline_bytes must be a bool"):
        asyncio.run(target.execute("observe", {"inline_bytes": "true"}))
    with pytest.raises(ValueError, match="crop_observation requires an 'observation'"):
        asyncio.run(target.execute("crop_observation", {"observation": None}))
    with pytest.raises(ValueError, match="grid_cell_bounds requires a non-empty string 'cell'"):
        asyncio.run(target.execute("grid_cell_bounds", {"cell": ""}))


def test_observe_ops_tt015_exception_wrapping_preserved(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:  # type: ignore[no-untyped-def]
    # Arrange
    from taketurn.errors import TakeTurnError

    adapter, _, target = _make_observe_target(tmp_path)

    def _boom(handle: str, region=None):  # type: ignore[no-untyped-def]
        raise ZeroDivisionError("simulated low-level failure")

    monkeypatch.setattr(adapter, "capture_client_area", _boom)
    # Act & Assert
    with pytest.raises(TakeTurnError):
        asyncio.run(target.execute("observe", {}))


def test_observe_descriptors_registered_on_class_attribute_with_pep562_bridge() -> None:
    # Arrange
    import ast
    from pathlib import Path

    from taketurn.window import target as target_module

    # Act
    descriptors_class = WindowSessionTarget._OP_DESCRIPTORS
    descriptors_module = getattr(target_module, "_OP_DESCRIPTORS")
    # Phase 4 Sprint 3 Task 5 reason: move-only split relocated the
    # WindowSessionTarget class and its _OP_DESCRIPTORS table verbatim into
    # src/taketurn/window/target/_session.py; the deleted single-file path no
    # longer exists, so scan the table's post-split home. Assertion unchanged:
    # the table must remain a class attribute, never a module-level global.
    tree = ast.parse(Path("src/taketurn/window/target/_session.py").read_text(encoding="utf-8"))
    # Task 7 fix round: scope to module-level statements only so the class
    # attribute (inside ClassDef body) does not count as a module-level assign.
    module_assigns = [
        node
        for node in tree.body
        if isinstance(node, ast.Assign)
        for t in node.targets
        if isinstance(t, ast.Name) and t.id == "_OP_DESCRIPTORS"
    ]
    # Assert
    assert descriptors_class is descriptors_module
    assert "observe" in descriptors_class
    assert "crop_observation" in descriptors_class
    assert "grid_cell_bounds" in descriptors_class
    assert module_assigns == []


def test_observe_ops_append_only_suite_extension() -> None:
    # Arrange
    import taketurn.window.target as target_module

    expected_new = {
        "test_execute_observe_op_dispatches_to_observer_and_returns_canonical_mapping",
        "test_execute_crop_observation_op_dispatches_and_returns_cropped_mapping",
        "test_execute_grid_cell_bounds_op_resolves_and_returns_bounds_mapping",
        "test_observe_ops_coordinate_conversion_uses_integer_arithmetic",
        "test_observe_ops_invalid_arguments_raise_bare_value_error",
        "test_observe_ops_tt015_exception_wrapping_preserved",
        "test_observe_descriptors_registered_on_class_attribute_with_pep562_bridge",
        "test_observe_ops_append_only_suite_extension",
    }
    # Act
    import tests.unit.test_window_session_target as suite

    names = {n for n in dir(suite) if n.startswith("test_")}
    descriptors = getattr(target_module, "_OP_DESCRIPTORS")
    # Assert
    assert expected_new <= names
    assert descriptors is WindowSessionTarget._OP_DESCRIPTORS
    assert "observe" in descriptors
    assert "crop_observation" in descriptors
    assert "grid_cell_bounds" in descriptors


def test_get_observer_requires_injected_observer_or_storage(tmp_path) -> None:
    # Arrange
    import taketurn.window.target as target_module

    adapter = FakeWindowAdapter()
    registry = WindowRegistry(adapter=adapter)
    target = target_module.WindowSessionTarget(
        session_id=SessionId("ses_" + "cd" * 16),
        platform="windows",
        pid=4242,
        handle="w-123",
        registry=registry,
        adapter=adapter,
    )
    # Act / Assert
    with pytest.raises(RuntimeError, match="storage_manager"):
        target.get_observer()


def test_observe_accepts_gridspec_instance_and_rejects_bad_grid(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Arrange
    import asyncio

    from taketurn.window.models import GridSpec

    _, _, target = _make_observe_target(tmp_path)
    # Act: GridSpec instance passes through directly.
    gridspec_result = asyncio.run(
        target.execute("observe", {"grid": GridSpec(columns=2, rows=2), "inline_bytes": True})
    )
    # Assert
    assert gridspec_result["grid"] == {"columns": 2, "rows": 2, "origin": "client"}
    # Act / Assert: non-mapping grid rejected.
    with pytest.raises(ValueError, match="mapping or GridSpec"):
        asyncio.run(target.execute("observe", {"grid": 42}))


def test_observe_validators_reject_bad_types(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Arrange
    import asyncio

    _, _, target = _make_observe_target(tmp_path)
    # Act / Assert: each validator arm raises bare ValueError.
    with pytest.raises(ValueError, match="inline_bytes"):
        asyncio.run(target.execute("observe", {"inline_bytes": "yes"}))
    # Act / Assert
    with pytest.raises(ValueError, match="detect_stale"):
        asyncio.run(target.execute("observe", {"detect_stale": 1}))
    # Act / Assert
    with pytest.raises(ValueError, match="label"):
        asyncio.run(target.execute("observe", {"label": 123}))
    # Act / Assert
    with pytest.raises(ValueError, match="image_ref"):
        asyncio.run(target.execute("observe", {"image_ref": 123}))
    # Act / Assert
    with pytest.raises(ValueError, match="non-empty string 'cell'"):
        asyncio.run(target.execute("grid_cell_bounds", {"grid": {"columns": 2, "rows": 2}}))
    # Act / Assert
    with pytest.raises(ValueError, match="grid specification"):
        asyncio.run(target.execute("grid_cell_bounds", {"cell": "A1"}))
    # Act / Assert
    with pytest.raises(ValueError, match="bounds must be a mapping"):
        asyncio.run(target.execute("observe", {"region": 42}))


def test_dict_to_observation_image_bytes_variants(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Arrange
    import asyncio

    import taketurn.window.target as target_module

    _, _, target = _make_observe_target(tmp_path)
    canonical = asyncio.run(target.execute("observe", {"inline_bytes": True}))
    # Act: bytearray variant.
    as_bytearray = dict(canonical)
    as_bytearray["image_bytes"] = bytearray(bytes(canonical["image_bytes"]))
    obs = target_module._dict_to_observation(as_bytearray)
    # Assert
    assert obs.image_bytes == bytes(canonical["image_bytes"])
    # Act: list-of-ints variant.
    as_list = dict(canonical)
    as_list["image_bytes"] = list(bytes(canonical["image_bytes"]))
    obs_list = target_module._dict_to_observation(as_list)
    # Assert
    assert obs_list.image_bytes == bytes(canonical["image_bytes"])
    # Act / Assert: invalid grid mapping rejected.
    bad_grid = dict(canonical)
    bad_grid["grid"] = 42
    with pytest.raises(ValueError, match="Invalid grid"):
        target_module._dict_to_observation(bad_grid)


def test_parse_bounds_value_passthrough_mapping_and_rejections() -> None:
    # Arrange
    import taketurn.window.target as target_module

    from taketurn.window.models import Bounds, CoordinateSpace

    bounds = Bounds(x=1, y=2, width=3, height=4, space=CoordinateSpace.CLIENT)
    # Act / Assert: Bounds instance passes through untouched.
    assert target_module._parse_bounds_value(bounds) is bounds
    # Act
    parsed = target_module._parse_bounds_value({"x": 1, "y": 2, "width": 3, "height": 4})
    # Assert: default space is client.
    assert (parsed.x, parsed.y, parsed.width, parsed.height) == (1, 2, 3, 4)
    assert parsed.space is CoordinateSpace.CLIENT
    # Act / Assert: non-mapping rejected.
    with pytest.raises(ValueError, match="mapping or Bounds"):
        target_module._parse_bounds_value(42)
    # Act / Assert: bool coordinate rejected as non-int.
    with pytest.raises(ValueError, match="integers"):
        target_module._parse_bounds_value({"x": True, "y": 2, "width": 3, "height": 4})


def test_get_observer_lazy_construction_from_storage(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Arrange
    from taketurn.window.observer import WindowObserver

    _, _, target = _make_observe_target(tmp_path)
    target._observer = None
    # Act
    observer = target.get_observer()
    # Assert: lazily built from the injected storage manager and cached.
    assert isinstance(observer, WindowObserver)
    assert target.get_observer() is observer


def test_observe_op_grid_mapping_and_region_mapping(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Arrange
    import taketurn.window.target as target_module

    _, _, target = _make_observe_target(tmp_path)
    # Act: mapping grid and mapping region both parse.
    result = asyncio.run(
        target.execute(
            "observe",
            {
                "grid": {"columns": 2, "rows": 2},
                "region": {"x": 0, "y": 0, "width": 50, "height": 50, "space": "client"},
                "inline_bytes": True,
            },
        )
    )
    # Assert
    assert result["grid"]["columns"] == 2
    assert result["grid"]["rows"] == 2
    assert result["region"]["width"] == 50
    # Act: canonical mapping round-trips through the region/grid dict branches.
    round_tripped = target_module._dict_to_observation(result)
    # Assert
    assert round_tripped.region is not None
    assert round_tripped.grid is not None


def test_observe_op_invalid_grid_type_rejected(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Arrange
    _, _, target = _make_observe_target(tmp_path)
    # Act / Assert
    with pytest.raises(ValueError, match="mapping or GridSpec"):
        asyncio.run(target.execute("observe", {"grid": 42}))


def test_grid_cell_bounds_gridspec_instance_and_invalid(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Arrange
    from taketurn.window.models import GridSpec

    _, _, target = _make_observe_target(tmp_path)
    # Act: GridSpec instance passes through directly.
    result = asyncio.run(
        target.execute("grid_cell_bounds", {"cell": "A1", "grid": GridSpec(columns=2, rows=2)})
    )
    # Assert
    assert result["x"] == 0 and result["y"] == 0
    assert result["width"] == 50 and result["height"] == 50
    # Act / Assert: non-mapping grid rejected.
    with pytest.raises(ValueError, match="mapping or GridSpec"):
        asyncio.run(target.execute("grid_cell_bounds", {"cell": "A1", "grid": 42}))


def test_crop_observation_accepts_observation_instance(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Arrange
    _, _, target = _make_observe_target(tmp_path)
    observer = target.get_observer()
    obs = asyncio.run(
        observer.capture(
            session_id=target._session_id,
            inline_bytes=True,
            handle=target._handle,
            detect_stale=False,
        )
    )
    # Act: Observation instance (not a mapping) takes the isinstance branch.
    result = asyncio.run(
        target.execute(
            "crop_observation",
            {
                "observation": obs,
                "region": {"x": 0, "y": 0, "width": 10, "height": 10, "space": "client"},
            },
        )
    )
    # Assert: cropped record preserves the source observation id.
    assert result["observation_id"] == obs.observation_id
    assert result["region"]["width"] == 10


def test_crop_and_grid_cell_validator_branches(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Arrange
    _, _, target = _make_observe_target(tmp_path)
    region = {"x": 0, "y": 0, "width": 10, "height": 10, "space": "client"}
    # Act / Assert: crop without an observation rejected.
    with pytest.raises(ValueError):
        asyncio.run(target.execute("crop_observation", {"region": region}))
    # Act / Assert: grid_cell_bounds without a cell rejected.
    with pytest.raises(ValueError):
        asyncio.run(target.execute("grid_cell_bounds", {"grid": {"columns": 2, "rows": 2}}))


def test_dict_to_observation_validation_and_path_branches(tmp_path) -> None:  # type: ignore[no-untyped-def]
    # Arrange
    from pathlib import Path

    import taketurn.window.target as target_module

    _, _, target = _make_observe_target(tmp_path)
    canonical = asyncio.run(target.execute("observe", {"inline_bytes": True}))
    # Act / Assert: empty observation_id rejected.
    bad_id = dict(canonical)
    bad_id["observation_id"] = ""
    with pytest.raises(ValueError, match="observation_id"):
        target_module._dict_to_observation(bad_id)
    # Act / Assert: missing decoration rejected.
    bad_deco = dict(canonical)
    bad_deco["decoration"] = None
    with pytest.raises(ValueError):
        target_module._dict_to_observation(bad_deco)
    # Act / Assert: missing monitor rejected.
    bad_mon = dict(canonical)
    bad_mon["monitor"] = None
    with pytest.raises(ValueError):
        target_module._dict_to_observation(bad_mon)
    # Act / Assert: non-bytes image_bytes rejected.
    bad_bytes = dict(canonical)
    bad_bytes["image_bytes"] = 42
    with pytest.raises(ValueError):
        target_module._dict_to_observation(bad_bytes)
    # Act: Path image_ref normalizes via as_posix.
    as_path = dict(canonical)
    as_path["image_ref"] = Path("shots/obs.png")
    obs = target_module._dict_to_observation(as_path)
    # Assert
    assert obs.image_ref == "shots/obs.png"


# --- Phase 4 Sprint 3 Task 5: move-only split regression tests (UT-3.33..UT-3.36) ---
# RED PHASE: authored before the split; UT-3.34/UT-3.36 require the
# src/taketurn/window/target/ package and must fail until Step 3 lands it.
# UT-3.33 is a same-session manual gate (recorded counts), not a subprocess runner.


TARGET_PACKAGE_DIR = Path("src/taketurn/window/target")

TARGET_PACKAGE_FILES = (
    TARGET_PACKAGE_DIR / "__init__.py",
    TARGET_PACKAGE_DIR / "_keys.py",
    TARGET_PACKAGE_DIR / "_ops.py",
    TARGET_PACKAGE_DIR / "_observation.py",
    TARGET_PACKAGE_DIR / "_session.py",
)

# UT-3.33 recorded pre-split baseline (same-session manual gate; see test docstring).
EXPECTED_PRE_SPLIT_SUITE_COUNTS = {
    "passed": 1152,
    "failed": 0,
    "skipped": 7,
    "deselected": 0,
}

# UT-3.35 real 21-op table read from src/taketurn/window/target.py lines 685-730.
EXPECTED_TARGET_OPS = frozenset(
    {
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
        "observe",
        "crop_observation",
        "grid_cell_bounds",
    }
)


def test_target_split_suite_identity_gate_ut_3_33() -> None:
    """UT-3.33 manual gate: recorded pre-split counts shape for before/after comparison."""
    # Arrange
    counts = EXPECTED_PRE_SPLIT_SUITE_COUNTS
    # Act
    keys = set(counts)
    # Assert
    assert keys == {"passed", "failed", "skipped", "deselected"}
    assert counts["failed"] == 0
    assert counts["deselected"] == 0
    assert counts["passed"] == 1152
    assert counts["skipped"] == 7


def test_public_import_paths_resolve_via_package_ut_3_34() -> None:
    """UT-3.34: public symbols resolve via the target/ package facade with exact __all__."""
    # Arrange
    import taketurn.window.target as target_pkg

    # Act
    package_path = Path(target_pkg.__file__ or "")
    # Assert: package facade exists on disk (fails red phase: single target.py file).
    assert TARGET_PACKAGE_DIR.is_dir(), "target/ package directory missing (pre-split)"
    assert package_path.name == "__init__.py"
    assert target_pkg.__all__ == [
        "WindowSessionTarget",
        "format_window_target_key",
        "parse_window_target_key",
    ]
    assert callable(target_pkg.format_window_target_key)
    assert callable(target_pkg.parse_window_target_key)
    assert isinstance(target_pkg.WindowSessionTarget, type)


def test_op_descriptor_and_target_key_contract_unchanged_ut_3_35() -> None:
    """UT-3.35: 21-op descriptor table and target_key semantics unchanged after split."""
    # Arrange
    import taketurn.window.target as target_module

    adapter = FakeWindowAdapter()
    registry = WindowRegistry(adapter=adapter)
    target = WindowSessionTarget(SessionId("sess_ut335"), "win32", 100, "h1", registry, adapter)
    # Act
    key = target.target_key()
    descriptors = WindowSessionTarget._OP_DESCRIPTORS
    module_descriptors = getattr(target_module, "_OP_DESCRIPTORS")
    # Assert
    assert key == "window:win32:100:h1"
    assert set(descriptors) == set(EXPECTED_TARGET_OPS)
    assert len(descriptors) == 21
    assert module_descriptors is descriptors
    for op in EXPECTED_TARGET_OPS:
        descriptor = descriptors[op]
        assert callable(descriptor.handler)
        assert descriptor.validator is None or callable(descriptor.validator)


def _top_level_imported_names(tree: ast.Module) -> set[str]:
    """Collect fully-qualified names from top-level import statements only."""
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            for alias in node.names:
                names.add(node.module + "." + alias.name)
    return names


def test_target_package_ast_lazy_imports_and_no_eager_cycles_ut_3_36() -> None:
    """UT-3.36: AST scan proves no eager platform imports; PEP 562 bridge present."""
    # Arrange
    eager_markers = ("StorageManager", "WindowObserver", "WindowManagementService")
    # Act: all five package files must exist (fails red phase pre-split).
    for package_file in TARGET_PACKAGE_FILES:
        assert package_file.is_file(), f"missing package file pre-split: {package_file}"
    trees = {
        str(path): ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for path in TARGET_PACKAGE_FILES
    }
    # Assert: no eager top-level platform import in any package file.
    for filename, tree in trees.items():
        top_level = _top_level_imported_names(tree)
        for marker in eager_markers:
            assert not any(
                marker in name for name in top_level
            ), f"{filename} eagerly imports {marker}"
    init_tree = trees[str(TARGET_PACKAGE_DIR / "__init__.py")]
    getattr_defs = [
        node
        for node in init_tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "__getattr__"
    ]
    # Assert: PEP 562 __getattr__ bridge handling _OP_DESCRIPTORS exists.
    assert len(getattr_defs) == 1
    dumped = ast.dump(getattr_defs[0])
    assert "_OP_DESCRIPTORS" in dumped
