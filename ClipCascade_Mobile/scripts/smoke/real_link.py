"""The desktop app's own code for signing in a phone, on this machine and signed in to the real server."""
import time
from urllib.parse import quote

from peer import Peer  # Puts the desktop app's folder on the path too.

from link import crypto, service


class RealLink:
    def __init__(self, server, username, password):
        self.peer = Peer(server, username, password)
        # `server` is at localhost, so the code names this machine. The emulator knows it by this address.
        service.own_addresses = lambda: ["10.0.2.2"]
        real = crypto.code_text

        def code_text(*parts):
            self.code = real(*parts)
            return self.code

        crypto.code_text = code_text
        self.service = service.LinkService(self.peer.config)

    def reach(self, phase, seconds=30):
        deadline = time.monotonic() + seconds
        while (view := self.service.snapshot())["phase"] != phase:
            if view["phase"] == "failed" or time.monotonic() > deadline:
                raise RuntimeError(f"the computer is not at {phase!r}: {view}")
            time.sleep(0.1)
        return view

    def link(self):
        """What the server's page makes of a new code, see link.js."""
        self.service.start()
        self.reach("waiting")
        address, _, rest = self.code.partition("/link#")
        return f"clipcascade://link?u={quote(address, safe='')}#{rest}"
