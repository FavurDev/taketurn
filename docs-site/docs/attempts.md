---
title: Rewind a run, and save the good one as a test
description: Go back to two seconds before the player died, and give him another go. When he lands the jump, keep that run as a test, with no agent running.
---

# Rewind a run, and save the good one as a test

Go back to two seconds before the player died, and give him another go. When he finally lands the jump, keep that run as a test, and he has to land it again after every change you make, with no agent running.

![A bar reads PLAYING A RECORDING, then YOUR AGENT'S SCRIPT PLAYING. The new rule lights up and the hero walks clear of two giant feet.](assets/pictures/docs-handover.webp){ width=820 height=578 }

This is Colossus, our own game. The recording of a lost fight plays first. Then the script takes over with one new rule, and the feet miss.

[TakeTurn](index.md) is a free Python library and a tool that runs your agent's rules.

## One attempt

An attempt is one try, from the start of the game to a win or a loss. The commands on this page play Rink, a tiny game we wrote for these docs: a player on a round floor, a big enemy that follows, and rollers to jump. Its first script has one rule, `Otherwise, keep moving`.

```bash
taketurn-host run --seed 1
```

The host prints the whole attempt. These are the lines to read first:

<div class="out" markdown>
```text
  "n": 1,
  "seed": 1,
  "seconds": 15.68,
  "result": "died",
  "killedBy": "a roller",
  "lastRule": "Otherwise, keep moving",
  "hash": "7c45ca75"
```
</div>

A roller ended it at 15.68 seconds, and the script had no rule for rollers. The next version is the script from [Write a script](scripts.md#a-whole-script), with a rule for health, one for the big enemy and one for rollers. `run` keeps the last seed, so it is the same fight:

```bash
taketurn-host run
```

<div class="out" markdown>
```text
  "n": 2,
  "seed": 1,
  "seconds": 30,
  "result": "won"
```
</div>

`taketurn-host attempts` lists them all, and `taketurn-host attempts --last 5` lists the last five.

## Many fights in a row

A seed is the number that decides every random choice in a game. `--keep-trying` counts it up, so each attempt is a new fight:

```bash
taketurn-host run --keep-trying --times 2
```

<div class="out" markdown>
```text
Attempt 3, seed 1: won at 30 s.
Attempt 4, seed 2: won at 30 s.
```
</div>

Without `--times`, it stops at the first win. Add `--hold-seed` to stay in the same fight. To pick the fights yourself and get a table, use `run --seeds 1-5`: [Compare two scripts](scripts.md#compare-two-scripts).

## Go back to a moment

Attempt 1 was lost at 15.68 seconds. This plays it again up to 11 seconds, then hands the player to the script as it is now:

```bash
taketurn-host run --from 1 --at 11
```

<div class="out" markdown>
```text
  "n": 5,
  "seconds": 30,
  "result": "won",
  "from": {
    "attempt": 1,
    "at": 11.0
  }
```
</div>

It is one attempt with two halves: the old moves, then the new rules. So your agent can work on the hard part and skip the part it has already beaten. Add `--fast` to get there at once.

## Watch a run again

```bash
taketurn-host replay 1
```

<div class="out" markdown>
```text
Replayed attempt 1. Same ending: 7c45ca75.
```
</div>

The code at the end is the end hash. The game works it out from everything in the game at the last step, so two runs with the same hash ended the same way. `--speed 0.25` plays it slowly, and `--fast` plays it with no waiting.

## Save the good run as a test

First fix the bug. Then save a run that went well:

```bash
taketurn-host test save dodge --attempt 2
```

<div class="out" markdown>
```text
Saved attempt 2 as taketurn/tests/test_dodge.py. It ends at 71c96a30.
```
</div>

That writes two files: the recording, `dodge.tape.json`, and `test_dodge.py`, a pytest file that the library writes from the run. Keep both with your code. To play every saved test again:

```bash
taketurn-host test
```

<div class="out" markdown>
```text
PASSED test_dodge, 71c96a30
```
</div>

### Green, red, green

Here is that test meeting a bug. In Rink, a health pack gives 40 health. We changed the 40 to a 4, opened the game again, and ran the test:

```bash
taketurn-host open
taketurn-host test
```

<div class="out" markdown>
```text
FAILED test_dodge, step 717
  11.95 s in. Saved ending 71c96a30. This run 9bc844e0.
  player.health: saved 90, now 54.
  Last input before it: step 716, move.
  Picture: .taketurn/tests/dodge/step-717.png
```
</div>

It names the step, the value that changed, and a picture of that moment. Steps count from 0. A test keeps your game's values about once a second, so the values it names are from just after that step. Then we put the 40 back, opened the game, and ran it once more:

<div class="out" markdown>
```text
PASSED test_dodge, 71c96a30
```
</div>

`taketurn-host open` loads your game's new code, so run it after each change to the game. Or leave `taketurn-host test watch` running, which does both by itself after each save: [Test your game after every change](howto.md#test-after-every-change).

When you change the game on purpose, save the test again, and it learns the new ending.

## Add a seed and a tape to your game

Playing live works in any game. Replays, saved tests and `--from` need three things from yours:

1. **Fixed steps.** The game moves forward in steps of the same length, however fast the screen is. Rink takes 60 a second. If yours takes another number, such as 20, put `stepsPerSecond: 20` in the tape, next to `steps`, and every time you see is right.
2. **A seed.** Every random choice comes from it, and `Math.random()` stays out of the rules.
3. **A tape.** The game writes down each input with its step, and can play the list again.

Ask your agent for it:

```text
Use TakeTurn to add a seed, fixed steps and a tape to my game, so I can save runs as tests.
```

A page need not write the tape itself. `taketurn-host add-endpoint . --for helpers` adds a file that has one. You tell it how your game starts, takes one input and makes one step:

```js
import { connectTakeTurn } from "./taketurn-endpoint.js";
import { recordTape } from "./taketurn-helpers.js";

const tape = recordTape({
  version: "1",                                            // a saved run replays only on the same one
  start: (seed) => newGame(seed),
  input: (name, ...args) => (name === "move" ? steer(...args) : jump()),
  step: () => step(1 / 60),
  state: () => ({ player, enemies, time, over, won }),
});

connectTakeTurn({
  name: "My Game",
  version: "1",
  state: tape.state,
  actions: {
    move: { about: "Walk. x and z from -1 to 1. Holds until changed", args: { x: "number", z: "number" }, run: (a) => tape.act("move", a.x, a.z) },
    jump: { about: "Jump", run: () => tape.act("jump") },
  },
  tools: tape.tools,
});
```

Then call `tape.tick()` in your loop where you called `step()`, and let your own keys call `tape.act()` too. Five things to know:

- **`recordTape` starts the first run at once,** so it calls your `start` right there. Write it below the variables that `start` uses, or the page stops with an error such as `Cannot access 'world' before initialization`.
- **After the end, `tape.act` does nothing** until the next `reset`. So a key that starts a new run calls `tape.reset()`, and not `tape.act`.
- **`state` holds only values of the game.** The mark at the end of a run is made from it, so a clock of the computer in there makes every replay look different. It is read once for every step.
- **An input is numbers and text,** and it lands on the next step. If your game refuses an action, say so in `run`, before `tape.act`.
- **Levels:** write `levels: true` beside `start: (seed, level) => ...`, and `reset` takes a level too.

To write it yourself, or in another language, here is the whole tape for Rink. `start`, `step` and `state` are the game's own rules, in `rules.js`:

```js
// A tape is the seed and every input, each with the step it landed on. Play it again and you get the same fight.
import { start, step, state, SEED } from "./rules.js";

export const BUILD = "1";
let game, inputs, waiting, tape, moved, firstStepAt, done, broke, kept;

export const now = () => game;

export function reset(seed = SEED, playing = null) {
  game = start(seed);
  [inputs, waiting, tape, firstStepAt, done, broke] = [[], [], playing, null, null, 0];
  moved = "";
  kept = { marks: [], states: [] };
}

// An action from a key or from the host waits here for the next step.
export function act(name, ...args) {
  if (tape) return;
  const key = name === "move" && args.join();
  if (key === moved) return;  // the same move again changes nothing
  if (name === "move") moved = key;
  waiting.push([name, ...args]);
}

// Call this 60 times a second. It is the one place that calls step().
export function tick() {
  if (game.over || done || broke) return;
  firstStepAt ??= Date.now();
  let actions = waiting;
  waiting = [];
  if (tape) actions = tape.inputs.filter(([at]) => at === game.step).map(([, name, args]) => [name, ...args]);
  for (const [name, ...args] of actions) inputs.push([game.step, name, args]);
  broke = 1;  // a step that throws stays on the tape, so a replay breaks the same way
  step(game, actions);
  broke = 0;
  if (tape?.marks) kept.marks.push(hash());
  if (tape?.states && game.step % tape.states === 0) kept.states.push([game.step, state(game)]);
  if (game.over || game.step === tape?.steps) done = result();
  else if (tape && game.step === tape.until) tape = null;  // from here on, live inputs again
}

export const control = () => (tape ? "tape" : "script");

export const getTape = () => ({ game: "rink", build: BUILD, seed: game.seed, level: 1, steps: game.step + broke, firstStepAt, inputs });

export function playTape(asked) {
  reset(asked.seed, asked);
  if (!asked.fast) return { started: true };
  const stop = asked.until || asked.steps;
  while (game.step < stop && !done) tick();
  return result();
}

export const result = () => ({
  done: Boolean(done || broke) || game.over, hash: hash(),
  summary: { won: game.won, seconds: state(game).time, killedBy: game.killedBy },
  ...(kept.marks.length ? { marks: kept.marks } : {}), ...(kept.states.length ? { states: kept.states } : {}),
});

// A short code made from everything in the game. Two runs that end the same have the same one.
function hash() {
  let code = 0x811c9dc5;
  for (const letter of JSON.stringify(game)) code = Math.imul(code ^ letter.charCodeAt(0), 0x01000193);
  return (code >>> 0).toString(16).padStart(8, "0");
}
```

The page calls `tick()` 60 times a second, and the keys call `act()`. Then the endpoint offers the tape to the host:

```js
  tools: {
    reset: { about: "Restart and go straight into play", args: { seed: { type: "number", default: 1 } }, run: (a) => tape.reset(a.seed ?? 1) },
    get_tape: { about: "The inputs of this attempt", run: () => tape.getTape() },
    play_tape: {
      about: "Play a tape again",
      args: {
        seed: "number", level: { type: "number", default: 1 }, steps: "number", inputs: { type: "array" },
        fast: { type: "boolean", default: false }, until: { type: "number", default: 0 }, speed: { type: "number", default: 1 },
        marks: { type: "boolean", default: false }, states: { type: "number", default: 0 },
      },
      run: (a) => tape.playTape(a),
    },
    tape_result: { about: "How the tape ended", run: () => tape.result() },
  },
```

Two values more go in the state: `step`, and `control`, which is `tape` while a recording plays and `script` the rest of the time.

## What is in the folder

The host keeps its records in `.taketurn/`, in your game's folder. Git leaves it out by itself. A minute of play takes about 1 MB, or 4 MB in a game that shares a crowd. You can delete attempts you no longer need.

| File | What it holds |
|---|---|
| `attempts/2.json` | The attempt: how long, how it ended, the last rule |
| `attempts/2.log.jsonl` | Each rule as it fired, and each action when it changed, with its time |
| `attempts/2.states.jsonl` | The whole state, about 10 times a second and at each loss. The last line is how it ended |
| `attempts/2.tape.json` | The recording |
| `versions/` | Every version of your script, as you saved it |
| `tests/dodge/failure.json` | After a test goes red: the step and the values that differ |
| `tests/dodge/step-717.png` | The picture of that step |

Python errors from the library carry a code, `TT-` and three digits. [When it doesn't work](trouble.md) lists the ones you may meet.
