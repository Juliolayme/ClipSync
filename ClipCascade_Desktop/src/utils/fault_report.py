"""The text of the file for reporting a fault (docs/v1/GROUP5.md, section 4).

Everything in it comes from a list in here of what may be said. The log is free text, so clean_log keeps only
words that the app's own messages are made of (utils/log_words.py), and no name, address or number that could
belong to a person. Nothing is sent anywhere.
"""
import collections
import ipaddress
import logging
import os
import platform
import re
import shutil
import sys
import threading
import time
from urllib.parse import urlsplit

from core import constants
from i18n import LANGUAGES, current_language, t
from utils import secret_storage
from utils.login_errors import KINDS as SIGN_IN_ERRORS
from utils.log_words import WORDS

# In this order. What is on or off, and nothing else of the settings.
SWITCHES = (
    "cipher_enabled", "save_password", "use_keyring", "send_clipboard", "receive_clipboard", "enable_image_sharing",
    "enable_file_sharing", "receive_files", "sync_pins", "history_enabled", "paste_on_enter", "notification",
    "update_notifications", "download_notifications", "clipboard_notifications")
# Settings whose value is a name or an address: said only as set or not.
SET_OR_NOT = ("default_file_download_location", "ssl_ca_bundle", "max_clipboard_size_local_limit_bytes", "program_rules")
# What these say is no secret, and words like "auto" would be missing from the log.
_NOT_PRIVATE = {"language", "server_mode", "sensitive_content", "history_hotkey", "plain_text_hotkey", "login_ended"}
ROOM_STEPS = ((100 << 20, "100 MB"), (1 << 30, "1 GB"), (10 << 30, "10 GB"))
MAX_LOG_BYTES, MAX_LOG_LINES, MAX_PROBLEMS = 400_000, 1500, 20
GAP = "…"

