"""Today's history window of the app with the same 500 rows, to compare with."""
import ctypes
import multiprocessing
import threading
import time
import tkinter as tk

import win
from sample import ROWS, find

NOW = time.time()
ITEMS = {row["id"]: {"id": row["id"], "kind": "text", "text": row["text"], "pinned": row["pinned"], "used_at": NOW - 60 * row["id"],
                     "source": "remote" if row["id"] % 2 else "local", "has_thumbnail": False} for row in ROWS}


def serve(connection):
    """What history/panel.py answers."""
    while True:
        try:
            request = connection.recv()
        except (EOFError, OSError):
            return
        value = True
        if request["op"] == "list":
            value = {"items": [ITEMS[row["id"]] for row in find(request.get("query", ""))], "enabled": True, "persistent": True,
                     "saved": True, "pause": None, "view": {}, "reads_images": False}
        connection.send({"reply": request["seq"], "value": value})


def main():
    options = win.options()
    import i18n
    from gui import history_window, theme
    theme.enable_dpi_awareness()
    i18n.set_language("vi")
    if options.dark:
        theme.system_is_dark = lambda: True
    here, there = multiprocessing.Pipe()
    threading.Thread(target=serve, args=(here,), daemon=True).start()
    wanted = []
    win.on_event("show", lambda: wanted.append(1))
    while options.hidden and not wanted:  # The app keeps such a process ready too, with its code loaded and no window.
        time.sleep(.005)
    window = history_window.HistoryWindow(there, tk.Tk())
    window.root.title(win.TITLE)
    window.root.geometry(f"+{win.PLACE[0]}+{win.PLACE[1]}")
    window.root.mainloop()


if __name__ == "__main__":
    main()
