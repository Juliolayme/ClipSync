"""fake_key_server.py says what docs/v1/KEYS.md, section 4, says. AccountKeyTests.java goes through the same with the real server."""
import re
import secrets

import pytest

requests = pytest.importorskip("requests")

import keys_reference as ref
from fake_key_server import FakeKeyServer

OLD, NEW = "mat khau cu", "mat khau moi 1"
SALT = ref.b64u(bytes(range(16)))
PROOF = ref.proof(ref.stretch(NEW, bytes(range(16)), ref.ROUNDS))


@pytest.fixture
def server():
    fake = FakeKeyServer().start()
    fake.add("lan", OLD)
    yield fake
    fake.stop()


class App:
    def __init__(self, server):
        self.server, self.web = server, requests.Session()
        self.web.trust_env = False

    def get(self, path):
        return self.web.get(self.server.url + path, allow_redirects=False, timeout=10)

    def sign_in(self, username, password):
        token = re.search('name="_csrf" value="([^"]+)"', self.get("/login").text)[1]
        answer = self.web.post(self.server.url + "/login", allow_redirects=False, timeout=10,
                               data={"_csrf": token, "username": username, "password": password})
        return answer.headers["Location"].removeprefix(self.server.url)

    def send(self, path, body, method="POST"):
        found = self.get("/csrf-token")
        token = found.json()["token"] if found.status_code == 200 else "none"
        return self.web.request(method, self.server.url + path, json=body, headers={"X-CSRF-TOKEN": token},
                                allow_redirects=False, timeout=30)


def app(server, username="lan", password=None):
    one = App(server)
    assert one.sign_in(username, password or ref.fast_form(OLD)) == "/"
    return one


def move(**more):
    key = secrets.token_bytes(32)
    stretched = ref.stretch(NEW, bytes(range(16)), ref.ROUNDS)
    return {"currentPassword": ref.fast_form(OLD), "salt": SALT, "rounds": ref.ROUNDS, "proof": PROOF,
            "keyId": ref.b64u(ref.key_id(key)), "wrapped": ref.b64u(ref.wrap(stretched, key, secrets.token_bytes(12))), **more}


def reason(answer):
    return answer.status_code, answer.json()["reason"]


def test_moving_an_account(server):
    first, second = app(server), app(server)
    assert first.get("/sign-in-parameters?username=lan").json() == {"v": 1}
    assert first.get("/account-protection").json() == {"v": 1, "keyId": None}
    assert reason(first.send("/account-key/open", {"proof": PROOF})) == (409, "notMoved")
    body = move()
    assert first.send("/account-key/move", body).status_code == 204
    assert first.get("/account-protection").json() == {"v": 2, "keyId": body["keyId"]}
    assert second.get("/account-protection").headers["Location"].endswith("/login")
    assert reason(first.send("/account-key/move", move())) == (409, "moved")
    assert first.get("/sign-in-parameters?username= lan ").json() == {"v": 2, "salt": SALT, "rounds": ref.ROUNDS}

    third = App(server)
    for _ in range(server.lock_after + 1):  # An older app that is asked again and again.
        assert third.sign_in("lan", ref.fast_form(NEW)) == "/login?error"
    assert third.sign_in("lan", PROOF) == "/"
    opened = third.send("/account-key/open", {"proof": PROOF}).json()
    assert opened == {"keyId": body["keyId"], "wrapped": body["wrapped"]}


def test_what_move_refuses(server):
    one = app(server)
    for change in ({"rounds": 999_999}, {"rounds": "1000000"}, {"salt": SALT + "=="}, {"proof": "v2.short"}, {"wrapped": "AAAA"},
                   {"keyId": None}, {"currentPassword": "v2." + PROOF}):
        assert reason(one.send("/account-key/move", move(**change))) == (400, "badSettings"), change
    assert reason(one.send("/account-key/move", move(currentPassword=ref.fast_form("no")))) == (403, "wrongPassword")
    assert not server.has_moved("lan")


