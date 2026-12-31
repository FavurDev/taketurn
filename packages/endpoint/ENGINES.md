# Endpoint files for engines and languages

One file for each engine, ready to copy into a game. It does what `src/taketurn-endpoint.js` does for a browser page: it finds `taketurn-host` on this computer, connects, and answers. The maker writes only what the game shares and what the player can do. `godot/taketurn_endpoint.gd` is the pattern to read first.

| Engine | File | The test game |
|---|---|---|
| Godot 4 | `godot/taketurn_endpoint.gd` | `test/engines/godot/` |
| Rust | `rust/taketurn.rs` | `test/engines/rust/` |
| Unity, MonoGame, any C# | `csharp/TakeTurnEndpoint.cs`, and `unity/TakeTurnUnity.cs` on top | `test/engines/csharp/`, a C# console game. The Unity file only compiles against stand-ins so far, not run in Unity yet |
| Unreal, any C++ | `cpp/taketurn.hpp`, and `unreal/TakeTurnSubsystem.h` and `.cpp` on top | `test/engines/cpp/`, a C++ console game. The Unreal files only compile against stand-ins so far, not run in Unreal yet |
| Python, Pygame | `python/taketurn_endpoint.py` | `test/engines/python/` |
| Java and Kotlin, libGDX | `java/TakeTurnEndpoint.java` | `test/engines/java/` |
| Go, Ebitengine | `go/taketurn.go` | `test/engines/go/` |
| LOVE 11, not run yet | `lua/taketurn.lua` | `test/engines/love/` |
| GameMaker 2024, not run yet | `gamemaker/taketurn.gml` | `test/engines/gamemaker/` |
| RPG Maker MZ | `rpgmaker/TakeTurn.js`, a plugin with the browser file inside | `test/engines/web/`, against stand-ins |
| GDevelop 5 | `gdevelop/taketurn.js`, with the browser file inside | the same |
| Construct 3 | `construct/taketurn.js`, beside the browser file | the same |

After a new build of the browser file, run `node packages/endpoint/test/engines/web/embed.js`. It puts the new one into the two add-ons that hold it.

## What every file must do

1. **Nothing without `?taketurn=1`** among the program's arguments, or `TAKETURN_TTIC_URL` in its environment. No thread, no socket, no cost. In a release build it can be left out whole, by the engine's own way.
2. **Only 127.0.0.1.** It dials no other address, whatever an answer says: `ws://127.0.0.1:80@other.host/` is another address. It opens no port.
3. **Find the host.** `GET /connect?name=&title=&page=&try=&pid=` on ports 47800 to 47809, the first that answers with `url` or `error`. With `TAKETURN_PORT` in the environment, that one port and no other. The host sets it for a program it starts, and reads it for itself.
   - Every value is URL-encoded. `title` is the window's title now. `page` is one random word for the life of the process. `pid` is the process id. `try` is 1, and grows to 3 when a connection fails before it is registered.
   - Headers: `Host: 127.0.0.1:<port>` and `Origin: http://127.0.0.1`. The host refuses a request without them.
   - Give a closed port 100 ms, because Windows takes 2 s to refuse. Give an open one 10 s to answer.
   - `{"url","session","token"}`: connect. `{"error":"ambiguous","code":"#7Q"}`: put a space and the code at the end of the window's title, ask again after 0.25 s, and take it off once registered. `{"error":"replaced"}`: stop for good, the game plays on. Anything else: ask again after 1 s.
4. **Connect.** One WebSocket to `url`. First message, then at most 5 s for its answer:
   `{"jsonrpc":"2.0","id":1,"method":"taketurn/register","params":{"sessionId":session,"token":token,"protocolVersion":[1],"application":{"name","version","language"}}}`. The answer has `result.status == "registered"`. Error -32600 means refused: say so once in the log, and stop.
   With `TAKETURN_TTIC_URL`, `TAKETURN_TTIC_SESSION` and `TAKETURN_TTIC_TOKEN`, skip step 3 and connect once.
