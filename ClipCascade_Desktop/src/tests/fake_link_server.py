"""A small stand-in for the server's part of docs/v1/LINK.md, with a phone to go with it. Standard library only.

Tests set the attributes of FakeLinkServer to make it misbehave. It takes content v 1 and content v 2; for v 2 the
phone says a public key at the claim, and what it gets at the yes stands in the link as "publicKey_of_computer" and "box".
"""
import base64
import hashlib
import http.server
import json
import re
import secrets
import socketserver
import threading


def unb64u(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class FakeLinkServer:
    def __init__(self, port=0):
        self.info = {"version": 1, "contents": [1, 2]}
        self.old = None  # "missing" or "login": how an older server answers.
        self.signed_in = True
        self.broken = None  # A status that every request about links gets.
        self.seconds = 120
        self.number = "0421"
        self.refuse_approval = False
        self.links = {}  # Every link ever made, by its id.
        self.requests = []  # (method, path)
        self.finish_by_itself = True  # A phone that is let in is done at once.
        fake = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _serve(self):
                size = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(size)
                fake.requests.append((self.command, self.path))
                status, value, headers = fake.answer(self.command, self.path, self.headers, body)
                raw = b"" if value is None else value.encode() if isinstance(value, str) else json.dumps(value).encode()
                self.send_response(status)
                for name, text in headers.items():
                    self.send_header(name, text)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            do_GET = do_POST = do_DELETE = _serve

            def log_message(self, *args):
                pass

        class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
            daemon_threads = True

        self._server = Server(("127.0.0.1", port), Handler)
        self.port = self._server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"

    def start(self):
        threading.Thread(target=self._server.serve_forever, args=(0.05,), daemon=True).start()
        return self

    def stop(self):
        self._server.shutdown()
        self._server.server_close()

    @property
    def open_links(self):
        return [link for link in self.links.values() if link["state"] not in ("gone", "done")]

    def answer(self, method, path, headers, body):
        to_login = 302, None, {"Location": f"{self.url}/login"}
        if "JSESSIONID=good;" not in (headers.get("Cookie") or "") or not self.signed_in:
            # Without a session there is no CSRF token either.
            return to_login if method == "GET" else (403, {"status": 403}, {})
        if path == "/csrf-token":
            return 200, {"token": "csrf-1", "headerName": "X-CSRF-TOKEN"}, {}
        if path == "/server-mode":
            return 200, {"mode": "P2S"}, {}
        if not path.startswith("/device-links"):
            return 404, {"status": 404}, {}
        if self.old:
            return to_login if self.old == "login" else (404, {"status": 404}, {})
        if self.broken:
            return self.broken, "<html>not JSON</html>", {}
        if method != "GET" and headers.get("X-CSRF-TOKEN") != "csrf-1":
            return 403, {"status": 403}, {}
        if path == "/device-links" and method == "GET":
            return 200, self.info, {}
        if path == "/device-links":
            assert headers.get("Content-Type") == "application/json" and len(body) <= 8192
            for link in self.open_links:
                link["state"] = "gone"
            link = {"id": secrets.token_urlsafe(16), "state": "waiting", **json.loads(body)}
            assert link["verifier"] and ("box" in link) == (link.get("v", 1) == 1)
            self.links[link["id"]] = link
            return 201, {"id": link["id"], "expiresInSeconds": self.seconds}, {}
        link_id, _, action = path.removeprefix("/device-links/").partition("/")
        link = self.links.get(link_id, {"state": "gone"})
        if method == "DELETE":
            if link["state"] != "done":
                link["state"], link["ended"] = "gone", True
            return 204, None, {}
        if action == "approve":
            answer = json.loads(body)
            if link["state"] != "claimed" or self.refuse_approval or answer.pop("number") != link["number"]:
                return 409, {"status": 409}, {}
            if link.get("v") == 2:
                link.update(publicKey_of_computer=answer.pop("publicKey"), box=answer.pop("box"))
            assert not answer
            link["state"] = "done" if self.finish_by_itself else "approved"
            return 204, None, {}
        return 200, {key: link[key] for key in ("state", "name", "kind", "number", "publicKey", "reason") if key in link}, {}

    @staticmethod
    def leave(link):
        """The phone cancels. Then the server keeps nothing else of it."""
        for key in ("name", "kind", "number", "publicKey"):
            link.pop(key, None)
        link.update(state="gone", reason="left")

    # The phone ---------------------------------------------------------------

    def claim(self, code, name="RMX3301", kind="android", public_key=None):
        """What a phone does with a code it has read. Returns the link. None for a phone that has to be updated first."""
        match = re.fullmatch(r"(?P<server>https?://.+)/link#1,(?P<id>[\w-]{22}),(?P<secret>[\w-]{43})(,[\d.]+)*", code)
        link = self.links[match["id"]]
        from files.crypto import derive_key
        claim_key = derive_key(unb64u(match["secret"]), b"", b"clipcascade link claim v1")
        assert link["state"] == "waiting" and hashlib.sha256(claim_key).digest() == unb64u(link["verifier"])
        if link.get("v") == 2:
            if public_key is None:
                return None
            link["publicKey"] = public_key
        link.update(state="claimed", name=name, kind=kind, number=self.number)
        return link
