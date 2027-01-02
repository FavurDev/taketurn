---
title: Add TakeTurn to a browser game
description: Your agent can ask your game how much health the boss has left, in the middle of the fight. One file answers for your game, even from inside a canvas.
---

# Add TakeTurn to a browser game

Your agent can ask your game how much health the boss has left, in the middle of the fight, and get the exact number. One file answers for your game, even from inside a canvas, and your game never imports TakeTurn.

![A giant's foot in the air over the hero, and nine values from the game under it. boss.hitsIn counts down to zero and boss.inDanger turns true.](assets/pictures/docs-state.webp){ width=820 height=566 }

Nine values from Colossus, our own game, under the fight they describe. Your game chooses which values to share.

[TakeTurn](index.md) is a free Python library and a tool that runs your agent's rules.

## The file that answers

It is called an endpoint. It offers your game's values and moves by name. The host asks for one, and your game answers.

Copy it into your game's folder:

```bash
taketurn-host add-endpoint .
```

It lands in `src/` when your game has that folder, and beside your page when it does not. Then tell it what your game shares. This is the whole shape:

```js
import { connectTakeTurn } from "./taketurn-endpoint.js";

connectTakeTurn({
  name: "My Game",
  state: () => ({ /* the values to share */ }),
  about: { /* what a value means, in a few words */ },
  actions: { /* what the player can do */ },
  tools: { /* reset, and anything else a tester needs */ },
});
```

| Part | What to write |
|---|---|
| `state` | A function that returns plain data. Read your game in it, and change nothing |
| `about` | A short note for each value that needs one, such as `"0 to 100. The player dies at 0"` |
| `actions` | One entry for each thing the player can do: `about`, `args` and `run` |
| `tools` | `reset`, which starts the game again and goes straight into play |
| `ready` | Optional. Return `true` once your game has loaded |
| `letGo` | Optional. Lets go of the keys that your actions hold. It is called before each reset, and when the host has left, so the hero does not run on alone |
| `staysAwake` | Optional. `true` for a game that pauses when its window loses the focus. While the host plays, the game does not hear of that. Call `connectTakeTurn` before your game adds its own `blur` listener: one that was there first still hears it |
| `round` | Optional. `2` rounds every number in the state to two places |

## Choose what to share

Your game chooses which values to share. Start with what a good player looks at, about 5 to 15 values:

- Where the player is, and their health.
- Where each danger is, and how it moves.
- What there is to collect.
- `over`, which is true when the game has ended, won or lost, and `won`.
- `killedBy`, if your game knows it. Then every attempt says what ended it. Use the name of a thing, such as `a roller` or `the lava`: it stands in the sentence "lost at 12.4 s, by a roller".

Three names belong to TakeTurn: `held`, `control` and `crash`. Give your own values other names. `taketurn-host check` tells you if one clashes.

Use `x` and `z` for the floor. In a game seen from above, `z` is down the screen. In a game seen from the side, `z` is the height on screen, and `move` needs only `x`. The [helpers](scripts.md#helpers) expect these names.

## Name what the player can do

Use the words a player would use: `move`, `jump`, `dash`. Send each action through your game's own input code, so its rules still apply. If the player can jump only from the ground, so can the script.

`move` holds until it changes, as a held key does. While it goes on, the host sends the same `move` again twice a second.

A rule asks for its action at every read, more than 100 times a second, for as long as it is true. So make asking twice the same as asking once: a jump that has begun goes on, and a second ask does not start it over.

## A full example

=== "Three.js"

    Put this at the end of `src/main.js`, which imports `game`, `start` and `step` from the game's own code. The script on [Write a script](scripts.md#a-whole-script) plays it.

    ```js
    const steer = { x: 0, z: 0 };  // zero when nobody but the player steers

    if (import.meta.env.DEV) {
      const { connectTakeTurn } = await import("./taketurn-endpoint.js");
      connectTakeTurn({
        name: "Stomp",
        state: () => ({
          player: { x: game.player.x, z: game.player.z, health: game.health, canJump: game.player.y === 0 },
          big: { x: game.big.x, z: game.big.z },
          rollers: game.rollers.map(({ x, z }) => ({ x, z })),
          pack: game.pack && { x: game.pack.x, z: game.pack.z },  // null when there is none
          time: game.time,
          over: game.phase !== "play",
          won: game.phase === "won",
        }),
        about: { "player.health": "0 to 100. The player dies at 0" },
        actions: {
          move: {
            about: "Walk. x and z from -1 to 1. Holds until changed",
            args: { x: "number", z: "number" },
            run: ({ x, z }) => { steer.x = x; steer.z = z; },
          },
          jump: { about: "Jump, if on the ground", run: () => { jump = true; } },
        },
        tools: {
          reset: {
            about: "Restart and go straight into play",
            run: () => { steer.x = steer.z = 0; start(); },
          },
        },
      });
    }
    ```

    Then add `steer` where the game reads its keys. `held` and `jump` are the game's own, and it reads `jump` once a frame:

    ```js
    step(dt, {
      x: held("KeyD", "ArrowRight") - held("KeyA", "ArrowLeft") + steer.x,
      z: held("KeyS", "ArrowDown") - held("KeyW", "ArrowUp") + steer.z,
      jump,
    });
    ```

=== "Phaser"

    Put this at the end of `src/main.js`. Phaser reads the keyboard, so each action presses the key a player would press. A tap lasts 100 milliseconds, so no frame misses it.

    ```js
    if (import.meta.env.DEV) {
      const { connectTakeTurn } = await import("./taketurn-endpoint.js");
      const play = () => game.scene.getScene("play");
      const ended = () => game.scene.isActive("end");
      const items = (group) => (ended() ? [] : group.getChildren().map(({ x, y }) => ({ x, z: y })));
      const press = (keyCode, down) =>
        window.dispatchEvent(new KeyboardEvent(down ? "keydown" : "keyup", { keyCode }));
      const [LEFT, RIGHT, SPACE] = [37, 39, 32];
      let up; // a second ask holds the key a little longer, and never starts the jump over

      connectTakeTurn({
        name: "Coin Run",
        ready: () => Boolean(play()?.player),
        state: () => ({
          player: { x: play().player.x, z: play().player.y },
          coins: items(play().gold),
          slimes: items(play().slimes),
          lives: play().lives,
          over: ended(),
          won: ended() && game.scene.getScene("end").scene.settings.data.won === true,
        }),
        about: { "player.x": "Pixels from the left. The flag is at the right" },
        actions: {
          move: {
            about: "Run. x below 0 is left, above 0 is right. Holds until changed",
            args: { x: "number" },
            run: ({ x }) => { press(LEFT, x < 0); press(RIGHT, x > 0); },
          },
          jump: {
            about: "Jump, if on the ground",
            run: () => { press(SPACE, true); clearTimeout(up); up = setTimeout(press, 100, SPACE, false); },
          },
        },
        tools: {
          reset: {
            about: "Restart and go straight into play",
            run: () => {
              for (const key of [LEFT, RIGHT, SPACE]) press(key, false);
              game.scene.stop("end");
              game.scene.start("play");
            },
          },
        },
      });
    }
    ```

=== "Plain canvas"

    Put this in your page, after the game's own script. A module can use the game's top-level names, such as `ship` and `keys`, as they are.

    ```html
    <script type="module">
    import { connectTakeTurn } from "./taketurn-endpoint.js";

    const spot = ({ x, y }) => ({ x, z: y });
    connectTakeTurn({
      name: "Star Catcher",
      state: () => ({
        player: spot(ship),
        stars: things.filter((one) => one.kind === "star").map(spot),
        rocks: things.filter((one) => one.kind === "rock").map(spot),
        lives,
        caught: stars,
        over: mode !== "playing",
        won: mode === "won",
      }),
      about: { "player.x": "32 to 568, left to right" },
      actions: {
        move: {
          about: "Steer. x below 0 is left, above 0 is right. Holds until changed",
          args: { x: "number" },
          run: ({ x }) => { keys.ArrowLeft = x < 0; keys.ArrowRight = x > 0; },
        },
      },
      tools: {
        reset: { about: "Restart and go straight into play", run: () => { keys.ArrowLeft = keys.ArrowRight = false; newGame(); } },
      },
    });
    </script>
    ```

## Keys that let go by themselves

A game that reads the keyboard needs the same few lines each time: press, hold for a while, let go, and do nothing when asked twice. They are written already, in a second file that you may add:

```bash
taketurn-host add-endpoint . --for helpers
```

```js
import { connectTakeTurn } from "./taketurn-endpoint.js";
import { holdKeys } from "./taketurn-helpers.js";

const keys = holdKeys({ left: "KeyA", right: "KeyD", up: "KeyW", down: "KeyS" });
connectTakeTurn({
  name: "My Game",
  state,
  letGo: keys.letGo,
  staysAwake: true,
  round: 2,
  actions: {
    move: { about: "Walk. x and z from -1 to 1. Holds until changed", args: { x: "number", z: "number" }, run: keys.move },
    jump: { about: "Jump, if on the ground", run: () => keys.press("Space") },
    block: { about: "Hold the shield up", args: { seconds: "number" }, run: ({ seconds }) => keys.hold("KeyB", seconds) },
  },
});
```

- `press` is one tap of 0.1 seconds. While the key is down, asking again changes nothing.
- `hold` lasts as long as you say, and `move` until it changes.
- `letGo` lifts every key that these three hold. It also runs when the page is left.
- Keys have the names a browser gives them in `event.code`. The events go to the page's `body`. If your game listens on its canvas, add `target: canvas`.

The same file has [a tape](attempts.md#add-a-seed-and-a-tape-to-your-game), so your game can play a run again.

## Keep it out of what you publish

`import.meta.env.DEV` is how Vite says "this is my own computer". It keeps the code out of the game you publish.

Now open the game and prove the connection:

```bash
taketurn-host open
taketurn-host check
```

<div class="out" markdown>
```text
player.x went from 0.00 to 3.14. It works.
```
</div>

The lines after that one name each action that seems to do nothing. [What `check` does](commands.md#open-and-check).

## Start on any level

Give `reset` a `level`, and a script can play each level by itself:

```js
reset: {
  about: "Restart and go straight into play",
  args: { level: { type: "number", default: 1, minimum: 1, maximum: 5 } },
  run: ({ level }) => game.restart(level),
},
```

Then pass the level to a run:

```bash
taketurn-host run --level 3
```

Give it a `seed` in the same way, and the same seed brings back the same fight. [Attempts and tests](attempts.md) shows a whole game that does.

## When it is asleep

The file does nothing without `?taketurn=1` in the address, and `taketurn-host open` adds that for you. To see it asleep, open your game as your players do and look at the network panel in Chrome's developer tools: there is no call to `127.0.0.1`.

When it is awake:

- The host listens on `127.0.0.1`, which only your own computer can reach.
- Every connection needs a fresh token, and a wrong one is closed.
- The host checks which page is asking before it answers.

## Names every game shares

The file also answers to `taketurn.state`, `taketurn.reset` and `taketurn.readiness`, the three names in the library's baseline profile. So the library's own tests can read your game too.

<div class="two" markdown>

**Not a browser game?**

A game in Godot, Rust, Python, C#, C++, Java or Go gets [a file of its own](engines.md), and your agent plays it by the same rules.

To test a desktop game from Python with the library alone, copy the example endpoint for your language: we test one in C#, C++, Python, TypeScript, Java, Go and Rust. There is no SDK to install.

[The seven examples](https://github.com/FavurDev/taketurn/tree/main/fixtures/ttic) and [the authoring guide](https://github.com/FavurDev/taketurn/blob/main/docs/ttic/authoring-guide.md) are in the TakeTurn repo. Then go to [Desktop games from Python](native.md).

</div>
