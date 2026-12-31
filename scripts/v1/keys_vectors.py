"""Writes docs/v1/keys_vectors.json, the numbers every app, the page and the server must agree on.

The calculations are in ClipCascade_Desktop/src/tests/keys_reference.py, which follows docs/v1/KEYS.md on its own,
so that a mistake in an app shows. Needs pycryptodome:

    python scripts/v1/keys_vectors.py            # writes the file
    python scripts/v1/keys_vectors.py --check    # fails when the file says something else
"""
import hashlib
import json
import pathlib
import sys
import unicodedata

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ClipCascade_Desktop" / "src" / "tests"))

import keys_reference as ref  # noqa: E402
from keys_reference import b64u  # noqa: E402
from Crypto.PublicKey import ECC  # noqa: E402

TARGET = ROOT / "docs" / "v1" / "keys_vectors.json"
NFC, NFD = (lambda text: unicodedata.normalize("NFC", text)), (lambda text: unicodedata.normalize("NFD", text))


def run(start, length):
    return bytes((start + step) % 256 for step in range(length))


def content(kind, files, data):
    head = ref.compact({"type": kind, "files": files})
    return b"CCB1" + len(head).to_bytes(4, "big") + head + data


def changed(data, place):
    return data[:place] + bytes([data[place] ^ 1]) + data[place + 1:]


ACCOUNT_KEY, OTHER_KEY = run(100, 32), run(150, 32)
KID = ref.key_id(ACCOUNT_KEY)
PHONE, COMPUTER, TABLET = run(1, 16), run(33, 16), run(65, 16)
EARLIER = run(200, 16)  # What the computer was called before it connected anew.
SALT = run(0, 16)


def passwords():
    for name, password, rounds in (
        ("plain letters", "correct horse battery staple", 1_000_000),
        ("Vietnamese, letters and marks in one", NFC("mật khẩu Của Lan"), 1_000_000),
        ("the same, letters and marks apart", NFD("mật khẩu Của Lan"), 1_000_000),
        ("longer than one block of SHA-256, spaces at the ends stay", " " + NFC("dài quá 64 byte ") * 6, 1_000_000),
        ("a picture outside the first plane, the most rounds", NFC("khóa của Lan \U0001F511"), 2_000_000),
    ):
        stretched = ref.stretch(password, SALT, rounds)
        yield {"name": name, "password": password, "salt": b64u(SALT), "rounds": rounds,
               "stretched": b64u(stretched), "proof": ref.proof(stretched),
               "nonce": b64u(run(7, 12)), "wrapped": b64u(ref.wrap(stretched, ACCOUNT_KEY, run(7, 12)))}


def bad_boxes():
    """Boxes that must not give a key, for the first password."""
    stretched = ref.stretch("correct horse battery staple", SALT, 1_000_000)
    good = ref.wrap(stretched, ACCOUNT_KEY, run(7, 12))
    other = ref.key_id(OTHER_KEY)
    for name, kid, wrapped in (
        ("a keyId that the box was not made with", other, good),
        ("a keyId that the key inside does not have", other, ref.wrap(stretched, ACCOUNT_KEY, run(7, 12), kid=other)),
        ("changed on the way", KID, changed(good, 20)),
        ("the end is missing", KID, good[:-1]),
        ("another password", KID, ref.wrap(ref.stretch("another password", SALT, 1_000_000), ACCOUNT_KEY, run(7, 12))),
    ):
        yield {"name": name, "keyId": b64u(kid), "wrapped": b64u(wrapped)}


REFUSED_SETTINGS = [
    {"name": "too few rounds", "salt": b64u(SALT), "rounds": 999_999},
    {"name": "too many rounds", "salt": b64u(SALT), "rounds": 2_000_001},
    {"name": "a word in place of a number", "salt": b64u(SALT), "rounds": "1000000"},
    {"name": "no whole number", "salt": b64u(SALT), "rounds": 1_000_000.5},
    {"name": "yes", "salt": b64u(SALT), "rounds": True},
    {"name": "no rounds", "salt": b64u(SALT), "rounds": None},
    {"name": "a shorter salt", "salt": b64u(run(0, 15)), "rounds": 1_000_000},
    {"name": "a longer salt", "salt": b64u(run(0, 17)), "rounds": 1_000_000},
    {"name": "bits left over at the end", "salt": b64u(SALT)[:-1] + "x", "rounds": 1_000_000},
    {"name": "with padding", "salt": b64u(SALT) + "==", "rounds": 1_000_000},
    {"name": "the other base64", "salt": "++++++++++++++++++++/w", "rounds": 1_000_000},
    {"name": "no salt", "salt": None, "rounds": 1_000_000},
]


