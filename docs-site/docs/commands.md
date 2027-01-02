---
title: taketurn-host commands
description: Type taketurn-host run, and your game starts playing itself. Every command, with its output, for playing, rewinding and testing your game.
---

# taketurn-host commands

Type `taketurn-host run`, and your game starts playing itself. The rest of the commands rewind a fight, film it, or fold it into one file for a friend.

[TakeTurn](index.md) is a free Python library and a tool that runs your agent's rules.

Run each one in your game's folder. The outputs here come from Rink, the tiny game in [Attempts and tests](attempts.md). Add `--json` to any command to get the whole answer as JSON, which is how an agent reads it: `{"ok": true, "data": ...}`, or `{"ok": false, "error": ..., "try": ..., "code": ...}` with exit code 1. `taketurn-host run --help` lists the options of one command. [How-tos](howto.md) puts them together for three common jobs.

## Open and check

```bash
taketurn-host open
```

Starts your game if it is not running, opens it in Chrome, puts the host's window beside it, and connects.

<div class="out" markdown>
```text
Connected to Rink. I can see: player, big, rollers.
```
</div>

If your game is a program of its own, name its file: `taketurn-host open build/Stomp.exe`. It starts in your project's folder.

You can write the same in `taketurn.json`, and then plain `taketurn-host open` is enough. `args` are the words your program needs, here for a Godot project:

```json
{ "name": "Stomp", "url": "tools/Godot.exe", "args": ["--path", "."], "rate": 60 }
```

`rate` is how often a second your game's state changes. Set it when your game answers once a frame, as an engine often does, so that a normal read never counts as a slow one.

On Windows the name also works without `.exe`, so one file serves every system: `"url": "target/debug/stomp"`.

With no address, in the command or in `taketurn.json`, `open` says so and waits up to a minute for a game that you start yourself, from your editor for example.

If your start command fails, `open` stops waiting and shows the last lines it printed. If the page never connects, `open` names a picture of its window.

When your program asks `/connect`, let it add `pid`, its own process id. Then the host finds its window however you started it, from your editor too. `soak` needs it, to tell its windows apart.

### A window of its own

Your game can open in a window that belongs to TakeTurn, on Windows, Linux and macOS, and you need no Chrome for it. Choose it for good, or try it once:

```bash
taketurn-host browser webview
taketurn-host open --browser webview
```

<div class="out" markdown>
```text
Web games open in TakeTurn's own window.
TakeTurn's own window: ready
Google Chrome: ready
```
</div>

- **On Linux and macOS the first command gets the window,** once. It is a download of about 120 MB from the release on GitHub. On Windows you have it already.
- **It starts at once,** and looks the same for every game. The bar under the game says that this is a separate browser, and `Details` explains it.
- **It remembers where you signed in,** for each site. Your other browsers have sign-ins of their own, so the first time you sign in here once more. Do that yourself, in the window: TakeTurn never types a password, and while a page for signing in is there it looks away and nobody plays.
- **`taketurn-host open --sign-in --browser webview`** opens the site for you alone. Sign in, close the window, and open your game.
- **`Clear this site's data`** in `Details` removes what one site keeps in this window: the sign-in and what its games saved there. It asks first.
- **Your game starts muted.** `Unmute`, under the game, turns its sound on. In Chrome there is no such button: `taketurn-host open --sound` starts it with sound. That works for this window too.
- **Your agent can have an account of its own** at a site that gives it one, such as [Spawn](spawn.md). `open --as agent` plays with that, in a browser apart from yours.
- **To go back,** type `taketurn-host browser chrome`. Your sign-ins stay where they are, in both.

With no choice, `auto`, your game opens in Chrome on Windows and Linux, and in this window on a Mac. `soak`, `export` and the views beside your game still need Chrome, and do not work on a Mac. Your agent can choose too: `open_game` takes `browser`.

```bash
taketurn-host check
```

Does one small move and shows what changed. This is the proof that everything is connected. Then it does every other action once, and a direction eight ways, and names the ones after which nothing changed.

<div class="out" markdown>
```text
player.x went from 0.00 to 2.17. It works.
The state changed after jump too.
That took 2.3 s, and the game starts again now.
```
</div>

