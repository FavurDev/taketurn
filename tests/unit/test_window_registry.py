"""Red-phase unit tests for WindowRegistry (Phase 3 Sprint 1 Task 5)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from taketurn.errors import (
    InputRejectedError,
    WindowNotFoundError,
    WindowOwnershipError,
)
from taketurn.models import SessionId
from taketurn.window.adapters.base import BoundsPair, WindowAdapterError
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
    adapter: FakeWindowAdapter,
    handle: str,
    title: str,
    pid: int,
    pair: BoundsPair,
    dpi: float = 1.0,
) -> None:
    adapter.add_window(_info(handle, title, pid), pair, dpi=dpi, monitor=_monitor())


def test_resolve_unowned_handle_raises_ownership_error_with_zero_dispatches() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(adapter, "h1", "Target App", 1001, _bounds_pair(0, 0, 100, 100, 0, 0, 120, 130))
    registry = WindowRegistry(adapter=adapter)
    session_id = SessionId("sess_01")
    registry.bind(session_id, WindowSelector(handle="h1"))
    adapter.clear_dispatch_log()
    # Act
    with pytest.raises(WindowOwnershipError) as exc_info:
        registry.resolve(session_id, handle="h_foreign")
    # Assert
    assert exc_info.value.code == "TT-011"
    assert exc_info.value.requested_handle == "h_foreign"
    assert exc_info.value.owned_handle == "h1"
    assert len(adapter.dispatch_log()) == 0


def test_resolve_unbound_session_raises_ownership_error_with_zero_dispatches() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    registry = WindowRegistry(adapter=adapter)
    session_id = SessionId("sess_unbound")
    adapter.clear_dispatch_log()
    # Act
    with pytest.raises(WindowOwnershipError) as exc_info:
        registry.resolve(session_id, handle="h1")
    # Assert
    assert exc_info.value.code == "TT-011"
    assert exc_info.value.requested_handle == "h1"
    assert exc_info.value.owned_handle is None
    assert len(adapter.dispatch_log()) == 0


def test_bind_ambiguous_selector_raises_not_found_error() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    pair = _bounds_pair(0, 0, 100, 100, 0, 0, 120, 130)
    _script(adapter, "h1", "Duplicate App", 2001, pair)
    _script(adapter, "h2", "Duplicate App", 2002, pair)
    registry = WindowRegistry(adapter=adapter)
    session_id = SessionId("sess_02")
    selector = WindowSelector(title_contains="Duplicate")
    adapter.clear_dispatch_log()
    # Act
    with pytest.raises(WindowNotFoundError) as exc_info:
        registry.bind(session_id, selector)
    # Assert
    assert exc_info.value.code == "TT-010"
    assert exc_info.value.candidate_count == 2
    assert exc_info.value.selector == selector
    assert session_id not in registry._bindings
    ops = [r.operation for r in adapter.dispatch_log()]
    assert ops == ["enumerate_windows"]


def test_bind_no_matching_window_raises_not_found_error() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    registry = WindowRegistry(adapter=adapter)
    session_id = SessionId("sess_none")
    selector = WindowSelector(title_contains="Nonexistent")
    adapter.clear_dispatch_log()
    # Act
    with pytest.raises(WindowNotFoundError) as exc_info:
        registry.bind(session_id, selector)
    # Assert
    assert exc_info.value.code == "TT-010"
    assert exc_info.value.candidate_count == 0
    assert exc_info.value.selector == selector
    assert session_id not in registry._bindings
    assert len(adapter.dispatch_log()) == 1


def test_resolve_vanished_window_raises_not_found_error() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(
        adapter,
        "h_vanish",
        "Temporary Window",
        3001,
        _bounds_pair(0, 0, 100, 100, 0, 0, 120, 130),
    )
    registry = WindowRegistry(adapter=adapter)
    session_id = SessionId("sess_03")
    registry.bind(session_id, WindowSelector(handle="h_vanish"))
    adapter.remove_window("h_vanish")
    adapter.clear_dispatch_log()
    # Act
    with pytest.raises(WindowNotFoundError) as exc_info:
        registry.resolve(session_id, handle=None)
    # Assert
    assert exc_info.value.code == "TT-010"
    assert exc_info.value.handle == "h_vanish"
    assert exc_info.value.pid == 3001
    assert exc_info.value.last_known_title == "Temporary Window"
    assert exc_info.value.candidate_count == 0
    ops = [r.operation for r in adapter.dispatch_log()]
    assert not any("foreground" in op or "active" in op for op in ops)


def test_resolve_title_mutation_immunity() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(
        adapter,
        "h_mut",
        "Document 1 - Notepad",
        4001,
        _bounds_pair(0, 0, 100, 100, 0, 0, 120, 130),
    )
    registry = WindowRegistry(adapter=adapter)
    session_id = SessionId("sess_04")
    binding_orig = registry.bind(session_id, WindowSelector(handle="h_mut"))
    adapter.rename_window("h_mut", "Document 1 (Unsaved) - Notepad")
    # Act
    resolved = registry.resolve(session_id, handle=None)
    # Assert
    assert resolved.handle == "h_mut"
    assert resolved.process_id == 4001
    assert resolved.title_at_bind == "Document 1 - Notepad"
    assert binding_orig.title_at_bind == "Document 1 - Notepad"


def test_unbind_idempotence_and_subsequent_resolve_refusal() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(
        adapter,
        "h_unbind",
        "Unbind App",
        5001,
        _bounds_pair(0, 0, 100, 100, 0, 0, 120, 130),
    )
    registry = WindowRegistry(adapter=adapter)
    session_id = SessionId("sess_05")
    registry.bind(session_id, WindowSelector(handle="h_unbind"))
    # Act
    registry.unbind(session_id)
    registry.unbind(session_id)
    adapter.clear_dispatch_log()
    with pytest.raises(WindowOwnershipError) as exc_info:
        registry.resolve(session_id, handle=None)
    # Assert
    assert session_id not in registry._bindings
    assert exc_info.value.code == "TT-011"
    assert exc_info.value.owned_handle is None
    assert len(adapter.dispatch_log()) == 0


def test_bind_derives_runtime_decoration_and_stores_binding() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(
        adapter,
        "h_bind",
        "Bind App",
        6001,
        _bounds_pair(10, 40, 500, 400, 0, 0, 522, 456),
        dpi=1.5,
    )
    registry = WindowRegistry(adapter=adapter)
    session_id = SessionId("sess_06")
    # Act
    binding = registry.bind(session_id, WindowSelector(handle="h_bind"))
    # Assert
    assert binding.handle == "h_bind"
    assert binding.session_id == session_id
    assert binding.decoration.dx == 22
    assert binding.decoration.dy == 56
    assert binding.decoration.border_x == 10
    assert binding.decoration.titlebar_y == 40
    assert binding.dpi_scale == 1.5
    assert registry._bindings[session_id] == binding


def test_refresh_bounds_updates_binding_and_decoration() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(
        adapter,
        "h_refresh",
        "Refresh App",
        7001,
        _bounds_pair(0, 0, 100, 100, 0, 0, 120, 130),
    )
    registry = WindowRegistry(adapter=adapter)
    session_id = SessionId("sess_07")
    registry.bind(session_id, WindowSelector(handle="h_refresh"))
    adapter.mutate_bounds("h_refresh", _bounds_pair(15, 50, 200, 200, 0, 0, 230, 260))
    # Act
    updated = registry.refresh_bounds(session_id)
    # Assert
    assert updated.client_bounds.width == 200
    assert updated.window_bounds.width == 230
    assert updated.decoration.dx == 30
    assert updated.decoration.dy == 60
    assert updated.decoration.border_x == 15
    assert updated.decoration.titlebar_y == 50
    assert registry._bindings[session_id] == updated


def test_adapter_error_wrapping_preserves_origin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    origin = RuntimeError("underlying OS driver failure")

    def _boom(selector: WindowSelector | None = None) -> list[WindowInfo]:
        raise origin

    monkeypatch.setattr(adapter, "enumerate_windows", _boom)
    registry = WindowRegistry(adapter=adapter)
    session_id = SessionId("sess_err")
    # Act
    with pytest.raises(Exception) as exc_info:
        registry.enumerate(session_id)
    # Assert
    assert isinstance(exc_info.value, WindowAdapterError) is True
    assert isinstance(exc_info.value, RuntimeError) is True
    wrapped = exc_info.value
    assert isinstance(wrapped, WindowAdapterError)
    assert wrapped.origin is origin


def test_ast_no_globals_audit_compliance() -> None:
    # Arrange
    path = Path("src/taketurn/window/registry.py")
    source = path.read_text(encoding="utf-8")
    # Act
    tree = ast.parse(source, filename=str(path))
    violations: list[str] = []
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                if isinstance(target, ast.Name) and isinstance(
                    stmt.value, (ast.Dict, ast.List, ast.Set)
                ):
                    violations.append(f"mutable global {target.id}")
        elif isinstance(stmt, ast.AnnAssign):
            if isinstance(stmt.target, ast.Name) and isinstance(
                stmt.value, (ast.Dict, ast.List, ast.Set)
            ):
                violations.append(f"mutable global {stmt.target.id}")
    # Assert
    assert violations == []


def test_enumerate_taketurn_error_passthrough(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    sentinel = InputRejectedError(key_repr="k", reason="boom")

    def _raise(selector: WindowSelector | None = None) -> list[WindowInfo]:
        raise sentinel

    monkeypatch.setattr(adapter, "enumerate_windows", _raise)
    registry = WindowRegistry(adapter=adapter)
    # Act
    with pytest.raises(InputRejectedError) as exc_info:
        registry.enumerate(SessionId("sess_enum_pass"))
    # Assert
    assert exc_info.value is sentinel


def test_bind_enumerate_wrap_preserves_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    origin = RuntimeError("enum boom")

    def _raise(selector: WindowSelector | None = None) -> list[WindowInfo]:
        raise origin

    monkeypatch.setattr(adapter, "enumerate_windows", _raise)
    registry = WindowRegistry(adapter=adapter)
    # Act
    with pytest.raises(WindowAdapterError) as exc_info:
        registry.bind(SessionId("sess_benum_wrap"), WindowSelector(handle="h1"))
    # Assert
    assert exc_info.value.code == "TT-015"
    assert isinstance(exc_info.value, RuntimeError)
    assert exc_info.value.origin is origin


def test_bind_enumerate_taketurn_passthrough(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    sentinel = InputRejectedError(key_repr="k", reason="boom")

    def _raise(selector: WindowSelector | None = None) -> list[WindowInfo]:
        raise sentinel

    monkeypatch.setattr(adapter, "enumerate_windows", _raise)
    registry = WindowRegistry(adapter=adapter)
    # Act
    with pytest.raises(InputRejectedError) as exc_info:
        registry.bind(SessionId("sess_benum_pass"), WindowSelector(handle="h1"))
    # Assert
    assert exc_info.value is sentinel


def test_bind_bounds_wrap_preserves_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(adapter, "h_bw", "Wrap App", 8101, _bounds_pair(0, 0, 100, 100, 0, 0, 120, 130))
    origin = RuntimeError("bounds boom")

    def _raise(handle: str) -> BoundsPair:
        raise origin

    monkeypatch.setattr(adapter, "get_bounds", _raise)
    registry = WindowRegistry(adapter=adapter)
    # Act
    with pytest.raises(WindowAdapterError) as exc_info:
        registry.bind(SessionId("sess_bw"), WindowSelector(handle="h_bw"))
    # Assert
    assert exc_info.value.code == "TT-015"
    assert isinstance(exc_info.value, RuntimeError)
    assert exc_info.value.origin is origin


def test_bind_bounds_taketurn_passthrough(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(adapter, "h_bp", "Pass App", 8102, _bounds_pair(0, 0, 100, 100, 0, 0, 120, 130))
    sentinel = InputRejectedError(key_repr="k", reason="boom")

    def _raise(handle: str) -> BoundsPair:
        raise sentinel

    monkeypatch.setattr(adapter, "get_bounds", _raise)
    registry = WindowRegistry(adapter=adapter)
    # Act
    with pytest.raises(InputRejectedError) as exc_info:
        registry.bind(SessionId("sess_bp"), WindowSelector(handle="h_bp"))
    # Assert
    assert exc_info.value is sentinel


def test_resolve_is_alive_wrap_preserves_origin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(
        adapter,
        "h_riw",
        "Alive Wrap",
        8201,
        _bounds_pair(0, 0, 100, 100, 0, 0, 120, 130),
    )
    registry = WindowRegistry(adapter=adapter)
    session_id = SessionId("sess_riw")
    registry.bind(session_id, WindowSelector(handle="h_riw"))
    origin = RuntimeError("alive boom")

    def _raise(handle: str) -> bool:
        raise origin

    monkeypatch.setattr(adapter, "is_alive", _raise)
    # Act
    with pytest.raises(WindowAdapterError) as exc_info:
        registry.resolve(session_id)
    # Assert
    assert exc_info.value.code == "TT-015"
    assert isinstance(exc_info.value, RuntimeError)
    assert exc_info.value.origin is origin


def test_resolve_is_alive_taketurn_passthrough(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(
        adapter,
        "h_rip",
        "Alive Pass",
        8202,
        _bounds_pair(0, 0, 100, 100, 0, 0, 120, 130),
    )
    registry = WindowRegistry(adapter=adapter)
    session_id = SessionId("sess_rip")
    registry.bind(session_id, WindowSelector(handle="h_rip"))
    sentinel = InputRejectedError(key_repr="k", reason="boom")

    def _raise(handle: str) -> bool:
        raise sentinel

    monkeypatch.setattr(adapter, "is_alive", _raise)
    # Act
    with pytest.raises(InputRejectedError) as exc_info:
        registry.resolve(session_id)
    # Assert
    assert exc_info.value is sentinel


def test_resolve_bounds_vanished_maps_to_not_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(
        adapter,
        "h_rbv",
        "Bounds Vanish",
        8203,
        _bounds_pair(0, 0, 100, 100, 0, 0, 120, 130),
    )
    registry = WindowRegistry(adapter=adapter)
    session_id = SessionId("sess_rbv")
    registry.bind(session_id, WindowSelector(handle="h_rbv"))
    adapter.remove_window("h_rbv")

    def _alive(handle: str) -> bool:
        return True

    monkeypatch.setattr(adapter, "is_alive", _alive)
    # Act
    with pytest.raises(WindowNotFoundError) as exc_info:
        registry.resolve(session_id)
    # Assert
    assert exc_info.value.code == "TT-010"
    assert exc_info.value.handle == "h_rbv"
    assert exc_info.value.pid == 8203
    assert exc_info.value.last_known_title == "Bounds Vanish"


def test_resolve_bounds_taketurn_passthrough(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(
        adapter,
        "h_rbp",
        "Bounds Pass",
        8204,
        _bounds_pair(0, 0, 100, 100, 0, 0, 120, 130),
    )
    registry = WindowRegistry(adapter=adapter)
    session_id = SessionId("sess_rbp")
    registry.bind(session_id, WindowSelector(handle="h_rbp"))
    sentinel = InputRejectedError(key_repr="k", reason="boom")

    def _raise(handle: str) -> BoundsPair:
        raise sentinel

    monkeypatch.setattr(adapter, "get_bounds", _raise)
    # Act
    with pytest.raises(InputRejectedError) as exc_info:
        registry.resolve(session_id)
    # Assert
    assert exc_info.value is sentinel


def test_resolve_bounds_wrap_preserves_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(
        adapter,
        "h_rbw",
        "Bounds Wrap",
        8205,
        _bounds_pair(0, 0, 100, 100, 0, 0, 120, 130),
    )
    registry = WindowRegistry(adapter=adapter)
    session_id = SessionId("sess_rbw")
    registry.bind(session_id, WindowSelector(handle="h_rbw"))
    origin = RuntimeError("bounds boom")

    def _raise(handle: str) -> BoundsPair:
        raise origin

    monkeypatch.setattr(adapter, "get_bounds", _raise)
    # Act
    with pytest.raises(WindowAdapterError) as exc_info:
        registry.resolve(session_id)
    # Assert
    assert exc_info.value.code == "TT-015"
    assert isinstance(exc_info.value, RuntimeError)
    assert exc_info.value.origin is origin


def test_refresh_bounds_unbound_refusal_zero_dispatch() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    registry = WindowRegistry(adapter=adapter)
    session_id = SessionId("sess_funbound")
    adapter.clear_dispatch_log()
    # Act
    with pytest.raises(WindowOwnershipError) as exc_info:
        registry.refresh_bounds(session_id)
    # Assert
    assert exc_info.value.code == "TT-011"
    assert exc_info.value.requested_handle is None
    assert exc_info.value.owned_handle is None
    assert len(adapter.dispatch_log()) == 0


def test_refresh_is_alive_wrap_preserves_origin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(
        adapter,
        "h_fiw",
        "Refresh Alive Wrap",
        8301,
        _bounds_pair(0, 0, 100, 100, 0, 0, 120, 130),
    )
    registry = WindowRegistry(adapter=adapter)
    session_id = SessionId("sess_fiw")
    registry.bind(session_id, WindowSelector(handle="h_fiw"))
    origin = RuntimeError("alive boom")

    def _raise(handle: str) -> bool:
        raise origin

    monkeypatch.setattr(adapter, "is_alive", _raise)
    # Act
    with pytest.raises(WindowAdapterError) as exc_info:
        registry.refresh_bounds(session_id)
    # Assert
    assert exc_info.value.code == "TT-015"
    assert isinstance(exc_info.value, RuntimeError)
    assert exc_info.value.origin is origin


def test_refresh_is_alive_taketurn_passthrough(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(
        adapter,
        "h_fip",
        "Refresh Alive Pass",
        8302,
        _bounds_pair(0, 0, 100, 100, 0, 0, 120, 130),
    )
    registry = WindowRegistry(adapter=adapter)
    session_id = SessionId("sess_fip")
    registry.bind(session_id, WindowSelector(handle="h_fip"))
    sentinel = InputRejectedError(key_repr="k", reason="boom")

    def _raise(handle: str) -> bool:
        raise sentinel

    monkeypatch.setattr(adapter, "is_alive", _raise)
    # Act
    with pytest.raises(InputRejectedError) as exc_info:
        registry.refresh_bounds(session_id)
    # Assert
    assert exc_info.value is sentinel


def test_refresh_vanished_window_raises_not_found() -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(
        adapter,
        "h_fvan",
        "Vanish Refresh",
        8303,
        _bounds_pair(0, 0, 100, 100, 0, 0, 120, 130),
    )
    registry = WindowRegistry(adapter=adapter)
    session_id = SessionId("sess_fvan")
    registry.bind(session_id, WindowSelector(handle="h_fvan"))
    adapter.remove_window("h_fvan")
    # Act
    with pytest.raises(WindowNotFoundError) as exc_info:
        registry.refresh_bounds(session_id)
    # Assert
    assert exc_info.value.code == "TT-010"
    assert exc_info.value.handle == "h_fvan"
    assert exc_info.value.pid == 8303
    assert exc_info.value.last_known_title == "Vanish Refresh"


def test_refresh_bounds_vanished_maps_to_not_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(
        adapter,
        "h_fbv",
        "Refresh Bounds Vanish",
        8304,
        _bounds_pair(0, 0, 100, 100, 0, 0, 120, 130),
    )
    registry = WindowRegistry(adapter=adapter)
    session_id = SessionId("sess_fbv")
    registry.bind(session_id, WindowSelector(handle="h_fbv"))
    adapter.remove_window("h_fbv")

    def _alive(handle: str) -> bool:
        return True

    monkeypatch.setattr(adapter, "is_alive", _alive)
    # Act
    with pytest.raises(WindowNotFoundError) as exc_info:
        registry.refresh_bounds(session_id)
    # Assert
    assert exc_info.value.code == "TT-010"
    assert exc_info.value.handle == "h_fbv"
    assert exc_info.value.pid == 8304
    assert exc_info.value.last_known_title == "Refresh Bounds Vanish"


def test_refresh_bounds_taketurn_passthrough(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(
        adapter,
        "h_fbp",
        "Refresh Bounds Pass",
        8305,
        _bounds_pair(0, 0, 100, 100, 0, 0, 120, 130),
    )
    registry = WindowRegistry(adapter=adapter)
    session_id = SessionId("sess_fbp")
    registry.bind(session_id, WindowSelector(handle="h_fbp"))
    sentinel = InputRejectedError(key_repr="k", reason="boom")

    def _raise(handle: str) -> BoundsPair:
        raise sentinel

    monkeypatch.setattr(adapter, "get_bounds", _raise)
    # Act
    with pytest.raises(InputRejectedError) as exc_info:
        registry.refresh_bounds(session_id)
    # Assert
    assert exc_info.value is sentinel


def test_refresh_bounds_wrap_preserves_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    adapter = FakeWindowAdapter()
    _script(
        adapter,
        "h_fbw",
        "Refresh Bounds Wrap",
        8306,
        _bounds_pair(0, 0, 100, 100, 0, 0, 120, 130),
    )
    registry = WindowRegistry(adapter=adapter)
    session_id = SessionId("sess_fbw")
    registry.bind(session_id, WindowSelector(handle="h_fbw"))
    origin = RuntimeError("bounds boom")

    def _raise(handle: str) -> BoundsPair:
        raise origin

    monkeypatch.setattr(adapter, "get_bounds", _raise)
    # Act
    with pytest.raises(WindowAdapterError) as exc_info:
        registry.refresh_bounds(session_id)
    # Assert
    assert exc_info.value.code == "TT-015"
    assert isinstance(exc_info.value, RuntimeError)
    assert exc_info.value.origin is origin
