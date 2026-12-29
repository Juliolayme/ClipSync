"""One more computer of the user, without a window: the desktop app's own code for signing in, the clipboard and files.

Started by harness.Device, which talks to it like to the probe inside a real app.
"""
import json
import logging
import os
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "ClipCascade_Mobile" / "scripts" / "smoke"))
from peer import Peer  # noqa: E402  Puts the desktop app's folder on the path too.

import file_operations  # noqa: E402
import sitecustomize as probe  # noqa: E402
from files.service import FileService  # noqa: E402

options = json.loads(sys.argv[1])
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
peer = Peer(options["server"], options["username"], options["password"])
peer.config.data.update(
    cipher_enabled=options["encrypted"], device_name=options["name"], receive_files=True,
    default_file_download_location=options["folder"])
if options["clipboard"]:
    peer.connect()
service = FileService(peer.config)
service.start()
done = threading.Event()


def quit_(_, request):
    service.stop()
    if options["clipboard"]:
        peer.disconnect()
    done.set()


def received(_, request):
    with peer.arrived:
        return [content for kind, content in peer.received if kind == "text"]


probe.start({
    "files": lambda found, request: file_operations.run(service, request),
    "copy": lambda found, request: peer.send(request["text"]),
    "texts": received,
    "reconnect": lambda found, request: peer.connect(),
    "quit": quit_,
}, lambda: None)
done.wait()
time.sleep(0.3)  # For the answer.
os._exit(0)
