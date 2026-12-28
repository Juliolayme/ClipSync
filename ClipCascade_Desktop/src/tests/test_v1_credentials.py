"""PRE-02: the saved login goes to the credential store, and to a file only if the user says so."""
import base64
import json
import logging
import os
import stat
import sys
import tempfile
import unittest
import uuid
from unittest import mock

import v1_support

import i18n
from core.config import Config
from utils import secret_storage

LOGIN = {
    "server_url": "https://clip.example.com", "username": "lan", "cipher_enabled": True,
    "hashed_password": b"KEY-" + bytes(range(28)), "cookie": {"JSESSIONID": "SECRET-COOKIE"},
    "csrf_token": "SECRET-CSRF",
}
# As the apps before v1 wrote it: every file said use_keyring false.
OLD_DATA = {
    **LOGIN, "hashed_password": base64.b64encode(LOGIN["hashed_password"]).decode(), "password": "",
    "use_keyring": False, "save_password": False, "hash_rounds": 5, "salt": "", "language": "vi",
}
LOCKED = RuntimeError("Failed to unlock the collection!")  # What a dismissed prompt ends in.


class LimitedStore(v1_support.FakeCredentialStore):
    """Refuses long entries as Windows does, and can fail at the n-th one."""

    def __init__(self, fail_at=None):
        super().__init__()
        self.asked = 0
        self.fail_at = fail_at

    def set_password(self, service, name, value):
        self.asked += 1
        if self.asked == self.fail_at:
            raise OSError("failed halfway")
        if sys.platform == "win32" and len(value.encode("utf-16-le")) > 2560:
            raise OSError("The stub received bad data")
        super().set_password(service, name, value)


class CredentialCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "DATA")
        self.store = LimitedStore()
        self.use_store(lambda: self.store)

    def use_store(self, backend):
        patch = mock.patch.object(secret_storage, "backend", backend)
        patch.start()
        self.addCleanup(patch.stop)

    def no_store(self):
        def backend():
            raise secret_storage.StoreUnavailable("none")
        self.use_store(backend)

    def write(self, **changes):
        with open(self.path, "w") as target:
            json.dump({**OLD_DATA, **changes}, target)

    def saved(self):
        with open(self.path) as source:
            return json.load(source)

    def text(self):
        with open(self.path) as source:
            return source.read()

    def start(self):
        config = Config(file_name=self.path)
        config.load()
        return config

    def assert_login(self, config, **changes):
        for key, value in {**LOGIN, **changes}.items():
            self.assertEqual(config.data[key], value, key)

    def assert_no_secrets(self, text=None):
        text = self.text() if text is None else text
        for secret in ("SECRET", OLD_DATA["hashed_password"]):
            self.assertNotIn(secret, text)


