"""Shared colours, fonts and ttk styles (docs/v1/DESIGN.md), light and dark.

Rounded shapes are drawn with Pillow and stretched by ttk, because Tk itself
cannot draw smooth corners. This module must not import the rest of the app:
the history window runs in a process of its own and has to open quickly.
"""
import base64
import io
import logging
import subprocess
import sys
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

from PIL import Image, ImageDraw

LIGHT = {
    "bg": "#f4f6f9", "surface": "#ffffff", "inset": "#f7f9fc", "hover": "#edf2f8",
    "text": "#263244", "muted": "#5b6a7f", "border": "#dce3ed", "accent": "#2866c4",
    "link": "#2563b8", "ok": "#1a7f4b", "warn": "#9a5b00", "danger": "#b42318",
}
DARK = {
    "bg": "#11151c", "surface": "#1a202a", "inset": "#151b24", "hover": "#242e3c",
    "text": "#e2e8f2", "muted": "#9caac0", "border": "#303c4e", "accent": "#3472d0",
    "link": "#91baff", "ok": "#4cc38a", "warn": "#f0b429", "danger": "#ff8a80",
}
ON_ACCENT = "#ffffff"
RADIUS = 10
_OVERSAMPLE = 4


def enable_dpi_awareness():
    """Ask Windows for real pixels, or it stretches the window and blurs the text."""
    if sys.platform != "win32":
        return
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # PROCESS_SYSTEM_DPI_AWARE
    except (AttributeError, OSError):
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            pass


def system_is_dark():
    try:
        if sys.platform == "win32":
            import winreg
            path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
                return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
        if sys.platform == "darwin":
            # The value exists only while the dark appearance is on.
            result = subprocess.run(
                ["defaults", "read", "-g", "AppleInterfaceStyle"],
                capture_output=True, text=True, timeout=2,
            )
            return result.stdout.strip().lower() == "dark"
    except (OSError, subprocess.SubprocessError):
        pass
    return False


def mix(color, other, share):
    """Blend `share` of the second colour into the first."""
    pairs = zip(bytes.fromhex(color[1:]), bytes.fromhex(other[1:]))
    return "#" + "".join(f"{round(a + (b - a) * share):02x}" for a, b in pairs)


