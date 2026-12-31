"""Check, inside a packaged build, that the window with the code for a phone opens and has everything it needs.

Run with --self-test-link REPORT, like the check of the history (history/self_test.py).
"""
import json
import time

from account import keys
from core.config import Config
from link import crypto
from link.panel import LinkPanel
from link.service import DONE, WAITING, LinkService


def run_self_test(report_path):
    report = {"ok": False}
    try:
        _check(report)
    except Exception as error:
        report["error"] = f"{type(error).__name__}: {error}"
    with open(report_path, "w", encoding="utf-8") as output:
        json.dump(report, output)
    return 0 if report["ok"] else 1


class _Server:
    """Answers like a server where a phone is let in once `state` says so."""

    def __init__(self):
        self.answer = {"state": WAITING}

    def check(self, content):
        pass

    def create(self, verifier, box=None):
        return "A" * 22, 120

    def state(self, link_id):
        return dict(self.answer)


def _within(seconds, condition):
    deadline = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.05)
    return True


def _check(report):
    config = Config(file_name="unused")
    config.data.update(server_url="https://clip.example.com", username="lan", hashed_password=bytes(32))
    server = _Server()
    service = LinkService(config, client=server)
    panel = LinkPanel(service)
    panel.open()
    # The window asks for a code only after it has been built.
    report["code"] = _within(60, lambda: service.snapshot()["phase"] == WAITING)
    time.sleep(1)
    report["window_stays_open"] = panel.is_open
    server.answer = {"state": DONE, "name": "", "kind": "android", "number": "0421"}
    report["done"] = _within(10, lambda: service.snapshot()["phase"] == DONE)
    time.sleep(1)
    report["window_still_open"] = panel.is_open
    # What an account with a key of its own needs besides: the curve, and the list of common passwords.
    public, box = crypto.seal_box_v2(bytes(32), crypto.b64u(crypto._raw_public_key(
        crypto._curve().generate(curve="P-256"))), crypto.box_content_v2({
            "username": "lan", "accountKey": keys.b64u(bytes(32)), "accountKeyId": keys.key_id(bytes(32))}))
    report["own_key"] = len(public) == 87 and bool(box) and keys.refuse_new_password("Matkhau123456") == "common"
    service.stop()
    panel.close()
    report["window_closes"] = not panel.is_open
    report["ok"] = all(report[name] for name in (
        "own_key", "code", "window_stays_open", "done", "window_still_open", "window_closes"))
