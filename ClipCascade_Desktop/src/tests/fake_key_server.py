"""A small stand-in for the server's part of docs/v1/KEYS.md, section 4, for v 1 and v 2 accounts and as an older server.

Standard library and keys_reference.py only. It keeps what it gets in memory and does no bcrypt, so it is fast and
nothing else. The real server is checked with the same steps in AccountKeyTests.java.

    server = FakeKeyServer().start()
    server.add("lan", "mat khau cu")              # v 1
    server.add("minh", "mat khau moi 1", v=2)     # v 2, no key yet
    server.older = "redirect"                      # or "missing": from now on a server that knows nothing of this
    server.broken["/sign-in-parameters"] = 502     # this path answers with a page that is not JSON
    server.loses.add("/account-key/move")          # does the work once, then hangs up without an answer
"""
import hmac
import html
import http.server
import json
import re
import secrets
import socketserver
import threading
import time
from urllib.parse import parse_qs, urlsplit

import keys_reference as ref

LIMIT, WINDOW = 5, 15 * 60
MOST_BODY = 8 << 10
PUBLIC = ("/login", "/logout", "/ping", "/sign-in-parameters", "/sign-in-parameters/new-account")


class Refused(Exception):
    def __init__(self, status, reason, **more):
        super().__init__(reason)
        self.answer = status, {"reason": reason, **more}


