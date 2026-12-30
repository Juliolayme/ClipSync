"""The parts of a snippet that are filled in when it is used.

{ngày} {giờ} {date} {time} fill themselves in; any other {word} is asked for. {{ stands for one brace.
"""
import re
import time
import unicodedata

_PATTERN = re.compile(r"\{\{|\{([^{}\r\n]{1,60})\}")


def _name(word):
    """The word in one Unicode form, or None if this is not a placeholder but, say, a piece of code."""
    word = unicodedata.normalize("NFC", word)
    if len(word) > 40 or not word[0].isalpha() or word[-1] == " ":
        return None
    return word if all(char.isalnum() or char in " _-" for char in word) else None


def _automatic(name, now):
    moment = time.localtime(now)
    return {
        "ngày": lambda: time.strftime("%d/%m/%Y", moment),
        "giờ": lambda: time.strftime("%H:%M", moment),
        "date": lambda: time.strftime("%Y-%m-%d", moment),
        "time": lambda: time.strftime("%H:%M", moment),
    }.get(name.lower())


def questions(text):
    """The words to ask for, each once, in their order in the text."""
    found = {}
    for match in _PATTERN.finditer(text):
        name = match[1] and _name(match[1])
        if name and _automatic(name, 0) is None:
            found.setdefault(name.lower(), name)
    return list(found.values())


def has_placeholders(text):
    return any(match[1] and _name(match[1]) for match in _PATTERN.finditer(text))


def fill(text, values=None, now=None):
    """The finished text. A word without a value stays as it is written."""
    values = {name.lower(): value for name, value in (values or {}).items() if value}
    now = time.time() if now is None else now

    def replaced(match):
        if match[1] is None:
            return "{"
        name = _name(match[1])
        if name is None:
            return match[0]
        automatic = _automatic(name, now)
        return automatic() if automatic else values.get(name.lower(), match[0])

    return _PATTERN.sub(replaced, text)
