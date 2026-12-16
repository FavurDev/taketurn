# Statement of Work — TakeTurn 1.0: Release, Selkies Wayland Backend, and Demonstrations

**Version:** 1.0 · **Status:** Active · **Date:** 2026-10-11
**Source:** Derived from `spec.md` (immutable user specification, Oct 9 2026). Companion to TakeTurn design reference v1.4, 2048 SOW v4.0.

## Overview

TakeTurn 1.0 is a Python desktop-automation library release delivering a release-ready `taketurn` package (version `1.0.0`), a new `selkies-wayland` platform backend for the LinuxServer.io Selkies base image, and a public demo gallery of at least ten fully working demos with the completed 2048 game in `demos/2048game` as the flagship. Target users are developers evaluating TakeTurn for their own games, editors, and desktop apps. The deliverable is a library plus native in-game instrumentation (MCP `2026-07-28` server and TTIC v1 bridge sharing one core, zero TakeTurn dependency in the game), Python demo scripts using only the public API, generated regression tests, a closed-loop autoplayer, and a catalogue of recorded clips each sourced from a real TakeTurn run package. The project stresses: deterministic captured interactions with run packages and replay with drift detection; semantic instrumentation normalized over both providers with physical input staying physical; seeded reproducibility with fair-play benchmarks.

## Goals

- **SG1**: Make the TakeTurn repository release-ready and mark the package `1.0.0`: clean structure, audited public API, complete docs, verified packaging, and green CI on Windows, Linux X11, and Selkies Wayland.
- **SG2**: Deliver the complete `selkies-wayland` backend in 1.0 — all six features FR-1 to FR-6 from the Selkies expansion request — working within existing pixelflux and labwc interfaces, with typed capability errors where parity is impossible and no change to the existing public API.
- **SG3**: Instrument the 2048 game natively, in its own language, with a shared instrumentation core exposed through both a real MCP `2026-07-28` server and a TTIC v1 bridge — with zero dependency on TakeTurn.
- **SG4**: Build Python demo scripts that exercise every headline TakeTurn capability against the real game window using only TakeTurn's public API.
- **SG5**: Generate TakeTurn regression tests for the game that pass on the shipped build and fail on a deliberately broken build.
- **SG6**: Deliver an autoplayer that plays full games through TakeTurn — semantic state in, physical arrow keys out — and measurably maximizes score over a fixed benchmark of seeded games (see SOW-OQ-006).
- **SG7**: Produce a catalogue of recorded clips, each sourced from a real TakeTurn run package, with a manifest tying every clip to its script, run ID, and evidence.
- **SG8**: Ship at least ten fully functional, individually runnable demos, each producing a polished animated WebP suitable for the README and social media (final list per SOW-OQ-010).
- **SG9**: Document the integration so an outside developer can repeat it on their own application, and report any TakeTurn defects or friction found along the way.

## Requirements

