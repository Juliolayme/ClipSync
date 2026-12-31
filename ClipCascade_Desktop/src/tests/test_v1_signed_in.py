"""The devices that are signed in: asking for them, signing one out, and being the one that is signed out."""
import http.server
import json
import os
import threading
import time
import unittest
from unittest import mock

import v1_support

v1_support.ensure_crypto()

import i18n  # noqa: E402
from files import service, signaling  # noqa: E402
from link.client import LinkError  # noqa: E402
from test_v1_files import MIB, FilesCase, wait  # noqa: E402
from utils import signed_in  # noqa: E402
from utils.signed_in import SignedInClient, SignedInPanel  # noqa: E402
from v1_support import MemoryConfig  # noqa: E402

NOW = 1_767_000_000_000
OWN = {"id": "own", "name": "Máy bàn", "kind": "windows", "system": "", "signedInAt": NOW - 5000, "lastUsedAt": NOW,
       "connected": True, "current": True}
PHONE = {"id": "ph_1-x", "name": "RMX3301\u202e", "kind": "android", "system": "", "signedInAt": NOW - 9000,
         "lastUsedAt": NOW - 4000, "connected": False, "current": False}


class FakeServer:
    """GET and DELETE /my-devices, with what a real server does around them."""

    def __init__(self):
        self.devices, self.old, self.signed_in, self.broken = [OWN, PHONE], False, True, None
        self.requests = []
        fake = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _serve(self):
                fake.requests.append((self.command, self.path, self.headers.get("X-CSRF-TOKEN")))
                status, body, headers = fake.answer(self.command, self.path, self.headers)
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                raw = b"" if body is None else json.dumps(body).encode()
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            do_GET = do_DELETE = _serve

            def log_message(self, *args):
                pass

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, args=(0.05,), daemon=True).start()

    def stop(self):
        self._server.shutdown()
        self._server.server_close()

    def answer(self, method, path, headers):
        to_login = 302, None, {"Location": f"{self.url}/login"}
        if not self.signed_in or "JSESSIONID=good;" not in headers.get("Cookie", ""):
            return to_login if method == "GET" else (403, None, {})
        if path == "/csrf-token":
            return 200, {"token": "csrf-1"}, {}
        if path == "/server-mode":
            return 200, {"mode": "P2S"}, {}
        if self.old:
            return to_login if self.old == "login" else (404, None, {})
        if self.broken:
            return self.broken, None, {}
        if method == "GET":
            return 200, {"version": 1, "now": NOW, "devices": self.devices}, {}
        if headers.get("X-CSRF-TOKEN") != "csrf-1":
            return 403, None, {}
        gone = path.rpartition("/")[2]
        if path != "/my-devices" and gone not in [device["id"] for device in self.devices]:
            return 404, None, {}
        self.devices = [device for device in self.devices
                        if device["current"] or path != "/my-devices" and device["id"] != gone]
        return 204, None, {}


class TestAsking(unittest.TestCase):
    def setUp(self):
        self.server = FakeServer()
        self.addCleanup(self.server.stop)
        self.config = MemoryConfig(server_url=self.server.url + "/", cookie={"JSESSIONID": "good"})
        self.panel = SignedInPanel(self.config)

    def ask(self, operation, **values):
        return self.panel._answer({"op": operation, **values})

    def test_the_list(self):
        with mock.patch.object(signed_in.time, "time", return_value=NOW / 1000 + 100):
            answer = self.ask("devices")
        self.assertEqual((answer["error"], answer["count"]), (None, 2))
        own, phone = answer["devices"]
        self.assertEqual((own["name"], own["current"], own["connected"]), ("Máy bàn", True, True))
        self.assertEqual(phone["name"], "RMX3301", "without what turns the text around")
        self.assertEqual((phone["signedInAt"], phone["lastUsedAt"]), (NOW / 1000 + 91, NOW / 1000 + 96),
                         "in the time of this computer")

    def test_odd_answers(self):
        self.server.devices = [{"id": 5}, {"id": "a"}, "x", {"id": "b", "name": 7, "kind": None, "lastUsedAt": "soon",
                                                             "connected": "yes"}]
        self.assertEqual(self.ask("devices")["devices"], [
            {"id": key, "name": "", "kind": "", "system": "", "signedInAt": None, "lastUsedAt": None,
             "connected": False, "current": False, "held": False} for key in "ab"])
        self.server.devices = "none"
        self.assertEqual(self.ask("devices"), {"error": "server"})

    def test_signing_one_out(self):
        self.assertEqual(self.ask("sign_out", id="ph_1-x"), {"error": None})
        self.assertEqual(self.server.requests[-1], ("DELETE", "/my-devices/ph_1-x", "csrf-1"))
        self.assertEqual([device["id"] for device in self.ask("devices")["devices"]], ["own"])
        self.assertEqual(self.ask("sign_out", id="ph_1-x"), {"error": None}, "it is signed out, whoever did it")
        self.assertEqual(self.ask("sign_out", id="../logout-session"), {"error": None})
        self.assertEqual(self.server.requests[-1][1], "/my-devices/..%2Flogout-session")

    def test_all_others(self):
        self.assertEqual(self.ask("sign_out", id=None), {"error": None})
        self.assertEqual(self.server.requests[-1][:2], ("DELETE", "/my-devices"))
        self.assertEqual(len(self.server.devices), 1)

    def test_what_can_go_wrong(self):
        for change, reason in ({"old": "missing"}, "needs_update"), ({"old": "login"}, "needs_update"), \
                ({"signed_in": False}, "sign_in"), ({"broken": 500}, "server"), ({"broken": 503}, "connection"):
            with self.subTest(change), mock.patch.multiple(self.server, **change):
                self.assertEqual(self.ask("devices"), {"error": reason})
        for change, reason in ({"signed_in": False}, "sign_in"), ({"broken": 500}, "server"):
            with self.subTest(change), mock.patch.multiple(self.server, **change):
                self.assertEqual(self.ask("sign_out", id="ph_1-x"), {"error": reason})
        self.config.data["server_url"] = "http://127.0.0.1:9"
        self.assertEqual(self.ask("devices"), {"error": "connection"})
        with self.assertRaises(LinkError):
            SignedInClient(self.config).devices()

    def test_the_web_page_opens_without_a_password_in_its_address(self):
        self.config.data["server_url"] = "https://lan:secret@clip.example/app/"
        with mock.patch.object(signed_in.webbrowser, "open", return_value=True) as browser:
            self.assertTrue(self.ask("website"))
        browser.assert_called_once_with("https://clip.example/app/")
        with mock.patch.object(signed_in.webbrowser, "open", side_effect=OSError):
            self.assertFalse(self.ask("website"))


