"""Say why nothing arrives when the devices of one account encrypt differently."""
import logging
import threading

from account.packets import OtherKey
from i18n import t
from utils.log_safe import kind_of


class WrongEncryptionKey(ValueError):
    """The content was encrypted with another password, or with other encryption settings."""


class EncryptionDiffers(ValueError):
    """One device encrypts and the other does not."""


def open_envelope(payload, encrypted):
    """The parts of an encrypted text message, or None where the devices agree on no encryption."""
    from utils.cipher_manager import CipherManager  # That module needs the errors above.

    envelope = None
    # Reading every plain message as JSON would be wasteful, so look for the name first.
    if encrypted or (isinstance(payload, str) and '"ciphertext"' in payload[:2000] + payload[-2000:]):
        try:
            envelope = CipherManager.decode_from_json_string(payload)
        except (ValueError, TypeError, AttributeError, RecursionError):
            pass
        if envelope is not None and (
                envelope.keys() != {"nonce", "ciphertext", "tag"} or len(envelope["tag"]) != 16):
            envelope = None
    if encrypted != (envelope is not None):
        raise EncryptionDiffers("Encryption settings differ between devices")
    return envelope


class UnreadableNotice:
    """Tells the user once per connection, however many items cannot be read."""

    def __init__(self, notification_manager):
        self._notification_manager = notification_manager
        self._told = False

    def reset(self):
        self._told = False

    def tell(self, error):
        """Return whether this error is about different settings."""
        if isinstance(error, WrongEncryptionKey):
            message = t("notify_key_differs")
        elif isinstance(error, EncryptionDiffers):
            message = t("notify_encryption_differs")
        elif isinstance(error, OtherKey):
            message = t("notify_other_key")
        else:
            return False
        if self._told:
            return True
        self._told = True
        logging.error("Cannot read what another device sent: %s", kind_of(error))
        # Some systems take a while to show a notification; the connection must not wait.
        threading.Thread(
            target=self._notification_manager.notify,
            kwargs={"title": t("notify_unreadable"), "message": message, "preference": None}, daemon=True,
        ).start()
        return True
