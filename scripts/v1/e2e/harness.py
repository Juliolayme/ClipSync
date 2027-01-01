"""Shared parts of the end-to-end check: the real server, real desktop apps and a user's hands."""
import base64
import hashlib
import io
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import threading
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

import requests
from PIL import Image

REPO = Path(__file__).resolve().parents[3]
DESKTOP_SRC = REPO / "ClipCascade_Desktop" / "src"
PROBE = Path(__file__).resolve().parent / "probe"
sys.path.append(str(DESKTOP_SRC / "tests"))  # For keys_reference.
WORK = Path(os.environ.get("E2E_WORK", REPO / "e2e-work")).resolve()
WINDOWS = sys.platform == "win32"
ADMIN_PASSWORD = os.environ["CC_ADMIN_INITIAL_PASSWORD"]


def wait(condition, what, seconds=20, step=0.02):
    """`what` may be a function, for what can be said only when it has failed."""
    deadline = time.monotonic() + seconds
    while True:
        value = condition()
        if value:
            return value
        if time.monotonic() >= deadline:
            raise AssertionError(f"timed out after {seconds:.0f} s: {what() if callable(what) else what}")
        time.sleep(step)


def code_of(commit, version):
    """The app and its check as they were then."""
    code = WORK / f"code-{version}"
    shutil.rmtree(code, ignore_errors=True)
    code.mkdir(parents=True)
    packed = code / "code.tar"
    subprocess.run(["git", "-C", str(REPO), "archive", "-o", str(packed), commit, "ClipCascade_Desktop/src",
                    "ClipCascade_Mobile/scripts/smoke", "scripts/v1/e2e"], check=True)
    with tarfile.open(packed) as archive:
        archive.extractall(code, filter="data")
    return code


def sha3(password):
    """What the web page and the apps send in place of the password."""
    return hashlib.sha3_512(password.encode()).hexdigest()


ROUNDS = 1_000_000


def new_salt():
    return base64.urlsafe_b64encode(os.urandom(16)).decode().rstrip("=")


def proof(password, salt, rounds=ROUNDS):
    """The same for an account with a key of its own (docs/v1/KEYS.md, section 3)."""
    import keys_reference
    return keys_reference.proof(keys_reference.stretch(password, keys_reference.unb64u(salt, 16), rounds))


# Results --------------------------------------------------------------------

started_here = []  # Every App and Server of this check.


class Report:
    """Every check runs, whatever happened to the ones before it."""

    def __init__(self, name):
        self.name = name
        self.rows = []
        self._evidence_left = 4

    def need(self, title, run):
        """Nothing after this makes sense without it."""
        self.check(title, run)
        if self.rows[-1][0] != "PASS":
            raise SystemExit("cannot go on")

    def check(self, title, run, known_bug=None, always=True):
        """A known bug does not fail the run. One that no longer shows up does, unless it only shows up sometimes."""
        started, since = time.monotonic(), datetime.now()
        try:
            detail = run() or ""
            result = "FIXED?" if known_bug and always else "PASS"
        except Exception as error:
            detail = f"{error}" if isinstance(error, AssertionError) else f"{type(error).__name__}: {error}"
            if not isinstance(error, AssertionError):
                traceback.print_exc()
            result = "FAIL" if known_bug is None else "KNOWN BUG"
            if known_bug:
                detail = f"{known_bug}: {detail}"
        self.rows.append((result, title, str(detail)))
        print(f"[{result}] {title} ({time.monotonic() - started:.1f} s) {detail}", flush=True)
        if result == "FAIL" and self._evidence_left:
            # Now, because an app begins its log anew each time it starts.
            self._evidence_left -= 1
            for source in started_here:
                source.show_since(since)

    def note(self, title, text):
        self.rows.append(("INFO", title, str(text)))
        print(f"[INFO] {title}: {text}", flush=True)

    def finish(self):
        print(f"\n=== {self.name} ===")
        for result, title, detail in self.rows:
            print(f"{result:<9} | {title} | {detail}")
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            with open(summary, "a", encoding="utf-8") as target:
                target.write(f"## {self.name}\n\n| | Check | Detail |\n|---|---|---|\n")
                for row in self.rows:
                    target.write("| " + " | ".join(cell.replace("|", "\\|").replace("\n", " ") for cell in row) + " |\n")
        # A known bug that no longer shows up must be taken off the list, so it counts too.
        failed = [title for result, title, _ in self.rows if result in ("FAIL", "FIXED?")]
        print("Failed:", failed or "none")
        return 1 if failed else 0


