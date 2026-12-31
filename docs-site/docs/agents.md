---
title: Connect your coding agent to your game
description: Your coding agent can lose to your boss, read how it lost, change a rule and go back in, all while you make lunch. Here is how to connect it by hand.
---

# Connect your coding agent to your game

Your coding agent can lose to your boss, read how it lost, change a rule and go back in, all while you make lunch. Setup introduces them to each other, and this page is for doing it by hand.

[TakeTurn](index.md) is a free Python library and a tool that runs your agent's rules.

Your coding agent controls TakeTurn through a small connector that comes with `taketurn-host`. A connector is a program that gives an agent a list of tools to call. An agent that can type commands can do the same work with [the commands](commands.md), so use whichever you like.

Set up your game first: [by hand](index.md#set-it-up-by-hand), or with the setup sentence.

## Claude Code

Run this in your game's folder:

```bash
claude mcp add --transport stdio taketurn --scope project -- taketurn-host mcp
```

<div class="out" markdown>
```text
Added stdio MCP server taketurn with command: taketurn-host mcp to project config
```
</div>

It writes a small file, `.mcp.json`, in your game's folder. Then check it:

```bash
claude mcp get taketurn
```

The answer says `Connected`. Start Claude Code in that folder, and say yes if it asks whether to use `taketurn`.

## Another agent

The connector works over standard input and output, with MCP, the Model Context Protocol. An agent that takes connectors of that kind needs two things from you:

| Setting | Value |
|---|---|
| Command | `taketurn-host` |
| Argument | `mcp` |

Start it in your game's folder, where `taketurn.json` is.

## Ask for something

> Use TakeTurn to beat my game. After the first win, play 10 seeds, fix the rules that lost, and play them again.

Your agent opens the game, reads what each value means, writes a script and plays it. After a loss it reads what ended the run, changes a rule and plays again.

A seed is the number that decides every random choice in a game, so ten seeds are ten different fights. They show that the script can play your game, whatever happens in it. Ask for rules that read where things are now, and keep out any time or place from a single run: [Write for any fight, and play ten](scripts.md#play-ten-seeds).

## Script or live

`open_game` tells your agent which way a game wants to be played.

- **With a script.** The agent writes rules, plays them, reads what went wrong and changes one. This is the usual way, and the one for a game that needs answers many times a second.
- **Live.** The agent stays in the match and decides each turn: it waits for the turn, says what it thinks will happen, makes its move, and tells how that went. This is for a game that leaves about ten seconds or more for a move, where the reason for it is in what a rival just did or said. [Let your agent decide each turn](live.md) shows how, with a game to try it on.

A game picks live with [its package](packages.md#a-game-with-turns). You have the last word: put `"mode": "live"` or `"mode": "script"` in `taketurn.json`.

See [Let a model decide each turn](live-model.md) for the Bloom Wars playtest, including how the agent handles a missing receipt.

## The tools

Most of them do the same as the command with that name, and each one gives your agent the answer as data.

| Tool | What your agent does with it |
|---|---|
| `open_game` | Opens the game and connects |
| `agent_account` | Says if it has an account of its own at a site such as [Spawn](spawn.md), or makes one after your yes |
| `check` | Proves the connection with one small move, and names each action that seems to do nothing |
| `describe` | Reads what each value and action means |
| `get_state` | Reads the game's values, or one of them, or looks at a picture of the window |
| `act`, `act_many` | Does one action, or many in a row, and reads the state after each |
| `wait_for_turn` | In a live game: waits until there is something to decide, and hears what happened since |
| `predict`, `resolve_call` | Says what it thinks will happen, and the window pins it. The host checks it, or the agent says how it went |
| `comment` | Says one line about the match, which the window shows |
| `game_tool` | Asks the game's own tool, once you have allowed it |
| `preflight` | Reads what the game needs on this computer, and what is missing |
| `matches` | Reads how the live matches went, or one of them turn by turn |
| `history` | Reads which actions it did by hand, and what your game answered |
| `write_script` | Saves the script. If a run is on, the new rules play at once |
| `try_script` | Checks a script, or asks what it would do in a saved run. It plays nothing |
| `help_rules` | Reads how rules work, and every helper |
| `run` | Plays the script, or two scripts on the same seeds with a table at the end |
| `stop` | Stops the script and lets go of every key |
| `reset` | Starts the game again, on a seed it picks |
| `attempts` | Reads how the last runs ended, what happened in one, or how many each version of the script won |
| `replay` | Plays a saved run again |
| `save_test` | Keeps a good run as a test |
| `run_tests` | Loads your game's newest code and plays every saved test, like `test watch --once` |
| `watch_tests` | Plays the tests again after each change to the game |
| `test_results` | Gets the result of its last change, with a picture of the step that broke |
| `record` | Films a run |
| `export` | Makes a finished clip, with one run or two |

Three commands stay with you: `allow`, which lets a page at a public address connect, [`package trust`](packages.md#what-a-package-can-and-cannot-do), which lets a game's own tools run, and `shutdown`. To send a run as one file, use [`bundle`](howto.md#one-file-bug-report).

The TakeTurn library can also read values from an app that runs its own MCP server. The [Desktop games](native.md#read-live-state) page shows how.
