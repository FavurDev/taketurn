---
title: Write a script that knows when to duck
description: A script is the advice you'd shout from the sofa, with a few lines of Python under each piece. Your agent writes it once, and it can change while the game plays.
---

# Write a script that knows when to duck

A script is the advice you'd shout from the sofa, such as "When a ring is coming, dash through it", with a few lines of Python under each piece. Your agent writes it once, and you can keep shouting from the sofa while the fight is still going.

![Eight rules under a boss fight. The rule "When the foot locks on me, dash clear" lights up, and the hero dashes out from under it.](assets/pictures/docs-rule.webp){ width=820 height=650 }

Four rules from a script for Colossus, our own game. The green one is playing.

[TakeTurn](index.md) is a free Python library and a tool that runs your agent's rules.

<div class="two" markdown>

**TakeTurn has two parts.**

`taketurn` is the library. It presses real keys, reads live values from your game, and saves every run.

A game with turns leaves time to think, and there [your agent can decide each move itself](live.md).

`taketurn-host` is a tool built on the library. It runs your agent's rules while the game plays, lights up the rule it is using, and picks up a changed rule without stopping the game.

**A script is a plain Python file.** Your agent writes it as a list of rules, and each rule is one plain sentence and a few lines of code. You can read and change every line.

</div>

## A whole script

