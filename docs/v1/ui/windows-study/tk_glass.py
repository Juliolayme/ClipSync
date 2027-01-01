"""The history and the tray panel in tkinter: everything on canvases, every shape a picture made by Pillow."""
import ctypes
import time
import tkinter as tk
from tkinter import font as tkfont

from PIL import Image, ImageTk

import draw
import win
from sample import ACTIONS, RAIL, find

STARTED = time.time()
ROW, GAP = 86, 8
LIST = (218, 134, 394, win.HEIGHT - 134)
SLIDE = .45


class Look:
    """Pictures and fonts of one window."""

    def __init__(self, root, dark):
        self.dark, self.colors = dark, win.LOOK[dark]
        self.keep = {}

        def font(size, weight="normal", family="Segoe UI"):
            return tkfont.Font(root=root, family=family, size=-size, weight=weight)
        self.title, self.body, self.small = font(27, "bold"), font(15), font(13)
        self.half = font(15, family="Segoe UI Semibold")

    def photo(self, name, picture):
        self.keep[name] = ImageTk.PhotoImage(picture)
        return self.keep[name]

    def fit(self, text, width, lines=2):
        """The app's own way to cut a text, kept short here."""
        rows, words = [""], text.split(" ")
        for at, word in enumerate(words):
            longer = f"{rows[-1]} {word}".strip()
            if self.half.measure(longer) <= width:
                rows[-1] = longer
            elif len(rows) < lines and rows[-1]:
                rows.append(word)
            else:
                line = longer
                while line and self.half.measure(line + "…") > width:
                    line = line[:-1]
                if len(rows) < lines:  # One word longer than the line.
                    rest = (longer[len(line):] + " " + " ".join(words[at + 1:])).strip()
                    while rest and self.half.measure(rest + "…") > width:
                        rest = rest[:-1]
                    rows[-1:] = [line, rest + "…"]
                else:
                    rows[-1] = line + "…"
                break
        return "\n".join(rows)


