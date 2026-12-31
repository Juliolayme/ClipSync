"""Before every connection: does the server still know this login, and as the kind of account it was made for?

The table of docs/v1/KEYS.md, section 6. Asked by the clipboard's connection and by the one for files.
"""
from account.client import OLDER_SERVER, AccountClient, LoginEnded, NoAnswer
from utils.server_discovery import SignInNeeded


class AccountChanged(SignInNeeded):
    """The password or the key is another one now, so this login is worth nothing any more."""


class ServerTooOld(SignInNeeded):
    """Another version of the server was put back, which does not know this account's key. It may be updated again."""


def check(config):
    """Returns whether the account could move to a key of its own. Raises SignInNeeded, or ConnectionError when it is not known."""
    kid = config.data.get("accountKeyId") if config.data.get("accountKey") else None
    try:
        found = AccountClient(config).protection()
    except LoginEnded:
        raise SignInNeeded("The server asks to sign in again") from None
    except NoAnswer as error:
        raise ConnectionError(f"The server does not say how the account is protected ({error})") from None
    if found == OLDER_SERVER:
        if kid is not None:
            raise ServerTooOld("The server does not know the account's key")
        return False
    if found != ((1, None) if kid is None else (2, kid)):
        raise AccountChanged("The account has another password or key now")
    return kid is None
