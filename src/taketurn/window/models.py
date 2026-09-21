"""Window domain value types (Phase 3 Sprint 1 Tasks 1 and 3).

Twelve frozen value types plus enums/aux types for the window runtime.

Members:
    Size, Bounds, Coordinate, GridSpec, WindowSelector, WindowInfo,
    DecorationDelta, MonitorInfo, WindowBinding, HoldRecord,
    CapturedImage, Observation: Frozen dataclass value types.
    CoordinateSpace, HoldKind: Enum vocabularies.
"""

# CHANGELOG:
# - Phase 3 Sprint 1 Task 3: Created window models for the adapter seam (extended to full Task 1 surface).

from __future__ import annotations

import enum
import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from taketurn.errors import SchemaVersionError
from taketurn.models import SessionId


class CoordinateSpace(enum.Enum):
    """Coordinate space tag for bounds."""

    SCREEN = "screen"
    WINDOW = "window"
    CLIENT = "client"
    PERCENT = "percent"
    GRID = "grid"


class HoldKind(enum.Enum):
    """Kind of held input resource.

    Args:
        KEY: Keyboard key hold.
        POINTER_BUTTON: Pointer (mouse) button hold.
    """

    KEY = "key"
    POINTER_BUTTON = "pointer_button"


@dataclass(frozen=True)
class Size:
    """Pixel dimensions.

    Args:
        width: Width in pixels, must be positive.
        height: Height in pixels, must be positive.
    """

    width: int
    height: int

    def __post_init__(self) -> None:
        if self.width <= 0:
            raise ValueError(f"width must be positive, got {self.width}")
        if self.height <= 0:
            raise ValueError(f"height must be positive, got {self.height}")


@dataclass(frozen=True)
class Bounds:
    """Rectangular bounds with a mandatory coordinate-space tag.

    Args:
        x: Left edge.
        y: Top edge.
        width: Width, must be positive.
        height: Height, must be positive.
        space: Coordinate space tag.
    """

    x: int
    y: int
    width: int
    height: int
    space: CoordinateSpace

    def __post_init__(self) -> None:
        if self.width <= 0:
            raise ValueError(f"width must be positive, got {self.width}")
        if self.height <= 0:
            raise ValueError(f"height must be positive, got {self.height}")
        if not isinstance(self.space, CoordinateSpace):
            raise ValueError(f"space must be a CoordinateSpace, got {self.space!r}")
        if self.space not in (
            CoordinateSpace.SCREEN,
            CoordinateSpace.WINDOW,
            CoordinateSpace.CLIENT,
        ):
            raise ValueError(f"Bounds space must be SCREEN/WINDOW/CLIENT, got {self.space}")


@dataclass(frozen=True)
class Coordinate:
    """Point in a coordinate space with per-space validation."""

    space: CoordinateSpace
    x: float = 0.0
    y: float = 0.0
    grid_cell: str | None = None

    def __post_init__(self) -> None:
        if self.space is CoordinateSpace.PERCENT:
            if not (0.0 <= self.x <= 1.0 and 0.0 <= self.y <= 1.0):
                raise ValueError(
                    f"PERCENT coordinates must be within [0.0, 1.0], got ({self.x}, {self.y})"
                )
        if self.space is CoordinateSpace.GRID:
            if self.grid_cell is None:
                raise ValueError("grid_cell is required when space is GRID")
        elif self.grid_cell is not None:
            raise ValueError("grid_cell must be None when space is not GRID")


@dataclass(frozen=True)
class GridSpec:
    """Grid dimensions for GRID-space coordinates."""

    columns: int
    rows: int
    origin: Literal["client"] = "client"

    def __post_init__(self) -> None:
        if self.origin != "client":
            raise ValueError(f"origin must be 'client', got {self.origin!r}")
        if self.columns <= 0:
            raise ValueError(f"columns must be positive, got {self.columns}")
        if self.rows <= 0:
            raise ValueError(f"rows must be positive, got {self.rows}")


@dataclass(frozen=True)
class WindowSelector:
    """Selector criteria for locating a window; at least one required."""

    process_id: int | None = None
    handle: str | None = None
    title_contains: str | None = None
    process_name: str | None = None

    def __post_init__(self) -> None:
        if (
            self.process_id is None
            and self.handle is None
            and self.title_contains is None
            and self.process_name is None
        ):
            raise ValueError("WindowSelector requires at least one non-None criterion")


@dataclass(frozen=True)
class WindowInfo:
    """Identity snapshot for an enumerated window."""

    handle: str
    process_id: int
    process_name: str | None
    title: str | None
    client_size: Size
    is_visible: bool
    is_minimized: bool

    def __post_init__(self) -> None:
        if not self.handle:
            raise ValueError("handle must be non-empty")
        if self.process_id <= 0:
            raise ValueError(f"process_id must be positive, got {self.process_id}")


