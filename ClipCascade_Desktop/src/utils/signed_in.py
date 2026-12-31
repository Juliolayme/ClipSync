"""The devices that are signed in to the user's account, and signing single ones out (API.md, "/my-devices").

The window shows them itself instead of opening the web page: a computer's browser is often not signed in,
and somebody who only ever scanned a code has no password at hand.
"""
import time
import webbrowser
from urllib.parse import quote, urlsplit

from core.constants import CSRF_URL, SERVER_MODE_URL
from files.signaling import clean_name
from link.client import NEEDS_UPDATE, SERVER, SIGN_IN, LinkClient, LinkError
from utils.window_process import WindowProcess

DEVICES_URL = "/my-devices"
MAX_SHOWN = 200  # More than anybody has, and as much as the window can take.


def _time(value, ahead):
    """Seconds as this computer counts them, whatever the clock of the server says."""
    return value / 1000 + ahead if type(value) is int and value > 0 else None


class SignedInClient(LinkClient):
    """Asks with the same care as for a code: a short wait, and the session is never taken elsewhere."""

    def devices(self):
        try:
            answer = self._call("GET", DEVICES_URL)
        except LinkError as error:
            if error.reason != SIGN_IN:
                raise
            # An older server shows its sign-in page for an address it does not know.
            self._call("GET", SERVER_MODE_URL)
            raise LinkError(NEEDS_UPDATE) from None
        found = self._object(answer)
        if answer.status_code == 404 or answer.status_code == 200 and found.get("version") != 1:
            raise LinkError(NEEDS_UPDATE)
        now, rows = found.get("now"), found.get("devices")
        if answer.status_code != 200 or type(now) is not int or not isinstance(rows, list):
            self._unexpected(DEVICES_URL, answer.status_code)
        ahead = time.time() - now / 1000
        return [{
            "id": row["id"], "name": clean_name(row["name"]) if isinstance(row.get("name"), str) else "",
            **{field: row[field] if isinstance(row.get(field), str) else "" for field in ("kind", "system")},
            **{field: _time(row.get(field), ahead) for field in ("signedInAt", "lastUsedAt")},
            **{field: row.get(field) is True for field in ("connected", "current", "held")},
        } for row in rows if isinstance(row, dict) and isinstance(row.get("id"), str)]

    def sign_out(self, device_id=None):
        """One device, or all but this one. It is no failure when it was signed out already."""
        token = self._object(self._call("GET", CSRF_URL)).get("token")
        self._csrf = token if isinstance(token, str) else ""
        path = DEVICES_URL if device_id is None else f"{DEVICES_URL}/{quote(device_id, safe='')}"
        answer = self._call("DELETE", path)
        if answer.status_code not in (200, 204) and not (answer.status_code == 404 and device_id is not None):
            self._unexpected(DEVICES_URL, answer.status_code)


def _run_window(connection, options):
    """Entry point of the window process."""
    from gui.signed_in_window import run
    run(connection, options)


class SignedInPanel(WindowProcess):
    def __init__(self, config, client=None, target=_run_window):
        super().__init__(target, "ClipCascadeDevices")
        self._config = config
        self._client = client or SignedInClient(config)
        self._closing = False

    @property
    def closing(self):
        return self._closing

    def _answer(self, request):
        """Can take as long as the server does. The window goes on meanwhile."""
        operation = request["op"]
        try:
            if operation == "sign_out":
                self._client.sign_out(request["id"])
                return {"error": None}
            if operation == "devices":
                devices = self._client.devices()
                return {"error": None, "devices": devices[:MAX_SHOWN], "count": len(devices)}
        except LinkError as error:
            return {"error": error.reason}
        except Exception:
            return {"error": SERVER}
        if operation == "website":
            return self._open_website()
        raise ValueError("Unknown request")

    def _open_website(self):
        # Without a name and password that someone wrote in front of the host.
        parts = urlsplit(self._config.data["server_url"])
        try:
            return bool(webbrowser.open(f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}{parts.path.rstrip('/')}/"))
        except Exception:
            return False

    def close(self):
        self._closing = True
        super().close()
