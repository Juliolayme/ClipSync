"""Check, inside a packaged build, that the app can ask which version is the newest and that its window opens.

Run with --self-test-updates REPORT, like the check of the history (history/self_test.py).
"""
import json
import time

from core.config import Config
from utils.update_checker import UpdateChecker, fetch
from utils.update_panel import UpdatePanel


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
    try:
        # The real page. Not a condition: this computer can be offline.
        report["real_page"] = f"{len(fetch())} bytes"
    except Exception as error:
        report["real_page"] = type(error).__name__
    checker = UpdateChecker(Config(file_name="unused"), "windows", "3.12.0", lambda: b'{"windows": "99.0.0"}')
    checker.check()
    report["newer"] = checker.offer is not None
    panel = UpdatePanel(checker)
    asked = []
    answer = panel._answer
    panel._answer = lambda request: (asked.append(request["op"]), answer(request))[1]
    panel.open()
    deadline = time.monotonic() + 60
    while not asked and time.monotonic() < deadline:
        time.sleep(0.05)
    report["window_asks"] = asked[:1] == ["state"]
    time.sleep(2)
    report["window_stays_open"] = panel.is_open
    panel.close()
    report["window_closes"] = not panel.is_open
    report["ok"] = all(report[name] for name in ("newer", "window_asks", "window_stays_open", "window_closes"))