class TestMovingAnOldLogin(CredentialCase):
    def test_it_moves_once_and_a_later_choice_wins(self):
        self.write()
        config = self.start()
        self.assert_login(config)
        self.assertEqual(config.move_login_to_store(), "moved")
        self.assertTrue(config.save())
        self.assert_no_secrets()
        self.assertEqual(self.saved()["credential_storage_version"], 1)
        self.assertEqual(self.saved()["language"], "vi")
        self.assertEqual(len(self.store.entries), 1)

        config = self.start()
        self.assert_login(config)
        self.assertIsNone(config.move_login_to_store())
        # The user turns it off, signs in again and gets the file from then on.
        self.assertTrue(config.save_preferences({"use_keyring": False}))
        self.assertTrue(config.save(commit_storage=True))
        self.assertEqual(self.store.entries, {})
        for _ in range(2):
            config = self.start()
            self.assertIsNone(config.move_login_to_store())
            self.assertTrue(config.save())
            self.assert_login(config)
            self.assertIn("SECRET-COOKIE", self.text())

    def test_any_failure_leaves_the_file_as_it_was(self):
        self.write()
        before = self.text()
        self.store.error = LOCKED
        config = self.start()
        with mock.patch.object(config, "save_preferences"):  # Looked at in the next test.
            self.assertEqual(config.move_login_to_store(), "refused")
        self.assertEqual(self.text(), before)
        self.assert_login(self.start())

        self.store.error = None
        config = self.start()
        with mock.patch("os.replace", side_effect=OSError("disk full")):
            self.assertEqual(config.move_login_to_store(), "refused")
        self.assertEqual(self.text(), before)
        self.assertEqual(self.store.entries, {}, "the copy in the store must go again")
        self.assertEqual(os.listdir(os.path.dirname(self.path)), ["DATA"])

    def test_a_refusal_is_not_asked_again_at_every_start(self):
        self.write()
        self.store.error = LOCKED
        self.assertEqual(self.start().move_login_to_store(), "refused")
        self.assertEqual(
            {key: value for key, value in self.saved().items() if key != "credential_storage_version"}, OLD_DATA)
        self.use_store(mock.Mock(side_effect=AssertionError("the store was asked again")))
        for _ in range(3):
            config = self.start()
            self.assert_login(config)
            self.assertIsNone(config.move_login_to_store())
            self.assertTrue(config.save())
        # Turning the setting on is asking for it.
        self.assertTrue(config.save_preferences({"use_keyring": True}))
        self.store.error = None
        self.use_store(lambda: self.store)
        config = self.start()
        self.assertEqual(config.move_login_to_store(), "moved")
        self.assert_no_secrets()

    def test_without_a_store_it_waits_for_one(self):
        self.write()
        self.no_store()
        config = self.start()
        self.assertEqual(config.move_login_to_store(), "unavailable")
        self.assertTrue(config.save())
        self.assert_login(self.start())
        self.use_store(lambda: self.store)
        self.assertEqual(self.start().move_login_to_store(), "moved")
        self.assert_no_secrets()

    def test_an_earlier_choice_of_the_store_is_kept(self):
        self.write()
        self.start().move_login_to_store()
        data = self.saved()
        del data["credential_storage_version"]  # As the app before v1 left it.
        for choice in (True, False):
            with open(self.path, "w") as target:
                json.dump({**data, "use_keyring": choice}, target)
            config = self.start()
            self.assert_login(config)
            self.assertEqual(config.data["use_keyring"], choice)
            self.assertIsNone(config.move_login_to_store())

    def test_signing_in_by_hand_moves_it_too(self):
        self.write()
        config = self.start()
        config.data["cookie"] = {"JSESSIONID": "SECRET-NEW"}
        self.assertTrue(config.save(commit_storage=True))
        self.assert_no_secrets()
        self.assert_login(self.start(), cookie={"JSESSIONID": "SECRET-NEW"})

    def test_going_back_to_an_older_app_and_forward_again(self):
        self.write()
        self.start().move_login_to_store()
        # An app that knows no secret_ref keeps the key and adds its own login.
        newer = {**self.saved(), **{key: OLD_DATA[key] for key in ("hashed_password", "csrf_token")},
                 "cookie": {"JSESSIONID": "SECRET-NEWER"}, "password": ""}
        with open(self.path, "w") as target:
            json.dump(newer, target)
        config = self.start()
        self.assert_login(config, cookie={"JSESSIONID": "SECRET-NEWER"})
        self.assertEqual(config.move_login_to_store(), "moved")
        self.assert_no_secrets()
        self.assertEqual(len(self.store.entries), 1, "the forgotten entry must go")
        self.assert_login(self.start(), cookie={"JSESSIONID": "SECRET-NEWER"})