_ADDRESS = re.compile(r"\b[a-z][a-z0-9+.-]*://\S+", re.I)
_MAIL = re.compile(r"[^\s@<>'\"(]+@[^\s@<>'\")]+")
_PATH = re.compile(r"""(?:\b[a-z]:[\\/]|\\\\|(?<![\w/.])~?/(?=[^\s/]+/)).*?(?=['"]|$)""", re.I)
_IPV6 = re.compile(r"(?<![\w:])(?:[0-9a-f]{0,4}:){2,}[0-9a-f.]{0,15}(?:%\w+)?(?![\w:])", re.I)
_DOTTED = re.compile(r"(?<!\w)[a-z_][\w-]*(?:\.[\w-]+)+", re.I)  # Names of hosts and of files.
_IPV4 = re.compile(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.]*\d)(?::\d+)?")
_NUMBERS = re.compile(r"\+?\d+(?:[ .,:\-()/]{1,2}\d+)+")  # Addresses, telephone numbers, codes in groups.
_QUOTED = re.compile(r"""(?<!\w)(['"]).*?\1(?!\w)""")
_LINE = re.compile(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d+ - (DEBUG|INFO|WARNING|ERROR|CRITICAL) - (.*)")
_CODE_LINE = re.compile(r'\s*File "(.*)", line (\d{1,5}), in ')
_SYSTEM_NUMBER = re.compile(r"(?:errno|winerror|error|HTTP)\W{0,2}$", re.I)
_PARTS = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")
_AMOUNT = re.compile(r"\d{1,3}(?:s|ms|min|kb|mb|gb)", re.I)
_KINDS = re.compile(r"[A-Z]\w*(?:Error|Exception|Timeout|Warning|Refused|Dropped|Closed\w*|Unavailable|Ended|Answer|Needed)\b")


def _known(name):
    """Whether a name in code, like ConnectionRefusedError or host_not_found, is made of known words.

    Not with a number in it: passwords are often made like that.
    """
    parts = [part for piece in name.split("_") for part in ([piece] if piece.lower() in WORDS else _PARTS.findall(piece))]
    return bool(parts) and all(part.lower() in WORDS for part in parts)


def _clean_words(text):
    pieces, place = [], 0
    for match in re.finditer(r"\w+", text):
        between, word = text[place:match.start()], match.group()
        place = match.end()
        pieces.append("".join(char if char.isascii() and char.isprintable() else GAP for char in between))
        if word.isascii() and word.isdigit():
            keep = len(word) <= 3 or len(word) <= 5 and _SYSTEM_NUMBER.search(text[:match.start()])
            pieces.append(word if keep else f"[{len(word)} digits]")
        else:
            pieces.append(word if word.isascii() and (
                word.lower() in WORDS or _known(word) or _AMOUNT.fullmatch(word)) else GAP)
    pieces.append("".join(char if char.isascii() and char.isprintable() else GAP for char in text[place:]))
    return re.sub(rf"{GAP}(?:[^\w\[\]]*{GAP})+", GAP, "".join(pieces))


def _few_digits(match):
    digits = re.sub(r"\D", "", match.group())
    # A share of something, like 3/12, or a version may stay.
    return match.group() if len(digits) <= 5 and max(map(len, re.findall(r"\d+", match.group()))) <= 3 else "[numbers]"


def _clean_message(text, private):
    if private is not None:
        text = private.sub(GAP, text)
    for pattern, instead in ((_ADDRESS, "[address]"), (_MAIL, "[mail]"), (_PATH, "[path]"), (_IPV6, "[address]"), (_IPV4, "[address]"), (_DOTTED, "[name]"),
                             (_QUOTED, f"'{GAP}'"), (_NUMBERS, _few_digits)):
        text = pattern.sub(instead, text)
    return _clean_words(text)


def private_values(config):
    """Every text in the settings, and what this computer and its user are called, as one pattern."""
    found = set()

    def look(value):
        if isinstance(value, dict):
            for name, inner in value.items():
                look(name)
                look(inner)
        elif isinstance(value, (list, tuple)):
            for inner in value:
                look(inner)
        elif isinstance(value, str):
            found.add(value)

    for name, value in config.data.items():
        if name not in _NOT_PRIVATE and name not in ("update_choice", "clipboard_limit_display"):
            look(value)
            if "server" in name and isinstance(value, str):
                found.add(_host(value))
    home = os.path.expanduser("~")
    found.update((home, os.path.basename(home), platform.node(), platform.node().split(".")[0],
                  os.environ.get("USERNAME", ""), os.environ.get("USER", ""), os.environ.get("USERDOMAIN", "")))
    found.update([word for value in tuple(found) for word in value.split() if len(word) > 2])
    found = sorted(filter(None, map(str.strip, found)), key=len, reverse=True)
    return re.compile(rf"(?<!\w)(?:{'|'.join(map(re.escape, found))})(?!\w)", re.I) if found else None


def clean_log(text, private=None):
    """The log without anything that could say who the person is or what they copied."""
    lines, in_code = [], False
    for line in text.splitlines():
        began = _LINE.fullmatch(line)
        place = _CODE_LINE.match(line)
        if began:
            lines.append(f"{began[1]} {began[2]} {_clean_message(began[3], private)}")
            in_code = False
        elif place:
            name = re.split(r"[\\/]", place[1])[-1]
            stem, dot, kind = name.partition(".")
            lines.append(f"  {name if kind == 'py' and _known(stem) else GAP}:{place[2]}")
            in_code = True
        elif in_code and line.startswith("    "):
            continue  # A line of the program itself.
        elif line.strip():
            lines.append("  " + _clean_message(line.strip(), private))
            in_code = False
    return "\n".join(lines[-MAX_LOG_LINES:])


class RecentProblems(logging.Handler):
    """Keeps when and where something went wrong, and the kind of error. Never the message."""

    def __init__(self):
        super().__init__(logging.WARNING)
        self._found = collections.deque(maxlen=MAX_PROBLEMS)
        self._guard = threading.Lock()

    def emit(self, record):
        try:
            values = record.args if isinstance(record.args, tuple) else ()
            kinds = [record.exc_info[0].__name__] if record.exc_info and record.exc_info[0] else []
            for value in values:
                if isinstance(value, BaseException):
                    kinds.append(type(value).__name__)
                elif isinstance(value, str) and value in SIGN_IN_ERRORS:
                    kinds.append(value)
                elif isinstance(value, str) and "'" not in value:
                    kinds += [kind for kind in _KINDS.findall(value) if _known(kind)]
            what = f"{record.levelname} {record.module}:{record.lineno} {', '.join(kinds)}".strip()
            with self._guard:
                if self._found and self._found[-1][1] == what:
                    self._found[-1][2] += 1
                    self._found[-1][0] = record.created
                else:
                    self._found.append([record.created, what, 1])
        except Exception:
            self.handleError(record)

    def lines(self):
        with self._guard:
            return [f"{_time(when)} {what}" + (f" (x{count})" if count > 1 else "") for when, what, count in self._found]


def _time(seconds=None):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(seconds))


