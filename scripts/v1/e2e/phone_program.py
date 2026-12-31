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

    def __init__(self, server_url, username, password, addresses=(), own_key=False):
        login = (KeyPeer if own_key else Peer)(server_url, username, password)
        self.key = login.key if own_key else login.shared_key()
        self.received = WORK / "phone" / "received"
        shutil.rmtree(WORK / "phone", ignore_errors=True)
        self.received.mkdir(parents=True)
        self.process = subprocess.Popen(
            ["java", "-Xmx400m", "-Dstdout.encoding=UTF-8", "-cp", _classpath(), "com.clipcascade.files.PhoneKt"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self._lock = threading.Lock()
        cookie = "; ".join(f"{name}={value}" for name, value in login.config.data["cookie"].items())
        self._write(server=server_url, cookie=cookie, name=NAME, addresses=list(addresses), folder=str(self.received),
                    **{"accountKey" if own_key else "key": base64.b64encode(self.key).decode()})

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