def new_passwords():
    for password, refused, warned in (
        ("ten letter", None, False), ("nine sign", "short", False), ("", "short", True),
        (NFD("mật khẩu ơ"), None, True), (NFD("mật khẩu"), "short", True), ("\U0001F511" * 9, "short", True), ("\U0001F511" * 10, None, True),
        ("MatKhau123456", "common", False), ("matkhau123456 ", None, True), (NFC("Mậtkhẩu123"), "common", True),
        ("1234567890", "common", False), ("a" * 200 + "b", "long", False), ("b" * 100 + "c" * 100, None, False),
        ("k7mvq2xw9thc4npz", None, False), ("tab\tin the middle", None, True), ("half a pair \ud83d", "characters", True),
    ):
        yield {"password": password, "refused": refused, "warned": warned}


def server_only():
    proof = ref.proof(ref.stretch("correct horse battery staple", SALT, 1_000_000))
    wrapped = ref.wrap(ref.stretch("correct horse battery staple", SALT, 1_000_000), ACCOUNT_KEY, run(7, 12))
    salt = run(210, 16)
    text = ref.bcrypt_string(proof, salt)
    return {
        "madeUpSalts": [{"serverSecret": b64u(run(9, 32)), "username": name, "salt": b64u(ref.made_up_salt(run(9, 32), name))}
                        for name in ("lan", "Lan", NFC("lan.nguyễn"))],
        "boxAtRest": {"proof": proof, "boxSalt": text[:29], "bcrypt": text, "key": b64u(ref.box_at_rest_key(proof, salt)),
                      "nonce": b64u(run(77, 12)), "keyId": b64u(KID), "wrapped": b64u(wrapped),
                      "stored": b64u(ref.store_box(proof, salt, run(77, 12), KID, wrapped))},
    }


def link_v2():
    secret = run(0, 32)

    def key_from(word):
        return ECC.construct(curve="P-256", d=int.from_bytes(hashlib.sha256(word).digest(), "big"))

    def private(key):
        return {"d": b64u(int(key.d).to_bytes(32, "big")), "publicKey": b64u(ref.public_bytes(key))}

    phone, computer, stranger = (key_from(b"keys vectors: " + who) for who in (b"phone", b"computer", b"stranger"))
    # A key whose agreed number begins with zeros: some libraries leave them out.
    count = 0
    while ref.agree(short := key_from(b"keys vectors: short %d" % count), ref.public_bytes(phone))[0]:
        count += 1
    plain = ref.compact({"v": 2, "username": NFC("lan.nguyễn"), "key": b64u(ACCOUNT_KEY), "keyId": b64u(KID)})
    nonce = run(60, 12)

    def box(own, theirs=phone, info="clipcascade link box v2", aad=None, text=plain):
        shared = ref.agree(own, ref.public_bytes(theirs))
        key = ref.hkdf(shared + secret, info)
        return b64u(ref.seal(key, nonce, aad or ref.link_box_aad(ref.public_bytes(phone), ref.public_bytes(own)), text))

    def case(name, own):
        shared = ref.agree(own, ref.public_bytes(phone))
        return {"name": name, "computer": private(own), "shared": b64u(shared), "boxKey": b64u(ref.link_box_key(shared, secret)),
                "nonce": b64u(nonce), "plain": plain.decode(), "box": box(own)}

    other = ref.compact({"v": 2, "username": "lan", "key": b64u(OTHER_KEY), "keyId": b64u(KID)})
    public = b64u(ref.public_bytes(computer))
    return {
        "about": "The phone has read secret in the code. It must open every box in good and none in bad.",
        "secret": b64u(secret), "claimKey": b64u(ref.hkdf(secret, "clipcascade link claim v1")),
        "verifier": b64u(hashlib.sha256(ref.hkdf(secret, "clipcascade link claim v1")).digest()),
        "phone": private(phone),
        "good": [case("a box", computer), case("a shared number that begins with zeros", short)],
        "bad": [
            {"name": "made for another phone", "publicKey": public, "box": box(computer, stranger)},
            {"name": "another public key than the one it was made with", "publicKey": b64u(ref.public_bytes(stranger)), "box": box(computer)},
            {"name": "changed on the way", "publicKey": public, "box": b64u(changed(ref.unb64u(box(computer), 28 + len(plain)), 30))},
            {"name": "without the names of the keys", "publicKey": public, "box": box(computer, aad=b"clipcascade link v2")},
            {"name": "a key that does not have this keyId", "publicKey": public, "box": box(computer, text=other)},
            {"name": "a public key that is not on the curve", "publicKey": b64u(changed(ref.public_bytes(computer), 64)), "box": box(computer)},
            {"name": "a public key in its short form", "publicKey": b64u(b"\x02" + ref.public_bytes(computer)[1:33]), "box": box(computer)},
        ],
    }


