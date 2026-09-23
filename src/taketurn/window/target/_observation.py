"""Observation serializers, validators, and handlers for the window target.

# CHANGELOG:
# - Phase 4 Sprint 3 Task 5: Moved verbatim from window/target.py (move-only split).
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, cast

from taketurn.models import SessionId
from taketurn.window.coordinates import CoordinateService
from taketurn.window.models import (
    Bounds,
    CoordinateSpace,
    DecorationDelta,
    GridSpec,
    MonitorInfo,
    Observation,
)
from taketurn.window.target._keys import _bounds_to_dict

if TYPE_CHECKING:
    from taketurn.window.target._session import WindowSessionTarget


def _observation_to_dict(obs: Observation) -> dict[str, object]:
    """Serialize canonical Observation to a plain mapping."""
    grid_value: dict[str, object] | None = None
    if obs.grid is not None:
        grid_value = {"columns": obs.grid.columns, "rows": obs.grid.rows, "origin": obs.grid.origin}
    region_value: dict[str, object] | None = None
    if obs.region is not None:
        region_value = _bounds_to_dict(obs.region)
    return {
        "observation_id": obs.observation_id,
        "schema_version": obs.schema_version,
        "session_id": str(obs.session_id),
        "image_ref": obs.image_ref,
        "image_bytes": obs.image_bytes,
        "client_bounds": _bounds_to_dict(obs.client_bounds),
        "window_bounds": _bounds_to_dict(obs.window_bounds),
        "decoration": {
            "dx": obs.decoration.dx,
            "dy": obs.decoration.dy,
            "border_x": obs.decoration.border_x,
            "titlebar_y": obs.decoration.titlebar_y,
            "derived_at_ms": obs.decoration.derived_at_ms,
        },
        "dpi_scale": obs.dpi_scale,
        "monitor": {
            "monitor_id": obs.monitor.monitor_id,
            "bounds": _bounds_to_dict(obs.monitor.bounds),
            "dpi_scale": obs.monitor.dpi_scale,
            "is_primary": obs.monitor.is_primary,
        },
        "region": region_value,
        "grid": grid_value,
        "label": obs.label,
        "backend": obs.backend,
        "captured_at_ms": obs.captured_at_ms,
    }


def _require_int_coord(value: object, name: str) -> int:
    """Return value if it is an exact int (bools rejected), else raise ValueError."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("bounds coordinates must be integers, got " + name)
    return value


def _parse_bounds_value(raw: object) -> Bounds:
    """Parse integer-exact Bounds from a mapping."""
    if isinstance(raw, Bounds):
        return raw
    if not isinstance(raw, Mapping):
        raise ValueError("bounds must be a mapping or Bounds instance")
    data = cast(Mapping[str, object], raw)
    space_raw = data.get("space", CoordinateSpace.CLIENT.value)
    space = CoordinateSpace(str(space_raw))
    return Bounds(
        x=_require_int_coord(data["x"], "x"),
        y=_require_int_coord(data["y"], "y"),
        width=_require_int_coord(data["width"], "width"),
        height=_require_int_coord(data["height"], "height"),
        space=space,
    )


def _dict_to_observation(data: Mapping[str, object]) -> Observation:
    """Deserialize canonical Observation from a mapping."""
    obs_id = data.get("observation_id")
    if not isinstance(obs_id, str) or not obs_id:
        raise ValueError("Invalid or missing observation_id in observation dict")
    client_bounds = _parse_bounds_value(data["client_bounds"])
    window_bounds = _parse_bounds_value(data["window_bounds"])
    deco_raw = data.get("decoration")
    if not isinstance(deco_raw, Mapping):
        raise ValueError("Invalid or missing decoration in observation dict")
    deco = cast(Mapping[str, object], deco_raw)
    decoration = DecorationDelta(
        dx=int(cast(int, deco["dx"])),
        dy=int(cast(int, deco["dy"])),
        border_x=int(cast(int, deco["border_x"])),
        titlebar_y=int(cast(int, deco["titlebar_y"])),
        derived_at_ms=int(cast(int, deco["derived_at_ms"])),
    )
    mon_raw = data.get("monitor")
    if not isinstance(mon_raw, Mapping):
        raise ValueError("Invalid or missing monitor in observation dict")
    mon = cast(Mapping[str, object], mon_raw)
    monitor = MonitorInfo(
        monitor_id=str(mon["monitor_id"]),
        bounds=_parse_bounds_value(mon["bounds"]),
        dpi_scale=float(cast(float, mon["dpi_scale"])),
        is_primary=bool(mon["is_primary"]),
    )
    region: Bounds | None = None
    if data.get("region") is not None:
        region = _parse_bounds_value(data["region"])
    grid: GridSpec | None = None
    grid_raw = data.get("grid")
    if grid_raw is not None:
        if not isinstance(grid_raw, Mapping):
            raise ValueError("Invalid grid in observation dict")
        grid_map = cast(Mapping[str, object], grid_raw)
        grid = GridSpec(
            columns=int(cast(int, grid_map["columns"])), rows=int(cast(int, grid_map["rows"]))
        )
    image_bytes: bytes | None = None
    raw_bytes = data.get("image_bytes")
    if raw_bytes is not None:
        if isinstance(raw_bytes, bytes):
            image_bytes = raw_bytes
        elif isinstance(raw_bytes, bytearray):
            image_bytes = bytes(raw_bytes)
        elif isinstance(raw_bytes, list):
            image_bytes = bytes(cast(list[int], raw_bytes))
        else:
            raise ValueError("Invalid image_bytes in observation dict")
    image_ref = data.get("image_ref")
    image_ref_str: str | None = None
    if image_ref is not None:
        image_ref_str = image_ref.as_posix() if isinstance(image_ref, Path) else str(image_ref)
    return Observation(
        session_id=SessionId(str(data["session_id"])),
        client_bounds=client_bounds,
        window_bounds=window_bounds,
        decoration=decoration,
        dpi_scale=float(cast(float, data["dpi_scale"])),
        monitor=monitor,
        backend=str(data["backend"]),
        captured_at_ms=int(cast(int, data["captured_at_ms"])),
        image_ref=image_ref_str,
        image_bytes=image_bytes,
        region=region,
        grid=grid,
        label=cast(str | None, data.get("label")),
        observation_id=obs_id,
    )


