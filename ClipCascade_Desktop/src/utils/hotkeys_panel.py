"""The window for the shortcuts, seen from the app. The sign-in window shows the same settings (gui/hotkey_settings.py)."""
from utils.window_process import WindowProcess


def _run_window(connection, options):
    """Entry point of the window process."""
    from gui.hotkeys_window import run
    run(connection, options)


class HotkeysPanel(WindowProcess):
    def __init__(self, hotkeys, target=_run_window):
        super().__init__(target, "ClipCascadeHotkeys")
        self.hotkeys = hotkeys
        self.on_paste_changed = None
        self._closing = False

    @property
    def closing(self):
        return self._closing

    def close(self):
        self._closing = True
        super().close()

    def _window_closed(self):
        self.hotkeys.wait_for_keys(False)  # Also when it died while it waited.

    def answer(self, request):
        """Also used by the sign-in window, which is in the same process."""
        operation, config = request["op"], self.hotkeys.config
        if operation == "hotkeys":
            return {"hotkeys": self.hotkeys.snapshot(), "paste": bool(config.data["paste_on_enter"])}
        if operation == "set":
            return self.hotkeys.set(request["name"], request["text"])
        if operation == "wait_for_keys":
            return self.hotkeys.wait_for_keys(bool(request["waiting"]))
        if operation == "paste":
            saved = config.save_preferences({"paste_on_enter": bool(request["enabled"])})
            if saved and self.on_paste_changed is not None:
                self.on_paste_changed()
            return saved
        raise ValueError("Unknown request")

    _answer = answer