# Server ---------------------------------------------------------------------

class Server:
    def __init__(self, port, **settings):
        self.port = port
        self.settings = settings
        self.folder = WORK / f"server-{port}"
        shutil.rmtree(self.folder, ignore_errors=True)
        self.folder.mkdir(parents=True)
        self.url = f"http://127.0.0.1:{port}"
        self.process = None
        self.command = None  # Another way to start it than java -jar.
        started_here.append(self)

    def show_since(self, since):
        # The server writes the time in UTC.
        show_lines(f"server {self.port}", self.log(), datetime.fromtimestamp(since.timestamp(), timezone.utc))

    def start(self, **settings):
        self.settings.update(settings)
        command = os.environ.get("E2E_SERVER_COMMAND")  # A stand-in for working on this check without the jar.
        command = self.command or command.split() if self.command or command else ["java", "-jar", os.environ["E2E_JAR"]]
        with open(self.folder / "server.log", "ab") as log:
            self.process = subprocess.Popen(
                command, cwd=self.folder, stdout=log, stderr=log,
                env={**os.environ, "CC_PORT": str(self.port), **self.settings})

        def healthy():
            assert self.process.poll() is None, "the server stopped:\n" + self.log()[-3000:]
            try:
                return requests.get(self.url + "/health", timeout=2).ok
            except requests.RequestException:
                return False

        started = time.monotonic()
        wait(healthy, "the server to start", 90, 0.2)
        return time.monotonic() - started

    def stop(self):
        """On Linux the server shuts down in order. Windows ends it at once, as a power cut would."""
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            self.process.wait(30)

    @staticmethod
    def saved():
        """Call this before stop() when somebody has just signed in. The database writes about once a second,
        and a sign-in that was not written yet is gone after a restart without shutting down."""
        if WINDOWS:
            time.sleep(3)

    def log(self):
        log = self.folder / "server.log"
        return log.read_text(encoding="utf-8", errors="replace") if log.exists() else "(not started)\n"

    def settings_of(self, username):
        """Salt and rounds of an account with a key of its own; None for others."""
        try:
            answer = requests.get(self.url + "/sign-in-parameters", timeout=10, params={"username": username}).json()
        except ValueError:  # The sign-in page of an older server.
            return None
        return (answer["salt"], answer["rounds"]) if answer["v"] == 2 else None

    def web(self, username, password):
        """A signed-in browser: cookies and the token its requests carry."""
        settings = self.settings_of(username)
        session = requests.Session()
        session.trust_env = False
        page = session.get(self.url + "/login", timeout=10).text
        token = page.split('name="_csrf"', 1)[1].split('value="', 1)[1].split('"', 1)[0]
        answer = session.post(self.url + "/login", timeout=20, data={
            "username": username, "password": proof(password, *settings) if settings else sha3(password), "_csrf": token})
        assert answer.ok and "/login" not in answer.url, f"web sign-in of {username} was refused ({answer.url})"
        session.headers["X-CSRF-TOKEN"] = session.get(self.url + "/csrf-token", timeout=10).json()["token"]
        return session

    def add_user(self, username, password, own_key=False):
        """`own_key`: as the page does it once new accounts begin that way."""
        salt = new_salt()
        forms = {"password": proof(password, salt), "salt": salt, "rounds": ROUNDS} if own_key else {"password": sha3(password)}
        answer = self.web("admin", ADMIN_PASSWORD).post(self.url + "/admin/register-user", timeout=20, json={
            "username": username, "role": "USER", **forms})
        assert answer.ok, f"{answer.status_code} {answer.text}"

    def rename_user(self, old, new):
        answer = self.web("admin", ADMIN_PASSWORD).put(self.url + "/admin/update-username", timeout=20, json={
            "oldUsername": old, "newUsername": new})
        assert answer.ok, f"{answer.status_code} {answer.text}"

    def change_password(self, username, old, new):
        """On the web page, which does it in the way of this account."""
        settings = self.settings_of(username)
        if settings:
            salt = new_salt()
            forms = {"currentPassword": proof(old, *settings), "newPassword": proof(new, salt), "salt": salt, "rounds": ROUNDS}
        else:
            forms = {"currentPassword": sha3(old), "newPassword": sha3(new)}
        answer = self.web(username, old).put(self.url + "/update-password", timeout=20, json=forms)
        assert answer.ok, f"{answer.status_code} {answer.text}"


