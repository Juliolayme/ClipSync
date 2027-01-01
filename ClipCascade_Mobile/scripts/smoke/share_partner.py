"""Whoever is on the other side of the Share tab in the emulator check: the web
page in a real Chrome (direct connection), or the same protocol file under Node
(through the server). And a reader for the QR code on the phone's screen.
"""
import json
import queue
import subprocess
import threading
import time
from pathlib import Path

HERE = Path(__file__).parent


class _Program:
    def __init__(self, *command):
        self.process = subprocess.Popen(["node", *map(str, command)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.lines = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.process.stdout:
            self.lines.put(json.loads(line))

    def tell(self, **command):
        self.process.stdin.write(json.dumps(command) + "\n")
        self.process.stdin.flush()

    def stop(self):
        self.process.stdin.close()
        try:
            self.process.wait(10)
        except subprocess.TimeoutExpired:
            self.process.kill()


class Partner(_Program):
    """Under Node. Commands as in share_peer.mjs: partner.do("text", text="Hi")."""

    def __init__(self, server):
        super().__init__(HERE / "share_peer.mjs", server)
        self.seen = []

    def do(self, command, **values):
        self.tell(do=command, **values)

    def next(self, timeout=30):
        event = self.lines.get(timeout=timeout)
        if event["type"] == "problem":
            raise RuntimeError(f"The other device: {event['message']}")
        return event

    def wait(self, timeout=30, **wanted):
        """The next event with these values. Those before it are gone afterwards."""
        end = time.time() + timeout
        self.seen = []
        while True:
            try:
                event = self.lines.get(timeout=max(0.01, end - time.time()))
            except queue.Empty:
                raise RuntimeError(f"The other device did not get to {wanted} within {timeout} s, only: {self.seen}") from None
            if event["type"] == "problem":
                raise RuntimeError(f"The other device: {event['message']}")
            self.seen.append(event)
            if all(event.get(key) == value for key, value in wanted.items()):
                return event


class Browser(_Program):
    """The page itself."""

    def __init__(self, folder, *options):
        super().__init__(HERE / "share_browser.mjs", folder, *options)
        self._answer(60)

    def _answer(self, timeout):
        answer = self.lines.get(timeout=timeout)
        if "error" in answer:
            raise RuntimeError(f"In the browser: {answer['error']}")
        return answer["value"]

    def goto(self, address):
        self.tell(goto=address)
        return self._answer(60)

    def run(self, script):
        self.tell(run=script)
        return self._answer(60)

    def wait(self, script, seconds=30):
        self.tell(wait=script, seconds=seconds)
        return self._answer(seconds + 60)

    def choose(self, *files, field="share-files"):
        self.tell(files=list(map(str, files)), input=field)
        return self._answer(60)

    def choose_folder(self, folder, field="share-folder"):
        self.tell(folder=str(folder), input=field)
        return self._answer(60)

    def shows(self, part, seconds=30):
        return self.wait(f"[...document.querySelectorAll('[data-share-state]')].find(part => part.offsetParent)?.dataset.shareState === '{part}'", seconds)

    def text(self, name):
        return self.run(f"document.getElementById('{name}').textContent")

    def press(self, selector):
        """With the mouse, as a person does. Unlike click(), this only reaches what can be seen and pressed."""
        self.tell(press=selector)
        return self._answer(60)

    def click(self, selector):
        return self.run(f"document.querySelector({json.dumps(selector)}).click()")


def read_code(rows):
    """The text in the modules of a QR code (True for dark), as the app draws them: whole and without errors."""
    from link import qr  # Known since peer.py was imported.

    version = (len(rows) - 17) // 4
    places = list(qr._Drawing(version).places())
    count, checks = qr._BLOCKS[version - 1], qr._CHECK_BYTES[version - 1]
    capacity = qr._data_bytes(version)
    short, longer = divmod(capacity, count)
    sizes = [short + (number >= count - longer) for number in range(count)]
    for mask in qr._MASKS:
        bits = "".join(str(int(rows[y][x] != mask(x, y))) for x, y in places)
        content = iter(int(bits[start:start + 8], 2) for start in range(0, (capacity + checks * count) * 8, 8))
        blocks = [[] for _ in sizes]
        for index in range(short + 1):
            for block, size in zip(blocks, sizes):
                if index < size:
                    block.append(next(content))
        data = "".join(f"{value:08b}" for block in blocks for value in block)
        head = 12 if version < 10 else 20
        length = int(data[4:head], 2)
        if not data.startswith("0100") or length > capacity:
            continue
        text = bytes(int(data[start:start + 8], 2) for start in range(head, head + length * 8, 8))
        # Every module has to be right, also those a scanner could do without.
        if qr.encode(text) == rows:
            return text.decode()
    raise RuntimeError("This is not a complete QR code")
