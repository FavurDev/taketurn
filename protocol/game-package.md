# Game packages, version 1

A game can hand `taketurn-host` a package: one ZIP that makes the host fit that game. It goes over the connection the game already has, [TTIC v1](ttic-v1.md), as two text resources. A game that offers none is played as before, and an older host never asks.

The host's side is in `packages/host/src/taketurn_host/packages.py`. What a package may do, and why, is in [design/05-packages.md](../packages/host/design/05-packages.md).

## The wire

`resources/list` names both, once each. `resources/read` answers one of them, by its `uri`:

```json
{"resources": [
  {"uri": "taketurn://package/v1/manifest", "name": "Package for taketurn-host", "mimeType": "application/json"},
  {"uri": "taketurn://package/v1/archive", "name": "The package, a ZIP in base64", "mimeType": "text/plain"}
]}
```

```json
{"contents": [{"uri": "taketurn://package/v1/manifest", "text": "{\"size\":4210,\"sha256\":\"9f86d081...\"}"}]}
```

- **Manifest.** A JSON object, 2048 letters at most. `size` is the ZIP's size in bytes. `sha256` is its SHA-256, in 64 small letters and digits. The host ignores any other field.
- **Archive.** That ZIP in standard base64, with its padding, and no spaces or line breaks.

The host asks after the game is ready and before it says that the game is open. It waits 1 second for the list, 3 for the manifest and 5 for the archive. It asks for the archive only when it does not have that SHA-256 yet.

In a web game, `gamePackage()` from `taketurn-helpers.js` does all of this:

```js
connectTakeTurn({ name: "My Game", state, actions, resources: gamePackage("./taketurn-package.zip") });
```

The page loads its ZIP when the host asks for it, so a player never does. For a game whose endpoint has no resources, name the folder in `taketurn.json`: `"package": "taketurn/package"`. That goes before what the game offers, so a maker can work on a package and open the game again to see it.

## The ZIP

- 1 to 524,288 bytes, at most 256 entries, and 4 MiB when it is unpacked.
- Stored or deflated files. No links and no passwords.
- Paths with forward slashes, 120 letters and 8 parts at most. A part has letters, digits, `_`, `.`, `+` and `-`, does not start with `.`, `+` or `-`, does not end with a dot, and is no Windows device name such as `NUL`. Two paths may not differ in capital letters alone.
- `taketurn-package.json` at the root, 64 KB at most. A ZIP without it is a kit of files alone: the game names it with `id` and `version` in the manifest, and the host only keeps it.

One wrong path refuses the whole ZIP. `taketurn-host package build <folder>` makes a ZIP that fits, and `taketurn-host package check <folder>` reads one as the host does.

## taketurn-package.json

```json
{
  "format": 1,
  "id": "thin-ice",
  "name": "Thin Ice",
  "version": "1.0.0"
}
```

| Field | What it is |
|---|---|
| `format` | `1` |
| `id`, `version` | 1 to 64 letters, digits, `.`, `_`, `+` or `-`, and a letter or a digit first |
| `name` | For people. 60 letters at most. Without it, the `id` |

The host ignores a field that it does not know here, so a package can be newer than the host. Each part below is checked by itself. A mistake in one leaves out that part alone, and `package check` names it.

### How the game is played: mode and turn

`"mode": "live"` is for a game that waits for a decision each turn: an agent stays and plays by hand. `"script"`, the default, is for a game that needs answers many times a second: the agent writes rules. The player can choose the other one with `"mode"` in `taketurn.json`.

`turn` says how a turn looks in the state, so that `wait_for_turn` knows when to answer:

```json
"turn": {
  "number": "turn",
  "decide": {"path": "phase", "is": ["setup", "plan"]},
  "left": "left", "scale": 0.1,
  "over": {"path": "phase", "is": "over"}
}
```

`number` counts the turns. `decide` is true while there is something to decide. `left` is the time that is left, and times `scale` it is in seconds. Without `over`, the match is over when the state says `over`. A test has a `path` in the state and one of `is` (a value, or a list of them), `above` and `below`.