class Theme:
    """Colours, fonts and ttk styles for one Tk interpreter."""

    def __init__(self, root, dark):
        self.root = root
        self.dark = dark
        self.colors = DARK if dark else LIGHT
        self.scale = 1.0 if sys.platform == "darwin" else max(1.0, root.winfo_fpixels("1i") / 96)
        family = tkfont.nametofont("TkDefaultFont", root=root).actual("family")

        def font(size, weight="normal"):
            # A negative size is in pixels, so text grows exactly like the layout.
            return tkfont.Font(root=root, family=family, size=-self.px(size), weight=weight)

        self.body, self.small = font(14), font(12)
        self.bold, self.title, self.small_bold = font(14, "bold"), font(20, "bold"), font(12, "bold")
        self._images = []  # Tk drops an image once Python forgets it.
        self._create_styles()

    @classmethod
    def current(cls, root, dark=None):
        """The theme for the present OS setting. All windows of a process share it."""
        dark = system_is_dark() if dark is None else dark
        themes = root.__dict__.setdefault("_clipcascade_themes", {})
        if dark not in themes:
            themes[dark] = cls(root, dark)
        ttk.Style(root).theme_use(themes[dark]._name)
        themes[dark]._set_list_colors()
        return themes[dark]

    def __getattr__(self, name):
        try:
            return self.__dict__["colors"][name]
        except KeyError:
            raise AttributeError(name) from None

    def px(self, value):
        return round(value * self.scale)

    def photo(self, picture):
        """A Tk image from a Pillow picture, without needing Pillow's own Tk extension.

        The caller keeps it alive.
        """
        with io.BytesIO() as output:
            picture.save(output, format="PNG", compress_level=1)
            return tk.PhotoImage(master=self.root, data=base64.b64encode(output.getvalue()))

    def _keep(self, picture):
        photo = self.photo(picture)
        self._images.append(photo)
        return photo

    @staticmethod
    def _draw(width, height, paint):
        """Draw at a larger size and shrink, which smooths the edges. `paint` gets its scale."""
        size = (width * _OVERSAMPLE, height * _OVERSAMPLE)
        picture = Image.new("RGBA", size, (0, 0, 0, 0))
        paint(ImageDraw.Draw(picture), _OVERSAMPLE)
        return picture.resize((width, height), Image.LANCZOS)

    def _spread(self, picture):
        """Widen the middle of a rounded shape to about the size it is shown at.

        ttk fills a widget by repeating the middle of the image. Repeating a
        few pixels thousands of times makes each redraw take so long that
        typing stalls, on Windows most of all.
        """
        edge, side = picture.width // 2, picture.width
        width, height = side + self.px(420), side + self.px(40)
        result = Image.new("RGBA", (width, height))
        for x, source_x, across in ((0, 0, edge), (edge, edge, width - 2 * edge), (width - edge, side - edge, edge)):
            for y, source_y, down in ((0, 0, edge), (edge, edge, height - 2 * edge), (height - edge, side - edge, edge)):
                part = picture.crop((
                    source_x, source_y,
                    source_x + (edge if across == edge else 1), source_y + (edge if down == edge else 1)))
                result.paste(part.resize((across, down), Image.NEAREST), (x, y))
        return result

    def _rounded(self, fill, outline=None, line=1):
        side = 2 * self.px(RADIUS) + 3
        outline = outline or fill
        line = self.px(line)

        def paint(canvas, zoom):
            radius = self.px(RADIUS) * zoom
            edge = side * zoom - 1
            canvas.rounded_rectangle((0, 0, edge, edge), radius, fill=outline)
            if outline != fill:
                inner = line * zoom
                canvas.rounded_rectangle(
                    (inner, inner, edge - inner, edge - inner), radius - inner, fill=fill)
        return self._keep(self._spread(self._draw(side, side, paint)))

    def _checkbox(self, checked, outline, disabled=False):
        side = self.px(18)
        background = mix(self.accent, self.surface, 0.5) if disabled else self.accent

        def paint(canvas, zoom):
            edge, line = side * zoom - 1, self.px(1.5) * zoom
            radius = self.px(5) * zoom
            canvas.rounded_rectangle((0, 0, edge, edge), radius, fill=outline)
            canvas.rounded_rectangle(
                (line, line, edge - line, edge - line), radius - line,
                fill=background if checked else self.inset)
            if checked:
                points = [(edge * x, edge * y) for x, y in ((0.25, 0.52), (0.43, 0.70), (0.76, 0.32))]
                canvas.line(points, fill=ON_ACCENT, width=self.px(2) * zoom, joint="curve")
        return self._keep(self._draw(side, side, paint))

    def _radio(self, chosen, outline):
        side = self.px(18)

        def paint(canvas, zoom):
            edge, line = side * zoom - 1, self.px(1.5) * zoom
            canvas.ellipse((0, 0, edge, edge), fill=outline)
            canvas.ellipse((line, line, edge - line, edge - line), fill=self.accent if chosen else self.inset)
            if chosen:
                inner = edge * 0.32
                canvas.ellipse((inner, inner, edge - inner, edge - inner), fill=ON_ACCENT)
        return self._keep(self._draw(side, side, paint))

    def _create_styles(self):
        self._name = "clipcascade-dark" if self.dark else "clipcascade-light"
        style = self.style = ttk.Style(self.root)
        style.theme_create(self._name, parent="clam")
        style.theme_use(self._name)
        px, border = self.px, self.px(RADIUS) + 1
        # The images are larger than most widgets, so say how small they may get.
        shape = {"border": border, "padding": 0, "sticky": "nsew", "width": 2 * border, "height": 2 * border}

        style.configure(
            ".", background=self.surface, foreground=self.text, font=self.body,
            bordercolor=self.border, focuscolor=self.accent, borderwidth=0,
            selectbackground=self.accent, selectforeground=ON_ACCENT, insertcolor=self.text,
        )
        style.map(".", foreground=[("disabled", self.muted)])
        style.configure("TLabel", padding=0)
        for name, options in {
            "Muted": {"foreground": self.muted, "font": self.small},
            "Small": {"font": self.small},
            "Title": {"font": self.title},
            "Heading": {"font": self.bold},
            "Error": {"foreground": self.danger, "font": self.small},
        }.items():
            style.configure(f"{name}.TLabel", **options)

        hover = mix(self.accent, self.text if self.dark else "#000000", 0.12)
        buttons = {
            "TButton": (self.inset, self.hover, self.border, self.text),
            "Accent.TButton": (self.accent, hover, None, ON_ACCENT),
            "Danger.TButton": (self.danger, mix(self.danger, "#000000", 0.12), None,
                               self.colors["bg"] if self.dark else ON_ACCENT),
        }
        focus_ring = mix(self.accent, self.text, 0.45)
        for name, (fill, active, outline, foreground) in buttons.items():
            element = f"{name}.shape"
            faded = mix(fill, self.surface, 0.5)
            style.element_create(
                element, "image", self._rounded(fill, outline),
                ("disabled", self._rounded(faded, outline and mix(outline, self.surface, 0.5))),
                ("pressed", self._rounded(active, outline)),
                ("focus", self._rounded(fill, focus_ring, line=2)),
                ("active", self._rounded(active, outline)),
                **shape,
            )
            style.layout(name, [(element, {"sticky": "nsew", "children": [
                ("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]}),
            ]})])
            style.configure(name, foreground=foreground, padding=(px(16), px(9)), anchor="center",
                            font=self.bold if name != "TButton" else self.body)
            style.map(name, foreground=[("disabled", mix(foreground, fill, 0.4))])
        style.configure("Small.TButton", padding=(px(10), px(6)), font=self.small)

        # A quiet text button, for links and actions inside a row.
        for name, foreground, background in (
            ("SmallLink.TButton", self.link, self.surface),
            ("DangerLink.TButton", self.danger, self.surface),
            ("FieldLink.TButton", self.link, self.inset),
        ):
            style.layout(name, [("Button.border", {"sticky": "nsew", "children": [
                ("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]}),
            ]})])
            style.configure(name, foreground=foreground, background=background, font=self.small,
                            padding=(px(6), px(4)), borderwidth=0, relief="flat", bordercolor=background,
                            lightcolor=background, darkcolor=background, anchor="center")
            style.map(name, foreground=[("disabled", self.muted)], **{
                option: [("disabled", background), ("active", self.hover), ("focus", self.hover)]
                for option in ("background", "bordercolor", "lightcolor", "darkcolor")
            })

        # The parts of a window, side by side at its top. The chosen one is bold; a line below it is drawn there.
        style.layout("Tab.TButton", style.layout("SmallLink.TButton"))
        style.configure("Tab.TButton", foreground=self.muted, background=self.surface, font=self.body,
                        padding=(px(8), px(6)), borderwidth=0, relief="flat", anchor="center",
                        **dict.fromkeys(("bordercolor", "lightcolor", "darkcolor"), self.surface))
        style.map("Tab.TButton", foreground=[("selected", self.text)], font=[("selected", self.bold)], **{
            option: [("active", self.hover), ("focus", self.hover)]
            for option in ("background", "bordercolor", "lightcolor", "darkcolor")
        })

        # One of a few side by side. The chosen one is bold and filled.
        style.layout("Filter.TButton", style.layout("SmallLink.TButton"))
        style.configure("Filter.TButton", foreground=self.muted, background=self.surface, font=self.small,
                        padding=(0, 0), borderwidth=0, relief="flat", anchor="center",
                        **dict.fromkeys(("bordercolor", "lightcolor", "darkcolor"), self.surface))
        chosen = mix(self.surface, self.accent, 0.16)
        style.map("Filter.TButton", foreground=[("selected", self.text)], font=[("selected", self.small_bold)], **{
            option: [("focus", mix(self.surface, self.accent, 0.35)), ("selected", chosen), ("active", self.hover)]
            for option in ("background", "bordercolor", "lightcolor", "darkcolor")
        })

        style.element_create(
            "Round.field", "image", self._rounded(self.inset, self.border),
            ("disabled", self._rounded(self.surface, self.border)),
            ("invalid", self._rounded(self.inset, self.danger, line=2)),
            ("focus", self._rounded(self.inset, self.accent, line=2)),
            **shape,
        )
        style.layout("TEntry", [("Round.field", {"sticky": "nsew", "children": [
            ("Entry.padding", {"sticky": "nsew", "children": [("Entry.textarea", {"sticky": "nsew"})]}),
        ]})])
        style.configure("TEntry", padding=(px(12), px(9)), foreground=self.text)
        style.layout("TCombobox", [("Round.field", {"sticky": "nsew", "children": [
            # Inside the padding, or the arrow covers the right border.
            ("Combobox.padding", {"sticky": "nsew", "children": [
                ("Combobox.downarrow", {"side": "right", "sticky": ""}),
                ("Combobox.textarea", {"sticky": "nsew"}),
            ]}),
        ]})])
        style.configure("TCombobox", padding=(px(12), px(9), px(8), px(9)), arrowsize=px(14), arrowcolor=self.muted,
                        background=self.inset, bordercolor=self.inset, lightcolor=self.inset,
                        darkcolor=self.inset, relief="flat")
        # A chosen value is not a text selection; keep it in the normal colours.
        style.map("TCombobox", selectbackground=[("readonly", self.inset)],
                  selectforeground=[("readonly", self.text)], background=[("active", self.inset)],
                  foreground=[("disabled", self.muted)])

        style.element_create(
            "Tick.indicator", "image", self._checkbox(False, self.muted),
            ("disabled", "selected", self._checkbox(True, mix(self.accent, self.surface, 0.5), disabled=True)),
            ("disabled", self._checkbox(False, self.border)),
            ("focus", "selected", self._checkbox(True, focus_ring)),
            ("focus", self._checkbox(False, self.accent)),
            ("selected", self._checkbox(True, self.accent)),
            sticky="w", width=px(28), padding=0,
        )
        style.layout("TCheckbutton", [("Checkbutton.padding", {"sticky": "nsew", "children": [
            ("Tick.indicator", {"side": "left", "sticky": ""}),
            ("Checkbutton.label", {"side": "left", "sticky": "nsew"}),
        ]})])
        style.configure("TCheckbutton", padding=(0, px(4)), background=self.surface)
        style.configure("Setting.TCheckbutton", wraplength=px(330), justify="left")

        style.element_create(
            "Dot.indicator", "image", self._radio(False, self.muted),
            ("focus", "selected", self._radio(True, focus_ring)),
            ("focus", self._radio(False, self.accent)),
            ("selected", self._radio(True, self.accent)),
            sticky="w", width=px(28), padding=0,
        )
        style.layout("TRadiobutton", [("Radiobutton.padding", {"sticky": "nsew", "children": [
            ("Dot.indicator", {"side": "left", "sticky": ""}),
            ("Radiobutton.label", {"side": "left", "sticky": "nsew"}),
        ]})])
        style.configure("TRadiobutton", padding=(0, px(6)), background=self.surface)

        style.layout("Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
            ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nsew"}),
        ]})])
        thumb = mix(self.border, self.muted, 0.35)
        style.configure("Vertical.TScrollbar", troughcolor=self.surface, background=thumb,
                        bordercolor=self.surface, lightcolor=thumb, darkcolor=thumb,
                        arrowsize=px(10), gripcount=0, relief="flat")
        style.map("Vertical.TScrollbar", background=[("disabled", self.surface), ("active", self.muted)],
                  lightcolor=[("disabled", self.surface), ("active", self.muted)],
                  darkcolor=[("disabled", self.surface), ("active", self.muted)])

    def _set_list_colors(self):
        # The drop-down part of a combobox is a classic Tk list.
        for option, value in (
            ("background", self.inset), ("foreground", self.text), ("font", self.body),
            ("selectBackground", self.accent), ("selectForeground", ON_ACCENT),
        ):
            self.root.option_add(f"*TCombobox*Listbox.{option}", value)

    def menu(self, parent):
        """A pop-up menu in the colours of the app."""
        return tk.Menu(
            parent, tearoff=False, font=self.body, background=self.surface, foreground=self.text,
            activebackground=self.hover, activeforeground=self.text, disabledforeground=self.muted,
            selectcolor=self.accent, borderwidth=1, activeborderwidth=self.px(3), relief="solid")

    def text_area(self, parent, height, **options):
        """A field of several lines with the look of an entry. Returns the frame to place and the field."""
        frame = tk.Frame(parent, background=self.border)
        inside = tk.Frame(frame, background=self.inset)
        inside.pack(fill="both", expand=True, padx=1, pady=1)
        text = tk.Text(
            inside, height=height, width=10, wrap="word", undo=True, font=self.body, background=self.inset,
            foreground=self.text, insertbackground=self.text, selectbackground=self.accent,
            selectforeground=ON_ACCENT, borderwidth=0, highlightthickness=0,
            padx=self.px(12), pady=self.px(9), **options)
        bar = ttk.Scrollbar(inside, orient="vertical", command=text.yview, takefocus=False)

        def scrolled(first, last):
            bar.set(first, last)
            if float(first) <= 0 and float(last) >= 1:
                bar.pack_forget()
            elif not bar.winfo_manager():
                bar.pack(side="right", fill="y", before=text)

        text.configure(yscrollcommand=scrolled)
        text.pack(side="left", fill="both", expand=True)
        text.bind("<FocusIn>", lambda event: frame.configure(background=self.accent), add="+")
        text.bind("<FocusOut>", lambda event: frame.configure(background=self.border), add="+")
        return frame, text

    def apply(self, window):
        """Colour a window, including its title bar on Windows."""
        window.configure(background=self.surface)
        if sys.platform != "win32":
            return
        try:
            import ctypes
            window.update_idletasks()
            handle = ctypes.windll.user32.GetParent(window.winfo_id())
            value = ctypes.c_int(int(self.dark))
            # DWMWA_USE_IMMERSIVE_DARK_MODE; older Windows versions ignore it.
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(handle), 20, ctypes.byref(value), ctypes.sizeof(value))
        except (AttributeError, OSError) as error:
            logging.debug("Could not colour the title bar: %s", error)


