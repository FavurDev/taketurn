# The field link, version 1

For a web game that has no network: no WebSocket and no fetch. `taketurn-host` writes its requests into a text field of the game's, and the game prints its answers to the console. What they say is [TTIC v1](ttic-v1.md), with the same methods and results. A [package](game-package.md) goes over it unchanged.

A game that can open a socket does not need this. Why it is made this way is in [design/06-field.md](../packages/host/design/06-field.md).

`taketurn-field.js` does all of the game's side in a page that has a DOM:

```js
import { connectTakeTurn } from "./taketurn-field.js";

connectTakeTurn({ name: "My Game", on: isAgentPlaying, state, actions, resources });
```

It takes what `taketurn-endpoint.js` takes. `on` turns it on where the game cannot see `?taketurn=1` in its own address. `field` is a text field that you made. For [a platform that makes the field](#when-the-platform-makes-the-field) there is `taketurn-platform.js`. The player's `taketurn.json` has `"link": "field"` and `"url"`.

## Every line

One line is the prefix `taketurn/field/1 `, with the space, and then one JSON object. It has 1,048,576 bytes at most, in UTF-8. The `1` is the version.

The game prints each line with `console.log` and one argument, a string. It is one call for each line, and no line is split.

## The field

- An `<input type="text">` or a `<textarea>` in the game's own frame, that can be written to, with no `maxlength`.
- One of these is exactly `taketurn-field`: `name`, `id`, `data-taketurn-field`, `aria-label` or `placeholder`.
- It is not hidden with `display: none` or `visibility: hidden`, because then it cannot have the focus.

**The game keeps the focus in it**, and takes it back when nothing else that takes text has it. It leaves a chat or a name field alone. The host inserts only while the field has the focus, and never moves the focus itself.

The text arrives as one `input` event and replaces what was there. The game takes it and empties the field.

## When the platform makes the field

Some platforms give a game no page. Its code runs in a worker, and its text field is an element that the game can neither name nor mark. Then the game tells the host where the focus is, in two lines of its own:

```
taketurn/field/1 {"page":"k3v9x2m1q8w7e6r5","event":"ready","focus":false}
taketurn/field/1 {"page":"k3v9x2m1q8w7e6r5","event":"focus","on":true}
```

- `focus` in the `ready` line says that the platform makes the field, and if that very field has the focus now. A game in a worker always sends it.
- A `focus` line follows each time that changes. It is about the field for the host only. When the player types in a chat or in another field of the game, it is `false`.
- The game says `ready` again each second until a request comes, because the first one may come before the host listens.
- The game empties the field after each request. A platform may do that a moment late, so the field can hold the last request and the next one. Then the last whole one counts.
- `page` needs something that differs for each load, such as the time. On some platforms the random numbers are the same each time.

The host inserts only while the game says that its field has the focus, and a frame of the game's address has it too. The insert goes to that frame alone, so it can never reach the site around the game. When the browser keeps the site and the game in one process, it cannot be kept apart like that, and the host sends nothing.

With `taketurn-platform.js` it is one call at each step of the game:

```js
const link = connectTakeTurn({ name: "My Game", on: isAgentPlaying, state, actions, resources });
// at each step, with the platform's own words for the two:
if (link.look?.(theText, itHasTheFocus)) emptyTheField();
```

The file uses nothing of a browser: no page, no timer and no address, and not a word of them, because some platforms refuse a file for the word alone. So it cannot load the page again, and it has a `reset` only when the game gives one.

## The game says that it is ready

Once the field is there and the game can answer:

```
taketurn/field/1 {"page":"k3v9x2m1q8w7e6r5","event":"ready"}
```

`page` is a new random id for each load of the page: 8 to 64 letters, digits or `-`. It is in every line in both directions.

## A request

```
taketurn/field/1 {"page":"k3v9x2m1q8w7e6r5","id":7,"once":true,"method":"tools/call","params":{"name":"plant","arguments":{"plot":3}}}
```

- `id` is a number from 1 that goes up. The game does nothing with a request for another `page`.
- `method` and `params` are those of TTIC: `tools/list`, `tools/call`, `resources/list`, `resources/read`.
- `once` stands on an action. The game keeps the answer of at least the last 16 of these. When the same `id` comes again, it answers the same and does not do it again. This holds also while the first one still runs.

## The answers

```
taketurn/field/1 {"page":"k3v9x2m1q8w7e6r5","id":7,"got":true}
taketurn/field/1 {"page":"k3v9x2m1q8w7e6r5","id":7,"answer":{"result":{"content":[{"type":"text","text":"ok"}],"structuredContent":{},"isError":false}}}
```

- `got` comes at once. It means that the text arrived, and nothing more. Without one in 1 second the host inserts the same request again, three times in all. For a field that the platform makes, it is each 0.15 seconds and seven times.
- `answer` holds `result` or `error`, as in TTIC. Other fields in it are ignored. A game that only sent a plan to its server does not say that it was accepted: it says `sent`, and the state shows it when the server has it.
- The host waits as long as it does over a socket: 1 second for an action, and 5 for a read that somebody asked for.

A second answer to the same `id`, an answer to another `id` and a line with a mistake are dropped.

## What the game says by itself

A line with `event` answers nothing. There are three: `ready`, `focus`, and `bye` when the page goes away. The host ignores any other event, and so may a later game send more. News of the match goes into the state, which the host reads by itself.

## Which lines count

The host reads the console of the window that it opened, while that window shows the site that was opened. The line has to come from the code of a page in one of these frames, or from a worker of such a page:

- one from the site that was opened, by scheme, name and port
- one that such a page wrote itself: `srcdoc`, `about:blank` or `blob:`
- one from a site that the player allowed with `taketurn-host allow <address>`

A `sandbox` on the frame changes nothing. The first frame that says `ready` is the game until it goes away, and all other frames are ignored. A public address that was opened needs `allow` too, as with a socket.

## Old and new

| | What happens |
|---|---|
| A host from before this, and `"link": "field"` | It does not know the word. It opens the game as before and says that it did not connect |
| This host, and a game with no field link | It says that nothing in the page said that it is ready |
| A game with a later version than the host | The host says which version the game speaks |
| A new field in a line | Ignored, on both sides |