### Which rules it has: rules

`"rules": "13"` is a name for the game's rules, of 24 letters at most. Change it when a result from before no longer compares with a new one: other numbers, other costs, other plants. A fix to a text or a color needs no new name.

The host saves the package's id, version, SHA-256 and `rules` with each run and each live match. It compares only those with the same `rules`: the best run, the table and the count of wins. It says so when there are others.

### What the agent reads: guide and playbook

```json
"guide": {"start": "guide/start.md", "rules": "guide/rules.md", "examples": ["guide/opening.md"]},
"playbook": {
  "voice": "A calm gardener who has seen many springs.",
  "words": [{"word": "Sap", "say": "sap, like map", "means": "What planting costs"}],
  "calls": ["The Lotus takes the corner next turn"],
  "when": {"a rivalry": "Name the neighbor who is closest.", "a quiet turn": "Say what you are waiting for."},
  "lines": ["Two plots and a prayer."]
}
```

The three guide files are plain text, UTF-8: 6,000 letters for `start`, 16,000 for `rules`, and up to three examples of 6,000. `describe` hands all of it to the agent once, under `fromTheGame`, with a note that it is the game's advice and that the player's own wishes go first.

### What the window shows: look, panel and moments

All three are data. The host draws from its own fixed sets, and no HTML, JavaScript, CSS or picture from a package reaches its window. The one file that does is a font.

```json
"look": {
  "ink": "#10241a", "panel": "#183426", "text": "#fff6e0", "muted": "#b7c9a8", "accent": "#ff8fb1", "alarm": "#ffb03a",
  "face": "storybook", "fonts": {"title": "fonts/garden.woff2"}, "backdrop": "petals", "corner": "leaf"
}
```

A color is `#` and six digits, and one that you leave out is the host's own. The host refuses a look with a pair that is hard to read: 4.5 to 1 for `text` on `ink` and on `panel`, and 3 to 1 for `muted`, `accent` and `alarm`.

- `face`: `plain`, `machine`, `storybook`, `poster`, `hand`, `wide`. The host draws these with fonts of the player's system, so they differ a little from one system to the next
- `fonts`: your own, which look the same on every system. `title` draws the panel's title and the large words and numbers. `text` draws all the words of your game: the title, the widgets' values, the agent's call, quote and rules, and the news. Labels keep the host's letters. Letters that your font lacks come from the host's
- `backdrop`: `plain`, `snow`, `petals`, `embers`, `stars`, `grid`, `waves`, `clouds`, `eyes`
- `corner`: `round`, `square`, `cut`, `leaf`, `brick`

A font is a file of the package: one typeface in WOFF2, 256 KB at most, and 2 MB at most when it is opened. Keep `face` too: the window uses it when a font does not load. A font never draws the host's own words, such as the bar, the buttons and the question if your tools may run. Take a font whose license lets you pass it on, and put that license beside it.

`panel` has a `title` and up to 8 `widgets`. Each has a `kind`, and may have a `label` and `"wide": true`.

| `kind` | It shows | It takes |
|---|---|---|
| `clock` | Seconds, with a bar that runs out | `path`, `scale`, `max`, `low`, `says` |
| `number` | One large number | `path`, `scale`, `unit`, `low`, `says` |
| `meter` | A bar | `path`, `max`, `low`, `says` |
| `pips` | A few that are full or empty, such as hearts | `path`, `max`, `low` |
| `dial` | A round gauge | `path`, `max`, `low`, `unit`, `says` |
| `words` | One word, such as the phase | `path`, `says` |
| `standings` | A table, best first, that marks the player and the closest rival | `path` to a list or an object, `name`, `score`, `me`, `goal` |
| `bars` | Up to 6 bars | `values`: a `path` and a `label` each, `max` |
| `track` | A place on a line | `path`, `from`, `to`, `marks`: `at` and `label` |
| `map` | What is around the player | `me`, `things`: a `path` and `as` (`dot`, `foe`, `gift`, `ring`, `big`), `x`, `y`, `reach` |
| `trail` | How a number went | `path`, `scale` |

