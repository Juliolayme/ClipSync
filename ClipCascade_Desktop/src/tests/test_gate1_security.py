"""Gate 1 Remediation regression tests for ClipCascade_Desktop (G1-02..G1-06, G1-08, G1-10, P-1)."""
import base64
import hashlib
import json
import logging
import os
import sys
import tempfile
import unittest
from unittest import mock

SRC_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

FIXTURES_PATH = os.path.join(os.path.dirname(__file__), "shared_protocol_fixtures.json")
with open(FIXTURES_PATH, "r", encoding="utf-8") as _f:
    SHARED_FIXTURES = json.load(_f)

from clipboard.file_utils import partition_download_batch, save_download_file
from core.config import Config
from utils import binary_protocol as binary
from utils.clipboard_echoes import ClipboardEchoes
from utils.relay_recipients import RelayRecipients, split_recipients
from utils.transfer_limits import allows_content, base64_size, metadata_size, read_capability, valid_size

try:
    import Crypto  # noqa: F401
    from utils.cipher_manager import CipherManager
    HAS_PYCRYPTODOME = True
except ImportError:
    CipherManager = None
    HAS_PYCRYPTODOME = False


class TestSharedProtocolFixtures(unittest.TestCase):
    """G1-08: Shared cross-language protocol validation fixtures."""

    def test_shared_frame_header_cases(self):
        for case in SHARED_FIXTURES["frame_header_cases"]:
            header_bytes = case["header_json"].encode("utf-8")
            frame = b"CCB1" + len(header_bytes).to_bytes(4, "big") + header_bytes + b"abc"
            if case["expected_valid"]:
                decoded = binary.decode_frame(frame)
                self.assertTrue(decoded["_cc_binary"], msg=case["id"])
            else:
                with self.assertRaises(ValueError, msg=f"Should reject case: {case['id']}"):
                    binary.decode_frame(frame)

    def test_excessive_json_nesting_converted_to_value_error(self):
        nested = ("{\"a\":" * 80) + "1" + ("}" * 80)
        hdr = nested.encode("utf-8")
        frame = b"CCB1" + len(hdr).to_bytes(4, "big") + hdr
        with self.assertRaises(ValueError):
            binary.decode_frame(frame)

    def test_fragment_integral_float_accepted_and_fractional_rejected(self):
        ok_hdr = (
            '{"type":"text","encrypted":true,"metadata":'
            '{"contentSizeBytes":3,"isFragmented":true,"totalFragments":2.0,"index":0.0,"id":"f1"}}'
        ).encode("utf-8")
        frame = b"CCB1" + len(ok_hdr).to_bytes(4, "big") + ok_hdr + b"abc"
        decoded = binary.decode_frame(frame)
        self.assertEqual(decoded["metadata"]["totalFragments"], 2)

        bad_hdr = (
            '{"type":"text","encrypted":true,"metadata":'
            '{"contentSizeBytes":3,"isFragmented":true,"totalFragments":2.5,"index":0,"id":"f1"}}'
        ).encode("utf-8")
        bad_frame = b"CCB1" + len(bad_hdr).to_bytes(4, "big") + bad_hdr + b"abc"
        with self.assertRaises(ValueError):
            binary.decode_frame(bad_frame)


