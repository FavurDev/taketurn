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

- None.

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

- Window control facade: discovery, attach, focus, and physical input injection.
- Window observation facade: screenshots, cropped regions, and grid mapping.
- MCP and TTIC instrumentation providers with session-bound endpoints.
- Sequence recording, ordered execution, and run persistence with evidence.
- Replay orchestration, run comparison, and regression test generation.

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