class Network:
    """The path from one computer to the server. It can break without touching either end."""

    def __init__(self, target_port):
        self.target_port = target_port
        self.sent = self.came = 0  # Bytes from the app to the server, and to the app.
        self.rate = None  # Bytes per second from the server to the app, on each connection.
        self.rate_up = None  # The same from the app to the server.
        self._pairs = set()
        self._left = set()
        self._listener = None
        self.closed = False  # New connections break at once.
        self._open = threading.Event()
        self._open.set()
        self.port = 0
        self.up()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}"

    def up(self):
        self._listener = socket.create_server(("127.0.0.1", self.port))
        self.port = self._listener.getsockname()[1]
        threading.Thread(target=self._accept, args=(self._listener,), daemon=True).start()

    def down(self):
        """Every connection breaks and new ones are refused."""
        self._listener.shutdown(socket.SHUT_RDWR) if not WINDOWS else None
        self._listener.close()
        self.cut()

    def cut(self):
        """Every connection breaks."""
        for pair in list(self._pairs):
            self._drop(pair)

    def leave(self):
        """Every connection breaks for the app, and the server does not hear of it, as when a computer changes its network."""
        for app, server in list(self._pairs):
            self._left.add((app, server))
            self._pairs.discard((app, server))
            try:
                app.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            app.close()

    def freeze(self):
        """Like walking out of Wi-Fi range: nothing arrives and nobody is told."""
        self._open.clear()

    def thaw(self):
        self._open.set()

    def _drop(self, pair):
        if pair in self._left:
            return
        self._pairs.discard(pair)
        for end in pair:
            try:
                end.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            end.close()

    def _accept(self, listener):
        while True:
            try:
                app, _ = listener.accept()
            except OSError:
                return
            threading.Thread(target=self._connect, args=(app,), daemon=True).start()

    def _target(self, app):
        return "127.0.0.1", self.target_port

    def _connect(self, app):
        try:
            if self.closed:
                raise ConnectionError
            server = socket.create_connection(self._target(app), timeout=5)
        except (OSError, ValueError):
            app.close()
            return
        server.settimeout(None)
        pair = (app, server)
        self._pairs.add(pair)
        if self.closed:  # Since it was asked above.
            self._drop(pair)
        threading.Thread(target=self._copy, args=(pair, app, server, True), daemon=True).start()
        threading.Thread(target=self._copy, args=(pair, server, app, False), daemon=True).start()

    def _copy(self, pair, source, target, upstream):
        try:
            while data := source.recv(16384 if (self.rate_up if upstream else self.rate) else 65536):
                self._open.wait()
                if upstream:
                    self.sent += len(data)
                else:
                    self.came += len(data)
                if rate := self.rate_up if upstream else self.rate:
                    time.sleep(len(data) / rate)
                target.sendall(data)
        except OSError:
            pass
        self._drop(pair)


class Wire(Network):
    """The path straight from one computer to the other. The probe sends their direct connections through here."""

    def __init__(self):
        super().__init__(None)

    def _target(self, app):
        app.settimeout(5)
        line = b""
        while not line.endswith(b"\n"):
            if len(line) > 100 or not (byte := app.recv(1)):
                raise ConnectionError
            line += byte
        app.settimeout(None)
        address, port = line.decode().split()
        return address, int(port)

    def _copy(self, pair, source, target, upstream):
        super()._copy(pair, source, target, False)  # Files go either way here.


# Desktop app ----------------------------------------------------------------

