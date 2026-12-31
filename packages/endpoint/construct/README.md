# TakeTurn in a Construct 3 game

Your agent reads the running game and plays it. Players never notice: without `?taketurn=1` in the address, the script does nothing.

1. In the Project Bar, right-click **Scripts** and import two files: `taketurn.js` from here, and `taketurn-endpoint.js` from the folder above.
2. Select `taketurn.js` and set **Purpose** to **Main script**. If your project has a main script already, leave both at **(none)** and add this line at its top: `import "./taketurn.js";`
3. Change the part marked `Change this part` in `taketurn.js`: your layout, your object, its behavior, and the values to share.
4. In the project's properties, set **Use worker** to **No**. A worker cannot see the page's address.
5. Export as **Web (HTML5)** with **Minify mode** off. Unzip it into a folder named `export`, inside a new folder for the test.
6. Beside `export`, put a file named `taketurn.json`:

   ```json
   {
     "url": "http://127.0.0.1:8000",
     "start": "uv run --no-project python -m http.server 8000 --bind 127.0.0.1 --directory export"
   }
   ```

7. In the test folder, run `taketurn-host open`, then `taketurn-host check`. After a change, export again and run `open` again.

Construct's own preview does not work with this: its address belongs to every Construct user, so do not allow it.
