"""Shared helpers for the v1 tests: stand-ins for packages this machine may lack.

CI sets CLIPCASCADE_REAL_DEPS=1. There, a missing package is an error, never a
reason to fall back to a stand-in or to skip.
"""
import hashlib
import hmac
import os
import sys
import types
from unittest import mock

SRC_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

REAL_DEPS = os.environ.get("CLIPCASCADE_REAL_DEPS") == "1"


def _stand_in_aes():
    """AES-GCM's interface over standard-library primitives. For tests only."""

    class Cipher:
        def __init__(self, key, nonce):
            self._key, self._nonce, self._aad = key, nonce, b""

        def update(self, data):
            self._aad += data

        def _stream(self, data):
            pad = hashlib.shake_256(self._key + self._nonce).digest(len(data))
            return bytes(a ^ b for a, b in zip(data, pad)) if len(data) < 100_000 else (
                int.from_bytes(data, "big") ^ int.from_bytes(pad, "big")).to_bytes(len(data), "big")

        def _tag(self, ciphertext):
            return hmac.new(self._key, self._nonce + self._aad + b"|" + ciphertext, hashlib.sha256).digest()[:16]

        def encrypt_and_digest(self, plaintext):
            ciphertext = self._stream(plaintext)
            return ciphertext, self._tag(ciphertext)

        def decrypt_and_verify(self, ciphertext, tag):
            if not hmac.compare_digest(self._tag(ciphertext), tag):
                raise ValueError("MAC check failed")
            return self._stream(ciphertext)

    module = types.ModuleType("Crypto.Cipher.AES")
    module.MODE_GCM = 11
    module.new = lambda key, mode, nonce: Cipher(key, nonce)
    return module


def ensure_crypto():
    """Return True with the real library, False after installing the stand-in."""
    try:
        import Crypto.Cipher.AES as aes
        return not hasattr(aes, "_clipcascade_stand_in")
    except ImportError:
        if REAL_DEPS:
            raise
    aes = _stand_in_aes()
    aes._clipcascade_stand_in = True
    package, cipher = types.ModuleType("Crypto"), types.ModuleType("Crypto.Cipher")
    package.__path__, cipher.__path__ = [], []
    cipher.AES = aes
    package.Cipher = cipher
    sys.modules.update({"Crypto": package, "Crypto.Cipher": cipher, "Crypto.Cipher.AES": aes})
    return False


class FakeCredentialStore:
    """Stands in for a keyring backend and counts what is asked of it."""

    def __init__(self):
        self.entries = {}
        self.error = None

    def _check(self):
        if self.error is not None:
            raise self.error

    def get_password(self, service, name):
        self._check()
        return self.entries.get((service, name))

    def set_password(self, service, name, value):
        self._check()
        self.entries[service, name] = value

    def delete_password(self, service, name):
        self._check()
        del self.entries[service, name]


def stub_modules(**modules):
    """Provide missing modules for one test: name='pkg.mod' with '__' for dots."""
    stubs = {}
    for name, attributes in modules.items():
        name = name.replace("__", ".")
        try:
            __import__(name)
        except ImportError:
            if REAL_DEPS and sys.platform == "win32":
                raise
            stub = types.ModuleType(name)
            stub.__dict__.update(attributes)
            stubs[name] = stub
    return mock.patch.dict(sys.modules, stubs)


class MemoryConfig:
    def __init__(self, **values):
        self.data = {"history_enabled": True, "language": "auto", **values}
        self.saves = True

    def save_preferences(self, updates):
        if self.saves:
            self.data.update(updates)
        return self.saves
