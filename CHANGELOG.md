# Changelog

TakeTurn follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- After a lost run, the attempt's notes say more about why. They name numbers that moved for most of the run and then stood still, such as a fuel that nobody filled any more. They also say when the script saw nothing for a moment because the PC or the game stood still, and that a loss just after that may not be the script's fault. `attempts --table` says the same.
- `run` prints the values that your game marks with `show`, such as a score, and for a lost run the command that shows what led to it. `attempts --table` and lists of runs add the middle of each score.
- `taketurn-host open` shows the page's own error when a web game does not connect, such as `Cannot access 'world' before initialization (main.js:12)`.
- `taketurn-host help keys` says how to write your game's keys in `taketurn.json`, offline.
- `add-endpoint --for platform`, for a game that runs on a game platform's server.

### Changed

- `soak` gets to its end on a slow PC. When it throws out all that its windows play, it closes half of them, down to one, and says how many to ask for next time. On the last window every fight counts, as with `run`. Before, it could throw out fight after fight and end with none. The report says how long the PC stood still.
- A list of runs goes on when the game gives one late answer, or when its page loads again. That costs one run. Before, it ended the whole list. A game that stays away still ends it.
- A rule with `late` that walks goes on between two looks. Before, the player could stutter.

### Fixed

- `taketurn-host shutdown` and `open` no longer fail when a window takes long to close on a busy PC. When a host does not stop, the message names its process.
- A file that your scripts import is read again for each run. Before, a change in it counted only once the host had started again.
- `run --level 0` counts as a chosen level.
- `soak --report last` and "A soak is running" say how many fights play now and how many were thrown out, and how to follow or end a soak whose terminal is gone.
- When a script asks for a value that the open game does not have, the message says to open the game again, as you may have just added it.
- `record` says so when a video stops at its longest, 600 seconds, before the run does.
- The panel shows how often the script really saw the game in a second. Before, it always said 120.

## [1.0.1] - 2027-01-01

### Fixed

- `pip install taketurn-host` works on Python 3.14 and 3.15 too. Before, `pip` said that there is no such package.
- `taketurn-host run` no longer refuses a good script after a fight that is over, or for another level than the one that is open. When a rule finds nothing there, such as an empty list, the host starts the fight to come and tries the script on that. `soak --level` tries a script on that level, and saving a script through the connector does the same.
- After an update, a command says when the host that still runs is the older version, and how to end it. Update from 1.0.0 with `taketurn-host shutdown` first.
- Scripts and `taketurn.json` saved by Windows PowerShell, with a byte order mark before the text, are read.
- A run that is stopped while the game goes on, as with `run --limit`, keeps the end that belongs to its recording. Before, `replay` and `export` could say that the game had changed.
- `taketurn-host history` skips a line that was only half written when the host ended.
- `export` and `bundle` say that a run has no recording because the game has no tape, and how to add one.
- In a terminal, the answers of a live match name commands that you can type, such as `taketurn-host resolve`, and not the connector's tools.
- `taketurn doctor` works without `--json`, as the guide says, and prints the same report.

### Security

- `taketurn-host` uses aiohttp 3.14.5. The one it had, 3.13.2, has known advisories. The host listens on your own computer alone.

## [1.0.0] - 2027-01-01

