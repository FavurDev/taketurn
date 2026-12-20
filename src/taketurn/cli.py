"""TakeTurn command-line interface for run animation export."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from taketurn import TakeTurn
from taketurn._logging import configure_logging, get_logger
from taketurn.errors import AnimationExportError
from taketurn.media import AnimationExport


def _build_parser() -> argparse.ArgumentParser:
    """Build the top-level argparse parser for the ``taketurn`` CLI.

    Returns:
        Configured ArgumentParser with ``runs export`` subcommand.
    """
    parser = argparse.ArgumentParser(
        prog="taketurn",
        description="TakeTurn command line interface",
    )
    sub = parser.add_subparsers(dest="command")
    runs = sub.add_parser("runs", help="run package commands")
    runs_sub = runs.add_subparsers(dest="runs_command")
    export = runs_sub.add_parser(
        "export",
        help="export an animated WebP from recorded runs",
    )
    export.add_argument("run_ids", nargs="+", metavar="run_id")
    export.add_argument("--preset", choices=("github", "social"), default="social")
    export.add_argument("--labels", default=None, metavar="GLOB")
    export.add_argument("--captions", default=None, metavar="FILE")
    export.add_argument("--stop-reason", dest="stop_reason", default=None, metavar="TEXT")
    export.add_argument("--out", dest="out", default=None, metavar="DIR")
    export.add_argument("--storage-root", dest="storage_root", default=None, metavar="PATH")
    export.add_argument("--verbose", action="store_true", default=False)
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


def _run_export(args: argparse.Namespace) -> int:
    """Execute ``taketurn runs export`` via TakeTurn.runs.export_animation.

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
        output_dir = Path(args.out) if args.out else None
        captions = Path(args.captions) if args.captions else None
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
    parser.print_help(sys.stderr)
    return 2
