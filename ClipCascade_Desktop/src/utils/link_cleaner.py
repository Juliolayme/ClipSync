"""Take the parts of a web address away that only follow people. Nothing here asks the network."""
import re
from urllib.parse import unquote_plus, urlsplit

from utils.link_rules import EVERYWHERE, LEAVE_ALONE, SITES

_ONE_ADDRESS = re.compile(r"https?://[^\s<>\"]+", re.IGNORECASE)


def is_web_address(text):
    """Whether this is one web address and nothing else, apart from space around it."""
    return bool(_ONE_ADDRESS.fullmatch(text.strip()))


def _matches(name, patterns):
    return any(name.startswith(pattern[:-1].lower()) if pattern.endswith("*") else name == pattern.lower()
               for pattern in patterns)


def _name(part):
    return unquote_plus(part.split("=", 1)[0]).lower()


def clean(text):
    """{old, new, gone} with the names of what goes, or None if there is nothing to take away.

    What stays keeps its order, its encoding and its case, byte for byte.
    """
    old = text.strip()
    if not is_web_address(old):
        return None
    try:
        parts = urlsplit(old)
        host = (parts.hostname or "").rstrip(".").lower()
    except ValueError:
        return None
    before_fragment, hash_, fragment = old.partition("#")
    address, mark, query = before_fragment.partition("?")
    if not host or not mark or "@" in parts.netloc:
        return None
    pieces = query.split("&")
    # Some sites put a token behind the # instead.
    if any(_matches(_name(piece), LEAVE_ALONE) for piece in pieces + (fragment.split("&") if "=" in fragment else [])):
        return None
    patterns = list(EVERYWHERE)
    for site, names in SITES.items():
        if host == site or host.endswith("." + site):
            patterns += names
    gone = [piece for piece in pieces if piece and _matches(_name(piece), patterns)]
    if not gone:
        return None
    rest = [piece for piece in pieces if not piece or not _matches(_name(piece), patterns)]
    query = "&".join(rest)
    names = list(dict.fromkeys(unquote_plus(piece.split("=", 1)[0]) for piece in gone))
    return {"old": old, "new": address + ("?" + query if query.strip("&") else "") + hash_ + fragment, "gone": names}
