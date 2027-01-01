"""See whether a copied text may be a one-time code, a card number or a key. Nothing here asks the network.

The patterns are in utils/sensitive_rules.py, and how they are used is written there. They miss things, and now and
then they are wrong: whoever calls this has to leave a way out.
"""
import re
import unicodedata

from utils.sensitive_rules import RULES

OTP, CARD, KEY = "otp", "card", "key"

# What the user wants done with such a text.
FIELD = "sensitive_content"
HIDE = "hide"  # Send it. In the history it is hidden, and removed 10 minutes after it was last used.
SKIP = "skip"  # Neither send nor keep it.
NORMAL = "normal"  # Like everything else.
CHOICES = (HIDE, SKIP, NORMAL)


def choice(config):
    chosen = config.data.get(FIELD)
    return chosen if chosen in CHOICES else HIDE


def _filled(patterns, words):
    for pattern in patterns:
        for name, value in words.items():
            if isinstance(value, str):
                pattern = pattern.replace(f"{{{name}}}", value)
        yield re.compile(pattern)


_fold, _card, _otp = RULES["fold"], RULES["card"], RULES["otp"]
_MARKS, _SPACES, _NOT_DIGITS = re.compile(_fold["marks"]), re.compile(_fold["spaces"]), re.compile("[^0-9]")
_KEYS = [re.compile(pattern) for pattern in RULES["key"]]
_NUMBERS = [re.compile(pattern) for pattern in _card["numbers"]]
_KINDS = [(re.compile(kind["digits"]), kind["alone"]) for kind in _card["kinds"]]
_CARD_WORDS, _NO_CARD, _OTHER_NUMBER = (re.compile(_card[name]) for name in ("words", "not", "other"))
_NEVER_OTP = re.compile(_otp["never"])
_BLANK, _FOUND = list(_filled(_otp["blank"], _otp)), list(_filled(_otp["found"], _otp))


def kind_of(text):
    """OTP, CARD, KEY, or None for a text that looks like any other."""
    if len(text) > RULES["max_chars"]:
        return None
    if any(pattern.search(text) for pattern in _KEYS):
        return KEY
    folded = _MARKS.sub("", unicodedata.normalize("NFD", text.lower())).replace("đ", "d")
    return CARD if _has_card(folded) else OTP if _has_code(folded) else None


def _has_card(text):
    for pattern in _NUMBERS:
        for match in pattern.finditer(text):
            start, end = match.span(1)
            digits = _NOT_DIGITS.sub("", match[1])
            alone = next((alone for kind, alone in _KINDS if kind.fullmatch(digits)), None)
            if alone is None or not _has_right_sum(digits):
                continue
            around = text[max(0, start - _card["near"]):start], text[end:end + _card["near"]]
            if any(map(_NO_CARD.search, around)):
                continue
            if any(map(_CARD_WORDS.search, around)):
                return True
            line_end = text.find("\n", end)
            line = text[text.rfind("\n", 0, start) + 1:len(text) if line_end < 0 else line_end].strip()
            if alone and not any(map(_OTHER_NUMBER.search, around)) and 2 * len(match[1]) >= len(line):
                return True
    return False


def _has_right_sum(digits):
    """Luhn's check, which finds mistyped card numbers. One number in ten passes it by chance."""
    return sum(int(digit) if place % 2 == 0 else sum(divmod(2 * int(digit), 10))
               for place, digit in enumerate(reversed(digits))) % 10 == 0


def _has_code(text):
    text = _SPACES.sub(" ", text)
    if _NEVER_OTP.search(text):
        return False
    for pattern in _BLANK:
        text = pattern.sub("; ", text)
    return any(pattern.search(text) for pattern in _FOUND)
