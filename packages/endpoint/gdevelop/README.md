# TakeTurn in a GDevelop 5 game

Your agent reads the running game and plays it. Players never notice: without `?taketurn=1` in the address, the code stops at its first lines.

1. Open the events of your game's first scene. Add an event with no condition, and in it a **JavaScript code** event.
2. Paste all of `taketurn.js` into it. Change the part marked `Change this part`: the names of your objects and variables, your keys, and `PLAY` when the first scene is a title.
3. Make a folder for the test, such as `my-game-test`. Export the game as **Web (HTML5)** to a folder named `export` inside it.
4. Beside `export`, put a file named `taketurn.json`:

   ```json
   {
     "url": "http://127.0.0.1:8000",
     "start": "uv run --no-project python -m http.server 8000 --bind 127.0.0.1 --directory export"
   }
   ```

5. In `my-game-test`, run `taketurn-host open`, then `taketurn-host check`. After a change, export again and run `open` again.

The editor's normal preview window cannot connect: it is a file, not an address.

`reset` starts the scene `PLAY` again, with your global variables as they were at the start.
