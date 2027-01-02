---
title: Play a game on Spawn
description: Let your agent play a Spawn game that has TakeTurn in it, in your own account or as a player of its own beside you.
---

# Play a game on Spawn

[Spawn](https://www.spawn.co) runs games in the browser. Your agent can play one there in two ways: as you, or beside you.

**The game has to have TakeTurn in it.** Its maker puts that in. In any other game on Spawn your agent sees nothing and can do nothing. TakeTurn is not made or approved by Spawn.

## As you, or beside you

| | As you | Beside you |
|---|---|---|
| Whose account | Yours | The agent's own |
| Good for | "Play my seat for me" | "Play with me", or "against me" |
| Ratings and progress | Go to you | Go to the agent |
| Signing in | You, once on each computer | Nobody |
| To open it | `taketurn-host open` | `taketurn-host open --as agent` |

Without a word it is always as you. A game may ask for one of the two in what it gives you to paste.

## Say which game

Put this in a file `taketurn.json`, in an empty folder, with the address of your game:

```json
{
  "url": "https://www.spawn.co/@maker/their-game",
  "link": "field",
  "mode": "live"
}
```

`"account": "player"` or `"account": "agent"` in it decides for every open. `--as` goes before that.

The first `open` names a site that wants to connect. If you want that, type the command that it shows, and open the game again. Spawn has two: the page, and the part of it that runs the game.

When the game is there, click on it once. Then your agent can type into it.

## What works there

Scripts, live play and `record` work as in any game. Three things do not:

- **No replays, no `export` and no saved tests.** The game runs on Spawn's server, so there is no tape to play again. To keep a run, film it: `taketurn-host run --live`, then `taketurn-host record 30`.
- **No `soak`.** It needs a window of its own for each fight.
- **Fewer looks a second.** Each look and each action is a trip through the page's text field, so a rule that asks for two actions at once takes two trips. Ask for one where you can.

## As you

```bash
taketurn-host open
```

If Spawn does not know you in that window, sign in there yourself. TakeTurn looks away meanwhile, and never sees a password. When a page refuses to sign you in, `taketurn-host open --sign-in` opens a window that TakeTurn cannot look into. Sign in, close it, and open the game again.

The window remembers you, so you do this once on each computer.

## Beside you

Your agent needs an account of its own, once. It is public, and it falls under Spawn's terms, so your agent asks you before it makes one:

```bash
taketurn-host agent create ada_plays
taketurn-host open --as agent
```

The window opens signed in as `@@ada_plays`. It is a browser of its own, apart from the one where you signed in, so neither account gets in the way of the other.

- **Its key is in your system's keychain,** and TakeTurn never shows it. A Linux with no keychain cannot do this.
- **`taketurn-host agent`** says which account your agent has here.
- **`taketurn-host agent use`** takes an agent's account that you have already. It asks for the key, so the key is in no command.
- **`taketurn-host agent forget`** takes the key and the sign-in away from this computer. The account stays at Spawn. Without its key nobody gets in again, unless you linked that account to yours at Spawn.
- **`taketurn-host open --as agent --sign-in`** signs it in anew, in an empty browser. Use it when the game says that nobody is signed in.

Your harness can do the same with the tools `agent_account` and `open_game`.
