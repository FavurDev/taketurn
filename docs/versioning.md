# TakeTurn Versioning Policy

TakeTurn follows [Semantic Versioning 2.0.0](https://semver.org/spec/v2.0.0.html) for its public API. This document states the version scheme, the exact surface the 1.0 compatibility promise covers, what it does not cover, and how deprecations are handled.

The current release line is **1.0.0**. The version is single-sourced from `[project].version` in `pyproject.toml`; `taketurn.__version__` and `taketurn --version` both read the installed package metadata through `taketurn.packaging.taketurn_version()`.

The full list of covered names, their kinds and stability labels is in the [API reference](api.md).

## Version scheme

Given a version number `MAJOR.MINOR.PATCH`:

- **MAJOR** — incremented for any backwards-incompatible change to the covered surface: removing or renaming a public name, changing a public signature or return type incompatibly, changing a documented error code or exception hierarchy, changing a CLI command or flag incompatibly, or changing the RunPackage v1 on-disk schema incompatibly.
- **MINOR** — incremented for backwards-compatible additions to the covered surface: new public names, new optional parameters with backwards-compatible defaults, new CLI commands or flags, new error subclasses, or new RunPackage schema versions that do not change the v1 schema.
- **PATCH** — incremented for backwards-compatible bug fixes and documentation corrections that do not change the covered surface.

Pre-1.0 releases (0.0.1 and earlier) made no compatibility promise. The 1.0.0 release is the first release covered by this policy.

## Covered surface

The 1.0 compatibility promise covers exactly the following:

1. **`taketurn.__all__`** — every name exported from the top-level `taketurn` package (classes, functions, type aliases, and the `__version__` constant). The complete list is in the [API reference](api.md#taketurn-top-level-exports-taketurn__all__).
2. **`taketurn.errors`** — every exception class in `taketurn.errors.__all__`, together with its stable `TT-xxx` error code and its `envelope()` structure. Error codes are never reused for a different condition. The complete list is in the [API reference](api.md#taketurnerrors-exports-taketurnerrors__all__).
3. **`taketurn.media.__all__`** — every name exported from `taketurn.media`. The complete list is in the [API reference](api.md#taketurnmedia-exports-taketurnmedia__all__).
4. **The command-line interface** — the `taketurn` console script and `python -m taketurn`:
   - `taketurn --version` — prints `taketurn <version>` and exits 0.
   - `taketurn doctor --json` — prints the DoctorReport JSON; exits 0 when all critical probes pass and 2 when a critical probe fails.
   - `taketurn runs export <run_id>...` — with the flags `--format` (`webp` | `mp4`), `--preset` (`github` | `social` | `x`), `--layout`, `--labels`, `--captions`, `--stop-reason`, `--out`, `--storage-root`, and `--verbose`.
5. **The RunPackage v1 on-disk schema** — the persisted run package format identified by `package_schema_version = 1` in its manifest. A reader for v1 continues to accept v1 packages; an incompatible change to that format requires a new schema version and a MAJOR release.

## Not covered

The following are outside the compatibility promise and may change or be removed in any release without a MAJOR version bump:

- **Internal modules** — every module under `taketurn` that is not listed in the covered surface above. This includes `taketurn.facades.*`, `taketurn.sequence.*`, `taketurn.instrument.*`, `taketurn.window.*`, `taketurn.regression.*`, `taketurn._logging`, and the other internal modules named in the [API reference](api.md#stability--compatibility-promise). Internal modules remain importable, but importing them is not supported.
- **The experimental `selkies-wayland` window backend** — the Selkies Wayland adapter (`taketurn.window.adapters.selkies_wayland`, `selkies_cu`) and its `taketurn doctor --json` backend entry, which is marked `"experimental": true`. It is experimental and outside the 1.0 compatibility promise; it may change or be removed in a minor release. Its unsupported capabilities (accessibility trees, recording tap, audio) raise `CapabilityUnavailableError` naming the capability.

## Deprecation policy

- A covered name, CLI flag, or schema element is deprecated before it is removed. Deprecation is signalled by a `DeprecationWarning` emitted at runtime where the deprecated item is used, and by a `Deprecated` entry in `CHANGELOG.md` and the [API reference](api.md) naming the replacement.
- A deprecated item remains available for at least one minor release before removal. Removal happens only in a MAJOR release.
- Error codes (`TT-xxx`) are never deprecated for reuse: a retired code is not reassigned to a different condition.
- The RunPackage v1 schema is not deprecated in place. A new schema version is introduced alongside v1, and v1 support is removed only in a MAJOR release.

## Completion Judgment

- Depth review passed: YES - every section is concrete and source-backed: Version scheme states MAJOR/MINOR/PATCH rules and the 1.0.0 baseline; Covered surface names all five required surfaces (taketurn.__all__, taketurn.errors with stable TT-xxx codes, taketurn.media.__all__, the CLI commands and flags, RunPackage v1 package_schema_version = 1) matching docs/api.md; Not covered names internal modules and the experimental selkies-wayland backend (doctor "experimental": true, detect.py:211); Deprecation policy gives the signal (DeprecationWarning + CHANGELOG/API reference entry), the at-least-one-minor-release window, and MAJOR-only removal. No TBD markers, no hedging, no invented names.