class TestNewInstall(CredentialCase):
    def test_the_store_is_the_default(self):
        config = Config(file_name=self.path)
        self.assertFalse(config.load())
        config.data.update(LOGIN)
        self.assertTrue(config.save(commit_storage=True))
        self.assert_no_secrets()
        self.assert_login(self.start())

    def test_nothing_secret_is_written_unless_the_user_chooses_a_file(self):
        self.no_store()
        config = Config(file_name=self.path)
        config.load()
        config.save_preferences({"notification": False})
        config.data.update(LOGIN)
        self.assertFalse(config.save(commit_storage=True))
        self.assert_no_secrets()
        self.assertFalse(self.saved()["notification"])

        config.data["use_keyring"] = False
        self.assertTrue(config.save(commit_storage=True))
        self.assert_login(self.start())
        self.assertIsNone(self.start().move_login_to_store())

    def test_the_file_is_private(self):
        config = Config(file_name=self.path)
        with open(self.path, "w") as target:
            target.write("{}")
        if os.name == "posix":
            os.chmod(self.path, 0o666)
        config.data.update(LOGIN, use_keyring=False)
        self.assertTrue(config.save(commit_storage=True))
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
            return
        import win32api
        import win32con
        import win32security
        security = win32security.GetNamedSecurityInfo(
            self.path, win32security.SE_FILE_OBJECT, win32security.DACL_SECURITY_INFORMATION)
        user = win32security.GetTokenInformation(
            win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY),
            win32security.TokenUser)[0]
        acl = security.GetSecurityDescriptorDacl()
        self.assertEqual([acl.GetAce(index)[2] for index in range(acl.GetAceCount())], [user])
        self.assertTrue(security.GetSecurityDescriptorControl()[0] & win32security.SE_DACL_PROTECTED)

    def test_a_file_that_cannot_be_made_private_is_not_written(self):
        self.write(use_keyring=False, credential_storage_version=1)
        before = self.text()
        config = self.start()
        config.data["cookie"] = {"JSESSIONID": "SECRET-NEW"}
        with mock.patch("core.config.restrict_to_current_user", side_effect=OSError("denied")):
            self.assertFalse(config.save(commit_storage=True))
        self.assertEqual(self.text(), before)


class TestLongLogins(CredentialCase):
    """Windows only takes 1,280 characters per entry. Run as Windows on every system."""

    COOKIE = {"JSESSIONID": "SECRET" * 8, "CF_Authorization": "j" * 1800, "session": "ế" * 700}
    LONG = {"server_url": "https://clip.example.com/" + "p" * 900, "username": "người dùng " * 23, "cookie": COOKIE}

    def setUp(self):
        super().setUp()
        patch = mock.patch.object(secret_storage.sys, "platform", "win32")
        patch.start()
        self.addCleanup(patch.stop)

    def long_config(self):
        config = Config(file_name=self.path)
        config.data.update({**LOGIN, **self.LONG})
        return config

    def test_a_long_login_is_split_and_removed_whole(self):
        config = self.long_config()
        self.assertTrue(config.save(commit_storage=True))
        self.assertGreater(len(self.store.entries), 5)
        self.assertLessEqual(max(len(value) for value in self.store.entries.values()), 1280)
        config = self.start()
        self.assert_login(config, **self.LONG)
        config.data.update(LOGIN)
        self.assertTrue(config.save(commit_storage=True))
        self.assertEqual(len(self.store.entries), 1, "every part of the old login must go")
        self.assert_login(self.start())

    def test_a_failure_halfway_keeps_the_old_login(self):
        config = Config(file_name=self.path)
        config.data.update(LOGIN)
        self.assertTrue(config.save(commit_storage=True))
        text, entries = self.text(), dict(self.store.entries)
        for step in (1, 3, 8):
            self.store.asked, self.store.fail_at = 0, step
            config = self.start()
            config.data.update(self.LONG)
            self.assertFalse(config.save(commit_storage=True))
            self.assertEqual((self.text(), self.store.entries), (text, entries), f"failed at entry {step}")
            self.assert_login(self.start())

    def test_a_missing_part_is_reported_and_not_half_used(self):
        self.assertTrue(self.long_config().save(commit_storage=True))
        del self.store.entries[secret_storage.SERVICE, self.saved()["secret_ref"] + ".2"]
        config = Config(file_name=self.path)
        self.assertFalse(config.load())
        self.assertTrue(config.credential_load_error)
        self.assertIsNone(config.data["cookie"])

    def test_an_app_that_cannot_join_the_parts_asks_for_the_login(self):
        self.assertTrue(self.long_config().save(commit_storage=True))
        as_before = lambda ref: self.store.get_password(secret_storage.SERVICE, ref)
        with mock.patch.object(secret_storage, "get_password", as_before):
            config = Config(file_name=self.path)
            self.assertFalse(config.load())
        self.assertTrue(config.credential_load_error)


