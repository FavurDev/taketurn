# Statement of Work — TakeTurn 1.0: Release, Selkies Wayland Backend, and Demonstrations

Oct 9, 2026 · @Charles

**Version:** 1.0 · **Status:** Draft for Review · **Companion to:** TakeTurn design reference v1.4, 2048 SOW v4.0

> You are extending an existing, completed 2048 game with full TakeTurn integration and producing a set of recorded demonstration clips. You are tasked with completing this Statement of Work **fully and completely**. While working, keep these key facts in mind:
>
> - The 2048 game is **already complete** and lives in `./demos/2048game`. It was built from the 2048 SOW v4.0 in a target language you must identify from its source. Do not rewrite it, re-skin it, or change its gameplay.
> - TakeTurn is **already complete**. You have the entire TakeTurn repository, docs, protocol specs, and examples. Use them as the authority — do not code against remembered interfaces.
> - The game must **never import, link, or embed TakeTurn**. All instrumentation is out-of-process, implemented natively in the game's own language.
> - Integrate **both** instrumentation paths: a real MCP `2026-07-28` server and a TTIC bridge, sharing one in-game instrumentation core.
> - Physical play stays physical. Arrow keys, undo, and Escape are always delivered through TakeTurn's window input — never through an instrumentation tool.
> - Every clip must come from a real TakeTurn run package. No staged, hand-played, or simulated footage.
> - If TakeTurn misbehaves, record it as a finding. Never hide a TakeTurn defect with a workaround that misrepresents its capabilities.
> - **Verify your own work** — run every demo script, inspect every run package, watch every clip.
> - Maintain a calm and professional demeanor.

## Overview

This project turns the finished Favur 2048 game into the flagship public demonstration of TakeTurn ahead of its release. The developers instrument the game with an MCP server and a TTIC bridge, write Python demo scripts that drive the real game window through TakeTurn, generate and run regression tests, and capture a catalogue of recorded clips.

The clips must show, convincingly and truthfully, every headline TakeTurn capability: black-box control, semantic instrumentation over both providers, deterministic captured interactions, run packages, replay with drift detection, regression-test generation that catches a real bug, concurrency, and safe cleanup. 2048 suits this well: its state is small and inspectable, moves are discrete, and the game's creative twist and achievements give visible, assertable events.

The audience is developers evaluating TakeTurn for their own games, editors, and desktop apps. Success means a viewer can watch a 30–90 second clip, see exactly what the script did, and see proof that it worked.

The project also delivers a **TakeTurn-driven autoplayer**: a Python script that plays complete games of 2048 through the real window, reading state over instrumentation, choosing each move with a search algorithm, pressing real arrow keys, and pushing for the highest score it can reach. It is the clearest proof that TakeTurn supports closed-loop, decide-as-you-go automation, not just scripted replays.

Finally, this project takes TakeTurn from **0.1 to a release-ready 1.0**. A large share of the effort goes into cleaning and organizing the repository, and into a gallery of at least ten fully working demos, each with an animated WebP result fit for the GitHub README and social posts. The 2048 integration is the flagship demo, not the only one.

Alongside the release work, TakeTurn gains a **`selkies-wayland` platform backend** so Favur's cloud runtime can drive, observe, and record applications on the Wayland desktop of the LinuxServer.io Selkies base image, as specified in the *taketurn Expansion Request: Selkies Wayland Backend (Final)*. It is the one new runtime capability in scope for 1.0, and the 2048 game and demos double as its showcase.

## Goals

