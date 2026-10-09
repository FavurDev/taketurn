# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Breaking Changes

- None.

### Migration Guidance

- None.

### Added

- Window input runtime via `tt.window`: discovery, attach, focus, and physical input injection.
- Window observation runtime via `tt.observe`: screenshots, cropped regions, and grid mapping.
- MCP instrumentation provider via `tt.instrument` (optional extra `taketurn[mcp]`).
- TTIC instrumentation provider via `tt.instrument` with session-bound endpoints (optional extra `taketurn[ttic]`).
- Optional bundled extra `taketurn[all]` providing both MCP and TTIC capabilities.
- Typed interaction recording and ordered execution via `tt.runs`.
- Run package v1 persist, load, and list via `tt.runs`.
- Deterministic replay with run comparison via `tt.runs`.
- Regression test generation via `tt.regression`.
- Session lifecycle engine via `tt.sessions`.

### Changed

- None.

### Deprecated

- None.

### Removed

- None.

### Fixed

- None.

### Security

- None.

## [0.0.1] - 2026-10-05

### Added

- Window input runtime via `tt.window`: discovery, attach, focus, and physical input injection.
- Window observation runtime via `tt.observe`: screenshots, cropped regions, and grid mapping.
- MCP instrumentation provider via `tt.instrument` (optional extra `taketurn[mcp]`).
- TTIC instrumentation provider via `tt.instrument` with session-bound endpoints (optional extra `taketurn[ttic]`).
- Optional bundled extra `taketurn[all]` providing both MCP and TTIC capabilities.
- Typed interaction recording and ordered execution via `tt.runs`.
- Run package v1 persist, load, and list via `tt.runs`.
- Deterministic replay with run comparison via `tt.runs`.
- Regression test generation via `tt.regression`.
- Session lifecycle engine via `tt.sessions`.
- Guidance docs with `examples/workflow_1..7` through the public facade.

### Changed

- Canonical action verb registry centralized in `sequence/verbs.py`.
- Facade implementations decomposed into `taketurn/facades/` modules.
- Session subsystem split into protocol, ledger, and registry modules.

### Fixed

- Version fallback aligned to `0.0.1` for source checkouts.
- Clean-venv packaging installs declared runtime dependencies.
- Regression emitter binds recorded target snapshots for attachment.

[Unreleased]: https://github.com/FavurDev/taketurn/compare/v0.0.1...HEAD
[0.0.1]: https://github.com/FavurDev/taketurn/releases/tag/v0.0.1