"""What this device remembers of the names it signed in with, whatever happens to the login (docs/v1/KEYS.md, section 6).

config.data["accountNotes"] = {"lan": {"v": 2, "replaced": ["<keyId>", …], "keyId": "<the last one>", "at": "<where>"}}

"keyId" and "at" say which key this device had last and at which address. They stay after signing out, because only
then can a key be seen to have been replaced. Nothing here is secret.
"""
from urllib.parse import urlsplit

MOST_NAMES = 100
MOST_REPLACED = 20
_PORTS = {"http": 80, "https": 443}


def _all(notes):
    return notes if isinstance(notes, dict) else {}


def _place(url):
    """An address without its scheme: a server that begins to use https is still the same one."""
    parts = urlsplit(url.strip().rstrip("/"))
    port = "" if parts.port in (None, _PORTS.get(parts.scheme.lower())) else f":{parts.port}"
    return f"{(parts.hostname or '').lower()}{port}{parts.path}"


def of(config, username):
    """{"v", "replaced"} for a name that has signed in here, otherwise None."""
    note = _all(config.data.get("accountNotes")).get(username.strip())
    if not isinstance(note, dict) or note.get("v") not in (1, 2):
        return None
    replaced = note.get("replaced")
    return {**note, "replaced": replaced if isinstance(replaced, list) else []}


def signed_in(config, version, key_id=None):
    """A sign-in worked. Kept at once, because it is about more than this login."""
    name = config.data["username"].strip()
    notes = dict(_all(config.data.get("accountNotes")))
    note = of(config, name) or {"v": version, "replaced": []}
    notes.pop(name, None)  # The newest name stands last.
    note["v"] = max(note["v"], version)
    if key_id is not None:
        place, before = _place(config.data["server_url"]), note.get("keyId")
        if before and before != key_id and note.get("at") == place:
            note["replaced"] = [*(one for one in note["replaced"] if one != before), before][-MOST_REPLACED:]
        note.update(keyId=key_id, at=place)
    notes[name] = note
    while len(notes) > MOST_NAMES:
        others = [one for one in notes if one != name]
        del notes[next((one for one in others if (of(config, one) or {"v": 1})["v"] == 1), others[0])]
    if notes != config.data.get("accountNotes"):
        config.save_preferences({"accountNotes": notes})
        config.data["accountNotes"] = notes  # Also when the file could not be written.


def at_new_address(notes, old, new):
    """The same server is somewhere else now."""
    before = _place(old)
    return {name: {**note, "at": _place(new)} if isinstance(note, dict) and note.get("at") == before else note
            for name, note in _all(notes).items()}