def _validate_observe(payload: Mapping[str, object]) -> None:
    """Validate observe payload arguments."""
    if "inline_bytes" in payload and not isinstance(payload["inline_bytes"], bool):
        raise ValueError("inline_bytes must be a bool")
    if "detect_stale" in payload and not isinstance(payload["detect_stale"], bool):
        raise ValueError("detect_stale must be a bool")
    if (
        "label" in payload
        and payload["label"] is not None
        and not isinstance(payload["label"], str)
    ):
        raise ValueError("label must be a string or None")
    if (
        "image_ref" in payload
        and payload["image_ref"] is not None
        and not isinstance(payload["image_ref"], (str, Path))
    ):
        raise ValueError("image_ref must be a string, Path, or None")


def _validate_crop_observation(payload: Mapping[str, object]) -> None:
    """Validate crop_observation payload arguments."""
    if "observation" not in payload or not isinstance(
        payload["observation"], (Mapping, Observation)
    ):
        raise ValueError(
            "crop_observation requires an 'observation' mapping or Observation instance"
        )
    if "region" not in payload or not isinstance(payload["region"], (Mapping, Bounds)):
        raise ValueError("crop_observation requires a 'region' mapping or Bounds instance")


def _validate_grid_cell_bounds(payload: Mapping[str, object]) -> None:
    """Validate grid_cell_bounds payload arguments."""
    if "cell" not in payload or not isinstance(payload["cell"], str) or not payload["cell"]:
        raise ValueError("grid_cell_bounds requires a non-empty string 'cell'")
    if payload.get("grid") is None:
        raise ValueError("grid_cell_bounds requires a grid specification")


async def _handle_observe(
    target: WindowSessionTarget, payload: Mapping[str, object]
) -> Mapping[str, object]:
    inline_bytes = payload.get("inline_bytes", False)
    detect_stale = payload.get("detect_stale", False)
    region_raw = payload.get("region")
    region: Bounds | None = None
    if region_raw is not None:
        region = _parse_bounds_value(payload["region"])
    grid_raw = payload.get("grid")
    grid: GridSpec | None = None
    if grid_raw is not None:
        if isinstance(grid_raw, GridSpec):
            grid = grid_raw
        elif isinstance(grid_raw, Mapping):
            grid_map = cast(Mapping[str, object], grid_raw)
            grid = GridSpec(
                columns=int(cast(int, grid_map["columns"])),
                rows=int(cast(int, grid_map["rows"])),
            )
        else:
            raise ValueError("grid must be a mapping or GridSpec")
    observer = target.get_observer()
    observation = await observer.capture(
        session_id=target._session_id,
        inline_bytes=bool(inline_bytes),
        detect_stale=bool(detect_stale),
        region=region,
        grid=grid,
        label=cast(str | None, payload.get("label")),
        image_ref=cast(str | Path | None, payload.get("image_ref")),
    )
    return _observation_to_dict(observation)


def _handle_crop_observation(
    target: WindowSessionTarget, payload: Mapping[str, object]
) -> Mapping[str, object]:
    observation_raw = payload.get("observation")
    observation: Observation
    if isinstance(observation_raw, Observation):
        observation = observation_raw
    elif isinstance(observation_raw, Mapping):
        observation = _dict_to_observation(cast(Mapping[str, object], observation_raw))
    else:
        raise ValueError(
            "crop_observation requires an 'observation' mapping or Observation instance"
        )
    region_raw = payload.get("region")
    region: Bounds
    if isinstance(region_raw, Bounds):
        region = region_raw
    elif isinstance(region_raw, Mapping):
        region = _parse_bounds_value(region_raw)
    else:
        raise ValueError("crop_observation requires a 'region' mapping or Bounds instance")
    observer = target.get_observer()
    cropped = observer.crop(session_id=target._session_id, observation=observation, region=region)
    result = _observation_to_dict(cropped)
    result["observation_id"] = observation.observation_id
    return result


def _handle_grid_cell_bounds(
    target: WindowSessionTarget, payload: Mapping[str, object]
) -> Mapping[str, object]:
    cell_str = str(payload.get("cell"))
    grid_raw = payload.get("grid")
    grid_spec: GridSpec
    if isinstance(grid_raw, GridSpec):
        grid_spec = grid_raw
    elif isinstance(grid_raw, Mapping):
        grid_spec = GridSpec(
            columns=_require_int_coord(grid_raw.get("columns"), "grid.columns"),
            rows=_require_int_coord(grid_raw.get("rows"), "grid.rows"),
        )
    else:
        raise ValueError("grid must be a mapping or GridSpec")
    binding = target._registry.resolve(session_id=target._session_id, handle=target._handle)
    cell_bounds = CoordinateService.grid_cell_bounds(
        client_bounds=binding.client_bounds, grid_spec=grid_spec, cell_str=cell_str
    )
    return _bounds_to_dict(cell_bounds)
