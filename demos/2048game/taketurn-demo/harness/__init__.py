"""taketurn-demo harness package (Phase 4, ADR-406). Stdlib only."""

from __future__ import annotations

import importlib
import sys

from harness.attach import attach_game
from harness.build import GameEnv, ensure_game_env
from harness.config import HarnessConfig, load_config
from harness.desktop import require_interactive_desktop
from harness.errors import (
    AttachError,
    HarnessBuildError,
    HarnessConfigError,
    HarnessError,
    InstrumentError,
    LaunchError,
    PortLineError,
)
from harness.gitcmd import GitMissingError, GitTimeoutError, run_git
from harness.instrument import (
    InstrumentBinding,
    TticPrep,
    bind_instrument,
    mcp_connect,
    ttic_prepare,
)
from harness.launch import GameProcess, LaunchMode, launch_game
from harness.portline import parse_port_line
from harness.regen import TRANSFORM_VERSION, RegenTransformError, repoint
from harness.replaycheck import PayloadComparison, compare_payloads
from harness.runrecord import (
    RUN_RECORD_SCHEMA,
    RunRecord,
    StageResult,
    print_run_lines,
    write_run_record,
)
from harness.script import (
    LABEL_ACHIEVEMENT,
    LABEL_FINAL,
    LABEL_GAME_OVER,
    LABEL_SETUP,
    LABEL_START,
    AssertionFailure,
    ScriptContext,
    build_parser,
    label_move,
    label_undo,
    parse_args,
    run_script,
)
from harness.teardown import TeardownReport, bounded_teardown
from harness.throwaway import BuildContext, ThrowawayBuildError, prepare_build

_LAZY_EXPORTS: dict[str, str] = {
    "DEFAULT_KNOWN_SECRET_ENV": "harness.secret_scan",
    "DEFAULT_ROOTS": "harness.secret_scan",
    "EXIT_CLEAN": "harness.secret_scan",
    "EXIT_CONTROL_MISSED": "harness.secret_scan",
    "EXIT_HIT": "harness.secret_scan",
    "ScanHit": "harness.secret_scan",
    "ScanReport": "harness.secret_scan",
    "mask_value": "harness.secret_scan",
    "scan_outputs": "harness.secret_scan",
}


def __getattr__(name: str) -> object:
    """Lazily resolve secret-scanner exports so ``python -m harness.secret_scan`` emits no runpy warning."""
    module_name = _LAZY_EXPORTS.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module = importlib.import_module(module_name)
    value: object = getattr(module, name)
    setattr(sys.modules[__name__], name, value)
    return value


__all__ = [
    "DEFAULT_KNOWN_SECRET_ENV",
    "DEFAULT_ROOTS",
    "EXIT_CLEAN",
    "EXIT_CONTROL_MISSED",
    "EXIT_HIT",
    "LABEL_ACHIEVEMENT",
    "LABEL_FINAL",
    "LABEL_GAME_OVER",
    "LABEL_SETUP",
    "LABEL_START",
    "RUN_RECORD_SCHEMA",
    "AssertionFailure",
    "AttachError",
    "BuildContext",
    "GameEnv",
    "GameProcess",
    "GitMissingError",
    "GitTimeoutError",
    "HarnessBuildError",
    "HarnessConfig",
    "HarnessConfigError",
    "HarnessError",
    "InstrumentBinding",
    "InstrumentError",
    "LaunchError",
    "LaunchMode",
    "PayloadComparison",
    "PortLineError",
    "RegenTransformError",
    "RunRecord",
    "ScanHit",
    "ScanReport",
    "ScriptContext",
    "StageResult",
    "TeardownReport",
    "TRANSFORM_VERSION",
    "ThrowawayBuildError",
    "TticPrep",
    "attach_game",
    "bind_instrument",
    "bounded_teardown",
    "build_parser",
    "compare_payloads",
    "ensure_game_env",
    "label_move",
    "label_undo",
    "launch_game",
    "load_config",
    "mask_value",
    "mcp_connect",
    "parse_args",
    "parse_port_line",
    "prepare_build",
    "print_run_lines",
    "repoint",
    "require_interactive_desktop",
    "run_git",
    "run_script",
    "scan_outputs",
    "ttic_prepare",
    "write_run_record",
]
