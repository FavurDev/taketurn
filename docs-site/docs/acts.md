---
title: Press Space, or turn off gravity
description: A script can press Space like any player, or use your game's own controls behind the scenes. Here is when to use each.
---

# Press Space, or turn off gravity

A script can press Space like any player, or reach behind the scenery and turn off gravity. One is the player's door and one is the stage door, and both are open.

![The W, A, S, D and Space keys under a boss fight. Keys light up as the hero runs and dashes clear of the giant's foot.](assets/pictures/docs-keys.webp){ width=820 height=602 }

This is Colossus, our own game. Each key lights up as TakeTurn presses it, beside the rule that asked for it.

[TakeTurn](index.md) is a free Python library and a tool that runs your agent's rules.

| `acts` | How an action reaches your game | Use it when |
|---|---|---|
| `driver` | Through the function you named in the endpoint file. Your game's own rules still apply | You want exact control, or your game's window sits behind others. This is what you get if you choose nothing |
| `keys` | As real key presses in your game's window, the same ones your players press | You want to test the controls too, from the key to the jump |
| `both` | `move` as real keys, and everything else through the driver | You want real movement and exact timing for the rest |

A driver is the function in your game that does the action when the host asks. You write it once, in [the endpoint block](game.md).

## Name your keys

Real keys need one more thing in `taketurn.json`: which key does what.

```json
{
  "name": "Stomp",
  "url": "http://localhost:5173",
  "start": "npm run dev",
  "script": "taketurn/script.py",
  "acts": "keys",
  "keys": {
    "move": { "axes": { "x": ["a", "d"], "z": ["w", "s"] } },
    "jump": { "button": "space" }
  }
}
```

- `axes` takes two keys for each direction: the one that goes down in value, then the one that goes up. Here `a` is left and `d` is right.
- `button` is one key, pressed and let go.
- `hold` keeps that key down longer, for a high jump or a raised shield. `"jump": { "button": "space", "hold": 0.2 }` holds it for 0.2 seconds. With `"hold": true`, your action's own `seconds` decides.
- A key is one letter, one digit, or one of these names: `left right up down space enter escape esc shift tab backspace delete ctrl control alt`.

Your players' keys stay as they are. This list tells the host which ones to press. It is worth writing with `driver` too: the window and the videos light these keys up as the script plays, and without the list they show none. `taketurn-host help keys` prints this part offline. When you turn real keys on, it names every action that has no key yet.

## Change it while the game plays

```bash
taketurn-host acts keys
```

<div class="out" markdown>
```text
Using keys.
```
</div>

The attempt goes on. The host lets go of every key first, so nothing stays held down.

You can choose as you start a run, too, and it stays on for the runs after it:

```bash
taketurn-host run --acts keys
```

## Keep the window in front

Real keys go to the window in front, as yours do. So with `keys`, leave your game's window in front while the script plays. `taketurn-host open` puts it there, and `taketurn-host attempts --last 1` says in its notes when another window got in the way. With `driver` it can sit behind other windows.

If your system asks whether the terminal may press keys, choose Allow.

## Turn off gravity

An action can be anything your game can do. A key press can only do what a player does, and the driver can also reach the stage: a slower clock, a lower gravity, a boss that starts on his last bit of health. Put it in the endpoint file as a tool:

```js
tools: {
  gravity: {
    about: "Change gravity. 1 is normal",
    args: { amount: { type: "number", default: 1 } },
    run: ({ amount }) => game.setGravity(amount),
  },
},
```

Keep the actions a player has under `actions`, and the ones only a tester needs under `tools`. Then a script that plays by the player's rules is easy to tell from one that sets up a scene.
