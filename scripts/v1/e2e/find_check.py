"""Finding the server at home: the real server, the real desktop app, and on Linux a whole network of computers.

Linux: the server, two neighbours and somebody outside each have a network of their own (ip netns), joined by a bridge,
so questions really are broadcast. One neighbour passes questions on to the real server, the other takes over its old
address. Windows: server and app share the computer, which changes its address. Needs administrator rights.
"""
import getpass
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from harness import DESKTOP_SRC, WINDOWS, WORK, App, Device, Report, Server, print_logs, wait

sys.path.insert(0, str(DESKTOP_SRC))
from finding import home_server, identity, search  # noqa: E402

ACCOUNT, PASSWORD = "lan", "Mat-khau-2026"
OLD, NEW, RELAY, HERE = "192.168.77.10", "192.168.77.23", "192.168.77.66", "192.168.77.1"
PORT = 18200
HOME, OUTSIDE = "cc-server", "cc-outside"

report = Report(f"Finding the server at home, {'Windows' if WINDOWS else 'Linux'}")
server = Server(PORT, CC_DISCOVERY_ENABLED="true")
neighbours = []

if WINDOWS:
    import windows_desktop as desktop

    computer = desktop.WindowsApp("find-an", "vi", {})
else:
    from screen import Screen, sign_in

    computer = App("find-an", "vi", {}, Screen())
apps = [computer]


# The network -----------------------------------------------------------------

def run(*command, check=True):
    done = subprocess.run([*(() if WINDOWS else ("sudo",)), *command], capture_output=True, text=True)
    assert done.returncode == 0 or not check, f"{command}: {done.stdout} {done.stderr}"
    return done.stdout


