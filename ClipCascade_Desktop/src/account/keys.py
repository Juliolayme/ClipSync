"""The account's own key and the passwords that open it (docs/v1/KEYS.md, section 3).

Checked against docs/v1/keys_vectors.json. stretch() takes about half a second on a computer, so never call it
on the thread of a window.
"""
import base64
import hashlib
import re
import unicodedata

from Crypto.Cipher import AES
from Crypto.Random import get_random_bytes

from account.common_passwords import COMMON
from files.crypto import derive_key

ROUNDS = 1_000_000  # For new passwords.
FEWEST_ROUNDS, MOST_ROUNDS = 1_000_000, 2_000_000
KEY_BYTES, SALT_BYTES, KEY_ID_BYTES = 32, 16, 8
NONCE_BYTES, TAG_BYTES = 12, 16
WRAPPED_BYTES = NONCE_BYTES + KEY_BYTES + TAG_BYTES
SHORTEST, LONGEST = 10, 200
ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"  # Without i, l, o, 0 and 1.
GENERATED_LENGTH = 16
_SMALL = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def b64u(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def unb64u(text, length=None):
    """Exactly this many bytes, or any number, written in the one right way. Raises ValueError."""
    if not isinstance(text, str) or not re.fullmatch("[A-Za-z0-9_-]+", text):
        raise ValueError("Not base64url")
    data = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    if length not in (None, len(data)) or b64u(data) != text:
        raise ValueError("Another length, or bits left over")
    return data


def seal(key, nonce, aad, plain):
    """nonce | ciphertext | tag"""
    cipher = AES.new(key, AES.MODE_GCM, nonce=nonce)
    cipher.update(aad)
    return nonce + b"".join(cipher.encrypt_and_digest(plain))


def unseal(key, aad, sealed):
    """Raises ValueError when it was changed or made with another key."""
    if len(sealed) < NONCE_BYTES + TAG_BYTES:
        raise ValueError("Too short")
    sealed = memoryview(sealed)
    cipher = AES.new(key, AES.MODE_GCM, nonce=bytes(sealed[:NONCE_BYTES]))
    cipher.update(aad)
    return cipher.decrypt_and_verify(sealed[NONCE_BYTES:-TAG_BYTES], sealed[-TAG_BYTES:])


# The key and its box ----------------------------------------------------------------

def new_key():
    return get_random_bytes(KEY_BYTES)


def new_salt():
    return get_random_bytes(SALT_BYTES)


def key_id(account_key):
    """The public name of a key, as it is compared and sent."""
    return b64u(derive_key(account_key, b"", b"clipcascade v2 key id")[:KEY_ID_BYTES])


def check_settings(salt, rounds):
    """The salt as bytes. Raises ValueError for what a server must not ask for."""
    if type(rounds) is not int or not FEWEST_ROUNDS <= rounds <= MOST_ROUNDS:
        raise ValueError("Rounds that are not accepted")
    return unb64u(salt, SALT_BYTES)


def stretch(password, salt, rounds):
    """What the password is worth: the sign-in and the opener of the box come from it. Slow on purpose."""
    return hashlib.pbkdf2_hmac("sha256", unicodedata.normalize("NFC", password).encode("utf-8"), salt, rounds, 32)


def proof(stretched):
    """What goes to the server in place of the password."""
    return "v2." + b64u(derive_key(stretched, b"", b"clipcascade v2 sign-in"))


def _opener(stretched):
    return derive_key(stretched, b"", b"clipcascade v2 open")


def _box_aad(kid):
    return b"clipcascade account key v2" + unb64u(kid, KEY_ID_BYTES)


def wrap(stretched, account_key, nonce=None):
    """The box that the server keeps."""
    return b64u(seal(_opener(stretched), nonce or get_random_bytes(NONCE_BYTES), _box_aad(key_id(account_key)), account_key))


def unwrap(stretched, kid, wrapped):
    """The key. Raises ValueError when the box does not open or holds another key than it says."""
    account_key = unseal(_opener(stretched), _box_aad(kid), unb64u(wrapped, WRAPPED_BYTES))
    if key_id(account_key) != kid:
        raise ValueError("Another key")
    return account_key


# New passwords ------------------------------------------------------------------------

def refuse_new_password(password):
    """None, or why it cannot be a new one: "characters", "short", "long" or "common"."""
    try:
        password.encode("utf-8")
    except UnicodeEncodeError:  # Half of a surrogate pair.
        return "characters"
    normal = unicodedata.normalize("NFC", password)
    if len(normal) < SHORTEST:
        return "short"
    if len(normal) > LONGEST:
        return "long"
    return "common" if normal.translate(_SMALL) in COMMON else None


def same_password(one, other):
    """As typed, or once the same letters are written the same way."""
    return one == other or unicodedata.normalize("NFC", one) == unicodedata.normalize("NFC", other)


def is_easy_to_mistype(password):
    """Whether to say so. Looked at only when nothing refuses the password."""
    return not re.fullmatch("[!-~](?:[ -~]*[!-~])?", password)


def generate_password(random_bytes=get_random_bytes):
    password = ""
    while len(password) < GENERATED_LENGTH:
        value = random_bytes(1)[0]
        if value < 8 * len(ALPHABET):  # Or some letters would come more often.
            password += ALPHABET[value % len(ALPHABET)]
    return password
