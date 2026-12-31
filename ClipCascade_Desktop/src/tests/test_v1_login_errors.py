"""F5: each way of failing to sign in gives its own message, checked against real sockets."""
import contextlib
import http.server
import os
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

import v1_support  # noqa: F401  (sets the import path)

import requests

import i18n
from core.config import Config
from utils import login_errors, request_manager
from utils.login_errors import LoginFailure, normalize_server_url
from utils.request_manager import RequestManager

LOGIN_PAGE = '<form><input name="username"><input type="hidden" name="_csrf" value="token"/>{}</form>'
PASSWORD = "đúng rồi"


class ClipCascadeServer(http.server.BaseHTTPRequestHandler):
    """Answers like ClipCascade_Server: a refused or locked account goes to /login?error."""

    page_status = post_status = 200
    page = LOGIN_PAGE
    redirect_to = post_redirect_to = None

    def do_GET(self):
        if self.redirect_to:
            return self.move(self.redirect_to + self.path)
        path = self.path.split("?")[0]
        text = self.page.format("Bad credentials" if self.path == "/login?error" else "")
        is_login = path in self.page_paths
        self.reply(self.page_status if is_login else 200, text if is_login else "home")

    def do_POST(self):
        length = int(self.headers["Content-Length"])
        form = requests.compat.unquote_plus(self.rfile.read(length).decode())
        if self.posted is not None:
            self.posted.append(form)
        if self.post_redirect_to:
            self.send_response(self.post_status)
            self.send_header("Location", self.post_redirect_to + self.path)
            self.send_header("Content-Length", "0")
            return self.end_headers()
        if self.post_status != 200:
            return self.reply(self.post_status, "")
        self.move("/" if f"password={PASSWORD}" in form else "/login?error")

    posted = None
    page_paths = ("/login",)

    def move(self, location):
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header("Set-Cookie", "JSESSIONID=abc; Path=/")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def reply(self, status, text):
        body = text.encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def make_certificate(folder):
    """A self-signed certificate for localhost, made on the spot."""
    certificate, key = os.path.join(folder, "cert.pem"), os.path.join(folder, "key.pem")
    try:
        import datetime
        import ipaddress
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
    except ImportError:
        subprocess.run([
            shutil.which("openssl"), "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
            "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1",
            "-keyout", key, "-out", certificate,
        ], check=True, capture_output=True)
        return certificate, key
    private_key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "localhost")])
    now = datetime.datetime.now(datetime.timezone.utc)
    built = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(private_key.public_key())
        .serial_number(1).not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([
            x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(private_key, hashes.SHA256())
    )
    with open(certificate, "wb") as target:
        target.write(built.public_bytes(serialization.Encoding.PEM))
    with open(key, "wb") as target:
        target.write(private_key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption()))
    return certificate, key


@contextlib.contextmanager
def server(tls=None, **behaviour):
    handler = type("Handler", (ClipCascadeServer,), behaviour)
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    if tls:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(*tls)
        web.socket = context.wrap_socket(web.socket, server_side=True)
    web.handle_error = lambda *args: None  # Refused handshakes are expected.
    threading.Thread(target=web.serve_forever, daemon=True).start()
    try:
        yield f"{'https' if tls else 'http'}://127.0.0.1:{web.server_port}"
    finally:
        web.shutdown()
        web.server_close()


class LoginCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        # The machine's own proxy settings must not decide what a test sees.
        patcher = mock.patch.dict(os.environ, {"NO_PROXY": "*", "no_proxy": "*"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def manager(self, url, password="sai", **config):
        settings = Config(file_name=os.path.join(self.folder, "DATA"))
        settings.data.update(server_url=url, username="lan", password=password, **config)
        return RequestManager(settings)

    def login(self, manager):
        with self.assertLogs() as logs:
            ok, message, cookie = manager.login()
        self.assertNotIn("sai", "".join(logs.output))
        return ok, message, cookie

    def assert_kind(self, kind, manager):
        ok, message, cookie = self.login(manager)
        self.assertEqual((ok, cookie), (False, None))
        self.assertEqual(getattr(message, "kind", message), kind)
        return message


class TestLogin(LoginCase):
    def test_success(self):
        with server() as url:
            ok, _, cookie = self.login(self.manager(url, PASSWORD))
        self.assertEqual((ok, cookie), (True, {"JSESSIONID": "abc"}))

    def test_wrong_password_and_then_a_possible_lock(self):
        with server() as url:
            manager = self.manager(url)
            for _ in range(login_errors.REPEATED_FAILURES_LIMIT - 1):
                self.assert_kind("bad_credentials", manager)
            message = self.assert_kind("repeated_failures", manager)
            self.assertIn(str(login_errors.REPEATED_FAILURES_LIMIT), message)
            # Another account starts counting again, and so does a success.
            manager.config.data["username"] = "minh"
            self.assert_kind("bad_credentials", manager)

    def test_the_server_says_how_long_the_name_is_blocked(self):
        # What login.html sends then. The old text stays in the page for older apps.
        blocked = LOGIN_PAGE.format(
            '<div data-refusal="{}" data-lock-minutes="12" data-i18n="login.locked">Too many wrong tries.</div>')
        with server(page=blocked) as url:
            self.assertIn("12", self.assert_kind("locked", self.manager(url)))

    def test_too_many_requests(self):
        for behaviour in ({"page_status": 429}, {"post_status": 429}):
            with server(**behaviour) as url:
                self.assert_kind("too_many_attempts", self.manager(url))

    def test_server_error_names_the_code(self):
        with server(page_status=502) as url:
            self.assertIn("502", self.assert_kind("server_error", self.manager(url)))
        with server(post_status=500) as url:
            self.assert_kind("server_error", self.manager(url))
        with server(post_status=403) as url:
            self.assert_kind("unknown", self.manager(url))

    def test_another_website(self):
        with server(page="<h1>Router</h1>") as url:
            self.assert_kind("not_clipcascade", self.manager(url))
        with server(page_status=404) as url:
            self.assert_kind("not_clipcascade", self.manager(url))

    def test_plain_http_to_an_https_port(self):
        for reply in (
            "<center>The plain HTTP request was sent to HTTPS port</center>",  # nginx
            "Client sent an HTTP request to an HTTPS server.\n",  # Caddy, Go
            "Bad Request\nThis combination of host and port requires TLS.\n",  # Tomcat
            "<p>Reason: You're speaking plain HTTP to an SSL-enabled server port.<br />\n"
            " Instead use the HTTPS scheme to access this URL, please.</p>",  # Apache
        ):
            with server(page_status=400, page=reply) as url:
                self.assert_kind("tls_required", self.manager(url))
        with server(page_status=400, page="Bad Request") as url:
            self.assert_kind("not_clipcascade", self.manager(url))

    def test_nothing_listens_there(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        self.assert_kind("refused", self.manager(f"http://127.0.0.1:{port}"))

    def test_no_answer_in_time(self):
        with socket.socket() as silent:
            silent.bind(("127.0.0.1", 0))
            silent.listen()
            with mock.patch.object(request_manager, "LOGIN_TIMEOUT", (1, 1)):
                self.assert_kind("timeout", self.manager(f"http://127.0.0.1:{silent.getsockname()[1]}"))

    def test_unknown_name_offline_and_bad_address(self):
        manager = self.manager("http://no-such-host.invalid")
        with mock.patch.object(login_errors, "has_network", return_value=True):
            self.assert_kind("host_not_found", manager)
        with mock.patch.object(login_errors, "has_network", return_value=False):
            self.assert_kind("offline", manager)
        for url in ("", "ftp://example.com", "http://", "http://[abc", "https://exa mple.com:abc"):
            self.assert_kind("invalid_address", self.manager(url))


class TestTls(LoginCase):
    def setUp(self):
        super().setUp()
        self.tls = make_certificate(self.folder)

    def test_certificate_problem_and_its_fix(self):
        with server(tls=self.tls) as url:
            self.assert_kind("certificate", self.manager(url, PASSWORD))
            ok, _, _ = self.login(self.manager(url, PASSWORD, ssl_ca_bundle=self.tls[0]))
            self.assertTrue(ok)

    def test_https_address_of_a_plain_server(self):
        with server() as url:
            self.assert_kind("no_tls", self.manager(url.replace("http:", "https:")))

    def test_unusable_certificate_file(self):
        self.assert_kind("ca_file", self.manager("https://127.0.0.1:9", ssl_ca_bundle="/no/such/file.pem"))
        broken = os.path.join(self.folder, "broken.pem")
        with open(broken, "w") as target:
            target.write("not a certificate")
        with server(tls=self.tls) as url:
            self.assert_kind("ca_file", self.manager(url, ssl_ca_bundle=broken))

    def test_a_server_that_moves_to_https_is_followed_and_remembered(self):
        with server(tls=self.tls) as secure, server(redirect_to=secure) as plain:
            manager = self.manager(plain, PASSWORD, ssl_ca_bundle=self.tls[0])
            ok, _, cookie = self.login(manager)
        self.assertEqual((ok, cookie), (True, {"JSESSIONID": "abc"}))
        self.assertEqual(manager.config.data["server_url"], secure)


    def test_the_password_does_not_follow_to_another_host_or_page(self):
        """127.0.0.1 and localhost are one computer here, but two hosts for the app, each with a valid certificate."""
        posted = []
        with server(tls=self.tls, posted=posted) as secure:
            elsewhere = secure.replace("127.0.0.1", "localhost")
            for new_address in (elsewhere, secure + "/clip"):
                with server(redirect_to=new_address, posted=posted) as plain:
                    manager = self.manager(plain, PASSWORD, ssl_ca_bundle=self.tls[0])
                    if new_address.endswith("/clip"):
                        with mock.patch.object(ClipCascadeServer, "page_paths", ("/login", "/clip/login")):
                            message = self.assert_kind("moved", manager)
                    else:
                        message = self.assert_kind("moved", manager)
                self.assertEqual(posted, [])
                # The form then shows the new address, and pressing Sign in accepts it.
                self.assertIn(new_address, message)
                self.assertEqual(manager.config.data["server_url"], new_address)
            manager.config.data["server_url"] = elsewhere
            self.assertTrue(self.login(manager)[0])
            self.assertEqual(len(posted), 1)

    def test_a_downgrade_to_plain_http_stops_before_the_password(self):
        posted = []
        with server(posted=posted) as plain, server(tls=self.tls, redirect_to=plain, posted=posted) as secure:
            self.assert_kind("moved", self.manager(secure, PASSWORD, ssl_ca_bundle=self.tls[0]))
        self.assertEqual(posted, [])

    def test_an_answer_that_repeats_the_request_elsewhere_is_not_followed(self):
        """307 and 308 would send the password again, to wherever the answer points."""
        for status in (307, 308):
            theirs, ours = [], []
            with server(posted=theirs) as other, \
                    server(posted=ours, post_status=status, post_redirect_to=other) as url:
                self.assert_kind("moved", self.manager(url, PASSWORD))
            self.assertEqual((len(ours), theirs), (1, []))


class TestMessages(unittest.TestCase):
    def test_every_cause_has_its_own_text_in_both_languages(self):
        kinds = [value for name, value in vars(login_errors).items()
                 if name.isupper() and isinstance(value, str)]
        self.assertEqual(len(kinds), 22)
        self.addCleanup(i18n.set_language, "en")
        for language in i18n.LANGUAGES:
            i18n.set_language(language)
            texts = {LoginFailure(kind, status=500, count=5, minutes=3, address="https://x") for kind in kinds}
            self.assertEqual(len(texts), len(kinds))
            self.assertFalse([text for text in texts if "{" in text])

    def test_typed_addresses(self):
        for typed, expected in {
            " https://clip.example.com/ ": "https://clip.example.com",
            "https://clip.example.com/login": "https://clip.example.com",
            "clip.example.com": "https://clip.example.com",
            "clip.example.com/app/": "https://clip.example.com/app",
            "192.168.1.50:8080": "http://192.168.1.50:8080",
            "localhost:8080": "http://localhost:8080",
            "nas.local:8080": "http://nas.local:8080",
            "may-chu:8080": "http://may-chu:8080",
            "[::1]:8080": "http://[::1]:8080",
            "8.8.8.8": "https://8.8.8.8",
            "https://clip.example.com/login?error": "https://clip.example.com",
            "https://clip.example.com/app/login/?expired#top": "https://clip.example.com/app",
            "clip.example.com/login;jsessionid=A1?x=/login": "https://clip.example.com",
            "https://clip.example.com/?next=/login": "https://clip.example.com",
            "[::1]": "http://[::1]",
            "::1": "http://[::1]",
            "[fd00::5]/login": "http://[fd00::5]",
            "[2606:4700::1111]": "https://[2606:4700::1111]",
            "[2606:4700::1111]:8443/login": "https://[2606:4700::1111]:8443",
            "2606:4700::1111": "https://[2606:4700::1111]",
            "NAS.LOCAL:8080": "http://NAS.LOCAL:8080",
            "": "",
        }.items():
            self.assertEqual(normalize_server_url(typed), expected)


if __name__ == "__main__":
    unittest.main()
