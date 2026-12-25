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

## [1.0.0] - 2026-12-25

First public stable release of TakeTurn. Pre-1.0.0 development sprint history is preserved in [docs/development-history.md](docs/development-history.md).

### Added

- Public `TakeTurn` synchronous facade with six namespaces: `tt.window`, `tt.observe`, `tt.instrument`, `tt.runs`, `tt.regression`, and `tt.sessions`.
- Windows 10/11 Win32 adapter and Linux X11 adapter (verified on Xvfb) with explicit window ownership, focus, keyboard/mouse input, held-input cleanup, and client-area PNG capture.
- Experimental `selkies-wayland` Linux Wayland adapter and `taketurn doctor --json` / `taketurn --version` CLI diagnostics.
- Provider-neutral instrumentation over Model Context Protocol (`taketurn[mcp]`) and TTIC v1 loopback WebSocket (`taketurn[ttic]`) with frozen schema fingerprinting.
- Ordered sequence recording and execution (`tt.interact` / `tt.execute`), Run package v1 persistence, and Deterministic replay with pre-flight schema-drift refusal.
- Regression module generation (`tt.regression`) and media animation export (`taketurn[media]` WebP and `ffmpeg`-backed MP4) with `TT-160..TT-164` error codes.
- Public API reference (`docs/api.md`), platform support matrix (`docs/platform.md`), known limitations (`docs/known-limitations.md`), and community/security policies.

### Changed

- Single-sourced package version bumped to `1.0.0` in `pyproject.toml` and exposed via `taketurn.packaging.taketurn_version()`.
- Rewrote `README.md` as the PyPI project page with absolute `https://` links and `pip install taketurn` instructions.

### Deprecated

- None.

### Removed

- Phase 1 throwaway spike prototypes under `demos/2048game/taketurn-demo/spikes/`.

### Fixed

- Stabilized Linux X11 `XGetImage` depth handling, `selkies-wayland` display inheritance, atomic run-package writes, and session teardown ordering.

### Security

- Added `SECURITY.md` vulnerability reporting policy and retained secret-redaction boundaries in sequence evidence persistence.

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

### Deprecated

- None.

### Removed

- None.

### Security

- None.

[Unreleased]: https://github.com/FavurDev/taketurn/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/FavurDev/taketurn/compare/v0.0.1...v1.0.0
[0.0.1]: https://github.com/FavurDev/taketurn/releases/tag/v0.0.1