| ID | Requirement | Priority |
| --- | --- | --- |
| SOW-REQ-001 | The game contains no import, link, vendored copy, or runtime dependency on the `taketurn` package or any TakeTurn source. | Critical |
| SOW-REQ-002 | Instrumentation is disabled by default and activates only through explicit development/test configuration (e.g. `TAKETURN_ENABLED=1` for TTIC, an explicit flag for MCP). A normal launch behaves exactly as before. | Critical |
| SOW-REQ-003 | One in-game instrumentation core defines all tools and resources; the MCP server and TTIC bridge are thin adapters over it and return identical structured results for identical calls. | Critical |
| SOW-REQ-004 | The game exposes a real MCP `2026-07-28` server over Streamable HTTP on loopback (stdio additionally if the game's MCP SDK supports it cleanly), with `tools/list`, `tools/call`, `resources/list`, and `resources/read`. | Critical |
| SOW-REQ-005 | The game implements a TTIC v1 bridge that connects outbound to TakeTurn's loopback WebSocket, registers with the supplied token and session ID, and answers `tools/list`, `tools/call`, `resources/list`, and `resources/read`. | Critical |
| SOW-REQ-006 | Instrumentation provides deterministic setup (reset with seed, load board, set high score path) and bounded semantic state (board, score, high score, move count, history depth, achievements, twist state, game-over). | Critical |
| SOW-REQ-007 | Instrumentation never moves tiles, performs undo, or quits the game. Gameplay input is delivered only through TakeTurn physical window input. | Critical |
| SOW-REQ-008 | Instrumentation work is marshalled onto the game's main/UI thread; network callbacks never touch game state directly. | Critical |
| SOW-REQ-009 | Python demo scripts use only TakeTurn's public API and run end to end from a single documented command each. | Critical |
| SOW-REQ-010 | Every demo clip is produced by TakeTurn recording (video, or timestamped frames rendered to video when video is unavailable) and is traceable to a run package. | Critical |
| SOW-REQ-011 | The clip catalogue covers every scenario listed in the Demonstration Clip Catalogue (clips 01–12). | High |
| SOW-REQ-012 | Generated pytest regression tests pass on the shipped build and fail with retained artifacts on a deliberately regressed build. | Critical |
| SOW-REQ-013 | Demo and test runs execute on Windows and Linux (TakeTurn's v1 platforms); macOS is out of scope for this demo. | High |
| SOW-REQ-014 | No secrets (TTIC tokens, MCP headers) appear in run packages, clips, logs, generated tests, or committed files. | Critical |
| SOW-REQ-015 | The game's existing test suite, CI, and packaging remain green and unchanged in behaviour, with new instrumentation-core tests added. | High |
| SOW-REQ-016 | A findings report records every TakeTurn defect, gap, or point of friction found, with reproduction steps and run IDs. | High |
| SOW-REQ-017 | An autoplayer script plays complete games from reset to game-over through TakeTurn's public API, sending every move as a physical arrow key to the real window. | Critical |
| SOW-REQ-018 | The instrumentation core adds read-only simulate_move and get_rules tools, exposed through both MCP and TTIC; neither changes game state. | Critical |
| SOW-REQ-019 | The autoplayer's rules model, including the twist, is verified against simulate_move before and throughout every game; any mismatch halts the run with a diagnostic. | Critical |
| SOW-REQ-020 | Scored games follow the fair-play rules: after the seeded reset, no instrumentation call or input may alter game state except arrow-key moves; undo-assisted play is reported separately. | Critical |
| SOW-REQ-021 | A benchmark over a fixed seed set reports score, max tile, and moves per game, beats a random-legal-move baseline on every seed, and meets the score targets in SOW-OQ-006. | High |
| SOW-REQ-022 | Every autoplayer game produces a TakeTurn run package with a screenshot per move (no video recording), and on stopping assembles them into an X/Twitter-ready animated WebP. | High |
| SOW-REQ-023 | At least ten demos exist under demos/, each meeting the demo definition and the diversity rules in the Demo Gallery section. | Critical |
| SOW-REQ-024 | Every demo produces its own animated WebP and poster from TakeTurn screenshots via TakeTurn's animation export, within the 15 MB (social) and 5 MB (README) caps. | Critical |
| SOW-REQ-025 | The package version is 1.0.0 everywhere it appears, with a changelog and a documented versioning and stability policy. | Critical |
| SOW-REQ-026 | The public API is audited: intentional exports only, fully typed and documented, private internals marked, dead code removed. | Critical |
| SOW-REQ-027 | The repository is clean and organized, with launch README, full docs set, community files, and no committed secrets, storage, or oversized media. | High |
| SOW-REQ-028 | Wheel and sdist build, pass twine check, and install cleanly on Windows and Linux; CI and a release dry-run workflow are green. | High |
| SOW-REQ-029 | The selkies-wayland backend meets every requirement IR-S-001 to IR-S-053, at every priority, in the Selkies expansion request, and passes its required tests in the pinned fixture image. | Critical |
| SOW-REQ-030 | Selkies discovery (S0) is completed first; every Unverified item in the expansion request is answered, recorded with golden files, and the expansion request is updated. | Critical |
| SOW-REQ-031 | Existing public API calls behave unchanged on selkies-wayland; unsupported operations raise typed capability errors naming the capability and backend, never partial behaviour. | Critical |
| SOW-REQ-032 | The 2048 game with both instrumentation providers, demo 1, and the autoplayer run on selkies-wayland inside the fixture image. | High |
| SOW-REQ-033 | The Selkies CI job runs green on every release and base-image bump, and Selkies docs, platform matrix, and security constraints are published with 1.0. | High |
| SOW-REQ-034 | TakeTurn 1.0 adds animation export to run playback: WebP and MP4 from run-package images, with github, social, and x presets, multi-run layouts, and typed errors for missing optional dependencies. Every demo uses it. | Critical |

## Reference Documents & File Locations

- TakeTurn design reference v1.4 and this SOW (`sow.md`) — authoritative for TakeTurn behaviour; Selkies Wayland backend expansion request (`expansion_request.md`, Final, Sep 24 2026) — authoritative for the selkies-wayland backend.
- TakeTurn protocol docs: `protocol/ttic-v1.md`, `protocol/ttic-v1.schema.json`, `protocol/mcp-support.md`.
- TakeTurn examples in `examples/` (workflow_1 through workflow_9) and the seven TTIC reference fixtures — the pattern for the in-game bridge.
- TakeTurn discovery reports under `docs/discovery/` — Windows/Linux platform limits, native threading, MCP `2026-07-28`.
- 2048 SOW v4.0 — authoritative for game behaviour, window title `Favur 2048`, 700x800 non-resizable window, controls.
- 2048 project source, README, tests, CI in `demos/2048game`.
- MCP specification `2026-07-28` and the official MCP Python SDK (`mcp` v2, `>=2.0,<3`).
- Favur testing architecture guide: `memory-bank/guides/unit-integration-testing.md`.
- This SOW template: `template://statement-of-work`.
- Installed package ground truth: `pyproject.toml` (`taketurn` 0.0.1, Python `>=3.13`, `mcp==2.2.0`, `websockets>=13.0,<14.0`, `jsonschema>=4.23,<5.0`, poetry, pytest, pre-commit).

## Working Agreement

This is a brownfield integration into a finished game, delivered as a demonstration of a finished library. The game's gameplay, visuals, twist, achievements, and controls are frozen; changes are limited to adding the instrumentation core, the two protocol adapters, a development/test launch configuration, and their tests. The game remains fully playable and packageable with instrumentation off. Instrumentation is implemented natively in Python using that ecosystem's ordinary WebSocket, JSON, and MCP SDK facilities. TakeTurn is never a game dependency. The game and the demo harness use separate environments: the game's own (with mcp and a WebSocket library) and the harness's (with taketurn); a test asserts taketurn cannot be imported from the game's environment. Demo scripts, generated tests, and clip tooling are Python and live in `demos/2048game/taketurn-demo/`, which declares `taketurn` as its own dependency. Language is Python 3.13 via Poetry only (no requirements.txt); src-layout under `src/taketurn/`; pytest is mandatory with headless unit tests, seeded randomness, and GUI suites marked `gui`/`linux`/`contract_live`; TakeTurn is a black box used via public API and documented CLI only. Clips are honest: footage comes from TakeTurn run packages, captions are generated from run timelines, raw recordings are kept alongside cuts. Out of scope: changing gameplay or the twist, new achievements, macOS demo runs, OCR or visual-judgement features, MCP Tasks, legacy MCP revisions, remote non-loopback instrumentation, network access beyond loopback, and new TakeTurn runtime features except the selkies-wayland backend and animation export (SOW-ADR-007). Cleaning, reorganizing, documenting, and packaging the repository for 1.0 is in scope and is roughly a third of the effort.
## Pre-Implementation Research

Spike 1 — Game inventory (verified): the game is Python with pygame; identify GUI stack, event loop, main-thread model, test command, CI, packaging; locate board, rules, score, history, achievements, twist, RNG injection, high-score path; record twist and achievement list from README. Outcome: one-page integration map in `taketurn-demo/docs/discovery.md`.
Spike 2 — Black-box attach (verified): launch unmodified game, attach TakeTurn session by title `Favur 2048`, send arrow keys, screenshot and short recording on Windows and Linux; confirm DPI/client-area handling and focus-verified input. Outcome: first black-box run package per platform.
Spike 3 — MCP SDK (verified): official MCP Python SDK v2 supports `2026-07-28` over Streamable HTTP and stdio; TakeTurn MCP provider connects to a minimal server without revision fallback. Outcome: hello-world tool call from TakeTurn or documented blocker.
Spike 4 — TTIC on the main thread (verified): minimal TTIC bridge following the matching reference fixture; registration, one `tools/call` marshalled to main thread, bounded 2 s timeout, clean detach. Outcome: round trip with window responsive.
Spike 5 — Recording quality (verified): 20-second run at native 700x800 per platform; frame rate, colour, toast/particle visibility, file size checked. Outcome: recording settings locked.
Spike 6 — Per-move screenshots and WebP assembly (verified): 1,000-move game with one screenshot per move in immediate mode produces a coherent package without unbounded memory growth; Pillow assembles a 1,000-frame test WebP within 15 MB at quality 85-90. Outcome: screenshot pattern and WebP settings locked.
Library verification: `pyproject.toml` pins `mcp==2.2.0`, `websockets>=13.0,<14.0`, `jsonschema>=4.23,<5.0`, Python `>=3.13`; Pillow animated WebP via `save_all`/`append_images`/`duration`/`loop` with iterative quality step-down; 1.0 release needs sdist plus wheel, `twine check`, TestPyPI dry run, SemVer, Keep a Changelog.

## Project Structure

```
demos/2048game/
├── <existing game source, tests, CI, packaging>
├── src/instrumentation/
│   ├── core
│   ├── dispatcher
│   ├── mcp_server
│   ├── ttic_bridge
│   └── config
├── tests/instrumentation/
└── taketurn-demo/
    ├── pyproject.toml
    ├── README.md
    ├── docs/discovery.md
    ├── docs/integration-guide.md
    ├── docs/findings.md
    ├── harness/
    ├── scripts/clip_01_blackbox.py
    ├── scripts/clip_11_autoplayer.py
    ├── tests/generated/
    ├── tests/harness/
    ├── tests/autoplayer/
    ├── regressions/
    ├── clips/raw/
    ├── clips/cuts/
    ├── clips/MANIFEST.md
    ├── autoplayer/engine/
    ├── autoplayer/player.py
    ├── autoplayer/bench.py
    ├── autoplayer/replay.py
    └── .taketurn/
src/taketurn/
├── session.py
├── session_registry.py
├── concurrency.py
├── timing.py
├── config.py
├── errors.py
├── models.py
├── artifacts.py
├── window/
├── instrument/
├── sequence/
└── regression/
demos/NN-short-name/
├── README.md
├── run.py
├── result.webp
├── poster.png
└── result.json
```

## Implementation Details

### demos/2048game instrumentation core

Single module defining every tool and resource once over the existing core model, returning bounded JSON (max 64 KiB). Tools: `get_state` returns board 4x4 ints, score, high_score, move_count, history_depth, game_over, achievements_unlocked, twist object; `reset` takes seed returns state; `load_board` validates 4x4 and values; `set_seed`; `list_achievements`; `set_high_score_path`; `get_ready` returns ready and frame; `simulate_move` read-only direction evaluation; `get_rules` static size, spawns with weights, twist params. Resources: `game://state`, `game://achievements`. No move, undo, or quit tool. Imports game board, rules, score, history, achievements, twist modules; imported by both adapters.

### demos/2048game dispatcher

Queues every call onto the game main/UI thread, runs between frames, enforces per-call timeout default 2 s and max result size 64 KiB; post-game-over or shutdown calls return structured errors, never crashes. Used by both adapters.

### demos/2048game MCP server adapter

Built with official MCP Python SDK `mcp` v2 (`>=2.0,<3`, exact pin in game lock file) using `MCPServer`; Streamable HTTP on `127.0.0.1` with configured port (default random, printed to stdout as one machine-readable line), plus stdio if clean; exposes core tools/resources with `structuredContent`; no prompts, sampling, logging, Tasks, subscriptions. Enabled only by explicit flag (`--mcp` or `FAVUR2048_MCP=1`). OpenTelemetry on by default with no exporter so nothing leaves the machine.

### demos/2048game TTIC bridge adapter

Activated only when `TAKETURN_ENABLED=1`; reads `TAKETURN_WS_URL`, `TAKETURN_TOKEN`, `TAKETURN_SESSION_ID`, `TAKETURN_PROTOCOL`; outbound connect, `taketurn/register`, serves core tools/resources; never logs token; one reconnect on transient disconnect within TakeTurn limits then quiet give-up with game running.

### taketurn-demo harness

Owns SUT lifecycle; fixtures build once, launch with/without instrumentation, parse MCP port line, tear down. Creates `TakeTurn(storage_root=".taketurn")`, attaches by title `Favur 2048`, `turn.mcp.connect`, `turn.sessions.bind_instrument`, explicit `session_id` and `instrument_id` per call. Scripts are thin: setup, captured interaction, assertions, printed run ID and package path. Uses only public `taketurn` API.

### taketurn-demo regression generation

Regression tests are produced by `turn.regression.generate_pytest(...)` from recorded run packages, with assertions explicitly selected per test (e.g. `get_state` board/score equality, `move_count` monotonicity, achievement unlock flags). Generated files are committed to `taketurn-demo/tests/generated/` and import only the harness launch fixture plus the public `taketurn` API. Light hand edits (e.g. re-pointing at the harness launch fixture) are permitted and must be noted in `clips/MANIFEST.md` under the clip's entry. Generated tests must never be hand-written imitations: each test carries the source run ID and the assertion selection in its docstring.

### taketurn-demo deliberate regressions

`regressions/` holds small, realistic bug patches applied only to throwaway copies of the build, never to shipped source: (1) a slide that merges one tile twice in a single move (board.py merge loop), (2) an undo that restores the board grid but not the score (history.py snapshot pairing), (3) an achievement whose unlock condition never fires (achievements.py predicate). Each patch is a unified diff with a README line describing the bug it models. Sub-suite 6 requires each patch to make at least one generated test fail with a retained run package as failure evidence.

### taketurn-demo autoplayer

`taketurn-demo/autoplayer/` run as `python -m autoplayer play --seed N`. Closed loop: `get_state` in, expectimax decision (depth-limited, chance nodes over spawn weights from `get_rules`, heuristic on empties, monotonicity, smoothness, merge potential, corner max tile, twist term; 250 ms budget; pure module, no TakeTurn import), `turn.window.key_press` physical arrow out, `get_ready` with `after_ms` settle floor, `get_state` confirm of `move_count` and predicted board; mismatch halts non-zero with screenshot. Local rules model checked against `simulate_move` for all four directions before every scored game and after every move. Fair play: only `reset`, `get_state`, `simulate_move`, `get_rules`, `get_ready` after reset. Per-move `turn.observe.take_screenshot(label="move-NNNNN")` plus start and game-over frames with `frames.jsonl` sidecar; `autoplayer/replay.py` assembles `autoplayer/replays/<seed>-<run_id>.webp` plus poster PNG via TakeTurn animation export (700x800 1:1, quality 85-90 down to 75, 120 ms frames accelerating mid-game to 40 ms then dropping, 1.5 s start hold, 3 s end hold, caption strip from frames.jsonl, max 15 MB, loop once). `python -m autoplayer bench` plays seeds 1-20 plus random-legal-move baseline, writes `autoplayer/results/<date>.json` with score, max tile, moves, achievements, decision times, medians, 2048/4096/8192 shares, versions and hashes.

### src/taketurn run playback animation export

New 1.0 feature `turn.runs.export_animation` plus `taketurn runs export` CLI (final names set in API audit): inputs are run IDs, frame selection, durations/pacing policy, holds, caption strip, multi-run layouts (side-by-side, 2x2, nxn aligned by step/label); outputs animated WebP via Pillow and MP4 H.264 High yuv420p even dimensions via ffmpeg, poster PNG, sidecar JSON into run package `exports/`; presets `github` (WebP max 5 MB), `social` (WebP max 15 MB), `x` (MP4 fit 1280x1024, max 60 fps, max 140 s, target max 15 MB) with automatic step-down and logging; Pillow under `taketurn[media]`, ffmpeg on PATH, missing deps raise typed errors `TT-140` series.

### src/taketurn selkies-wayland backend

Implements expansion request FR-1 through FR-6: FR-1 Computer Use backend over pixelflux HTTP on `127.0.0.1:5000`; FR-2 window identity via labwc IPC, wlr-foreign-toplevel, window rules; FR-3 AT-SPI accessibility trees via PyGObject; FR-4 video evidence via pixelflux recording tap plus ffmpeg with frame fallback IR-S-033; FR-5 audio via PulseAudio `parec` monitor plus ffmpeg; FR-6 detection via local probes and `taketurn doctor --json`. Existing `turn.window.*` and `turn.observe.*` unchanged; additions pass the 1.0 API audit; unsupported ops raise `CapabilityUnsupported`/`EnvironmentUnsupported` naming capability and backend. Held keys collapse to one `hold_key` span max 100 s; no right/middle holds.

### docs integration guide and findings

`taketurn-demo/docs/integration-guide.md` walks outside developers through core pattern, marshalling, both adapters, dev-only enablement, harness pattern, regression recording, with 2048 as worked example. `taketurn-demo/docs/findings.md` records every TakeTurn defect with run ID, platform, steps.

## Error Handling Strategy

Failure class (a) — instrumentation cannot start: MCP port taken, TTIC URL unreachable, or registration rejected; the game logs one clear line to stderr with no token and keeps running uninstrumented (`TT-130` band). Failure class (b) — bad tool input: invalid `load_board`, `reset`, or other args return structured tool error (`ValueError` mapped to JSON-RPC invalid params); state unchanged. Failure class (c) — main-thread stall: call unserviced within 2 s dispatcher timeout returns timeout error (`TT-131`); game never blocked on network. Failure class (d) — oversized (over 64 KiB) or malformed messages: adapter rejects with JSON-RPC error; connection stays usable where protocol allows. Failure class (e) — demo script failure: stops on first error (`stop_on_error`), prints run ID and package path, exits non-zero; failed runs kept and never relabelled. Failure class (f) — TakeTurn defect: logged in `docs/findings.md` with run ID, platform, steps; blocking issues flagged to owner within one working day. Failure class (g) — missing optional media deps: Pillow or ffmpeg absent raises typed `TT-140` series errors, never partial output. Failure class (h) — Selkies unsupported operation: raises `CapabilityUnsupported`/`EnvironmentUnsupported` naming capability and backend. Session lifecycle never leaks on failure; unhandled exceptions never return raw tracebacks.
## Testing Requirements

Sub-suite 1 — Instrumentation core (game language, headless): every tool happy path and invalid-input path against the real core model with seeded RNG; asserts result size bound 64 KiB, `get_state` matches model exactly, no tool moves tiles, undoes, or quits.
Sub-suite 2 — Adapter parity (headless where possible): for each tool asserts MCP and TTIC adapters return byte-identical `structuredContent` for the same call and seed.
Sub-suite 3 — Dev-only enablement: asserts default launch opens no listener and makes no outbound connection; MCP binds loopback only; TTIC refuses non-loopback URLs unless explicitly configured.
Sub-suite 4 — Protocol conformance via TakeTurn: asserts TakeTurn TTIC contract vector passes against the bridge and MCP provider lists/calls every tool and reads every resource with negotiated revision `2026-07-28` and no fallback.
Sub-suite 5 — Harness tests (Python, pytest): asserts launch/attach/teardown fixtures, MCP port parsing, manifest generation, and that no harness or script imports a private `taketurn` module.
Sub-suite 6 — Generated regression tests: asserts pass on shipped build on Windows and Linux; each regression patch makes at least one generated test fail with retained run package.
Sub-suite 7 — Secret hygiene: asserts scan of run packages, clip sidecars, logs, and repo finds no TTIC token or MCP credential.
Sub-suite 8 — Autoplayer engine (headless, no TakeTurn): asserts slide/merge/spawn/twist model on hand-worked boards, model matches `simulate_move` on a recorded corpus of at least 1,000 boards, expectimax picks correct moves on curated positions, decisions stay within 250 ms budget, same seed and settings choose same moves.
Sub-suite 9 — Autoplayer integration (GUI, marked): asserts one short seeded game end to end per platform; forced key drop and forced rules mismatch each halt with diagnostic and run package; fair-play audit shows no state-changing call after reset.
Sub-suite 10 — Animation export (TakeTurn suite, headless): asserts WebP from fixture screenshots and `frames.jsonl` has dimensions 700x800 plus caption strip, frame counts and durations follow pacing for short and long games, holds correct, over-15 MB inputs re-encoded to fit, halted runs get stop-reason card, output decodes to expected frames, MP4 is H.264 yuv420p even dimensions within x preset, missing Pillow/ffmpeg raises typed error.
The game's existing suite passes with 0 failures; new game tests run in the game's normal command; harness tests run with `pytest` and terminate without watch mode; GUI suites are marked with documented local commands.

## Implementation Phases

### Phase 1: Discovery and Spikes

Complete Spikes 1-5. Exit when the integration map exists, a black-box run package exists on Windows and Linux, hello-world MCP call and TTIC round trip both work from TakeTurn, and recording settings are locked.

### Phase 2: Instrumentation Core and Dispatcher

Implement the core and main-thread dispatcher with Sub-suites 1 and 3 passing. Exit when the game's test command is green and a default launch is provably uninstrumented.

### Phase 3: Protocol Adapters

Implement the MCP server and TTIC bridge. Exit when Sub-suites 2 and 4 pass and TakeTurn lists and calls every tool through both providers.

### Phase 4: Demo Harness and Scripts

Build the harness and all clip scripts. Exit when every script runs green end to end on both platforms and produces a run package with video or frames.

### Phase 5: Regressions and Replay

Generate the pytest regressions, write the regression patches, build replay and drift scenarios. Exit when Sub-suite 6 passes and clips 08 and 09 produce expected green-then-red and pass-then-drift results.

### Phase 5B: Autoplayer

Add `simulate_move` and `get_rules`, build rules model and decision engine offline, wire the TakeTurn input loop with per-move screenshots from Spike 6, then the WebP assembler. Exit when Sub-suites 8 and 9 pass, the benchmark meets SOW-REQ-021, and clips 11 and 12 run green.

### Phase 6: Clip Production

Copy raw recordings, produce presentation cuts with timeline-derived captions, write the manifest. Exit when every catalogue clip has a raw file, a cut, and a complete manifest entry, and a reviewer has watched each one.

### Phase 7: Documentation and Findings

Write the harness README, integration guide, and findings report; run the secret scan. Exit when all acceptance criteria are checked.

### Phase 8: Demo Gallery

Generalize the WebP assembler into `demos/_shared/`, get owner approval of the demo list per SOW-OQ-010, then build each demo to the demo definition. Exit when at least ten demos run from a clean checkout and each has its WebPs, poster, and `result.json`.

### Phase 9: Release Readiness and 1.0

Runs alongside Phases 2-8 and finishes last: API audit, repository cleanup, docs, community files, packaging, CI, version bump, launch README with gallery. Exit when a fresh clone passes every release acceptance criterion and an unfamiliar reviewer follows the README from install to running a demo.

### Phase S0: Selkies Discovery

Run every expansion-request discovery probe with golden files for labwc IPC and Computer Use responses; settle the three documentation discrepancies (Computer Use switch, encoder name, recording-requires-viewer). Exit when every Unverified item is answered, golden files are committed under `tests/selkies/golden/`, and the expansion request is updated.

### Phase S1: Selkies Drive and See

Implement FR-1, FR-2, FR-6, and frame-fallback path IR-S-033. Exit when click, focus, crop, cleanup, shared-seat, and resolution tests pass.

### Phase S2: Selkies Richer Evidence

Implement FR-4 recording tap and FR-5 audio. Exit when video and audio tests pass and manifests report the evidence path.

### Phase S3: Selkies Structured Observation

Implement FR-3 accessibility trees. Exit when accessibility tests pass on GTK, Qt, and Chromium fixtures; Phase 9 cannot exit until S0-S3 complete and the Selkies CI job is green.

## Acceptance Criteria

- [ ] The game source contains no dependency on `taketurn`, verified by dependency manifest and source search (SG3, SOW-REQ-001).
- [ ] A default game launch opens no listener and makes no outbound connection; gameplay, visuals, and packaging are unchanged (SOW-REQ-002, SOW-REQ-015).
- [ ] All tools and resources are defined once in the instrumentation core, and both adapters return identical structured results (SG3, SOW-REQ-003).
- [ ] TakeTurn's MCP provider connects to the game's `2026-07-28` Streamable HTTP server with no revision fallback and lists, calls, and reads every tool and resource (SOW-REQ-004).
- [ ] TakeTurn's TTIC contract test passes against the game's bridge, including token, session binding, and clean detach (SOW-REQ-005).
- [ ] Setup and state tools behave as specified, and no tool can move tiles, undo, or quit (SOW-REQ-006, SOW-REQ-007).
- [ ] All instrumentation calls execute on the game's main thread, demonstrated by test and documented in the integration guide (SOW-REQ-008).
- [ ] All twelve demo scripts run green from their documented commands on Windows and Linux using only TakeTurn's public API (SG4, SOW-REQ-009, SOW-REQ-013).
- [ ] Every clip in the catalogue has a raw recording from a TakeTurn run package, a presentation cut, and a complete manifest entry (SG7, SOW-REQ-010, SOW-REQ-011).
- [ ] Generated regression tests pass on the shipped build and fail with retained artifacts on each regression patch (SG5, SOW-REQ-012).
- [ ] The secret scan finds no TTIC token or MCP credential anywhere in run packages, clips, logs, or the repo (SOW-REQ-014).
- [ ] The game's existing tests, CI, and packaging pass with 0 failures, plus the new instrumentation tests (SOW-REQ-015).
- [ ] `docs/findings.md` exists and records every TakeTurn issue found, or explicitly states none were found (SG9, SOW-REQ-016).
- [ ] `taketurn-demo/README.md` and `docs/integration-guide.md` let an outside developer reproduce every clip and repeat the integration on their own app, with all commands verified (SG9).
- [ ] The autoplayer plays complete seeded games from reset to game-over on Windows and Linux, with every move delivered as a physical arrow key (SG6, SOW-REQ-017).
- [ ] `simulate_move` and `get_rules` work identically over MCP and TTIC and provably change no state (SOW-REQ-018).
- [ ] The rules model matches `simulate_move` on the 1,000-board corpus and on every move of every benchmark game (SOW-REQ-019).
- [ ] A fair-play audit of every benchmark run package finds no state-changing instrumentation call after reset (SOW-REQ-020).
- [ ] The 20-seed benchmark beats the random baseline on every seed and meets the SOW-OQ-006 targets; results are committed with reproducibility metadata (SOW-REQ-021).
- [ ] Every benchmark game has a run package with one screenshot per move and an animated WebP meeting resolution, quality, length, and 15 MB targets, including halted games (SOW-REQ-022).
- [ ] At least ten demos meet the demo definition and diversity rules, each running from one command on a clean checkout (SG8, SOW-REQ-023).
- [ ] Every demo has `result.webp`, `result-readme.webp`, `poster.png`, and `result.json` produced through TakeTurn's animation export, plus result-x.mp4 meeting the x preset, within size caps, readable at 600 px wide (SG8, SOW-REQ-024).
- [ ] `taketurn.__version__`, `pyproject.toml`, CLI, and docs all report `1.0.0`; `CHANGELOG.md` and `docs/versioning.md` exist (SG1, SOW-REQ-025).
- [ ] Every public export is intentional, typed, and documented, and no dead code, debug flags, or spike leftovers remain (SG1, SOW-REQ-026).
- [ ] The launch README, docs set, community files, and license notices are complete, and every documented command has been run (SG1, SOW-REQ-027).
- [ ] Wheel and sdist pass `twine check` and install in clean environments on Windows and Linux; CI and the release dry run are green; nothing is published (SG1, SOW-REQ-028).
- [ ] Animation export ships in TakeTurn 1.0 with documented API and CLI; github and x presets display correctly in a GitHub README and upload and play on X (SG1, SOW-REQ-034).
- [ ] Every discovery probe in the Selkies expansion request is answered, with golden files committed and the expansion request updated (SG2, SOW-REQ-030).
- [ ] Every IR-S requirement, at every priority, is met and every required Selkies test passes in the pinned fixture image (SG2, SOW-REQ-029).
- [ ] `taketurn doctor --json` selects the right backend, reports exact capabilities, and exits 2 when critical probes fail; unsupported operations raise typed errors (SG2, SOW-REQ-031).
- [ ] The 2048 game, demo 1, and the autoplayer run on selkies-wayland, and their manifests record the backend (SOW-REQ-032).
- [ ] The Selkies CI job is green, and the Selkies guide, platform matrix, and security constraints ship in the 1.0 docs (SG2, SOW-REQ-033).

## Design Decisions

### [SOW-ADR-001] Implement both MCP and TTIC over one core

**Status**: Accepted
**Decision**: One instrumentation core, two thin adapters, selectable at launch.
**Rationale**: Identical results through both providers is the strongest evidence of provider normalization, and the shared core keeps the game code small. Real apps normally need only one.

### [SOW-ADR-002] No gameplay tools in instrumentation

**Status**: Accepted
**Decision**: Instrumentation sets up and reads state; arrow keys, undo, and Escape go through TakeTurn physical input only.
**Rationale**: Physical user actions stay physical; this is what makes the clips credible.

### [SOW-ADR-003] Clips come from run packages; captions come from timelines

**Status**: Accepted
**Decision**: Game footage comes only from TakeTurn recordings. Captions are generated from the run timeline and results. Clip 07 may use ordinary screen capture because its subject is the run package files.
**Rationale**: Every claim in a clip can be checked against its run package.

### [SOW-ADR-004] The harness owns the game's lifecycle

**Status**: Accepted
**Decision**: Python fixtures in the harness build, launch, and stop the game.
**Rationale**: Matches TakeTurn's contract and shows viewers the intended pattern.

### [SOW-ADR-005] Autoplayer reads state semantically, not from pixels

**Status**: Accepted
**Decision**: State comes from `get_state` over instrumentation; moves go in as physical keys.
**Rationale**: The split TakeTurn is designed around — semantic state in, physical behaviour out. A pixel-reading variant is an optional stretch outside this SOW.

### [SOW-ADR-006] Local rules model, verified against the game

**Status**: Accepted
**Decision**: Search runs on a local Python model; `simulate_move` is the oracle checked before and during every game.
**Rationale**: Fast search with a hard guarantee the autoplayer plays the actual game.

### [SOW-ADR-007] Animation export lives in TakeTurn: WebP for GitHub, MP4 for X

**Status**: Accepted
**Decision**: Animation export ships in TakeTurn 1.0 as part of run playback. Every demo's shareable results come from it: animated WebP for GitHub README and H.264 MP4 for X.
**Rationale**: Pillow writes animated WebP natively with per-frame timing; GitHub renders it inline; one pipeline keeps every demo consistent.

### [SOW-ADR-008] Selkies backend ships in 1.0 under the expansion request's authority

**Status**: Accepted
**Decision**: Build the backend as a parallel track, keep `expansion_request.md` authoritative for its behaviour, and pass its API additions through the 1.0 audit.
**Rationale**: Shipping with 1.0 avoids an immediate 1.1 API change and keeps one authoritative source.

## Risk Assessment

- Risk: MCP Python SDK v2 auto-negotiates older revisions, hiding a TakeTurn client fallback bug. Likelihood: Medium. Impact: High. Mitigation: Spike 3 and provider tests assert negotiated revision `2026-07-28` on every call.
- Risk: The game's GUI stack does not allow clean main-thread queueing. Likelihood: Low. Impact: High. Mitigation: Spike 4 proves marshalling; fallback is a per-frame poll of a thread-safe queue.
- Risk: Linux recording limited under Wayland or CI. Likelihood: Medium. Impact: Medium. Mitigation: record clips on X11 desktop sessions; use timestamped frames where video is unavailable.
- Risk: The twist defeats the autoplayer heuristic and score targets fail. Likelihood: Medium. Impact: High. Mitigation: twist-aware heuristic term from `get_rules`, verified by `simulate_move`; targets revisited after first benchmark per SOW-OQ-006.
- Risk: Release cleanup squeezed to the end. Likelihood: High. Impact: High. Mitigation: Phase 9 runs in parallel from Phase 2; API audit completes before demos build on the API.
- Risk: Selkies labwc IPC undiscoverable, leaving one maximized window with no per-window geometry. Likelihood: Medium. Impact: High. Mitigation: layered window sources from the expansion request; multi-window demos run on Windows/X11; limits documented in the platform matrix.
- Risk: Base image breaking changes without release notes. Likelihood: Medium. Impact: High. Mitigation: pin by digest; every bump must pass doctor and the Selkies CI job before adoption.
## Open Questions & Assumptions

| ID | Question | Status |
| --- | --- | --- |
| SOW-OQ-001 | Which language and GUI stack was the 2048 game built in? | ASSUMED |
| SOW-OQ-002 | If the game's language has no `2026-07-28` MCP SDK, may the MCP server run as a small companion process? | ASSUMED |
| SOW-OQ-003 | Target clip resolution, frame rate, and file format for publication? | ASSUMED |
| SOW-OQ-004 | Should presentation cuts include narration or music? | RESOLVED |
| SOW-OQ-005 | Which platform's footage is the primary set? | ASSUMED |
| SOW-OQ-006 | What score targets must the autoplayer meet on the 20-seed benchmark? | ASSUMED |
| SOW-OQ-007 | Should the autoplayer keep playing after reaching 2048, or stop at a target tile? | ASSUMED |
| SOW-OQ-008 | Should the WebP assembler ship inside TakeTurn 1.0 rather than living only in demos/_shared? | ASSUMED |
| SOW-OQ-009 | Which license does TakeTurn 1.0 ship under, and is the PyPI name taketurn secured? | ASSUMED |
| SOW-OQ-010 | Which demos from the candidate list make the final gallery, and which third-party apps are acceptable? | ASSUMED |
| SOW-OQ-011 | Does Favur drive one app per Selkies container run, or several sessions per container? | ASSUMED |
| SOW-OQ-012 | Must Selkies S2 and S3 land in 1.0, or may they follow in 1.1? | ASSUMED |
| SOW-OQ-013 | Who raises the upstream requests for pixelflux held-input actions and headless capture? | ASSUMED |

### Resolved

#### [SOW-OQ-001] Game language and stack

**Status**: ASSUMED
**Question**: Which language and GUI stack was the 2048 game built in?
**Impact**: Determines the instrumentation SDK and threading approach.
**Resolution**: The game is Python with pygame; Spike 1 identifies the GUI stack and integration map.
**Acknowledged**: yes

#### [SOW-OQ-002] MCP companion process fallback

**Status**: ASSUMED
**Question**: If the game's language has no `2026-07-28` MCP SDK, may the MCP server run as a small companion process?
**Impact**: Only matters if no native SDK exists; affects packaging.
**Resolution**: Not needed: the game is Python and MCP Python SDK v2 supports `2026-07-28` over Streamable HTTP (verified in Spike 3).
**Acknowledged**: yes

#### [SOW-OQ-003] Clip publication format

**Status**: ASSUMED
**Question**: Target clip resolution, frame rate, and file format for publication?
**Impact**: Determines the animation export presets and size budgets.
**Resolution**: TakeTurn animation export per SOW-ADR-007: animated WebP for GitHub (github max 5 MB, social max 15 MB) and H.264 MP4 for X (x preset).
**Acknowledged**: yes

#### [SOW-OQ-004] Narration and music in cuts

**Status**: RESOLVED
**Question**: Should presentation cuts include narration or music?
**Impact**: Determines clip production workload and accessibility approach.
**Resolution**: Captions only, no audio: every presentation cut carries timeline-derived caption strips and holds no narration or music track, per the project default. Cuts remain understandable with no sound.

#### [SOW-OQ-005] Primary footage platform

**Status**: ASSUMED
**Question**: Which platform's footage is the primary set?
**Impact**: Determines where clips are recorded and what manifests record.
**Resolution**: Publication targets are the GitHub README (WebP) and X (MP4); footage is captured on Windows by default, with Linux X11 and Selkies Wayland runs per the diversity rules, each manifest recording its backend.
**Acknowledged**: yes

#### [SOW-OQ-006] Autoplayer score targets

**Status**: ASSUMED
**Question**: What score targets must the autoplayer meet on the 20-seed benchmark?
**Impact**: Gates Phase 5B exit and the benchmark acceptance criterion.
**Resolution**: Keep the stated default: 2048 tile in at least 90% of games and 4096 in at least 50% of the 20-seed benchmark, revisited after the first benchmark because the twist may change difficulty. Depth-limited expectimax with a twist-aware heuristic makes these staged targets achievable.
**Provenance**: interpretation
**Disposition**: provisional
**Source Text**: "What score targets must the autoplayer meet on the 20-seed benchmark? OPEN — default: 2048 tile in at least 90% of games and 4096 in at least 50%, revisited after the first benchmark because the twist may change difficulty"
**Acknowledged**: yes

#### [SOW-OQ-007] Play past 2048

**Status**: ASSUMED
**Question**: Should the autoplayer keep playing after reaching 2048, or stop at a target tile?
**Impact**: Determines input-loop termination and benchmark max-tile reporting.
**Resolution**: Play until no moves remain (game-over); benchmark reports 2048/4096/8192 shares.
**Acknowledged**: yes

#### [SOW-OQ-008] WebP assembler location

**Status**: ASSUMED
**Question**: Should the WebP assembler ship inside TakeTurn 1.0 rather than living only in demos/_shared?
**Impact**: Determines whether animation export is a product feature.
**Resolution**: Yes: animation export ships in TakeTurn 1.0 as part of run playback per SOW-ADR-007 and SOW-REQ-034.
**Acknowledged**: yes

#### [SOW-OQ-009] License and PyPI name

**Status**: ASSUMED
**Question**: Which license does TakeTurn 1.0 ship under, and is the PyPI name taketurn secured?
**Impact**: Gates release readiness and packaging metadata.
**Resolution**: MIT License; the PyPI name `taketurn` must still be reserved by the owner before release.
**Acknowledged**: yes

#### [SOW-OQ-010] Final demo list

**Status**: ASSUMED
**Question**: Which demos from the candidate list make the final gallery, and which third-party apps are acceptable to show?
**Impact**: Gates Phase 8 scope and the diversity-rules acceptance criteria.
**Resolution**: Developers propose the final ten or more from the candidate list at the start of Phase 8 subject to the diversity rules; the owner approves, including which third-party apps are acceptable to show.
**Provenance**: interpretation
**Disposition**: provisional
**Source Text**: "Which demos from the candidate list make the final gallery, and which third-party apps are acceptable to show? OPEN — developers propose at the start of Phase 8; owner approves"
**Acknowledged**: yes

#### [SOW-OQ-011] Selkies session density

**Status**: ASSUMED
**Question**: Does Favur drive one app per Selkies container run, or several sessions per container?
**Impact**: Determines concurrency design and demo manifests on Selkies.
**Resolution**: Several sessions per container are supported; instrumentation and observation run concurrently while physical input serializes through the host-wide lock; per-window geometry depends on labwc IPC; audio and video are desktop-wide.
**Acknowledged**: yes

#### [SOW-OQ-012] Selkies S2/S3 deferral

**Status**: ASSUMED
**Question**: Must Selkies S2 (video tap, audio) and S3 (accessibility trees) land in 1.0, or may they follow in 1.1?
**Impact**: Determines 1.0 scope and Phase 9 exit.
**Resolution**: All Selkies features FR-1 to FR-6 ship in 1.0; nothing is deferred.
**Acknowledged**: yes

#### [SOW-OQ-013] Upstream pixelflux requests

**Status**: ASSUMED
**Question**: Who raises the upstream requests for pixelflux held-input actions and headless capture?
**Impact**: Determines whether TakeTurn patches upstream or works within existing interfaces.
**Resolution**: Avoid upstream changes; work within existing pixelflux and labwc interfaces with typed capability errors; a pixelflux PR is a last resort only when a 1.0 requirement is otherwise impossible and only with owner approval.
**Acknowledged**: yes

## Target Platform and Deliverables

- **Target Platform**: windows
- **Deliverable**: demos/2048game/taketurn-demo/clips/MANIFEST.md
- **Deliverable**: demos/2048game/taketurn-demo/docs/integration-guide.md
- **Deliverable**: demos/2048game/taketurn-demo/docs/findings.md
- **Deliverable**: demos/2048game/taketurn-demo/autoplayer/replays/README.md
- **Note**: placeholder file; Phase 5B owns replay content <seed>-<run_id>.webp; tracked by TD-004.
- **Install**: poetry install
- **Test**: poetry run pytest tests/

## Appendices

Demonstration Clip Catalogue: clips 01 black-box play, 02 semantic setup over TTIC, 03 same scenario over MCP, 04 achievement unlock, 05 twist in action, 06 undo and game-over, 07 run package tour, 08 regression catches a bug, 09 replay and drift detection, 10 concurrency and safe cleanup, 11 autoplayer full game, 12 autoplayer vs random head to head; each 30-90 s (clip 11 up to 3 minutes) with raw plus cut plus manifest entry. Demo Gallery candidate demos 1-16 per spec.md with diversity rules: at least 10 demos, at most 7 2048-based, at least one each of browser TTIC, real third-party MCP, fully uninstrumented app, at least two concurrent multi-session demos, at least two on Selkies Wayland (one 2048-based) and one on Linux X11, every demo 10-60 s readable at 600 px wide with no sound. Development Environment: single Windows 10/11 host with Docker Desktop WSL2 backend; `tt-wayland` (`PIXELFLUX_WAYLAND=true`, port 3001) and `tt-x11` (`PIXELFLUX_WAYLAND=false`, port 3011) containers from `ghcr.io/linuxserver/baseimage-selkies:ubunturesolute` pinned by digest; repo bind-mounted at `/workspace`, storage at `/config/.taketurn`, user `abc`, Python 3.13 via uv, LF line endings, poetry lock hygiene.

## Document Control

| Version | Date | Change |
| --- | --- | --- |
| 1.0 | 2026-10-11 | Initial SOW derived from spec.md; all 13 register items resolved (1 RESOLVED, 12 ASSUMED acknowledged, 2 interpretation rows provisional); ADRs 001-008 carried decided. |
