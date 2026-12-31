# Game packages

A game can bring a package for `taketurn-host`. The package makes the host fit that game: it teaches the agent to play, gives the window the game's own look, and says how to talk about a match. The wire and the file are in [protocol/game-package.md](../../../protocol/game-package.md). This page says what we chose and why.

## What is in it

One ZIP, with `taketurn-package.json` at its root. Every part is optional but the first.

| Part | What it does | Code |
|---|---|---|
| `id`, `name`, `version`, `rules` | Names the package, and the version of the game's rules | `packages.py` |
| `mode` | `script`: rules play the game. `live`: an agent stays and decides each turn | `packages.py` |
| `guide` | A quick start, the rules and examples, for the agent | `guide.py` |
| `look`, `panel`, `moments` | Colors, a face, a background, widgets, and what counts as news | `look.py` |
| `playbook` | How to tell the story: words and how they sound, good calls, what to do in a quiet turn | `guide.py` |
| `requires`, `lobby` | What must be there before the lobby timer starts, and the action that starts it | `preflight.py` |
| `tools` | `legal_moves`, `preview_plan` and `explain_result`, as one program | `tools.py` |

The wire has two resources, a small manifest (size and SHA-256) and the archive. Everything else is in one described file inside the archive, so a new part never changes the wire.

A mistake in one part leaves out that part and says so. The rest still works. `taketurn-host package check <folder>` shows the same notes to the maker.

## Who may do what

The files come from a game, so the host treats them as a stranger's.

- **Installing writes files and nothing else.** No code is run or imported, and nothing is installed. The host reads its own parts from the checked ZIP each time, never from the unpacked copy, so a change to that copy changes nothing.
- **A look is data.** Colors are hex numbers, and a pair that is hard to read is refused. Faces, backgrounds and widgets are names from a fixed list that the host draws. No HTML, JavaScript, CSS or picture from a package reaches the window. A font does, since a game's letters belong to the game and not to the host. Chrome's own check for fonts of websites stands before it, and it draws the game's words only. A font can draw one word as another, so it never gets the host's bar, its buttons or the question if tools may run.
- **Words are a suggestion.** They reach the agent under `fromTheGame`, with a note that the player's own wishes come first. They never join the host's own instructions.
- **Tools are code.** They run only after a person approves that exact SHA-256, at a terminal or in the host's window. One changed byte asks again. They run in a process of their own, with a time limit, and with none of the player's environment. The connector has no tool that approves. An approved program can still do what any program can, and the question says so.
- **Sign-in is only looked at.** The host says what is missing and where to do it. It never asks for a password or a token.

## Two ways to play

The introduction that an agent gets from `taketurn-host mcp` comes before any game is open, so it names both ways, and `open_game` and `describe` say which one this game wants.

- **script**, as before: write rules, run, read why it lost, change one rule.
- **live**: `wait_for_turn` answers when there is something to decide. The agent says what it thinks will happen (`predict`), acts, waits, reads how that went, and says it in its own words (`comment`). It stays until the match is over.

A prediction is checked against the game's state by the host, so nobody marks their own work. One without a check stays open until the agent says how it went.

`describe` gives the whole brief once. `get_state` and `wait_for_turn` add only the news: what just happened, the last prediction, and a question that is still open.

The player picks Quiet, Coach or Streamer and the language, in the window or with `taketurn-host commentary`. The agent hears of a change at its next look.

## What is saved

Each attempt and each live match keeps the package's id, version, SHA-256 and `rules`. Runs are compared only under the same `rules`. When they differ, the answer says so.

## Old games and old hosts

- A game with no package, or with one that fails, plays as before. The failure is in `taketurn-host package`.
- An older endpoint file says it has no resources, and that is the end of it.
- An older host never asks for resources, so a game with a package works in it too.
- A game whose endpoint cannot offer resources can name a folder in `taketurn.json`: `"package": "taketurn/package"`.
- A package never changes a game's rules, numbers or random draws, so saved runs replay to the same end.
