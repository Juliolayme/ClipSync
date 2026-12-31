"""What devices know about each other's pinned items, and which of two opinions counts (docs/v1/PINS.md, section 2).

A table is {id: Entry as a dict}: "n" goes up with each change by a person, "p" is 1 for pinned, "row" is the item of
the history here or None, "gone" means pinned elsewhere but cleared here, "size" is that of the content in bytes.
Plain functions on plain values, the same as in PinRules.js; docs/v1/pins_vectors.json holds both to it.
"""
import base64
import hashlib
import re

MAX_TEXT = 1_000_000  # Bytes.
MAX_IMAGE = 10 * 1024 * 1024
MAX_IMAGES = 100 * 1024 * 1024  # Of all pinned images together that this device takes in.
MAX_PINNED = 1000
MAX_UNPINNED = 1000  # How many are remembered, for devices that were away.
MAX_NUMBER = 2 ** 31
PAGE = 500
PART = 30_000  # Can be divided by 3, so that the parts are also parts of one Base64 text.
PARTS = 8  # For one question.
MAX_AGE = 10 * 365 * 24 * 60 * 60
PINNED, HAVE = 1, 2
_ID = re.compile(r"[ti][A-Za-z0-9_-]{43}")
_SUM = re.compile(r"[A-Za-z0-9_-]{43}")


def digest(content):
    return base64.urlsafe_b64encode(hashlib.sha256(content).digest()).decode("ascii").rstrip("=")


def name_of(kind, content):
    """The id of this content; None for what is too large to be sent."""
    return kind[0] + digest(content) if fits(kind[0], len(content)) else None


def kind_of(pin_id):
    return "text" if pin_id[0] == "t" else "image"


def fits(pin_id, size):
    return 0 < size <= (MAX_TEXT if pin_id[0] == "t" else MAX_IMAGE)


# Changes by a person on this device -------------------------------------------------

def _put(table, pin_id, **entry):
    """The latest change goes to the end, so that the oldest ones can be forgotten first."""
    table.pop(pin_id, None)
    table[pin_id] = entry


def pinned_count(table):
    return sum(entry["p"] for entry in table.values())


def pin(table, pin_id, row, size):
    """Returns False when there are too many."""
    entry = table.get(pin_id)
    if entry is not None and entry["p"] and not entry["gone"]:
        entry["row"] = row
        return True
    if (entry is None or not entry["p"]) and pinned_count(table) >= MAX_PINNED:
        return False
    _put(table, pin_id, n=min(entry["n"] + 1, MAX_NUMBER) if entry else 1, p=1, row=row, gone=False, size=size)
    return True


def unpin(table, pin_id, keep_row=True):
    entry = table[pin_id]
    if entry["p"]:
        _put(table, pin_id, n=min(entry["n"] + 1, MAX_NUMBER), p=0, row=entry["row"], gone=False, size=entry["size"])
        _forget_oldest(table)
    if not keep_row:
        table[pin_id]["row"] = None


def clear(table):
    """Everything is deleted here, and only here."""
    for entry in table.values():
        entry["row"], entry["gone"] = None, bool(entry["p"])


def _forget_oldest(table):
    unpinned = [pin_id for pin_id, entry in table.items() if not entry["p"]]
    for pin_id in unpinned[:-MAX_UNPINNED]:
        del table[pin_id]


# What another device says -----------------------------------------------------------

def is_newer(n, p, entry):
    return entry is None or (n, p) > (entry["n"], entry["p"])


def take(table, pin_id, n, p, size):
    """Believe the other device if its entry is the newer one. Returns whether anything changed."""
    entry = table.get(pin_id)
    if not is_newer(n, p, entry) or p and not (entry and entry["p"]) and pinned_count(table) >= MAX_PINNED:
        return False
    _put(table, pin_id, n=n, p=p, row=entry["row"] if entry else None, gone=False, size=size)
    if not p:
        _forget_oldest(table)
    return True


def is_wanted(entry):
    """Pinned, and the content is not here yet."""
    return bool(entry["p"]) and entry["row"] is None and not entry["gone"]


def images_size(table):
    """Of the pinned images that are here."""
    return sum(entry["size"] for pin_id, entry in table.items() if pin_id[0] == "i" and entry["p"] and entry["row"] is not None)


def has_room(table, pin_id):
    return pin_id[0] == "t" or images_size(table) + table[pin_id]["size"] <= MAX_IMAGES


# Messages ---------------------------------------------------------------------------

def as_state(table, give=lambda pin_id: True):
    """The table as it is sent. `give` says for an id whether its content may be had from here."""
    return [[pin_id, entry["n"],
             (PINNED if entry["p"] else 0) | (HAVE if entry["p"] and entry["row"] is not None and give(pin_id) else 0),
             entry["size"]] for pin_id, entry in table.items()]


def pages(state, ask=False):
    """The messages for a table: at least one, and only the last one asks."""
    starts = range(0, max(1, len(state)), PAGE)
    return [{"op": "pins", "state": state[start:start + PAGE], **({"ask": True} if ask and start == starts[-1] else {})}
            for start in starts]


def _whole(value, least, most):
    return type(value) is int and least <= value <= most


def is_id(value):
    return isinstance(value, str) and _ID.fullmatch(value) is not None


def _read_entry(value):
    if (not isinstance(value, list) or len(value) != 4 or not is_id(value[0]) or not _whole(value[1], 1, MAX_NUMBER)
            or not _whole(value[2], 0, 3) or value[2] == HAVE or not _whole(value[3], 0, MAX_IMAGE)
            or not fits(value[0], value[3])):
        return None
    return value


def read(body):
    """A message as it can be relied on, as ("state", entries, ask), ("get", id, at), ("part", body, bytes) or
    ("none", id). None for one that makes no sense; entries that make none are left out."""
    if isinstance(body.get("state"), list):
        entries = [entry for entry in map(_read_entry, body["state"][:2 * PAGE]) if entry is not None]
        return "state", entries, body.get("ask") is True
    if "get" in body:
        at = body.get("at")
        return ("get", body["get"], at) if is_id(body["get"]) and _whole(at, 0, MAX_IMAGE) and at % PART == 0 else None
    if "none" in body:
        return ("none", body["none"]) if is_id(body["none"]) else None
    if "part" in body:
        return _read_part(body)
    return None


def _read_part(body):
    pin_id, at, size, check, data = (body.get(name) for name in ("part", "at", "size", "sum", "data"))
    if (not is_id(pin_id) or not _whole(size, 1, MAX_IMAGE) or not fits(pin_id, size) or not _whole(at, 0, size - 1)
            or at % PART or not _whole(body.get("age"), 0, MAX_AGE) or not isinstance(check, str)
            or not _SUM.fullmatch(check) or not isinstance(data, str)):
        return None
    try:
        content = base64.b64decode(data, validate=True)
    except ValueError:
        return None
    return ("part", body, content) if len(content) == min(PART, size - at) else None


def parts(pin_id, content, at, age):
    """The answer to one question. The `sum` is worked out here, so ask once for each PARTS."""
    shared = {"op": "pins", "part": pin_id, "size": len(content), "sum": digest(content),
              "age": min(MAX_AGE, max(0, int(age)))}
    return [{**shared, "at": start, "data": base64.b64encode(content[start:start + PART]).decode("ascii")}
            for start in range(at, min(len(content), at + PARTS * PART), PART)]
