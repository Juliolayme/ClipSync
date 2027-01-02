"""The phone's own code for sending files against the desktop app's, through the real server.

The two were written by different people from docs/v1/NEXT3.md. This runs everything of the phone's side
that needs no Android (phone/Phone.kt) and breaks the lines at many more places than there is time for with
an emulator. The whole app is on the other side in the part "computer" of ClipCascade_Mobile/scripts/smoke/walk.py.

Give a number to repeat the random part with it: phone_check.py 1767083025
"""
import random
import shutil
import sys
import time

from file_steps import MIB, empty, files, find, names, random_file, saved, source, tree, vietnamese_folder
from harness import Device, Network, Report, Server, Wire, print_logs, wait
from phone_program import NAME as PHONE, Phone
import stand_in

ACCOUNT, PASSWORD, PC = "lan", "Mat-khau-2026", "Máy tính"
SEED = int(sys.argv[1]) if len(sys.argv) > 1 else int(time.time())

report = Report("The phone's code and the desktop's")
server = Server(18300, JAVA_TOOL_OPTIONS="-Xmx256m", CC_FILE_RELAY_DAILY_MiB="-1")
networks = {PC: Network(server.port), PHONE: Network(server.port)}
wire = Wire()
pc = Device("phone-check-pc", networks[PC].url, ACCOUNT, PASSWORD, PC, clipboard=False)
phone, addresses = None, []


def start():
    global phone, addresses
    server.start()
    server.add_user(ACCOUNT, PASSWORD)
    pc.start()
    addresses = files(pc, "direct", enabled=True)
    assert addresses, "this machine has no private address, so nothing can go directly"
    phone = Phone(networks[PHONE].url, ACCOUNT, PASSWORD, addresses)
    files(pc, "wire", port=wire.port)
    see_each_other()


def see_each_other():
    wait(lambda: PHONE in names(pc) and any(device["name"] == PC for device in phone.ask("state")["devices"]),
         "both to see each other", 60, 0.05)


def straight(possible):
    wire.closed = not possible
    if not possible:
        wire.cut()


def begin(to_phone, path):
    """A function that tells how far it is on both sides: (transfer here, transfer there)."""
    known = {found["id"] for found in phone.transfers()}
    if to_phone:
        send_to_phone(path)
    else:
        phone.ask("send", to=PC, paths=[str(path)])

    def look():
        there = next((found for found in phone.transfers() if found["id"] not in known), None)
        return there and (here := find(pc, there["id"])) and (here, there)

    wait(look, "the transfer on both sides", 30)
    return look


def send_to_phone(path):
    # For up to two minutes the server may still list the phone under an id that it no longer has.
    wait(lambda: names(pc).count(PHONE) == 1, "one phone", 130)
    files(pc, "send", to=PHONE, paths=[str(path)])


def written(look):
    return min(look()[0]["done"], look()[1]["moved"])


def arrives(to_phone, look, expected, way=None, seconds=120):
    here, there = wait(lambda: (both := look()) and both[0]["phase"] == "ended" and both[1].get("outcome") and both, "the end", seconds)
    assert (here["reason"], there["outcome"]) == ("done", "done"), (here, there)
    assert way is None or here["way"] == way, f"it went by {here['way']}"
    received = phone if to_phone else pc
    found = tree(received.received)
    assert found.keys() == expected.keys(), sorted(found.keys() ^ expected.keys())[:6]
    assert found == expected, "a file differs"
    empty(received)


def both_ways(run):
    return "; ".join(f"{'to' if to_phone else 'from'} the phone {run(to_phone)}" for to_phone in (True, False))


def lines_break(to_phone):
    path = random_file("phim.bin", 40 * MIB)
    wire.rate = 60 * MIB
    try:
        look, gaps = begin(to_phone, path), []
        for share in (0.1, 0.12, 0.6):
            wait(lambda: written(look) > share * 40 * MIB, "more of it", 30, 0.005)
            wire.cut()
            started, before = time.monotonic(), written(look)
            wait(lambda: written(look) > before, "it to go on", 30, 0.005)
            gaps.append(time.monotonic() - started)
    finally:
        wire.rate = None
    arrives(to_phone, look, {"phim.bin": path.read_bytes()}, "tcp")
    return f"went on after {', '.join(f'{gap:.1f}' for gap in gaps)} s"


def restart(to_phone):
    straight(False)
    path = random_file("phim.bin", 40 * MIB)
    networks[PHONE if to_phone else PC].rate = 10 * MIB
    try:
        look = begin(to_phone, path)
        wait(lambda: written(look) > 5 * MIB, "some of it", 40)
        server.stop()
        server.start()
        started, before = time.monotonic(), written(look)
        wait(lambda: written(look) > before, "it to go on", 60)
        gap = time.monotonic() - started
        for network in networks.values():
            network.rate = None
        arrives(to_phone, look, {"phim.bin": path.read_bytes()}, "relay")
    finally:
        for network in networks.values():
            network.rate = None
        straight(True)
    see_each_other()
    return f"went on {gap:.1f} s after the server was back"


