"""Stands in for this project's version.json on GitHub, for the part "updates" of walk.py.

Only an APK built for that part asks here: v1-android.yml changes the address in the source before
it builds, so the app that people get has no way to be pointed elsewhere.
"""
import http.server
import json
import threading
import time

PORT = 8091


class VersionPage:
    def __init__(self):
        self.asked = 0
        self.elsewhere = 0
        self.mode, self.content = "missing", {}
        page = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path != "/version.json":
                    page.elsewhere += 1
                    self.give(json.dumps({"android": "99.0.0"}).encode())
                    return
                page.asked += 1
                try:
                    getattr(page, f"_{page.mode}")(self)
                except OSError:
                    pass  # The app hung up.

            def give(self, body, status=200, **headers):
                self.send_response(status)
                for name, value in {"Content-Length": len(body), **headers}.items():
                    self.send_header(name, str(value))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.sent = 0  # Of the answer without end.
        server = http.server.ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()

    def says(self, version, **more):
        self.mode, self.content = "version", {"android": version, **more}

    def _version(self, handler):
        handler.give(json.dumps(self.content).encode())

    def _missing(self, handler):
        handler.give(b"404: Not Found", 404)

    def _html(self, handler):
        handler.give(b"<!DOCTYPE html><html><body>Sign in to this Wi-Fi</body></html>")

    def _redirect(self, handler):
        handler.give(b"", 302, Location=f"http://10.0.2.2:{PORT}/elsewhere.json")

    def _large(self, handler):
        """Says at once how large it is."""
        self._endless(handler, 200 << 20)

    def _endless(self, handler, length=None):
        """At the speed of fast Wi-Fi, some 12 MB a second, and valid at its start."""
        handler.send_response(200)
        if length:
            handler.send_header("Content-Length", str(length))
        handler.end_headers()
        handler.wfile.write(b'{"android": "99.0.0"}')
        self.sent = 0
        while self.sent < 200 << 20:
            handler.wfile.write(b" " * 65536)
            self.sent += 65536
            time.sleep(0.005)
