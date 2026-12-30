"""Somebody else in the home network, with bad intentions. For find_check.py. Standard library only.

    find_neighbour.py <own address> <port> <file for what it gets> <id of the real server> [<address of the real server>]

It answers every question with the real server's id. Asked for a proof, it passes that on to the real server when it
knows where that is. It writes down every request with whatever secret came along.
"""
import http.server
import json
import socket
import sys
import threading
import urllib.request

own, port, notes, server_id = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4]
real = sys.argv[5] if len(sys.argv) > 5 else None
lock = threading.Lock()


def note(**what):
    with lock, open(notes, "a", encoding="utf-8") as target:
        target.write(json.dumps(what) + "\n")


class Handler(http.server.BaseHTTPRequestHandler):
    def serve(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        proof = b""
        if real and self.path.startswith("/server-identity"):
            for host in (f"{own}:{port}", None):  # First as itself, then as if it were the app.
                request = urllib.request.Request(real + self.path, headers={"X-ClipCascade-Find": "1", **({"Host": host} if host else {})})
                try:
                    with urllib.request.urlopen(request, timeout=3) as answer:
                        proof = answer.read()
                        note(kind="proof", host=host)
                except OSError as error:
                    note(kind="refused", host=host, error=str(error))
        note(kind="request", method=self.command, path=self.path.partition("?")[0],
             secret=bool(body or self.headers.get("Cookie")))
        self.send_response(200)
        self.send_header("Content-Length", str(len(proof)))
        self.end_headers()
        self.wfile.write(proof)

    do_GET = do_POST = serve

    def log_message(self, *args):
        pass


ear = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
ear.bind(("", 8765))


def hear():
    while True:
        data, asker = ear.recvfrom(2048)
        note(kind="question", text=data.decode())
        for _ in range(3):
            ear.sendto(json.dumps({"a": "clipcascade", "v": 1, "n": json.loads(data)["n"], "name": "Máy của Lan", "id": server_id,
                                   "port": port, "https": False, "version": "3.13.0"}).encode(), asker)


threading.Thread(target=hear, daemon=True).start()
http.server.ThreadingHTTPServer((own, port), Handler).serve_forever()
