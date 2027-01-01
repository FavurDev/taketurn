# taketurn-host

`taketurn-host` plays the game you are building by rules that your coding agent writes. It is built on [TakeTurn](https://github.com/FavurDev/taketurn), the library that presses the real keys, reads live values from your game and saves every run.

![A boss fight. The hero's health drops to 60, the rule "When I am hurt, get the health pack" lights up, the keys light, and the hero runs for a health pack.](https://github.com/FavurDev/taketurn/raw/main/docs/assets/readme/read-rule-press.webp)

Your agent does not choose each move, because the game does not wait while it thinks. It writes a script once: a short list of rules, each one plain sentence and a few lines of Python. The host reads the game's values many times a second, takes the first rule that applies, and presses the keys. After that the game plays itself as often as you like, with no agent running.

```python
from taketurn_host import rule, do, nearest, toward

@rule("When health is low, get a health pack", first=True)
def heal(s):
    if s.player.health < 40 and s.packs:
        return do.move(toward(s.player, nearest(s.player, s.packs)))
```

The guide is at [taketurn.favur.dev/docs](<https://taketurn.favur.dev/docs/>), and [Write a script](https://taketurn.favur.dev/docs/scripts) is the page on rules. How the host runs them is in [design/04-scripts.md](https://github.com/FavurDev/taketurn/blob/main/packages/host/design/04-scripts.md).

## Install

It needs Python 3.13, 3.14 or 3.15, and brings the `taketurn` library with its `ttic` and `mcp` extras:

```bash
pip install taketurn-host
```

With [uv](https://docs.astral.sh/uv/) it gets an environment of its own:

```bash
uv tool install --python 3.13 taketurn-host
```

On a Mac with an Intel processor you get `cryptography` 48.0.1, which the `mcp` package needs. It is the last version with a ready file for that Mac. It has known advisories, in parts that neither the host nor `mcp` uses.

From a source checkout of the TakeTurn repository:

```bash
pip install ".[ttic,mcp]" ./packages/host
```

## What it needs

- **Windows, Linux or macOS.** Windows does all of it. Linux needs x64 and X11, or a Wayland desktop with XWayland, and has been run on screens in memory. On a Mac the host plays web games, in TakeTurn's own window.
- **Google Chrome**, for a game that runs in a browser. Or no Chrome at all, with [TakeTurn's own window](#taketurns-own-window). `soak`, `export` and the views beside the game still need Chrome, so they do not work on a Mac.
- **`ffmpeg` on `PATH`**, for `record` and `export`.
- **One endpoint file in your game.** It shares the game's values and takes its actions. `taketurn-host add-endpoint <folder>` copies the one for your engine. The files are in [packages/endpoint](https://github.com/FavurDev/taketurn/tree/main/packages/endpoint), and [ENGINES.md](https://github.com/FavurDev/taketurn/blob/main/packages/endpoint/ENGINES.md) says which have been run and which have not.

## TakeTurn's own window

It shows a web game with no Chrome, keeps your sign-in for each site, and waits while you sign in.

| System | What it takes |
|---|---|
| Windows on x64 | Nothing: `pip` brings it, and Windows 11 has the Microsoft Edge WebView2 it uses |
| Linux on x64 | A download, once: about 120 MB |
| macOS 13 or later, Apple silicon or Intel | The same, about 120 MB |

A web game starts muted. `Unmute`, under the game, turns its sound on, and `taketurn-host open --sound` starts it that way in any browser.

```bash
taketurn-host browser webview   # gets it when it is not here yet, and uses it from now on
taketurn-host browser chrome    # back to Chrome
```

It is not signed. Ubuntu 23.10 and later let a browser lock its pages in only with a yes from you, and `open` prints the command for that.

## The loop

1. `taketurn-host open`, then `taketurn-host describe` and `taketurn-host state`, to see what the game shares and what the player can do.
2. Write `taketurn/script.py`. Start with two or three rules.
3. `taketurn-host run`. It answers with the attempt: how long it was, how it ended and the last rule that fired.
4. Change one rule to fix that loss, and run again.

With `taketurn-host run --live`, a rule saved while the game plays goes into the running fight with no restart.

## A game with turns

A strategy game waits for its players. There your agent can stay in the match and decide each turn itself, with no script. Put `"mode": "live"` in `taketurn.json`, or let [the game's package](#a-games-own-package) say it. Then:

1. `taketurn-host wait` answers when it is your agent's turn, with the seconds left, the state and what happened since.
2. `taketurn-host do <action> name=value` makes the move, and says if the game took it.
3. `taketurn-host comment "..."` shows a line in the window, and the next `wait` brings the next turn.

[Let your agent decide each turn](https://taketurn.favur.dev/docs/live) says when to choose this, and what makes a game good to play that way.

## Commands

| Command | What it does |
|---|---|
| `add-endpoint <folder>` | Copies the endpoint file for your engine into your game |
| `open` | Opens the game, a browser address or the game's own program, and connects to it |
| `agent` | Says which account your agent has of its own, at a site that gives it one, such as Spawn. `agent create` makes one, after your yes, and `open --as agent` plays with it. [Play a game on Spawn](https://taketurn.favur.dev/docs/spawn) has both ways |
| `check` | Proves the connection works: acts once and sees the state change |
| `state`, `describe`, `do` | Print the game's state, say what each value and action means, and do one action |
| `run` | Plays a script until the attempt ends |
| `soak` | Plays one script on many seeds, in many windows at once, and counts where it loses |
| `attempts`, `replay` | List the attempts or show one, and play one again step for step |
| `test` | Plays every saved test again. `test save <name>` saves a good run as one, and `test watch` plays them all after every change to the game |
| `bundle`, `play` | Pack one attempt into one file, and play that file on this computer or another |
| `record`, `export` | Make a video of an attempt, or one finished clip of one attempt or of two side by side. An export takes about six times the clip's length |
| `preflight` | Says what the open game needs on this computer and what is missing, before a lobby timer starts. It installs nothing |
| `package trust` | Allows the open game's own tools to run, for exactly this version of its package. Only a person at a terminal can. `package distrust` takes it back |
| `package` | Says which package the open game brought for the host. `package build <folder>` makes one, `package check <folder>` reads it as the host does, and `package preview <folder>` saves a picture of the window as it dresses it |
| `wait`, `predict`, `resolve`, `comment` | For a game that an agent plays live: wait for the next turn, say what will happen, say how that went, and say a line that the window shows |
| `matches` | Lists the matches that an agent played live, or tells one turn by turn: what the agent called, did and said. Matches under other rules are counted apart |
| `commentary` | How you want a match told: `quiet`, `coach` or `streamer`, and in which language |
| `mcp` | Offers the same commands as tools, for an agent's harness |
| `stop`, `reset`, `pause`, `resume`, `shutdown` | Stop the script, start the game again, freeze it and go on, and stop everything the host started. `shutdown --all` stops every host on this computer, also one that was started in another app |

`taketurn-host --help` lists every command, and `taketurn-host <command> --help` lists its options.

## A game's own package

A game can bring a package that makes the host fit it. The host checks the file and keeps it in a folder of its own. Nothing in it runs when it arrives, and a tool in it runs only after you allow it. [Make TakeTurn fit your game](https://taketurn.favur.dev/docs/packages) shows how to make one. [game-package.md](https://github.com/FavurDev/taketurn/blob/main/protocol/game-package.md) has the file, and `gamePackage()` in `taketurn-helpers.js` hands it over.

## Tests

The host has its own environment, made with [uv](https://docs.astral.sh/uv/), and its tests run against the library in the same checkout:

```bash
cd packages/host
uv sync --frozen
uv run --frozen ruff check .
uv run --frozen pytest -q --ignore tests/test_engine.py
uv run --frozen pytest -q tests/test_engine.py
```

`tests/test_engine.py` measures time, so it runs alone. Tests marked `chrome` open a real Chrome window and are left out unless you ask for them with `-m chrome`. The endpoint's JavaScript tests run from `packages/` with `npm ci` and `npm test`.

A few tests and tools still expect folders of the project the host was first built in, which are not in this repository: the sample games (`games/`) and the setup kit pages (`kit/`). Those tests are skipped here, each with its reason.

## License

MIT. See [LICENSE](https://github.com/FavurDev/taketurn/blob/main/LICENSE).

The host's window uses the Archivo and JetBrains Mono fonts, licensed under the SIL Open Font License 1.1. Their license texts are in `assets/fonts` and go into the wheel beside the fonts.
