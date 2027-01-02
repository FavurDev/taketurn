---
title: "When something goes red: TakeTurn troubleshooting"
description: Something went red, and somewhere a giant bell is waiting for you to come back. Find your message in the table and try the thing beside it.
---

# When something goes red

Something went red, and somewhere a giant bell is waiting for you to come back. Find your message in the table and try the thing beside it. The bell can wait, and it will.

[TakeTurn](index.md) is a free Python library and a tool that runs your agent's rules.

Start with `taketurn-host check`. It moves your player, tries each action once, and when something is in the way it says what, and what to try.

## Opening the game

| You see | Why | Do this |
|---|---|---|
| `No game plugged in.` | The page was opened without `?taketurn=1` in its address | Run `taketurn-host open`, which opens it with that added |
| `No game plugged in.`, right after your agent opened the game, on Windows | Your agent's app ends every program that a command started, and with them the host | Run `taketurn-host serve` in a terminal of your own and leave it open. Your agent's commands find that host. Or let your agent put all commands in one line |
| `The game opened but did not connect. It may still be loading, or it may not have taketurn-endpoint.js yet.` | The page did not ask for the host in 15 seconds. A large game can need longer the first time. Or the file is missing, or nothing loads it | Run `taketurn-host check` once the game is on screen. For a game that loads slowly, add `"wait": 60` to `taketurn.json`. For a missing file, run `taketurn-host add-endpoint .`, then add the lines from [Put it in your game](game.md#a-full-example) |
| `The game opened but did not connect, and it has src/taketurn-endpoint.js. The page may show an error, or still be loading.` | The file is there, and the page did not ask for the host. Most often the page itself has an error | Look at the game's window. If it looks fine, run `taketurn-host shutdown` and open the game again |
| `The game's page closed, or lost its connection.` | The page went away during a run. `What it showed then` names a picture of the page, when there was still one to take. The command ends with exit code 1 | Look at the picture first: an error from your dev server shows there |
| `Nothing is running at http://localhost:5173.` | Your game's server is not up, or it uses another port | Read the lines under it: they are the last ones your start command printed, and `start.log` has them all. Then check `url` and `start` in `taketurn.json`. The port must be the same in both |
| `The host that runs is still version 1.0.0, and this is 1.0.1.` | You updated TakeTurn while its host was running, and the old one still runs | Run `taketurn-host shutdown`, then your command again. It closes the game that is open |
| `What its window shows: .taketurn/window.png` | The page opened and did not connect, and this is what it looked like | Open the picture: an error in the page shows there |
| `I do not know the game's address, and no game joined by itself in 60 s.` | `taketurn.json` has no `url`, and nothing asked for the host | Give the address: `taketurn-host open http://localhost:5173`. Or start your game with `?taketurn=1` as one of its words |
| `The game that is open belongs to C:\games\bread.` | You have not opened the game of this folder yet | `taketurn-host open`. If the other game is in use, [both stay open](commands.md#two-games-at-once) |
| `http://localhost:5173 is the address of the game of C:\games\bread, and that one is open.` | Both projects name the same address, so this one would open the other game | Give this game another port, in `url` and `start` in `taketurn.json` |
| `The game of C:\games\bread is played with real keys now.` | Real keys go to the window in front, so a second game would stop the first | Wait for it, or let that one play with `taketurn-host acts driver` |
| `Port 47900 is in use.` | You set `TAKETURN_PORT`, and another program has that port | Pick another number |
| `Connected on try 2 of 3.` | The host tried the connection again by itself, and it worked | Carry on, because the game is connected |
| `The game opened but did not connect after 3 tries.` | The connection was missed three times | Reload the game. If the message comes back, open an issue on GitHub and attach `connect.jsonl`, the log of each try |
| `Chrome is asking if the game may reach this computer.` | Your game is at a public address, and Chrome wants your permission | Choose Allow in the game's window, then reload |
| `https://mygame.example wants to connect.` or `origin_not_allowed` | The host does not know this address | Run the command it prints: `taketurn-host allow https://mygame.example` |
| `A game asks to connect, but I cannot find its window` | The window's title does not hold the name your game gives, or the game was started in another way | Run `taketurn-host open`. A program of your own can add its process id to the request, as `pid` |
| `The game opened but did not connect. It may not have an endpoint yet, or it closed.` | Your program started, and nothing asked for the host | Add [the file for your engine](engines.md). If it is there, look at the end of `game.log`: the message says where it is |
| `TakeTurn's own window needs Microsoft Edge WebView2, and it is not here.` | Windows 11 has it, and an older Windows may not | Install the Evergreen Runtime from the address in the message. Or `taketurn-host open --browser chrome` |
| `TakeTurn's own window is not here yet.` | On Linux and macOS it is a download, and you decide when | `taketurn-host browser webview` |
| `This computer does not let TakeTurn's own window lock a page in` | Your Linux allows that only to programs it knows. Ubuntu 23.10 and later do so | Run the command in the message once, then open the game again |
| `The game's window went from ... to ...` | The site sent you to another one, most often to sign in. TakeTurn looks away there | Sign in, and go back to your game in the same window. It goes on by itself |
| `The game's window shows a page for signing in.` | Your site wants to know who plays | Sign in there yourself. TakeTurn waits, and types nothing |
| `The path of the host's folder is too long for Windows` | A browser there would forget what you sign in to, so it does not open | Set `TAKETURN_HOST_DATA` to a folder with a short path, such as `C:\taketurn` |
| A site asks you to sign in again in TakeTurn's own window | It is a browser of its own, and it knows only what you do in it | Sign in there once. It remembers, for as long as the site lets it |
| `Your agent has no account at Spawn yet.` | You asked for the agent's own account, and there is none on this computer | `taketurn-host agent create`, or play as you: `taketurn-host open --as player` |
| `I was signing in as @@... there.` | The game did not come up while your agent signed in | Look at the window. If it asks who plays, press the button with the agent's name. Then `taketurn-host open --as agent --sign-in` |
| The first tab stopped answering | You opened the game in a second tab, and the newest one wins | Close the other tab, then reload this one |

## Playing

| You see | Why | Do this |
|---|---|---|
| `I called move, and nothing in the state changed.` | The action does not reach the player, or the state does not share what moved | Run the command it prints and watch the game. Then look at `run` in that action |
| `I saw nothing change after dash. Some actions work only at the right moment.` | `check` did the action once, and no value answered. It may not be ready yet, or it does nothing | Do it when it can work: `taketurn-host do dash --state`. If you still see nothing, look at `run` in that action, or share the value it changes |
| `The game stopped answering: strike took more than 1 s, and I wait no longer for it.` | That call did not come back in time. A long load or an endless loop holds the game up | Look at the game's window, then try the same once more |
| `The game said no to dash each of the 12 times:` in an attempt's notes | A rule asked for it only when the game did not allow it | Add the value that says when it is ready, such as `s.player.canDash`, to that rule |
| `Your state has "held". TakeTurn uses that name for a world that is stopped.` | Your game shares a value under a name the host reads in its own way | Give your value another name, such as `holding` |
| `The game took more than 15 s to reset.` | A new level loads for a long time, or the reset never ends | Look at the game. Let `reset` answer once the new round stands |
| `The game's time stood still. A menu may be open, or the game may have stopped.` in an attempt's notes | `time` and the rest of the state did not change for 5 seconds | Close the menu in `reset`, or look at the page's console |
| `No rule acted for 87 s of play, from 12 s on.` in an attempt's notes | None of your rules asked for anything in that time, so the player stood there | Look at what your rules wait for: a value may be `null` or never get there. `taketurn-host state` shows them all |
| `The player stayed near x 12, z 3 for 41 s of play, from 8 s on.` in an attempt's notes | Your rules acted, and the player got nowhere: a wall, or two rules that undo each other | `taketurn-host attempts --timeline` shows which rules those were. `--stall 20` ends such an attempt by itself |
| `Your game is minimized, so it stopped.` | Chrome pauses a page while its window is minimized | Restore the window. It can sit behind other windows |
| `taketurn.json has no key for: strike.` | You chose real keys, and this action has none | Add it to `keys`, or use `taketurn-host acts driver` |
| `The script saw nothing for 420 ms, at 31 s: the PC or the game stood still.` in an attempt's notes | Another program kept the PC busy, or your game did a lot of work in one step | A run that was lost just after that says little about the script. Play that seed once more |
| `These stood still before the end: heat stayed at 80 for the last 47 s.` in an attempt's notes | That number moved for most of the run, and then no more | Often that is why the run was lost: a rule for it stopped asking, or the game said no. `taketurn-host attempts 1 --timeline` shows the moment |
| `slowReads` in every attempt | Your game answers once a frame, and the host expects it sooner | Add `"rate": 60` to `taketurn.json`, with your game's own number |
| `Click the game before you play with real keys: another window is in front.` | Something else came to the front while your game opened | Click the game's window once |
| `After trip, the game crashed` or `the game closed` | `check` did that action, and your game ended | Read the lines under it: they are the last ones your game printed. If you started the game yourself, start it again |
| Your game pauses when you click another window | It listens for the focus | Give `connectTakeTurn` `staysAwake: true`, and call it before your game adds its own `blur` listener. Phaser adds one as it starts, and lets go of every key there: call `connectTakeTurn` before `new Phaser.Game` |
| The hero runs on after the host has stopped | Nobody lets go of the key | Give `connectTakeTurn` a `letGo`: [keys that let go by themselves](game.md#keys-that-let-go-by-themselves) |
| Keys do nothing | Another window is in front | Click the game's window, or set `acts` to `driver` in `taketurn.json`, which uses the game's own controls and needs no focus |
| `This sentence has 57 characters. The limit is 45.` | The sentence in `@rule` is too long | Shorten it and save |
| `This game has no action "fly". It has: move, jump.` | A rule asks for something your game does not offer | Use one of the names it lists, or add the action to the endpoint. `taketurn-host try` knows the actions from the last time the game was opened, so after you add one, run `taketurn-host open` first |
| Saving the script does nothing | The attempt has ended | Run it again, or use `taketurn-host run --live --keep-trying` so that a new attempt follows each loss |

## Attempts and tests

| You see | Why | Do this |
|---|---|---|
| `A window of the soak did not say whose it is.` | Your game is a program, and its request has no process id | Add `pid` to its `/connect` request: [your own program](commands.md#open-and-check) |
| `The game's page loaded again in the middle of a fight.` from a soak | You saved a file of the game, and your dev server loaded the page again | Tell it not to. With Vite: `server: { hmr: false }` in `vite.config`. A save shows after `taketurn-host open` |
| `8 thrown out, because the PC was too slow for a fair fight.` from a soak | The script saw nothing for over 100 ms, so a loss would not be its fault | Nothing: those seeds are played again. The report says how many windows this PC can play. To play one after the other: `taketurn-host run a.py b.py --seeds 1-10` |
| `Only 2 of these 20 fights were different.` from a soak | The seed hardly changes your game, so the script played the same fight again and again | Let the seed change what comes, when, and how much |
| Every run ends the same way | They used the same seed, the number that decides every random choice, so each run was the same fight | Use `taketurn-host run --keep-trying --times 50`, without `--hold-seed` |
| `This game has no levels to choose.` | `reset`, the tool that restarts your game, has no `level` option | [Add `level` to `reset`](game.md#start-on-any-level), or write `levels: true` if you use `recordTape`. Then pass `--level` |
| `Attempt 2 has no recording.` | Your game has no tape, so its runs cannot be played again | [Add a tape](attempts.md#add-a-seed-and-a-tape-to-your-game), and play once more. To film a run without one: `taketurn-host run --live`, then `taketurn-host record 10` |
| `There is no recording of attempt 99.` | That attempt was never played | Run `taketurn-host attempts` to see the list |
| A test still passes after you changed the game | The open page has the old code | Run `taketurn-host open`, then the test again. `taketurn-host test watch` loads the new code by itself |
| `I do not know how this game is built.` | `bundle` puts your game in the file, so it needs to build it | Add `"build": {"command": "npm run build", "out": "dist"}` to `taketurn.json` |
| `Attempt 1 is seed 1 and attempt 3 is seed 2.` | You asked for a clip of two different fights | Choose two attempts on one seed, or add `--any-seed` |
| A test ends differently | The game or Chrome has changed since you saved the test | If you meant to change the game, save the test again |

## From Python

| You see | Why | Do this |
|---|---|---|
| `TT-090` | The game was already open, so TakeTurn asks you to confirm that it may take control | Pass `assume_ownership=True` when you attach |
| `TT-131` | You gave the listener an address that is not on this computer | Use `127.0.0.1` |

## When you cannot tell what is wrong

Run `taketurn-host check`. When something is in the way, it prints what to try. If you installed the library with pip, run `taketurn doctor` too.
