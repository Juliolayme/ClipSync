"""Direct mode with the real WebRTC packages, exactly as a fresh installation gets them."""
import asyncio
import json
import time
import unittest

import v1_support

v1_support.ensure_crypto()

try:
    import aiortc  # noqa: F401
    import pystray  # noqa: F401
    import xxhash  # noqa: F401
except Exception as error:  # Also a missing display.
    if v1_support.REAL_DEPS:
        raise
    raise unittest.SkipTest(f"needs the app's packages: {error}")

from core.config import Config  # noqa: E402
from p2p.p2p_manager import P2PManager  # noqa: E402


class TestDirectMode(unittest.TestCase):
    def test_two_computers_connect_without_a_stun_server(self):
        """An empty address, which the web page accepts too, means the local network only."""
        managers = {}

        def pass_on(message):
            target = managers[message["toPeerId"]]
            target.schedule_task(target._on_ws_message_async(json.dumps(message)))

        for name in ("a", "b"):
            manager = managers[name] = P2PManager(Config(file_name="unused"))
            self.addCleanup(manager.shutdown)
            manager.config.data["stun_url"] = ""
            manager.my_peer_id, manager.is_connected, manager.is_login_phase = name, True, False
            manager.ws_send = pass_on
        for name in ("b", "a"):
            managers[name].schedule_task(managers[name]._handle_peer_list(["a", "b"])).result(20)

        def linked():
            for manager in managers.values():
                manager._sync_live_connections_count()
            return all(manager.live_connections == 1 for manager in managers.values())

        deadline = time.monotonic() + 15
        while not linked() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(linked(), "the two never got a direct connection")

        # Signed out from elsewhere, one of them ends it, also when the other one has not heard of it.
        managers["a"].leave_peers()
        deadline = time.monotonic() + 15
        while managers["a"].data_channels and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual((managers["a"].data_channels, managers["a"].live_connections), ({}, 0))

        async def close(manager):
            manager.is_login_phase = True
            await asyncio.wait_for(manager._cleanup_peer_connections(), 10)

        for manager in managers.values():
            manager.schedule_task(close(manager)).result(20)


if __name__ == "__main__":
    unittest.main()
