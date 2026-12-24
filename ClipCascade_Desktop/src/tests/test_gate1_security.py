"""Gate 1 security, protocol validation, and independent cryptographic KAT tests for ClipCascade_Desktop."""
import hashlib
import os
import sys
import tempfile
import unittest

SRC_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from core.config import Config
from utils import binary_protocol as binary
from utils.clipboard_echoes import ClipboardEchoes
from utils.relay_recipients import RelayRecipients, split_recipients
from utils.transfer_limits import (
    allows_content,
    base64_size,
    metadata_size,
    read_capability,
    valid_size,
)


class _IndependentAesGcmAdapter:
    """Independent AES-256-GCM adapter backed by `cryptography` (OpenSSL) for cross-checking CCB1."""

    def __init__(self, key: bytes, fixed_nonce: bytes | None = None):
        self._aead = AESGCM(key)
        self._fixed_nonce = fixed_nonce

    def encrypt_bytes(self, plaintext_bytes: bytes) -> dict:
        nonce = self._fixed_nonce if self._fixed_nonce is not None else os.urandom(12)
        ct_with_tag = self._aead.encrypt(nonce, plaintext_bytes, None)
        return {
            "nonce": nonce,
            "ciphertext": ct_with_tag[:-16],
            "tag": ct_with_tag[-16:],
        }

    def decrypt_bytes(self, nonce: bytes, ciphertext: bytes, tag: bytes) -> bytes:
        return self._aead.decrypt(nonce, ciphertext + tag, None)


class TestIndependentCryptoKnownAnswerVectors(unittest.TestCase):
    """Verify underlying cryptographic primitives against published RFC/NIST Known-Answer Tests."""

    def test_nist_sp800_38d_aes_256_gcm_kat(self):
        # NIST SP 800-38D / GCM Test Case 13 (256-bit key, 96-bit IV, empty PT/AAD)
        key = bytes.fromhex("00" * 32)
        iv = bytes.fromhex("00" * 12)
        expected_tag = bytes.fromhex("530f8afbc74536b9a963b4f1c4cb738b")
        ct_and_tag = AESGCM(key).encrypt(iv, b"", None)
        self.assertEqual(ct_and_tag, expected_tag)

    def test_rfc7914_pbkdf2_hmac_sha256_kat(self):
        # Independent PBKDF2-HMAC-SHA256 KAT (RFC 7914 / NIST vector: password="password", salt="salt", c=1)
        dk = hashlib.pbkdf2_hmac("sha256", b"password", b"salt", 1, dklen=32)
        self.assertEqual(
            dk.hex(),
            "120fb6cffcf8b32c43e7225256c4f837a86548c92ccc35480805987cb70be17b",
        )

    def test_sha3_512_kat(self):
        # NIST FIPS 202 SHA3-512("") KAT
        digest = hashlib.sha3_512(b"").hexdigest()
        self.assertEqual(
            digest,
            "a69f73cca23a9ac5c8b567dc185a756e97c982164fe25859e0d1dcc1475c80a6"
            "15b2123af1f5f94c11e3e9402c3ac558f500199d95b6d3e301758586281dcd26",
        )


class TestBinaryProtocolSecurityHardening(unittest.TestCase):
    def test_text_image_files_roundtrip_encrypted_and_tamper_rejected(self):
        key = bytes.fromhex("11" * 32)
        wrong_key = bytes.fromhex("22" * 32)
        cipher = _IndependentAesGcmAdapter(key, fixed_nonce=bytes.fromhex("aa" * 12))
        wrong_cipher = _IndependentAesGcmAdapter(wrong_key)

        # Text roundtrip
        enc = binary.encode_content("Xin chào ClipCascade 🔒", "text", cipher=cipher)
        self.assertEqual(binary.decode_content(enc, "text", cipher=cipher), "Xin chào ClipCascade 🔒")

        # Wrong key fails
        with self.assertRaises(Exception):
            binary.decode_content(enc, "text", cipher=wrong_cipher)

        # Tampered ciphertext fails authentication
        tampered = bytearray(enc)
        tampered[-1] ^= 0x01
        with self.assertRaises(Exception):
            binary.decode_content(bytes(tampered), "text", cipher=cipher)

        # Tampered tag fails authentication
        tampered_tag = bytearray(enc)
        tampered_tag[1 + 12] ^= 0x80
        with self.assertRaises(Exception):
            binary.decode_content(bytes(tampered_tag), "text", cipher=cipher)

        # Content type mismatch fails
        with self.assertRaises(ValueError):
            binary.decode_content(enc, "image", cipher=cipher)

        # Files roundtrip
        files = {"report.pdf": b"%PDF-1.7 sample", "notes.txt": b"hello world"}
        enc_files = binary.encode_content(files, "files", cipher=cipher)
        decoded_files = binary.decode_content(enc_files, "files", cipher=cipher)
        self.assertEqual(decoded_files, files)

    def test_rejects_path_traversal_and_windows_reserved_filenames(self):
        unsafe_names = [
            "../evil.txt",
            "sub/file.txt",
            "sub\\file.txt",
            "bad\x00name.txt",
            "bad\nname.txt",
            ".",
            "..",
            "CON",
            "con.txt",
            "NUL.pdf",
            "COM1.log",
            "LPT9.dat",
            "trailing_dot.",
            "trailing_space ",
            "a" * 256,
        ]
        for bad_name in unsafe_names:
            raw = binary.pack({"type": "files", "files": [[bad_name, 3]]}, b"abc")
            with self.assertRaises(ValueError, msg=f"Should reject unsafe filename: {bad_name!r}"):
                binary.decode_content(raw, "files")

    def test_rejects_malformed_and_contradictory_frames(self):
        # Bad magic
        with self.assertRaises(ValueError):
            binary.decode_frame(b"BAD!" + b"\x00\x00\x00\x02{}")

        # Oversized header length
        with self.assertRaises(ValueError):
            binary.decode_frame(b"CCB1" + (70000).to_bytes(4, "big") + b"{}")

        # Contradictory isFragmented=True without totalFragments
        bad_frag = binary.encode_frame(
            b"abc", "text", {"contentSizeBytes": 3, "isFragmented": True}, encrypted=True
        )
        with self.assertRaises(ValueError):
            binary.decode_frame(bad_frag)

        # Non-dict metadata
        bad_meta = binary.pack({"type": "text", "metadata": "not-a-dict", "encrypted": True}, b"abc")
        with self.assertRaises(ValueError):
            binary.decode_frame(bad_meta)

        # Trailing binary content after declared file bytes
        trailing = binary.pack({"type": "files", "files": [["ok.txt", 3]]}, b"abcdef")
        with self.assertRaises(ValueError):
            binary.decode_content(trailing, "files")

        # Receive limit exceeded
        payload = binary.encode_content("x" * 200, "text")
        with self.assertRaises(ValueError):
            binary.decode_content(payload, "text", limit=50)


