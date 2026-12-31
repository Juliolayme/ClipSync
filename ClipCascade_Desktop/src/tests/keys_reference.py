"""The calculations of docs/v1/KEYS.md and of content v 2 of docs/v1/LINK.md, written from the text alone.

scripts/v1/keys_vectors.py makes docs/v1/keys_vectors.json with it, and fake_key_server.py answers with it.
The apps must not use it: they are checked against its numbers. Needs pycryptodome.
"""
import base64
import hashlib
import hmac
import json
import pathlib
import re
import struct
import unicodedata

from Crypto.Cipher import AES
from Crypto.Protocol.KDF import bcrypt
from Crypto.PublicKey import ECC

ROUNDS = 1_000_000  # For new passwords.
FEWEST_ROUNDS, MOST_ROUNDS = 1_000_000, 2_000_000
KINDS = {"text": 1, "image": 2, "files": 3, "signal": 16}
MOST_RECEIVERS = 256
MOST_NUMBER = 2 ** 53 - 1
ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"  # Without i, l, o, 0 and 1.
COMMON_PASSWORDS = pathlib.Path(__file__).resolve().parents[3] / "docs" / "v1" / "common_passwords.txt"


# Encodings -------------------------------------------------------------------

def b64u(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def unb64u(text, length):
    """Exactly this many bytes, written in the one right way. Raises ValueError."""
    if not isinstance(text, str) or not re.fullmatch("[A-Za-z0-9_-]+", text):
        raise ValueError("not base64url")
    data = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    if len(data) != length or b64u(data) != text:
        raise ValueError("another length, or bits left over")
    return data


def hkdf(material, info):
    """RFC 5869 with SHA-256, no salt, 32 bytes."""
    secret = hmac.new(bytes(32), material, hashlib.sha256).digest()
    return hmac.new(secret, info.encode() + b"\x01", hashlib.sha256).digest()


def seal(key, nonce, aad, plain):
    """nonce | ciphertext | tag"""
    cipher = AES.new(key, AES.MODE_GCM, nonce=nonce)
    cipher.update(aad)
    return nonce + b"".join(cipher.encrypt_and_digest(plain))


def unseal(key, aad, sealed):
    """Raises ValueError when it was changed or made with another key."""
    cipher = AES.new(key, AES.MODE_GCM, nonce=sealed[:12])
    cipher.update(aad)
    return cipher.decrypt_and_verify(sealed[12:-16], sealed[-16:])


# Passwords and the account's key (KEYS.md, section 3) ------------------------------

def fast_form(password):
    """What a v 1 account sends. Not normalised."""
    return hashlib.sha3_512(password.encode()).hexdigest()


def check_settings(salt, rounds):
    """The salt as bytes. Raises ValueError for settings that an app must refuse."""
    if type(rounds) is not int or not FEWEST_ROUNDS <= rounds <= MOST_ROUNDS:
        raise ValueError("rounds")
    return unb64u(salt, 16)


def stretch(password, salt, rounds):
    """M"""
    return hashlib.pbkdf2_hmac("sha256", unicodedata.normalize("NFC", password).encode(), salt, rounds, 32)


def proof(stretched):
    return "v2." + b64u(hkdf(stretched, "clipcascade v2 sign-in"))


def key_id(account_key):
    return hkdf(account_key, "clipcascade v2 key id")[:8]


def wrap(stretched, account_key, nonce, kid=None):
    return seal(hkdf(stretched, "clipcascade v2 open"), nonce,
                b"clipcascade account key v2" + (kid or key_id(account_key)), account_key)


def unwrap(stretched, kid, wrapped):
    """K. Raises ValueError also when K does not belong to this keyId."""
    account_key = unseal(hkdf(stretched, "clipcascade v2 open"), b"clipcascade account key v2" + kid, wrapped)
    if key_id(account_key) != kid:
        raise ValueError("another key")
    return account_key


def check_new_password(password):
    """None, or why it is refused: characters, short, long, common."""
    try:
        password.encode()
    except UnicodeEncodeError:  # Half a surrogate pair.
        return "characters"
    normal = unicodedata.normalize("NFC", password)
    if len(normal) < 10:
        return "short"
    if len(normal) > 200:
        return "long"
    small = "".join(chr(ord(letter) + 32) if "A" <= letter <= "Z" else letter for letter in normal)
    return "common" if small in COMMON_PASSWORDS.read_text(encoding="utf-8").split("\n") else None


def warns(password):
    """Whether to say that it is easy to mistype on another device."""
    return not re.fullmatch("[!-~]([ -~]*[!-~])?", password)


def generate_password(random_bytes):
    """16 letters and digits. random_bytes(n) answers n random bytes."""
    password = ""
    while len(password) < 16:
        value = random_bytes(1)[0]
        if value < 8 * len(ALPHABET):
            password += ALPHABET[value % len(ALPHABET)]
    return password


# What only the server does (section 4) ---------------------------------------------

def made_up_salt(server_secret, username):
    return hmac.new(server_secret, username.encode(), hashlib.sha256).digest()[:16]


def bcrypt_string(password, salt, cost=12):
    """As every library writes it, in version 2b."""
    return "$2b" + bcrypt(password.encode(), cost, salt).decode()[3:]


def box_at_rest_key(proof_text, salt, cost=12):
    return hkdf(bcrypt_string(proof_text, salt, cost).encode(), "clipcascade v2 box at rest")


def store_box(proof_text, salt, nonce, kid, wrapped, cost=12):
    return seal(box_at_rest_key(proof_text, salt, cost), nonce, b"clipcascade v2 box at rest" + kid, wrapped)


def load_box(proof_text, salt, kid, stored, cost=12):
    return unseal(box_at_rest_key(proof_text, salt, cost), b"clipcascade v2 box at rest" + kid, stored)


# Packets (section 5) ---------------------------------------------------------------

def packet_front(kid, kind, sender, number, receivers):
    return (bytes([2, kind]) + kid + sender + struct.pack(">QH", number, len(receivers)) + b"".join(receivers))


def seal_packet(account_key, kind, sender, number, receivers, nonce, plain, kid=None):
    front = packet_front(kid or key_id(account_key), KINDS.get(kind, kind), sender, number, receivers)
    return front + seal(hkdf(account_key, "clipcascade v2 sealed"), nonce, b"clipcascade sealed v2" + front, plain)


def open_packet(account_key, packet, kind, own_name, last):
    """(content, sender, number), or ("dropped", why). last: the last number accepted of each sender."""
    if len(packet) < 36 or packet[0] != 2:
        return "dropped", "form"
    number, count = struct.unpack(">QH", packet[26:36])
    front = 36 + 16 * count
    if not 1 <= count <= MOST_RECEIVERS or not 1 <= number <= MOST_NUMBER or len(packet) < front + 28:
        return "dropped", "form"
    if packet[1] != KINDS[kind]:
        return "dropped", "kind"
    if packet[2:10] != key_id(account_key):
        return "dropped", "otherKey"
    sender = packet[10:26]
    if sender == own_name:
        return "dropped", "own"
    if own_name not in [packet[at:at + 16] for at in range(36, front, 16)]:
        return "dropped", "notForUs"
    if number <= last.get(sender, 0):
        return "dropped", "old"
    try:
        content = unseal(hkdf(account_key, "clipcascade v2 sealed"), b"clipcascade sealed v2" + packet[:front], packet[front:])
    except ValueError:
        return "dropped", "changed"
    return content, sender, number


# The box of a scanned code, content v 2 (LINK.md) ------------------------------------

def public_bytes(key):
    return b"\x04" + b"".join(int(value).to_bytes(32, "big") for value in key.pointQ.xy)


def public_key(data):
    """Raises ValueError for anything that is not a point of P-256."""
    if len(data) != 65 or data[0] != 4:
        raise ValueError("not a public key")
    if not any(data[1:]):  # Some libraries, this one too, take it for the point at infinity.
        raise ValueError("not a public key")
    return ECC.construct(curve="P-256", point_x=int.from_bytes(data[1:33], "big"), point_y=int.from_bytes(data[33:], "big"))


def agree(own, theirs):
    """The x-coordinate that both arrive at."""
    return int((public_key(theirs).pointQ * own.d).x).to_bytes(32, "big")


def link_box_key(shared, secret):
    return hkdf(shared + secret, "clipcascade link box v2")


def link_box_aad(phone_public, computer_public):
    return b"clipcascade link v2" + phone_public + computer_public


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
