"""Red-phase unit tests for the WindowPlatformAdapter seam (Phase 3 Sprint 1 Task 3)."""

from __future__ import annotations

import ast
import inspect
import sys
import types
from pathlib import Path

import pytest

from taketurn.capabilities import Capability, CapabilityRecord
from taketurn.errors import CapabilityUnavailableError, TakeTurnError
from taketurn.errors import InputRejectedError, ObservationError, WindowNotFoundError
from taketurn.window.adapters.base import (
    AdapterCapabilityProfile,
    BoundsPair,
    KeyAction,
    PointerAction,
    ScreenPoint,
    WindowPlatformAdapter,
)
from taketurn.window.adapters import select_adapter
from taketurn.window.models import Bounds, CoordinateSpace


def _valid_records() -> dict[Capability, CapabilityRecord]:
    # Arrange helper: minimal valid Phase 2 records.
    return {
        Capability.ENUMERATE_WINDOWS: CapabilityRecord(
            Capability.ENUMERATE_WINDOWS, True, "OK", "evidence", "source"
        ),
    }


def test_protocol_structural_conformance() -> None:
    # Arrange
    from taketurn.window.models import (
        CapturedImage,
        MonitorInfo,
        WindowInfo,
        WindowSelector,
    )

    class _MinimalFakeAdapter:
        def capability_profile(self) -> AdapterCapabilityProfile:
            raise NotImplementedError

        def enumerate_windows(self, selector: WindowSelector | None = None) -> list[WindowInfo]:
            raise NotImplementedError

        def get_bounds(self, handle: str) -> BoundsPair:
            raise NotImplementedError

        def is_alive(self, handle: str) -> bool:
            raise NotImplementedError

        def is_renderable(self, handle: str) -> bool:
            raise NotImplementedError

        def focus_once(self, handle: str) -> bool:
            raise NotImplementedError

        def send_key(self, handle: str, key: str, action: KeyAction) -> None:
            raise NotImplementedError

        def send_pointer(
            self,
            handle: str,
            point: ScreenPoint,
            action: PointerAction,
            button: str | None = None,
            scroll_delta: int = 0,
        ) -> None:
            raise NotImplementedError

        def capture_client_area(self, handle: str, region: Bounds | None = None) -> CapturedImage:
            raise NotImplementedError

        def dpi_scale(self, handle: str) -> float:
            raise NotImplementedError

        def monitor_of(self, handle: str) -> MonitorInfo:
            raise NotImplementedError

        def desired_error_type(self) -> type[Exception]:
            from taketurn.window.adapters.base import WindowAdapterError as _WAE

            return _WAE

        def spawn_error_type(self, origin_type: type[Exception]) -> type[Exception]:
            from taketurn.window.adapters.base import WindowAdapterError as _WAE

            return type(f"WindowAdapterError_{origin_type.__name__}", (_WAE, origin_type), {})

    # Act
    adapter = _MinimalFakeAdapter()
    # Assert
    assert isinstance(adapter, WindowPlatformAdapter) is True


def test_focus_once_signature_no_retry_parameter() -> None:
    # Arrange
    sig = inspect.signature(WindowPlatformAdapter.focus_once)
    # Act
    names = list(sig.parameters.keys())
    # Assert
    assert names == ["self", "handle"]
    for banned in ("retries", "retry_count", "timeout", "delay_ms", "interval_ms"):
        assert banned not in names
    assert sig.return_annotation is bool


