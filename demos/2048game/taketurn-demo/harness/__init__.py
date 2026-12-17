"""taketurn-demo harness package (Phase 4, ADR-406). Stdlib only."""

from __future__ import annotations

from harness.config import HarnessConfig, load_config
from harness.errors import (
    AttachError,
    HarnessBuildError,
    HarnessConfigError,
    HarnessError,
    InstrumentError,
    LaunchError,
    PortLineError,
)
from harness.portline import parse_port_line
from harness.runrecord import (
    RUN_RECORD_SCHEMA,
    RunRecord,
    print_run_lines,
    write_run_record,
)

__all__ = [
    "RUN_RECORD_SCHEMA",
    "AttachError",
    "HarnessBuildError",
    "HarnessConfig",
    "HarnessConfigError",
    "HarnessError",
    "InstrumentError",
    "LaunchError",
    "PortLineError",
    "RunRecord",
    "load_config",
    "parse_port_line",
    "print_run_lines",
    "write_run_record",
]