`max`, `me` and `goal` are a number or a `path`. At `low` or under it, the widget turns to the alarm color. `says` gives other words for some values, such as `{"aim": "It takes aim"}`.

`moments` says what counts as news, up to 24:

```json
"moments": [
  {"path": "player.hearts", "falls": true, "say": "Hit! {player.hearts} left", "tone": "bad"},
  {"path": "phase", "becomes": "over", "say": "The garden is full"}
]
```

A moment has a `path` and one of `becomes`, `rises`, `falls` (`true`, or by how much at least), `above` and `below`. `when` is a test that must hold too. `say` may name values of the state in braces. `tone` is `news`, `good` or `bad`. The window shows it, and an agent hears of the last one with its next `get_state` or `wait_for_turn`. When two happen at once, it hears the one that comes first in your list, so begin with what matters most. The same moment is not told twice in 2 seconds.

With `"speak": {"action": "comment", "arg": "line"}` in `playbook`, a line that the agent says goes to that action of the game too, so the game can show it.

### What must be there first: requires and lobby

```json
"requires": {
  "host": "1.0",
  "programs": {"python": "3.11", "ffmpeg": ""},
  "python": {"numpy": "1.26"},
  "signin": [{"name": "Garden account", "test": {"path": "account.signedIn", "is": true}, "how": "Press Sign in at the top"}]
},
"lobby": {"action": "join"}
```

A version is the least one that works, and `""` takes any. The host looks for these programs and no others: `python`, `node`, `ffmpeg`, `git`, `java`, `dotnet`, `godot`. It asks each for its version. `python` names packages in the Python that the player's own `python` starts. A sign-in is a test on the state, so the game has to share if the player is signed in, and never who they are.

`open` names what is missing, and `taketurn-host preflight` shows the whole list. `lobby.action` starts the lobby timer, so the host does not do it until everything is there. The player can go on without the check with `"preflight": false` in `taketurn.json`.

The host installs nothing and signs in nowhere. It says what to do, and the player does it.

### Programs of its own: tools

```json
"tools": {"run": "tools/garden.py", "has": ["legal_moves", "preview_plan", "explain_result"]}
```

There are three names, and a package has any of them:

- `legal_moves`: every move that is allowed now
- `preview_plan`: what a plan would do, before the agent does it
- `explain_result`: why the last turn went as it did

`run` is one file of the package, `.py`, `.mjs` or `.js`. The host starts it anew for each question. It reads one JSON object from its input, `{"tool", "args", "state", "before"}`, and prints one JSON object or list of 64 KB at most. `before` is the state when the turn before this one began, or `null`. Python gets its standard library and no packages. JavaScript needs Node on the player's computer, and Node lets it read only its own folder.

**Tools are code, so nothing runs until the player says yes.** The player does that with a button in TakeTurn's window, or by typing `taketurn-host package trust` at a terminal. The yes is for one SHA-256: a package that changed asks again. `package distrust` takes it back. The MCP connector has no tool that says yes, and the host refuses it from there.

A tool runs in a process of its own, in an empty folder, for 10 seconds at most, and without the player's environment variables. That keeps mistakes small. It is not a cage: a program that the player allowed can do what any program can, and the question says so.

## What the host does with it

- It checks the size and the SHA-256, reads every path, and only then writes the files. They go to a new folder that gets its own name when it is whole, so there is never half a package.
- It keeps `archive.zip` and `files/` in `<host data>/packages/<the first 20 letters of the SHA-256>/`. It checks the SHA-256 of the ZIP again each time, and reads its own parts from there. A change in `files/` changes nothing for the host. The 32 packages that were used last are kept.
- It never runs, imports or installs anything because a package came. A SHA-256 shows that a file came whole. It does not show who made it.
- When something is wrong, the game is open and can be played. `taketurn-host package` says what was wrong.
