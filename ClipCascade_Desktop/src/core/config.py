import base64
import json
import os
import re
import tempfile
import uuid
from core.constants import *
from account import notes
from utils import secret_storage
from utils.private_file import restrict_to_current_user


class Config:
    OLDER_SECRET_FIELDS = ("hashed_password", "cookie", "password", "csrf_token")
    # An account with a key of its own (docs/v1/KEYS.md, section 6). Its cookie is saved under a name of its own too,
    # so that an older version of the app asks for a sign-in instead of sending what nobody can read.
    SECRET_FIELDS = (*OLDER_SECRET_FIELDS, "accountKey", "accountKeyId")
    NO_LOGIN = {"hashed_password": None, "cookie": None, "password": "", "csrf_token": "", "accountKey": None, "accountKeyId": None}
    # Version 1 records a real choice in use_keyring. Before it, every DATA file
    # said false because that was the default, so false does not prove a choice.
    CREDENTIAL_STORAGE_VERSION = 1
    DEVICE_PREFERENCE_FIELDS = frozenset({
        "notification", "update_notifications", "download_notifications", "clipboard_notifications", "save_password",
        "max_clipboard_size_local_limit_bytes", "clipboard_limit_display",
        "enable_image_sharing", "enable_file_sharing", "default_file_download_location",
        "send_clipboard", "receive_clipboard",
        "hide_login_success_dialog", "use_keyring",
        "language", "history_enabled", "history_hotkey",
        "receive_files", "device_name", "sync_pins", "update_choice", "pause", "program_rules", "plain_text_hotkey",
        "sensitive_content", "paste_on_enter",
        "server_id", "server_known", "server_known_at", "accountNotes",
        "held_over", "held_told",
    })

    def __init__(self, file_name=DATA_FILE_NAME):
        self.file_name = file_name
        self.data = {
            "cipher_enabled": True,
            "server_url": "http://localhost:8080",
            "websocket_url": "",
            "username": "",
            "hashed_password": None,
            "cookie": None,
            "accountKey": None,  # As base64url. Its presence says that this login is one with a key of its own.
            "accountKeyId": None,
            "accountNotes": {},  # What this device knows about each name it signed in with (account/notes.py)
            "login_ended": "",  # Why the last login was given up, for the sign-in window after a restart.
            "maxsize": None,
            "hash_rounds": 664937,
            "salt": "",
            "csrf_token": "",
            "notification": True,
            "update_notifications": True,
            "download_notifications": True,
            "clipboard_notifications": False,
            "hide_login_success_dialog": False,
            "save_password": False,
            "use_keyring": True,
            "credential_storage_version": self.CREDENTIAL_STORAGE_VERSION,
            "login_in_file_explained": False,  # The notice that no credential store was found.
            "password": "",
            "max_clipboard_size_local_limit_bytes": None,
            "clipboard_limit_display": None,
            "send_clipboard": True,
            "receive_clipboard": True,
            "enable_image_sharing": True,
            "enable_file_sharing": True,
            "default_file_download_location": "",
            "server_mode": "P2S",
            "stun_url": "",
            "ssl_ca_bundle": "",
            "language": "auto",  # auto, en or vi
            "history_enabled": True,
            "history_hotkey": "Ctrl+Alt+H",  # Windows only; leave empty to turn it off
            "plain_text_hotkey": "",  # Windows only; off unless the user turns it on
            "paste_on_enter": True,  # Windows only: in the history, opened with its shortcut (utils/paste.py)
            "pause": None,  # Until when nothing is read or sent by itself (utils/pause.py)
            "program_rules": [],  # Programs whose copies stay here: {"name", "keep"} (utils/programs.py)
            "sensitive_content": "hide",  # Codes, card numbers and keys: hide, skip or normal (utils/sensitive.py)
            "sync_pins": True,  # Pinned items of the history are the same on all devices (pins/service.py)
            "receive_files": True,  # Files sent straight from the user's other devices
            "update_choice": {},  # The newer version the user was told about, and what they said (utils/update_checker.py)
            "held_over": [],  # [id, result] of files kept by the server that this device is done with (held/service.py)
            "held_told": [],  # The same of those sent from here whose end the user has heard of
            "device_name": "",  # What those devices call this one; empty for the computer's name
        }
        # The server at home, to find it again when its address changes (finding/home_server.py).
        self.data.update(server_id="", server_known="", server_known_at="", server_url_before="")
        self._saved_data = self.data.copy()
        self._secret_ref = None
        self._stale_ref = None  # An entry that an older version of the app no longer used.
        self._credentials_unavailable = False
        self.store_unavailable = False  # Why the last save failed: no store, rather than a refusal.
        self.credential_load_error = None

    @property
    def credentials_use_keyring(self):
        """Where the existing saved login lives, independently of the next choice."""
        return bool(self._secret_ref)

    @property
    def login_should_move(self):
        """The saved login is in the DATA file, but belongs in the credential store."""
        return (
            self._secret_ref is None and not self._credentials_unavailable
            and self.data["use_keyring"] and any(self._saved_data[key] for key in self.SECRET_FIELDS)
        )

    def move_login_to_store(self):
        """Move a login that is still in the DATA file. Any failure leaves the file as it was.

        Returns None (nothing to do), "moved", "unavailable" (no credential store now, tried again
        at the next start) or "refused" (kept in the file, and not tried again until the user asks).
        """
        if not self.login_should_move:
            return None
        if self.save(commit_storage=True):
            return "moved"
        if self.store_unavailable:
            return "unavailable"
        self.save_preferences({"use_keyring": False})
        return "refused"

    def save(self, *, commit_storage=False):
        """
        Save login data, applying a pending storage choice only after manual login.
        Return False if preferences or credentials cannot be saved.
        """
        saved = self.data.copy()
        if saved["accountKey"]:
            saved.update(hashed_password=None, password="")
        use_keyring = saved["use_keyring"] if commit_storage else self.credentials_use_keyring
        if commit_storage:
            saved["credential_storage_version"] = self.CREDENTIAL_STORAGE_VERSION
        if not use_keyring:
            return self._save_and_keep_version(saved, use_keyring=False)
        if not saved["cipher_enabled"]:
            saved["hashed_password"] = None
        if not saved["save_password"] or saved["cipher_enabled"]:
            saved["password"] = ""
        if self._save_and_keep_version(saved, use_keyring=True):
            return True
        if self._secret_ref is None and not self._credentials_unavailable and not any(
            self._saved_data[key] for key in self.SECRET_FIELDS
        ) and any(
            saved[key] for key in self.SECRET_FIELDS
        ):
            # A desktop without an available keyring can still keep preferences.
            # Never use this fallback to overwrite credentials from an older install.
            saved.update(self.NO_LOGIN)
            self._save_data(saved, use_keyring=True)
            # Saving preferences alone does not mean the login was saved.
            return False
        return False

    def _save_and_keep_version(self, saved, *, use_keyring):
        if not self._save_data(saved, use_keyring=use_keyring):
            return False
        self.data["credential_storage_version"] = saved["credential_storage_version"]
        return True

    def save_preferences(self, updates):
        """Persist only device preferences, preserving the last saved login settings."""
        if not updates.keys() <= self.DEVICE_PREFERENCE_FIELDS:
            raise ValueError("Only device preferences can be saved independently")
        only_storage_choice = updates.keys() == {"use_keyring"}
        if "use_keyring" in updates:
            updates = {**updates, "credential_storage_version": self.CREDENTIAL_STORAGE_VERSION}
        if only_storage_choice or self._credentials_unavailable:
            # Preferences can still be saved while recovering a failed login.
            # Read the persisted document, not the incomplete saved snapshot or
            # a pending manual login. Keep its credential reference and login
            # fields intact, without accessing the unavailable credential store.
            try:
                if os.path.isfile(self.file_name):
                    with open(self.file_name, "r") as source:
                        saved = json.load(source)
                    saved.update(updates)
                    self._write_data_file(saved)
                    self._saved_data.update(updates)
                else:
                    saved = self._saved_data.copy()
                    saved.update(updates)
                    if not self._save_data(saved, use_keyring=self.credentials_use_keyring):
                        return False
                self.data.update(updates)
                return True
            except Exception as error:
                logging.error("Could not save device preferences (%s)", type(error).__name__)
                return False
        saved = self._saved_data.copy()
        saved.update(updates)
        if not saved["save_password"]:
            saved["password"] = ""
        if self._save_data(saved, use_keyring=self.credentials_use_keyring):
            self.data.update(updates)
            # Only the saved snapshot is cleared above. The CLI may already
            # hold a newly typed password needed for the pending login.
            return True
        return False

    def change_server_address(self, url):
        """The server has moved. What is saved follows, but a login that is not saved stays so."""
        moved = {"server_url": url, "server_url_before": self.data["server_url"].rstrip("/"), "server_known_at": url,
                 "accountNotes": notes.at_new_address(self.data["accountNotes"], self.data["server_url"], url)}
        is_saved = self._saved_data["cookie"] and all(
            self._saved_data[key] == self.data[key] for key in ("cookie", "username", "server_url"))
        self.data.update(moved)
        return not is_saved or self._save_data(
            {**self._saved_data, **moved}, use_keyring=self.credentials_use_keyring)

    def redacted_summary(self):
        """Return a safe copy of configuration with all secret fields redacted for logging."""
        summary = {}
        for key, value in self.data.items():
            if key in self.SECRET_FIELDS:
                summary[key] = "[REDACTED]" if value else None
            else:
                summary[key] = value
        return summary

    def _write_data_file(self, data):
        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", dir=os.path.dirname(os.path.abspath(self.file_name)), delete=False,
            ) as target:
                temporary_path = target.name
                restrict_to_current_user(temporary_path)
                json.dump(data, target, indent=4)
            os.replace(temporary_path, self.file_name)
        finally:
            if temporary_path and os.path.exists(temporary_path):
                os.unlink(temporary_path)

    def _save_data(self, data, *, use_keyring):
        # A failed read must not turn an empty in-memory login into deletion of
        # the existing entry. A successful manual login can save new secrets.
        self.store_unavailable = False
        if self._credentials_unavailable and not any(data[key] for key in self.SECRET_FIELDS):
            return False
        old_ref = self._secret_ref
        new_ref = old_ref
        store = None
        new_entry_written = False
        new_entry_verified = False
        try:
            temp = data.copy()
            secrets = self._to_be_saved({key: temp.pop(key) for key in self.SECRET_FIELDS})
            if not use_keyring:
                # The user chose the DATA file, or the login is still there. Base64
                # is only serialization for the derived key, not encryption.
                if isinstance(secrets["hashed_password"], bytes):
                    secrets["hashed_password"] = base64.b64encode(secrets["hashed_password"]).decode("ascii")
                temp.update(secrets)
                new_ref = None
            elif any(secrets.values()):
                if old_ref is None or self._credentials_unavailable or any(
                    data[key] != self._saved_data[key]
                    for key in (*self.SECRET_FIELDS, "server_url", "username")
                ):
                    if isinstance(secrets["hashed_password"], bytes):
                        secrets["hashed_password"] = base64.b64encode(secrets["hashed_password"]).decode("ascii")
                    store = secret_storage.backend()
                    new_ref = uuid.uuid4().hex
                    value = json.dumps({
                        "server_url": data["server_url"],
                        "username": data["username"],
                        "secrets": secrets,
                    })
                    secret_storage.set_password(store, new_ref, value)
                    new_entry_written = True
                    if secret_storage.get_password(new_ref) != value:
                        raise RuntimeError("Credential store did not retain the new entry")
                    new_entry_verified = True
                temp["secret_ref"] = new_ref
            else:
                new_ref = None
            self._write_data_file(temp)
            self._secret_ref = new_ref
            self._credentials_unavailable = False
            self.credential_load_error = None
            self._saved_data = data.copy()
            if old_ref and old_ref != new_ref:
                self._delete_secret(old_ref, store)
            if self._stale_ref and new_ref:
                self._delete_secret(self._stale_ref, store)
                self._stale_ref = None
            return True
        except Exception as e:
            # A failed access/verification may mean the user just denied a
            # prompt. Do not immediately ask again through a delete operation.
            if new_entry_verified:
                self._delete_secret(new_ref, store)
            elif new_entry_written:
                logging.warning(
                    "A new credential-store entry could not be verified; "
                    "leaving it untouched to avoid another access prompt"
                )
            self.store_unavailable = (
                isinstance(e, secret_storage.StoreUnavailable) or secret_storage.is_service_unavailable(e))
            logging.error("Could not save ClipCascade data (%s)", type(e).__name__)
            return False

    @staticmethod
    def _to_be_saved(secrets):
        """One of the two kinds of login. What the other one uses is empty, or not there at all."""
        if not secrets["accountKey"]:
            del secrets["accountKey"], secrets["accountKeyId"]
            return secrets
        return {**secrets, "hashed_password": None, "password": "", "cookie": None, "accountCookie": secrets["cookie"]}

    @staticmethod
    def _from_saved(secrets):
        cookie = secrets.pop("accountCookie", None)
        # A cookie in the old place is newer: an older version, used again for a while, has signed in there.
        if secrets.get("cookie") or not (cookie and secrets.get("accountKey") and secrets.get("accountKeyId")):
            secrets.update(accountKey=None, accountKeyId=None)
        else:
            secrets["cookie"] = cookie
        return secrets

    @staticmethod
    def _delete_secret(ref, store=None):
        try:
            secret_storage.delete_password(store if store is not None else secret_storage.backend(), ref)
        except Exception as e:
            logging.warning("Could not remove an old credential-store entry (%s)", type(e).__name__)

    def load(self):
        """
        Load data from file
        """
        self.credential_load_error = None
        reading_keyring = False
        if os.path.isfile(self.file_name):
            try:
                with open(self.file_name, "r") as f:
                    file_data = json.load(f)
                self._secret_ref = file_data.pop("secret_ref", None)
                reading_keyring = self.credentials_use_keyring
                legacy = {
                    key: file_data.pop(key) for key in (*self.SECRET_FIELDS, "accountCookie") if key in file_data}
                if self._secret_ref and any(legacy.get(key) for key in self.OLDER_SECRET_FIELDS):
                    # An older version, used again for a while, knows nothing of the
                    # entry and saved a newer login in the file.
                    self._stale_ref, self._secret_ref = self._secret_ref, None
                    reading_keyring = False
                file_data.setdefault("use_keyring", False)
                if not file_data.get("credential_storage_version"):
                    # Only a chosen credential store ever wrote secret_ref. Otherwise the
                    # false in the file is the old default: move the login, if there is one.
                    waiting = not self._secret_ref and any(legacy.values())
                    file_data["credential_storage_version"] = 0 if waiting else self.CREDENTIAL_STORAGE_VERSION
                    if not self._secret_ref and file_data["use_keyring"] is False:
                        file_data["use_keyring"] = True
                self.data.update(file_data)
                loaded = self.data.copy()
                loaded.update(self.NO_LOGIN)
                if not isinstance(loaded["use_keyring"], bool):
                    raise ValueError("Invalid credential storage preference")
                if self._secret_ref:
                    value = secret_storage.get_password(self._secret_ref)
                    if value is None:
                        self.credential_load_error = "The saved credential entry could not be found."
                        raise RuntimeError("Saved credentials are unavailable")
                    entry = json.loads(value)
                    if entry["server_url"] != loaded["server_url"] or entry["username"] != loaded["username"]:
                        self._secret_ref = None
                        raise ValueError("Saved credentials belong to a different login")
                    secrets = self._from_saved(entry["secrets"])
                    loaded.update({key: secrets[key] for key in self.SECRET_FIELDS if key in secrets})
                else:
                    loaded.update(self._from_saved(legacy))
                if loaded.get("hashed_password"):
                    loaded["hashed_password"] = base64.b64decode(loaded["hashed_password"])
                self.data = loaded
                self._saved_data = loaded.copy()
                self._credentials_unavailable = False
                return True
            except Exception as e:
                self._credentials_unavailable = True
                self.data.update(self.NO_LOGIN)
                if self.credential_load_error is None:
                    self.credential_load_error = (
                        "The credential service is unavailable."
                        if secret_storage.is_service_unavailable(e)
                        else (
                            "Saved login data could not be read. The credential store may be locked, "
                            "access may have been denied or cancelled, or the saved data may be invalid."
                            if reading_keyring
                            else "The saved DATA file could not be read or contains invalid login data."
                        )
                    )
                self._saved_data = self.data.copy()
                logging.warning("Could not load saved ClipCascade credentials (%s)", type(e).__name__)
        return False

    @staticmethod
    def convert_to_websocket_url(input_url: str, endpoint: str = None) -> str:
        if not input_url or not isinstance(input_url, str):
            raise ValueError("Invalid URL provided")

        # Trim whitespace, remove trailing slashes, and convert to lowercase
        input_url = re.sub(r"/+$", "", input_url.strip()).lower()

        # Determine protocol and convert
        if input_url.startswith("https://"):
            ws_url = input_url.replace("https://", "wss://", 1)
        elif input_url.startswith("http://"):
            ws_url = input_url.replace("http://", "ws://", 1)
        else:
            raise ValueError(f"Unsupported protocol in URL: {input_url}")

        if endpoint is not None:
            # Append the WebSocket endpoint and remove any trailing slash
            ws_url += endpoint
            ws_url = re.sub(r"/+$", "", ws_url)

        return ws_url
