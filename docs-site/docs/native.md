---
title: Play a desktop game from Python
description: Walk up to your desktop game from Python, press Space, and ask the hero whether he jumped. If he says yes, keep it as a test. Windows and Linux.
---

# Play a desktop game from Python

Walk up to your desktop game from Python, press Space, and ask the hero whether he jumped. If he says yes, keep it as a test, and ask him again tomorrow. He answers the same way in any engine, on Windows and Linux.

`taketurn` is one Python library that controls, observes, records, replays and regression-tests a running app. For a browser game, [start here](index.md) instead, and for a desktop game that your agent should play by rules, [start here](engines.md): the tool `taketurn-host` does the setup for you.

## Install

```bash
pip install taketurn
```

| Install | You get |
|---|---|
| `taketurn` | App windows, keys, mouse, screenshots, saved runs, replay, tests and the command line |
| `taketurn[ttic]` | Live state from your own game, over a local WebSocket. TTIC is what we call that connection |
| `taketurn[mcp]` | Live state from an app that already runs an MCP (Model Context Protocol) server |
| `taketurn[all]` | Both of those |
| `taketurn[media]` | `taketurn runs export`, which makes an animated WebP, an MP4 and a poster image from a run |

Windows and Linux. [Where TakeTurn runs](library/platform.md) says what has been checked on each.

Python 3.13 or newer.

MIT licensed.

## Press a key and save the run

This example starts a game, jumps, takes a screenshot, and saves the run:

```python
import subprocess
import time
from taketurn import TakeTurn

game = subprocess.Popen(["./my_game"])
tt = TakeTurn(storage_root=".taketurn")  # runs are saved here
try:
    deadline = time.monotonic() + 15
    while not tt.window.find_windows(process_id=game.pid):
        if time.monotonic() > deadline:
            raise SystemExit("The game window never opened.")
        time.sleep(0.1)
    # The game is its own process, so say it is yours to drive.
    session = tt.window.attach_window(process_id=game.pid, assume_ownership=True)

    ix = tt.interact(session)
    ix.window.key("space")
    ix.wait(200)
    ix.observe.screenshot(label="after the jump")
    result = tt.execute(ix.run())
    print(result.status, result.run_id, result.evidence_dir)
finally:
    tt.shutdown()
```

## Read live state

TakeTurn works with desktop and browser games in any engine. One small file shares your game's numbers. You can write that file in any language, and ready-made versions exist for seven.

Your game opens one WebSocket to `127.0.0.1` and answers when TakeTurn asks. This reads a game's state once the game has connected:

```python
# pip install "taketurn[ttic]"
listener = tt.instrument.start_ttic_listener()   # 127.0.0.1, on a free port
endpoint = tt.instrument.ttic_endpoint(session)
# Hand the game endpoint.url, the session id and endpoint.reveal_token().
tt.instrument.await_ttic(session)                # waits for the game to register
state = tt.instrument.call(session, "taketurn.state")
print(state.structured)
listener.stop()
```

There are two ways to get live state, and both look the same from Python:

- **TTIC.** Your game connects to TakeTurn's listener on your own computer and answers its calls. It borrows its message shapes from MCP, and it is a connection of its own.
- **MCP.** If your game or engine already runs an MCP server, TakeTurn connects to it as a client.

## Any language on the game's side