The first stable release. See the [1.0.0 release notes](docs/release-notes/v1.0.0.md) and [installation instructions](README.md#installation).

### Added

- [`taketurn-host`](packages/host/README.md) is new. It plays the game you are building by rules that your coding agent writes: it presses the real keys, reads live values, saves every attempt and plays saved tests again. `pip install taketurn-host` brings this library with it.
- The synchronous [Python API](docs/api.md) covers native input (`tt.window`), screenshots (`tt.observe`), tools and resources (`tt.instrument`), recorded runs (`tt.runs`), test generation (`tt.regression`) and session lifetimes (`tt.sessions`).
- Windows 10/11 uses Win32 and GDI. Linux X11 verification covers Xvfb. The Selkies Wayland adapter is experimental. Run `taketurn doctor --json` to check the [available backends](docs/platform.md).
- The optional [MCP client and TTIC v1 listener](docs/instrumentation.md) let tests query application state between native inputs.
- The MCP client works with servers on `2026-07-28`, which it prefers, and on `2025-11-25`. It refuses [any other version](docs/instrumentation.md#mcp-versions) with `TT-132` before a tool is called, and says which versions it supports. The extras `mcp` and `all` take the newest 2.x release of the `mcp` package, 2.4.1 or later.
- Run package v1 stores the ordered operations and their results. [Deterministic replay](docs/runs.md) checks tool schemas before dispatch and reports differences between executions.
- Generate [pytest regression tests](docs/regression.md) from eligible runs and explicit expectations. The [media extra](docs/media.md) supports animated WebP and, with FFmpeg, H.264 video.
- `taketurn-host` shows a web game in [a window of TakeTurn's own](packages/host/README.md#taketurns-own-window), on Windows, Linux and macOS. It needs no Chrome, keeps a sign-in for each site, and waits while a player signs in. `taketurn-host browser webview` chooses it. On Windows `pip` brings it, and on Linux and macOS that command downloads it once. On Windows and Linux, Chrome stays the default. On macOS this window is how the host plays web games.
- A web game that `taketurn-host` opens starts muted. TakeTurn's own window has a button for its sound, `Unmute` and `Mute`, and `taketurn-host open --sound` starts the game with its sound on, in Chrome too.
- `taketurn-host open --as agent` plays a game on [Spawn](docs-site/docs/spawn.md) in an account of the agent's own, beside the player. `taketurn-host agent create` makes that account after the player's yes, and keeps its key in the system's keychain. Without `--as` a game is played in the player's account.
- Two projects can play at the same time. While another project's game is in use, `taketurn-host open` starts a host for this project alone, and every later command from its folder finds that one. Sign-ins and settings are the same in both.
- `taketurn-host shutdown` says when it stopped nothing, and names a host that was started in another app, such as Codex on Windows. `shutdown --all` stops every host on this computer.
- On Windows, `taketurn-host` keeps the game open when an agent's app ends every program that a command started, as long as the app lets a program leave that group. When it does not, [start the host yourself](docs-site/docs/trouble.md#opening-the-game).
- `taketurn-host add-endpoint` also copies the types for TypeScript, when the game has a `tsconfig.json`.
- A release goes out only after its packages were installed and played with on Windows, Linux and macOS, on Intel and on Apple silicon.
- `taketurn-host soak` says when only a few of its fights were different, and when a dev server loaded the page again in the middle of a fight.
- A game's package can bring its own fonts for TakeTurn's window: `look.fonts`, with `title`, `text` or both. They look the same on every system.
- `taketurn-host run` says which level it takes from the last attempt before it plays. An attempt keeps `acted`: each rule that acted, and how often.
- `taketurn-host package preview <folder>` saves a picture of TakeTurn's window as a game's package dresses it, so an agent that designs one can see its work.
- Two sessions can drive two applications on one Selkies Wayland desktop at the same time. Whole sequences take turns on the shared keyboard and pointer. Each result says which process received the input. The backend stays experimental. See [platform support](docs/platform.md#selkies-wayland-experimental-boundary).
- The Selkies backend also works on Selkies 2.3, whose images have no `labwc`. The desktop needs [some more settings](docs/platform.md#selkies-wayland-experimental-boundary) there, and [has some limits](docs/platform.md#limits-on-selkies-23-and-later): only the left button can be held down, and clicks and pictures take longer.
- New errors on that backend: `InputDeliveryUncertainError` (`TT-017`) when input was sent and its arrival is not proven, and `SeatBusyError` (`TT-018`) when another session uses the keyboard and pointer.
- `tt.window.capability_contract()` and `taketurn doctor --json` say what the Selkies backend promises, as plain JSON. `doctor` also measures one real picture of the desktop.
- `tt.window.launch()` starts a program on Linux, attaches a session to its window, and ends the program with everything it started. `accessibility=True` gives it the settings of `taketurn.a11y_env()`, which work only at the start.
- `TakeTurn(video_backend=...)` takes a video recorder. `taketurn.window.selkies_video` records a sequence on a Selkies desktop as H.264 without a viewer, under a lease. The form of that lease is a proposal.

### Changed

- The library and CLI report the package version from `pyproject.toml`. The [release workflow](.github/workflows/release.yml) builds the package, checks an install from TestPyPI and uses trusted publishing.
- The package description uses the [README](README.md), including a display-free replay example and links to the source and test suite.
- `taketurn-host run` prints one attempt in a few lines. `--json` and `attempts --last 1` have all of it.
- The media extra needs Pillow 13 (`>=13.0.0,<14`) and no longer accepts Pillow 12, which has known security problems.
- On Selkies Wayland a handle names the window, its process and the start time of that process. A bare window id still works as a selector.
- On Selkies Wayland TakeTurn no longer falls back to X11 when the desktop cannot be reached. `taketurn doctor` reports `unknown` and the reason, and attaching raises `TT-090`.
- On Selkies Wayland `pointer_up` moves to its point before it lets go. Without a point it lets go where the pointer is. If that point cannot be reached, it lets go where the pointer is and raises `TT-017`.
- Connecting to an MCP server that is not there, refuses the sign-in or answers with a server error raises `TT-130` with the reason. A failed attempt leaves no server process behind.
- `tt.runs.compare` no longer counts the name and version that an MCP server puts on its answers as a difference.
- A program that wraps the Selkies adapter has to forward the methods of `SharedSeatAdapter`. Without them sequences, typing, hotkeys and drags raise `TT-090`.

### Breaking Changes

The 1.0 compatibility policy takes effect with this release. See [versioning](docs/versioning.md) for the covered API, CLI and run formats.

### Migration Guidance

If you used a 0.x build, check your imports against the [public API](docs/api.md) and replay a representative run before updating your regression suite. Install only the [optional dependencies](README.md#installation) your tests use.

### Removed

- Removed the early 2048 spike prototypes. The [demo harness](demos/2048game/taketurn-demo/README.md) contains the maintained examples.

### Fixed

- Corrected X11 image depth handling and Selkies display inheritance.
- On Selkies Wayland a window that the desktop lists twice counts once. TakeTurn found two windows and refused to attach by title.
- Fixed atomic run-package writes and session teardown ordering.
- The table of runs gives the lowest and the highest number of all runs. It gave the middle one under those names.
- `taketurn-host state` during a replay says that it is a replay, and no longer that the attempt is over.
- `recordTape` goes on with `states` after `play_tape` has handed over at `until`. The first sample after that stopped the game.
- `taketurn-host` starts its own small servers at once on macOS. Each one could take 35 seconds, because Python looked up the name of the PC first.
- `taketurn-host run` no longer ends in an error when no rule of the script acted.
- A command between two tries to reach a game no longer says that no game is plugged in, when a game is there and the reason is another one.
- A replay shows the keys and lines of its last steps too.
- `taketurn-host open` no longer waits for ever for a game whose field a platform makes, when the browser keeps the game and the site in one process and the game has the focus. It says so after ten seconds.
- When a game that is played through its text field leaves its page, `taketurn-host` notices at once. In a bad moment it waited ten seconds for an answer that no browser gives.
- `taketurn-host soak` gives the reason when a game's page leaves or loads again just as a fight begins. It said that something broke in the host, or only that the game stopped answering. An attempt waits for the page in that moment too.
- `taketurn-host open` in one project no longer closes the game of another project while that game plays: a run, a replay, a video, a soak or a live match. The same goes for a game that was used in the last ten minutes. A game that nobody uses is closed for the next one, as before.
- A script finds the files beside it. `__file__` is its whole path, so `Path(__file__).with_name("points.py")` no longer looks in the folder where the host was started. In a replay and a soak, which play a saved copy, it is the path of the script in your project.
- `taketurn-host check` no longer fails in a fast game when the run ends while it tries the directions. What it saw before counts, and an action that came too late gets a new run.
- `taketurn-host check` names the action that ended the game, also when the game ends only after the last look at it. On a slow computer it failed with "the game ended with an error".
- The note that a game answers late also comes for a very slow game, one that gives fewer than 100 states in ten seconds.
- On macOS, `taketurn-host watch` no longer takes a file saved just before it began for a new save.
- `taketurn-host` keeps up on a Windows PC with two processors. Its threads kept both busy while they waited for each other, and a run had 34 reads of the game a second and not 120.
- In TakeTurn's window, the commentary buttons are easy to read over the `waves` backdrop, and a `dial` in the last row of a panel no longer adds a scroll bar.
- TakeTurn's window shows the typefaces that come with the host, Archivo and JetBrains Mono. It took them only from the system, which rarely has them. A `poster` look is bold and narrow on Linux too.
- A package's tools in JavaScript run on macOS.
- On Selkies Wayland a click or a key could reach another window when the focus changed between the check and the input. A picture could show a window that lay on top.
- A video backend is stopped also when a sequence is cancelled during its cleanup.

### Security

- Added [private vulnerability reporting instructions](SECURITY.md). Run evidence still redacts recognized sensitive values. Review screenshots and typed text before sharing them.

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

[Unreleased]: https://github.com/FavurDev/taketurn/compare/v1.0.1...HEAD
[1.0.1]: https://github.com/FavurDev/taketurn/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/FavurDev/taketurn/compare/v0.0.1...v1.0.0
[0.0.1]: https://github.com/FavurDev/taketurn/releases/tag/v0.0.1