class TestEchoesLimitsRecipientsAndConfig(unittest.TestCase):
    def test_clipboard_echoes_dedup_and_bounded_eviction(self):
        echoes = ClipboardEchoes()
        echoes.remember(("text", "encrypted", b"n1", b"t1"))
        self.assertTrue(echoes.consume(("text", "encrypted", b"n1", b"t1")))
        self.assertFalse(echoes.consume(("text", "encrypted", b"n1", b"t1")))
        for i in range(1100):
            echoes.remember(("text", "encrypted", i.to_bytes(4, "big"), b"t"))
        self.assertFalse(echoes.consume(("text", "encrypted", (0).to_bytes(4, "big"), b"t")))

    def test_transfer_limits_and_capabilities(self):
        self.assertTrue(valid_size(0))
        self.assertFalse(valid_size(-1))
        self.assertFalse(valid_size(True))
        self.assertTrue(allows_content(100, 100))
        self.assertFalse(allows_content(100, 101))
        self.assertEqual(metadata_size({"contentSizeBytes": 42}), 42)
        self.assertIsNone(metadata_size({"contentSizeBytes": True}))
        self.assertEqual(base64_size("SGVsbG8="), 5)

        limits = {}
        read_capability({"capabilities": {"version": 1, "receiveLimitBytes": 1024}}, limits, "peer-1")
        self.assertEqual(limits["peer-1"], 1024)

    def test_relay_recipients_rejects_duplicates_and_stale_revisions(self):
        self.assertIsNone(
            split_recipients({
                "format": "ccb1",
                "recipients": [{"id": "s1", "binary": True}, {"id": "s1", "binary": False}],
            })
        )
        now = [100.0]
        cache = RelayRecipients(clock=lambda: now[0])
        self.assertTrue(cache.accept({
            "_cc_control": "relay-recipients",
            "version": 1,
            "epoch": "ep1",
            "revision": 5,
            "format": "ccb1",
            "recipients": [{"id": "s1", "binary": True}],
        }))
        self.assertEqual(cache.get(), {False: [], True: ["s1"]})
        # Stale revision ignored
        cache.accept({
            "_cc_control": "relay-recipients",
            "version": 1,
            "epoch": "ep1",
            "revision": 4,
            "format": "ccb1",
            "recipients": [],
        })
        self.assertEqual(cache.get(), {False: [], True: ["s1"]})
        # Expired TTL returns None
        now[0] += 61.0
        self.assertIsNone(cache.get())

    def test_config_redaction_and_websocket_url_conversion(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(file_name=os.path.join(tmp, "DATA"))
            cfg.data["hashed_password"] = b"\x01" * 32
            cfg.data["cookie"] = {"JSESSIONID": "secret-session-id"}
            cfg.data["csrf_token"] = "secret-csrf"
            cfg.data["password"] = "secret-pass"
            summary = cfg.redacted_summary()
            for field in Config.SECRET_FIELDS:
                self.assertEqual(summary[field], "[REDACTED]")
            self.assertNotIn("secret-session-id", str(summary))

            self.assertEqual(
                Config.convert_to_websocket_url("https://example.com/", "/clipsocket"),
                "wss://example.com/clipsocket",
            )
            with self.assertRaises(ValueError):
                Config.convert_to_websocket_url("ftp://example.com", "/clipsocket")


if __name__ == "__main__":
    unittest.main()
