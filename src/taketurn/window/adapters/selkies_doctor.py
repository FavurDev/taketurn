"""Looks at a Selkies desktop for ``taketurn doctor`` and says what was found.

Each probe does the real thing once, without touching any window: it asks the control socket for
the windows, connects to the desktop's Xwayland, opens a virtual keyboard and pointer, and reads one
picture of the framebuffer. The picture is measured and thrown away. No title and no pixel gets into
the report.
"""

from __future__ import annotations

import os
import struct
from collections.abc import Callable
from typing import Any

from taketurn.errors import TakeTurnError
from taketurn.window.adapters.selkies_cu import CuClient
from taketurn.window.adapters.selkies_desktop import DesktopLinks, find_desktop, real_links
from taketurn.window.adapters.selkies_ipc import BROKEN_ANSWER

type Probe = dict[str, Any]


def _probe(critical: bool, look: Callable[[], Probe]) -> Probe:
    """Run one look at the desktop. A failure becomes a finding, never an exception."""
    try:
        found = look()
    except (*BROKEN_ANSWER, TakeTurnError, ValueError) as exc:
        return {"ok": False, "critical": critical, "detail": f"{type(exc).__name__}: {exc}"}
    return {"ok": True, "critical": critical, **found}


def png_size(png: bytes) -> tuple[int, int]:
    """Return width and height of a PNG file from its first bytes."""
    if png[:8] != b"\x89PNG\r\n\x1a\n" or png[12:16] != b"IHDR":
        raise ValueError("the desktop sent something that is not a PNG file")
    width, height = struct.unpack(">II", png[16:24])
    return width, height


def inspect_desktop(
    env: dict[str, str] | None = None,
    computer_use: CuClient | None = None,
    links: DesktopLinks | None = None,
) -> dict[str, Probe]:
    """Return the probes of the Selkies backend.

    Args:
        env: Environment to look in; this process's own when omitted.
        computer_use: Client of the Computer Use API.
        links: Connections to the desktop, for tests.
    """
    if links is None:
        try:
            paths = find_desktop(dict(os.environ) if env is None else env)
        except OSError as exc:
            return {"desktop": {"ok": False, "critical": True, "detail": str(exc)}}
        links = real_links(paths)
        where = f"control={paths.control}, wayland={paths.wayland}, display={paths.display}"
    else:
        where = "given links"
    found: dict[str, Probe] = {"desktop": {"ok": True, "critical": True, "detail": where}}
    desktop = links

    def control() -> Probe:
        windows = desktop.control.windows()
        return {"detail": f"{len(windows)} windows listed", "windows": len(windows)}

    size: list[tuple[int, int]] = []

    def xwayland() -> Probe:
        server = desktop.connect()
        try:
            size.append((server.width, server.height))
            server.client_list()
            desktop.witness().close()
        finally:
            server.close()
        return {"detail": "it names the owner of a window and shows who receives an event"}

    def devices() -> Probe:
        desktop.devices(*(size[0] if size else (1, 1))).close()
        if desktop.has_labwc:
            return {"detail": "the desktop takes a virtual keyboard and pointer"}
        return {"detail": "the desktop takes a virtual keyboard, and the pointer over its API"}

    def framebuffer() -> Probe:
        if not size:
            raise ValueError("the size of the desktop is not known")
        width, height, pixels = desktop.screen.read(0, 0, *size[0])
        if (width, height) != size[0]:
            raise ValueError(f"the picture is {width}x{height}, the desktop {size[0]}")
        return {
            "detail": f"{width}x{height} read from the desktop's compositor",
            "width": width,
            "height": height,
            "bytes": len(pixels),
        }

    def computer() -> Probe:
        client = computer_use if computer_use is not None else CuClient()
        width, height = png_size(client.screenshot())
        return {
            "detail": f"{client.base_url} sent a picture of {width}x{height}; used to record",
            "width": width,
            "height": height,
        }

    found["window_control"] = _probe(True, control)
    found["xwayland"] = _probe(True, xwayland)
    found["virtual_input"] = _probe(True, devices)
    found["framebuffer"] = _probe(True, framebuffer)
    found["cu_api"] = _probe(False, computer)
    return found