def test_adapter_capability_profile_construction_validation() -> None:
    # Arrange
    records = _valid_records()
    # Act
    profile = AdapterCapabilityProfile(
        platform="windows", backend="win32_gdi", records=records, notes=["note 1"]
    )
    # Assert
    assert profile.platform == "windows"
    assert profile.backend == "win32_gdi"
    assert profile.notes == ["note 1"]
    with pytest.raises(ValueError, match="platform"):
        AdapterCapabilityProfile(platform="darwin", backend="win32_gdi", records=records)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="backend"):
        AdapterCapabilityProfile(platform="windows", backend="", records=records)
    with pytest.raises(ValueError, match="records"):
        AdapterCapabilityProfile(
            platform="windows",
            backend="win32_gdi",
            records={"not_a_cap": next(iter(records.values()))},
        )  # type: ignore[dict-item]
    with pytest.raises(ValueError, match="notes"):
        AdapterCapabilityProfile(
            platform="windows", backend="win32_gdi", records=records, notes="not a list"
        )  # type: ignore[arg-type]
    from dataclasses import FrozenInstanceError

    with pytest.raises(FrozenInstanceError):
        profile.backend = "new"  # type: ignore[misc]


def test_adapter_terminal_leaf_imports() -> None:
    # Arrange
    repo_root = Path(__file__).resolve().parents[2]
    base_src = (repo_root / "src" / "taketurn" / "window" / "adapters" / "base.py").read_text(
        encoding="utf-8"
    )
    init_src = (repo_root / "src" / "taketurn" / "window" / "adapters" / "__init__.py").read_text(
        encoding="utf-8"
    )
    # Act
    imported: list[str] = []
    for source in (base_src, init_src):
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imported.append(node.module)
    # Assert
    banned = (
        "taketurn.session",
        "taketurn.concurrency",
        "taketurn.runtime",
        "taketurn.artifacts",
        "taketurn.registry",
        "taketurn.control",
    )
    for mod in imported:
        for bad in banned:
            assert bad not in mod, f"banned import {mod}"
        allowed = (
            mod in sys.stdlib_module_names
            or mod.split(".")[0] in sys.stdlib_module_names
            or mod == "taketurn.errors"
            or mod.startswith("taketurn.errors")
            or mod == "taketurn.capabilities"
            or mod.startswith("taketurn.capabilities")
            or mod == "taketurn.window.models"
            or mod.startswith("taketurn.window.models")
            or mod == "taketurn.window.detect"
            or mod.startswith("taketurn.window.adapters")
            or mod in ("collections.abc", "dataclasses", "enum", "typing", "os", "sys")
        )
        assert allowed, f"unexpected import {mod}"


def test_select_adapter_host_simulation(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange: stub the fake module before lazy import runs (linux branches).
    # T7: win32 resolves to the real WindowsAdapter (Phase 3 Sprint 4 Task 7).
    from taketurn.window.adapters.windows import WindowsAdapter

    stub = types.ModuleType("taketurn.window.adapters.fake")

    class FakeWindowAdapter:
        pass

    stub.FakeWindowAdapter = FakeWindowAdapter  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "taketurn.window.adapters.fake", stub)
    # Act & Assert
    from taketurn.window.adapters.linux_x11 import LinuxX11Adapter

    assert select_adapter(platform_override="win32", env_override={}) is WindowsAdapter  # type: ignore[comparison-overlap]  # select_adapter returns class type; exact class identity check
    assert (
        select_adapter(platform_override="linux", env_override={"DISPLAY": ":0"}) is LinuxX11Adapter
    )  # type: ignore[comparison-overlap]  # select_adapter returns class type; exact class identity check
    assert (
        select_adapter(platform_override="linux", env_override={"WAYLAND_DISPLAY": "wayland-0"})
        is LinuxX11Adapter  # type: ignore[comparison-overlap]  # select_adapter returns class type; exact class identity check
    )
    assert select_adapter(platform_override="linux", env_override={}) is LinuxX11Adapter  # type: ignore[comparison-overlap]  # select_adapter returns class type; exact class identity check
    with pytest.raises(TakeTurnError, match="darwin"):
        select_adapter(platform_override="darwin", env_override={})


