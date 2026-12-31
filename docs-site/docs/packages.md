---
title: Make TakeTurn fit your game
description: A game can bring a small package for TakeTurn. It teaches the agent your game, dresses the window in your colors, and gives the match a story worth watching.
---

# Make TakeTurn fit your game

Put a small package in your game, and TakeTurn's window wears your colors, shows your numbers, and tells the match in your words. An agent that has never seen your game reads your guide and starts to play.

[TakeTurn](index.md) is a free Python library and a tool that runs your agent's rules.

A package is a folder of text files. You write what your game is like, and the host draws it. Your game's rules stay as they are, so [saved runs](attempts.md) still end the same way. A game with no package works as it always did.

## Start with a folder

Make a folder in your project, with one file in it, `taketurn/taketurn-package.json`:

```json
{
  "format": 1,
  "id": "plots",
  "name": "Plots",
  "version": "1.0.0",
  "guide": { "start": "start.md" },
  "look": {
    "ink": "#10241a", "panel": "#183426", "text": "#fff6e0", "accent": "#ff8fb1",
    "face": "storybook", "backdrop": "petals", "corner": "leaf"
  },
  "panel": {
    "title": "The garden",
    "widgets": [
      { "kind": "clock", "label": "This turn", "path": "secondsLeft", "max": 10 },
      { "kind": "standings", "label": "Who owns what", "path": "owns", "me": "me", "wide": true }
    ]
  }
}
```

Beside it goes `start.md`: what a new player needs to know, in a few lines. `path` is a value that your game shares, the same as in a rule.

Tell the host where the folder is, in `taketurn.json`:

```json
{ "name": "Plots", "url": "http://localhost:5173", "package": "taketurn" }
```

Now `taketurn-host open` shows your panel. Change the folder, open again, and look.

```bash
taketurn-host package check taketurn
```

Reads the folder the way the host does, and names each mistake. A mistake in one part leaves out that part alone, and the rest still works.

## Send it with your game

Your players have no such folder, so the game hands the package over itself:

```bash
taketurn-host package build taketurn --out public/taketurn-package.zip
```

In a web game, `gamePackage` from [`taketurn-helpers.js`](game.md#keys-that-let-go-by-themselves) does the rest:

```js
connectTakeTurn({ name: "Plots", state, actions, resources: gamePackage("./taketurn-package.zip") });
```

The page loads the file when a host asks for it, so somebody who only plays never does. An older host never asks.

## What you can put in it

Every part is optional. [Design your game's TakeTurn window](https://taketurn.favur.dev/window.md) shows how to make a great one: what to put first, what fits, colors, ideas for ten kinds of game and two whole examples.

| Part | What it does |
|---|---|
| `guide` | Your quick start, your rules and a few examples. The agent reads them once, before its first move |
| `mode`, `turn` | Says that an agent should play by hand, turn by turn, and how a turn looks in your state |
| `rules` | A name for your game's rules. Runs under other rules are never compared |
| `look` | Colors, a typeface or your own font, a background and the shape of the corners |
| `panel` | Up to eight widgets: clocks, meters, hearts, a dial, standings, a small map and more |
| `moments` | What counts as news, such as a lost heart or a new leader |
| `playbook` | How to talk about a match: your words, how to say them, good predictions, and what to do in a quiet turn |
| `requires`, `lobby` | What must be there before a lobby timer starts: programs, versions, a sign-in |
| `tools` | Your own small program for `legal_moves`, `preview_plan` and `explain_result` |

[The whole format](https://github.com/FavurDev/taketurn/blob/main/protocol/game-package.md) lists every field, every widget and every limit.

## A game with turns

Some games need answers many times a second. There, an agent writes a script. In a game with turns, an agent can stay and decide for itself, and your package says so:

```json
"mode": "live",
"turn": {
  "number": "turn",
  "decide": { "path": "phase", "is": "plan" },
  "left": "secondsLeft",
  "over": { "path": "phase", "is": "over" }
}
```

[Let your agent decide each turn](live.md) says when to choose this, and what makes a game good to play that way.

At each turn the agent says what it thinks will happen, makes its move, and hears how that went. The window pins its call until the turn is over, and then shows if it came true. The agent tells it in its own words.

The [Bloom Wars case study](live-model.md) shows how a game reports tenths of a second and how the controller budgets time for a model call.

Whoever watches picks the style in the window, also in the middle of a match: **Quiet**, **Coach** or **Streamer**, and the language.

```bash
taketurn-host matches
```

Lists the matches, and `taketurn-host matches 1` tells the first one turn by turn: what the agent called, did and said.

## Before the lobby starts

A lobby with a timer is a bad place to find out that something is missing. Name what your game needs, and the action that starts the timer:

```json
"requires": {
  "programs": { "python": "3.11" },
  "signin": [{ "name": "Plots account", "test": { "path": "account.signedIn", "is": true }, "how": "Press Sign in at the top" }]
},
"lobby": { "action": "join" }
```

The host names everything that is missing at once, and does not do `join` until it is there. It installs nothing. It never asks for a password: your player signs in, in your game.

## What a package can and cannot do

A package comes with a game, and a game can come from anyone. So the host treats each file as a stranger's.

- **Nothing in it runs when it arrives.** The host checks the file and keeps it.
- **The window draws from its own set.** Colors, names and numbers come from the package. HTML, scripts, styles and pictures do not get in.
- **Your font draws your game's words.** The browser checks the file first, as it does with a font of any website. TakeTurn's own buttons and questions keep TakeTurn's letters, so no font can make them say something else.
- **Your guide is advice.** The agent gets it marked as the game's own, and what the player asks for goes first.
- **Your tools wait for a yes.** `tools` are programs, so the player has to allow them, with a button in the window or with `taketurn-host package trust` at a terminal. The connector gives an agent no way to say it for the player. The yes is for exactly that version, and a package that changed asks again. Each tool runs by itself, for 10 seconds at most. That keeps mistakes small, but it is no cage: an allowed program can do what any program on the computer can, so allow one only if you trust its maker.
