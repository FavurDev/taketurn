"""TakeTurn command-line interface for run animation export."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from taketurn import TakeTurn
from taketurn._logging import configure_logging, get_logger
from taketurn.errors import AnimationExportError
from taketurn.media import AnimationExport, Mp4Export, validate_layout
from taketurn.packaging import taketurn_version


def _build_parser() -> argparse.ArgumentParser:
    """Build the top-level argparse parser for the ``taketurn`` CLI.

    Returns:
        Configured ArgumentParser with ``--version`` and ``runs export`` subcommand.
    """
    parser = argparse.ArgumentParser(
        prog="taketurn",
        description="TakeTurn command line interface",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"taketurn {taketurn_version()}",
    )
    sub = parser.add_subparsers(dest="command")
    runs = sub.add_parser("runs", help="run package commands")
    runs_sub = runs.add_subparsers(dest="runs_command")
    export = runs_sub.add_parser(
        "export",
        help="export an animated WebP or MP4 from recorded runs",
    )
    export.add_argument("run_ids", nargs="+", metavar="run_id")
    export.add_argument("--format", dest="export_format", choices=("webp", "mp4"), default="webp")
    export.add_argument("--preset", choices=("github", "social", "x"), default="social")
    export.add_argument("--layout", default="single", metavar="LAYOUT")
    export.add_argument("--labels", default=None, metavar="GLOB")
    export.add_argument("--captions", default=None, metavar="FILE")
    export.add_argument("--stop-reason", dest="stop_reason", default=None, metavar="TEXT")
    export.add_argument("--out", dest="out", default=None, metavar="PATH")
    export.add_argument("--storage-root", dest="storage_root", default=None, metavar="PATH")
    export.add_argument("--verbose", action="store_true", default=False)
    doctor = sub.add_parser("doctor", help="inspect backend detection and capabilities")
    doctor.add_argument(
        "--json",
        dest="json_output",
        action="store_true",
        help="emit doctor report as a single JSON object, which it also does without this",
    )
    return parser


def _format_export_line(export: AnimationExport) -> str:
    """Format the single-line stdout summary for a completed animation export.

    Args:
        export: Completed AnimationExport metadata.

    Returns:
        Space-delimited key=value summary line.
    """
    return (
        f"EXPORT={export.webp_path} "
        f"POSTER={export.poster_path} "
        f"SIDECAR={export.sidecar_path} "
        f"BYTES={export.bytes} "
        f"FRAMES={export.frames} "
        f"QUALITY={export.quality}"
    )


def _format_error(error: AnimationExportError) -> str:
    """Format a single-line stderr diagnostic for an AnimationExportError.

    Args:
        error: Typed TT-16x animation export exception.

    Returns:
        Single-line string ``TT-16x <ClassName>: <message>``.
    """
    raw = str(error)
    message = raw.splitlines()[0] if raw else ""
    return f"{error.code} {type(error).__name__}: {message}"


def _format_mp4_export_line(export: Mp4Export) -> str:
    """Format the single-line stdout summary for a completed MP4 export."""
    return (
        f"EXPORT={export.mp4_path} "
        f"BYTES={export.bytes} "
        f"FRAMES={export.frames} "
        f"FPS={export.fps} "
        f"BITRATE={export.bitrate_kbps}"
    )


def _run_export(args: argparse.Namespace) -> int:
    """Execute ``taketurn runs export`` via TakeTurn.runs.

    Args:
        args: Parsed argparse namespace for the export subcommand.

    Returns:
        Exit code 0 on success, 1 on AnimationExportError.
    """
    logger = get_logger()
    if args.verbose:
        configure_logging(level="INFO")
    storage_root = Path(args.storage_root) if args.storage_root else (Path.cwd() / ".taketurn")
    turn = TakeTurn(storage_root=storage_root)
    try:
        captions = Path(args.captions) if args.captions else None
        if args.export_format == "mp4":
            output_path = Path(args.out) if args.out else None
            mp4_export = turn.runs.export_mp4(
                args.run_ids,
                preset=args.preset,
                labels=args.labels,
                captions=captions,
                layout=args.layout,
                output_path=output_path,
            )
            sys.stdout.write(_format_mp4_export_line(mp4_export) + "\n")
            return 0
        validate_layout(args.layout, len(args.run_ids))
        output_dir = Path(args.out) if args.out else None
        export = turn.runs.export_animation(
            args.run_ids,
            preset=args.preset,
            labels=args.labels,
            captions=captions,
            stop_reason=args.stop_reason,
            output_dir=output_dir,
        )
    except AnimationExportError as error:
        formatted = _format_error(error)
        logger.error(formatted)
        sys.stderr.write(formatted + "\n")
        return 1
    finally:
        turn.shutdown()
    sys.stdout.write(_format_export_line(export) + "\n")
    return 0


def _run_doctor() -> int:
    """Execute ``taketurn doctor``, with or without ``--json``, and return process exit code.

    Returns:
        Exit code 0 when all critical probes pass, 2 otherwise.
    """
    from taketurn.window import detect

    report = detect.run_doctor()
    sys.stdout.write(json.dumps(report) + "\n")
    return 0 if report.get("ok") else 2


def main(argv: Sequence[str] | None = None) -> int:
    """Run the TakeTurn CLI and return a process exit code.

    Args:
        argv: Optional argument sequence; defaults to ``sys.argv[1:]``.

    Returns:
        Exit code: 0 on success or ``--help``, 1 on TT-16x export error,
        2 on CLI usage error or missing subcommand.
    """
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2
    if args.command is None:
        parser.print_help(sys.stderr)
        return 2
    if args.command == "runs" and args.runs_command == "export":
        return _run_export(args)
    if args.command == "doctor":
        return _run_doctor()
    parser.print_help(sys.stderr)
    return 2
