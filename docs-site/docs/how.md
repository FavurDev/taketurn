---
title: How your agent plays your game all night
description: Your agent writes a few rules once, such as when to get a health pack. TakeTurn plays your game by them, with real keys and no agent running.
---

# How your agent plays your game all night

Your agent writes a few rules once, such as "when health is low, get a health pack", and then it can go home. TakeTurn stays up and plays your game by them, with real keys and no agent running, until you come down for breakfast.

![A boss fight. The hero's health drops, the rule "When I am hurt, get the health pack" lights up, the keys light, and the hero runs for a health pack.](assets/pictures/docs-how.webp){ width=820 height=578 }

This is Colossus, our own game. The hero's health drops, the rule for it lights up, and the keys take the hero to a health pack.

[TakeTurn](index.md) is a free Python library and a tool that runs your agent's rules.

## Your agent writes rules

A rule is one plain sentence and a few lines of Python. The sentence is what you read on screen. The Python says when the rule applies and what to press.

```python
@rule("When health is low, get a health pack", first=True)
def heal(s):
    if s.player.health < 40 and s.packs:
        return do.move(toward(s.player, nearest(s.player, s.packs)))
```

Your agent thinks the game through first, so the script is ready to act the moment something happens. Your agent can take as long as it likes to think, because the script plays the game.

## The host plays by them

The host is `taketurn-host`, a program on your computer. It reads your game's live values, goes down the list of rules, and sends the moves the rules ask for. The rule it is using lights up in its window, so you can see why the player moved:

<span class="rule">When health is low, get a health pack</span>

## A try ends early

One try, from the start of the game to a win or a loss, is an attempt. The host saves each one: how long it took, how it ended, and the last rule that fired.

```bash
taketurn-host attempts --last 1
```

Your agent reads that and knows what to fix.

## A rule changes

Your agent changes one rule and saves the file. The host swaps the new rules in while the game plays, so the fight goes on with the new plan. If the file has a mistake, the last good rules keep playing and the host shows the mistake.

## The four parts

<ol class="parts">
  <li><strong>Your coding agent</strong> Writes the rules and reads how each attempt went.<small>Yours: Claude Code, Codex or another</small></li>
  <li><strong><code>taketurn-host</code></strong> Runs the rules while the game plays.<small>Made by Favur</small></li>
  <li><strong><code>taketurn</code></strong> The library inside the host. It presses the keys and calls the game.<small>Written by Favur</small></li>
  <li><strong>The endpoint file</strong> Sits in your game and answers.<small>One file in your game's folder</small></li>
</ol>

The host asks, and the game answers. Your game shares only the values you choose, and it never imports TakeTurn.

## A game with turns

A strategy game waits for its players. There your agent can stay in the match, read what the others did and said, and decide each turn itself. [Let your agent decide each turn](live.md) says when to choose that.

## A script or a recording

There are two ways to play a run again.

- **A script** reads the game and reacts, so it copes when the fight goes differently. Use it to win, to try every level, and to find what breaks.
- **A recording** plays the same moves at the same steps, so the same fight comes back. The game works out a short code from how the fight ended, called an end hash, and the same hash means the same ending. Use it for a run you want again exactly. It needs a game with a seed, the number that decides every random choice, and fixed steps.

[Attempts and tests](attempts.md) shows both.
