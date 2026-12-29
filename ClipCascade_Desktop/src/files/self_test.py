"""Check, inside a packaged build, that the window for sending files opens and what it needs is included.

Run with --self-test-files REPORT, like the check of the history (history/self_test.py).
"""
import json
import threading
import time

from core.config import Config
from files.panel import FilesPanel
from files.service import FileService


def run_self_test(report_path):
    report = {"ok": False}
    try:
        _check(report)
    except Exception as error:
        report["error"] = f"{type(error).__name__}: {error}"
    with open(report_path, "w", encoding="utf-8") as output:
        json.dump(report, output)
    return 0 if report["ok"] else 1


def _check(report):
    import ifaddr

    report["network_adapters"] = len(list(ifaddr.get_adapters())) > 0
    asked = threading.Event()

    class Service(FileService):
        def snapshot(self):
            asked.set()
            return super().snapshot()

    service = Service(Config(file_name="unused"))  # Not started: no server, and no folder is touched.
    panel = FilesPanel(service, open_folder=lambda folder: None)
    panel.open()
    # The window asks only after it has been built.
    report["window"] = asked.wait(60)
    time.sleep(1)
    report["window_stays_open"] = panel.is_open
    panel.close()
    report["window_closes"] = not panel.is_open
    report["ok"] = all(
        report[name] for name in ("network_adapters", "window", "window_stays_open", "window_closes"))
