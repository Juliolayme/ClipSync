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
    """G1-02 & G1-04: Filename validation and safe rename across CCB1, legacy JSON, and save_download_file()."""

    def test_all_unsafe_filenames_rejected_or_safely_renamed_across_ccb1_legacy_and_save(self):
        with tempfile.TemporaryDirectory() as tmp:
            for bad_name in SHARED_FIXTURES["unsafe_filenames"] + ["a" * 256]:
                self.assertFalse(binary.is_safe_filename(bad_name), msg=f"Must not be marked safe: {bad_name!r}")
                raw = binary.pack({"type": "files", "files": [[bad_name, 3]]}, b"abc")
                legacy_json = json.dumps({bad_name: base64.b64encode(b"abc").decode("ascii")})

                if binary.is_dangerous_filename(bad_name):
                    # Dangerous path traversal, drive/ADS ':', control, BiDi MUST be strictly rejected everywhere
                    with self.assertRaises(ValueError, msg=f"CCB1 must reject {bad_name!r}"):
                        binary.decode_content(raw, "files")
                    with self.assertRaises(ValueError, msg=f"Legacy JSON must reject {bad_name!r}"):
                        binary.original_content(legacy_json, "files")
                    with self.assertRaises(ValueError, msg=f"save_download_file must reject {bad_name!r}"):
                        save_download_file(tmp, bad_name, b"abc")
                else:
                    # Safe-but-awkward OS names (e.g. CON.txt, bad<name>.txt) must be safely renamed, never kept raw
                    decoded = binary.decode_content(raw, "files")
                    self.assertEqual(len(decoded), 1)
                    renamed = next(iter(decoded.keys()))
                    self.assertNotEqual(renamed, bad_name)
                    self.assertTrue(binary.is_safe_filename(renamed), msg=f"Renamed {bad_name!r} -> {renamed!r}")
                    self.assertEqual(decoded[renamed], b"abc")

                    legacy_decoded = binary.original_content(legacy_json, "files")
                    self.assertEqual(list(legacy_decoded.keys()), [renamed])

                    saved = save_download_file(tmp, bad_name, b"abc")
                    self.assertTrue(os.path.isfile(saved))
                    self.assertNotEqual(os.path.basename(saved), bad_name)
                    self.assertEqual(
                        os.path.commonpath([os.path.realpath(tmp), os.path.realpath(saved)]),
                        os.path.realpath(tmp),
                    )

    def test_multifile_batch_preserves_valid_siblings_through_real_encode_and_decode(self):
        """G1-04: One bad filename must NOT discard valid siblings on either sender or receiver."""
        with tempfile.TemporaryDirectory() as tmp:
            for name in SHARED_FIXTURES["safe_filenames"]:
                self.assertTrue(binary.is_safe_filename(name), msg=name)
                saved = save_download_file(tmp, name, b"ok")
                self.assertTrue(os.path.isfile(saved))
                self.assertEqual(
                    os.path.commonpath([os.path.realpath(tmp), os.path.realpath(saved)]),
                    os.path.realpath(tmp),
                )

            # 1. Sender path through real encode_content -> decode_content:
            #    - Colon ':' on sender is renamed to '_' instead of dropping the file (e.g. meeting_10:30.txt -> meeting_10_30.txt)
            #    - Path traversal ('../evil.txt') is dropped with warning + on_skipped(1) notification
            sender_skipped = []
            sender_batch = {
                "good.txt": b"123",
                "../evil.txt": b"bad1",
                "meeting_10:30.txt": b"colon_sender",
                "CON.txt": b"con_payload",
                "bad<name>.txt": b"angle_payload",
                " .c": b"dot_c_payload",
                "valid.pdf": b"456",
            }
            with self.assertLogs(level="WARNING") as send_logs:
                encoded = binary.encode_content(sender_batch, "files", on_skipped=sender_skipped.append)
            self.assertEqual(sender_skipped, [1])
            self.assertTrue(any("Skipped 1 unsafe file" in m for m in send_logs.output))
            decoded = binary.decode_content(encoded, "files")
            self.assertEqual(decoded["good.txt"], b"123")
            self.assertEqual(decoded["valid.pdf"], b"456")
            self.assertEqual(decoded["meeting_10_30.txt"], b"colon_sender")
            self.assertEqual(decoded["_CON.txt"], b"con_payload")
            self.assertEqual(decoded["bad_name_.txt"], b"angle_payload")
            self.assertEqual(decoded["_file.c"], b"dot_c_payload")
            for forbidden in ("../evil.txt", "meeting_10:30.txt", "CON.txt", "bad<name>.txt", " .c"):
                self.assertNotIn(forbidden, decoded)

            # 2. Receiver path: raw crafted CCB1 frame with dangerous (including ':') + awkward + valid entries
            #    - On receive, ':' MUST still be rejected/skipped and logged + reported via on_skipped
            recv_skipped = []
            crafted = binary.pack(
                {
                    "type": "files",
                    "files": [
                        ["good.txt", 3],
                        ["../escape.txt", 4],
                        ["D:drive.txt", 5],
                        ["file.txt:ads", 4],
                        ["CON.txt", 3],
                        [" .c", 2],
                        ["valid.pdf", 3],
                    ],
                },
                b"123xxxxYYYYYzzzzconcc456",
            )
            with self.assertLogs(level="WARNING") as recv_logs:
                received = binary.decode_content(crafted, "files", on_skipped=recv_skipped.append)
            self.assertEqual(recv_skipped, [3])
            self.assertTrue(any("Skipped 3 unsafe files" in m for m in recv_logs.output))
            self.assertEqual(
                received,
                {"good.txt": b"123", "_CON.txt": b"con", "_file.c": b"cc", "valid.pdf": b"456"},
            )

            # 3. Shared cross-language sanitize_os_filename & case-collision parity fixtures (" .c" -> "_file.c", ß/SS)
            for case in SHARED_FIXTURES["sanitize_parity_cases"]:
                self.assertEqual(
                    binary.sanitize_os_filename(case["input"]),
                    case["expected"],
                    msg=f"Parity mismatch for {case['input']!r}",
                )
            for case in SHARED_FIXTURES["case_collision_parity_cases"]:
                used = set()
                actual = [binary.sanitize_os_filename(name, used) for name in case["inputs"]]
                self.assertEqual(actual, case["expected"], msg=f"Case-collision parity mismatch for {case['inputs']!r}")

            # 4. partition_download_batch preserves valid/sanitizable items and logs/reports rejected dangerous items
            part_skipped = []
            with self.assertLogs(level="WARNING") as part_logs:
                accepted, rejected = partition_download_batch(
                    {"good.txt": b"1", "D:evil.txt": b"2", "file.txt:ads": b"3", "CON.txt": b"4"},
                    on_skipped=part_skipped.append,
                )
            self.assertEqual(part_skipped, [2])
            self.assertTrue(any("Skipped 2 unsafe files" in m for m in part_logs.output))
            self.assertEqual(set(accepted.keys()), {"good.txt", "_CON.txt"})
            self.assertEqual(set(rejected), {"D:evil.txt", "file.txt:ads"})

    def test_desktop_notify_skipped_files_once_per_send_and_on_all_bad_batch(self):
        """G1-04: Real _notify_skipped_files calls notification_manager.notify(), logs errors, notifies once per mixed send, and notifies on all-bad batches."""
        import importlib
        import types

        stubs = {}
        for mod_name, attrs in (
            ("stomp_ws.client", {"Client": mock.MagicMock}),
            ("utils.cipher_manager", {"CipherManager": mock.MagicMock}),
            ("clipboard.clipboard_manager", {"ClipboardManager": mock.MagicMock}),
            ("utils.notification_manager", {"NotificationManager": mock.MagicMock}),
            ("utils.request_manager", {"RequestManager": mock.MagicMock}),
            ("utils.ssl_helper", {"websocket_sslopt_for_config": mock.MagicMock()}),
            ("utils.aioice_compat", {"install_stun_retry_guard": mock.MagicMock()}),
            ("gui.tray", {"TaskbarPanel": mock.MagicMock}),
            ("cli.tray", {"TaskbarPanel": mock.MagicMock}),
        ):
            if mod_name not in sys.modules:
                mod = types.ModuleType(mod_name)
                for k, v in attrs.items():
                    setattr(mod, k, v)
                stubs[mod_name] = mod

        with mock.patch.dict(sys.modules, stubs):
            stomp_mod = importlib.import_module("stomp_ws.stomp_manager")
            STOMPManager = stomp_mod.STOMPManager

            mgr = STOMPManager.__new__(STOMPManager)
            mgr.config = Config(file_name="UNUSED")
            mgr.config.data["cipher_enabled"] = False
            mgr.config.data["send_clipboard"] = True
            mgr.notification_manager = mock.Mock()
            mgr.is_connected = True
            mgr._transfer_generation = 0
            mgr.client = mock.Mock()
            mgr._sent_echoes = ClipboardEchoes()
            mgr._relay_recipients = mock.Mock()
            mgr._relay_recipients.get.return_value = {True: ["bin-peer"], False: ["leg-peer"]}
            mgr.clipboard_manager = mock.Mock()
            mgr.clipboard_manager.previous_clipboard_hash = None
            mgr.clipboard_manager.hash_clipboard.return_value = 999

            # 1. Direct _notify_skipped_files calls real notification_manager.notify()
            with self.assertLogs(level="WARNING"):
                mgr._notify_skipped_files(2, "receiving")
            mgr.notification_manager.notify.assert_called_once()
            self.assertIn("Skipped 2 unsafe files", mgr.notification_manager.notify.call_args[0][1])

            # 2. Notification error is logged (never silently swallowed)
            mgr.notification_manager.notify.reset_mock()
            mgr.notification_manager.notify.side_effect = RuntimeError("tray unavailable")
            with self.assertLogs(level="ERROR") as err_logs:
                mgr._notify_skipped_files(1, "sending")
            self.assertTrue(any("Failed to display skipped-files notification" in m for m in err_logs.output))
            mgr.notification_manager.notify.side_effect = None
            mgr.notification_manager.notify.reset_mock()

            # 3. Mixed binary + legacy recipients send notifies ONCE and renames ':' -> '_' on both paths
            mgr.send({"good.txt": b"123", "../evil.txt": b"bad", "time_10:30.txt": b"456"}, "files")
            mgr.notification_manager.notify.assert_called_once()
            self.assertEqual(mgr.client.send.call_count, 2)
            legacy_body = json.loads(mgr.client.send.call_args_list[1].kwargs["body"])
            legacy_files = json.loads(legacy_body["payload"])
            self.assertIn("time_10_30.txt", legacy_files)
            self.assertNotIn("../evil.txt", legacy_files)

            # 4. All-bad-files batch STILL notifies user even though sending fails before hash_clipboard
            mgr.notification_manager.notify.reset_mock()
            mgr.client.send.reset_mock()
            mgr.send({"../evil1.txt": b"a", "../evil2.txt": b"b"}, "files")
            mgr.notification_manager.notify.assert_called_once()
            self.assertIn("Skipped 2 unsafe files", mgr.notification_manager.notify.call_args[0][1])
            mgr.client.send.assert_not_called()

    def test_p2p_notify_skipped_files_runs_off_asyncio_event_loop(self):
        """G1-04: P2PManager._notify_skipped_files must dispatch notify() off the asyncio event loop."""
        import asyncio
        import importlib
        import threading
        import types

        stubs = {}
        for mod_name, attrs in (
            ("aiortc", {"RTCPeerConnection": mock.MagicMock, "RTCSessionDescription": mock.MagicMock, "RTCConfiguration": mock.MagicMock, "RTCIceServer": mock.MagicMock, "RTCIceCandidate": mock.MagicMock, "RTCDataChannel": mock.MagicMock}),
            ("websocket", {"WebSocketApp": mock.MagicMock}),
            ("utils.cipher_manager", {"CipherManager": mock.MagicMock}),
            ("clipboard.clipboard_manager", {"ClipboardManager": mock.MagicMock}),
            ("utils.notification_manager", {"NotificationManager": mock.MagicMock}),
            ("utils.request_manager", {"RequestManager": mock.MagicMock}),
            ("utils.ssl_helper", {"websocket_sslopt_for_config": mock.MagicMock()}),
            ("utils.aioice_compat", {"install_stun_retry_guard": mock.MagicMock()}),
            ("gui.tray", {"TaskbarPanel": mock.MagicMock}),
            ("cli.tray", {"TaskbarPanel": mock.MagicMock}),
        ):
            if mod_name not in sys.modules:
                mod = types.ModuleType(mod_name)
                for k, v in attrs.items():
                    setattr(mod, k, v)
                stubs[mod_name] = mod

        with mock.patch.dict(sys.modules, stubs):
            p2p_mod = importlib.import_module("p2p.p2p_manager")
            P2PManager = p2p_mod.P2PManager
            mgr = P2PManager.__new__(P2PManager)
            mgr.config = Config(file_name="UNUSED")

            done = threading.Event()
            observed = {}
            def fake_notify(title, msg, preference=None):
                observed["thread_id"] = threading.get_ident()
                observed["msg"] = msg
                done.set()

            mgr.notification_manager = mock.Mock()
            mgr.notification_manager.notify.side_effect = fake_notify

            async def run_in_loop():
                loop_tid = threading.get_ident()
                with self.assertLogs(level="WARNING"):
                    mgr._notify_skipped_files(2, "receiving")
                self.assertTrue(done.wait(timeout=3.0), "Off-loop notification thread did not finish")
                self.assertNotEqual(observed["thread_id"], loop_tid)
                self.assertIn("Skipped 2 unsafe files", observed["msg"])

            asyncio.run(run_in_loop())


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

    def test_p2p_ws_send_debug_logs_type_without_secret_payload(self):
        """G1-06: P2PManager.ws_send() must log type=OFFER at DEBUG and NEVER log the secret SDP/payload."""
        import importlib
        import types

        stubs = {}
        for mod_name, attrs in (
            ("aiortc", {"RTCPeerConnection": mock.MagicMock, "RTCSessionDescription": mock.MagicMock, "RTCConfiguration": mock.MagicMock, "RTCIceServer": mock.MagicMock, "RTCIceCandidate": mock.MagicMock, "RTCDataChannel": mock.MagicMock}),
            ("websocket", {"WebSocketApp": mock.MagicMock}),
            ("utils.cipher_manager", {"CipherManager": mock.MagicMock}),
            ("clipboard.clipboard_manager", {"ClipboardManager": mock.MagicMock}),
            ("utils.notification_manager", {"NotificationManager": mock.MagicMock}),
            ("utils.request_manager", {"RequestManager": mock.MagicMock}),
            ("utils.ssl_helper", {"websocket_sslopt_for_config": mock.MagicMock()}),
            ("utils.aioice_compat", {"install_stun_retry_guard": mock.MagicMock()}),
            ("gui.tray", {"TaskbarPanel": mock.MagicMock}),
            ("cli.tray", {"TaskbarPanel": mock.MagicMock}),
        ):
            if mod_name not in sys.modules:
                mod = types.ModuleType(mod_name)
                for k, v in attrs.items():
                    setattr(mod, k, v)
                stubs[mod_name] = mod

        with mock.patch.dict(sys.modules, stubs):
            p2p_mod = importlib.import_module("p2p.p2p_manager")
            mgr = p2p_mod.P2PManager.__new__(p2p_mod.P2PManager)
            mgr.ws_client = mock.Mock()
            mgr.is_connected = True

            with self.assertLogs(level="DEBUG") as cm:
                mgr.ws_send({"type": "OFFER", "fromPeerId": "p1", "toPeerId": "p2", "offer": {"sdp": "SECRET"}})

            mgr.ws_client.send.assert_called_once()
            self.assertTrue(any("type=OFFER" in line for line in cm.output), f"Expected type=OFFER in {cm.output}")
            self.assertFalse(any("SECRET" in line for line in cm.output), f"Secret leaked in DEBUG log: {cm.output}")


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

    @unittest.skipUnless(HAS_PYCRYPTODOME, "pycryptodome not installed in local Python environment (runs in CI)")
    def test_real_cipher_manager_legacy_16b_nonce_and_nist_gcm_kat(self):
        """G1-10 & P-1: Verify legacy 16-byte nonce decryption and published NIST SP 800-38D AES-256-GCM KATs."""
        from Crypto.Cipher import AES

        cfg = Config(file_name="UNUSED")
        cfg.data["hashed_password"] = bytes(32)
        cm = CipherManager(cfg)

        # 1. Legacy 16-byte nonce decryption compatibility
        legacy_nonce_16 = bytes.fromhex("00112233445566778899aabbccddeeff")
        legacy_pt = b"legacy-16-byte-nonce-payload"
        legacy_cipher = AES.new(cfg.data["hashed_password"], AES.MODE_GCM, nonce=legacy_nonce_16)
        legacy_ct, legacy_tag = legacy_cipher.encrypt_and_digest(legacy_pt)
        self.assertEqual(cm.decrypt_bytes(legacy_nonce_16, legacy_ct, legacy_tag), legacy_pt)

        # 2. Published NIST SP 800-38D AES-256-GCM Test Case 13 (K=0^256, IV=0^96, P=empty, AAD=empty)
        kat13_iv = bytes(12)
        kat13_tag = bytes.fromhex("530f8afbc74536b9a963b4f1c4cb738b")
        self.assertEqual(cm.decrypt_bytes(kat13_iv, b"", kat13_tag), b"")

        # 3. Published NIST SP 800-38D AES-256-GCM Test Case 14 (K=0^256, IV=0^96, P=0^128, AAD=empty)
        kat14_iv = bytes(12)
        kat14_ct = bytes.fromhex("cea7403d4d606b6e074ec5d3baf39d18")
        kat14_tag = bytes.fromhex("d0d1c8a799996bf0265b98b5d48ab919")
        self.assertEqual(cm.decrypt_bytes(kat14_iv, kat14_ct, kat14_tag), bytes(16))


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