class App:
    """One computer: its own display, home folder and copy of the app, started as `python main.py`."""

    def __init__(self, name, language="en", settings=None, screen=None):
        self.name = name
        self.home = WORK / name / "home"
        self.folder = WORK / name / "app"
        shutil.rmtree(WORK / name, ignore_errors=True)
        (self.home / "Downloads").mkdir(parents=True)
        # Where the app keeps what belongs to this user alone.
        self.user_data = self.home / ("AppData/Local" if WINDOWS else ".local/share")
        self.user_data.mkdir(parents=True)
        self.history_file = self.user_data / "ClipCascade" / "CLIPBOARD_HISTORY"
        shutil.copytree(DESKTOP_SRC, self.folder, ignore=shutil.ignore_patterns("tests", "__pycache__", "packaging"))
        (self.folder / "DATA").write_text(json.dumps({"language": language, **(settings or {})}))
        self.notifications_file = WORK / name / "notifications.txt"
        self.notifications_file.touch()
        self.port_file = WORK / name / "probe.port"
        self.process = None
        self.screen = screen
        self.answered = 0
        started_here.append(self)
        self.env = {
            **os.environ, "CLIPCASCADE_E2E_PROBE": str(self.port_file), "PYTHONUTF8": "1",
            "PYTHONPATH": os.pathsep.join(filter(None, (str(PROBE), os.environ.get("E2E_PYTHONPATH")))), "NO_PROXY": "127.0.0.1,localhost",
        }
        if WINDOWS:
            self.env["LOCALAPPDATA"] = str(self.user_data)
        else:
            # What a user would see as a desktop notification goes to a file instead.
            tools = WORK / name / "bin"
            tools.mkdir()
            notify = tools / "notify-send"
            notify.write_text(f'#!/bin/sh\nprintf "%s: %s\\n" "$1" "$2" >> "{self.notifications_file}"\n')
            notify.chmod(0o755)
            self.env.update(
                HOME=str(self.home), DISPLAY=screen.name, XDG_SESSION_TYPE="x11", PYSTRAY_BACKEND="xorg",
                PATH=f"{tools}{os.pathsep}{os.environ['PATH']}")
            self.env.pop("DBUS_SESSION_BUS_ADDRESS", None)
            self.env.pop("WAYLAND_DISPLAY", None)
            self.env.pop("XDG_DATA_HOME", None)

    def start(self):
        self._run("main.py")
        return self

    def _run(self, *command):
        self.port_file.unlink(missing_ok=True)
        with open(WORK / self.name / "output.txt", "ab") as output:
            self.process = subprocess.Popen(
                [sys.executable, *command], cwd=self.folder, env=self.env, stdout=output, stderr=output)

        def started():
            assert self.process.poll() is None, f"{self.name} ended with code {self.process.returncode}\n{self.output()[-3000:]}"
            return self.port_file.exists()

        wait(started, f"{self.name} to start", 30)

    def ask(self, operation, **values):
        with socket.create_connection(("127.0.0.1", int(self.port_file.read_text())), timeout=120) as connection:
            with connection.makefile("rw", encoding="utf-8") as stream:
                stream.write(json.dumps({"op": operation, **values}) + "\n")
                stream.flush()
                answer = json.loads(stream.readline())
        if "error" in answer:
            raise RuntimeError(f"{self.name}: {answer['error']}")
        return answer["value"]

    def show_since(self, since):
        if self.process is None:
            return
        show_lines(self.name, self.log(), since)
        if not WINDOWS and self.process.poll() is None:
            before = len(self.output())
            self.process.send_signal(signal.SIGUSR1)  # Prints what every thread is doing.
            time.sleep(0.5)
            print(f"--- {self.name}: threads ---\n" + self.output()[before:][-6000:])

    def ready(self):
        assert self.process.poll() is None, f"{self.name} ended with code {self.process.returncode}\n" + self.log()
        self._answer_where_to_keep_login()
        status = self.ask("status")
        return status if status["connected"] and status["tray"] else None

    def _answer_where_to_keep_login(self):
        """These computers have no credential store. The app then asks, and the tray icon waits for the answer."""
        asked = self.log().count("The login was not saved.")
        if WINDOWS or asked <= self.answered or not self.screen.window("ClipCascade"):
            return
        self.answered = asked
        time.sleep(0.6)
        self.screen.key("Tab", shift=True)  # The last of the three buttons: Save in a file.
        time.sleep(0.1)
        self.screen.key("Return")

    def wait_ready(self, seconds=40):
        return wait(self.ready, f"{self.name} to be connected", seconds, 0.1)

    def goes_on_over_an_open_line(self):
        """At an http:// address elsewhere the sign-in window asks first, once for each name (docs/v1/KEYS.md, T12)."""
        wait(lambda: (self.ask("account") or {}).get("question") == "first_on_http", f"{self.name} to ask", 40, 0.1)
        time.sleep(0.7)
        if WINDOWS:
            import win32con
            self.key(win32con.VK_TAB, shift=True)  # It starts on Cancel.
            self.key(win32con.VK_RETURN)
        else:
            self.screen.key("Tab", shift=True)
            self.screen.key("Return")

    def open_sign_in(self):
        """The way a person takes after the login has ended: the entry in the tray menu. The app starts itself again."""
        before = self.process
        self.ask("click", key="sign_in_again")
        self.port_file.unlink()
        wait(lambda: before.poll() is not None, f"{self.name} to end", 25)
        wait(self.port_file.exists, f"{self.name} to start again", 40)
        self.process = StartedAgain(self.ask("pid"))

    def quit(self, key="quit"):
        self.ask("click", key=key)
        try:
            code = self.process.wait(12)
        except subprocess.TimeoutExpired:
            if not WINDOWS:
                self.process.send_signal(signal.SIGUSR1)  # Prints what every thread is doing.
                time.sleep(0.5)
            self.kill()
            raise AssertionError(f"{self.name} was still running 12 s after {key!r}\n{self.output()[-4000:]}") from None
        assert code == 0, f"{self.name} ended with code {code}"

    def kill(self):
        if self.process is not None and self.process.poll() is None:
            self.process.kill()
            self.process.wait(10)

    def log(self):
        path = self.folder / "clipcascade_log.log"
        return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""

    def output(self):
        path = WORK / self.name / "output.txt"
        return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""

    def notifications(self):
        return self.notifications_file.read_text(encoding="utf-8").splitlines()

    def history(self, query=""):
        return self.ask("history", query=query)["items"]


