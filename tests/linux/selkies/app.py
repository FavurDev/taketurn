"""A small program with a window, for the live tests of the Selkies backend.

It fills its window with one colour of its own, writes down every key and click that it receives,
shows what was typed, and counts up by itself. F5 opens a dialog that stays above the window, and
F6 a menu. A click on the block in the middle flips that block between black and white. So both its pictures and
its private log show what really arrived. With --film it paints its whole window in another shade of
grey 30 times a second.

Usage: python app.py NAME COLOUR LOGFILE [--child] [--ignore-term] [--film]
"""

from __future__ import annotations

import itertools
import json
import os
import signal
import subprocess
import sys
import time
import tkinter as tk

BLOCK = (700, 400, 1220, 680)


def main() -> None:
    name, colour, log_path = sys.argv[1:4]
    if "--ignore-term" in sys.argv:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    if "--child" in sys.argv:
        subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(600)"], start_new_session=True
        )
    fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    log = os.fdopen(fd, "a", buffering=1, encoding="utf-8")

    def note(kind: str, **facts: object) -> None:
        log.write(json.dumps({"t": time.time(), "kind": kind, **facts}) + "\n")

    root = tk.Tk(className="TakeTurnFixture")
    root.title(f"taketurn-fixture-{name}")
    root.geometry("1280x720")
    canvas = tk.Canvas(root, bg=colour, highlightthickness=0)
    canvas.pack(fill="both", expand=True)
    block = canvas.create_rectangle(*BLOCK, fill="black", outline="")
    text = canvas.create_text(60, 60, anchor="nw", text="", fill="white", font=("TkFixedFont", 28))
    clock = canvas.create_text(
        60, 200, anchor="nw", text="0", fill="white", font=("TkFixedFont", 28)
    )
    state = {"text": "", "white": False, "ticks": 0}

    def on_key(event: tk.Event) -> None:
        note("key", char=event.char, keysym=event.keysym)
        if event.char and event.char.isprintable():
            state["text"] = (state["text"] + event.char)[-60:]
            canvas.itemconfigure(text, text=state["text"])

    def on_click(event: tk.Event) -> None:
        note("click", x=event.x, y=event.y, button=event.num)
        if BLOCK[0] <= event.x < BLOCK[2] and BLOCK[1] <= event.y < BLOCK[3]:
            state["white"] = not state["white"]
            canvas.itemconfigure(block, fill="white" if state["white"] else "black")

    def open_dialog(_event: tk.Event) -> None:
        dialog = tk.Toplevel(root, bg="#00ff00")
        dialog.title(f"dialog-of-{name}")
        dialog.geometry("900x700+500+200")
        dialog.transient(root)
        dialog.bind("<ButtonPress>", lambda event: note("dialog_click", x=event.x, y=event.y))
        dialog.bind("<KeyPress>", lambda event: note("dialog_key", char=event.char))

        def keep_on_top() -> None:  # Selkies 2.3 may raise a window above its dialog otherwise
            dialog.attributes("-topmost", True)
            dialog.update()
            note("dialog")

        dialog.after(100, keep_on_top)

    menu = tk.Menu(root, tearoff=0, bg="#00ff00", activebackground="#00ff00")
    for number in range(4):
        menu.add_command(
            label=f"entry {number}",
            font=("TkDefaultFont", 40),
            command=lambda number=number: note("choice", number=number),  # type: ignore[misc]
        )

    def on_menu(_event: tk.Event) -> None:  # how large it is depends on the fonts of the desktop
        middle = (menu.yposition(0) + menu.yposition(1)) // 2
        x, y = menu.winfo_rootx() + menu.winfo_width() // 2, menu.winfo_rooty() + middle
        note("menu", x=x, y=y)

    menu.bind("<Map>", on_menu)
    menu.bind("<Unmap>", lambda _event: note("menu_closed"))

    def tick() -> None:
        state["ticks"] += 1
        canvas.itemconfigure(clock, text=str(state["ticks"]))
        if state["ticks"] % 10 == 0:
            note("tick", count=state["ticks"])
        root.after(50, tick)

    root.bind("<KeyPress>", on_key)
    root.bind("<KeyRelease>", lambda event: note("keyup", keysym=event.keysym))
    root.bind("<F5>", open_dialog)
    root.bind("<F6>", lambda _event: menu.tk_popup(600, 600))
    canvas.bind("<ButtonPress>", on_click)
    canvas.bind("<ButtonRelease>", lambda event: note("up", x=event.x, y=event.y))
    root.bind("<MouseWheel>", lambda event: note("wheel", delta=event.delta))
    shades = itertools.cycle(f"#{n:02x}{n:02x}{n:02x}" for n in range(60, 200, 7))

    def film() -> None:
        canvas.configure(bg=next(shades))
        root.after(33, film)

    if "--film" in sys.argv:
        film()
    root.focus_force()
    note("start", pid=os.getpid())
    tick()
    root.mainloop()
    note("end")


if __name__ == "__main__":
    main()
