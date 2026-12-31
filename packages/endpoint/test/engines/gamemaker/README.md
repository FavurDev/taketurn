# Hop in GameMaker

The test game of `ENGINES.md`, as plain code. **Nothing here has run in the real GameMaker yet**: it was written and checked against the manual only.

## Put it together

1. In GameMaker (2024 LTS or newer) make a new blank project with the name `Hop`, in GML Code.
2. Make a Script asset `taketurn`. Replace all that is in it with `gamemaker/taketurn.gml` from the endpoint folder.
3. Make an object `obj_hop`. It needs no sprite, and Persistent stays off. Give it these events and paste one file into each:

   | Event | File |
   |---|---|
   | Create | `obj_hop_Create.gml` |
   | Step > Step | `obj_hop_Step.gml` |
   | Draw > Draw | `obj_hop_Draw.gml` |
   | Asynchronous > Async - Networking | `obj_hop_Async_Networking.gml` |

4. Open the first room. Make it 960 wide and 540 high, and put one `obj_hop` in it.
5. Press Run. Left and right walk, space jumps.
6. In the Windows Game Options, leave full screen off. Then build an executable (Create Executable, as a zip) and unpack it.

## Run the shared test

```
cd packages/host
uv run python ../endpoint/test/engines/conform.py -- <folder>/Hop.exe
```

Leave the game's window in front while it runs. On Windows the endpoint presses no key when another window is in front, because that window could get it.

Two checks cannot pass:

- `name, title, page, try and pid`: GameMaker cannot tell its process id, so the endpoint sends none.
- With `conform.py --dies -- <folder>/Hop.exe dies`: `a crash is told`. GameMaker gives no more events after an error that ends the game, so nothing can be answered. The next run tells the crash instead, until its first reset.

To see what the game printed, start it with `-output log.txt`.
