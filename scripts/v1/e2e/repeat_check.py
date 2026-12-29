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
    time.sleep(3)
    kept = {}
    while time.monotonic() < end:
        for delay in (0, 0.2, 0.4, 0.6, 0.8, 1.0, 1.3, 2.0):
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
    server.add_user("minh", PASSWORD)
    an, binh, stranger = (App(name, "vi", {}, Screen()) for name in ("an", "binh", "stranger"))
    networks = {app: Network(server.port) for app in (an, binh, stranger)}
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
        stranger.start()
        if number == 1:
            sign_in(stranger, PASSWORD, networks[stranger].url, "minh")
        else:
            sign_in(stranger, PASSWORD)  # The app knows the rest.
        stranger.wait_ready()
        for step in range(4):
            if step:
                time.sleep(random.uniform(9.3, 11.7))  # The app asks the server after 10 quiet seconds.
            checks.arrives(an, binh, f"đi {number}.{step}")
        stranger.quit("logout")
        return "four arrived"

    number = 0
    while time.monotonic() < end:
        number += 1
        report.check(f"round {number}", lambda: once(number))
    for app in (an, binh):
        app.kill()
    server.stop()


def pairs():
    """Many devices without a window. They ask the server all the time, and often connect again."""
    import link_phone  # noqa: F401  Puts the smoke test's folder on the path.
    from peer import Peer
    from utils import watched_socket
    watched_socket.CONNECTION_ASK_AFTER_SEC, watched_socket._TICK_SEC = 0.3, 0.02
    server = Server(18300)
    server.start()
    counts, lost, lock = {"sent": 0, "connected again": 0}, [], threading.Lock()

    def pair(number):
        one, two = devices[number]
        turn = 0
        while time.monotonic() < end:
            turn += 1
            again = turn % 10 == 0
            if again:
                if turn % 20:
                    one.client.disconnect()
                else:
                    one.client.ws.sock.sock.close()  # Like a broken network.
                one.connect()
                time.sleep(random.uniform(0.3, 1.2))
            else:
                time.sleep(random.uniform(0.25, 0.4))
            text = f"{number}.{turn}"
            one.send(text)
            arrived = two.wait_for(text, 10)
            with lock:
                counts["sent"] += 1
                counts["connected again"] += again
                if not arrived:
                    plan = one.session_get("/clipbinary/recipients").json()
                    one.send(text + " again")
                    lost.append(f"{text} after connecting again: {again}; {plan}; the next one: {two.wait_for(text + ' again', 5)}")
            two.forget()

    devices = []
    for number in range(12):  # One after the other: signing in is a lot of work for the server.
        server.add_user(f"nguoi{number}", PASSWORD)
        devices.append([Peer(server.url, f"nguoi{number}", PASSWORD) for _ in range(2)])
        for device in devices[-1]:
            device.connect()
    time.sleep(2)
    threads = [threading.Thread(target=pair, args=(number,)) for number in range(len(devices))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    server.stop()
    report.note("pairs", counts)

    def none_lost():
        assert not lost, f"{len(lost)} lost: {lost[:10]}"

    report.check("nothing lost", none_lost)


try:
    pairs() if what == "pairs" else crashes() if what == "crashes" else reconnects()
finally:
    for source in harness.started_here:
        source.kill() if isinstance(source, App) else source.stop()
sys.exit(report.finish())