@unittest.skipUnless(sys.platform == "win32", "needs the real Windows Credential Manager")
class TestWindowsCredentialManager(CredentialCase):
    def setUp(self):
        super().setUp()
        mock.patch.stopall()
        # A name of its own, so a real login on this computer is never touched.
        patch = mock.patch.object(secret_storage, "SERVICE", f"ClipCascade test {uuid.uuid4().hex}")
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.clear)

    def entries(self):
        import win32cred
        return {item["UserName"]: item["TargetName"] for item in win32cred.CredEnumerate(None, 0) or []
                if secret_storage.SERVICE in item["TargetName"]}

    def clear(self):
        import win32cred
        for target in self.entries().values():
            win32cred.CredDelete(TargetName=target, Type=win32cred.CRED_TYPE_GENERIC)

    def test_one_entry_really_is_limited(self):
        store = secret_storage.backend()
        store.set_password(secret_storage.SERVICE, "fits", "x" * secret_storage.WINDOWS_ENTRY_CHARS)
        with self.assertRaises(Exception):
            store.set_password(secret_storage.SERVICE, "too-long", "x" * 1281)

    def test_an_old_login_moves(self):
        self.write()
        self.assertEqual(self.start().move_login_to_store(), "moved")
        self.assert_no_secrets()
        self.assertEqual(set(self.entries()), {self.saved()["secret_ref"]})
        self.assert_login(self.start())

    def test_a_long_login_is_kept_and_removed_whole(self):
        long = TestLongLogins.LONG
        config = Config(file_name=self.path)
        config.data.update({**LOGIN, **long})
        self.assertTrue(config.save(commit_storage=True))
        self.assertGreater(len(self.entries()), 5)
        config = self.start()
        self.assert_login(config, **long)
        config.data.update(LOGIN)
        self.assertTrue(config.save(commit_storage=True))
        self.assertEqual(set(self.entries()), {self.saved()["secret_ref"]})
        self.assert_login(self.start())

    def test_a_failure_halfway_keeps_the_old_login(self):
        config = Config(file_name=self.path)
        config.data.update(LOGIN)
        self.assertTrue(config.save(commit_storage=True))
        text, entries = self.text(), set(self.entries())
        from keyring.backends.Windows import WinVaultKeyring
        real = WinVaultKeyring.set_password
        written = []

        def breaks_at_the_fourth(store, service, name, value):
            if len(written) == 3:
                raise OSError("failed halfway")
            real(store, service, name, value)
            written.append(name)

        config = self.start()
        config.data.update(TestLongLogins.LONG)
        with mock.patch.object(WinVaultKeyring, "set_password", breaks_at_the_fourth):
            self.assertFalse(config.save(commit_storage=True))
        self.assertEqual(len(written), 3)
        self.assertEqual((self.text(), set(self.entries())), (text, entries))
        self.assert_login(self.start())


try:
    import aiortc  # noqa: F401
    from core import application
except Exception:
    if v1_support.REAL_DEPS:
        raise
    application = None