def test_support_types_validation_and_immutability() -> None:
    # Arrange
    client_b = Bounds(x=0, y=0, width=100, height=50, space=CoordinateSpace.CLIENT)
    window_b = Bounds(x=0, y=0, width=120, height=80, space=CoordinateSpace.SCREEN)
    # Act
    point = ScreenPoint(x=100, y=200)
    pair = BoundsPair(client=client_b, window=window_b)
    # Assert
    assert point.x == 100 and point.y == 200
    from dataclasses import FrozenInstanceError

    with pytest.raises(FrozenInstanceError):
        point.x = 1  # type: ignore[misc]
    with pytest.raises(ValueError):
        ScreenPoint(x=1.5, y=2)  # type: ignore[arg-type]
    with pytest.raises(FrozenInstanceError):
        pair.client = client_b  # type: ignore[misc]
    bad_client = Bounds(x=0, y=0, width=10, height=10, space=CoordinateSpace.SCREEN)
    with pytest.raises(ValueError):
        BoundsPair(client=bad_client, window=window_b)
    bad_window = Bounds(x=0, y=0, width=10, height=10, space=CoordinateSpace.CLIENT)
    with pytest.raises(ValueError):
        BoundsPair(client=client_b, window=bad_window)
    assert {m.name for m in KeyAction} == {"PRESS", "DOWN", "UP"}
    assert {m.name for m in PointerAction} == {
        "MOVE",
        "DOWN",
        "UP",
        "CLICK",
        "DOUBLE_CLICK",
        "SCROLL",
    }


def test_adapter_error_paths_and_diagnostics() -> None:
    # Arrange
    from taketurn.window.models import CapturedImage

    class _ErrorSimulatingAdapter:
        def enumerate_windows(self, selector: object = None) -> list[object]:
            raise CapabilityUnavailableError(
                Capability.ENUMERATE_WINDOWS,
                "linux",
                "wayland",
                "enumerate_windows",
                "BLOCKED",
                "verdict",
            )

        def send_key(self, handle: str, key: str, action: KeyAction) -> None:
            raise InputRejectedError(key_repr=key, reason="unmappable")

        def send_pointer(
            self,
            handle: str,
            point: ScreenPoint,
            action: PointerAction,
            button: str | None = None,
            scroll_delta: int = 0,
        ) -> None:
            raise InputRejectedError(key_repr=f"({point.x},{point.y})", reason="out of bounds")

        def capture_client_area(self, handle: str, region: object = None) -> CapturedImage:
            raise ObservationError(backend="gdi", reason="unavailable")

    adapter = _ErrorSimulatingAdapter()
    # Act & Assert
    with pytest.raises(CapabilityUnavailableError) as exc1:
        adapter.enumerate_windows()
    assert exc1.value.capability is Capability.ENUMERATE_WINDOWS
    with pytest.raises(InputRejectedError) as exc2:
        adapter.send_key("h", "F99", KeyAction.PRESS)
    assert "F99" in str(exc2.value)
    with pytest.raises(InputRejectedError):
        adapter.send_pointer("h", ScreenPoint(x=9999, y=9999), PointerAction.CLICK)
    with pytest.raises(CapabilityUnavailableError) as exc3:
        raise CapabilityUnavailableError(
            Capability.CAPTURE_ACCELERATED,
            "windows",
            "gdi",
            "capture_client_area",
            "NEGATIVE_RESULT",
            "capture_accelerated unavailable",
        )
    assert "capture_accelerated" in str(exc3.value)
    with pytest.raises(ObservationError) as exc4:
        adapter.capture_client_area("h")
    assert exc4.value.backend == "gdi"


