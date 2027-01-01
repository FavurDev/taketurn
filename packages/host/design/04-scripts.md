# Scripts

A script is the thing the agent writes and the host shows. It is short, a stranger can read it, and it is real Python.

This page is for people who work on the host. To write a script, start with [Write a script](<https://taketurn.favur.dev/docs/scripts.md>).

A script is plain Python, and `taketurn-host` runs it. The rules, `@rule`, the helpers, the 120-a-second loop and the live change on this page are all the host's. There is no scripting language: a rule is plain Python, by the library's own design and by ours. The library gives the host the connection it reads the game through, the real key presses, and a saved record of every run, with replay, tests and clips made from it.

## The example everyone sees

```python
from taketurn_host import rule, do, nearest, toward, away, around

@rule("When health is low, get a health pack", first=True)
def heal(s):
    if s.player.health < 40 and s.packs:
        return do.move(toward(s.player, nearest(s.player, s.packs)))

@rule("When danger is close, dash away from it")
def dodge(s):
    if s.boss.hitsIn < 0.35 and s.boss.inDanger and s.player.dashReady:
        return do.move(away(s.player, s.boss.aim)), do.dash()

@rule("When the weak spot is open, hit it")
def attack(s):
    if s.boss.open:
        return do.move(toward(s.player, s.boss.weak)), do.strike()

@rule("Otherwise, keep moving")
def circle(s):
    return do.move(around(s.player, s.boss, keep=13))
```

## Rules

- `@rule("sentence", first=False, every=0)` marks a rule. `every` is the shortest time between two firings, in seconds. Without it a rule can fire on every tick. The sentence is what people read on screen, so it is plain English, 45 characters or fewer. A longer one is a mistake like any other: `This sentence has 52 characters. The limit is 45.`
- Rules run top to bottom, every tick. `first=True` moves a rule to the top.
- A rule returns an action, several actions, or nothing.
- **Each action name goes to the first rule that asks for it.** So `attack` can strike while `heal` moves.
- A rule **fires** when at least one of its actions is used.
- An action nobody asks for on a tick: `move` stops, unless a rule with `every` asked for it last. That one holds until its next turn. Others simply do not happen.
- Variables outside a rule keep their values between ticks. Saving the file resets them.
- In one tick, `move` is sent before the other actions, so a dash goes the new way.

## State

`s` is the game's `get_state`, read once per tick. The host asks and the game answers: nothing arrives unasked. Read it with dots: `s.player.health`. Lists work as normal. Objects also take brackets, for names like `s.near["3m"]`. The game's names win, so `s.items` is the game's. Numbers, text and true or false are plain Python. State cannot be changed.

The host records each value a rule reads and shows it under the word in the rule. That is how you see `35` under `s.player.health < 40`. **The deciding value** is the first one read that changed since the rule last ran without firing. If none changed, it is the first one read. True and false show as `yes` and `no`. Reads inside helpers do not count, or every rule would show `player.x`. So a rule that only calls a helper, such as `circle`, shows no value. A list shows its length. The four big values are those read most in rule bodies over the last 5 s, after any the game marked `show`.

A missing value gives a clear error that lists the names that exist: `player has no "hp". It has: x, z, health, dashReady`.

## Helpers

`taketurn-host help rules` prints them all. `x` and `z` are the floor. Helpers accept anything with `x` and `z`.

| Helper | Returns |
|---|---|
| `dist(a, b)` | Distance |
| `nearest(a, items)` | The closest item, or `None` |
| `toward(a, b)` | A unit direction from a to b. `(0, 0)` when they are within 0.01 |
| `away(a, b)` | The opposite. When they are at the same spot, the last direction moved, or `(1, 0)`. This happens: a stomp marks where you stand |
| `around(a, b, keep, way=1)` | Circle b at distance `keep`. `way=-1` turns the other way. `way=0` keeps turning the way you already move |
| `count_near(a, items, r)` | How many are within r |
| `safest(a, threats, r=6)` | The direction, out of 16, with the most room. Score each by the distance to the nearest threat after moving 2 units |
| `do.<action>(...)` | An action. A direction fills `x` and `z` |
| `spot(x, z)` | A fixed place |
| `log("...")` | A line in the host |

## How an action reaches the game

**Turning for the camera.** If `taketurn.json` has `"relativeTo":"view.yaw"` beside `keys.move`, the host turns each `move` by that number before it picks keys.

| `acts` | Actions go | Use |
|---|---|---|
| `driver` | Through the game's own input drivers | The default: exact and fast |
| `keys` | As real key presses, from the `keys` map. The presses are the library's: the operating system's own input, into the real window, on Windows and Linux | Tests the controls too, as a person uses them |
| `both` | `move` by keys, the rest by driver | Shows both at once |

**Every action lights the input display in a recording, in any mode.** `driver`, `keys` or `both`: the same cap lights for the same action. The caps are the keys that your `keys` map names.

- `move` by keys: press the axis key when the value is above 0.3 or below -0.3. Send only changes. Eight ways are all that keys can give, so he goes up to 27 degrees off the way a rule asked for. 0.38 would cap it at 22.5.
- A button action by keys: press, hold for 30 ms, release. A button with `hold` stays down for the action's `seconds`, or for the length `hold` gives. Schedule the release, never sleep in the loop. Ignore repeats while it is down and for 30 ms after.
- **The library moves a window to the front before each key, and types a name it does not know as text.** The host stops both: a key goes down only when the game is in front already, and a name that is not on the list is refused.
- Key names are the library's: `left right up down space enter escape esc shift tab backspace delete ctrl control alt`, any single character, such as `w`, and the rest of its list.
- One action, one key. `keys` takes lower-case letters, digits and key names.
- The host drops a repeat of the same `move`, but forgets the last one after `reset`, resume, a new connection, a change of `acts`, or a person taking control. It sends other actions at most once per tick.

**Changing `acts` in the middle of an attempt.** It happens between two ticks, in this order: let go of every key, send `move` 0, 0 the old way, call `set_acts`, forget the last `move`. The attempt, its clock and its tape go on. The log gets one line, `{"t":20.004,"kind":"acts","acts":"keys"}`, and the attempt lists every way used. If the game is not in front, keys start when it is.

## The loop

- 120 ticks a second, on the script's own thread, paced with `time.sleep`. Measured on Windows 11: 8.5 ms median, 9.5 ms at most. Never pace with `asyncio.sleep`: the same wait takes 15.6 ms.
- Each tick: read, run the rules, act, tell the window. Skip late ticks. Never catch up.
- **One request at a time.** The library sends calls to one session in order, behind a lock. So a tick's read, its `show_rules` and its actions go one after another, and a slow answer delays everything behind it. Never start a second read while one is out.
- **Time every read.** `readMs` is from the send of `get_state` to its answer. A read over 8.3 ms has eaten its tick: count it as `late`, skip to the next tick, and never queue a second one. A browser answers on its main thread, so a long frame in the game shows up here first.
- Check every answer for an error. A failed action counts as an error in the rule that sent it.
- The moment a rule starts firing goes to the window at once, with `call_soon_threadsafe`. Everything else is sent in batches, 30 a second.
- Dead or finished (`s.over` is true): stop, let go of all keys, record the attempt.
- Held (`s.held` is true): send nothing, fire nothing, and stop the `every` clocks. A saved script still loads.

| Trouble | What the host does |
|---|---|
| A save that does not load | Keeps the last good script running. See the next section |
| A rule raises an error | Skips that rule for this tick and marks it. After 60 in a row, half a second, turns it off. An action the game refuses counts too |
| A rule takes over 20 ms | Marks it slow |
| A rule takes over 1 s | Stops the script and lets go of all keys. A run that is not `--live` ends there. See below |
| The game stops answering for 1 s | Pauses, lets go of all keys, and shows "unplugged". If it answers again, the attempt goes on. After 15 s the attempt ends as `crashed` |
| More than 5 reads in 100 are late, over the last 10 s | Marks the speed line `slow reads` in orange, and writes one log line with the middle and the slowest. It plays on. Late is over one tick, 8.3 ms. With `rate` in `taketurn.json` it is over one and a half of the game's own frames |

**Stopping a stuck rule.** A thread cannot stop itself, and Python cannot kill one. A second thread watches a heartbeat. At 1 s it lets go of the keys itself, raises the run number so late actions are dropped, and raises `ScriptStopped(BaseException)` in the script's thread. That ends a busy loop in about 15 ms, but not a rule that is sleeping (both tested). If the thread is still alive 1 s later, leave it and start a new one. The attempt goes on with no rules until the next save.

## Changing the script while it plays

This is the thing to watch: a rule is written, it lights up, and the hero does something new. The fight never stops for it.

1. **The game plays on by itself.** Its clock runs in the page and never waits for the host. The old script keeps playing too, on its own thread. Nothing is paused, slowed or reset.
2. A save is seen by `watchfiles`. Wait until the file has been still for 50 ms.
3. **Another thread** loads the new text into a fresh, separate set of rules. It then runs each rule once against the latest state and throws the actions away. That catches a wrong name before it can reach the fight. Lines from `log` are thrown away too. The whole check gets 1 s. A save that runs out of time is tried once more, because a PC that stands still for a moment is not the script's fault.
4. If it all worked, the new rules are put beside the old ones. **The script thread swaps them between two ticks**, so one tick never uses half of each.
5. Rules with the same sentence keep their count and their `every` timer. Variables start fresh. A held `move` stays held until a rule changes it, so the hero does not stumble.
6. The attempt, its clock, its seed and its tape go on. Its `versions` list grows by one.

| The save | What happens |
|---|---|
| Loads | In within a tick or two. The card shows `NEW` |
| Half written, so it does not parse | The old script plays on. The host shows `Writing...` and the new lines for up to 3 s, then the error |
| A rule breaks in the check | The old script plays on. The host shows the rule and the error |
| The same text again | Nothing |
| No rules at all | Allowed. The hero stands still. |
| Saved while the game is held | Loads the same way. Its first action lands on the first step after |

- **Start with no script and write it live:** `run --live` starts the attempt and answers at once, so the agent is free to write. Without `--live`, `run` waits for the end and the agent cannot write during the attempt.
- **Save one rule at a time.** Each save is one visible change.
- The hero can lose while the agent thinks. `run --live --keep-trying` starts the next attempt and the writing goes on.

## What the host times

| Number | From | To | Leaves out |
|---|---|---|---|
| `actMs`, how fast the script acts | The moment the host asks for the state that made a rule start | The game's answer that it took the action. With keys, the moment the key is sent | The wait for the next tick, up to 8.3 ms, and the wait for the next drawn frame, up to 16.7 ms |
| `writeS`, how long the change took | The last answer the host gave the agent | The save | Nothing. It is thinking, writing and the agent's own steps together. It runs on through a `hold` |
| `readMs`, how long one read takes | The host sends `get_state` | The answer | The wait for the next tick |

- The host cannot see inside a model, so `writeS` is never thinking time alone. It also cannot tell who saved a file.
- If the host gave no answer since the last save, there is no `writeS`.
- `attempts` gives the middle and the slowest of 95 in 100 of `actMs` for each attempt. For `readMs` it keeps the middle, the 95th and 99th percent, the slowest, and how many were late.
- `taketurn-host measure reads --count 10000` times the reads of the attempt that plays.

## Attempts

- Nothing plays until `run`, or the Run button. `run` resets the game first. Saving the file swaps the script inside the current attempt.
- `run` prints one attempt in a few lines. This is all of it, from `attempts --last 1` or `--json`:

```json
{"n":12,"versions":[4,5],"seed":7,"level":1,"acts":["driver"],"seconds":41.8,"result":"died","killedBy":"ring",
 "lastRule":"Otherwise, keep moving","firstStepAt":1797912037486,"actMs":{"middle":1.1,"p95":1.9,"count":212},
 "readMs":{"middle":0.3,"p95":0.5,"p99":0.9,"worst":4.1,"late":0,"count":5016},"connectTries":1,"from":null,"address":"?late=0",
 "scriptFile":"taketurn/script.py","hostVersion":"1.0.0","gameVersion":"3","seedAsLast":true,"states":".taketurn/attempts/12.states.jsonl",
 "acted":{"When danger is close, dash away from it":3,"Otherwise, keep moving":9}}
```

- `result` is `won`, `died`, `stopped` or `crashed`. A crashed attempt also has `crash`, the object the game's state gave, and it never counts as a try that lost. An attempt may carry `by`: `person`, with `name`, or `model`. Without `by`, a script played it. The numbers above are made up. `address` keeps the switches the game was opened with.
- `firstStepAt` is the clock time of the attempt's first step, in milliseconds. It comes from `get_tape`. Without a tape, the host uses the moment it first read the state after `reset`.
- When an attempt ends, before any reset, the host calls `get_tape` if the game has it and writes `.taketurn/attempts/<n>.tape.json`.
- During an attempt the host also writes `.taketurn/attempts/<n>.log.jsonl`, one line for each thing that happens. `t` is seconds since `reset`. What a video shows beside the game, and the host during a replay, are drawn from it:

```json
{"t":0,"kind":"start","seed":7,"level":1,"version":4,"acts":"driver","firstStepAt":1797912037486,"rules":["When danger is close, dash away from it","Otherwise, keep moving"]}
{"t":12.401,"kind":"rule","rule":"When danger is close, dash away from it","value":{"name":"boss.hitsIn","was":0.36,"now":0.34}}
{"t":12.402,"kind":"action","rule":"When danger is close, dash away from it","action":"dash","args":{},"actMs":1.1}
{"t":12.702,"kind":"again","action":"dash","times":36}
{"t":12.408,"kind":"key","rule":"When danger is close, dash away from it","action":"dash","key":"space","down":true,"actMs":2.3}
{"t":12.432,"kind":"input","control":"space","action":"dash","rule":"When danger is close, dash away from it","down":12.402,"up":12.432,"acts":"driver"}
{"t":20.004,"kind":"acts","acts":"keys"}
{"t":25.050,"kind":"hold","on":true}
{"t":25.050,"kind":"hold","on":false,"seconds":38.4}
{"t":31.250,"kind":"script","version":5,"changed":["When danger is close, dash away from it"],"writeS":38.2,"loadMs":0.4,"rules":["When danger is close, dash away from it","Otherwise, keep moving"]}
{"t":41.800,"kind":"end","result":"died","killedBy":"ring"}
```

  A change to a rule is followed from line to line: `script`, then the first `rule` with that sentence, then its `action`.
- An `action` line is written when the action, its arguments or its rule change, or when the rule just came back. While a rule asks for the same thing tick after tick, one `again` line says how many more times it asked, and `t` is the last of them. `story.spelled_out` puts the lines back, and the tape that the host makes from a log uses it.
- Beside the log stands `<n>.states.jsonl`: the whole state about 10 times a second, at each loss and at the end, one `{"t":...,"state":{...}}` a line. A state that did not change is not written again. After 20 MB it goes on with one a second. Its own thread writes it, so the tick never waits for the disk. Soak fights keep none.
- `attempts <n> --timeline` tells an attempt from its log: from when to when each rule, key and loss lasted. Two turns of a rule within half a second are one line.
- `--limit` counts the game's own `time`, as `seconds` does. While that stands still, or without it, our clock counts, so a stopped game still ends. `--stall` ends an attempt whose player stays within 5% of the ground he covered. To jump on the spot is to stay, to climb is not.
- An `input` line is written for every action, in any mode, when its control comes up: the control, when it went down and when it came up. In a person's attempt the same lines are written from the state's `input`, with `"by":"person"`, and written again from the tape when the attempt ends, so they sit on the exact steps. The input display is drawn from these lines, live and in a replay. A `key` line is written only for a real press.
- Best: any win beats any loss. Among wins, shorter. Among losses, longer. Kept for each level. An attempt that started from a recording never counts.
- **Who is in control.** In `driver` mode, a key press by a person takes over at once. The state says `"control":"person"`, the host shows "you have control", and the script waits until `reset` or Run. In `keys` and `both`, the game cannot tell the host's keys from a person's, so this is off.
- An attempt runs from `reset` to `s.over`. The host counts them.
- **Seeds.** Every attempt saves its seed and level, and its tape. `replay 12` plays the tape, so it is exact: the same end hash every time, on the same build in the same Chrome.

| Command | Seeds | Use it to |
|---|---|---|
| `run --seed 7` | 7 | Play one known fight |
| `run` | The last one used, or 1 | Fix one rule and see if it helped **on the same fight** |
| `run --keep-trying` | Counts up: 7, 8, 9... from the last one used | See if the script is good, or only lucky |
| `run --keep-trying --hold-seed` | 7, 7, 7... | Show one fight again and again |

  **On one seed, attempts are nearly the same, never exactly.** The script reads the game at slightly different moments. So 50 attempts on one seed are not 50 tests. Only a tape repeats a fight exactly.
- **Soak fights are not attempts.** `soak` keeps its fights in its own folder, with no attempt number, so a thousand of them never change your list of attempts or a best.
- **Levels.** `--level 3` goes to the game's `reset`. Without it, the last level used, or the game's default. A game whose `reset` has no `level` gives: `This game has no levels to choose. Try: taketurn-host run`.
- **Keep trying** resets on its own 1.5 s after a loss, and runs the current script again. After a win it waits for the 6 s of ending.
- A new script version is a save that changed the text. The host stores every version, so you can see what changed.
- The agent reads the last attempt, changes a rule, and saves. That is the whole loop.

## Playing from a recording

Every attempt of a game with a tape is a recording. There are three uses.

The exact recording is the game's tape, and its proof is the game's end hash: the check uses the game's own state. The hand-over is the host's. The library carries the `play_tape` call and saves the run, with its pictures and video. Its own replay sends a saved sequence again, in the same order with the same timing, and its compare puts two runs side by side.

| Use | Command | What happens |
|---|---|---|
| Watch it again | `replay 12` | The game plays the tape. The host lights the rules from the log, on the same clock. The script does not run. The host says `REPLAY` |
| See cause and effect | `replay 12 --speed 0.25` | The same steps, slower. The host says `REPLAY, 4x slower`. The milliseconds shown stay the real ones |
| **Hand over to the script** | `run --from 12 --at 31` | The recording plays to 31 s. Then the script takes over the same fight |

**The hand-over**, step by step:

1. The host loads the script first, so it is ready.
2. It calls `play_tape` with the recording's inputs and `until` set to 31 x 60 = step 1860. Add `--fast` to skip there without watching. Then the game goes on at normal speed.
3. The state says `"control":"tape"`. The host says `PLAYING A RECORDING`, and counts down the last 3 s. No rule lights up: the script is not playing yet.
4. At step 1860 the game takes live inputs and says `"control":"script"`. The host sees it on its next read, starts the rules, and says `AGENT'S SCRIPT PLAYING`. The fight does not stop in between. The last recorded `move` holds until the script's first one.
5. The attempt is saved with `"from":{"attempt":12,"at":31}`. Its tape holds both halves, so it can be replayed whole.

- **Best use:** go back to 5 s before a loss, change one rule, and try that moment again. No waiting through the first half minute.
- **To change a switch instead of a rule**, open the game at the new address first: `open "<address>?gap=widest"`, then `run --from 12 --at 31`. The two sides then share every step up to 31 s.
- **Say what it is.** The host shows `FROM ATTEMPT 12` for the whole attempt. It never counts as a win from the start.
- `--at` after the recording ended gives: `Attempt 12 lasted 29.2 s. Try: taketurn-host run --from 12 --at 24`.

## Saving a run as a test

**A test records a good run. So save it after the fix, never before.** A test saved from the run with the bug passes while the bug is there, and fails once it is fixed.

1. Find the bug. Keep the script that finds it in its own file, `taketurn/bugs/<name>.py`, beside the main one. Note the seed and level.
2. Fix the game.
3. `run taketurn/bugs/<name>.py --seed 7 --level 1`. Same script, same fight. See that it ends well.
4. `test save <name>`, then `test`. It passes.
5. **Take the fix out and run `test`. It must fail.** If it still passes, that run never touched the bug. Go back to step 1.
6. Put the fix back. It passes again.

`taketurn-host test save <name> [--attempt N]` uses the last attempt by default. It plays the tape once more to make sure the hash holds, and warns if the attempt did not end in a win: `Attempt 12 ended in a loss. A test should record a good run. Saved anyway.` It writes two files: the tape, and a pytest file made by the library's `tt.regression.generate(run, expectations=..., targets=..., output_path=...)`. All three of `run`, `expectations` and `targets` are needed.

- Files: `taketurn/tests/<name>.tape.json` and `taketurn/tests/test_<name>.py`. Make the folder first: TakeTurn refuses a missing one.
- **The tape file of a test holds two more lists,** so a later failure can name its step: `marks`, one for every step, and `states`, the whole state every 60 steps. `test save` gets both from the replay it already makes, by asking `play_tape` for `marks: true` and `states: 60`. They are not part of the check. A run of 60 s adds about 40 KB of marks and 60 KB of states.
- The run it saves is: `reset {seed, level}`, `play_tape {seed, level, steps, inputs, fast:true}`, which answers when it is done, then `tape_result`. Give `play_tape` `timeout_ms=50000`. The whole file has 60 s, so if a fast replay takes longer than 40 s, refuse: `This run is too long for a test. Try: a shorter attempt`.
- The check is `/structured/hash` equals the recorded hash. TakeTurn counts steps from 1.
- A generated test is ordinary pytest, and it needs no model service to run. A browser game has to be open and connected first, so `taketurn-host test` opens the game, connects, and runs the file with the library's `tt.regression.run_regression(test_path)`.
- **The check uses the game's own state.** The file's expectation is the hash. `taketurn-host test` prints both: the recorded hash and the hash this run gave. No live game is a failure, and the command says why.
- **Red, then green, from the library's own call.** `run_regression` returns `passed`, `returncode`, `tests_run` and `failures`. `taketurn-host test` prints its `passed` and `failures` beside the two hashes.
- Taking the fix out changes the game's build. So a different build is a warning in `test`, never a refusal.
- Games without a tape cannot use this. The command says so and points at the docs.

### After every change: `test watch`

`taketurn-host test watch` runs every saved test again each time the game's files change, and a coding agent reads the result through the host's connector. What it means for a test:

- **The check does not change.** Pass or fail is still the library's `run_regression`, and still one thing: the end hash equals the saved one.
- **A failure gains three facts,** found by the host after the library has said `failed`: the first step whose mark differs, the picture of that step, and the values that differ at the next saved state. A test saved before marks existed fails with the two hashes and no step. Save it again to get one.
- **The line is `FAILED test_<name>, step <N>`, then `PASSED test_<name>, <hash>`.**
- **Red first, then green, is the order that proves the test.** It is the same proof as step 5 above, made by the agent's own change in place of ours.