@dataclass(frozen=True)
class DecorationDelta:
    """Window-decoration offsets derived at bind time."""

    dx: int
    dy: int
    border_x: int
    titlebar_y: int
    derived_at_ms: int


@dataclass(frozen=True)
class MonitorInfo:
    """Monitor description for a window."""

    monitor_id: str
    bounds: Bounds
    dpi_scale: float = 1.0
    is_primary: bool = False

    def __post_init__(self) -> None:
        if not self.monitor_id:
            raise ValueError("monitor_id must be non-empty")
        if self.dpi_scale <= 0:
            raise ValueError(f"dpi_scale must be positive, got {self.dpi_scale}")


@dataclass(frozen=True)
class WindowBinding:
    """Bound window record with mandatory space tags."""

    session_id: SessionId
    handle: str
    process_id: int
    process_name: str | None
    title_at_bind: str
    client_bounds: Bounds
    window_bounds: Bounds
    decoration: DecorationDelta
    dpi_scale: float
    monitor: MonitorInfo
    bound_at: datetime

    def __post_init__(self) -> None:
        if not self.handle:
            raise ValueError("handle must be non-empty")
        if self.process_id <= 0:
            raise ValueError(f"process_id must be positive, got {self.process_id}")
        if self.client_bounds.space is not CoordinateSpace.CLIENT:
            raise ValueError("client_bounds must have space=CoordinateSpace.CLIENT")
        if self.window_bounds.space is not CoordinateSpace.SCREEN:
            raise ValueError("window_bounds must have space=CoordinateSpace.SCREEN")
        if self.dpi_scale <= 0:
            raise ValueError(f"dpi_scale must be positive, got {self.dpi_scale}")


@dataclass(frozen=True)
class HoldRecord:
    """Held input resource record.

    Attributes:
        kind: Kind of hold (key or pointer button).
        code: Input code held.
        handle: Window handle the hold belongs to.
        ledger_handle: Session ledger handle for the INPUT_HOLD resource.
        acquired_at_ms: Acquisition timestamp in milliseconds.
        point: Optional pointer hold coordinate; None for key holds.
    """

    kind: HoldKind
    code: str
    handle: str
    ledger_handle: str
    acquired_at_ms: int
    point: Coordinate | None = None

    def __post_init__(self) -> None:
        if not self.code:
            raise ValueError("code must be non-empty")
        if not self.handle:
            raise ValueError("handle must be non-empty")
        if not self.ledger_handle:
            raise ValueError("ledger_handle must be non-empty")


@dataclass(frozen=True)
class CapturedImage:
    """Captured client-area pixel buffer."""

    width: int
    height: int
    stride: int
    pixel_format: Literal["BGRA32", "RGBA32"]
    pixels: bytes
    backend: str
    captured_at_ms: int
    cost_ms: float

    def __post_init__(self) -> None:
        if self.pixel_format not in ("BGRA32", "RGBA32"):
            raise ValueError(f"pixel_format must be BGRA32/RGBA32, got {self.pixel_format!r}")
        if self.width <= 0:
            raise ValueError(f"width must be positive, got {self.width}")
        if self.height <= 0:
            raise ValueError(f"height must be positive, got {self.height}")
        if self.stride <= 0:
            raise ValueError(f"stride must be positive, got {self.stride}")
        if len(self.pixels) != self.stride * self.height:
            raise ValueError(
                f"pixels length does not match stride * height: {len(self.pixels)} != "
                f"{self.stride} * {self.height}"
            )


_OBSERVATION_ID_RE = re.compile(r"^obs_[0-9a-fA-F]{32}$")


