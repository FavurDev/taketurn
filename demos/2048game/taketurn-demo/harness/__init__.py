"""taketurn-demo harness package (Phase 4, ADR-406). Stdlib only."""

from __future__ import annotations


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
from harness.masking import mask_value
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

__all__ = [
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
    "ttic_prepare",
    "write_run_record",
]