def test_stale_handle_asymmetry() -> None:
    # Arrange
    from taketurn.window.models import MonitorInfo

    class _StaleHandleSimulatingAdapter:
        def is_alive(self, handle: str) -> bool:
            return False

        def is_renderable(self, handle: str) -> bool:
            return False

        def get_bounds(self, handle: str) -> BoundsPair:
            raise WindowNotFoundError(handle=handle)

        def dpi_scale(self, handle: str) -> float:
            raise WindowNotFoundError(handle=handle)

        def monitor_of(self, handle: str) -> MonitorInfo:
            raise WindowNotFoundError(handle=handle)

    adapter = _StaleHandleSimulatingAdapter()
    # Act & Assert
    assert adapter.is_alive("dead_0x0") is False
    assert adapter.is_renderable("dead_0x0") is False
    with pytest.raises(WindowNotFoundError, match="dead_0x0"):
        adapter.get_bounds("dead_0x0")
    with pytest.raises(WindowNotFoundError, match="dead_0x0"):
        adapter.dpi_scale("dead_0x0")
    with pytest.raises(WindowNotFoundError, match="dead_0x0"):
        adapter.monitor_of("dead_0x0")


def test_window_adapter_error_code_tt015() -> None:
    # Arrange & Act
    from taketurn.window.adapters.base import WindowAdapterError

    code = WindowAdapterError.code
    # Assert
    assert code == "TT-015"


def test_fresh_error_type_rederivation_across_origins() -> None:
    # Arrange
    from taketurn.window.adapters.base import WindowAdapterError, fresh_error_type
    from taketurn.window.models import (
        CapturedImage,
        MonitorInfo,
        WindowInfo,
        WindowSelector,
    )

    class _AccessorAdapter:
        def capability_profile(self) -> AdapterCapabilityProfile:
            raise NotImplementedError

        def enumerate_windows(self, selector: WindowSelector | None = None) -> list[WindowInfo]:
            raise NotImplementedError

        def get_bounds(self, handle: str) -> BoundsPair:
            raise NotImplementedError

        def is_alive(self, handle: str) -> bool:
            raise NotImplementedError

        def is_renderable(self, handle: str) -> bool:
            raise NotImplementedError

        def focus_once(self, handle: str) -> bool:
            raise NotImplementedError

        def send_key(self, handle: str, key: str, action: KeyAction) -> None:
            raise NotImplementedError

        def send_pointer(
            self,
            handle: str,
            point: ScreenPoint,
            action: PointerAction,
            button: str | None = None,
            scroll_delta: int = 0,
        ) -> None:
            raise NotImplementedError

        def capture_client_area(self, handle: str, region: Bounds | None = None) -> CapturedImage:
            raise NotImplementedError

        def dpi_scale(self, handle: str) -> float:
            raise NotImplementedError

        def monitor_of(self, handle: str) -> MonitorInfo:
            raise NotImplementedError

        def desired_error_type(self) -> type[Exception]:
            return WindowAdapterError

        def spawn_error_type(self, origin_type: type[Exception]) -> type[Exception]:
            return type(
                f"WindowAdapterError_{origin_type.__name__}",
                (WindowAdapterError, origin_type),
                {},
            )

    adapter = _AccessorAdapter()
    # Act
    cls_rt = fresh_error_type(adapter, RuntimeError("rt"))
    cls_os = fresh_error_type(adapter, OSError("os"))
    # Assert
    assert issubclass(cls_rt, WindowAdapterError) is True
    assert issubclass(cls_rt, RuntimeError) is True
    assert issubclass(cls_os, WindowAdapterError) is True
    assert issubclass(cls_os, OSError) is True