5. **Answer JSON-RPC, in order.** `tools/list`, `resources/list` and `tools/call`. The list of resources is empty, unless the game offers [a package](../../protocol/game-package.md), and then it answers `resources/read` too. The id goes back as it came, a number or a text. A message without an id gets no answer. Errors: -32601 for a method or a tool that is not there, -32602 with the argument's name for one that is missing or of the wrong type. A call answers `{"content":[{"type":"text","text":...}],"structuredContent":{...},"isError":bool}`. A tool that cannot do its work answers `{"error":"why"}` with `isError` true.
6. **The tools.** The maker's actions and tools, and `get_state`, `describe`, `set_acts`, `taketurn.state`, `taketurn.readiness`, `taketurn.reset`. Copy their shapes from the Godot file. There is no `reload`: a program cannot load its new build, so the host opens it again.
7. **The game's thread does the game's work.** Actions and reset run at a frame boundary. The state is read there too. If the language has threads, the socket has one of its own and answers `get_state` from the last frame's copy, so a read takes under a millisecond.
8. **Reset answers after the new state is there.** The first `get_state` after it shows the new run. A reset may need many frames.
9. **Let go.** On reset, and when the connection ends, every held button comes up and `move` stops. A `move` that the maker wrote without the stick helper is called with its defaults, when every argument has one: they mean "stand still". In a browser the game says how, with `letGo`.
10. **A crash is told.** An error the game did not catch shows in the state as `"crash": {"message","where":"file.ext:88","step":null,"t":null}`, and `null` until then. The first one wins, later ones are counted in `more`. If the error ends the program, hold the end back until one `get_state` has read it, 1 s at most, and only while connected. `reset` clears it.
11. **Asking twice is asking once.** A press that is down stays the same press.

## What it should feel like

- One file, no package to install where the language allows it. Where it does not, the fewest and most common ones, named at the top.
- The first line says `TakeTurn endpoint 1.0.0 for <engine>. MIT license. Does nothing unless the game is started with ?taketurn=1.`
- Then ten lines on how to use it, which work when they are pasted.
- Helpers for the engine's own input, so that an action goes through the game's own code: `stick` and `button` in Godot. A stick's sign follows the state: where z grows down the screen, z under 0 is up.
- The engine's own values, such as a vector, may go into the state as they are. NaN and infinity become `null`.
- Plain, short code that a stranger can read in ten minutes. Comments say why. ASCII. No option that nobody asked for. 170 to 450 lines, 550 where the language has no WebSocket or JSON of its own, 800 in GameMaker and 700 in Lua, 650 in Go, whose layout takes more lines, and 950 in C++, which has none of the three.
- Never print or save the token.

## The test game: Hop

Every engine's test game is the same small game, and it does not need a screen for the test. Its window, or its title when it has no window, is `Hop`.

- `state`: `player` with `x` and `z` (z is the height on screen, 420 is the ground), `spike` (how far away the next one is, or null), `passed`, `gaps` (the eight waits between spikes, in seconds, made from the seed at the start), `time`, `over`, `won`, `killedBy`.
- `move {x}`, default 0: 260 px a second between 40 and 600, starts at 200. `jump {seconds}`, default 0.1: 640 px a second up from the ground, gravity 1700.
- Spikes come in at 1000 px and roll left at 380 px a second. A hit is within 30 px while z is over 380. Eight behind you win.
- `trip`: an error on purpose, in the game's own loop and not in the call. It shows rule 10.
- `reset {seed}`, default 1. The same seed makes the same `gaps`.

## The shared test

`test/engines/conform.py` starts a test game and plays the host. It checks all of the above from outside, so it is the same for every language:

```
cd packages/host
uv run python ../endpoint/test/engines/conform.py -- <program> <arguments>
uv run python ../endpoint/test/engines/conform.py --dies -- <program>      when an error ends the program
```

Add the word `own-move` to the arguments of the Godot, C#, C++, Java or Go game, and it takes `move` itself, without the stick helper. All checks must pass that way too.

It takes a free port and gives it to the game in `TAKETURN_PORT`, so it never meets a host that is in use.
