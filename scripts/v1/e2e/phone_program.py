"""The phone's own code without a phone, as a program of its own (phone/Phone.kt)."""
import base64
import functools
import json
import shutil
import subprocess
import sys
import threading

from harness import REPO, WORK

sys.path.insert(0, str(REPO / "ClipCascade_Mobile" / "scripts" / "smoke"))
from key_peer import KeyPeer  # noqa: E402
from peer import Peer  # noqa: E402

NAME = "Điện thoại"


@functools.cache
def _classpath():
    folder = WORK / "phone-program"
    shutil.rmtree(folder, ignore_errors=True)
    subprocess.run([REPO / "scripts" / "v1" / "android_core_tests.sh", "--phone", folder], check=True)
    return (folder / "classpath").read_text()


class Phone:
    """Speaks with the program by lines of JSON. `own_key`: the account has a key of its own (docs/v1/KEYS.md)."""

    name = "phone"

    def __init__(self, server_url, username, password, addresses=(), own_key=False, folder="phone"):
        self.server_url, self.username, self.own_key = server_url, username, own_key
        login = self._login(password)
        self.received = WORK / folder / "received"
        shutil.rmtree(WORK / folder, ignore_errors=True)
        self.received.mkdir(parents=True)
        self.process = subprocess.Popen(
            ["java", "-Xmx400m", "-Dstdout.encoding=UTF-8", "-cp", _classpath(), "com.clipcascade.files.PhoneKt"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self._lock = threading.Lock()
        self._write(server=server_url, user=username, name=NAME, addresses=list(addresses), folder=str(self.received), **login)

    def _login(self, password):
        """What the app keeps of one."""
        login = (KeyPeer if self.own_key else Peer)(self.server_url, self.username, password)
        self.key = login.key if self.own_key else login.shared_key()
        return {"cookie": "; ".join(f"{name}={value}" for name, value in login.config.data["cookie"].items()),
                "accountKey" if self.own_key else "key": base64.b64encode(self.key).decode()}

    def sign_in_again(self, password):
        """After its login has ended."""
        self.ask("off")
        self.ask("on", **self._login(password))

    def _write(self, **values):
        self.process.stdin.write((json.dumps(values) + "\n").encode())
        self.process.stdin.flush()

    def ask(self, do, **values):
        with self._lock:
            self._write(do=do, **values)
            answer = json.loads(self.process.stdout.readline())
        if isinstance(answer, dict) and "error" in answer:
            raise RuntimeError(answer["error"])
        return answer

    def transfers(self):
        return self.ask("state")["transfers"]

    def has_network(self, is_there):
        self.ask("network", **{"is": "there" if is_there else "gone"})