class FakeKeyServer:
    def __init__(self, port=0):
        self.older = None
        self.broken = {}  # By path: the status of an answer that makes no sense.
        self.loses = set()  # Paths. Each one once.
        self.moves_to = None  # Another address that everything is redirected to.
        self.new_accounts = 1
        self.lock_after = 30  # Wrong sign-ins for one name.
        self.asks_a_minute = 60
        self.now = time.monotonic  # Tests can set their own clock.
        self.accounts = {}  # {"password", "salt", "rounds", "keyId", "wrapped"}; a v 1 account has only the first.
        self.sessions = {}  # By cookie: {"user", "csrf", "limit"}
        self.requests = []  # (method, path without what follows ?)
        self.passwords_seen = []  # Every `password` that came to /login, to see that none came that should not.
        self.secret = secrets.token_bytes(32)
        self._wrong, self._refused_sign_ins, self._asked = {}, {}, []
        self._lock = threading.RLock()
        fake = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def _serve(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                with fake._lock:
                    status, value, headers = fake._answer(self.command, self.path, self.headers, body)
                if status is None:
                    self.close_connection = True
                    return
                raw = b"" if value is None else value.encode() if isinstance(value, str) else json.dumps(value).encode()
                self.send_response(status)
                headers.setdefault("Content-Type", "text/html;charset=UTF-8" if isinstance(value, str) else "application/json")
                headers.setdefault("Cache-Control", "no-store")
                for name, text in headers.items():
                    self.send_header(name, text)
                if status != 204:
                    self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            do_GET = do_POST = do_PUT = do_DELETE = _serve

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

    # What tests set and see ---------------------------------------------------------

    def add(self, username, password, v=1):
        account = {"password": ref.fast_form(password)}
        if v == 2:
            salt = secrets.token_bytes(16)
            account = {"password": ref.proof(ref.stretch(password, salt, ref.ROUNDS)), "salt": ref.b64u(salt),
                       "rounds": ref.ROUNDS, "keyId": None, "wrapped": None}
        self.accounts[username] = account

    def has_moved(self, username):
        return "salt" in self.accounts[username]

    def put_back(self, saved):
        """The server was restored from a backup: saved is an earlier copy.deepcopy of accounts."""
        self.accounts = saved
        self.sessions.clear()

    def end_sessions(self, username, but=None):
        for cookie in [one for one, session in self.sessions.items() if session["user"] == username and one != but]:
            del self.sessions[cookie]

    def sign_in(self, username, made_by=None):
        """A session without a password, like after a QR code. Returns the cookie. made_by: the session of the computer."""
        cookie = secrets.token_urlsafe(24)
        limit = self.sessions[made_by]["limit"] if made_by else secrets.token_hex(8)
        self.sessions[cookie] = {"user": username, "csrf": secrets.token_hex(16), "limit": limit}
        return cookie

    # Answers ----------------------------------------------------------------------------

    def _answer(self, method, address, headers, body):
        path, query = urlsplit(address).path, parse_qs(urlsplit(address).query, keep_blank_values=True)
        self.requests.append((method, path))
        if self.moves_to:
            return 302, None, {"Location": self.moves_to + address}
        if path in self.broken:
            return self.broken[path], "<html>not this server's page</html>", {}
        cookie = (re.search(r"JSESSIONID=([\w-]+)", headers.get("Cookie") or "") or [None, None])[1]
        session = self.sessions.get(cookie)
        known = session is not None and session["user"] is not None
        answer = self._route(method, path, query, headers, body, cookie, session, known)
        if path in self.loses:
            self.loses.discard(path)
            return None, None, {}
        return answer

    def _route(self, method, path, query, headers, body, cookie, session, known):
        to_login = 302, None, {"Location": f"{self.url}/login"}
        is_new = path.startswith(("/sign-in-parameters", "/account-protection", "/account-key"))
        if path == "/login":
            return self._login_page(query, session) if method == "GET" else self._login(body, cookie, session)
        if path == "/ping":
            return 200, "pong", {}
        if self.older and is_new:
            return to_login if self.older == "redirect" or not known else (404, {"status": 404, "error": "Not Found"}, {})
        if path not in PUBLIC and not known:
            # As Spring does it: without a session there is no CSRF token, and that is looked at first.
            return to_login if method == "GET" else (403, {"status": 403, "error": "Forbidden"}, {})
        if method != "GET" and (session is None or headers.get("X-CSRF-TOKEN") != session["csrf"] and path != "/logout"):
            return 403, {"status": 403, "error": "Forbidden"}, {}
        try:
            return self._answer_known(method, path, query, body, cookie, session)
        except Refused as refused:
            status, value = refused.answer
            return status, value, {"Retry-After": str(60 * value["minutes"])} if status == 429 else {}

    def _answer_known(self, method, path, query, body, cookie, session):
        if method == "GET":
            if path == "/sign-in-parameters":
                return 200, self._parameters(query.get("username", [""])[0]), {}
            if path == "/sign-in-parameters/new-account":
                return 200, {"v": 1} if self.new_accounts == 1 else {"v": 2, "rounds": ref.ROUNDS}, {}
            user = session["user"] if session else None
            found = {
                "/csrf-token": {"token": session and session["csrf"], "headerName": "X-CSRF-TOKEN", "parameterName": "_csrf"},
                "/server-mode": {"mode": "P2S"}, "/max-size": {"maxsize": 1 << 20}, "/whoami": {"username": user, "role": "USER"},
                "/clipbinary/recipients": {"format": "ccb1", "recipients": []},
            }.get(path)
            if path == "/":  # Where a sign-in leads.
                return 200, "<html><title>ClipCascade</title></html>", {}
            if path == "/validate-session":
                return 200, "OK", {}
            if path == "/account-protection":
                account = self.accounts[user]
                return 200, {"v": 2 if "salt" in account else 1, "keyId": account.get("keyId")}, {}
            return (200, found, {}) if found else (404, {"status": 404, "error": "Not Found"}, {})
        if path == "/logout":
            self.sessions.pop(cookie, None)
            return 302, None, {"Location": f"{self.url}/login?logout"}
        action = {("POST", "/account-key/open"): self._open, ("POST", "/account-key"): self._put_key,
                  ("POST", "/account-key/move"): self._move, ("PUT", "/update-password"): self._change}.get((method, path))
        if action is None:
            return 404, {"status": 404, "error": "Not Found"}, {}
        try:
            fields = json.loads(body) if len(body) <= MOST_BODY else None
        except ValueError:
            fields = None
        if not isinstance(fields, dict):
            raise Refused(400, "badSettings")
        return action(fields, self.accounts[session["user"]], cookie, session)

    # Signing in ---------------------------------------------------------------------------

    def _parameters(self, username):
        now = self.now()
        self._asked = [at for at in self._asked if now - at < 60]
        if len(self._asked) >= self.asks_a_minute:
            raise Refused(429, "wait", minutes=1)
        self._asked.append(now)
        username = username.strip()
        account = self.accounts.get(username)
        if account is None:
            return {"v": 2, "salt": ref.b64u(ref.made_up_salt(self.secret, username)), "rounds": ref.ROUNDS}
        return {"v": 2, "salt": account["salt"], "rounds": account["rounds"]} if "salt" in account else {"v": 1}

    def _login_page(self, query, session):
        cookies = {}
        if session is None:
            cookie = self.sign_in(None)
            session, cookies = self.sessions[cookie], {"Set-Cookie": f"JSESSIONID={cookie}; Path=/; HttpOnly; SameSite=Lax"}
        said = ""
        if "error" in query:
            minutes = query.get("locked", [""])[0]
            said = (f'<div data-refusal="Bad credentials" data-lock-minutes="{html.escape(minutes)}">Too many wrong tries.</div>'
                    if minutes else "<div>Bad credentials</div>")
        return 200, (f'<html><title>ClipCascade</title><form action="/login" method="post">{said}'
                     f'<input type="hidden" name="_csrf" value="{session["csrf"]}"/><input name="username"/>'
                     '<input name="password"/></form></html>'), cookies

    def _login(self, body, cookie, session):
        form = {name: values[0] for name, values in parse_qs(body.decode(), keep_blank_values=True).items()}
        if session is None or form.get("_csrf") != session["csrf"]:
            return 403, {"status": 403, "error": "Forbidden"}, {}
        username, password = form.get("username", "").strip(), form.get("password", "")
        self.passwords_seen.append(password)
        account = self.accounts.get(username)
        refused = 302, None, {"Location": f"{self.url}/login?error"}
        if not self.older and (account is None or "salt" in account) and re.fullmatch("[0-9a-f]{128}", password):
            return refused  # Of an older app. Nothing was guessed, so it does not count.
        if self._refused_sign_ins.get(username, 0) >= self.lock_after:
            return 302, None, {"Location": f"{self.url}/login?error&locked=2"}
        if account is None or not hmac.compare_digest(account["password"], password):
            self._refused_sign_ins[username] = self._refused_sign_ins.get(username, 0) + 1
            return refused
        self._refused_sign_ins.pop(username, None)
        self.sessions.pop(cookie)
        return 302, None, {"Location": f"{self.url}/",
                           "Set-Cookie": f"JSESSIONID={self.sign_in(username)}; Path=/; HttpOnly; SameSite=Lax"}

    # The account's key -----------------------------------------------------------------------

    def _check(self, given, account, session):
        """Raises Refused unless this is the password in the form of the account."""
        now, key = self.now(), session["limit"]
        wrong = self._wrong[key] = [at for at in self._wrong.get(key, []) if now - at < WINDOW]

        def wait():
            raise Refused(429, "wait", minutes=max(1, -int(-(wrong[0] + WINDOW - now) // 60)))

        if len(wrong) >= LIMIT:
            wait()
        if hmac.compare_digest(given.encode(), account["password"].encode()):
            wrong.clear()
            return
        wrong.append(now)
        if len(wrong) >= LIMIT:
            wait()
        raise Refused(403, "wrongPassword")

    @staticmethod
    def _text(fields, name, pattern):
        value = fields.get(name)
        if not isinstance(value, str) or not re.fullmatch(pattern, value):
            raise Refused(400, "badSettings")
        return value

    @staticmethod
    def _bytes(fields, name, length, start=""):
        value = fields.get(name)
        try:
            if not isinstance(value, str) or not value.startswith(start):
                raise ValueError(name)
            ref.unb64u(value[len(start):], length)
        except ValueError:
            raise Refused(400, "badSettings") from None
        return value

    def _settings(self, fields):
        try:
            ref.check_settings(fields.get("salt"), fields.get("rounds"))
        except ValueError:
            raise Refused(400, "badSettings") from None
        return {"salt": fields["salt"], "rounds": fields["rounds"]}

    def _open(self, fields, account, cookie, session):
        proof = self._bytes(fields, "proof", 32, "v2.")
        if "salt" not in account:
            raise Refused(409, "notMoved")
        self._check(proof, account, session)
        return 200, {"keyId": account["keyId"], "wrapped": account["wrapped"]}, {}

    def _put_key(self, fields, account, cookie, session):
        proof = self._bytes(fields, "proof", 32, "v2.")
        key = {"keyId": self._bytes(fields, "keyId", 8), "wrapped": self._bytes(fields, "wrapped", 60)}
        if "replaces" not in fields:
            raise Refused(400, "badSettings")
        replaces = None if fields["replaces"] is None else self._bytes(fields, "replaces", 8)
        if "salt" not in account:
            raise Refused(409, "notMoved")
        self._check(proof, account, session)
        if replaces != account["keyId"]:
            raise Refused(409, "replaced")
        account.update(key)
        if replaces is not None:
            self.end_sessions(session["user"], but=cookie)
        return 204, None, {}

    def _move(self, fields, account, cookie, session):
        current = self._text(fields, "currentPassword", "[0-9a-f]{128}")
        moved = {**self._settings(fields), "password": self._bytes(fields, "proof", 32, "v2."),
                 "keyId": self._bytes(fields, "keyId", 8), "wrapped": self._bytes(fields, "wrapped", 60)}
        if "salt" in account:
            raise Refused(409, "moved")
        self._check(current, account, session)
        self._refuse_default(session["user"], moved)
        account.update(moved)
        self.end_sessions(session["user"], but=cookie)
        return 204, None, {}

    def _change(self, fields, account, cookie, session):
        if "salt" not in fields:
            if "salt" in account and not self.older:
                raise Refused(400, "reloadPage")
            return self._change_v1(fields, account, session)
        if self.older:
            return self._change_v1(fields, account, session)
        current = self._bytes(fields, "currentPassword", 32, "v2.")
        changed = {**self._settings(fields), "password": self._bytes(fields, "newPassword", 32, "v2.")}
        if "salt" not in account:
            raise Refused(409, "notMoved")
        self._check(current, account, session)
        self._refuse_default(session["user"], changed)
        account.update(changed, keyId=None, wrapped=None)
        self.end_sessions(session["user"])
        return 200, "Password updated successfully", {}

    def _change_v1(self, fields, account, session):
        """With today's words."""
        try:
            self._check(str(fields.get("currentPassword") or ""), account, session)
        except Refused as refused:
            status, _ = refused.answer
            return ((429, "Too many failed password change attempts. Please try again later.", {}) if status == 429
                    else (400, "Current password is incorrect", {}))
        if not isinstance(fields.get("newPassword"), str) or not fields["newPassword"]:
            return 400, "Invalid user or password", {}
        account["password"] = fields["newPassword"]
        self.end_sessions(session["user"])
        return 200, "Password updated successfully", {}

    @staticmethod
    def _refuse_default(username, account):
        if username == "admin":
            default = ref.proof(ref.stretch("admin123", ref.unb64u(account["salt"], 16), account["rounds"]))
            if account["password"] == default:
                raise Refused(400, "defaultPassword")