@unittest.skipIf(application is None, "needs the app's packages")
class TestWhatTheUserIsTold(CredentialCase):
    def setUp(self):
        super().setUp()
        i18n.set_language("en")
        self.shown, self.answers = [], []
        case = self

        class Dialog:
            def __init__(self, message, msg_type="", actions=None, **_):
                self.message, self.actions, self.result = message, actions, None

            def mainloop(self):
                case.shown.append(self.message)
                if self.actions:
                    self.result = case.answers.pop(0)
                    case.assertIn(self.result, [None, *(value for _, value in self.actions)])

        patch = mock.patch.object(application, "CustomDialog", Dialog)
        patch.start()
        self.addCleanup(patch.stop)

    def run_app(self, manual_login=False, **data):
        app = application.Application.__new__(application.Application)
        app.config = self.start()
        app.config.data.update(data)
        self.shown.clear()
        app.save_login(manual_login)
        return app.config

    def message(self, key):
        return i18n.STRINGS["en"][key]

    def test_a_move_is_told_once(self):
        self.write()
        self.run_app()
        self.assertEqual(self.shown, [self.message("login_moved")])
        self.assert_no_secrets()
        self.run_app()
        self.assertEqual(self.shown, [])

    def test_a_move_by_signing_in_is_told_too(self):
        self.write()
        self.run_app(manual_login=True, cookie={"JSESSIONID": "SECRET-NEW"})
        self.assertEqual(self.shown, [self.message("login_moved")])

    def test_a_refusal_is_told_once(self):
        self.write()
        self.store.error = LOCKED
        self.run_app()
        self.assertEqual(self.shown, [self.message("login_stays_refused")])
        self.run_app()
        self.assertEqual(self.shown, [])
        self.assert_login(self.start())

    def test_a_missing_store_is_told_once_and_used_when_it_appears(self):
        self.write()
        self.no_store()
        self.run_app()
        self.assertEqual(self.shown, [self.message("login_stays_unavailable")])
        self.run_app()
        self.assertEqual(self.shown, [])
        self.assert_login(self.start())
        self.use_store(lambda: self.store)
        self.run_app()
        self.assertEqual(self.shown, [self.message("login_moved")])

    def test_a_new_install_without_a_store_asks_before_using_a_file(self):
        self.no_store()
        question = self.message("login_storage_question")
        for answers in ([None], ["skip"], ["retry", "retry", "skip"]):
            self.answers = list(answers)
            self.run_app(manual_login=True, **LOGIN)
            self.assertEqual(self.shown, [question] * len(answers))
            self.assert_no_secrets()
        self.answers = ["file"]
        self.run_app(manual_login=True, **LOGIN)
        self.assertEqual(self.shown, [question])
        self.assert_login(self.start())
        self.run_app()
        self.assertEqual(self.shown, [])

    def test_trying_again_can_work(self):
        self.store.error = LOCKED
        self.answers = ["retry"]
        original = self.store._check

        def unlocked_the_second_time():
            try:
                original()
            finally:
                self.store.error = None

        with mock.patch.object(self.store, "_check", unlocked_the_second_time):
            self.run_app(manual_login=True, **LOGIN)
        self.assertEqual(self.answers, [])
        self.assert_no_secrets()
        self.assert_login(self.start())

    def test_the_terminal_asks_the_same_question(self):
        from cli import info
        self.no_store()
        printed = []
        with mock.patch.object(application, "CustomDialog", info.CustomDialog), \
                mock.patch.object(info, "Echo", lambda *words: printed.append(" ".join(words))), \
                mock.patch("builtins.input", side_effect=["3"]):
            self.run_app(manual_login=True, **LOGIN)
        self.assertIn("not encrypted", printed[0])
        self.assertIn("3. Save in a file", printed)
        self.assert_login(self.start())

    def test_the_log_holds_no_secrets(self):
        self.write()
        self.store.error = LOCKED
        with self.assertLogs(level=logging.DEBUG) as logs:
            self.run_app()
        self.assert_no_secrets("\n".join(logs.output))


if __name__ == "__main__":
    unittest.main()