class StartedAgain:
    """The app that started itself again. Nobody here is its parent, so it is only known by its number."""

    def __init__(self, pid):
        self.pid = pid
        self.returncode = None

    def poll(self):
        if self.returncode is None and not self._runs():
            self.returncode = 0
        return self.returncode

    def _runs(self):
        if WINDOWS:
            import win32api
            import win32con
            import win32event
            try:
                handle = win32api.OpenProcess(
                    win32con.PROCESS_QUERY_LIMITED_INFORMATION | win32con.SYNCHRONIZE, False, self.pid)
            except win32api.error:
                return False
            running = win32event.WaitForSingleObject(handle, 0) == win32event.WAIT_TIMEOUT
            win32api.CloseHandle(handle)
            return running
        try:
            with open(f"/proc/{self.pid}/stat") as stat:
                return stat.read().rpartition(")")[2].split()[0] != "Z"
        except OSError:
            return False

    def wait(self, seconds):
        wait(lambda: self.poll() is not None, "the app that started again to end", seconds)
        return self.returncode

    def send_signal(self, number):
        os.kill(self.pid, number)

    def kill(self):
        os.kill(self.pid, signal.SIGTERM if WINDOWS else signal.SIGKILL)


class Device(App):
    """One more computer, without a window: device.py. It signs in anew each time it starts."""

    def __init__(self, name, server_url, username, password, device_name, encrypted=True, clipboard=True,
                 tree=REPO):
        """`tree` has the code of the app and of this check, for another version than the present one."""
        self.name = name
        self.folder = WORK / name / "app"
        shutil.rmtree(WORK / name, ignore_errors=True)
        self.received = WORK / name / "received"
        self.received.mkdir(parents=True)
        self.folder.mkdir()
        self.port_file = WORK / name / "probe.port"
        self.process = None
        self.tree = tree
        self.options = {
            "server": server_url, "username": username, "password": password, "name": device_name,
            "encrypted": encrypted, "clipboard": clipboard, "folder": str(self.received)}
        self.env = {
            **os.environ, "CLIPCASCADE_E2E_PROBE": str(self.port_file), "PYTHONUTF8": "1", "PYSTRAY_BACKEND": "dummy",
            "PYTHONPATH": os.pathsep.join(map(str, (
                tree / PROBE.relative_to(REPO), tree / DESKTOP_SRC.relative_to(REPO)))), "NO_PROXY": "127.0.0.1,localhost"}
        started_here.append(self)

    def start(self):
        self._run(str(self.tree / "scripts" / "v1" / "e2e" / "device.py"), json.dumps(self.options))
        return self

    def quit(self):
        self.ask("quit")
        assert self.process.wait(12) == 0

    def log(self):
        return self.output()

    def notifications(self):
        return []


