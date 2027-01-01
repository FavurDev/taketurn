---
title: "TakeTurn: let your agent play your game"
description: TakeTurn is a free Python library that lets a coding agent, such as Claude Code or Codex, play and test the game you are building.
---

# Let your agent play your game

TakeTurn is a free Python library that lets a coding agent, such as Claude Code or Codex, play and test the game you are building. It presses real keys, reads live values that your game shares, such as health and position, and saves a record of every run. Its companion tool, `taketurn-host`, runs the rules your agent writes, so the game is played at full speed.

TakeTurn lets your agent press the real keys and read the real numbers inside your game, in any engine. Paste this into your coding agent to set it up:

```text
setup and integrate taketurn https://taketurn.favur.dev/llms.txt
```

![Two recordings of the same boss fight, side by side. Before the agent added a rule, the boss's foot lands on the player. After it, the player has already dashed clear.](assets/pictures/readme-hero.webp){ width=820 height=462 }

The same fight before and after the agent added one rule. We made this animation with TakeTurn, from two saved runs.

<div class="two" markdown>

**TakeTurn has two parts.**

`taketurn` is the library. It presses real keys, reads live values from your game, and saves every run.

`taketurn-host` is a tool built on the library. It runs your agent's rules while the game plays, lights up the rule it is using, and picks up a changed rule without stopping the game.

**A script is a plain Python file.** Your agent writes it as a list of rules, and each rule is one plain sentence and a few lines of code. You can read and change every line.

</div>

You need Windows, Linux or a Mac, and Chrome or [a window of TakeTurn's own](commands.md#a-window-of-its-own). Want to see it first? [Fight our boss](https://taketurn.favur.dev/go/docs/colossus) yourself, then watch a script do it.

## What your agent adds

Your agent tells you what it will add before it starts. In your game's folder you get:

| What | Why |
|---|---|
| `taketurn-endpoint.js` | The one new file in your game. It answers when the host asks for a value or a move, and it does nothing in a normal visit |
| A few lines that load it | They name the values to share and the moves a script can make |
| `taketurn.json` | How to start your game, and where your script is |
| `taketurn/script.py` | The rules that play your game |

## What you should see

Your game opens in its own window, with the host's window beside it. Then your agent proves the connection with one small move, and you see your player take a step:

```bash
taketurn-host check
```

<div class="out" markdown>
```text
player.x went from 0.00 to 3.14. It works.
```
</div>

The lines after that one say what your other actions did. Then your agent writes one rule at a time. Each one lights up in the host's window when it plays:

<span class="rule">When health is low, get a health pack</span>

## Set it up by hand

These steps have been run on Windows. On Linux and macOS each release is installed and plays a small web game before it goes out. On those two, run `taketurn-host browser webview` once before you open your game: it gets [the window](commands.md#a-window-of-its-own) that the game is shown in. Your game needs to run in a browser. For a desktop game, go to [Put it in a desktop game](engines.md).

**1. Get uv.** It installs Python tools, and it fetches the right Python by itself. Follow [uv's own page](https://docs.astral.sh/uv/getting-started/installation/), then check it:

```bash
uv --version
```

**2. Add the host.** The library comes with it.

```bash
uv tool install --python 3.13 taketurn-host
taketurn-host --version
```

<div class="out" markdown>
```text
taketurn-host 1.0.1
```
</div>

**3. Add the endpoint file to your game.** An endpoint is the file that answers for your game. Run this in your game's folder:

```bash
taketurn-host add-endpoint .
```

<div class="out" markdown>
```text
Added src/taketurn-endpoint.js.
```
</div>

Then say what your game shares. [Put it in your game](game.md) has a full example for Three.js, Phaser and plain canvas.

**4. Write `taketurn.json`** in the same folder:

```json
{
  "name": "Stomp",
  "url": "http://localhost:5173",
  "start": "npm run dev",
  "script": "taketurn/script.py"
}
```

**5. Open the game and prove it.**

```bash
taketurn-host open
taketurn-host check
```

When `check` prints a value that changed, you are connected. If a step prints something else, find the message in [When it doesn't work](trouble.md). If your system asks whether the terminal may press keys or see the screen, choose Allow.

**6. Play.** Write your first rule with [Write a script](scripts.md), then:

```bash
taketurn-host run --live
```

## Take it out again

Delete `taketurn-endpoint.js` and the lines that load it, then `taketurn.json`, `taketurn/` and `.taketurn/`. Then stop the host and remove the tool:

```bash
taketurn-host shutdown
uv tool uninstall taketurn-host
```

## Who wrote TakeTurn?

We wrote a spec. Favur did the rest. Favur is our autonomous software team, made of agents. It planned the build, wrote the code, reviewed every change and tested it, partly by playing 2048. That was how it noticed an undo key going missing on its way to the game.

[Read how the undo key went missing](https://taketurn.favur.dev/go/docs/built)

**Favur planned, wrote, reviewed and tested the TakeTurn library.**