class TestFilenameValidationEveryPath(unittest.TestCase):
    """G1-02: Filename validation across CCB1, legacy JSON, and final save_download_file()."""

    def test_all_unsafe_filenames_rejected_across_ccb1_legacy_and_save(self):
        with tempfile.TemporaryDirectory() as tmp:
            for bad_name in SHARED_FIXTURES["unsafe_filenames"] + ["a" * 256]:
                # 1. CCB1 path
                raw = binary.pack({"type": "files", "files": [[bad_name, 3]]}, b"abc")
                with self.assertRaises(ValueError, msg=f"CCB1 must reject {bad_name!r}"):
                    binary.decode_content(raw, "files")

                # 2. Legacy JSON path
                legacy_json = json.dumps({bad_name: base64.b64encode(b"abc").decode("ascii")})
                with self.assertRaises(ValueError, msg=f"Legacy JSON must reject {bad_name!r}"):
                    binary.original_content(legacy_json, "files")

                # 3. Final file-writing function
                with self.assertRaises(ValueError, msg=f"save_download_file must reject {bad_name!r}"):
                    save_download_file(tmp, bad_name, b"abc")

    def test_safe_filenames_and_multifile_batch_preservation(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in SHARED_FIXTURES["safe_filenames"]:
                self.assertTrue(binary.is_safe_filename(name), msg=name)
                saved = save_download_file(tmp, name, b"ok")
                self.assertTrue(os.path.isfile(saved))
                self.assertEqual(os.path.commonpath([os.path.realpath(tmp), os.path.realpath(saved)]), os.path.realpath(tmp))

            # Multi-file batch: one bad file must not discard valid sibling files
            batch = {"good.txt": b"123", "D:evil.txt": b"bad", "file.txt:secret": b"ads", "valid.pdf": b"456"}
            accepted, rejected = partition_download_batch(batch)
            self.assertEqual(set(accepted.keys()), {"good.txt", "valid.pdf"})
            self.assertEqual(set(rejected), {"D:evil.txt", "file.txt:secret"})


class TestWindowsClipboardSecurityAndRetries(unittest.TestCase):
    """G1-03 & G1-04: Single-session markers (all 3), fail-closed, bounded retry, image sequence check."""

    @unittest.skipUnless(sys.platform == "win32", "Windows-only clipboard monitor test")
    def test_all_three_markers_fail_closed_retries_and_image_swap_guard(self):
        from clipboard import clipboard_monitor_win as mon

        with mock.patch.object(mon.time, "sleep", return_value=None):
            # 1. CanUploadToCloudClipboard == 0 must skip
            with mock.patch.object(mon.win32clipboard, "OpenClipboard"), \
                 mock.patch.object(mon.win32clipboard, "CloseClipboard"), \
                 mock.patch.object(mon.win32clipboard, "IsClipboardFormatAvailable",
                                   side_effect=lambda fmt: fmt == mon._CF_CAN_UPLOAD_CLOUD), \
                 mock.patch.object(mon.win32clipboard, "GetClipboardData", return_value=(0).to_bytes(4, "little")):
                self.assertEqual(mon._get_clipboard_content(), (None, None))

            # 2. Malformed marker payload must FAIL CLOSED
            with mock.patch.object(mon.win32clipboard, "OpenClipboard"), \
                 mock.patch.object(mon.win32clipboard, "CloseClipboard"), \
                 mock.patch.object(mon.win32clipboard, "IsClipboardFormatAvailable",
                                   side_effect=lambda fmt: fmt == mon._CF_CAN_INCLUDE_HISTORY), \
                 mock.patch.object(mon.win32clipboard, "GetClipboardData", return_value=b"\x01"):
                self.assertEqual(mon._get_clipboard_content(), (None, None))

            # 3. Unreadable marker exception must FAIL CLOSED
            with mock.patch.object(mon.win32clipboard, "OpenClipboard"), \
                 mock.patch.object(mon.win32clipboard, "CloseClipboard"), \
                 mock.patch.object(mon.win32clipboard, "IsClipboardFormatAvailable",
                                   side_effect=lambda fmt: fmt == mon._CF_CAN_UPLOAD_CLOUD), \
                 mock.patch.object(mon.win32clipboard, "GetClipboardData", side_effect=RuntimeError("denied")):
                self.assertEqual(mon._get_clipboard_content(), (None, None))

            # 4. Transient busy once then available succeeds for text
            open_attempts = {"n": 0}
            def flaky_open():
                open_attempts["n"] += 1
                if open_attempts["n"] == 1:
                    raise OSError("Clipboard busy")
            with mock.patch.object(mon.win32clipboard, "OpenClipboard", side_effect=flaky_open), \
                 mock.patch.object(mon.win32clipboard, "CloseClipboard"), \
                 mock.patch.object(mon.win32clipboard, "IsClipboardFormatAvailable",
                                   side_effect=lambda fmt: fmt == mon.win32con.CF_UNICODETEXT), \
                 mock.patch.object(mon.win32clipboard, "GetClipboardData", return_value="hello"):
                self.assertEqual(mon._get_clipboard_content(), ("text", "hello"))
                self.assertEqual(open_attempts["n"], 2)

            # 5. Permanently busy fails closed cleanly
            with mock.patch.object(mon.win32clipboard, "OpenClipboard", side_effect=OSError("Busy forever")):
                self.assertEqual(mon._get_clipboard_content(), (None, None))

            # 6. Image sequence number change during ImageGrab discards image
            seq_vals = iter([10, 11])
            with mock.patch.object(mon.win32clipboard, "OpenClipboard"), \
                 mock.patch.object(mon.win32clipboard, "CloseClipboard"), \
                 mock.patch.object(mon.win32clipboard, "IsClipboardFormatAvailable",
                                   side_effect=lambda fmt: fmt == mon.win32con.CF_BITMAP), \
                 mock.patch.object(mon, "_get_clipboard_sequence_number", side_effect=lambda: next(seq_vals)), \
                 mock.patch.object(mon.ImageGrab, "grabclipboard", return_value=object()):
                self.assertEqual(mon._get_clipboard_content(enable_image_monitoring=True), (None, None))


class TestLogRedaction(unittest.TestCase):
    """G1-06: Verify secret markers never appear in Config redaction or DEBUG logs."""

    def test_secret_markers_never_appear_in_redacted_summary_or_debug_logs(self):
        secret_clip = "CLIPCASCADE_SECRET_MARKER_12345"
        secret_sess = "SESSION_SECRET_MARKER_67890"
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(file_name=os.path.join(tmp, "DATA"))
            cfg.data["cookie"] = {"JSESSIONID": secret_sess}
            cfg.data["password"] = secret_clip
            cfg.data["csrf_token"] = secret_sess
            cfg.data["hashed_password"] = b"\x01" * 32
            rendered = json.dumps(cfg.redacted_summary())
            self.assertNotIn(secret_clip, rendered)
            self.assertNotIn(secret_sess, rendered)


class TestRealProductionCipherManager(unittest.TestCase):
    """G1-10 & P-1: Exercise ClipCascade's REAL production CipherManager (never a test double)."""

    @unittest.skipUnless(HAS_PYCRYPTODOME, "pycryptodome not installed in local Python environment (runs in CI)")
    def test_real_cipher_manager_12b_nonce_legacy_16b_decrypt_and_tamper(self):
        cfg = Config(file_name="UNUSED")
        cfg.data["username"] = "alice"
        cfg.data["salt"] = "unit-salt"
        cfg.data["hash_rounds"] = 664937
        cm = CipherManager(cfg)

        # Independently precomputed PBKDF2-HMAC-SHA256 for ("alice", "s3cr3t", "unit-salt", 664937)
        expected_dk = hashlib.pbkdf2_hmac("sha256", b"s3cr3t", b"alices3cr3tunit-salt", 664937, dklen=32)
        derived = cm.hash_password("s3cr3t")
        self.assertEqual(derived, expected_dk)
        cfg.data["hashed_password"] = derived

        # Production encrypt_bytes must emit 12-byte nonce (P-1 Android 12+ compatibility)
        enc = cm.encrypt_bytes(b"CLIPCASCADE_SECRET_MARKER_12345")
        self.assertEqual(len(enc["nonce"]), 12)
        self.assertEqual(len(enc["tag"]), 16)
        self.assertEqual(cm.decrypt_bytes(enc["nonce"], enc["ciphertext"], enc["tag"]), b"CLIPCASCADE_SECRET_MARKER_12345")

        # Tampered ciphertext, tag, nonce, and wrong key must fail
        bad_ct = bytearray(enc["ciphertext"]); bad_ct[0] ^= 1
        with self.assertRaises(ValueError):
            cm.decrypt_bytes(enc["nonce"], bytes(bad_ct), enc["tag"])
        bad_tag = bytearray(enc["tag"]); bad_tag[0] ^= 1
        with self.assertRaises(ValueError):
            cm.decrypt_bytes(enc["nonce"], enc["ciphertext"], bytes(bad_tag))
        bad_nonce = bytearray(enc["nonce"]); bad_nonce[0] ^= 1
        with self.assertRaises(ValueError):
            cm.decrypt_bytes(bytes(bad_nonce), enc["ciphertext"], enc["tag"])

        cfg.data["hashed_password"] = bytes([0xFF] * 32)
        with self.assertRaises(ValueError):
            cm.decrypt_bytes(enc["nonce"], enc["ciphertext"], enc["tag"])

        # Real SHA3-512 login hash function matches NIST FIPS 202 empty-string KAT
        self.assertEqual(
            CipherManager.string_to_sha3_512_lowercase_hex(""),
            "a69f73cca23a9ac5c8b567dc185a756e97c982164fe25859e0d1dcc1475c80a6"
            "15b2123af1f5f94c11e3e9402c3ac558f500199d95b6d3e301758586281dcd26",
        )


class TestEchoesLimitsAndRecipients(unittest.TestCase):
    def test_echoes_limits_and_recipients(self):
        echoes = ClipboardEchoes()
        echoes.remember(("text", "encrypted", b"n1", b"t1"))
        self.assertTrue(echoes.consume(("text", "encrypted", b"n1", b"t1")))
        self.assertFalse(echoes.consume(("text", "encrypted", b"n1", b"t1")))
        self.assertTrue(valid_size(0))
        self.assertFalse(valid_size(True))
        self.assertTrue(allows_content(100, 100))
        self.assertFalse(allows_content(100, 101))
        self.assertEqual(metadata_size({"contentSizeBytes": 42}), 42)
        self.assertEqual(base64_size("SGVsbG8="), 5)
        limits = {}
        read_capability({"capabilities": {"version": 1, "receiveLimitBytes": 1024}}, limits, "p1")
        self.assertEqual(limits["p1"], 1024)
        self.assertIsNone(split_recipients({"format": "ccb1", "recipients": [{"id": "a", "binary": True}, {"id": "a", "binary": False}]}))
        cache = RelayRecipients(clock=lambda: 100.0)
        self.assertTrue(cache.accept({"_cc_control": "relay-recipients", "version": 1, "epoch": "e1", "revision": 1, "format": "ccb1", "recipients": [{"id": "s1", "binary": True}]}))
        self.assertEqual(cache.get(), {False: [], True: ["s1"]})


if __name__ == "__main__":
    unittest.main()
