"""Only for finding out: what does the server say to a login that is good while it stops and starts?"""
import collections
import threading
import time

import requests

from harness import Report, Server

report = Report("Asked while it restarts")
server = Server(18400)
stopped = threading.Event()
seen = collections.Counter()
odd = []


def ask(cookies, path, keeps):
    session = requests.Session()
    session.trust_env = False
    while not stopped.is_set():
        try:
            answer = (session if keeps else requests).get(server.url + path, cookies=cookies, timeout=20, allow_redirects=False)
            what = answer.status_code, answer.headers.get("Location", "")
        except requests.RequestException as error:
            what = type(error).__name__, ""
        seen[(path, *what)] += 1
        if what[0] not in (200, "ConnectionError"):
            odd.append((time.strftime("%H:%M:%S"), round(time.time() % 1, 3), path, *what))


def run():
    server.start()
    server.add_user("lan", "Mat-khau-2026")
    cookies = server.web("lan", "Mat-khau-2026").cookies
    threads = [threading.Thread(target=ask, args=(cookies, path, keeps), daemon=True)
               for path in ("/file-sharing", "/server-mode", "/account-protection") for keeps in (True, False)]
    for thread in threads:
        thread.start()
    for _ in range(10):
        time.sleep(1)
        at = time.time()
        server.stop()
        print("stopping", time.strftime("%H:%M:%S", time.gmtime(at)), round(at % 1, 3), "until", round(time.time() - at, 3))
        server.start()
    stopped.set()
    for line in odd[:80]:
        print("odd", *line)
    assert not odd, dict(seen)
    return dict(seen)


try:
    report.check("Asked while it restarts", run)
finally:
    server.stop()
raise SystemExit(report.finish())