def test_a_new_password_takes_the_key_away(server):
    server.add("minh", OLD, v=2)
    account = server.accounts["minh"]
    old = account["password"]
    one, two = app(server, "minh", old), app(server, "minh", old)
    assert one.send("/account-key/open", {"proof": old}).json() == {"keyId": None, "wrapped": None}
    key = {name: move()[name] for name in ("keyId", "wrapped")}
    assert one.send("/account-key", {"proof": old, "replaces": None, **key}).status_code == 204
    assert reason(two.send("/account-key", {"proof": old, "replaces": None, **key})) == (409, "replaced")
    assert two.get("/account-protection").status_code == 200, "the first key ends nobody's session"
    assert two.send("/account-key", {"proof": old, "replaces": key["keyId"], **key}).status_code == 204
    assert one.get("/account-protection").status_code == 302

    change = {"currentPassword": old, "salt": SALT, "rounds": ref.ROUNDS, "newPassword": PROOF}
    assert reason(two.send("/update-password", {"currentPassword": old, "newPassword": PROOF}, "PUT")) == (400, "reloadPage")
    assert two.send("/update-password", change, "PUT").text == "Password updated successfully"
    assert two.get("/whoami").status_code == 302
    assert app(server, "minh", PROOF).get("/account-protection").json() == {"v": 2, "keyId": None}
    assert reason(app(server).send("/update-password", change, "PUT")) == (409, "notMoved")


def test_wrong_proofs_count_for_each_login(server):
    server.add("minh", OLD, v=2)
    right, now = server.accounts["minh"]["password"], [0.0]
    server.now = lambda: now[0]
    lost, own = app(server, "minh", right), app(server, "minh", right)
    for _ in range(4):
        assert reason(lost.send("/account-key/open", {"proof": PROOF})) == (403, "wrongPassword")
    answer = lost.send("/account-key/open", {"proof": PROOF})
    assert answer.json() == {"reason": "wait", "minutes": 15} and answer.headers["Retry-After"] == "900"
    assert reason(lost.send("/account-key/open", {"proof": right})) == (429, "wait")
    by_code = App(server)
    by_code.web.cookies.set("JSESSIONID", server.sign_in("minh", made_by=lost.web.cookies["JSESSIONID"]))
    assert reason(by_code.send("/account-key/open", {"proof": right})) == (429, "wait")
    assert own.send("/account-key/open", {"proof": right}).status_code == 200
    now[0] = 15 * 60
    assert lost.send("/account-key/open", {"proof": right}).status_code == 200


def test_names_that_do_not_exist_look_like_moved_ones(server):
    one = App(server)
    made_up = one.get("/sign-in-parameters?username=nobody").json()
    assert made_up == one.get("/sign-in-parameters?username=nobody").json()
    assert ref.check_settings(made_up["salt"], made_up["rounds"]) and made_up["v"] == 2
    assert made_up != one.get("/sign-in-parameters?username=Nobody").json()
    assert not one.web.cookies
    server.asks_a_minute = 3
    assert reason(one.get("/sign-in-parameters?username=nobody")) == (429, "wait")


def test_an_older_server(server):
    server.older = "redirect"
    one = App(server)
    assert one.get("/sign-in-parameters?username=lan").headers["Location"] == server.url + "/login"
    one = app(server)
    assert one.get("/account-protection").headers["Location"] == server.url + "/login"
    assert one.get("/server-mode").status_code == 200
    server.older = "missing"
    assert one.get("/account-protection").status_code == 404
    assert one.send("/account-key/move", move()).status_code == 404


def test_answers_that_go_wrong(server):
    one = app(server)
    server.loses.add("/account-key/move")
    with pytest.raises(requests.ConnectionError):
        one.send("/account-key/move", move())
    assert one.get("/sign-in-parameters?username=lan").json()["salt"] == SALT, "it did the work"
    server.broken["/sign-in-parameters"] = 502
    assert one.get("/sign-in-parameters?username=lan").status_code == 502
    server.end_sessions("lan")
    ended = one.send("/account-key/open", {"proof": PROOF})
    assert ended.status_code == 403 and "reason" not in ended.json()
    server.moves_to = "http://hotel.example"
    assert one.get("/sign-in-parameters?username=lan").headers["Location"].startswith("http://hotel.example/")