def _host(url):
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def _about_server(url):
    try:
        parts = urlsplit(url)
        scheme, host, port = parts.scheme.lower(), _host(url), parts.port
    except ValueError:
        return None
    if scheme not in ("http", "https") or not host:
        return None
    try:
        address = ipaddress.ip_address(host)
        place = "this_computer" if address.is_loopback else "internet" if address.is_global else "home"
    except ValueError:
        place = "this_computer" if host == "localhost" else \
            "home" if "." not in host or host.endswith((".local", ".lan", ".home.arpa")) else "internet"
    usual = port in (None, 8080, {"http": 80, "https": 443}[scheme])
    return t("report_server", scheme=scheme, place=t(f"report_place.{place}"),
             port=t("report_port.usual" if usual else "report_port.another"))


def _about_system():
    """Only what these places say in letters, digits and dots."""
    words = [platform.system(), platform.release(), platform.version() if sys.platform == "win32" else "",
             platform.mac_ver()[0] if sys.platform == "darwin" else "", platform.machine()]
    known = [match.group() for word in words for match in [re.match(r"[A-Za-z0-9_.]{1,30}", word)] if match]
    yield " ".join(known)
    yield f"Python {platform.python_version()}, " + ("packaged" if getattr(sys, "frozen", False) else "from source")
    if sys.platform.startswith("linux"):
        yield constants.PLATFORM


def _room(path):
    try:
        free = shutil.disk_usage(path).free
    except OSError:
        return t("report_room.unknown")
    for limit, size in ROOM_STEPS:
        if free < limit:
            return t("report_room.less", size=size)
    return t("report_room.more", size=ROOM_STEPS[-1][1])


def _read_end(path):
    try:
        with open(path, "rb") as source:
            source.seek(0, os.SEEK_END)
            size = source.tell()
            source.seek(max(0, size - MAX_LOG_BYTES))
            text = source.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
    return text.partition("\n")[2] if size > MAX_LOG_BYTES else text


def _store_works():
    try:
        secret_storage.backend()
        return True
    except Exception:
        return False


class FaultReport:
    def __init__(self, config, log_path, problems, connection=None, hotkeys=None, pause=None, store_works=_store_works):
        """`connection` is the TransportManager, `hotkeys` is there where the app has shortcuts."""
        self.config, self.log_path, self.problems = config, log_path, problems
        self.connection, self.hotkeys, self.pause = connection, hotkeys, pause
        self._store_works = store_works

    def _switch(self, on):
        return t("report_on" if on else "report_off")

    def _settings(self):
        data = self.config.data
        yield from (f"{name}: {self._switch(data.get(name) is True)}" for name in SWITCHES)
        choice = data.get("sensitive_content")
        yield f"sensitive_content: {choice if choice in ('hide', 'skip', 'normal') else 'other'}"
        for name in SET_OR_NOT:
            yield f"{name}: {self._switch(bool(data.get(name)))}"
        if self.pause is not None:
            yield f"pause: {self._switch(self.pause.active)}"

    def _connection_state(self):
        connection, data = self.connection, self.config.data
        if connection is None or not (data.get("cookie") or data.get("accountKey")):
            yield t("status_not_signed_in")
        elif connection.is_connected is True:
            yield t("status_connected")
        elif connection.sign_in_needed is True:
            yield t("status_sign_in_needed") + next((f" ({why})" for why in ("signed_out", "changed", "server_older")
                                    if connection.stopped_for == why), "")
        else:
            yield t("status_stopped" if connection.disconnected is True else "status_reconnecting")
        yield "mode: " + next((mode for mode in ("P2S", "P2P") if data.get("server_mode") == mode), "other")
        yield "key: " + ("account" if data.get("accountKey") else "password")
        server = _about_server(str(data.get("server_url") or ""))
        if server:
            yield server

    def _permissions(self):
        yield t("report_store.yes" if self._store_works() else "report_store.no")
        if self.hotkeys is not None:
            for name, state in self.hotkeys.snapshot().items():
                result = "off" if not state["text"] else "no" if state["taken"] else "yes"
                yield t(f"report_hotkey.{result}", name=t("hotkey_history" if name == "history" else "hotkey_plain"))

    def text(self):
        language = self.config.data.get("language")
        parts = {
            "version": [f"ClipCascade {constants.APP_VERSION}", _time()],
            "system": list(_about_system()),
            "language": [f"{current_language()} ({language if language in LANGUAGES else 'auto'})"],
            "settings": list(self._settings()),
            "connection": list(self._connection_state()),
            "errors": self.problems.lines() or [t("report_none")],
            "permissions": list(self._permissions()),
            "room": [_room(os.path.dirname(os.path.abspath(self.log_path)))],
            "log": [clean_log(_read_end(self.log_path), private_values(self.config)) or t("report_none")],
        }
        return "\n\n".join("\n".join((f"== {t(f'report_part.{name}')}", *lines)) for name, lines in parts.items()) + "\n"