@dataclass(frozen=True)
class Observation:
    """Observation payload with image reference and serialization."""

    session_id: SessionId
    client_bounds: Bounds
    window_bounds: Bounds
    decoration: DecorationDelta
    dpi_scale: float
    monitor: MonitorInfo
    backend: str
    captured_at_ms: int
    image_ref: str | None = None
    image_bytes: bytes | None = None
    region: Bounds | None = None
    grid: GridSpec | None = None
    label: str | None = None
    observation_id: str = field(default_factory=lambda: f"obs_{secrets.token_hex(16)}")
    schema_version: int = 1

    def __post_init__(self) -> None:
        if self.image_ref is None and self.image_bytes is None:
            raise ValueError("at least one of image_ref or image_bytes is required")
        if not _OBSERVATION_ID_RE.match(self.observation_id):
            raise ValueError(f"observation_id must match obs_<hex>, got {self.observation_id!r}")

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a versioned payload."""
        return {
            "schema_version": self.schema_version,
            "observation_id": self.observation_id,
            "session_id": str(self.session_id),
            "client_bounds": {
                "x": self.client_bounds.x,
                "y": self.client_bounds.y,
                "width": self.client_bounds.width,
                "height": self.client_bounds.height,
                "space": self.client_bounds.space.value,
            },
            "window_bounds": {
                "x": self.window_bounds.x,
                "y": self.window_bounds.y,
                "width": self.window_bounds.width,
                "height": self.window_bounds.height,
                "space": self.window_bounds.space.value,
            },
            "decoration": {
                "dx": self.decoration.dx,
                "dy": self.decoration.dy,
                "border_x": self.decoration.border_x,
                "titlebar_y": self.decoration.titlebar_y,
                "derived_at_ms": self.decoration.derived_at_ms,
            },
            "dpi_scale": self.dpi_scale,
            "monitor": {
                "monitor_id": self.monitor.monitor_id,
                "bounds": {
                    "x": self.monitor.bounds.x,
                    "y": self.monitor.bounds.y,
                    "width": self.monitor.bounds.width,
                    "height": self.monitor.bounds.height,
                    "space": self.monitor.bounds.space.value,
                },
                "dpi_scale": self.monitor.dpi_scale,
                "is_primary": self.monitor.is_primary,
            },
            "backend": self.backend,
            "captured_at_ms": self.captured_at_ms,
            "image_ref": self.image_ref,
            "image_bytes": list(self.image_bytes) if self.image_bytes is not None else None,
            "region": (
                {
                    "x": self.region.x,
                    "y": self.region.y,
                    "width": self.region.width,
                    "height": self.region.height,
                    "space": self.region.space.value,
                }
                if self.region is not None
                else None
            ),
            "grid": (
                {
                    "columns": self.grid.columns,
                    "rows": self.grid.rows,
                    "origin": self.grid.origin,
                }
                if self.grid is not None
                else None
            ),
            "label": self.label,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> Observation:
        """Deserialize a versioned payload."""
        schema_version = payload.get("schema_version")
        if schema_version != 1:
            raise SchemaVersionError(
                int(schema_version) if isinstance(schema_version, int) else -1, 1
            )

        def _bounds(raw: dict[str, Any]) -> Bounds:
            return Bounds(
                x=int(raw["x"]),
                y=int(raw["y"]),
                width=int(raw["width"]),
                height=int(raw["height"]),
                space=CoordinateSpace(str(raw["space"])),
            )

        raw_monitor = payload["monitor"]
        if not isinstance(raw_monitor, dict):
            raise ValueError(f"monitor must be a dict, got {type(raw_monitor).__name__}")
        monitor = MonitorInfo(
            monitor_id=str(raw_monitor["monitor_id"]),
            bounds=_bounds(raw_monitor["bounds"]),
            dpi_scale=float(raw_monitor["dpi_scale"]),
            is_primary=bool(raw_monitor["is_primary"]),
        )
        raw_deco = payload["decoration"]
        if not isinstance(raw_deco, dict):
            raise ValueError(f"decoration must be a dict, got {type(raw_deco).__name__}")
        decoration = DecorationDelta(
            dx=int(raw_deco["dx"]),
            dy=int(raw_deco["dy"]),
            border_x=int(raw_deco["border_x"]),
            titlebar_y=int(raw_deco["titlebar_y"]),
            derived_at_ms=int(raw_deco["derived_at_ms"]),
        )
        image_bytes = payload.get("image_bytes")
        raw_region = payload.get("region")
        if raw_region is not None and not isinstance(raw_region, dict):
            raise ValueError(f"region must be a dict or None, got {type(raw_region).__name__}")
        region = _bounds(raw_region) if isinstance(raw_region, dict) else None
        raw_grid = payload.get("grid")
        if raw_grid is not None and not isinstance(raw_grid, dict):
            raise ValueError(f"grid must be a dict or None, got {type(raw_grid).__name__}")
        grid = (
            GridSpec(
                columns=int(raw_grid["columns"]),
                rows=int(raw_grid["rows"]),
                origin=raw_grid.get("origin", "client"),
            )
            if isinstance(raw_grid, dict)
            else None
        )
        return cls(
            session_id=SessionId(str(payload["session_id"])),
            client_bounds=_bounds(payload["client_bounds"]),
            window_bounds=_bounds(payload["window_bounds"]),
            decoration=decoration,
            dpi_scale=float(payload["dpi_scale"]),
            monitor=monitor,
            backend=str(payload["backend"]),
            captured_at_ms=int(payload["captured_at_ms"]),
            image_ref=payload.get("image_ref"),
            image_bytes=bytes(image_bytes) if image_bytes is not None else None,
            region=region,
            grid=grid,
            label=payload.get("label"),
            observation_id=str(payload["observation_id"]),
            schema_version=1,
        )