class TestBeingSignedOut(FilesCase):
    """A file is on its way when somebody signs one of the two devices out."""

    def pair(self):
        devices = []
        for name, cookie in (("Máy một", "lan.one"), ("Máy hai", "lan.two")):
            with mock.patch.object(service.FileService, "start"):
                device = self.device(name)
            device.config.data["cookie"] = {"JSESSIONID": cookie}
            device.start()
            devices.append(device)
        one, two = devices
        wait(lambda: one.signals.devices and two.signals.devices, "finding each other")
        return one, two

    def begin(self, one, two):
        self.slow_disk()
        self.send(one, two, self.write("a.bin", bytes(64 * MIB)))
        wait(lambda: self.last(two)["done"], "the first data")

    def test_both_stop_at_once_and_nobody_waits(self):
        for way in ("tcp", "relay"):
            with self.subTest(way):
                if way == "relay":
                    self.only_relay()
                self.server.signed_out.clear()
                one, two = self.pair()
                self.begin(one, two)
                began = time.monotonic()
                self.server.sign_out("lan.two")
                wait(lambda: self.last(one)["reason"] and self.last(two)["reason"], "both ends", 5)
                self.assertLess(time.monotonic() - began, 5)
                self.assertEqual((self.last(one)["reason"], self.last(two)["reason"]), ("signed_out_there", "signed_out"))
                wait(lambda: not os.listdir(two.test_folder), "removing what was half there")
                self.assertEqual(two.signals.state, signaling.SIGN_IN)
                self.assertEqual(one.signals.state, signaling.READY)
                one.stop()
                two.stop()

    def test_with_an_older_server_the_signed_out_one_still_stops(self):
        self.server.knows_signing_out = False
        one, two = self.pair()
        self.begin(one, two)
        self.server.sign_out("lan.one")
        wait(lambda: self.last(one)["reason"] == "signed_out", "the end", 5)

    def test_what_is_waiting_for_that_device_ends_too_and_the_rest_goes_on(self):
        one, two = self.pair()
        with mock.patch.object(service.FileService, "start"):
            three = self.device("Máy ba")
        three.config.data["cookie"] = {"JSESSIONID": "lan.three"}
        three.start()
        wait(lambda: len(one.signals.devices) == 2, "the third")
        self.begin(one, two)
        self.send(one, two, self.write("b.bin", b"b"))
        self.send(one, three, self.write("c.bin", b"c"))
        self.server.sign_out("lan.two")
        wait(lambda: self.last(one)["reason"], "the file for another device")
        self.assertEqual(self.files(three), {"c.bin": b"c"})
        self.assertEqual([found["reason"] for found in one.snapshot()["transfers"]],
                         ["done", "signed_out_there", "signed_out_there"])


class TestWords(unittest.TestCase):
    def test_each_end_has_its_sentence(self):
        for language in i18n.LANGUAGES:
            for reason in ("signed_out", "signed_out_there"):
                self.assertIn(f"files_end.{reason}", i18n.STRINGS[language])
            for reason in ("connection", "server", "needs_update", "sign_in"):
                self.assertIn(f"devices_error.{reason}", i18n.STRINGS[language])


if __name__ == "__main__":
    unittest.main()
