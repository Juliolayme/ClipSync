"""Check, inside a packaged build, that the history window, its encryption and saving a login work.

Run with --self-test-history REPORT. It uses a temporary file and a key of its
own, never the user's history, and writes its result to REPORT because the
Windows build has no console.
"""
import json
import os
import tempfile
import threading
import time

from history.key import SERVICE, open_history
from history.panel import HistoryPanel
from history.service import HistoryService
from utils import secret_storage

_KEY_NAME = "self-test"


class _Config:
    def __init__(self):
        self.data = {"history_enabled": True}

    def save_preferences(self, updates):
        self.data.update(updates)
        return True


def run_self_test(report_path):
    report = {"ok": False}
    try:
        with tempfile.TemporaryDirectory() as folder:
            _check_login(os.path.join(folder, "DATA"), report)
            _check(os.path.join(folder, "history"), report)
    except Exception as error:
        report["error"] = f"{type(error).__name__}: {error}"
    finally:
        try:
            secret_storage.backend().delete_password(SERVICE, _KEY_NAME)
        except Exception:
            pass  # Nothing was saved, or there is no credential store.
    with open(report_path, "w", encoding="utf-8") as output:
        json.dump(report, output)
    return 0 if report["ok"] else 1


def _check_login(path, report):
    """Save a made-up login in the credential store, then in a private file."""
    from core.config import Config

    secret_storage.SERVICE = "ClipCascade self-test"  # Only in this process; never the user's login.
    cookie = {"JSESSIONID": "self-test", "long": "x" * 2000}
    for name, use_keyring in (("login_in_store", True), ("login_in_file", False)):
        config = Config(file_name=path)
        config.load()
        config.data.update(cookie=cookie, use_keyring=use_keyring)
        saved = config.save(commit_storage=True)
        again = Config(file_name=path)
        report[name] = saved and again.load() and again.data["cookie"] == cookie
        with open(path, encoding="utf-8") as source:
            report[name] = report[name] and ("JSESSIONID" in source.read()) != use_keyring


def _check(path, report):
    asked = threading.Event()

    class Service(HistoryService):
        def list(self, query=""):
            items = super().list(query)
            asked.set()
            return items

    service = Service(_Config(), path, open_store=lambda file: open_history(file, key_name=_KEY_NAME))
    service.start()
    service.record("text", "ClipCascade self-test text")
    service.flush()
    report["persistent"] = service.persistent
    with open(path, "rb") as saved:
        report["encrypted"] = b"self-test text" not in saved.read()

    panel = HistoryPanel(service, copy=lambda kind, content: None)
    started = time.monotonic()
    panel.open()
    # The window asks for its list only after it has been built.
    report["window"] = asked.wait(60)
    report["window_seconds"] = round(time.monotonic() - started, 2)
    time.sleep(1)
    report["window_stays_open"] = panel.is_open
    panel.close()
    report["window_closes"] = not panel.is_open
    service.close()
    report["ok"] = all(report[name] for name in (
        "login_in_store", "login_in_file", "persistent", "encrypted", "window", "window_stays_open", "window_closes"))