class Rows(tk.Canvas):
    """A canvas of its own, because a canvas cannot cut off what it draws. The wall on it stays where it is."""

    def __init__(self, parent, look, wall, place):
        x, y, width, height = place
        super().__init__(parent, highlightthickness=0, borderwidth=0)
        self.look, self.place_at = look, place
        self.place(x=x - 10, y=y, width=width + 20, height=height)
        self.create_image(0, 0, anchor="nw", image=look.photo("list wall", wall.crop((x - 10, y, x + width + 10, y + height))))
        tile, self.out = draw.pane((width, ROW), 22, look.colors["tile"], look.dark)
        chosen, _ = draw.pane((width, ROW), 22, look.colors["tile2"], look.dark)
        self.tile, self.chosen = look.photo("tile", tile), look.photo("chosen", chosen)
        self.badges = {kind: look.photo(f"kind {kind}", draw.badge(kind, look.dark)) for kind in ("text", "link")}
        self.badges["image"] = look.photo("kind image", draw.landscape())
        self.pins = {on: look.photo(f"pin {on}", draw.icon("pin", 20, win.rgb(look.colors["tint" if on else "muted"])))
                     for on in (True, False)}
        self.items, self.offset, self.fitted, self.frames = [], 0, {}, win.Frames("scroll")

    def show(self, items):
        self.items, self.offset = items, 0
        self.redraw()

    def scroll(self, pixels):
        limit = max(0, len(self.items) * (ROW + GAP) - self.place_at[3])
        self.offset = max(0, min(limit, self.offset + pixels))
        self.redraw()
        self.update_idletasks()
        self.frames.tick()

    def redraw(self):
        self.delete("row")
        look, width = self.look, self.place_at[2]
        first = int(self.offset // (ROW + GAP))
        for number in range(first, min(len(self.items), first + self.place_at[3] // (ROW + GAP) + 2)):
            item, top = self.items[number], number * (ROW + GAP) - round(self.offset)
            self.create_image(10 - self.out, top - self.out, anchor="nw", image=self.chosen if number == 0 else self.tile, tags="row")
            self.create_image(22, top + ROW // 2, anchor="w", image=self.badges[item["kind"]], tags="row")
            left = 98 if item["kind"] == "image" else 74
            if item["id"] not in self.fitted:
                self.fitted[item["id"]] = look.fit(item["text"], width - left - 42)
            words = self.fitted[item["id"]]
            lines = words.count("\n") + 1
            start = top + (ROW - 21 * lines - 18) // 2
            self.create_text(left, start, anchor="nw", text=words, font=look.body, fill=look.colors["ink"], tags="row")
            self.create_text(left, start + 21 * lines, anchor="nw", text=item["note"], font=look.small, fill=look.colors["muted"], tags="row")
            self.create_image(width - 16, top + ROW // 2, image=self.pins[item["pinned"]], tags="row")


class History:
    def __init__(self, root, options):
        self.root = root
        look = self.look = Look(root, options.dark)
        colors, dark = look.colors, options.dark
        root.title(win.TITLE)
        wall = self.wall = draw.wall(win.WIDTH, win.HEIGHT, dark)
        veil = Image.new("RGB", wall.size, colors["pane"][:3])
        wall.paste(veil, (0, 0), Image.new("L", wall.size, colors["pane"][3]))
        page = self.page = tk.Canvas(root, highlightthickness=0, borderwidth=0, width=win.WIDTH, height=win.HEIGHT)
        page.pack()
        page.create_image(0, 0, anchor="nw", image=look.photo("wall", wall))
        line = Image.new("RGBA", (1, win.HEIGHT), colors["line"])
        page.create_image(189, 0, anchor="nw", image=look.photo("line", line))
        # The rail, and the drop that slides under the chosen part.
        mark = draw.button((34, 34), 11, dark)
        mark.alpha_composite(draw.icon("logo", 22, (255, 255, 255)), (6, 6))
        page.create_image(16, 19, anchor="nw", image=look.photo("mark", mark))
        page.create_text(60, 36, anchor="w", text="ClipCascade", font=look.half, fill=colors["ink"])
        drop, out = draw.pane((170, 46), 16, colors["tile2"], dark, rim=False)
        self.drop_top = 70 - out
        self.at = 1.0
        self.frames = win.Frames("drop")
        self.drop = page.create_image(10 - out, self.drop_top + 46, anchor="nw", image=look.photo("drop", drop))
        self.parts = []
        for number, (name, text) in enumerate(RAIL):
            pictures = {on: look.photo(f"{name} {on}", draw.icon(name, 22, win.rgb(colors["tint" if on else "muted"]))) for on in (True, False)}
            middle = 70 + 46 * number + 23
            self.parts.append((pictures, page.create_image(24, middle, anchor="w", image=pictures[False]),
                               page.create_text(58, middle, anchor="w", text=text, font=look.half)))
        page.bind("<Button-1>", self.pressed)
        # The head of the page.
        page.create_text(218, 20, anchor="nw", text="Lịch sử sao chép", font=look.title, fill=colors["ink"])
        for name, size, radius, fill, x, y in (
                ("well", (230, 50), 25, "well", 218, 68), ("half", (112, 44), 22, "tile2", 221, 71), ("find", (486, 50), 25, "tile", 458, 68)):
            picture, out = draw.pane(size, radius, colors[fill], dark, rim=name == "find", shadow=name != "well")
            page.create_image(x - out, y - out, anchor="nw", image=look.photo(name, picture))
        page.create_text(277, 93, text="Lịch sử", font=look.half, fill=colors["ink"])
        page.create_text(390, 93, text="Mẫu câu", font=look.half, fill=colors["muted"])
        page.create_image(476, 93, anchor="w", image=look.photo("search", draw.icon("search", 20, win.rgb(colors["muted"]))))
        # No widget of Tk can be see-through, so the field takes one colour from the wall below it.
        below = wall.getpixel((700, 93))
        solid = "#%02x%02x%02x" % win.over(colors["tile"], below)
        self.query = tk.StringVar(master=root)
        self.field = tk.Entry(root, textvariable=self.query, font=look.body, borderwidth=0, highlightthickness=0,
                              background=solid, foreground=colors["ink"], insertbackground=colors["ink"])
        self.field.place(x=506, y=80, width=410, height=26)
        self.query.trace_add("write", lambda *_: self.search())
        # What is chosen, on the right.
        picture, out = draw.pane((316, 388), 26, colors["tile"], dark)
        page.create_image(628 - out, 134 - out, anchor="nw", image=look.photo("peek", picture))
        self.chosen_text = page.create_text(646, 152, anchor="nw", width=280, font=look.body, fill=colors["ink"])
        self.chosen_note = page.create_text(646, 210, anchor="nw", font=look.small, fill=colors["muted"])
        page.create_image(646, 240, anchor="nw", image=look.photo("copy button", draw.button((280, 48), 24, dark)))
        page.create_image(752, 264, image=look.photo("copy", draw.icon("copy", 20, (255, 255, 255))))
        page.create_text(770, 264, anchor="w", text="Sao chép", font=look.half, fill="#ffffff")
        for number, (name, text) in enumerate(ACTIONS):
            color = colors["bad" if name == "trash" else "tint"]
            page.create_image(658, 320 + 52 * number, anchor="w", image=look.photo(f"act {name}", draw.icon(name, 22, win.rgb(color))))
            page.create_text(692, 320 + 52 * number, anchor="w", text=text, font=look.body, fill=color if name == "trash" else colors["ink"])
        self.rows = Rows(root, look, wall, LIST)
        root.bind("<MouseWheel>", lambda event: self.rows.scroll(-event.delta * .8))
        self.choose(1)
        self.search()
        root.update_idletasks()
        self.handle = int(root.wm_frame(), 16)  # GetParent does not know it yet while the window is hidden.
        root.resizable(False, False)  # Every picture would have to be drawn again at every step of a resize.
        win.dress(self.handle, dark, caption=wall.getpixel((400, 0)))

    def choose(self, number):
        for at, (pictures, icon, text) in enumerate(self.parts):
            self.page.itemconfigure(icon, image=pictures[at == number])
            self.page.itemconfigure(text, fill=self.look.colors["tint" if at == number else "muted"])

    def pressed(self, event):
        number = (event.y - 70) // 46
        if event.x < 189 and 0 <= number < len(RAIL):
            self.choose(number)
            self.slide(self.at, number, time.perf_counter())

    def slide(self, start, end, since):
        self.sliding = since
        def step():
            if self.sliding != since:
                return
            share = min(1, (time.perf_counter() - since) / SLIDE)
            self.at = start + (end - start) * (draw.ease(share) if share < 1 else 1)
            self.page.coords(self.drop, 2, self.drop_top + round(46 * self.at))
            self.page.update_idletasks()
            self.frames.tick()
            if share < 1:
                self.root.after(4, step)
        step()

    def search(self):
        items = find(self.query.get())
        self.rows.show(items)
        if items:
            self.page.itemconfigure(self.chosen_text, text=self.look.fit(items[0]["text"], 270))
            self.page.itemconfigure(self.chosen_note, text=items[0]["note"])

    def show(self):
        win.fit(self.handle, *win.PLACE, win.WIDTH, win.HEIGHT)
        self.root.geometry(f"+{win.PLACE[0]}+{win.PLACE[1]}")
        self.root.deiconify()
        self.root.lift()
        win.to_front(self.handle)
        self.field.focus_force()
        self.field.selection_range(0, "end")


class Tray:
    def __init__(self, root, options):
        self.options, self.window = options, tk.Toplevel(root)
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.title(win.TRAY_TITLE)
        self.look = Look(root, options.dark)
        self.page = tk.Canvas(self.window, highlightthickness=0, borderwidth=0, width=win.TRAY[0], height=win.TRAY[1], background="#000000")
        self.page.pack()
        self.window.attributes("-topmost", True)
        self.window.update_idletasks()
        self.handle = win.user32.GetAncestor(self.window.winfo_id(), 2)
        win.dress(self.handle, options.dark, backdrop=win.ACRYLIC if options.tray == "acrylic" else None)
        self.build()

    def build(self):
        page, look = self.page, self.look
        colors, dark = look.colors, look.dark
        self.ground = page.create_image(0, 0, anchor="nw")
        ball, _ = draw.pane((48, 48), 24, win.rgb(colors["ok"]) + (60,), dark, shadow=False)
        ball.alpha_composite(draw.icon("sync", 24, win.rgb(colors["ok"])), (12, 12))
        page.create_image(14, 14, anchor="nw", image=look.photo("ball", ball))
        page.create_text(74, 28, anchor="w", text="Đã kết nối", font=look.half, fill=colors["ink"])
        page.create_text(74, 49, anchor="w", text="2 thiết bị khác", font=look.small, fill=colors["muted"])
        pause, out = draw.pane((44, 44), 22, colors["tile"], dark)
        pause.alpha_composite(draw.icon("pause", 22, win.rgb(colors["ink"])), (out + 11, out + 11))
        page.create_image(302 - out, 16 - out, anchor="nw", image=look.photo("pause", pause))
        tile, out = draw.pane((332, 56), 18, colors["tile"], dark)
        look.photo("tile", tile)
        for number, item in enumerate(find("")[2:5]):
            top = 74 + 64 * number
            page.create_image(14 - out, top - out, anchor="nw", image=look.keep["tile"])
            page.create_image(26, top + 28, anchor="w", image=look.photo(f"kind {number}", draw.badge(item["kind"], dark)))
            page.create_text(78, top + 8, anchor="nw", text=look.fit(item["text"], 210, 1), font=look.body, fill=colors["ink"])
            page.create_text(78, top + 29, anchor="nw", text=item["note"], font=look.small, fill=colors["muted"])
            page.create_image(320, top + 28, image=look.photo(f"pin {number}", draw.icon("pin", 20, win.rgb(colors["muted"]))))
        for number, at in enumerate((2, 3, 1, 4)):
            quick, out = draw.pane((52, 46), 18, colors["tile"], dark)
            quick.alpha_composite(draw.icon(RAIL[at][0], 22, win.rgb(colors["tint"])), (out + 15, out + 12))
            page.create_image(30 + 83 * number - out, 272 - out, anchor="nw", image=look.photo(f"quick {number}", quick))
            page.create_text(56 + 83 * number, 334, text=RAIL[at][1], font=look.small, fill=colors["ink"])

    def show(self):
        x, y = win.tray_place()
        if self.options.tray == "still":
            picture = win.behind_tray()
            fill = self.look.colors["pane"]
            picture.paste(Image.new("RGB", picture.size, fill[:3]), (0, 0), Image.new("L", picture.size, fill[3]))
            self.page.itemconfigure(self.ground, image=self.look.photo("ground", picture))
        self.window.geometry(f"{win.TRAY[0]}x{win.TRAY[1]}+{x}+{y}")
        self.window.deiconify()
        self.window.lift()
        win.to_front(self.handle)


def main():
    options = win.options()
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
    ctypes.windll.winmm.timeBeginPeriod(1)  # Or Tk's timers come every 15 ms at best.
    root = tk.Tk()
    root.withdraw()
    history, tray = History(root, options), Tray(root, options)
    wanted = []
    for name in ("show", "tray", "hide"):
        win.on_event(name, lambda name=name: wanted.append(name))

    def look_for_events():  # Tk must not be touched from another thread. The app asks its pipe in the same way.
        while wanted:
            name = wanted.pop(0)
            if name == "hide":
                root.withdraw()
                tray.window.withdraw()
            else:
                (history if name == "show" else tray).show()
        root.after(15, look_for_events)
    look_for_events()
    if not options.hidden:
        history.show()
    root.update()
    print(f"drawn {time.time() - STARTED:.3f} s after the first line", flush=True)
    root.mainloop()


if __name__ == "__main__":
    main()
