"""What the end-to-end check asks about the login of a running app, or of a computer without a window."""
import gc


def account(config, transport, service):
    """Everything here may be shown in a log."""
    lines = [transport.active and getattr(transport.active, "_line", None), service and service.signals.line]
    dropped = {}
    for where, line in zip(("clipboard", "files"), lines):
        if line is not None:
            with line._receiving:
                dropped[where] = dict(line._dropped)
    return {
        "keyId": config.data["accountKeyId"], "own_key": bool(config.data["accountKey"]),
        "older_login": bool(config.data["hashed_password"]), "connected": bool(transport.is_connected),
        "stopped_for": transport.stopped_for, "can_move": transport.can_move, "dropped": dropped,
        "note": (config.data["accountNotes"] or {}).get(config.data["username"]), "ended": config.data["login_ended"] or transport.ended,
        "mode": config.data["server_mode"], "peers": transport.managers["P2P"].live_connections}


def secrets(config):
    """Only for looking whether one of them is in a log."""
    return [text for text in (config.data["accountKey"], *(config.data["cookie"] or {}).values()) if text]


def question():
    """What the sign-in window asks. Reads no widget: this is another thread than Tk's."""
    for thing in gc.get_objects():
        if type(thing).__name__ == "LoginForm":
            page = getattr(thing, "question_page", None)
            return page.kind if page is not None else None
    return None