class KeyDevice(Device):
    """One more computer without a window that knows about keys: keys_device.py. It stays signed in when it ends."""

    def __init__(self, name, title, encrypted=True, tree=REPO):
        super().__init__(name, "", "", "", title, encrypted, tree=tree)
        self.said = None

    def start(self):
        self._run(str(self.tree / "scripts" / "v1" / "e2e" / "keys_device.py"), json.dumps(self.options))
        return self


# Memory ---------------------------------------------------------------------

def memory(pid):
    """What a process has in memory now, in MiB."""
    if not WINDOWS:
        with open(f"/proc/{pid}/statm") as source:
            return int(source.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 2 ** 20
    import win32api
    import win32con
    import win32process
    handle = win32api.OpenProcess(win32con.PROCESS_QUERY_INFORMATION | win32con.PROCESS_VM_READ, False, pid)
    try:
        return win32process.GetProcessMemoryInfo(handle)["WorkingSetSize"] / 2 ** 20
    finally:
        win32api.CloseHandle(handle)


class MemoryWatch:
    """How much more memory some processes take while something runs."""

    def __init__(self, **pids):
        self.pids = pids

    def __enter__(self):
        self.before = {name: memory(pid) for name, pid in self.pids.items()}
        self.most = dict(self.before)
        self._stopped = threading.Event()
        self._thread = threading.Thread(target=self._look, daemon=True)
        self._thread.start()
        return self

    def _look(self):
        while not self._stopped.wait(0.05):
            for name, pid in self.pids.items():
                self.most[name] = max(self.most[name], memory(pid))

    def __exit__(self, *_):
        self._stopped.set()
        self._thread.join()

    def more(self, name):
        return self.most[name] - self.before[name]

    def __str__(self):
        return "memory: " + ", ".join(
            f"{name} {self.before[name]:.0f} MiB, at most {self.most[name]:.0f}" for name in self.pids)


# Test content ---------------------------------------------------------------

def picture(red, size=(64, 48), mode="RGB", noise=False):
    """PNG bytes; noise makes a picture that does not compress."""
    if noise:
        image = Image.frombytes("RGB", size, os.urandom(size[0] * size[1] * 3))
    else:
        image = Image.new("RGB", size, (red, 90, 160))
        image.putpixel((3, 5), (255, 255, 255))
    if mode == "RGBA":
        image = image.convert("RGBA")
        image.putpixel((0, 0), (0, 0, 0, 0))
    with io.BytesIO() as output:
        image.save(output, format="PNG")
        return output.getvalue()


def pixels(data, mode="RGB"):
    image = Image.open(io.BytesIO(data))
    return image.size, image.convert(mode).tobytes()


def same_picture(first, second):
    return bool(first) and bool(second) and pixels(first) == pixels(second)


def show_lines(name, log, since):
    """The lines of a log from a little before `since`. Both kinds start with the date and time."""
    first = since.timestamp() - 5
    first = datetime.fromtimestamp(first, since.tzinfo).strftime("%Y-%m-%d %H:%M:%S")
    lines = [line for line in log.splitlines() if line[:1] == "2" and line[:19].replace("T", " ") >= first and "dock icon" not in line]
    print(f"--- {name}: since then ---\n" + "\n".join(line[:300] for line in lines[-80:]), flush=True)


def print_logs(apps, servers):
    """Without the X11 tray's complaints that this display has no tray area."""
    for app in apps:
        print(f"\n--- {app.name}: app log (last lines) ---\n" + "\n".join(
            line for line in app.log().splitlines() if line.startswith("20") and "dock icon" not in line)[-6000:])
        print(f"--- {app.name}: output ---\n" + app.output()[-3000:])
        print(f"--- {app.name}: notifications ---\n" + "\n".join(app.notifications()))
    for server in servers:
        print(f"\n--- server {server.port} (last lines) ---\n" + server.log()[-3000:])
