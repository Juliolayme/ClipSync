"""Temporary: one check again and again, to find out why it failed once."""
import random
import sys
import threading
import time

import harness
from harness import WINDOWS, App, Network, Report, Server, wait

ACCOUNT, PASSWORD = "lan", "Mat-khau-2026"
report = Report("again and again")
what, seconds = sys.argv[1], float(sys.argv[2])
end = time.monotonic() + seconds


def crashes():
    """Is a sign-in still there when the server is killed soon after it?"""
    server = Server(18300)
    server.start()
    server.add_user(ACCOUNT, PASSWORD)
    kept = {}
    while time.monotonic() < end:
        for delay in (0.1, 0.4, 0.6, 0.8, 1.0, 1.3, 2.0, 3.0):
            web = server.web(ACCOUNT, PASSWORD)
            time.sleep(delay)
            server.process.kill()
            server.process.wait(30)
            server.start()
            answer = web.get(server.url + "/validate-session", timeout=10)
            kept.setdefault(delay, []).append(answer.text == "OK")
    server.stop()
    for delay, found in kept.items():
        report.note(f"killed {delay} s after the sign-in", f"still signed in {sum(found)} of {len(found)} times")


def reconnects():
    import linux_checks as checks
    from screen import Screen, sign_in
    server = Server(18300)
    server.start()
    server.add_user(ACCOUNT, PASSWORD)
    an, binh = App("an", "vi", {}, Screen()), App("binh", "en", {}, Screen())
    networks = {app: Network(server.port) for app in (an, binh)}
    for app in (an, binh):
        app.start()
        sign_in(app, PASSWORD, networks[app].url, ACCOUNT)
        app.wait_ready()

    def once(number):
        network = networks[an]
        network.freeze()
        time.sleep(random.uniform(32, 62))
        network.thaw()
        an.wait_ready(40)
        time.sleep(1)
        checks.arrives(binh, an, f"về {number}")
        for step in range(6):
            time.sleep(random.uniform(0, 4))
            text = f"đi {number}.{step}"
            checks.arrives(an, binh, text)
        return "six arrived"

    number = 0
    while time.monotonic() < end:
        number += 1
        report.check(f"round {number}", lambda: once(number))
    for app in (an, binh):
        app.kill()
    server.stop()


try:
    crashes() if what == "crashes" else reconnects()
finally:
    for source in harness.started_here:
        source.kill() if isinstance(source, App) else source.stop()
sys.exit(report.finish())