Save this as `taketurn/script.py`. It plays the Three.js game on [Put it in your game](game.md#a-full-example), which shares a `player`, a `big` enemy, `rollers` and a health `pack`, and offers `move` and `jump`. In your game, use the names it shares:

```python
from taketurn_host import rule, do, dist, spot, toward, around

MIDDLE = spot(0, 0)

@rule("When health is low, get a health pack", first=True)
def heal(s):
    if s.player.health < 70 and s.pack and dist(s.player, s.big) > 4:
        if dist(s.player, s.pack) < dist(s.big, s.pack):
            return do.move(toward(s.player, s.pack))

@rule("When a roller is near, jump it")
def hop(s):
    if s.player.canJump and any(dist(s.player, one) < 2.5 for one in s.rollers):
        return do.jump()

@rule("Otherwise, run laps near the edge")
def circle(s):
    return do.move(around(s.player, MIDDLE, keep=8))
```

The player is a little faster than the big enemy, so it never catches one that runs laps. Backing straight away from it would end at the wall.

Play it with the host:

```bash
taketurn-host run
```

## Rules

- The host runs every rule, from top to bottom, 120 times a second. The game does not wait.
- Each action goes to the first rule that asks for it. A rule further down still runs, and can do anything the ones above did not ask for.
- A rule returns one action, several actions with commas between them, or nothing.
- The sentence is what you read on screen. It has a limit of 45 characters, and a longer one does not load.
- `first=True` moves a rule to the top. `every=3` lets it act at most once in 3 seconds.
- On screen, a rule stays lit for at least 0.2 seconds, and 0.4 in a video, or nobody could read it. So one that acts for a single look seems to last a little longer than it did.
- `move` stops when no rule asks for it. The move of a rule with `every` holds until its next turn.
- For two keys, one after the other: `return do.jump(), after(0.2, do.slide())`
- `late=0.3` lets a rule act 0.3 seconds after it sees something, and `miss=0.2` lets it miss one time in five, as a person does.
- A variable of your own lasts for one attempt. Every rule runs each time, so let only one rule write each variable.
- A rule has 20 milliseconds to finish. Leave out waits, files and network calls.

Use `every` for one-off actions, such as opening a door. In a menu that stops your game's time, real seconds count.

The same list, with every helper, comes from your own computer, so your agent can read it with no internet:

```bash
taketurn-host help rules
```

## Who wins when two rules want to move

The first one in the list. Each action is counted by itself. In the script above, `hop` can jump while `circle` moves, because jumping and moving are two actions.

A rule that takes over a second stops the script. With `--live` the fight goes on, and your next save plays in it. Without it, the run ends and says which rule it was.

## State

`s` is your game's state, read again each time the rules run. Use dots, as in `s.player.health`. Lists are normal Python lists. To see what your game shares:

```bash
taketurn-host state
taketurn-host describe
```

A rule reads the state and never changes it.

The script is loaded again for each attempt, so a count starts from its first value each time.

## Helpers

Import each one you use from `taketurn_host`.

| Helper | What it gives you |
|---|---|
| `dist(a, b)` | The distance between two things |
| `nearest(a, items)` | The closest item in a list, or `None` when the list is empty |
| `toward(a, b)` | The direction from a to b, for `do.move` |
| `away(a, b)` | The opposite direction |
| `around(a, b, keep, way=1)` | A direction that circles b at the distance `keep`. `way=-1` turns the other way, and `way=0` keeps the way the player already moves. It does not know about walls. In an arena, circle its middle, as in the script above |
| `count_near(a, items, r)` | How many items are within the distance r |
| `safest(a, threats, r=6, step=2, ahead=0, free=None)` | The direction with the most room, when a threat is within r. `step` is how far the player gets, so both are larger in a game that counts in pixels. For shots, `safest(s.player, s.shots, ahead=0.5)` counts where each one flies in the next half second. For walls, `free` says if the player can be at a place: `free=lambda p: abs(p.x) < 14` |
| `spot(x, z)` | A fixed place, such as a door |
| `before(thing, seconds=0.1)` | What a part of the state was a moment ago, up to 1 second: `if s.player.health < before(s.player).health` |
| `speed(thing, seconds=0.1)` | How fast a thing goes, a second, worked out from where it was: `if speed(shot).x < 0`. In a list, it follows each one by its `id`, or by its place |
| `still_for(thing, within=None)` | How many seconds a thing has stayed on one spot: `if still_for(s.player) > 1: return do.jump()`. A spot is a twentieth of the ground it covered so far, or `within`, in your game's units |
| `after(seconds, action)` | The same action, but later: `return do.jump(), after(0.2, do.slide())` |
| `do.jump()` | An action your game offers. Each one has its own name after `do.`. `do.move` takes a direction from a helper, a pair such as `(1, 0)`, or names, as in `do.move(x=1)` |
| `log(*words)` | A line in the host's window and in the attempt's timeline: `log("near", s.player.x)` |

A name of your own wins. If your script has its own `speed`, it keeps it.

The helpers use `x` and `z` for the floor. In a 2D game, `z` is down the screen.

## Try a rule without playing { #try-a-rule }

```bash
taketurn-host try
```

Loads your script and checks each sentence, each action and each name in it, also in a line that no fight has reached yet. No game has to be open.

Then give it a run you saved. This asks what these rules would have done in attempt 2:

```bash
taketurn-host try --attempt 2 --from 2 --to 6
```

<div class="out" markdown>
```text
What taketurn/script.py would do in attempt 2, 2 to 6 s, 39 states:
    2.10     5.93  rule   Otherwise, run laps near the edge: move x -0.103, z -0.995, then 38 more
Did not act: When health is low, get a health pack; When a roller is near, jump it.
These states are from attempt 2. The game in them does not react to what your rules ask for here. They are about 0.1 s apart, and in a run the rules look 120 times a second.
```
</div>

A mistake comes with its rule, its line and what Python calls it, and then the command fails. Your rules start at the beginning of the run, so `every` and your own variables are as they would be. What `try` cannot know is how the game would have answered: the states are the ones of that run.

## Write for any fight, and play ten { #play-ten-seeds }

A good script plays a fight it has never seen. A seed is the number that decides every random choice in a game, so a new seed is a new fight: other attacks, in another order, in other places.

Write each rule from what the game says now. `dist(s.player, one) < 2` works in every fight. A rule that jumps at 12 seconds, or runs to the spot where a pack lay last time, only fits the fight you saw. Use `spot(x, z)` for things that never move, such as a door.

Your first win is the start. Play ten seeds in a row:

```bash
taketurn-host run --seeds 1-10 --wait
```

You get a line for each fight, and then how many your script won. Without `--wait` you get an answer after 100 seconds, with the fights that ended by then. The others go on, and `taketurn-host attempts --table --last 10` shows them all.

A seed repeats the luck, not the run. Play each one twice. The time of each frame and each key still differs a little, so one seed can be won once and lost once. `--times 2` plays each twice.

### Compare two scripts { #compare-two-scripts }

```bash
taketurn-host run taketurn/script.py close.py --seeds 1-10 --wait
```

The two play in turns, both on seed 1, then both on seed 2. So a list that you stop halfway still compares fairly. `--levels 1,3` plays every seed on each of those levels.

<div class="out" markdown>
```text
attempt  script              seed  result  seconds  ended by
1        taketurn/script.py  1     lost    23.6     a roller
2        close.py            1     won     30
3        taketurn/script.py  2     lost    22.43    a roller
4        close.py            2     won     30
...
taketurn/script.py, version 1: won 8 of 10. Wins took 30 s. The others ended at 23.02 s.
close.py, version 2: won 9 of 10. Wins took 30 s. The others ended at 16.47 s.
```
</div>

This is the script on this page against a copy that runs smaller laps, `keep=6`, on Rink, the tiny game from [Attempts and tests](attempts.md). The seconds are the middle ones. One win in ten can be luck, so play more seeds before you choose.

The scripts are read once, at the start, so you can go on writing while the list plays. A number that your game marks with `show` gets a column too, which helps in a game that you play for points.

To turn one number, write it at the top of the script, and use it in the sentence:

```python
KEEP = 8

@rule(f"Otherwise, run laps at {KEEP}")
def circle(s):
    return do.move(around(s.player, MIDDLE, keep=KEEP))
```

```bash
taketurn-host run --set KEEP=6 --seeds 1-5
```

The file stays as it is. `taketurn-host attempts --table` keeps the two apart.

When a fight is lost, the list says what ended it and which rule was lit last. Change that rule, and play the same ten again, until your script wins nearly all of them.

To play many more, several at the same time, use [`taketurn-host soak`](howto.md#play-many-fights). It shows the one spot where your script loses most.

A recording is the other way around: it is one fight, kept exactly. That is what makes it good for [a test](attempts.md#save-the-good-run-as-a-test) or [a bug you want to send](howto.md#one-file-bug-report).

## Tune a fight for people { #tune-a-fight }

You find out how hard your fight is for a person, and which number to change. Your winning script answers every warning at once, so ask for a second one that plays more like a person:

> Use TakeTurn to write a second script that plays my boss fight like a person: it reacts 0.3 seconds late and misses one dodge in five. Play 10 seeds with it. Then change one number at a time in my game until that player wins 6 to 8 of the 10.

The rules for that take two words more:

```python
@rule("When a roller is near, jump it", late=0.3, miss=0.2)
```

Such a rule acts 0.3 seconds after it sees the roller, and one time in five it does nothing.

Mark the numbers you care about, such as health, and each attempt keeps its lowest and highest. In the `about` of your endpoint:

```js
about: { "player.health": { about: "0 to 100. The player dies at 0", low: 30, show: true } },
```

Then a win also tells you how close it was. `low` marks a number that is dangerous when it is small. Each time it drops, the attempt writes that down under `losses`, as it does for `health`, `hp` and `lives` without a mark. So leave `low` out of a boss's health, where a drop is good news: `show: true` alone is enough for that, and for a score. `show: true` also puts the value on the panel, and in the line that `run` prints. If your player can swap to another hero, write `losses: false` on that number, and give each hero's own health a `low`. And `taketurn-host attempts --json` holds every number under `ranges`:

<div class="out" markdown>
```text
Attempt 12, seed 4: won at 30 s. Lowest player.health: 5.
```
</div>

## Change a rule while the game runs

Start the script so that you can write while it plays:

```bash
taketurn-host run --live
```

<div class="out" markdown>
```text
Playing attempt 3, seed 1, as last time. Save the script and it changes at once.
```
</div>

Then change `taketurn/script.py` and save it. The host swaps the rules inside the attempt that is playing, so the fight goes on. Values you keep in variables start again.

![A boss fight with the script's rules under it. A rule marked NEW slides in while the fight goes on, lights up, and the hero dashes clear of the foot.](assets/pictures/docs-live.webp){ width=820 height=554 loading=lazy }

In Colossus, a new rule slides in while the fight goes on, and dashes the hero clear of the next foot.

If the file has a mistake, the last good rules keep playing, and the host's window shows the mistake and its line. Save one rule at a time, and you can see what each one does.

A script can read a file that lies beside it, such as a list of places: `Path(__file__).with_name("points.py").read_text()`, with `from pathlib import Path` at the top. It is read again when an attempt starts and when you save the script.

To keep playing after a loss, so there is always a game to watch while you write:

```bash
taketurn-host run --live --keep-trying
```
