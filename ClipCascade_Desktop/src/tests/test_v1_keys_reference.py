"""docs/v1/keys_vectors.json against keys_reference.py, so that the text, the numbers and the fake server agree."""
import base64
import json
import pathlib
import subprocess
import sys

import pytest

import keys_reference as ref
from keys_reference import unb64u

ROOT = pathlib.Path(__file__).resolve().parents[3]
VECTORS = json.loads((ROOT / "docs" / "v1" / "keys_vectors.json").read_text(encoding="utf-8"))


def data(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


KEY, KID = data(VECTORS["accountKey"]), data(VECTORS["keyId"])


@pytest.mark.parametrize("script", ["keys_vectors.py", "common_passwords.py"])
def test_the_files_are_what_the_scripts_make(script):
    subprocess.run([sys.executable, str(ROOT / "scripts" / "v1" / script), "--check"], check=True)


def test_passwords_and_boxes():
    for one in VECTORS["passwords"]:
        stretched = ref.stretch(one["password"], ref.check_settings(one["salt"], one["rounds"]), one["rounds"])
        assert ref.b64u(stretched) == one["stretched"] and ref.proof(stretched) == one["proof"]
        assert ref.unwrap(stretched, KID, unb64u(one["wrapped"], 60)) == KEY
    first = data(VECTORS["passwords"][0]["stretched"])
    for one in VECTORS["badBoxes"]:
        with pytest.raises(ValueError):
            ref.unwrap(first, data(one["keyId"]), data(one["wrapped"]))


def test_settings_that_are_refused():
    for one in VECTORS["refusedSettings"]:
        with pytest.raises(ValueError):
            ref.check_settings(one["salt"], one["rounds"])


def test_new_passwords():
    for one in VECTORS["newPasswords"]:
        assert ref.check_new_password(one["password"]) == one["refused"], one
        assert ref.warns(one["password"]) == one["warned"], one
    for one in VECTORS["generated"]["cases"]:
        random = iter(data(one["random"]))
        assert ref.generate_password(lambda count: bytes([next(random)])) == one["password"]


def test_packets():
    own = data(VECTORS["receiver"])
    for one in VECTORS["good"]:
        opened = ref.open_packet(KEY, data(one["sealed"]), one["kind"], own, {})
        assert opened == (data(one["plain"]), data(one["sender"]), one["number"])
    for one in VECTORS["bad"]:
        packet = data(one["sealed"])
        assert ref.open_packet(KEY, packet, one["as"], own, {packet[10:26]: one["last"]}) == ("dropped", one["why"]), one["name"]


def test_what_the_server_does():
    server = VECTORS["server"]
    for one in server["madeUpSalts"]:
        assert ref.b64u(ref.made_up_salt(data(one["serverSecret"]), one["username"])) == one["salt"]
    box = server["boxAtRest"]
    salt = base64.b64decode(box["boxSalt"][7:].translate(str.maketrans(
        "./ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789",
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/")) + "==")
    assert ref.bcrypt_string(box["proof"], salt) == box["bcrypt"]
    assert ref.load_box(box["proof"], salt, data(box["keyId"]), data(box["stored"])) == data(box["wrapped"])


def test_the_box_of_a_scanned_code():
    from Crypto.PublicKey import ECC
    link = VECTORS["link"]
    secret, phone_public = data(link["secret"]), data(link["phone"]["publicKey"])
    phone = ECC.construct(curve="P-256", d=int.from_bytes(data(link["phone"]["d"]), "big"))

    def opened(public, box):
        key = ref.link_box_key(ref.agree(phone, public), secret)
        plain = ref.unseal(key, ref.link_box_aad(phone_public, public), box).decode()
        content = json.loads(plain)
        if ref.b64u(ref.key_id(data(content["key"]))) != content["keyId"]:
            raise ValueError("another key")
        return plain

    for one in link["good"]:
        assert opened(data(one["computer"]["publicKey"]), data(one["box"])) == one["plain"]
        assert ref.b64u(ref.agree(phone, data(one["computer"]["publicKey"]))) == one["shared"]
    for one in link["bad"]:
        with pytest.raises(ValueError):
            opened(data(one["publicKey"]), data(one["box"]))
