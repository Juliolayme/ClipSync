"""The page over the history window that shows the text on an image, to check and correct before copying it."""
import io
import tkinter as tk
from tkinter import ttk

from PIL import Image

from i18n import t


class ImageTextPage:
    """Part of the history window; uses its theme, pipe and pages."""

    _reading = None  # The number of the request whose answer the open page waits for.

    def _read_image(self, item):
        px = self.theme.px
        body, buttons = self._open_page(t("read_title"))
        page = self.prompt
        picture = tk.Label(body, background=self.theme.surface, borderwidth=0)
        picture.pack(anchor="w", pady=(0, px(12)))
        self.read_state = self._wrapped(body, "TLabel", t("read_working"))
        self.read_state.pack(fill="x")
        close_button = ttk.Button(buttons, text=t("read_stop"), command=self._close_prompt)
        close_button.pack(side="right")
        self._leave_page = self._stop_reading

        def show_picture(data):
            if data and self.prompt is page:
                try:
                    picture.photo = self.theme.photo(Image.open(io.BytesIO(data)))
                    picture.configure(image=picture.photo)
                except (OSError, tk.TclError):
                    pass

        def show(answer):
            if self.prompt is page and self._reading is not None and (answer or {}).get("state") != "reading":
                self._show_reading(item, body, buttons, close_button, answer or {"state": "failed", "text": ""})

        self._request("thumbnail", show_picture, id=item["id"])
        self._show_reading_answer = show
        self._reading = self._request("read", show, id=item["id"])
        self._show_page(close_button)

    def _stop_reading(self):
        if self._reading is not None:
            self._reading = None
            self._request("read_stop")

    def _on_message(self, message):
        if message.get("event") != "read":
            super()._on_message(message)
        elif message["number"] == self._reading:
            self._show_reading_answer(message)

    def _show_reading(self, item, body, buttons, close_button, answer):
        px = self.theme.px
        self._reading = self._leave_page = None
        close_button.configure(text=t("close"))
        text = answer["text"]
        if answer["state"] != "done" or not text:
            self.read_state.configure(text=t(
                {"done": "read_nothing", "slow": "read_slow", "gone": "read_gone"}.get(answer["state"], "read_failed")))
            return
        self.read_state.pack_forget()
        self._wrapped(body, "Muted.TLabel", t("read_check")).pack(side="bottom", fill="x", pady=(px(8), 0))
        frame, self.read_field = self.theme.text_area(body, 6)
        frame.pack(fill="both", expand=True)
        self.read_field.insert("1.0", text)
        self.read_field.edit_reset()
        self._leave_with_tab(self.read_field)

        def copy():
            shown = self.read_field.get("1.0", "end-1c")
            if shown.strip():
                self._close_prompt()
                self._copy_text(shown, item["id"])

        command = "Command" if self.root.tk.call("tk", "windowingsystem") == "aqua" else "Control"
        self.read_field.bind(f"<{command}-Return>", lambda event: copy() or "break")
        copy_button = ttk.Button(buttons, text=t("item_copy"), style="Accent.TButton", command=copy)
        copy_button.pack(side="right", before=close_button)
        close_button.pack_configure(padx=(0, px(8)))
        self._page_action = copy
        copy_button.focus_set()
