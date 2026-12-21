"""ContactSheetTool CLI for the Phase 7 clip-catalogue pipeline.

Decodes committed animated WebP cuts with Pillow directly (never importing
``taketurn.media``), renders per-clip contact sheets showing the first, middle
(``n_frames // 2``), and last frames alongside probed summary metrics, and
stacks them into a composite ``contact-sheet.png``.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import tempfile
import traceback
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final

from harness.catalogue import CLIP_SPECS, ClipSpec, get_spec
from harness.cuts import GITHUB_COMPAT_BYTES, WebpProbeResult, probe_webp
from harness.errors import CatalogueError
from harness.rawcopy import try_read_json

EXIT_OK: Final[int] = 0
EXIT_ERROR: Final[int] = 2
EXIT_USAGE: Final[int] = 64

DEFAULT_CLIPS_REL: Final[str] = "clips"
DEFAULT_OUT_REL: Final[str] = "docs/img/phase-7"
CUTS_REL: Final[str] = "cuts"
CUT_WEBP_TEMPLATE: Final[str] = "clip-{clip_id}.webp"
CUT_SIDECAR_TEMPLATE: Final[str] = "clip-{clip_id}.export.json"
SHEET_TEMPLATE: Final[str] = "contact-sheet-{clip_id}.png"
COMPOSITE_NAME: Final[str] = "contact-sheet.png"

PANEL_WIDTH: Final[int] = 350
PADDING: Final[int] = 12
TEXT_PANEL_WIDTH: Final[int] = 520
HEADER_HEIGHT: Final[int] = 40
ROW_GAP: Final[int] = 16
LINE_HEIGHT: Final[int] = 18

BG_COLOR: Final[tuple[int, int, int]] = (245, 245, 245)
PLACEHOLDER_BG: Final[tuple[int, int, int]] = (232, 232, 236)
TEXT_COLOR: Final[tuple[int, int, int]] = (24, 24, 28)
MUTED_TEXT_COLOR: Final[tuple[int, int, int]] = (80, 80, 90)
COMPOSITE_BG: Final[tuple[int, int, int]] = (255, 255, 255)

CLIP_ID_RE: Final[re.Pattern[str]] = re.compile(r"^\d{2}$")
NOT_SOURCED_FINDINGS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "10": "F-P7-01",
        "11": "F-P7-02",
        "12": "F-P7-02",
    }
)


def _resolve_demo_root() -> Path:
    """Return the ``taketurn-demo`` root directory."""
    return Path(__file__).resolve().parents[1]


def _emit(
    clip: str,
    status: str,
    *,
    reason: str | None = None,
    out: str | None = None,
    rows: int | None = None,
) -> None:
    """Write a single machine-parsable status line to stdout."""
    segments = [f"CONTACT_SHEET={clip}", f"STATUS={status}"]
    if reason is not None:
        segments.append(f"REASON={reason}")
    if out is not None:
        segments.append(f"OUT={out}")
    if rows is not None:
        segments.append(f"ROWS={rows}")
    sys.stdout.write(" ".join(segments) + "\n")
    sys.stdout.flush()


def _hint(message: str) -> None:
    """Write a single-line human diagnostic to stderr."""
    sys.stderr.write(message + "\n")
    sys.stderr.flush()


def _relative_posix(target: Path, root: Path) -> str:
    """Return a posix path relative to ``root`` when possible, else the filename."""
    try:
        return target.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return target.name


def _is_inside(candidate: Path, parent: Path) -> bool:
    """Return True when ``candidate`` resolves to ``parent`` or a descendant of it."""
    resolved_candidate = candidate.resolve()
    resolved_parent = parent.resolve()
    return resolved_candidate == resolved_parent or resolved_parent in resolved_candidate.parents


def _save_png_atomic(image: Any, target: Path) -> None:
    """Save ``image`` as PNG atomically via a temporary file in ``target.parent``."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".contact-sheet-", suffix=".png", dir=str(target.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        image.save(tmp_path, format="PNG")
        os.replace(tmp_path, target)
    except BaseException:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def select_frame_indices(frame_count: int) -> tuple[int, int, int]:
    """Select the ordered (first, middle, last) frame indices without deduplication.

    Args:
        frame_count: Total number of decoded frames in the cut. Must be >= 1.

    Returns:
        Tuple ``(0, frame_count // 2, frame_count - 1)``.

    Raises:
        ValueError: If ``frame_count`` is not an int or is less than 1.
    """
    if isinstance(frame_count, bool) or not isinstance(frame_count, int) or frame_count < 1:
        raise ValueError("frame_count must be >= 1")
    return (0, frame_count // 2, frame_count - 1)


def format_summary_lines(
    clip_id: str,
    title: str,
    probe: WebpProbeResult,
    sidecar: Mapping[str, object] | None,
    run_ids: Sequence[str],
) -> tuple[str, ...]:
    """Format the ordered text-panel summary lines from probed values and optional sidecar.

    Args:
        clip_id: Two-digit clip identifier (e.g. ``"01"``).
        title: Human-readable clip title.
        probe: Authoritative ``WebpProbeResult`` from ``harness.cuts.probe_webp``.
        sidecar: Optional parsed ``.export.json`` mapping.
        run_ids: Sequence of source run IDs associated with the clip.

    Returns:
        Tuple of formatted text lines for rendering in the text panel.
    """
    lines: list[str] = [
        f"Clip {clip_id} \u2014 {title}",
        f"Duration: {probe.duration_ms / 1000.0:.1f} s",
        f"Size: {probe.bytes} bytes ({probe.bytes / 1048576.0:.2f} MiB)",
        f"Frames: {probe.frames}",
        f"Dimensions: {probe.size[0]}x{probe.size[1]}",
    ]
    if isinstance(sidecar, Mapping):
        preset = sidecar.get("preset")
        if isinstance(preset, str) and preset.strip():
            lines.append(f"Preset: {preset.strip()}")
    compat = "yes" if probe.bytes <= GITHUB_COMPAT_BYTES else "no"
    lines.append(f"GitHub-compatible: {compat}")
    if run_ids:
        lines.append("Run ID(s): " + ", ".join(run_ids))
    return tuple(lines)


def _load_pil(image_module: Any | None) -> tuple[Any, Any]:
    """Return ``(Image, ImageDraw)`` modules, importing Pillow lazily when needed."""
    if image_module is None:
        from PIL import Image as pil_image
        from PIL import ImageDraw as pil_draw

        return pil_image, pil_draw
    from PIL import ImageDraw as pil_draw

    return image_module, pil_draw


def render_clip_sheet(
    clip_id: str,
    title: str,
    webp_path: Path,
    probe: WebpProbeResult,
    sidecar: Mapping[str, object] | None,
    run_ids: Sequence[str],
    image_module: Any | None = None,
) -> Any:
    """Compose a per-clip contact sheet PNG with three frame panels and a text panel.

    Args:
        clip_id: Two-digit clip identifier.
        title: Human-readable clip title.
        webp_path: Path to the committed animated WebP cut.
        probe: Authoritative ``WebpProbeResult`` for ``webp_path``.
        sidecar: Optional parsed ``.export.json`` mapping.
        run_ids: Sequence of source run IDs associated with the clip.
        image_module: Optional Pillow ``Image`` module override for testing.

    Returns:
        Composed ``PIL.Image.Image`` in RGB mode.

    Raises:
        CatalogueError: With ``reason="probe_failed"`` if decoding or seeking fails.
    """
    if probe.frames < 1:
        raise CatalogueError(
            f"cannot decode cut {webp_path.name}: frame count {probe.frames} < 1",
            reason="probe_failed",
            clip_id=clip_id,
        )

    img_mod, draw_mod = _load_pil(image_module)
    indices = select_frame_indices(probe.frames)
    decoded: dict[int, Any] = {}
    try:
        with img_mod.open(webp_path) as source:
            for idx in dict.fromkeys(indices):
                source.seek(idx)
                decoded[idx] = source.convert("RGB").copy()
    except Exception as exc:
        for frame in decoded.values():
            frame.close()
        raise CatalogueError(
            f"cannot decode cut {webp_path.name}: {exc}",
            reason="probe_failed",
            clip_id=clip_id,
        ) from exc

    scaled: dict[int, Any] = {}
    try:
        for idx, frame in decoded.items():
            w, h = frame.size
            target_h = max(1, round(h * PANEL_WIDTH / max(1, w)))
            scaled[idx] = frame.resize((PANEL_WIDTH, target_h))
    finally:
        for frame in decoded.values():
            frame.close()

    panel_height = max(frame.height for frame in scaled.values())
    total_width = PADDING + 3 * (PANEL_WIDTH + PADDING) + TEXT_PANEL_WIDTH + PADDING
    total_height = HEADER_HEIGHT + panel_height + 2 * PADDING

    canvas = img_mod.new("RGB", (total_width, total_height), BG_COLOR)
    draw = draw_mod.Draw(canvas)
    draw.text((PADDING, PADDING // 2), f"Clip {clip_id} \u2014 {title}", fill=TEXT_COLOR)

    panel_labels = ("first", "middle", "last")
    x = PADDING
    for label, idx in zip(panel_labels, indices, strict=True):
        draw.text((x, HEADER_HEIGHT - 16), f"{label} (frame {idx})", fill=MUTED_TEXT_COLOR)
        canvas.paste(scaled[idx], (x, HEADER_HEIGHT + PADDING))
        x += PANEL_WIDTH + PADDING

    for frame in scaled.values():
        frame.close()

    text_x = PADDING + 3 * (PANEL_WIDTH + PADDING)
    summary_lines = format_summary_lines(clip_id, title, probe, sidecar, run_ids)
    for line_idx, line in enumerate(summary_lines):
        draw.text(
            (text_x, HEADER_HEIGHT + PADDING + line_idx * LINE_HEIGHT),
            line,
            fill=TEXT_COLOR,
        )

    return canvas


def render_placeholder_sheet(
    clip_id: str,
    title: str,
    finding_id: str,
    image_module: Any | None = None,
) -> Any:
    """Render a placeholder contact sheet for a selected clip with no cut.

    Args:
        clip_id: Two-digit clip identifier.
        title: Human-readable clip title.
        finding_id: Findings register identifier (e.g. ``"F-P7-01"``).
        image_module: Optional Pillow ``Image`` module override for testing.

    Returns:
        Placeholder ``PIL.Image.Image`` in RGB mode.
    """
    img_mod, draw_mod = _load_pil(image_module)
    width = PADDING + 3 * (PANEL_WIDTH + PADDING) + TEXT_PANEL_WIDTH + PADDING
    height = HEADER_HEIGHT + PANEL_WIDTH + 2 * PADDING
    canvas = img_mod.new("RGB", (width, height), PLACEHOLDER_BG)
    draw = draw_mod.Draw(canvas)
    draw.text((PADDING, PADDING // 2), f"Clip {clip_id} \u2014 {title}", fill=TEXT_COLOR)
    message = f"not sourced \u2014 {finding_id}"
    draw.text((width // 2 - len(message) * 3, height // 2), message, fill=MUTED_TEXT_COLOR)
    return canvas


def render_composite(rows: Sequence[Any], image_module: Any | None = None) -> Any:
    """Stack per-clip contact sheet images vertically into a single composite image.

    Args:
        rows: Non-empty sequence of per-clip ``PIL.Image.Image`` rows.
        image_module: Optional Pillow ``Image`` module override for testing.

    Returns:
        Composite ``PIL.Image.Image`` in RGB mode.

    Raises:
        ValueError: If ``rows`` is empty.
    """
    if not rows:
        raise ValueError("no rows to composite")
    img_mod, _ = _load_pil(image_module)
    width = max(row.width for row in rows)
    height = sum(row.height for row in rows) + ROW_GAP * (len(rows) - 1)
    canvas = img_mod.new("RGB", (width, height), COMPOSITE_BG)
    y = 0
    for row in rows:
        canvas.paste(row, (0, y))
        y += row.height + ROW_GAP
    return canvas


def _build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser for ``scripts.contact_sheet``."""
    parser = argparse.ArgumentParser(
        prog="contact_sheet",
        description="Render per-clip and composite contact sheets from committed WebP cuts.",
    )
    parser.add_argument(
        "--clips",
        default=DEFAULT_CLIPS_REL,
        help="Path to the clips directory (default: clips).",
    )
    parser.add_argument(
        "--out",
        default=DEFAULT_OUT_REL,
        help="Output directory for rendered PNGs (default: docs/img/phase-7).",
    )
    parser.add_argument(
        "--clip",
        action="append",
        default=None,
        help="Repeatable two-digit clip ID to render (e.g. --clip 01 --clip 02).",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Print full traceback to stderr on unexpected errors.",
    )
    return parser


def _select_specs(clip_args: Sequence[str] | None) -> tuple[list[ClipSpec], bool]:
    """Resolve CLI ``--clip`` arguments to an ordered, de-duplicated list of ``ClipSpec``."""
    if clip_args is None:
        return list(CLIP_SPECS), False

    seen: set[str] = set()
    selected: list[ClipSpec] = []
    for raw_id in clip_args:
        if not CLIP_ID_RE.match(raw_id):
            raise CatalogueError(
                "--clip must be a two-digit id (01..12)",
                reason="unknown_clip",
                clip_id=raw_id,
            )
        spec = get_spec(raw_id)
        if spec.clip_id not in seen:
            seen.add(spec.clip_id)
            selected.append(spec)
    return selected, True


def main(argv: Sequence[str] | None = None, *, demo_root: Path | None = None) -> int:
    """CLI entry point for ContactSheetTool.

    Args:
        argv: Optional argument list (defaults to ``sys.argv[1:]``).
        demo_root: Optional override for the ``taketurn-demo`` root directory.

    Returns:
        Process exit code: 0 on success, 2 on runtime/missing-cut error, 64 on usage error.
    """
    resolved_root = _resolve_demo_root() if demo_root is None else demo_root
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else EXIT_USAGE
        return EXIT_OK if code == 0 else EXIT_USAGE

    clips_arg = Path(args.clips)
    out_arg = Path(args.out)
    clips_dir = clips_arg if clips_arg.is_absolute() else (resolved_root / clips_arg)
    out_dir = out_arg if out_arg.is_absolute() else (resolved_root / out_arg)

    if _is_inside(out_dir, clips_dir):
        _hint("refusing to write under clips/")
        return EXIT_ERROR

    try:
        selected, explicit = _select_specs(args.clip)
    except CatalogueError as exc:
        _hint(str(exc))
        return EXIT_USAGE

    missing = [
        spec.clip_id
        for spec in selected
        if not (clips_dir / CUTS_REL / CUT_WEBP_TEMPLATE.format(clip_id=spec.clip_id)).is_file()
    ]
    if missing and not explicit:
        _emit("--", "error", reason="missing_cut")
        _hint("missing cuts for clips " + ", ".join(missing))
        return EXIT_ERROR

    rows: list[Any] = []
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        for spec in selected:
            webp_path = clips_dir / CUTS_REL / CUT_WEBP_TEMPLATE.format(clip_id=spec.clip_id)
            if webp_path.is_file():
                probe = probe_webp(webp_path)
                sidecar_path = (
                    clips_dir / CUTS_REL / CUT_SIDECAR_TEMPLATE.format(clip_id=spec.clip_id)
                )
                raw_sidecar = try_read_json(sidecar_path)
                sidecar: Mapping[str, object] | None = (
                    raw_sidecar if isinstance(raw_sidecar, Mapping) else None
                )
                raw_run_ids = sidecar.get("run_ids") if sidecar is not None else None
                run_ids: tuple[str, ...] = (
                    tuple(item for item in raw_run_ids if isinstance(item, str))
                    if isinstance(raw_run_ids, list)
                    else ()
                )
                sheet = render_clip_sheet(
                    spec.clip_id,
                    spec.title,
                    webp_path,
                    probe,
                    sidecar,
                    run_ids,
                )
            else:
                finding = NOT_SOURCED_FINDINGS.get(spec.clip_id, "F-P7-01")
                sheet = render_placeholder_sheet(spec.clip_id, spec.title, finding)

            target = out_dir / SHEET_TEMPLATE.format(clip_id=spec.clip_id)
            _save_png_atomic(sheet, target)
            _emit(spec.clip_id, "ok", out=_relative_posix(target, resolved_root))
            rows.append(sheet)

        composite = render_composite(rows)
        try:
            composite_target = out_dir / COMPOSITE_NAME
            _save_png_atomic(composite, composite_target)
            _emit(
                "--",
                "ok",
                out=_relative_posix(composite_target, resolved_root),
                rows=len(rows),
            )
        finally:
            composite.close()
        return EXIT_OK
    except CatalogueError as exc:
        _emit("--", "error", reason=exc.reason)
        _hint(str(exc))
        if args.debug:
            traceback.print_exc(file=sys.stderr)
        return EXIT_ERROR
    except OSError as exc:
        _emit("--", "error", reason="write_failed")
        _hint(f"{type(exc).__name__}: {exc}")
        if args.debug:
            traceback.print_exc(file=sys.stderr)
        return EXIT_ERROR
    finally:
        for row in rows:
            row.close()


if __name__ == "__main__":
    raise SystemExit(main())
