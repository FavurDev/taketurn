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
from harness.instrument import (
    InstrumentBinding,
    TticPrep,
    bind_instrument,
    mcp_connect,
    ttic_prepare,
)
from harness.launch import GameProcess, LaunchMode, launch_game
from harness.portline import parse_port_line
from harness.runrecord import (
    RUN_RECORD_SCHEMA,
    RunRecord,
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

__all__ = [
    "LABEL_ACHIEVEMENT",
    "LABEL_FINAL",
    "LABEL_GAME_OVER",
    "LABEL_SETUP",
    "LABEL_START",
    "RUN_RECORD_SCHEMA",
    "AssertionFailure",
    "AttachError",
    "GameEnv",
    "GameProcess",
    "HarnessBuildError",
    "HarnessConfig",
    "HarnessConfigError",
    "HarnessError",
    "InstrumentBinding",
    "InstrumentError",
    "LaunchError",
    "LaunchMode",
    "PortLineError",
    "RunRecord",
    "ScriptContext",
    "TeardownReport",
    "TticPrep",
    "attach_game",
    "bind_instrument",
    "bounded_teardown",
    "build_parser",
    "ensure_game_env",
    "label_move",
    "label_undo",
    "launch_game",
    "load_config",
    "mcp_connect",
    "parse_args",
    "parse_port_line",
    "print_run_lines",
    "require_interactive_desktop",
    "run_script",
    "ttic_prepare",
    "write_run_record",
]