- **SG1**: Make the TakeTurn repository release-ready and mark the package `1.0.0`: clean structure, audited public API, complete docs, verified packaging, and green CI on Windows, Linux X11, and Selkies Wayland.
- **SG2**: Deliver the complete `selkies-wayland` backend in 1.0 — all six features FR-1 to FR-6 from the Selkies expansion request — working within existing pixelflux and labwc interfaces, with typed capability errors where parity is impossible and no change to the existing public API.
- **SG3**: Instrument the 2048 game natively, in its own language, with a shared instrumentation core exposed through both a real MCP `2026-07-28` server and a TTIC v1 bridge — with zero dependency on TakeTurn.
- **SG4**: Build Python demo scripts that exercise every headline TakeTurn capability against the real game window using only TakeTurn's public API.
- **SG5**: Generate TakeTurn regression tests for the game that pass on the shipped build and fail on a deliberately broken build.
- **SG6**: Deliver an autoplayer that plays full games through TakeTurn — semantic state in, physical arrow keys out — and measurably maximizes score over a fixed benchmark of seeded games.
- **SG7**: Produce a catalogue of recorded clips, each sourced from a real TakeTurn run package, with a manifest tying every clip to its script, run ID, and evidence.
- **SG8**: Ship at least ten fully functional, individually runnable demos, each producing a polished animated WebP suitable for the README and social media.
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
| SOW-REQ-011 | The clip catalogue covers every scenario listed in the Demonstration Clip Catalogue. | High |
| SOW-REQ-012 | Generated pytest regression tests pass on the shipped build and fail with retained artifacts on a deliberately regressed build. | Critical |
| SOW-REQ-013 | Demo and test runs execute on Windows and Linux (TakeTurn's v1 platforms); macOS is out of scope for this demo. | High |
| SOW-REQ-014 | No secrets (TTIC tokens, MCP headers) appear in run packages, clips, logs, generated tests, or committed files. | Critical |
| SOW-REQ-015 | The game's existing test suite, CI, and packaging remain green and unchanged in behaviour, with new instrumentation-core tests added. | High |
| SOW-REQ-016 | A findings report records every TakeTurn defect, gap, or point of friction found, with reproduction steps and run IDs. | High |
| SOW-REQ-017 | An autoplayer script plays complete games from reset to game-over through TakeTurn's public API, sending every move as a physical arrow key to the real window. | Critical |
| SOW-REQ-018 | The instrumentation core adds read-only simulate\_move and get\_rules tools, exposed through both MCP and TTIC; neither changes game state. | Critical |
| SOW-REQ-019 | The autoplayer's rules model, including the twist, is verified against simulate\_move before and throughout every game; any mismatch halts the run with a diagnostic. | Critical |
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

- TakeTurn SOW (`sow.md`) and design reference v1.4 — authoritative for TakeTurn behaviour. The Selkies Wayland backend expansion request (expansion\_request.md, Final, Sep 24 2026) is authoritative for the selkies-wayland backend.
- TakeTurn protocol docs: `protocol/ttic-v1.md`, `protocol/ttic-v1.schema.json`, `protocol/mcp-support.md`.
- TakeTurn examples (`examples/`) and the seven TTIC reference fixtures — the pattern to follow for the in-game bridge.
- TakeTurn discovery reports under `docs/discovery/` — especially Windows/Linux platform limits, native threading, and MCP `2026-07-28`.
- 2048 SOW v4.0 — authoritative for game behaviour, window title (`Favur 2048`), 700×800 non-resizable window, and controls.
- The 2048 project source, README, tests, and CI in `./demos/2048game`.
- MCP specification `2026-07-28` and the official MCP SDK for the game's language.
- Favur testing architecture guide: `memory-bank/guides/unit-integration-testing.md`.

## Working Agreement

This is a brownfield integration into a finished game, delivered as a demonstration of a finished library. The game's gameplay, visuals, twist, achievements, and controls are frozen; changes are limited to adding the instrumentation core, the two protocol adapters, a development/test launch configuration, and their tests. The game remains fully playable and packageable with instrumentation off.

Instrumentation is implemented natively in the game's own language using that ecosystem's ordinary WebSocket, JSON, and MCP SDK facilities. TakeTurn is never a game dependency. Because the game and the demo harness are both Python, they use separate environments: the game's own (with mcp and a WebSocket library) and the harness's (with taketurn). A test asserts that taketurn cannot be imported from the game's environment. Demo scripts, generated tests, and clip tooling are Python and live in a separate demo harness inside `./demos/2048game/taketurn-demo/`, which declares `taketurn` as its own dependency.

TakeTurn is a black box from this project's point of view. Developers use its public API and documented CLI only. If TakeTurn needs a change, it is logged in the findings report and raised with the TakeTurn maintainers; demo scripts must not reach into private modules, monkey-patch internals, or fake output to get around it.

Clips must be honest. Footage comes from TakeTurn run packages. Captions and overlays may be added in a presentation cut, but they must be generated from the run package's timeline and results, never written by hand to claim something that did not happen. Raw run-package recordings are always kept alongside presentation cuts.

Out of scope: changing gameplay or the twist, new achievements, macOS demo runs, OCR or visual-judgement features, MCP Tasks, legacy MCP revisions, remote (non-loopback) instrumentation, and any network access beyond loopback. Building new TakeTurn runtime features is out of scope, with two exceptions: the selkies-wayland backend defined in the Selkies expansion request, and animation export as part of run playback (SOW-ADR-007). Reporting gaps is in scope. Cleaning, reorganizing, documenting, and packaging the TakeTurn repository for its 1.0 release is in scope and is a major part of this work.

## Development Environment

All development runs on **one Windows 10/11 host** with Docker Desktop on its WSL2 backend. Windows itself is the native target for the Windows backend and Direct3D work. Linux runs as two containers built from one image, the LinuxServer.io Selkies base image (`ghcr.io/linuxserver/baseimage-selkies:ubunturesolute`, pinned by digest):

| Container | Mode | Desktop in browser | Backend under test |
| --- | --- | --- | --- |
| `tt-wayland` | `PIXELFLUX_WAYLAND=true` (Smithay + labwc, Computer Use API on container-internal port 5000) | `https://localhost:3001` | `selkies-wayland` |
| `tt-x11` | `PIXELFLUX_WAYLAND=false` (patched Xvfb + Openbox) | `https://localhost:3011` | X11 (`selkies-x11`) |

The development image, `compose.yaml`, and setup notes live in `ci/selkies/dev/`, and share a Dockerfile base with the CI fixture image in `ci/selkies/`. Rules:

- **Host requirements.** x86\_64 CPU with AVX2 (otherwise Wayland mode silently falls back to X11); at least 32 GB RAM with 16 GB and 8 CPUs given to WSL2 via `.wslconfig`; virtualization enabled in firmware (nested virtualization if the host is itself a VM).
- **Co-location.** TakeTurn, the app under test, and the tests run inside the container as user `abc` via `docker exec -u abc`. The repository is bind-mounted at `/workspace`; `storage_root` is `/config/.taketurn`.
- **Exposure.** Only the Selkies web port is published, bound to `127.0.0.1`. The Computer Use port (5000), recording socket, and instrumentation listeners are never published.
- **Line endings.** `.gitattributes` enforces LF for shell scripts, Dockerfiles, and Python, so a Windows checkout works inside Linux containers.
- **Do not use WSLg as an X11 target.** Its X11 runs on XWayland and does not validate the X11 backend.
- **Real-X11 validation pass.** Containers use Xvfb, not a physical display. Before 1.0, the X11 suite and the X11 demos also run once on a Linux VM (Hyper-V or VirtualBox on the same host is acceptable) with a real X11 desktop session, and `docs/platforms.md` states both validation environments.
- **Keep TakeTurn out of the image's Python.** The base image runs Selkies from its own virtualenv at `/lsiopy` and sets `VIRTUAL_ENV` to it, so Poetry will install into it unless told otherwise. Each container's `abc` shell unsets `VIRTUAL_ENV`, puts `~/.local/bin` on `PATH`, and sets `POETRY_VIRTUALENVS_IN_PROJECT=false`, so Linux virtualenvs live under `/config` and never overwrite the Windows `.venv` in the shared checkout. Python 3.13 is installed per container with `uv`.
- **Lock file hygiene.** `poetry.lock` must match `pyproject.toml` at all times; CI fails on a stale lock (`poetry check --lock`). The lock was found stale during environment setup and is regenerated once and committed.

## Pre-Implementation Research

Before building the full integration, complete a discovery pass and prove the riskiest pieces. Record each outcome in `taketurn-demo/docs/discovery.md`.

**Spike 1 — Game inventory.** The game is Python. Identify its GUI/windowing stack, event loop, main-thread model, test command, CI, and packaging. Locate the core-model entry points the instrumentation core will call (board, rules, score, history, achievements, twist, RNG injection, high-score path). Record the committed twist and the full achievement list from the game's README. Outcome: a one-page integration map.

**Spike 2 — Black-box attach.** Launch the unmodified game, attach a TakeTurn session by title `Favur 2048`, send arrow keys, and take a screenshot and a short recording on Windows and on Linux. Confirm DPI/client-area handling and that focus-verified keyboard input reaches the game. Outcome: first black-box run package per platform.

**Spike 3 — MCP SDK.** Confirm that the official MCP SDK for the game's language supports `2026-07-28` and Streamable HTTP, and that TakeTurn's MCP provider connects to a minimal server built with it without falling back to an older revision. Outcome: a working hello-world tool call from TakeTurn, or a documented blocker (see SOW-OQ-002).

**Spike 4 — TTIC on the main thread.** Build a minimal TTIC bridge in the game's language, following the matching TakeTurn reference fixture. Prove registration, one `tools/call` marshalled onto the game's main thread, bounded timeout, and clean detach. Outcome: verified round trip with the game window still responsive.

**Spike 5 — Recording quality.** Record a 20-second run at the game's native resolution on each platform. Check frame rate, colour, toast and particle visibility, and file size. Decide whether presentation cuts need frame interpolation or cropping. Outcome: recording settings locked.

**Spike 6 — Per-move screenshots and WebP assembly.** The autoplayer decides each move after seeing the last, so it runs in TakeTurn's immediate mode inside a recorded run rather than as one queued interaction. Confirm that a 1,000-move game taking a screenshot every move produces a coherent run package without unbounded memory growth, and measure screenshot latency and disk use per move. Then, using Pillow, assemble a 1,000-frame test WebP, and confirm it meets the quality, length, and 15 MB size targets in the Autoplayer section. Outcome: screenshot pattern and WebP settings locked.

## Project Structure

```text
demos/2048game/
├── <existing game source, tests, CI, packaging>      # unchanged gameplay
├── src/…/instrumentation/                           # added, in the game's language
│   ├── core          # tool + resource definitions over the core model
│   ├── dispatcher    # main-thread marshalling, timeouts, size bounds
│   ├── mcp_server    # MCP 2026-07-28 adapter (Streamable HTTP, stdio if clean)
│   ├── ttic_bridge   # TTIC v1 outbound WebSocket adapter
│   └── config        # dev/test enablement, loopback-only defaults
├── tests/…/instrumentation/                         # added, headless
└── taketurn-demo/                                   # Python harness; depends on taketurn
    ├── pyproject.toml
    ├── README.md
    ├── docs/
    │   ├── discovery.md
    │   ├── integration-guide.md
    │   └── findings.md
    ├── harness/          # launch/build fixtures, shared helpers (public API only)
    ├── scripts/          # one script per clip: clip_01_*.py … clip_NN_*.py
    ├── tests/
    │   ├── generated/    # pytest produced by turn.regression.generate_pytest
    │   └── harness/      # tests for the harness itself
    ├── regressions/      # patch files that introduce deliberate bugs
    ├── clips/
    │   ├── raw/          # copied from run packages, untouched
    │   ├── cuts/         # presentation cuts with timeline-derived captions
    │   └── MANIFEST.md
    └── .taketurn/        # storage_root (git-ignored)
```

Exact paths inside the game follow its language's idiomatic layout; the responsibilities and the separation above are what matter.

The autoplayer adds `taketurn-demo/autoplayer/` with `engine/` (rules model, search, heuristics — no TakeTurn import), `player.py` (the TakeTurn input loop), `bench.py`, `results/`, and its own tests under `taketurn-demo/tests/autoplayer/`.

## Implementation Details

### Instrumentation core (in the game)

A single module defines every tool and resource once, calls the existing core model, and returns bounded JSON. It holds no protocol code. Tool names and schemas below are the required baseline; the twist and achievement payloads adapt to whatever the game actually implements.

| Tool / resource | Purpose | Result (structured) |
| --- | --- | --- |
| `get_state` | Read current semantic state | `board` (4×4 ints), `score`, `high_score`, `move_count`, `history_depth`, `game_over`, `achievements_unlocked`, `twist` (game-defined object) |
| `reset` | New game with a fixed seed | `{seed, state}` |
| `load_board` | Set an exact board and score for a scenario | `{state}`; rejects non-4×4 or invalid values |
| `set_seed` | Reseed the spawn RNG without resetting | `{seed}` |
| `list_achievements` | All achievements with name, description, unlocked flag | `{achievements: [...]}` |
| `set_high_score_path` | Point persistence at a sandbox file for tests | `{path}` |
| `get_ready` | Report that a frame has rendered since the last state change | `{ready, frame}` |
| `game://state` resource | Same payload as `get_state` | JSON |
| `game://achievements` resource | Same payload as `list_achievements` | JSON |

The core deliberately has **no** move, undo, or quit tool (SOW-REQ-007). Any scenario setup that needs the twist in a particular state uses `load_board` plus twist fields documented in the integration guide.

### Dispatcher

Queues every call onto the game's main/UI thread, runs it between frames, and returns the result to the calling adapter. It enforces a per-call timeout (default 2 s) and a maximum result size (default 64 KiB). A call that arrives after game-over or during shutdown returns a structured error, never a crash.

### MCP server adapter

Built with the official MCP Python SDK, `mcp` v2 (`>=2.0,<3`, exact version pinned in the game's lock file), whose stable v2.0.0 release supports the `2026-07-28` revision over Streamable HTTP and stdio. The server uses the SDK's `MCPServer`, listens on `127.0.0.1` on a port from configuration (default: random, printed to stdout as one machine-readable line), and exposes the core's tools and resources with `structuredContent`. It advertises nothing else — no prompts, sampling, logging, Tasks, or subscriptions. Enabled only by an explicit flag such as `--mcp` or `FAVUR2048_MCP=1`.

Two SDK behaviours need care. v2 also answers clients on older protocol revisions automatically; that is fine for the game, but Spike 3 and the provider tests must prove TakeTurn's client negotiates `2026-07-28` and never falls back. v2 also turns OpenTelemetry tracing on by default; no exporter is configured, so no telemetry leaves the machine.

### TTIC bridge adapter

Activated only when `TAKETURN_ENABLED=1`. Reads `TAKETURN_WS_URL`, `TAKETURN_TOKEN`, `TAKETURN_SESSION_ID`, and `TAKETURN_PROTOCOL`, connects outbound, sends `taketurn/register`, and serves the core's tools and resources. Never logs the token. Reconnects once on transient disconnect within TakeTurn's configured limits, then gives up quietly and keeps the game running.

### Demo harness (Python)

The harness owns SUT lifecycle — TakeTurn never starts or kills the game. It provides fixtures to build the game once, launch it with or without instrumentation, read the MCP port line, and tear down. It creates a `TakeTurn(storage_root=".taketurn")` runtime, attaches by title `Favur 2048`, registers the MCP connection with `turn.mcp.connect(...)`, binds instruments with `turn.sessions.bind_instrument(...)`, and uses explicit `session_id` and `instrument_id` on every call. Demo scripts are thin: setup, a captured interaction, assertions, and a printed summary of the run ID and package path.

### Regression generation

Regression tests are produced by `turn.regression.generate_pytest(...)` from recorded runs with explicitly selected assertions, then committed to `taketurn-demo/tests/generated/`. They must not be hand-written imitations. Light hand edits (e.g. pointing at the harness launch fixture) are allowed and must be noted in the manifest.

### Deliberate regressions

`regressions/` holds small patches to the game that introduce realistic bugs for the regression clip, for example: a slide that merges a tile twice in one move, an undo that restores the board but not the score, or an achievement that never unlocks. Patches are applied to a throwaway copy of the build, never to the shipped source.

### Integration guide

`docs/integration-guide.md` walks an outside developer through the same work on their own app: the instrumentation core pattern, main-thread marshalling, both adapters, dev-only enablement, the harness pattern, and how to record and promote a regression. It uses the 2048 code as the worked example.

### Autoplayer

The autoplayer lives in `taketurn-demo/autoplayer/` and runs as `python -m autoplayer play --seed N`. It is a closed loop: **read state → decide → press a real key → confirm the result → repeat** until game-over. It uses only TakeTurn's public API and the game's instrumentation; it never imports game code.

**State retrieval.** Each turn the autoplayer reads `get_state` (board, score, move count, twist state, game-over) through the bound instrument. Two additions to the instrumentation core support it:

| Tool | Purpose | Result (structured) |
| --- | --- | --- |
| `simulate_move` | Read-only: apply a direction to the *current* board using the game's real rules and twist, without spawning or changing state | `{legal, board_after_slide, score_delta, merges, twist_after}` |
| `get_rules` | Static facts the planner needs: board size, spawn values and weights, twist parameters | `{size, spawns: [{value, weight}], twist: {…}}` |

Neither tool changes game state, so ADR-002 still holds.

**Rules model.** Search needs thousands of evaluations per move, which is too slow over the wire. The autoplayer therefore carries its own Python model of slide, merge, spawn, and twist rules, built from `get_rules`. Before every scored game it checks the model against `simulate_move` for all four directions on the live board; during the game it re-checks after every real move. Any mismatch stops the run with a diagnostic — the autoplayer must never play on rules it has wrong.

**Decision engine.** The baseline is depth-limited expectimax: player nodes try the four directions, chance nodes average over spawn positions and values weighted by `get_rules`. A heuristic scores leaf boards on empty cells, monotonic rows/columns, smoothness, merge potential, and max tile in a corner, plus any twist-specific term the developers justify. Search depth adapts to the number of empty cells to keep each decision under a configurable budget (default 250 ms). The engine is a pure module with no TakeTurn dependency so it can be unit-tested and benchmarked offline. Developers may substitute a stronger approach (e.g. n-tuple networks trained offline) if it beats expectimax on the benchmark and remains deterministic for a given seed.

**Input loop.** For each chosen direction the autoplayer:

1. Calls `turn.window.key_press(session_id=…, key=<arrow>)` — physical input only.
2. Waits for the game to settle using `get_ready`, with an `after_ms` floor long enough for the slide animation.
3. Reads `get_state` and confirms `move_count` advanced and the slid board matches its prediction (spawned tile aside).
4. On a mismatch — missed key, double-registration, focus loss — it stops, captures a screenshot, and exits non-zero. It never "corrects" the game through instrumentation.

**Fair-play rules for scored games.** Allowed: `reset` with the benchmark seed at game start, `get_state`, `simulate_move`, `get_rules`, `get_ready`. Not allowed once play begins: `load_board`, `set_seed`, undo, or any other state change. Undo may be offered as a separately labelled mode, but its scores are never mixed with fair-play results.

**Per-move screenshots, no video.** The autoplayer does not use TakeTurn video recording. After each confirmed move it calls `turn.observe.take_screenshot(session_id=…, label="move-NNNNN")` once the game reports `get_ready`, so every frame shows a settled board, never a mid-slide animation. It also takes one screenshot of the starting board after reset and one of the game-over screen. Screenshots land in the run's package with their timeline entries; the label, move number, direction, score, and max tile are written to a sidecar `frames.jsonl` so assembly needs nothing but the run package.

**Replay WebP.** When play stops — game-over, a halt on mismatch, or Ctrl+C — the autoplayer assembles the screenshots into one animated WebP at `autoplayer/replays/<seed>-<run_id>.webp`, plus a still poster frame (`.png`) of the final board. A halted game still gets a WebP, with a final caption card stating why it stopped. Assembly is a separate, pure module (`autoplayer/replay.py`) that also runs standalone: `python -m autoplayer replay <run_id>`.

The WebP must look polished in the GitHub README and on social media; for X, the same frames are also exported as MP4 with the x preset:

- **Resolution**: the game's native 700×800 client area, captured at 1:1. If the platform's DPI scaling produces a larger capture, downscale with a high-quality filter to 700×800; never upscale.
- **Quality**: lossy WebP at quality 85–90 with alpha off. Tile numbers and colours must be crisp, with no visible banding or blocking on tile edges, judged at 100% zoom.
- **Length**: target 30–60 seconds of playback. Each move frame starts at 120 ms; when a game is too long to fit, the assembler speeds up the mid-game frames (down to 40 ms, then dropping every other frame if still needed) while keeping the first 20 and last 30 moves at full 120 ms so the opening and the endgame stay readable.
- **Holds**: the start frame holds 1.5 s and the final frame holds 3 s.
- **Overlay**: a slim caption strip below the board, drawn programmatically, showing seed, move number, score, and max tile, taken from `frames.jsonl`. A small `TakeTurn` credit is allowed. Nothing is drawn that the run package does not support.
- **Size**: at most 15 MB; the assembler lowers quality in steps of 5 (not below 75), then frame rate, until it fits, and logs what it changed.
- **Loop**: plays once and holds on the final frame (loop count 1) by default; configurable.

Assembly calls TakeTurn's animation export (see Demo Gallery → Animation export) with the run's screenshots, the caption text from `frames.jsonl`, and the pacing above, producing the WebP for GitHub and an MP4 with the `x` preset for X. The settings used are recorded in the sidecar `replay.json`.

**Benchmark.** `python -m autoplayer bench` plays a fixed set of 20 seeds (default 1–20) and writes `autoplayer/results/<date>.json` and a summary table: per seed — final score, max tile, moves, achievements unlocked, mean decision time; overall — median and best score, and the share of games that reached 2048, 4096, and 8192. It also runs a **random-legal-move baseline** over the same seeds for comparison. Results include the TakeTurn version, game build hash, engine version, and search settings so they are reproducible.

## Demonstration Clip Catalogue

Twelve clips are required, each produced by its own script in `scripts/`, 30–90 seconds in its presentation cut (clip 11 up to 3 minutes). Each clip proves one capability and ends on visible evidence: the game window, plus a timeline-derived caption or results panel showing what was asserted.

| # | Clip | What the script does | What the viewer must see |
| --- | --- | --- | --- |
| 01 | Black-box play | Launches the game with instrumentation **off**, attaches by title, plays a fixed arrow-key sequence, takes checkpoint screenshots. | Tiles moving under TakeTurn's control with no game cooperation at all. |
| 02 | Semantic setup over TTIC | `reset` with a seed, `load_board` to a near-merge position, physical arrow key, `get_state`. | A staged board, one physical keypress, the merge, and a caption with the asserted board and score. |
| 03 | Same scenario over MCP | Clip 02 run through the MCP provider instead. | Identical footage and identical normalized results; a side-by-side of the two results panels. |
| 04 | Achievement unlock | Stages a board one move away from an achievement, plays the move, reads `list_achievements`. | The in-game toast appearing and the assertion that the named achievement unlocked. |
| 05 | Twist in action | Stages the twist's trigger condition, plays the moves that exercise it, reads twist state. | The twist visibly affecting play, backed by semantic state. |
| 06 | Undo and game-over | Plays several moves, presses undo, asserts exact prior board and score; then loads a near-full board and plays into game-over. | Undo restoring the board, then the game-over overlay with `game_over: true` asserted. |
| 07 | Run package tour | Opens the run package from clip 02 or 04: manifest, monotonic timeline, step results, screenshots, instrumentation records, video. | That every run leaves complete, inspectable evidence. Screen capture of the files is allowed here (see ADR-003). |
| 08 | Regression test catches a bug | Generates pytest from clip 04's run, runs it green, applies a regression patch, rebuilds, runs the same test red. | Green, then red, then the failure's run package and video showing exactly where it diverged. |
| 09 | Replay and drift detection | Replays a persisted sequence unchanged (passes), then replays against a build whose `load_board` schema changed. | A clean replay, then a schema-fingerprint drift diagnostic instead of a silent wrong call. |
| 10 | Concurrency and safe cleanup | Two game instances, two sessions (one TTIC, one MCP) playing in parallel; holds a key in one, cancels it mid-hold. | Both windows playing at once; the cancelled session releases its key and finalizes its package while the other finishes untouched and the game stays running. |
| 11 | Autoplayer: full game | Runs the autoplayer on a showcase seed from reset to game-over (its best benchmark seed). | Delivered as the game's replay WebP: every move of a complete game, opening and endgame at readable speed, mid-game accelerated, with the caption strip of seed, move, score, and max tile. |
| 12 | Autoplayer vs random, head to head | Two game instances, same seed, two concurrent sessions: one driven by the autoplayer, one by the random baseline. Closes on the benchmark summary. | A side-by-side WebP built from both sessions' per-move screenshots, aligned by move number, showing the random player stalling while the autoplayer climbs; then the 20-seed benchmark results. |

A short **sizzle reel** (60–120 seconds) stitched from the presentation cuts is optional but encouraged. It follows the same honesty rules.

Each clip's entry in `clips/MANIFEST.md` lists: clip number and title, script path and command, platform and OS version, game build hash, TakeTurn version, provider and protocol revision, run ID(s), paths to raw and cut files, input sequence, assertions and their results, and any hand edits made to generated tests.

## Demo Gallery

The repository ships **at least ten fully functional demos** under `demos/`, each producing an animated WebP that can go straight into the GitHub README and onto social media. The clip catalogue above defines the 2048 evidence set; the gallery is the public face of TakeTurn 1.0.

### What counts as a demo

Each demo is a directory `demos/NN-short-name/` containing:

- `README.md` — one-paragraph pitch, what TakeTurn capability it shows, prerequisites, the single run command, expected output, and runtime.
- `run.py` (plus any app or fixture it needs) — runs end to end with one command on a clean checkout after the documented setup, using only TakeTurn's public API.
- `result.webp` and `poster.png` — produced by the demo itself through TakeTurn's animation export, not screen-recorded or hand-assembled; plus result-x.mp4 for posting on X.
- `result.json` — run ID(s), TakeTurn version, platform, seed, and WebP settings, so the result can be regenerated.

A demo that only works on one supported OS says so in its README. A demo whose footage is staged through instrumentation (e.g. board-as-screen art) is labelled as staged in its README and caption.

### Animation export (TakeTurn feature)

Animated results are produced by a **new TakeTurn 1.0 feature that is part of run playback**: an animation export, proposed as `turn.runs.export_animation(...)` and `taketurn runs export` on the CLI, with final names set in the API audit. It builds an animation from a run package's existing image evidence — explicit screenshots and timed fallback frames — without re-capturing anything.

- **Inputs:** one or more run IDs; frame selection (all screenshots, by label, or by step range); per-frame durations or a pacing policy (fixed rate, or a target total length that keeps opening and closing frames at full duration); start and end holds; an optional caption strip from caller-supplied per-frame text or step metadata; and multi-run layouts (side by side, 2×2, n×n grid) aligned by step or label.
- **Outputs:** animated WebP (via Pillow) and MP4 (H.264 High profile, yuv420p, even dimensions, via ffmpeg with per-frame durations), plus a poster PNG and a sidecar JSON of settings and source frames. Exports go to the run package's `exports/` folder unless a destination is given, are recorded in the manifest, and never modify the original evidence.
- **Presets:** `github` — WebP, at most 5 MB, for the README gallery; `social` — WebP, at most 15 MB; `x` — MP4 scaled to fit 1280×1024, at most 60 fps and 140 s, target at most 15 MB, because X plays animated WebP only as a still image and caps animated GIFs at 350 frames. Each preset steps quality and frame rate down automatically to fit, and logs what it changed.
- **Dependencies:** Pillow under an optional extra (`taketurn[media]`); MP4 needs `ffmpeg` on `PATH`. Missing dependencies raise typed errors, never partial output.

Every demo produces its shareable results through this export. Demo-specific content, such as the autoplayer's caption text, is passed in as data.

### Candidate demos

Developers choose the final ten or more, subject to the diversity rules below and owner approval (SOW-OQ-010). Candidates:

| # | Demo | What it shows | Notes |
| --- | --- | --- | --- |
| 1 | 2048: semantic setup + physical play | MCP and TTIC instrumentation alongside real input | Flagship; from the clip catalogue |
| 2 | 2048: regression test catches a bug | Generated pytest, green then red | From the clip catalogue |
| 3 | 2048 autoplayer | Closed-loop play to a high score | Already specified |
| 4 | 2048 wall | 9–25 synchronized windows that break into chaos | Concurrency |
| 5 | Beat-matched 2048 | Moves landing on the beat of a track | Timing; audio added only in a separate MP4 for socials, WebP stays silent |
| 6 | What-if branching | One board, four directions, four futures in a 2×2 | Concurrency + setup |
| 7 | Tool-assisted speedrun | Fewest-moves path to the 2048 tile, found offline, played live | Seeded RNG + timing |
| 8 | Rewind | Long game undone back to the empty board with real undo keys | Physical input |
| 9 | Watch it think | Autoplayer replay with decision overlay | Run data |
| 10 | Board as a screen | 25-pixel flipbook: marquee, Game of Life | Staged art; labelled |
| 11 | Browser app over TTIC | A small web game or canvas app instrumented from JavaScript | TTIC in a browser |
| 12 | Third-party MCP app | A real desktop app with an existing MCP server, driven alongside physical input | Real MCP ecosystem |
| 13 | Black-box drawing | TakeTurn draws the TakeTurn logo in an uninstrumented paint program with mouse drags | No instrumentation at all |
| 14 | Seven languages | All seven TTIC reference fixtures on screen at once, each answering TakeTurn | Language-agnostic contract |
| 15 | Cloud desktop | TakeTurn driving GTK and Qt apps inside the Selkies container | selkies-wayland; shared seat |
| 16 | Accessibility X-ray | AT-SPI element bounds overlaid on a live app, then a click chosen from the tree | selkies-wayland FR-3; password fields shown redacted |

### Diversity rules

- At least 10 demos in total; no more than 7 may be 2048-based.
- At least one demo each for: TTIC in a browser, a real third-party MCP server, and a fully uninstrumented application.
- At least two demos run multiple sessions concurrently.
- At least two demos must be produced on the Selkies Wayland image (one of them 2048-based) and at least one on Linux X11; the rest default to Windows. Each demo's result.json records the backend it ran on.
- Every demo fits the README gallery: readable at 600 px wide, understandable with no sound and no narration, and 10–60 seconds long.

## Release Readiness and 1.0

A large amount of effort must go into making the TakeTurn repository release-ready. This is a first-class workstream with its own phase and acceptance criteria, not tidying at the end. Plan for it to take roughly a third of the total effort. The bar: a stranger landing on the GitHub page understands TakeTurn in 30 seconds, installs it in two minutes, and runs a demo in five.

### Version 1.0.0

- Bump the package from `0.1.x` to `1.0.0` everywhere it appears: `pyproject.toml`, `taketurn.__version__`, docs, CLI `--version`, and protocol docs that reference the package version. TTIC (v1) and run/sequence schema versions are independent and stay as they are.
- Write `CHANGELOG.md` in Keep a Changelog format with a 1.0.0 entry summarizing the release.
- Document the stability promise in `docs/versioning.md`: semantic versioning, what counts as public API, and how deprecations work.
- Prepare the release, but do not publish: tag, PyPI upload, and GitHub release are done by the owner.

### Public API audit

1.0 is a promise, so the surface must be deliberate:

- Every name exported from `taketurn` and its public subpackages is intentional, typed, and documented; everything else is private (underscore-prefixed modules or excluded from `__all__`).
- Remove dead code, unused parameters, stale `TODO`s, debug flags, and leftover spike scripts. Discovery reports stay, moved to `docs/discovery/`.
- Names, argument order, and error types are consistent across `sessions`, `window`, `observe`, `instrument`, `interactions`, `runs`, and `regression`.
- Any public API change made during the audit is listed in the changelog and in the findings report, with the reason.

### Repository organization

- One obvious layout: `src/taketurn/`, `tests/`, `docs/`, `protocol/`, `examples/` (small API snippets), `demos/` (the gallery), and `.github/`.
- No generated output, `.taketurn/` storage, large binaries, or secrets committed. Gallery WebPs live in each demo directory and stay within the size caps; the total committed media budget is 150 MB.
- `.gitignore`, `.gitattributes`, and editor-agnostic config are clean. Pre-commit hooks run formatting, linting, and type checks.

### Documentation

- `README.md` rewritten for launch: a hero WebP (the 2048 autoplayer or wall), a one-sentence pitch, a quickstart under 15 lines, a demo gallery grid linking each demo, supported platforms, and explicit non-goals.
- `docs/` covering: getting started, concepts (sessions, providers, interactions, run packages), API reference generated from docstrings, TTIC v1 protocol, MCP support matrix, instrumenting your app (from the 2048 integration guide), regression generation, troubleshooting, and FAQ.
- `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md` (token handling and how to report vulnerabilities), issue and PR templates, and an MIT `LICENSE` file (copyright holder and year confirmed by the owner) with third-party license notices. Dependencies must be MIT-compatible; the GPL-3.0 Selkies base image is used only to build test and development images, which are never published as TakeTurn artifacts.
- Every command in every doc is executed and verified before release.

### Packaging and CI

- `poetry build` produces a wheel and sdist that pass `twine check` and install and import in a clean Python 3.13 environment on Windows and Linux.
- Package metadata is complete: description, long description from README, classifiers, project URLs, Python requirement, and optional extras with clear lazy-import errors.
- CI runs lint, format check, mypy, unit, protocol, and integration suites on Windows and Linux; GUI suites run on the configured runners. A release workflow builds artifacts on tag and runs a TestPyPI dry run, without publishing to PyPI.
- The README badges reflect real CI status.

## Selkies Wayland Backend

TakeTurn gains a `selkies-wayland` platform backend for Favur's cloud runtime: a container built on the LinuxServer.io Selkies base image, where a headless Smithay compositor inside pixelflux owns the screen and labwc manages windows. **The expansion request `expansion_request.md` (Final, Sep 24 2026) is authoritative for this backend.** Its requirements IR-S-001 to IR-S-053, container configuration contract, wire reference, caveats, fixture image, required tests, and discovery probes all apply as written and are not restated here. This section covers how the backend fits into the rest of this SOW. Where the expansion request and the TakeTurn design reference disagree about the Selkies backend, the expansion request wins.

### Scope

| Feature | Delivers | Primary interface |
| --- | --- | --- |
| FR-1 Computer Use backend | Black-box input and screenshots on Wayland | pixelflux Computer Use HTTP API on `127.0.0.1:5000` |
| FR-2 Window identity | PID, geometry, and focus per window | labwc IPC (once discovered), wlr-foreign-toplevel, labwc window rules |
| FR-3 Accessibility trees | Optional structured observation with element bounds | AT-SPI via PyGObject |
| FR-4 Video evidence | Run video, or timed frames when no live capture exists | pixelflux recording tap + ffmpeg; Computer Use screenshots |
| FR-5 Audio evidence | Run audio and a sound/silence timeline | PulseAudio monitor via `parec` + ffmpeg |
| FR-6 Detection and diagnostics | Backend auto-selection, capability set, `taketurn doctor --json` | Local probes |

CPU-only. GPU acceleration, Pelorus's agent loop, driving the Selkies web client, and waiting on upstream changes are out of scope, as the expansion request states. Upstream changes are avoided: limits such as the missing independent key down/up are handled with typed capability errors inside TakeTurn, not by patching pixelflux or labwc. A pixelflux PR is a last resort, raised only if a 1.0 requirement is otherwise impossible, and only with the owner's prior approval (SOW-OQ-013).

### Phasing

The expansion request's own phases are followed in order and tracked as Phases S0–S3 below:

- **S0 Discovery** — every probe in the expansion request's discovery checklist, with golden files for the labwc IPC and Computer Use responses. The expansion request is updated with the answers before S1 continues.
- **S1 Drive and see** — FR-1, FR-2, FR-6, and the frame-fallback path of FR-4 (IR-S-033).
- **S2 Richer evidence** — FR-4 recording tap and FR-5 audio.
- **S3 Structured observation** — FR-3 accessibility trees.

All four phases, S0 to S3, are required for 1.0. Nothing in the Selkies backend is deferred to a later release (SOW-OQ-012).

**Known documentation discrepancies to settle first in S0.** The base image's README (checked October 2026) differs from the expansion request on three points. S0 must determine which is correct for the pinned image, test it, and update the expansion request:

- **Computer Use switch.** The README enables the API with `PIXELFLUX_CU=<port>`; the expansion request uses `SELKIES_COMPUTER_USE_BIND`. S0 confirms which variable works and, with `ss -ltnp`, that the server binds to `127.0.0.1` only.
- **Encoder name for the recording tap.** The README says the tap works only with the full-frame `x264enc` encoder; the expansion request specifies `h264enc`.
- **Recording requires a viewer.** The README confirms the tap needs an active client stream and stops when the stream is resized, so frame fallback is the normal unattended path (expansion caveat 8).

**Status (Oct 10 2026, base image index digest `sha256:e73f4ce644db0e9ba8deb33f03b559c880e3e3eec78046252a178c2ee3c2b6f6`).** Computer Use switch confirmed: `PIXELFLUX_CU=5000` starts the server, bound to `127.0.0.1:5000` and `[::1]:5000` only, and `cursor_position` returns `{"text":"X=…,Y=…"}`. In X11 mode the desktop is Xvfb on display `:1` with Openbox. The encoder and recording items remain open for S0.

### Fit with the 1.0 release

- **Public API.** Existing calls are unchanged; consumers keep calling `turn.window.*` and `turn.observe.*`. The additions — the accessibility-tree observation, the toolkit accessibility environment helper, `taketurn doctor --json`, backend and capability metadata, and `CapabilityUnsupported`/`EnvironmentUnsupported` errors — are proposals in the expansion request. They go through the 1.0 public API audit, get final names and types, and are listed in the changelog.
- **Platform claims.** Linux is documented as two backends, X11 and `selkies-wayland`, with the capability matrix from FR-6 (confirmed by validation) published in `docs/platforms.md` and summarized in the README. Notably, `selkies-wayland` has no independent key down/up — held keys must collapse into one `hold_key` span of at most 100 s — and no right/middle button holds.
- **Docs.** Add a Selkies guide: the container configuration contract, required image additions, running TakeTurn as `abc` with `storage_root` under `/config/.taketurn`, security constraints (Computer Use API and Pelorus never exposed), and the developer caveats.
- **CI.** Add the `selkies-backend` job from the expansion request: fixture image pinned by digest under `ci/selkies/`, `doctor` health wait, `pytest -m selkies`, and run packages uploaded as artifacts. It runs on every release and every base-image bump. A second matrix entry runs the same image with PIXELFLUX\_WAYLAND=false to cover the X11 backend, mirroring the local development containers. Discovery reports go to `docs/discovery/selkies-*.md`; golden files to `tests/selkies/golden/`.

### Fit with the 2048 integration and demos

The Selkies backend is also proven on the project's own showcase material, not only on its fixture apps.

- **2048 on Selkies.** The 2048 game, its instrumentation (MCP and TTIC over loopback inside the container), demo 1, and the autoplayer must run on `selkies-wayland`. 2048 needs only key presses, which map to the Computer Use `key` action, plus window-cropped screenshots. Its window is fixed at 700×800 and non-resizable, so the labwc maximize fallback may not apply cleanly; discovery must confirm how the window is placed and how its client rect is obtained. If labwc IPC is unavailable, use a targeted labwc rule that places the 2048 window at a known position, verified by screenshot.
- **Capability-limited clips.** Clips and demos that need a mid-hold cancel (clip 10), or several visible windows at once (the wall, what-if branching, head-to-head), run on Windows or X11 unless labwc IPC delivers per-window geometry on Selkies. Their manifests record the backend, and none may silently degrade.
- **Shared seat.** On Selkies every session shares one pointer and keyboard, so concurrent demos serialize input through the host-wide lock. Demos that run there say so in their README.
- **New demo candidates.** Two candidates are added to the gallery: a cloud-desktop demo of TakeTurn driving GTK and Qt apps inside the Selkies container, and an accessibility X-ray demo overlaying AT-SPI element bounds on a live app.

## Error Handling Strategy

Failure class (a) — instrumentation cannot start: if the MCP port is taken, the TTIC URL is unreachable, or registration is rejected, the game logs one clear line to stderr (no token) and **keeps running uninstrumented**. Instrumentation failure must never stop the game.

Failure class (b) — bad tool input: invalid arguments to `load_board`, `reset`, or any tool return a structured tool error describing the problem. Game state is unchanged.

Failure class (c) — main-thread stall: a call that is not serviced within the dispatcher timeout returns a timeout error to the adapter. The game is not blocked waiting on the network.

Failure class (d) — oversized or malformed messages: rejected by the adapter with a JSON-RPC error; the connection stays usable where the protocol allows.

Failure class (e) — demo script failure: scripts stop on the first error (TakeTurn's default `stop_on_error`), print the run ID and package path, and exit non-zero. The run package is kept; a failed run is never re-labelled as a success or used as a clip unless the clip is about that failure.

Failure class (f) — TakeTurn defect: log it in `docs/findings.md` with run ID, platform, and steps. If it blocks a clip, flag it immediately to the project owner rather than working around it silently.

## Testing Requirements

Sub-suite 1 — Instrumentation core (game language, headless): every tool's happy path and invalid-input path against the real core model with seeded RNG; result size bound; `get_state` matches the model exactly; no tool can move tiles, undo, or quit.

Sub-suite 2 — Adapter parity (game language, headless where possible): for each tool, the MCP adapter and the TTIC adapter return byte-identical `structuredContent` for the same call and seed.

Sub-suite 3 — Dev-only enablement: a default launch opens no listener and makes no outbound connection; MCP binds to loopback only; TTIC refuses a non-loopback URL unless explicitly configured otherwise.

Sub-suite 4 — Protocol conformance via TakeTurn: TakeTurn's own TTIC contract test vector passes against the game's bridge, and TakeTurn's MCP provider lists and calls every tool and reads every resource on the game's server with no revision fallback.

Sub-suite 5 — Harness tests (Python): launch/attach/teardown fixtures, MCP port parsing, manifest generation, and a check that no harness or script imports a private `taketurn` module.

Sub-suite 6 — Generated regression tests: pass on the shipped build on Windows and Linux; each regression patch makes at least one generated test fail with a retained run package.

Sub-suite 7 — Secret hygiene: a scan of run packages, clips' sidecar files, logs, and the repo finds no TTIC token or MCP credential.

Sub-suite 8 — Autoplayer engine (Python, headless, no TakeTurn): slide/merge/spawn/twist model against hand-worked boards; the model matches `simulate_move` on a recorded corpus of at least 1,000 boards captured from the real game; expectimax picks the obviously correct move on curated positions; decisions stay within the time budget; the same seed and settings always choose the same moves.

Sub-suite 9 — Autoplayer integration (GUI, marked): one short seeded game end to end on each platform; a forced key drop and a forced rules mismatch each halt the run with a diagnostic and a run package; a fair-play audit of the run's instrumentation records shows no state-changing call after reset.

Sub-suite 10 — Animation export (TakeTurn's own test suite, headless): builds a WebP from a fixture set of screenshots and `frames.jsonl`; output dimensions are 700×800 plus the caption strip; frame count and durations follow the pacing rules for short and long games; start and end holds are correct; files over 15 MB are re-encoded to fit; a halted run produces a WebP with its stop-reason card; the output decodes back to the expected frames; MP4 output is H.264 yuv420p with even dimensions, within the x preset limits, and keeps per-frame timing; missing Pillow or ffmpeg raises a typed error.

The game's existing test suite must still pass with 0 failures. New game-language tests run in the game's normal test command; harness tests run with `pytest` and terminate without watch mode. GUI-dependent suites are marked and documented with their local command.

## Implementation Phases

### Phase 1: Discovery and Spikes

Complete Spikes 1–5. Exit when the integration map exists, a black-box run package exists on Windows and Linux, a hello-world MCP call and TTIC round trip both work from TakeTurn, and recording settings are locked.

### Phase 2: Instrumentation Core and Dispatcher

Implement the core and main-thread dispatcher with Sub-suites 1 and 3 passing. Exit when the game's test command is green and a default launch is provably uninstrumented.

### Phase 3: Protocol Adapters

Implement the MCP server and TTIC bridge. Exit when Sub-suites 2 and 4 pass and TakeTurn lists and calls every tool through both providers.

### Phase 4: Demo Harness and Scripts

Build the harness and all ten clip scripts. Exit when every script runs green end to end on both platforms and produces a run package with video or frames.

### Phase 5: Regressions and Replay

Generate the pytest regressions, write the regression patches, and build the replay and drift scenarios. Exit when Sub-suite 6 passes and clips 08 and 09 produce the expected green-then-red and pass-then-drift results.

### Phase 5B: Autoplayer

Add `simulate_move` and `get_rules` to the core, build the rules model and decision engine offline, then wire the TakeTurn input loop using the per-move screenshot pattern from Spike 6, then the WebP assembler. Tune heuristics against the benchmark. Exit when Sub-suites 8 and 9 pass, the benchmark meets SOW-REQ-021, and clips 11 and 12 scripts run green.

### Phase 6: Clip Production

Copy raw recordings, produce presentation cuts with timeline-derived captions, and write the manifest. Exit when every clip in the catalogue has a raw file, a cut, and a complete manifest entry, and a reviewer has watched each one.

### Phase 7: Documentation and Findings

Write the harness README, integration guide, and findings report; run the secret scan. Exit when all acceptance criteria are checked.

### Phase 8: Demo Gallery

Generalize the WebP assembler into `demos/_shared/`, get owner approval of the demo list, then build each demo to the demo definition. Exit when at least ten demos run from a clean checkout and each has its WebPs, poster, and `result.json`.

### Phase 9: Release Readiness and 1.0

Runs alongside Phases 2–8 and finishes last: API audit, repository cleanup, docs, community files, packaging, CI, version bump, and the launch README with the gallery. Exit when a fresh clone passes every release acceptance criterion and a reviewer who has not seen the project can follow the README from install to running a demo.

### Phase S0–S3: Selkies Wayland Backend

Runs as its own track in parallel with Phases 2–8, following the expansion request's phases. S0 (discovery) starts immediately and must finish before S1 code is written. S1 exits when the click, focus, crop, cleanup, shared-seat, and resolution tests pass; S2 when the video and audio tests pass and manifests report the evidence path; S3 when the accessibility tests pass on GTK, Qt, and Chromium fixtures. The 2048 Selkies runs (SOW-REQ-032) follow S1. Phase 9 cannot exit until S0 through S3 are complete and the Selkies CI job is green.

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

* [ ] The autoplayer plays complete seeded games from reset to game-over on Windows and Linux, with every move delivered as a physical arrow key (SG6, SOW-REQ-017).
* [ ] `simulate_move` and `get_rules` work identically over MCP and TTIC and provably change no state (SOW-REQ-018).
* [ ] The rules model matches `simulate_move` on the 1,000-board corpus and on every move of every benchmark game (SOW-REQ-019).
* [ ] A fair-play audit of every benchmark run package finds no state-changing instrumentation call after reset (SOW-REQ-020).
* [ ] The 20-seed benchmark beats the random baseline on every seed and meets the SOW-OQ-006 targets; results are committed with reproducibility metadata (SOW-REQ-021).
* [ ] Every benchmark game has a run package with one screenshot per move and an animated WebP that meets the resolution, quality, length, and 15 MB size targets, including games that halted early (SOW-REQ-022).

- [ ] At least ten demos meet the demo definition and diversity rules, each running from one command on a clean checkout (SG8, SOW-REQ-023).
- [ ] Every demo has `result.webp`, `result-readme.webp`, `poster.png`, and `result.json` produced by the demo itself through TakeTurn's animation export, plus result-x.mp4 that meets the x preset, within size caps, and readable at 600 px wide (SG8, SOW-REQ-024).
- [ ] `taketurn.__version__`, `pyproject.toml`, CLI, and docs all report `1.0.0`; `CHANGELOG.md` and `docs/versioning.md` exist (SG1, SOW-REQ-025).
- [ ] Every public export is intentional, typed, and documented, and no dead code, debug flags, or spike leftovers remain (SG1, SOW-REQ-026).
- [ ] The launch README, docs set, community files, and license notices are complete, and every documented command has been run (SG1, SOW-REQ-027).
- [ ] Wheel and sdist pass `twine check` and install in clean environments on Windows and Linux; CI and the release dry run are green; nothing is published (SG1, SOW-REQ-028).
- [ ] Animation export ships in TakeTurn 1.0 with documented API and CLI; its github and x presets produce files that display correctly in a GitHub README and upload and play on X (SG1, SOW-REQ-034).

* [ ] Every discovery probe in the Selkies expansion request is answered, with golden files committed and the expansion request updated (SG2, SOW-REQ-030).
* [ ] Every IR-S requirement, at every priority, is met and every required Selkies test passes in the pinned fixture image (SG2, SOW-REQ-029).
* [ ] `taketurn doctor --json` selects the right backend, reports exact capabilities, and exits 2 when critical probes fail; unsupported operations raise typed errors (SG2, SOW-REQ-031).
* [ ] The 2048 game, demo 1, and the autoplayer run on selkies-wayland, and their manifests record the backend (SOW-REQ-032).
* [ ] The Selkies CI job is green, and the Selkies guide, platform matrix, and security constraints ship in the 1.0 docs (SOW-REQ-033).

## Design Decisions

### &#91;SOW-ADR-001\] Implement both MCP and TTIC over one core

**Status**: Accepted **Context**: TakeTurn's design normally prefers one provider per app — real MCP if it exists, TTIC otherwise. A launch demo must show both and prove they normalize to one API. **Decision**: One instrumentation core, two thin adapters, selectable at launch. **Rationale**: Identical results through both providers is the strongest evidence of provider normalization, and the shared core keeps the game code small. The integration guide states that real apps normally need only one.

### &#91;SOW-ADR-002\] No gameplay tools in instrumentation

**Status**: Accepted **Context**: A `move` tool would make demos easier but bypass the behavior under test. **Decision**: Instrumentation sets up and reads state; arrow keys, undo, and Escape go through TakeTurn physical input only. **Rationale**: This follows TakeTurn's core principle that physical user actions stay physical, and it is what makes the clips credible.

### &#91;SOW-ADR-003\] Clips come from run packages; captions come from timelines

**Status**: Accepted **Context**: Marketing footage is tempting to stage. Staged footage would undermine trust in a testing tool. **Decision**: Game footage comes only from TakeTurn recordings. Captions are generated from the run's timeline and results. Clip 07 may use ordinary screen capture because its subject is the run package files, not the game. **Rationale**: Every claim in a clip can be checked against its run package.

### &#91;SOW-ADR-004\] The harness owns the game's lifecycle

**Status**: Accepted **Context**: TakeTurn sessions attach and detach but never start or stop the SUT. **Decision**: Python fixtures in the harness build, launch, and stop the game. **Rationale**: Matches TakeTurn's contract and shows viewers the intended pattern.

### &#91;SOW-ADR-005\] Autoplayer reads state semantically, not from pixels

**Status**: Accepted **Context**: The board could be read from screenshots, but TakeTurn v1 deliberately has no OCR or visual interpretation, and pixel parsing would be fragile against the game's animations and twist visuals. **Decision**: State comes from `get_state` over instrumentation; moves go in as physical keys. **Rationale**: This is the split TakeTurn is designed around — semantic state in, physical behaviour out — and it makes the autoplayer a direct showcase of it. A pixel-reading variant may be explored as an optional stretch, outside this SOW's acceptance.

### &#91;SOW-ADR-006\] Local rules model, verified against the game

**Status**: Accepted **Context**: Expectimax needs thousands of board evaluations per move; calling the game for each is too slow. A private model, though, could silently diverge from the game's real rules or twist. **Decision**: Search runs on a local Python model; `simulate_move` is the oracle it is checked against before and during every game. **Rationale**: Fast search with a hard guarantee that the autoplayer is playing the actual game, not its own idea of it.

### &#91;SOW-ADR-007\] Animation export lives in TakeTurn: WebP for GitHub, MP4 for X

**Status**: Accepted **Context**: Results need to embed in a GitHub README and post to social media, and the per-move screenshot pipeline already exists. **Decision**: Animation export ships in TakeTurn 1.0 as part of run playback. Every demo's shareable results come from it: animated WebP for the GitHub README and H.264 MP4 for X. Run packages remain the evidence of record. X shows animated WebP only as a still and caps animated GIFs at 350 frames, so MP4 is its format. **Rationale**: Pillow writes animated WebP natively with per-frame timing and no external binaries; GitHub renders it inline; one pipeline keeps every demo consistent.

### &#91;SOW-ADR-008\] Selkies backend ships in 1.0 under the expansion request's authority

**Status**: Accepted **Context**: Favur's cloud runtime depends on the backend, and 1.0 sets the public API promise that its additions must fit within. **Decision**: Build the backend as a parallel track, keep `expansion_request.md` authoritative for its behaviour, and pass its API additions through the 1.0 audit. **Rationale**: Shipping the backend with 1.0 avoids an immediate 1.1 API change, and keeping one authoritative source prevents the SOW and the expansion request drifting apart.

## Risk Assessment

| Risk | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- |
| MCP Python SDK v2 auto-negotiates older revisions, which could hide a TakeTurn client fallback bug | Medium | High | Spike 3 and the MCP provider tests assert the negotiated revision is 2026-07-28 on every call. |
| The game's GUI stack does not allow work to be queued onto its main thread cleanly | Low | High | Spike 4; fall back to a per-frame poll of a thread-safe queue. |
| Linux recording is limited under Wayland or in CI | Medium | Medium | Record clips on an X11 desktop session; use timestamped frames where video is unavailable, as TakeTurn documents. |
| Spawn randomness makes footage vary between takes | Medium | Medium | Always `reset` with a fixed seed; black-box clip 01 uses a fixed launch seed via the game's existing seed option if it has one, or accepts variation. |
| Animation timing makes screenshots catch mid-slide frames | High | Low | Use `after_ms` and the `get_ready` tool before checkpoints. |
| A TakeTurn defect blocks a clip | Low | High | Log in findings, notify the owner within one working day, and continue with other clips. |
| Concurrency clip is visually confusing | Medium | Medium | Tile the two windows side by side at fixed positions and label each with its session ID in the cut. |
| The twist makes 2048 strategy hard to model or the heuristic ineffective | Medium | High | Model the twist from get\_rules and verify with simulate\_move; add a twist-aware heuristic term; set score targets after a first benchmark (SOW-OQ-006). |
| Long games overwhelm recording or storage | Medium | Medium | Spike 6 measures per-move screenshot cost; benchmark runs may prune screenshots after their WebP is built, keeping showcase runs whole. |
| Dropped or doubled keypresses during fast play corrupt a game | Low | High | Confirm every move via move\_count and predicted board; halt on mismatch; treat as a TakeTurn finding if reproducible. |
| Release cleanup is squeezed to the end and done superficially | High | High | Phase 9 runs in parallel from Phase 2; the API audit is completed before demos are built on top of the API. |
| Third-party MCP or paint-program demos depend on software with restrictive licenses or unstable plugins | Medium | Medium | Prefer open-source apps; confirm licenses allow showing them; pick alternates from the candidate list if one is blocked. |
| Media bloats the repository | Medium | Medium | Per-file caps and a 150 MB total budget checked in CI; regenerate rather than commit intermediate frames. |
| labwc IPC schema cannot be discovered, leaving Selkies with one maximized window and no PID-plus-geometry | Medium | High | Use the expansion request's layered window sources; run multi-window demos on Windows/X11; document the limit in the platform matrix. |
| The fixed-size 2048 window conflicts with the labwc maximize rule | Medium | Medium | Targeted placement rule for the 2048 window, confirmed in S0 against the pinned labwc version. |
| Base image breaking changes without release notes | Medium | High | Pin by digest; every bump must pass doctor and the Selkies CI job before adoption. |
| Selkies track competes with release cleanup and demos for the same people | High | High | Staff it as a separate track starting on day one; S0 discovery runs first so surprises land early. All of S0–S3 gate 1.0, so slip moves the release date rather than cutting features. |

## Open Questions & Assumptions

| ID | Question | Status |
| --- | --- | --- |
| SOW-OQ-001 | Which language and GUI stack was the 2048 game built in? | RESOLVED — Python; Spike 1 identifies the GUI stack |
| SOW-OQ-002 | If the game's language has no `2026-07-28` MCP SDK, may the MCP server run as a small companion process in a supported language that talks to the game over the same core? | RESOLVED — not needed: the game is Python and MCP Python SDK v2 supports 2026-07-28 |
| SOW-OQ-003 | Target clip resolution, frame rate, and file format for publication? | RESOLVED — TakeTurn animation export (ADR-007): WebP for GitHub, MP4 for X |
| SOW-OQ-004 | Should presentation cuts include narration or music? | OPEN — default captions only, no audio |
| SOW-OQ-005 | Which platform's footage is the primary set? | RESOLVED — publication targets are the GitHub README (WebP) and X (MP4). Footage is captured on Windows by default, with Linux X11 and Selkies Wayland runs per the diversity rules |
| SOW-OQ-006 | What score targets must the autoplayer meet on the 20-seed benchmark? | OPEN — default: 2048 tile in at least 90% of games and 4096 in at least 50%, revisited after the first benchmark because the twist may change difficulty |
| SOW-OQ-007 | Should the autoplayer keep playing after reaching 2048, or stop at a target tile? | RESOLVED — play until no moves remain |
| SOW-OQ-008 | Should the WebP assembler ship inside TakeTurn 1.0 (e.g. a run export) rather than living only in demos/\_shared? | RESOLVED — yes: animation export ships in TakeTurn 1.0 as part of run playback (ADR-007, SOW-REQ-034) |
| SOW-OQ-009 | Which license does TakeTurn 1.0 ship under, and is the PyPI name taketurn secured? | RESOLVED — MIT License. The PyPI name `taketurn` must still be reserved by the owner before release. |
| SOW-OQ-010 | Which demos from the candidate list make the final gallery, and which third-party apps are acceptable to show? | OPEN — developers propose at the start of Phase 8; owner approves |
| SOW-OQ-011 | Does Favur drive one app per Selkies container run, or several sessions per container? | RESOLVED — several sessions per container are supported. Instrumentation and observation run concurrently; physical input serializes through the host-wide lock because the compositor has one seat; per-window geometry for multiple visible windows depends on labwc IPC; audio and video are desktop-wide |
| SOW-OQ-012 | Must Selkies S2 (video tap, audio) and S3 (accessibility trees) land in 1.0, or may they follow in 1.1? | RESOLVED — all Selkies features (FR-1 to FR-6) ship in 1.0; nothing is deferred |
| SOW-OQ-013 | Who raises the upstream requests for pixelflux held-input actions and headless capture? | RESOLVED — avoid upstream changes. Work within existing pixelflux and labwc interfaces; a pixelflux PR is a last resort, only when a 1.0 requirement is otherwise impossible, and only with owner approval |

### Assumptions

- The 2048 game meets its SOW v4.0, including seedable spawn randomness, the `Favur 2048` window title, and a 700×800 non-resizable window.
- Developers work on a single Windows host running Docker Desktop with the WSL2 backend, as described in the Development Environment section. Linux X11 and Selkies Wayland run as containers on that host.
- TakeTurn's released version is pinned in `taketurn-demo/pyproject.toml` and recorded in every manifest entry.
- Clips are for public release, so no proprietary paths, usernames, or machine names may appear on screen.