def packets():
    text = content("text", None, NFC("Xin chào\n\ttừ điện thoại").encode())
    files = content("files", [["a b.txt", 3], [NFC("ảnh.png"), 2]], b"abc\x00\x01")
    offer = b'{"op":"cancel","transfer":"6f9619ff-8b86-4d11-b42d-00c04fc964ff","reason":"user"}'

    def good(name, kind, number, receivers, plain, nonce):
        return {"name": name, "kind": kind, "number": number, "sender": b64u(PHONE),
                "receivers": [b64u(one) for one in receivers], "nonce": b64u(nonce), "plain": b64u(plain),
                "sealed": b64u(ref.seal_packet(ACCOUNT_KEY, kind, PHONE, number, receivers, nonce, plain))}

    def pack(kind="text", sender=PHONE, number=6, receivers=(COMPUTER,), key=ACCOUNT_KEY, **more):
        return ref.seal_packet(key, kind, sender, number, list(receivers), run(50, 12), text, **more)

    def bad(name, why, sealed, kind="text", last=5):
        return {"name": name, "why": why, "as": kind, "last": last, "sealed": b64u(sealed)}

    many = [bytes([1]) + number.to_bytes(15, "big") for number in range(255)] + [COMPUTER]
    first = pack(receivers=[TABLET, COMPUTER])
    front = ref.packet_front(KID, 1, PHONE, 6, [COMPUTER])
    return {
        "good": [
            good("a text for two devices", "text", 6, [TABLET, COMPUTER], text, run(50, 12)),
            good("an empty text", "text", 7, [COMPUTER], content("text", None, b""), run(40, 12)),
            good("files, the largest number JavaScript counts exactly", "files", 2 ** 53 - 1, [COMPUTER], files, run(80, 12)),
            good("a message about files", "signal", 1, [COMPUTER], offer, run(90, 12)),
            good("for as many devices as there can be", "text", 2, many, text, run(20, 12)),
        ],
        # Received by "receiver", which has already accepted number `last` from this sender.
        "receiver": b64u(COMPUTER),
        "bad": [
            bad("the same packet again", "old", first, last=6),
            bad("an older packet after a newer one", "old", first, last=9),
            bad("from before this device connected anew", "notForUs", pack(receivers=[TABLET, EARLIER])),
            bad("the device's own packet", "own", pack(sender=COMPUTER)),
            bad("a text shown as an image", "kind", first, kind="image"),
            bad("a kind that nobody knows", "kind", pack(kind=7)),
            bad("the kind changed on the way", "changed", first[:1] + b"\x02" + first[2:], kind="image"),
            bad("another key", "otherKey", pack(key=OTHER_KEY)),
            bad("another key that claims to be ours", "changed", pack(key=OTHER_KEY, kid=KID)),
            bad("the number raised on the way", "changed", changed(first, 33)),
            bad("a receiver changed on the way", "changed", changed(first, 40)),
            bad("the content changed on the way", "changed", changed(first, len(first) - 20)),
            bad("the end is missing", "changed", first[:-1]),
            bad("shorter than its own list", "form", first[:60]),
            bad("nothing behind the list", "form", front),
            bad("too short for a nonce and a tag", "form", front + bytes(27)),
            bad("empty", "form", b""),
            bad("for nobody", "form", pack(receivers=[])),
            bad("for more devices than there can be", "form", pack(receivers=many + [TABLET])),
            bad("number 0", "form", pack(number=0), last=0),
            bad("a number that JavaScript does not count exactly", "form", pack(number=2 ** 53)),
            bad("a number with its highest bit set", "form", pack(number=2 ** 63 + 6)),
            bad("a later version", "form", bytes([3]) + first[1:]),
        ],
    }


def build():
    return {
        "about": "Made by scripts/v1/keys_vectors.py from docs/v1/KEYS.md. Test values, nobody's keys.",
        "accountKey": b64u(ACCOUNT_KEY), "keyId": b64u(KID),
        "sealedKey": b64u(ref.hkdf(ACCOUNT_KEY, "clipcascade v2 sealed")),
        "passwords": list(passwords()), "badBoxes": list(bad_boxes()), "refusedSettings": REFUSED_SETTINGS,
        "newPasswords": list(new_passwords()),
        "generated": {"alphabet": ref.ALPHABET, "cases": [
            {"random": b64u(data), "password": ref.generate_password(iter_bytes(data))}
            for data in (run(0, 16), run(100, 16), bytes([255, 248, 247, 0]) * 8)]},
        "server": server_only(), "link": link_v2(), **packets(),
    }


def iter_bytes(data):
    left = iter(data)
    return lambda count: bytes(next(left) for _ in range(count))


def main():
    # Half a surrogate pair cannot be written as UTF-8, so everything outside ASCII is written as \\u….
    text = json.dumps(build(), indent=2) + "\n"
    if "--check" in sys.argv[1:]:
        if TARGET.read_text(encoding="utf-8") != text:
            sys.exit(f"{TARGET} is not what this script makes")
        print("The file is up to date.")
    else:
        TARGET.write_text(text, encoding="utf-8")
        print(f"Wrote {TARGET}")


if __name__ == "__main__":
    main()