- **`I saw nothing change after dash`** is a hint. Some actions work only at the right moment, such as a dash that is not ready yet. If you expected a change, look at `run` in that action.
- **It takes up to half a second for each action,** and stops after about 15. It starts your game again before and after, so what the player lost on the way is back.
- **An action that ends your game** is named, with the last lines the game printed: `After trip, the game crashed`. If the host started your game, it starts it again. If you did, it says that the game is closed now. What worked before that still counts.
- **It leaves some actions out,** and says which: one whose name or note has a word such as quit, delete, save or buy, because a reset may not bring that back, and one that needs an argument and gives no `example`.

```bash
taketurn-host shutdown
```

Stops the host and everything it started: the game's window, its program and its server. One host serves every game on this computer, so this stops them all. To stop only the script, use `taketurn-host stop`. The next command starts the host again.

A game that you started yourself stays open, and `shutdown` says so. `taketurn-host shutdown --game` asks it to close too, as the cross on its window does. It is never forced, because it may have something to save. If your start command left a server behind, such as a container, `shutdown` names its address, and you stop it the way you do by hand.

<div class="out" markdown>
```text
Unplugged.
```
</div>

On Windows, a desktop app such as Codex or Claude keeps its own copy of the host's folder. A host that an agent started there keeps running, and your terminal does not use it. `shutdown` names it then, and `taketurn-host shutdown --all` stops every host on this computer:

<div class="out" markdown>
```text
No host runs for this project, so I stopped nothing. One host runs elsewhere, started in OpenAI.Codex.
To stop every host on this computer, and the games in them: taketurn-host shutdown --all
```
</div>

### Two games at once

Open each game from its own folder, and both play at the same time:

<div class="out" markdown>
```text
The game of C:\games\bread is open too, so this one has a host of its own.
Connected to Rink. I can see: player, big, rollers.
```
</div>

You set nothing. Every command goes to the host of the project whose folder you are in, and `taketurn-host shutdown` there stops that one alone. Sign-ins and settings are the same in both. A game that nobody has used for ten minutes is closed for the next project, and then one host does for both.

Three things stay for one game at a time:

- **Real keys.** They go to the window in front, so only one game can be [played with them](acts.md#keep-the-window-in-front). With `driver`, the usual way, a game plays behind other windows too.
- **An address.** Two games cannot both be at `http://localhost:5173`. Give one of them another port, in `url` and `start` in its `taketurn.json`.
- **A saved sign-in.** Two games of one site, played with one account, share one saved browser, and only one window can have it.

A web game needs the newest `taketurn-endpoint.js` for this, and the host says so when yours is older. If you want to choose the port of a host yourself, set `TAKETURN_PORT=47900` for each of its commands. That host keeps its files in a folder of its own, so its sign-ins are its own too. In PowerShell, type `$env:TAKETURN_PORT=47900` first.

## See what the script sees

```bash
taketurn-host state player.health
```

Prints one value. Without a name, it prints the whole state. The line under it says which attempt the value belongs to. That line goes to the error stream, so a program that reads the output gets the value alone.

<div class="out" markdown>
```text
0
Attempt 1 is over: lost at 15.68 s.
```
</div>

```bash
taketurn-host state --picture
```

Saves a picture of the game's window as it is now, and prints where.

```bash
taketurn-host state rollers --attempt 1
```

Prints how attempt 1 ended, with every list in it. It needs no open game.

```bash
taketurn-host describe
```

Prints what each value means, and each action with its arguments. `noNote` lists the values your game shares without a note, so an agent knows their names too. With no game open, it prints what your game said the last time.

## Do it by hand

```bash
taketurn-host do move x=1 z=0
```

Does one action. Add `--state` to print the state after it.

```bash
taketurn-host do - --state < moves.txt
```

Reads one action a line, as you would type them, and answers each line at once. A program can write one, read the answer, and then write the next. It goes on after an action that the game refuses, and then ends with exit code 1.

```bash
taketurn-host history
```

Lists the last 20 actions you did this way, each with what the game answered. It needs no open game.

<div class="out" markdown>
```text
   1  19:41:02  move x=1 z=0: ok
   2  19:41:03  jump: ok
```
</div>

## Play

```bash
taketurn-host run
```

Plays `taketurn/script.py` until the attempt ends, then says how it went. If it is still going after 100 seconds, you get `"result": "running"` and the game plays on.

<div class="out" markdown>
```text
Attempt 1, seed 1: won at 30 s.
Rules that acted: When health is low, get a health pack; When it's too close, back off; When a roller is near, jump it; Otherwise, keep moving.
All of it: taketurn-host attempts --last 1
```
</div>

| Option | What it does |
|---|---|
| `taketurn/other.py` | Plays another script. Two or more play in turns, each on the same seeds |
| `--seeds 1-5` | Plays seeds 1 to 5, one after the other, and prints a table. `1,3` picks single ones |
| `--levels 1,3` | Plays every seed on each of these levels |
| `--set KEEP=6` | Plays with another value for `KEEP = 8` at the top of the script. The file stays as it is |
| `--live` | Answers at once, so you can change the script while it plays |
| `--keep-trying` | Starts a new attempt after each loss, until a win |
| `--times 10` | With `--keep-trying`: plays 10 attempts, each on its own seed. With `--seeds`, or with two scripts: how often each one plays |
| `--wait` | Answers when the last attempt has ended, however long that takes. Good with `--times` |
| `--limit 120` | Stops an attempt that still plays after 120 seconds. With `--keep-trying` the next one starts. A pause does not count. The seconds are your game's own `time`, so a slow PC plays just as far as a fast one. While that stands still, or in a game that shares no `time`, the PC's seconds count |
| `--stall 20` | Stops an attempt where the player stays on one spot for 20 seconds, even while the rules act, such as one who jumps at a wall. With `--keep-trying` the next one starts. Your game has to share `player.x` |
| `--hold-seed` | With `--keep-trying`: stays on the same seed |
| `--seed 7` | Picks the fight, in a game whose `reset` takes a seed. Without it, you get the seed of your last attempt again, and the answer says so. `--seed random` picks one for you |
| `--level 3` | Picks the level, in a game whose `reset` takes a level. Without it, you get the level of your last attempt again, and `run` says so before it starts |
| `--acts keys` | Presses real keys, for this run and the ones after it, until you choose `driver` or `both` |
| `--from 1 --at 11` | Plays attempt 1 up to 11 seconds, then the script takes over |
| `--fast` | With `--from`: gets there at once |

```bash
taketurn-host run taketurn/script.py close.py --seeds 1-5 --wait
```

Plays both scripts on seed 1, then both on seed 2, and so on, and prints a line for each run. Under the table stands how many each script won, such as `close.py, version 2: won 3 of 5.`, with the lowest health and the highest score in all of its runs. Without `--wait` you get an answer after 100 seconds, and the others go on. A seed repeats the luck, not the run. Play each one twice, with `--times 2`.

```bash
taketurn-host try
```

Checks your script without a game: each sentence, each action and each name in it. It knows the actions from the last time the game was opened. After you add one to your game, run `taketurn-host open` first.

```bash
taketurn-host try --attempt 2 --from 2 --to 6
```

Says what your rules would have done in attempt 2, from 2 to 6 seconds: which rules act, what they ask for, and each mistake with its line. It plays nothing. The states are the ones of that run, so they do not react to your rules. When it finds a mistake, the command fails.

<div class="out" markdown>
```text
What taketurn/script.py would do in attempt 2, 2 to 6 s, 39 states:
    2.10     5.93  rule   Otherwise, run laps near the edge: move x -0.103, z -0.995, then 38 more
Did not act: When health is low, get a health pack; When a roller is near, jump it.
These states are from attempt 2. The game in them does not react to what your rules ask for here. They are about 0.1 s apart, and in a run the rules look 120 times a second.
```
</div>

```bash
taketurn-host help rules
```

Prints how rules work, with every helper. `taketurn-host help keys` says how to write your game's keys. Both need no internet and no game.

```bash
taketurn-host soak --seeds 40 --sessions 8
```

Plays your script on 40 different fights, 8 of them at the same time, each in its own window. A seed is the number that picks the fight. At the end it says how many your script won, and the spot where it lost most.

<div class="out" markdown>
```text
40 fights on 8 windows in 3 min. Won 37. Lost 3.
No one spot stands out.
```
</div>

| Option | What it does |
|---|---|
| `taketurn/other.py` | Plays another script |
| `--seeds 40` | How many different fights to play |
| `--from-seed 101` | Starts at seed 101. Without it: 1 |
| `--sessions 4` | How many windows play at the same time, from 1 to 16. Without it: 8. On a PC that is too slow for them, `soak` goes down to fewer by itself |
| `--level 2` | Picks the level, in a game whose `reset` takes a level |
| `--hours 0.5` | Starts no new fight after half an hour |
| `--report last` | Prints the report of your newest soak, also while it plays. An id, such as `2026-12-24-02`, picks an older one |
| `--resume last` | Plays the seeds that are left |

`taketurn-host stop` ends a soak after the fights in play. It opens your game's address, or your game's program when `url` names one. Every fight is saved in `.taketurn/soaks/`. If a new seed hardly changes your game, the report says how many of the fights were different. To see the spot where most fights ended, [tell `soak` where your player is](howto.md#play-many-fights).

```bash
taketurn-host stop
```

Stops the script and lets go of every key.

<div class="out" markdown>
```text
Stopped.
```
</div>

```bash
taketurn-host do jump
```

Does one action by hand. Arguments go after it, as in `taketurn-host do move x=1 z=0`. When your game answers an action, such as with what somebody said, it prints the answer.

<div class="out" markdown>
```text
ok
```
</div>

```bash
taketurn-host reset --seed 7
```

Starts the game again. `--level` picks a level, and `--seed random` a new seed. Without them you stay on the level and the seed you played last, and the answer says so.

<div class="out" markdown>
```text
Ready. Seed 7.
```
</div>

```bash
taketurn-host acts keys
```

Changes how actions reach your game: `driver`, `keys` or `both`. [Two ways to press a button](acts.md) says when to use each.

<div class="out" markdown>
```text
Using keys.
```
</div>

```bash
taketurn-host pause
```

Freezes the game and the script. `taketurn-host resume` goes on.

<div class="out" markdown>
```text
Paused.
```
</div>

```bash
taketurn-host hold on
```

Stops the game's world while your agent thinks, in a game that offers `hold`. `taketurn-host hold off` lets it go on.

<div class="out" markdown>
```text
World stopped.
```
</div>

## Look back

```bash
taketurn-host attempts --last 5
```

Lists the last five attempts, a line for each: the seed, how it ended, the time and the last rule. Without `--last`, it lists them all. `--last 1`, or a list with only one attempt in it, shows that attempt whole, as JSON, with the values it ended with, such as the score, and `--json` shows them all that way. `losses` says each time health or a life was lost, and is empty when nothing was: when, how much, where the player was just before, and the rule that had just begun, which need not be the cause. Hits less than half a second apart are one entry: `hits` counts them and `lost` adds them up, also when a potion healed the player in between. `picture` is the last frame of that attempt, in your game's folder. `sameRulesAs` names the attempt before it when your rules are the very same ones, so an edit that was not saved shows at once. Two hits at the very same moment count as one, and `lost` is still right. `scriptFile`, `hostVersion` and `gameVersion` say what played. `taketurn-host attempts 2` shows attempt 2 whole.

```bash
taketurn-host attempts 1 --timeline
```

Tells what happened in attempt 1, a line for each rule, key and loss, from when to when. Without a number, it tells the last one. `--attempt 1` means the same as `1`. A rule that came back within half a second stays on its line, with how many times. After a rule stands the value that set it off.

<div class="out" markdown>
```text
Attempt 1, seed 1: lost at 15.68 s, by a roller.
    0.00           start  seed 1, level 1, driver
    0.02    15.68  rule   Otherwise, keep moving
    0.02     0.57  key    w for move
    0.23     4.05  key    a for move
    1.67     6.50  key    w for move
    3.80           lost   30 of player.health, 100 to 70, at x -9.47, z -3.22
```
</div>

```bash
taketurn-host attempts --table
```

Puts your attempts in a table, a line for each, and counts how many each version of your script won. `--last 10` takes the last ten. An attempt that you stopped by hand, or that crashed, does not count as a loss.

```bash
taketurn-host replay 1
```

Plays attempt 1 again, step for step. Without a number, it plays the last one. `--speed 0.25` plays it slowly, and `--fast` does not wait.

<div class="out" markdown>
```text
Replayed attempt 1. Same ending: 7c45ca75.
```
</div>

```bash
taketurn-host test save dodge --attempt 2
```

Keeps a run as a test. Without `--attempt`, it keeps the last one. The game has to be open, because it plays the run once more.

<div class="out" markdown>
```text
Saved attempt 2 as taketurn/tests/test_dodge.py. It ends at 71c96a30.
```
</div>

```bash
taketurn-host test
```

Plays every saved test again. Add a name to play one.

<div class="out" markdown>
```text
PASSED test_dodge, 71c96a30
```
</div>

```bash
taketurn-host test watch
```

Plays every saved test again after each change to your game, until you press Ctrl+C. A test that ends another way says the first step that differs, what differs there, and where its picture is. `--name dodge` watches one test. `--once` plays one round and stops. [Test your game after every change](howto.md#test-after-every-change) shows one that fails.

<div class="out" markdown>
```text
Watching rink, with 1 test. Ctrl+C stops it.
PASSED test_dodge, c28a569e
```
</div>

```bash
taketurn-host record 10 --attempt 2 --shape wide --show rules
```

Films 10 seconds of attempt 2 with the rules beside the game. Without `--attempt`, it films the run that plays now, or else the last one. Without the seconds, it films all of the attempt. A video is never longer than 600 seconds, and it shows the game's whole window: it cuts nothing off at the sides.

<div class="out" markdown>
```text
Saved:
  ...\rink\.taketurn\videos\2-rules-wide.mp4
  ...\rink\.taketurn\videos\2-rules-wide-input.mp4
```
</div>

The second file shows the keys alone, for your own video editor.

| Option | What it does |
|---|---|
| `--shape wide` | Makes one file, `wide` or `tall`. Without it you get both |
| `--show rules` | Adds a view: `rules`, `log`, `list` or `loss` |
| `--input-display off` | Leaves out the keys. `on` shows them |

```bash
taketurn-host export 2 --beside 1 --preset x --sign
```

Makes a finished video of attempt 2 next to attempt 1, in step. Each side shows the rule in charge, and `NEW` beside one your agent added. Leave out `--beside` for one attempt alone. `--plain` leaves only the game: no name, rule or keys. `--preset x`, `github` or `social` picks the shape that place takes, and without it you get wide and tall. `--sign` ends the video on the command that made it. An export films all shapes at once and takes about six times the clip's length.

<div class="out" markdown>
```text
Saved:
  ...\rink\.taketurn\videos\2-beside-1-x-signed.mp4
  ...\rink\.taketurn\videos\2-beside-1-x-signed.made.json
```
</div>

```bash
taketurn-host bundle
```

Packs an attempt into one `.ttrun` file: the game's build, every key press, the rules and the ending. Without a number, it packs the last attempt that crashed, or else the last one. `taketurn-host bundle 2` packs attempt 2. Your `taketurn.json` says how to build the game: `"build": {"command": "npm run build", "out": "dist"}`.

<div class="out" markdown>
```text
Packed rink-3.ttrun, 0.1 MB. It crashed at step 717.
Play it anywhere with: taketurn-host play rink-3.ttrun
```
</div>

```bash
taketurn-host play rink-3.ttrun
```

Plays a packed attempt on any computer that has `taketurn-host` and Chrome, with its rules and keys lit, and says if it ends the same way. `--speed 0.25` plays it slowly.

<div class="out" markdown>
```text
Same crash, step 717: TypeError: Cannot read properties of undefined (reading 'packs'). Same ending: cb26dcdf.
```
</div>

```bash
taketurn-host measure reads --count 100
```

Times how fast the host reads your game while a script plays. The numbers are milliseconds.

<div class="out" markdown>
```text
100 reads. Middle 0.55 ms. 95%: 0.7. 99%: 0.77. Slowest 0.77. Late: 0.
```
</div>

## Play live

In a game with turns, an agent can stay in the match and [decide each turn itself](live.md). [Its package](packages.md#a-game-with-turns) tells the host how a turn looks.

```bash
taketurn-host wait
```

Waits until there is something to decide, 100 seconds at most, and prints the turn, the seconds left, the state and what happened since.

```bash
taketurn-host predict "We pass Fern" --check owns.you above 34
```

Pins a prediction in the window. With `--check`, the host looks at the state when the next turn comes and says if it came true: `is`, `not`, `above`, `below`, `rises` or `falls`. Without it, say so yourself: `taketurn-host resolve "Fern got there first" --wrong`. `--until end` waits for the end of the match, and `--until 20` for 20 seconds.

<div class="out" markdown>
```text
Pinned. It is checked by the host.
```
</div>

```bash
taketurn-host comment "Fern is three plots ahead, so we go where Fern cannot follow."
```

Shows one line about the match in the window.

```bash
taketurn-host commentary streamer --language Spanish
```

Picks how a match is told: `quiet`, `coach` or `streamer`, and the language. The window has the same buttons, and the agent hears of it at its next look.

<div class="out" markdown>
```text
Streamer, in Spanish. An agent hears of it at its next look.
```
</div>

```bash
taketurn-host matches
```

Lists the matches that were played live. `taketurn-host matches 1` tells the first one turn by turn.

## Fit a game

```bash
taketurn-host package
```

Says what the open game brought for the host: [a package](packages.md) with its guide, its look and more. `package check <folder>` reads one as the host does, `package build <folder>` makes the file, and `package trust` allows the open game's own tools.

```bash
taketurn-host package preview taketurn --story
```

Saves a picture of TakeTurn's window as your package dresses it, 560 by 900 pixels, and says where the file is. An agent that designs a package can look at its work with it. The numbers come from your game when it is open. When it is not, give a saved state: `taketurn-host state > state.json` while the game is open, and later `--state state.json`.

`--story` adds a call, a quote and news. They take 200 to 250 pixels from your panel in a match, so check that everything still fits. `--out <file>` saves the picture somewhere else.

It needs Google Chrome, which draws the window without showing it. It runs none of the package's tools.

<div class="out" markdown>
```text
Picture: C:\games\plots\.taketurn\preview.png
The state in it is from the open game.
The panel is 36 px too tall for the window, so it scrolls.
```
</div>

```bash
taketurn-host preflight
```

Says what the open game needs on this computer, and what is missing. It installs nothing.

## Set up

```bash
taketurn-host add-endpoint .
```

Copies the endpoint file for your engine into your game: `taketurn-endpoint.js` for a page, and [a file of its own](engines.md) for a desktop game. It looks at your project to choose, or you name one with `--for`. `--for platform` is for a game that runs on a game platform's server and has no page of its own. `--for helpers` adds a second file to a page: [keys that let go by themselves](game.md#keys-that-let-go-by-themselves) and [a tape](attempts.md#add-a-seed-and-a-tape-to-your-game). A page's project with a `tsconfig.json` also gets the types for TypeScript, in a `.d.ts` file beside it.

<div class="out" markdown>
```text
Added taketurn-endpoint.js.
```
</div>

```bash
taketurn-host allow https://mygame.example
```

Lets a page at a public address connect. Your own computer's addresses need no permission.

<div class="out" markdown>
```text
Added.
```
</div>

```bash
taketurn-host mcp
```

Starts the host's connector, which gives your agent these commands as tools. Your agent starts it for you: [Connect your coding agent](agents.md).

```bash
taketurn-host --version
```

Prints the version.

<div class="out" markdown>
```text
taketurn-host 1.0.1
```
</div>

## What comes back

A command that worked ends with code 0. One that needs something from you ends with code 1, says what it saw, and names the next thing to try:

<div class="out" markdown>
```text
No game plugged in.
Try: taketurn-host open
```
</div>

## The library's own commands

`taketurn` has a command line too, for desktop games and saved runs. [Desktop games](native.md#the-command-line) lists it.