def test_directive_24_exception_transparency_base() -> None:
    # Arrange
    from taketurn.window.adapters.base import WindowAdapterError, wrap_adapter_error
    from taketurn.window.models import (
        CapturedImage,
        MonitorInfo,
        WindowInfo,
        WindowSelector,
    )

    class _AccessorAdapter:
        def capability_profile(self) -> AdapterCapabilityProfile:
            raise NotImplementedError

        def enumerate_windows(self, selector: WindowSelector | None = None) -> list[WindowInfo]:
            raise NotImplementedError

        def get_bounds(self, handle: str) -> BoundsPair:
            raise NotImplementedError

        def is_alive(self, handle: str) -> bool:
            raise NotImplementedError

        def is_renderable(self, handle: str) -> bool:
            raise NotImplementedError

        def focus_once(self, handle: str) -> bool:
            raise NotImplementedError

        def send_key(self, handle: str, key: str, action: KeyAction) -> None:
            raise NotImplementedError

        def send_pointer(
            self,
            handle: str,
            point: ScreenPoint,
            action: PointerAction,
            button: str | None = None,
            scroll_delta: int = 0,
        ) -> None:
            raise NotImplementedError

        def capture_client_area(self, handle: str, region: Bounds | None = None) -> CapturedImage:
            raise NotImplementedError

        def dpi_scale(self, handle: str) -> float:
            raise NotImplementedError

        def monitor_of(self, handle: str) -> MonitorInfo:
            raise NotImplementedError

        def desired_error_type(self) -> type[Exception]:
            return WindowAdapterError

        def spawn_error_type(self, origin_type: type[Exception]) -> type[Exception]:
            return type(
                f"WindowAdapterError_{origin_type.__name__}",
                (WindowAdapterError, origin_type),
                {},
            )

    adapter = _AccessorAdapter()
    origin = ValueError("bad value")
    # Act
    exc = wrap_adapter_error(adapter, origin)
    # Assert
    assert isinstance(exc, WindowAdapterError) is True
    assert isinstance(exc, ValueError) is True
    assert type(origin).__name__ in str(exc)
    assert str(origin) in str(exc)


def test_directive_25_accessor_driven_derivation_base() -> None:
    # Arrange
    from taketurn.window.adapters.base import WindowAdapterError, fresh_error_type

    class CustomPlatformSubstitutedError(WindowAdapterError, KeyError):
        pass

    class _SubstitutingAdapter:
        def desired_error_type(self) -> type[Exception]:
            return CustomPlatformSubstitutedError

        def spawn_error_type(self, origin_type: type[Exception]) -> type[Exception]:
            return CustomPlatformSubstitutedError

    adapter = _SubstitutingAdapter()
    # Act
    cls = fresh_error_type(adapter, KeyError("missing"))  # type: ignore[arg-type]
    # Assert
    assert cls is CustomPlatformSubstitutedError


def test_select_adapter_no_dead_env_reads() -> None:
    # Arrange
    repo_root = Path(__file__).resolve().parents[2]
    source = (repo_root / "src" / "taketurn" / "window" / "adapters" / "__init__.py").read_text(
        encoding="utf-8"
    )
    tree = ast.parse(source)
    # Act
    constants = [
        n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
    ]
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)
    targets = [
        t.id
        for n in ast.walk(tree)
        if isinstance(n, ast.Assign)
        for t in n.targets
        if isinstance(t, ast.Name)
    ]
    # Assert
    assert "DISPLAY" not in constants
    assert "WAYLAND_DISPLAY" not in constants
    assert "os" not in imported
    assert "_" not in targets


@pytest.mark.parametrize(
    "env_override",
    [
        None,
        {},
        {"DISPLAY": ":0"},
        {"WAYLAND_DISPLAY": "wayland-0"},
        {"FOO": "bar", "BAZ": "123"},
    ],
)
def test_select_adapter_linux_env_override_invariance(
    monkeypatch: pytest.MonkeyPatch, env_override: dict[str, str] | None
) -> None:
    # Arrange
    stub = types.ModuleType("taketurn.window.adapters.fake")

    class FakeWindowAdapter:
        pass

    stub.FakeWindowAdapter = FakeWindowAdapter  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "taketurn.window.adapters.fake", stub)
    # Act
    from taketurn.window.adapters.linux_x11 import LinuxX11Adapter

    result = select_adapter(platform_override="linux", env_override=env_override)
    # Assert
    assert result is LinuxX11Adapter  # type: ignore[comparison-overlap]
