# Packaging Extras Specification
**Version**: 1.0
**Date**: 2026-10-09
**Status**: Active

## Decisions

### Package Name
**Value**: `taketurn`
**Type**: string
**Usage**: Distribution name in pyproject.toml and wheel metadata.

### Package Version
**Value**: `0.0.1`
**Type**: string
**Usage**: Single version source read by taketurn.__version__ and release integrity check.

### Extra mcp
**Value**: `mcp`
**Type**: string
**Usage**: Optional extra name for MCP SDK installs via taketurn[mcp].

### Extra ttic
**Value**: `ttic`
**Type**: string
**Usage**: Optional extra name for TTIC installs via taketurn[ttic].

### Extra all
**Value**: `all`
**Type**: string
**Usage**: Convenience extra unioning mcp and ttic via taketurn[all].

### MCP Pin
**Value**: `mcp==2.2.0`
**Type**: string
**Usage**: Sole content of the mcp extra.

### TTIC Deps
**Value**: `websockets>=13.0,<14.0, jsonschema>=4.23,<5.0`
**Type**: string
**Usage**: Content of the ttic extra.

### Base Runtime Deps
**Value**: `loguru>=0.7,<0.8`
**Type**: string
**Usage**: Sole hard runtime dependency; mcp is absent from base installs.
