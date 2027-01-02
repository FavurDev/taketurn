---
title: Send a bug that acts itself out
description: Your teammate opens one file, and your bug walks on stage and does its trick, every time, on cue. Learn to send one here.
---

# Send a bug that acts itself out

Your teammate opens one file, and your bug walks on stage and does its trick, every time, on cue. Learn to send one here, then keep a good run as a test, film two heroes side by side, find the spot where your script loses, and hear where a new player gets stuck in your story.

[TakeTurn](index.md) is a free Python library and a tool that runs your agent's rules.

- [Test your game after every change](#test-after-every-change)
- [Send a bug as a file someone else can replay](#one-file-bug-report)
- [Make a clip of two runs side by side](#export-a-clip)
- [Play many fights at once, and see where you lose](#play-many-fights)
- [Let your agent play a story, and hear where a new player gets stuck](#play-a-story)

Your agent can do all five when you ask, and you can type them yourself. In the first three, the outputs come from Rink, the tiny game in [Attempts and tests](attempts.md): attempt 1 lost, and attempt 2 won. Your game needs [a seed and a tape](attempts.md#add-a-seed-and-a-tape-to-your-game), so that a saved run plays the same way again.

## Test your game after every change { #test-after-every-change }

You get an answer after each save: your game still plays the way it did, or this is the step where it changed. With your game open, keep a good run as a test, then start the watch:

```bash
taketurn-host test save dodge --attempt 2
taketurn-host test watch
```

<div class="out" markdown>
```text
Saved attempt 2 as taketurn/tests/test_dodge.py. It ends at c28a569e.
Watching rink, with 1 test. Ctrl+C stops it.
PASSED test_dodge, c28a569e
```
</div>

Now work on your game. In Rink a health pack gives 40 health. We changed the 40 to a 4 and saved, then put the 40 back and saved again:

<div class="out" markdown>
```text
FAILED test_dodge, step 717
  11.95 s in. Saved ending c28a569e. This run 4bfd5ece.
  player.health: saved 90, now 54.
  Last input before it: step 717, move.
  Picture: .taketurn/tests/dodge/step-717.png
  Changed since the last green round: rules.js
PASSED test_dodge, c28a569e
```
</div>

A red test names the step, the value that changed, the file you saved, and a picture of that moment. The host watches your files and plays the tests. Each test is the pytest file that the library wrote from your run. It all works with no agent running.

![A terminal under a boss fight. taketurn-host test prints PASSED, then FAILED test_dodge with the step number after the game was changed.](assets/pictures/howto-test.webp){ width=820 height=764 loading=lazy }

The same in Colossus, our own game. We made the hero's dash a fifth shorter, and the test names the step where the fight changed.

If your agent uses [the host's connector](agents.md), it asks for the result after each of its own changes, and gets the same answer with the picture.

A saved test plays one fight again exactly, so it tells you when your game changed. To see how well your script plays, give it new fights: `taketurn-host run --seeds 1-10 --wait` plays ten, each on its own seed. Fix the rules that lost, and play all ten again. [Write for any fight, and play ten](scripts.md#play-ten-seeds) shows how.

To watch only one folder, add `"watch": ["src"]` to `taketurn.json`.

## Send a bug as a file someone else can replay { #one-file-bug-report }

Your teammate sees the bug happen on their own screen. When your game throws an error, the host saves the run by itself. We put a bug in Rink that breaks it when the player picks up a health pack, and played:

```bash
taketurn-host run
```

The end of the attempt says what broke and where:

<div class="out" markdown>
```text
  "crash": {
    "message": "TypeError: Cannot read properties of undefined (reading 'packs')",
    "where": "rules.js:70",
    "step": 717,
    "t": 11.95
  }
```
</div>

The file carries your game with it, so tell `taketurn.json` once how to build it:

```json
"build": { "command": "npm run build", "out": "dist" }
```

Then pack the run:

```bash
taketurn-host bundle
```

<div class="out" markdown>
```text
Packed rink-3.ttrun, 0.1 MB. It crashed at step 717.
Play it anywhere with: taketurn-host play rink-3.ttrun
```
</div>

Without a number, `bundle` packs the last run that crashed. `taketurn-host bundle 2` packs attempt 2, and any run will do.

![A lost boss fight, and a terminal under it: taketurn-host bundle packed it as colossus-1.ttrun, 0.2 MB.](assets/pictures/howto-bundle.webp){ width=820 height=558 loading=lazy }

A lost fight in Colossus, packed into one file.

Send that file. On the other computer, with `taketurn-host` and Chrome:

```bash
taketurn-host play rink-3.ttrun
```

<div class="out" markdown>
```text
Same crash, step 717: TypeError: Cannot read properties of undefined (reading 'packs'). Same ending: cb26dcdf.
```
</div>

The game opens and plays the run, with its rules and keys lit. The code at the end is the end hash, which your game works out from everything in it at the last step. When both hashes match, both of you saw the same thing. Add `--speed 0.25` to watch it slowly.

## Make a clip of two runs side by side { #export-a-clip }

You get one finished video, ready to post: the run that lost and the run that won, in step.

```bash
taketurn-host export 2 --beside 1 --preset x --sign
```

<div class="out" markdown>
```text
Saved:
  ...\rink\.taketurn\videos\2-beside-1-x-signed.mp4
  ...\rink\.taketurn\videos\2-beside-1-x-signed.made.json
```
</div>

It prints where the clip is. Making it takes about six times the clip's length: about three minutes for two runs of half a minute.

Each run plays again from its recording, so nothing has to be filmed while you play. Both sides show their attempt, their clock, the rule in charge and the keys they press. A rule your agent added is marked `NEW`, so a viewer reads what won the fight. If your game shows its own rules, leave ours out with `"export": {"rules": false}` in `taketurn.json`. With `--sign`, the clip ends on a card that shows the command that made it.

| Preset | The shape |
|---|---|
| `--preset x` | 1080 by 1350 |
| `--preset social` | 1080 by 1920 |
| `--preset github` | 1280 by 720, and small enough for a GitHub comment |

For a clip of the game alone, with no name, rule or keys on it, add `--plain`.

Without a preset you get two files, wide and tall, filmed at the same time. The `.made.json` file next to the clip lists the command, the attempts and their end hashes.

Two attempts on different seeds are different fights. To put them side by side anyway, add `--any-seed`.

## Play many fights at once, and see where you lose { #play-many-fights }

You find the one spot that beats your script, and the rule to change. `soak` plays your script on many different fights, several at the same time, and counts where it loses.

First tell it where your player is, so that it can compare the spots. Add this to `taketurn.json`, with the names your game uses:

```json
"soak": { "place": ["player.x", "player.z"] }
```

If your boss fight has phases, add the value that holds the phase: `"stage": "boss.phase"`. Then play forty fights, four at a time:

```bash
taketurn-host soak --seeds 40 --sessions 4
```

`--seeds` sets how many different fights to play, and `--sessions` sets how many run at the same time.

We did this in Colossus, our own game, where a giant stamps on you. An agent had written a script that won its first fight. On forty other fights it won 22:

<div class="out" markdown>
```text
40 fights on 4 windows in 6 min. Won 22. Lost 18.
18 ended on one spot: 45% of all fights. Foot, phase 1, about 9 s in.
5 thrown out, because the PC was too slow for a fair fight.
```
</div>

All 18 losses were on one spot, under the giant's foot. So an agent read the report and the saved fights, and found the reason. The script used its dash to get through a ring, which costs 10 health. Then the foot came, and the dash was not ready.

It changed one rule. The script now keeps its dash while a foot is on the way:

```python
@rule("If no foot is coming, dash through rings")
```

We played the same forty fights again, eight at a time:

<div class="out" markdown>
```text
40 fights on 8 windows in 4 min. Won 39. Lost 1.
No one spot stands out.
8 thrown out, because the PC was too slow for a fair fight.
```
</div>

![Two maps of the same boss arena from above. On the first, 18 orange dots sit in one circle beside the giant, marked 18 of 40 fights were lost here. On the second there is one orange dot.](assets/soak-before-after.webp){ loading=lazy width=1660 height=820 }

Each dot is where a fight ended: orange for lost, white for won. On the left are the forty fights before the change, and on the right the same forty after it. We drew the maps from `soak.json`, the file that `soak` saves for you.

A report may also say `Only 2 of these 20 fights were different.` Then your script did the same things at the same moments in the others, and to win them all proves little. Let the seed change what comes, when, and how much.

You can work on your game while a soak plays. A dev server that loads the page again after each save would end the fights, so tell it not to. With Vite, in `vite.config.ts`:

```ts
server: { hmr: false },
```

Then a save shows when you open the game again, with `taketurn-host open`.

A fight that was thrown out is played again, so forty means forty fair fights. When the PC is too slow for all the windows at once, `soak` closes half of them, and half again, down to one. The report says so, and how many to ask for next time. On the last window every fight counts, as it does with `run`, and the report says how many of those had a slow moment.

To see how far a soak is, from any terminal: `taketurn-host soak --report last`. It plays on when the terminal that started it is gone. To end it: `taketurn-host stop`.

To do it in your game, ask your agent:

> Play 40 seeds with taketurn-host soak. Find the spot where we lose most, change one rule, and play the same 40 again.

Every fight is saved in `.taketurn/soaks/`, with the list in `soak.json`. [`taketurn-host` commands](commands.md#play) has the other options, such as going on with a soak you stopped.

## Let your agent play a story, and hear where a new player gets stuck { #play-a-story }

Your agent plays your game for the first time, the way a new player does, and tells you where it did not know what to do next. This is for games where you read and choose: a text adventure, a visual novel, a role-playing game between its fights, a puzzle, a card game.

No script is needed. Nothing has to happen in a tenth of a second, so your agent takes one step, reads the answer, thinks as long as it likes, and takes the next.

Give your game one action for each thing a player can do, and let the action return what the player would now see. With [the endpoint](game.md) in your game, it looks like this:

```js
actions: {
  say: {
    about: 'Type a line, such as "look" or "talk to the guard". Answers with what was said, and what you can choose',
    args: { line: { type: "string" } },
    run: ({ line }) => { story.type(line); return screen(); },
  },
  choose: {
    about: "Take one of the choices on the screen. 1 is the first",
    args: { number: { type: "integer" } },
    run: ({ number }) => { story.choose(number); return screen(); },
  },
},
```

`screen` is a function of yours. It returns only what a player can see:

```js
const screen = () => ({ place: story.place, said: story.lines, choices: story.choices });
```

Now each step is one command, and it prints what `screen` returned:

```bash
taketurn-host do say "line=talk to the guard"
taketurn-host do choose number=2
```

- **Let the world wait.** If your story moves on by itself, stop its clock between two steps while TakeTurn is connected. Then nothing happens while your agent reads.
- **Share what is on the screen, and no more.** An agent that can see the answer to a riddle cannot tell you that the riddle is too hard.
- **Answer a wrong word too.** If your game says nothing when it does not understand, the agent finds that out for you, as a player would.

Then ask your agent:

> Play the start of my game with TakeTurn as somebody who has never seen it. Do not read the story's files first. Before each new place, say what you think you should do now. Then tell me the five places where a new player would most likely get stuck, with the words on the screen and the words you tried, and one small change for each.

A game can have both. Use these actions for the story, and [a script](scripts.md) for the fights.
