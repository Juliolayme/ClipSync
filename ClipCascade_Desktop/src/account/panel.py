"""The window that moves the account to a key of its own, seen from the app. The slow part and all requests run here."""
from account.moving import DONE
from utils.window_process import WindowProcess


def _run_window(connection, options):
    """Entry point of the window process."""
    from gui.account_window import run
    run(connection, options)


class AccountPanel(WindowProcess):
    def __init__(self, mover, tell_moved, target=_run_window):
        super().__init__(target, "ClipCascadeAccount")
        self._mover = mover
        self._tell_moved = tell_moved  # For somebody who has closed the window meanwhile.
        self.on_sign_in_again = lambda: None
        self._closing = False

    @property
    def closing(self):
        return self._closing

    def _answer(self, request):
        operation = request["op"]
        if operation == "sign_in":
            return self.on_sign_in_again()
        if operation == "move":
            result = self._mover.move(request["current"], request["new"])
        elif operation == "ask_again":
            result = self._mover.ask_again()
        else:
            raise ValueError("Unknown request")
        if result["state"] == DONE and not self.is_open:
            self._tell_moved()
        return result

    def _window_closed(self):
        self._mover.forget()

    def close(self):
        self._closing = True
        super().close()
