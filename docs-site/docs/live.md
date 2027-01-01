---
title: Let your agent decide each turn
description: Rules win a boss fight. A game with turns can wait a few seconds for an answer, so your agent can read the board, weigh it and make each move itself.
---

# Let your agent decide each turn

"When health is low, get a health pack" is a rule. Your agent writes it once, and it acts in a blink. Now a rival king writes: "My soldiers are asleep, not one of them comes your way tonight." Six of them stand at your border. That one takes a reader.

In a game that gives you a few seconds to think, your agent can stay in the match. It reads the board, decides, makes its move, and hears how it went. Then the next turn comes.

[TakeTurn](index.md) is a free Python library and a tool that lets your agent play your game, by rules or live.

## Rules or live

| Your game asks for | Play it | Who decides |
|---|---|---|
| An answer many times a second: a boss, a jump, a crowd | [By rules](scripts.md) | A script that your agent wrote before. It looks 120 times a second, with no agent running |
| A choice every ten seconds or slower: strategy, cards, trade, talk | Live, on this page | The agent you talk to, each time anew |
| A choice every few seconds, for many players at once, or by a model that you pick | [A small program that asks a model](live-model.md) | A fast model, with your program on the clock |

A useful test: could you write the reason for the move before the match begins? Then it is a rule. If the reason is in a letter, a bluff or a plan that changed, play it live.

They mix, too. Your agent can watch a script play and [change a rule in the middle of the fight](scripts.md#change-a-rule-while-the-game-runs). The rules keep up with the game, and your agent thinks about the plan.

## See it first

[Paper Crowns](https://taketurn.favur.dev/play/paper-crowns) is our sample for this. Four paper kingdoms share a desk. Each turn a candle burns for ten seconds, three rivals write you letters, and all orders open at once. One rival is honest, one is timid and one lies, and nobody tells you which. Ask your agent:

> Use TakeTurn to play https://taketurn.favur.dev/play/paper-crowns live. Decide each turn yourself, and tell me whom you trust. Start with https://taketurn.favur.dev/llms.txt

## Ask for it in your game

> Play this match one turn at a time. At each turn, read the board, what happened last turn and how much time is left. Say what you expect, make your move, and check that the game took it. After the turn, compare. Stop when the match is over.

`open` tells your agent that a game wants to be played live. To choose it yourself, put `"mode": "live"` in `taketurn.json`.

## One step for each turn

A clock is running, and each time your agent stops to call a tool, some of it goes. So it puts the whole turn into one step: make the move, say a line, and wait for the next turn.

```bash
taketurn-host do plan turn=4 from=Fold to=Moon ; taketurn-host comment "The Fox writes too sweetly." ; taketurn-host wait
```

How long does a turn take an agent? In our test, two agents that had never seen Paper Crowns played five matches from the terminal, with only its guide and these pages. They usually answered 6 seconds after they saw the board, and 9.6 at the slowest. Of 50 turns, 47 were in time, and they won four matches of five. The game refused the three late orders, and each match went on. So ten seconds works, and it is tight. Give a turn more when the state is long.

`wait` answers when there is something to decide: the turn, the seconds left, the state, and what happened since. Each turn is told once. If `do` was refused, its answer says why, and the turn is still open: send a better move, or look with `taketurn-host state`.

With [the connector](agents.md) the same step is `act`, `comment` and `wait_for_turn`, called together in one message.

A prediction makes a match worth watching, and it shows your agent where it was wrong. The window pins it until the turn is over:

```bash
taketurn-host predict "The Crane keeps its word" --check me.lands above 4
```

The host looks if a prediction with `--check` came true. Without it, your agent says so: `taketurn-host resolve "It did" --right`, or `--wrong`.

Afterwards, `taketurn-host matches 1` tells the match again, turn by turn: what your agent called, did and said.

## Make your game ready

Five things make a game good to play live. Paper Crowns does each of them.

**1. Say how a turn looks.** Three paths into your state are enough, in [your game's package](packages.md#a-game-with-turns):

```json
"mode": "live",
"turn": {
  "number": "turn",
  "decide": { "path": "phase", "is": "plan" },
  "left": "left",
  "over": { "path": "phase", "is": "over" }
}
```

**2. Take a whole turn in one action, and let it name the turn.** An answer can arrive late. Then the game says so, and nothing moves:

```js
plan: {
  about: "Your turn in one call. You may send it again until time is up",
  args: { turn: "number", from: "string", to: "string", words: "string" },
  run(order) {
    if (order.turn !== game.turn) throw `Turn ${order.turn} is over. It is turn ${game.turn} now, so look again`;
    game.order = checked(order);
    return { turn: game.turn, left: game.left, order: `${order.from} to ${order.to}` };
  },
}
```

**3. Answer with what counts now.** The game above sends back the order it holds. So your agent knows that its move arrived, and does not have to guess or send it twice.

**4. Share what a person would weigh.** Names, not numbers in a grid. The words that somebody said. What each player promised in the last turns, and what each then did. And the moves that are allowed now, so that no turn is lost on one that is not:

```json
"letters": [{ "from": "Crane", "words": "I take Thread this turn. Leave it, or lose the men in it." }],
"marches": ["Button to Comma: 4 men against 2, or 6 if it is guarded"],
"map": ["Thread: Hare 3 | Comma: nobody 2 | Ink: nobody 2 | Fold: Frog 3"]
```

Keep it short, because reading takes time as well. Put what never changes, such as which lands touch, in your guide, and only what is new in the state. That was the first wish of both agents in our test.

Leave the answer out. If the game knows that a letter is a lie, keep that to yourself.

**5. Give the first turn more time.** Your agent reads your guide and the board before its first move. Twice the usual time is plenty.

## Try to break it

Three checks find most of what goes wrong:

- **Send a move for an old turn.** The game refuses it and says which turn it is.
- **Do nothing for a turn.** The match goes on, and the next turn comes as usual. The state says that a turn was missed.
- **Send a move twice.** It counts once.

[Let a model decide each turn](live-model.md) goes further: how the Bloom Wars team put a fast model on a ten-second clock, what it saw, and how the program knew that each move had landed.