Copy the example for your language into your game. There is no SDK to install, and your game never imports TakeTurn: [C#, C++, Python, TypeScript/JavaScript, Java, Go and Rust](https://github.com/FavurDev/taketurn/tree/main/fixtures/ttic). For any other language, the [authoring guide](https://github.com/FavurDev/taketurn/blob/main/docs/ttic/authoring-guide.md) explains the protocol.

A game that offers `taketurn.state`, `taketurn.reset` and `taketurn.readiness` works with the library's own tests, because those three names are its baseline profile.

You can start without an endpoint, too. TakeTurn can test a game you have not changed at all, by pressing real keys and saving pictures of what happens.

## Turn a run into a test

`tt.regression.generate(run, expectations=..., targets=..., output_path=...)` writes a small pytest file from a saved run and hands back its path. You choose what it checks. `tt.regression.run_regression(path)` runs it and hands back `passed`, `returncode`, `tests_run` and `failures`.

A generated test is ordinary pytest, and it needs no model service to run. The library's [guide to regression tests](library/regression.md) has the details.

## What a replay is

A sequence is a list of operations, saved as versioned JSON. A replay sends it again, in the same order with the same timing, in a live session. If one of your game's tools changed since the sequence was saved, the replay tells you. Frame pacing and randomness belong to your game, and a tool that sets the seed fixes them.

## The command line

| Command | What it does |
|---|---|
| `taketurn doctor` | Checks your setup and says what to fix |
| `taketurn runs export` | Turns a saved run into an animated WebP, an MP4 and a poster image, sized for `github`, `social` or `x` |

## Clips you can post

`taketurn runs export` turns a saved run into an animated WebP, an MP4 and a poster image. With `taketurn-host export --sign`, the clip ends with the command that made it on screen: [Make a clip of two runs side by side](howto.md#export-a-clip).

## Every feature

| Feature | What you get |
|---|---|
| Find and attach to windows | Attach to a running game by title or process, or open a session around a new one. Closing a session never closes the game |
| Window management | Bring a window to the front, and read its position and size |
| Keys | Presses, real holds and hotkeys. A held key is always let go, even when a run fails |
| Mouse | Click, double-click, move, drag and scroll, aimed in pixels, percent or grid cells |
| Text and waits | Type text into the game, and pause for a set time between actions |
| Timing | Every operation takes `before_ms` and `after_ms`. A sequence is queued first and then played, so the time your agent spends thinking never changes its timing |
| Sequences | Queue operations, then run them in order as one timed interaction. It stops on the first error |
| Screenshots | Pictures of the whole window or of a cropped part, with a grid if you want one, each saved with the exact window position and size |
| In-app endpoint (TTIC) | Your game offers tools such as `reset`, `load_level` and `get_state`, so a test can set up a scene and read exact values |
| MCP | Works as an MCP client, so it can use the MCP server your engine or editor already has. It speaks protocol version `2026-07-28` and, with older servers, `2025-11-25`. Connections are saved |
| One API for both | TTIC and MCP look the same from Python: list the tools, call one, read the answer |
| Any language | Tested example endpoints in C#, C++, Python, TypeScript/JavaScript, Java, Go and Rust. Your game never imports TakeTurn |
| Saved runs | Every recorded run, pass or fail, is saved in its own folder with a timeline, steps, screenshots and the values that were read |
| Replay | Save a sequence as versioned JSON and replay it. If one of your game's tools has changed since, the replay tells you |
| Regression tests | Turn a run into a small, readable pytest file with the checks you choose. It fails when a change breaks the game, and it needs no agent to run |
| Compare | Check a replay against the run it came from (`tt.runs.compare`), and put two runs side by side in one clip |
| Media export | An animated WebP, an MP4 and a poster PNG from a run's own pictures, with size presets for GitHub, X and other social sites, and a line of caption text under the picture |
| Sessions | Many sessions at once, each with its own ID and files. Canceling one never disturbs another |
| Closed-loop play | Read the state, decide, press a real key and repeat. The included autoplayer plays full games of 2048 this way |
| Command line | Check your setup (`taketurn doctor`) and export clips (`taketurn runs export`) |
| Safety | Input goes only to the window you chose. The endpoint accepts connections from your own computer only, with a new token for each session |
| Cloud desktop | Experimental. Controls apps inside a Linux desktop container that you run (Selkies, on Wayland), with the same API |
| Docs and demos | Version 1.0.0, MIT license, full documentation, and ten or more demos you can run |

The library's [known limits](https://github.com/FavurDev/taketurn/blob/main/docs/known-limitations.md) say what does not work yet. If something does not work, find the message you see in the [troubleshooting table](trouble.md).
