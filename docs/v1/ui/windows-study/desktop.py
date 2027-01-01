"""A busy desktop to stand behind the windows, so that see-through glass shows something."""
import ctypes
import tkinter as tk

ctypes.windll.shcore.SetProcessDpiAwareness(1)
root = tk.Tk()
width, height = root.winfo_screenwidth(), root.winfo_screenheight()
root.overrideredirect(True)
root.geometry(f"{width}x{height}+0+0")
page = tk.Canvas(root, width=width, height=height, highlightthickness=0)
page.pack()
COLORS = ("#e4572e", "#f3a712", "#2e86ab", "#3bb273", "#7768ae", "#f6f5ae")
for number in range(0, width, 90):
    page.create_rectangle(number, 0, number + 90, height, fill=COLORS[number // 90 % len(COLORS)], width=0)
for line in range(0, height, 46):
    page.create_text(20 + line % 70, line, anchor="nw", text="Nội dung của cửa sổ phía sau " * 9, font=("Segoe UI", 15), fill="#111111")
root.lower()
root.mainloop()
