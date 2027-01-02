"""The computer that the walk through the phone's app uses for files (smoke/file_peer.py), with the phone's own code.

It has to answer like the real one, or the walk fails for a fault that no person ever meets. Needs no server:

    python scripts/v1/e2e/stand_in.py <an address of this machine at home, such as 192.168.1.5> [<seed>]
"""
import base64
import os
import random
import socket
import sys
import threading
import time

from harness import WORK, wait
from phone_program import Phone

from file_peer import ALL_SAVED, Computer, Records  # noqa: E402  phone_program.py says where it is.

MIB = 1024 * 1024
COMPUTER = "Máy tính thử"


class WalkPhone(Phone):
    """Signed in to nothing: the stand-in asks nobody who it is."""

    def _login(self, password):
        self.key = os.urandom(32)
        return {"cookie": "", "key": base64.b64encode(self.key).decode()}


class Walk:
    def __init__(self, address):
        with socket.create_server(("", 0)) as free:
            port = free.getsockname()[1]
        self.phone = WalkPhone(f"http://127.0.0.1:{port}", "", "", [address], folder="stand-in-phone")
        self.computer = Computer(port, 0, self.phone.key, address)
        self.source = WORK / "phim đi.bin"
        self.there()

    def there(self):
        wait(lambda: self.phone.ask("state")["devices"], "the phone to see the computer", 30)

    def end(self):
        self.phone.process.kill()

    def begin(self, to_phone, content, **pace):
        """Both are under way. Returns what waits for the end and what the computer then has to say."""
        results = []
        known = {found["id"] for found in self.phone.transfers()}

        def work():
            try:
                results.append(self.computer.send([("phim về.bin", content)], **pace) if to_phone
                               else self.computer.receive(**pace))
            except Exception as error:
                results.append(error)

        threading.Thread(target=work, daemon=True).start()
        if not to_phone:
            self.source.write_bytes(content)
            self.phone.ask("send", to=COMPUTER, paths=[str(self.source)])

        def ends():
            there = next(found for found in self.phone.transfers() if found["id"] not in known)
            return there["outcome"] and results and (there["outcome"], results[0])

        ends.results = results
        wait(lambda: any(found["id"] not in known and found["moved"] for found in self.phone.transfers()), "the first of it", 30)
        return ends

    def arrives(self, to_phone, content, ends):
        def stuck():
            said = ["has all files" if isinstance(result, list) else repr(result) for result in ends.results]
            return f"both to end. The computer: {said}, {self.computer.log}. The phone: {self.phone.transfers()[-1]}"

        outcome, result = wait(ends, stuck, 60)
        assert outcome == "done", (outcome, self.computer.log)
        if to_phone:
            files = list(self.phone.received.iterdir())
            assert result == "saved" and [file.read_bytes() for file in files] == [content], (result, files)
            files[0].unlink()
        else:
            assert isinstance(result, list) and result == [(self.source.name, content)], result
        assert self.computer.messages.empty(), "something was left for what comes next"
        self.there()

    def the_last_word_gets_lost(self, to_phone):
        """Everything has arrived, and the network changes before the sender hears it."""
        content, lost = os.urandom(6 * MIB), []
        if to_phone:
            opened, where = Records.open, "open"

            def patched(records, sealed):
                found = opened(records, sealed)
                if found[0] == ALL_SAVED and not lost:
                    lost.append(True)
                    self.phone.has_network(False)
                    raise ConnectionError("it never came")
                return found
        else:
            opened, where = Records.seal, "seal"

            def patched(records, kind, content=b""):
                if kind == ALL_SAVED and not lost:
                    lost.append(True)
                    self.phone.has_network(False)
                return opened(records, kind, content)

        setattr(Records, where, patched)
        try:
            ends = self.begin(to_phone, content)
            wait(lambda: lost, "the last word", 30)
            self.phone.has_network(True)
            self.arrives(to_phone, content, ends)
        finally:
            setattr(Records, where, opened)

    def quick_changes(self, chance, seconds):
        """Two to five changes of network in a row, at any moment."""
        until, times = time.monotonic() + seconds, []
        while time.monotonic() < until or len(times) < 2:
            to_phone, content = len(times) % 2 == 0, os.urandom(10 * MIB + len(times))
            ends = self.begin(to_phone, content, pace=0.02)
            for _ in range(chance.randint(2, 5)):
                time.sleep(chance.choice((0, chance.random() * 0.6)))
                self.phone.has_network(False)
                time.sleep(chance.choice((0, chance.random() * 0.4)))
                self.phone.has_network(True)
            started = time.monotonic()
            self.arrives(to_phone, content, ends)
            times.append(time.monotonic() - started)
        return f"{len(times)} files, whole at most {max(times):.1f} s after the last change"


def check(address, seed, seconds=40):
    walk = Walk(address)
    try:
        for to_phone in (False, True):
            walk.the_last_word_gets_lost(to_phone)
        return walk.quick_changes(random.Random(seed), seconds)
    finally:
        walk.end()


if __name__ == "__main__":
    print(check(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else time.time_ns()))
