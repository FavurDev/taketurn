# A game that cannot open a socket

Some sites run a game in a sandbox with no WebSocket and no fetch. Then the game cannot dial the host, as [TTIC](../../../protocol/ttic-v1.md) asks. Two things still work there: the game can have a text field, and it can print to the console. This page says how the host uses the two, and why this way. The contract is in [protocol/field-link.md](../../../protocol/field-link.md).

## How it goes

1. The player's `taketurn.json` says `"link": "field"`. The host opens Chrome with a pipe for DevTools, in a saved profile for that site.
2. The game makes a text field and prints that it is ready.
3. `field.py` dials the library's own listener for the game, as a page does. Each request of the library's goes into the field, and the answer comes back as a console line.

So the rest of the host has no second path. `describe`, `get_state`, actions, `wait_for_turn` and the two package resources are the same calls as before. `field.py` knows no site and no game.

## What we chose

| Choice | Why |
|---|---|
| A pipe, and no debugging port | Any program on the computer can use a port to steer a browser where somebody is signed in. The pipe belongs to the host alone. When the host is gone, Chrome closes |
| `"link": "field"`, and not for every game | DevTools can see a page. A game that can dial needs none of that |
| To look and to insert are one step | With two steps a click can come between them, and the text lands in a chat. One small function in a world beside the page's code checks that the field has the focus and inserts the text there, as if typed. It is the only code that we run in a page |
| When the platform makes the field, the text goes to the game's frame alone | Nothing marks such a field, and to look and to insert are two steps then. Chrome can take text for one frame's process. When the focus is elsewhere, it drops the text. So the site's own chat never gets it |
| The host never takes the focus | A person may be typing. It waits 0.8 s, sends nothing, and says so. The game takes the focus back when nobody types |
| A number for each request, and the game's own id for each page load | So an answer has one owner, and a request for an old page does nothing in the new one |
| The game answers "got" at once, and the result later | That the text arrived does not mean that the game accepted it |
| One saved profile for each address: scheme, name and port | The player signs in once. A new project folder does not ask again. It is in the host's own data folder, under `browsers`. A game that dials the host keeps its profile where it was |

## Who may do what

- **One window.** The host attaches to the window that it opened, while it shows the site that was opened. When it goes elsewhere, such as to a sign-in page on another site, the host lets go. It never attaches to a second window.
- **One frame.** Each console line comes with the frame that printed it. A worker counts as the frame that it works for. The frame has to be from the site that was opened. Another site needs `taketurn-host allow`, which only a person does. All other lines are dropped and not logged.
- **Everything a page prints is a stranger's.** A line has 1 MB at most. Only an answer to the request that is open now counts, and only the first one.
- **No secrets.** The host types nothing but its own requests, and reads no field, cookie or storage. The library's token never enters the page.

## Signing in

The player signs in by hand, in the game's window. The host never types, reads or stores a password, cookie or token of the player's. Chrome keeps the sign-in in the saved profile, as it does for any site.

Chrome tells a page when a program controls it, and some sign-in pages then say no. So there is a second way:

1. `taketurn-host open --sign-in` closes the game's window and opens the same profile as a normal window, with no DevTools at all. The host knows only that it is there.
2. The player signs in and closes that window.
3. `taketurn-host open` opens the game with the pipe again, and the site knows the player.

The host does not close that window to open the game, because the player may be in the middle of it. It goes when the host shuts down.

**Two Chromes cannot share one profile.** The host looks before it starts one, and says so when a sign-in window or another host has it. When another one comes in the moment between, Chrome ends with its own code for that, and the host says the same.

## An account of the agent's own

`open --as agent` plays in another account than the player's. Nobody signs in by hand for it.

- **One file knows a site.** `agents.py` has Spawn's address and the questions that Spawn's `llms.txt` describes: make an account, say whose key this is, and give a door. A second site would be a second entry there. The rest of the host knows only that a window may open at another address first.
- **The door works once.** It is an address with a code in it. The host asks for it after the game's window closed and opens the game through it. It is in no answer, no log and no file of ours, and `state` shows the game's own address. The browser's history keeps it, and it is worth nothing by then. Chrome gets it on its command line, where the player's other programs could read it before Chrome uses it. Our own window gets it through its pipe.
- **A browser of its own.** The agent's saved browsers are in `agent/browsers` in the host's folder, and the player's stay where they were. A door asks a question when the browser holds an account already, and nobody is there to answer. So the host remembers which browsers went through and then closed by themselves, and `--sign-in` starts with an empty one. One that crashed may have lost the sign-in, and the site would show the agent as a guest. So that one starts empty too.
- **How the host knows that it went through:** the game's own page spoke. That it may not connect yet makes no difference.
- **The key is in the system's keychain,** and `accounts.json` has only the name. The host tries the keychain before it makes an account, because a site shows a key once. A keychain that is a plain file does not count.
- **A yes first.** At a terminal the player types it. An agent's shell has no terminal, so there the agent has to write `--yes`, and the tool says to ask. That is a rule for the agent and no lock. A key goes to the site alone and follows no redirect.

## Once, and not twice

An action has a mark, `once`, and the game keeps the answers of its last 16. So the host may put the same request in again, under the same number, when no "got" came.

When the library waited no longer, nobody knows how the action went. If the agent then asks for exactly the same, it is the same request with the same number, and the agent hears how the first one went. Any other action ends that.

When the page loads again in the middle, the game has forgotten its numbers. The host does not send the action again. It says that the action may have arrived, and to look at the state first.

## What does not work this way

- A click into another field of the same game, in the few milliseconds between the look and the insert, gets the text there. It has our prefix, and the game should drop it.
- `soak` and `export` open windows of their own, so they say no.
- A site that signs a player out when the browser closes asks again each time.
- A second host with its own data folder has its own profiles, and so its own sign-in.
- A frame from another site cannot take the focus by itself. So the player clicks on the game once after it opened.
- Nothing here is in the way of a game that has a socket.