class Tooltip:
    """A short explanation shown while the pointer rests on a widget."""

    DELAY_MS = 700

    def __init__(self, theme, widgets, text):
        self.theme = theme
        self.text = text
        self.window = None
        self._pending = None
        for widget in widgets:
            widget.bind("<Enter>", lambda event, target=widget: self._schedule(target), add="+")
            for sequence in ("<Leave>", "<ButtonPress>", "<Destroy>"):
                widget.bind(sequence, self._hide, add="+")
            if not isinstance(widget, ttk.Label):
                # Tk makes anything with a key binding a stop for the Tab key.
                widget.bind("<Key>", self._hide, add="+")

    def _schedule(self, widget):
        self._cancel()
        self._pending = (widget, widget.after(self.DELAY_MS, lambda: self._show(widget)))

    def _cancel(self):
        if self._pending is not None:
            widget, callback = self._pending
            self._pending = None
            try:
                widget.after_cancel(callback)
            except tk.TclError:
                pass

    def _show(self, widget):
        self._pending = None
        if self.window is not None or not self.text.strip() or not widget.winfo_exists():
            return
        theme, px = self.theme, self.theme.px
        self.window = window = tk.Toplevel(widget, background=theme.border)
        window.wm_overrideredirect(True)
        tk.Label(
            window, text=self.text, justify="left", background=theme.surface, foreground=theme.text,
            font=theme.small, wraplength=px(320), padx=px(12), pady=px(10),
        ).pack(padx=1, pady=1)
        window.update_idletasks()
        # Long help must stay visible near the bottom and right edges.
        x = min(widget.winfo_rootx() + px(16), window.winfo_screenwidth() - window.winfo_reqwidth())
        y = min(widget.winfo_rooty() + widget.winfo_height() + px(6),
                window.winfo_screenheight() - window.winfo_reqheight())
        window.wm_geometry(f"+{max(0, x)}+{max(0, y)}")

    def _hide(self, _event=None):
        self._cancel()
        if self.window is not None:
            window, self.window = self.window, None
            window.destroy()