def a_folder(to_phone):
    top, contents = vietnamese_folder(300)
    for breaks in (0, 3):
        look = begin(to_phone, top)
        for _ in range(breaks):
            time.sleep(0.05)
            wire.cut()
        arrives(to_phone, look, {f"{top.name}/{name}": content for name, content in contents.items()})
    return "is the same"


def many_through_the_server(to_phone):
    """The server counts each record that waits for a slow device, and closes the connection when it is too much."""
    top = source / "Nhiều"
    shutil.rmtree(top, ignore_errors=True)
    expected = {}
    for number in range(20_000):
        path = top / str(number // 400) / f"{number}.txt"
        if number % 400 == 0:
            path.parent.mkdir(parents=True)
        path.write_bytes(b"%d" % number if number % 2 else b"")
        expected[path.relative_to(source).as_posix()] = b"%d" % number if number % 2 else b""
    straight(False)
    since = len(server.log())
    try:
        started = time.monotonic()
        arrives(to_phone, begin(to_phone, top), expected, "relay")
    finally:
        straight(True)
    assert "too slow" not in server.log()[since:], "the server closed a connection for which too much waited"
    return f"{time.monotonic() - started:.0f} s for 20,000 files"


def anything():
    """Both ways at once, while anything breaks at any time."""
    chance, count, happened = random.Random(SEED), 0, 0
    top, contents = vietnamese_folder(100)
    film = random_file("phim.bin", 20 * MIB)
    expected = {"phim.bin": film.read_bytes()}, {f"{top.name}/{name}": content for name, content in contents.items()}
    end = time.monotonic() + 40
    while time.monotonic() < end:
        count += 1
        first, second = (film, top)[::1 if count % 2 else -1]
        looks = begin(True, first), begin(False, second)
        wait(lambda: all(map(written, looks)), "both to be under way", 40, 0.005)  # Before that a break ends them.
        for _ in range(chance.randint(1, 5)):
            happened += 1
            time.sleep(chance.random() * 0.8)
            what = chance.choice(("wire", "wire", PC, PHONE, "both", "network"))
            if what == "wire":
                wire.cut()
            elif what == "network":
                phone.has_network(False)
                time.sleep(chance.random())
                phone.has_network(True)
            else:
                for name, network in networks.items():
                    if what in (name, "both"):
                        network.cut()
        for to_phone, look, content in zip((True, False), looks, expected if count % 2 else expected[::-1]):
            arrives(to_phone, look, content)
        see_each_other()
    return f"{happened} breaks in {2 * count} transfers; the number to repeat it is {SEED}"


def cancelled_while_apart(by_phone):
    path = random_file("bỏ.bin", 60 * MIB)
    wire.rate = 20 * MIB
    try:
        look = begin(True, path)
        wait(lambda: written(look) > 2 * MIB, "some of it")
        phone.has_network(False)
        wait(lambda: [found["phase"] for found in look()] == ["paused"] * 2, "both to wait", 45)
        phone.ask("cancel", id=look()[1]["id"]) if by_phone else files(pc, "cancel", id=look()[0]["id"])
        phone.has_network(True)
        here, there = wait(lambda: (both := look()) and both[0]["phase"] == "ended" and both[1].get("outcome") and both, "the end", 30)
    finally:
        wire.rate = None
    expected = ("cancelled_there", "cancelled") if by_phone else ("cancelled_here", "cancelledThere")
    assert (here["reason"], there["outcome"]) == expected, (here["reason"], there["outcome"])
    wait(lambda: not saved(phone), f"nothing to stay: {saved(phone)}", 5)


try:
    report.need("Both sign in and find each other", start)
    report.check("The direct line breaks", lambda: both_ways(lines_break))
    report.check("Through the server, which restarts", lambda: both_ways(restart))
    report.check("A folder, also with breaks", lambda: both_ways(a_folder))
    report.check("20,000 small files through the server", lambda: both_ways(many_through_the_server))
    report.check("Cancelled on the phone while it is away", lambda: cancelled_while_apart(True))
    report.check("Cancelled on the computer while the phone is away", lambda: cancelled_while_apart(False))
    report.check("Anything breaks at any time", anything)
    report.check("The computer that the walk uses, and quick changes of network", lambda: stand_in.check(addresses[0], SEED))
finally:
    server.stop()
    pc.kill()
    if phone is not None:
        phone.process.kill()
    code = report.finish()
    if code:
        print_logs([pc], [server])
sys.exit(code)