def adapter():
    """Never the one that leads outside: with an address of our own it would forget what it got from DHCP, and with
    that the way to GitHub. Every Windows computer with Docker or Hyper-V has another one."""
    # It can come a while after the start of the computer, and sometimes not before Docker is asked for.
    started, found, docker_asked = time.monotonic(), "", False

    def powershell(command):
        return subprocess.run(["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True).stdout.strip()

    while not found and time.monotonic() < started + 150:
        time.sleep(1)
        found = powershell(
            "(Get-NetIPInterface -AddressFamily IPv4 -ConnectionState Connected -Dhcp Disabled | "
            "Where-Object { $_.InterfaceAlias -like 'vEthernet*' } | Select-Object -First 1).InterfaceAlias")
        if not found and not docker_asked and time.monotonic() > started + 45:
            docker_asked = True
            powershell("Start-Service hns, docker -ErrorAction SilentlyContinue")
    assert found, "this computer has no virtual network to try this in, only\n" + powershell(
        "Get-NetIPInterface -AddressFamily IPv4 | Format-Table InterfaceAlias, ConnectionState, Dhcp | Out-String")
    return found


def join(name, address):
    """One more computer at the bridge."""
    run("ip", "netns", "add", name)
    run("ip", "link", "add", f"v-{name}"[:15], "type", "veth", "peer", "name", "eth0", "netns", name)
    run("ip", "link", "set", f"v-{name}"[:15], "master", "cc-bridge", "up")
    for command in (("link", "set", "lo", "up"), ("link", "set", "eth0", "up"), ("addr", "add", f"{address}/24", "brd", "+", "dev", "eth0")):
        run("ip", "-n", name, *command)


def build_network():
    if WINDOWS:
        change_address(None, OLD)
        return
    run("ip", "link", "add", "cc-bridge", "type", "bridge")
    run("ip", "addr", "add", f"{HERE}/24", "brd", "+", "dev", "cc-bridge")
    run("ip", "link", "set", "cc-bridge", "up")
    run("iptables", "-I", "FORWARD", "-i", "cc-bridge", "-o", "cc-bridge", "-j", "ACCEPT")  # Docker's rules drop it.
    join(HOME, OLD)
    keep = "--preserve-env=" + ",".join(["PATH", "CC_ADMIN_INITIAL_PASSWORD", "CC_PORT", *server.settings])
    server.command = ["sudo", keep, "ip", "netns", "exec", HOME, "sudo", keep, "-u", getpass.getuser(),
                      shutil.which("java"), "-jar", os.environ["E2E_JAR"]]
    server.url = f"http://{OLD}:{PORT}"


def change_address(old, new):
    """What a router does to the server's computer after a restart."""
    if WINDOWS:
        name = adapter()
        if old:
            run("netsh", "interface", "ipv4", "delete", "address", f"name={name}", f"address={old}")
        run("netsh", "interface", "ipv4", "add", "address", f"name={name}", f"address={new}", "mask=255.255.255.0")
        wait(lambda: any(str(own.ip) == new for own in search.home_networks()), "the address", 20, 0.2)
        time.sleep(3)  # Windows first asks whether somebody else has it.
        return
    run("ip", "-n", HOME, "addr", "flush", "dev", "eth0", "scope", "global")
    run("ip", "-n", HOME, "addr", "add", f"{new}/24", "brd", "+", "dev", "eth0")
    server.url = f"http://{new}:{PORT}"


class Neighbour:
    def __init__(self, name, address, server_id, real=None):
        self.notes = WORK / f"{name}.txt"
        self.notes.write_text("")
        if not (Path("/run/netns") / name).exists():
            join(name, address)
        self.process = subprocess.Popen(
            ["sudo", "ip", "netns", "exec", name, sys.executable, str(Path(__file__).with_name("find_neighbour.py")), address,
             str(PORT), str(self.notes), server_id, *([real] if real else [])])
        neighbours.append(self)

    def got(self, kind):
        return [line for line in map(json.loads, self.notes.read_text(encoding="utf-8").splitlines()) if line["kind"] == kind]

    def check_nothing_secret(self):
        requests = self.got("request")
        assert requests, "nobody came, so this shows nothing"
        assert not any(request["secret"] for request in requests), requests
        assert {request["path"] for request in requests} == {"/server-identity"}, requests
        return len(requests)


# The checks ------------------------------------------------------------------

def start():
    build_network()
    seconds = server.start()
    server.add_user(ACCOUNT, PASSWORD)
    return f"server up in {seconds:.1f} s; networks here: {', '.join(map(str, search.home_networks()))}"


def is_found():
    started = time.monotonic()
    found = [entry for entry in home_server.servers_nearby("") if entry["url"].endswith(f":{PORT}")]
    seconds = time.monotonic() - started
    expected = f"http://localhost:{PORT}" if WINDOWS else server.url
    assert expected in [entry["url"] for entry in found], found
    assert len({entry["id"] for entry in found}) == 1 and all(entry["name"] for entry in found), found
    answers = [answer.url for answer in search.look_around()]
    assert f"http://{OLD}:{PORT}" in answers, answers  # Also on Windows, where the app shows localhost instead.
    return f"{found} in {seconds:.1f} s; answers from {answers}"


def signs_in_with_what_was_found():
    """Nothing typed but the name and the password."""
    computer.start()
    if WINDOWS:
        # The app offers localhost there, which never changes. For the rest, the address is typed.
        offered = [f"http://localhost:{PORT}"]
        wait(lambda: computer.ask("found") == offered, f"the server in the window, not {computer.ask('found')}", 30, 0.2)
        time.sleep(1)
        desktop.click(desktop.window("ClipCascade"))
        for _ in range(2):  # From the user name over the button "Use" to the address.
            computer.key(desktop.win32con.VK_TAB, shift=True)
        for text in (f"http://{OLD}:{PORT}", ACCOUNT, PASSWORD):
            computer.type(text)
            computer.key(desktop.win32con.VK_TAB)
            if text != ACCOUNT and text != PASSWORD:
                computer.key(desktop.win32con.VK_TAB)
        computer.key(desktop.win32con.VK_RETURN)
    else:
        screen = computer.screen
        wait(lambda: screen.window("ClipCascade"), "the sign-in window", 30, 0.1)
        wait(lambda: computer.ask("found") == [server.url], f"the server in the window, not {computer.ask('found')}", 20, 0.2)
        time.sleep(0.8)
        screen.key("Tab", shift=True)  # From the user name back to the only button "Use".
        screen.key("space")
        time.sleep(0.5)
        for text in (ACCOUNT, PASSWORD):
            screen.type(text)
            screen.key("Tab")
        screen.key("Return")
    computer.goes_on_over_an_open_line()
    computer.wait_ready(60)
    assert computer.ask("setting", name="server_url") == f"http://{OLD}:{PORT}"
    wait(lambda: computer.ask("setting", name="server_id"), "the app to keep the server's id", 15, 0.2)


def nobody_outside_gets_an_answer():
    """Another network that reaches the server through a router, as from the Internet."""
    if WINDOWS:
        return "only on Linux"
    join(OUTSIDE, "203.0.113.5")
    run("ip", "addr", "add", "203.0.113.1/24", "dev", "cc-bridge")
    run("sysctl", "-w", "net.ipv4.ip_forward=1")
    run("ip", "-n", OUTSIDE, "route", "add", "default", "via", "203.0.113.1")
    run("ip", "-n", HOME, "route", "add", "default", "via", HERE)
    script = f"""
import socket, sys, urllib.request, urllib.error
sys.path.insert(0, {str(DESKTOP_SRC)!r})
print(urllib.request.urlopen("http://{OLD}:{PORT}/ping", timeout=5).status)
request = urllib.request.Request("http://{OLD}:{PORT}/server-identity?n=AAECAwQFBgcICQoLDA0ODw", headers={{"X-ClipCascade-Find": "1"}})
try:
    print(urllib.request.urlopen(request, timeout=5).status)
except urllib.error.HTTPError as error:
    print(error.code)
from finding import search
line = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
line.settimeout(2)
line.sendto(search.question(search.new_nonce()), ("{OLD}", 8765))
try:
    print(line.recvfrom(2000))
except TimeoutError:
    print("silence")
"""
    said = run("ip", "netns", "exec", OUTSIDE, sys.executable, "-c", script).split("\n")[:3]
    assert said == ["200", "404", "silence"], said
    # The same question from home gets both, so it was not a wrong question.
    assert identity.ask_who(server.url)
    return "the server is reachable from there, but says nothing about itself"


def both_ways():
    other = Device("find-binh", server.url if not WINDOWS else f"http://127.0.0.1:{PORT}", ACCOUNT, PASSWORD, "Máy của Bình")
    apps.append(other)
    other.start()
    time.sleep(1)
    texts = f"từ An {time.time()}", f"từ Bình {time.time()}"
    desktop.copy("text", texts[0]) if WINDOWS else computer.screen.copy(texts[0])
    wait(lambda: texts[0] in other.ask("texts"), "An's text at Bình's", 20, 0.1)
    other.ask("copy", text=texts[1])
    wait(lambda: (desktop.clipboard_text() if WINDOWS else computer.screen.text()) == texts[1], "Bình's text at An's", 20, 0.1)
    other.quit()


def moves():
    server_id = computer.ask("setting", name="server_id")
    if not WINDOWS:
        relay = Neighbour("cc-relay", RELAY, server_id, f"http://{NEW}:{PORT}")
    change_address(OLD, NEW)
    if not WINDOWS:
        stranger = Neighbour("cc-stranger", OLD, server_id)
        run("ip", "neigh", "flush", "dev", "cc-bridge")
    started = time.monotonic()
    wait(lambda: computer.ask("setting", name="server_url") != f"http://{OLD}:{PORT}", "the app to find the server", 120, 0.2)
    assert computer.ask("setting", name="server_url") == f"http://{NEW}:{PORT}", computer.ask("setting", name="server_url")
    found = time.monotonic() - started
    computer.wait_ready(40)
    detail = f"found after {found:.0f} s, connected after {time.monotonic() - started:.0f} s"
    if not WINDOWS:
        assert any("Đã tìm lại được máy chủ" in line for line in computer.notifications()), computer.notifications()
        time.sleep(12)  # Everything else in the app has tried again by now.
        detail += f"; the stranger was asked {stranger.check_nothing_secret()} times, the relay {relay.check_nothing_secret()} times"
        assert relay.got("proof") and relay.got("refused"), "the relay did not get as far as it should"
    both_ways()
    return detail


def stays_found_after_a_restart():
    computer.quit()
    computer.start()
    computer.wait_ready(40)
    assert computer.ask("setting", name="server_url") == f"http://{NEW}:{PORT}"
    assert computer.ask("setting", name="server_url_before") == f"http://{OLD}:{PORT}"
    if not WINDOWS:
        for neighbour in neighbours:
            neighbour.check_nothing_secret()


def comes_back_to_the_old_address():
    """Tried first, without asking anybody."""
    if not WINDOWS:
        stop(neighbours[1])
        run("ip", "-n", "cc-stranger", "addr", "flush", "dev", "eth0", "scope", "global")
    asked = 0 if WINDOWS else len(neighbours[0].got("question"))
    change_address(NEW, OLD)
    if not WINDOWS:
        run("ip", "neigh", "flush", "dev", "cc-bridge")
    started = time.monotonic()
    wait(lambda: computer.ask("setting", name="server_url") == f"http://{OLD}:{PORT}", "the app to go back", 120, 0.2)
    computer.wait_ready(40)
    assert WINDOWS or len(neighbours[0].got("question")) == asked, "it asked around although it knew"
    return f"after {time.monotonic() - started:.0f} s"


def stop(neighbour):
    subprocess.run(["sudo", "pkill", "-f", f"find_neighbour.py .*{neighbour.notes.name}"], check=False)
    neighbour.process.wait(10)


def clean_up():
    for neighbour in neighbours:
        if neighbour.process.poll() is None:
            stop(neighbour)


try:
    report.need("The server starts in its own network", start)
    report.need("It is found by asking around", is_found)
    report.need("The sign-in window offers it, and the app remembers it", signs_in_with_what_was_found)
    report.check("Nobody outside the home gets an answer", nobody_outside_gets_an_answer)
    report.need("Another address: found again, and nothing secret for the neighbours", moves)
    report.check("The new address is still there after a restart of the app", stays_found_after_a_restart)
    report.check("Back at the old address", comes_back_to_the_old_address)
finally:
    clean_up()
    if any(row[0] == "FAIL" for row in report.rows):
        print_logs(apps, [server])
    for app in apps:
        app.kill()
    server.stop()
sys.exit(report.finish())
