"""Write utils/log_words.py anew: the words that this app's own log lines and errors are made of.

    python packaging/log_words.py

Run it after adding log lines. Until then the file for reporting a fault has a gap where a new word stands.
"""
import ast
import builtins
import os
import re
import textwrap

SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
TARGET = os.path.join(SRC, "utils", "log_words.py")
# What Python, requests, sockets and Windows say about ordinary faults.
OTHERS = """
a an and any are as at be been being but by can cannot could did do does doing done during for from had has have how if in
into is it its just may more most no not nor now of off on once one only or other out over so some such than that the their
then there these they this those to too two under until up was were what when where which while who why will with without
would yes another above below because before after again against all also already each every first last next new old same
debug info warning error critical traceback most recent call exception occurred handling following direct cause
connection connect connected connecting reset refused aborted broken pipe peer closed close timeout timed timeouts host hosts
port network unreachable route address already use denied access permission permissions file folder directory exists exist
found missing invalid argument arguments operation not supported resource temporarily unavailable busy too many open files
space left device disk full read write only system name service known resolution temporary failure lookup getaddrinfo failed
certificate verify failed self signed chain expired hostname mismatch ssl tls cert verification wrong version number
handshake record layer alert unknown protocol unexpected eof violation socket sockets http https get post pool max retries
exceeded url caused status code response request requests redirect redirects many server client errors internal bad gateway
unauthorized forbidden gone method allowed proxy tunnel websocket stomp frame frames heartbeat
expected got object attribute type types value values key keys index range list tuple string str int integer float bool dict
bytes byte none true false instance callable iterable subscriptable positional keyword takes given required decode encode
codec utf json char column line extra data delimiter unterminated library module import imported cannot lock locked database
table schema malformed image memory allocate thread process handle window window's class clipboard event loop running main
runtime os oserror io value zero division overflow unicode recursion assertion stop iteration generator exit interrupt
not implemented lookup environment eof syntax child system arithmetic buffer module notfound
errno winerror kind max min p2p p2s utf8 x11 dpapi com null pointer parameter incorrect procedure element
s ms min kb mb gb gib mib
gone elevated held front blocked lines direct relay receive send reading image
""".split()


def log_texts(tree):
    """Every literal in calls of logging, in errors that are raised, and in messages that are put together first."""
    for node in ast.walk(tree):
        speaks = False
        if isinstance(node, ast.Raise):
            speaks = True
        elif isinstance(node, ast.Call):
            function = node.func
            speaks = getattr(getattr(function, "value", None), "id", "") == "logging" or \
                getattr(function, "attr", "") in ("_failure", "_login_failure") or \
                getattr(function, "id", "").endswith(("Error", "Exception", "Dropped"))
        elif isinstance(node, ast.Assign):
            speaks = any(getattr(target, "id", "") in ("msg", "error_msg", "detail") for target in node.targets)
        if speaks:
            for inner in ast.walk(node):
                if isinstance(inner, ast.Constant) and isinstance(inner.value, str):
                    yield inner.value


def source_files():
    for folder, folders, names in os.walk(SRC):
        folders[:] = [name for name in folders if name not in ("tests", "packaging", "build", "dist", "__pycache__")]
        yield from (os.path.join(folder, name) for name in sorted(names) if name.endswith(".py"))


def words_in(text):
    return {word.lower() for word in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+", text) if len(word) > 1 or word == "a"}


def collect():
    words = set(OTHERS)
    for name in dir(builtins):
        if name.endswith(("Error", "Exception", "Warning", "Interrupt")):
            words |= words_in(name)
    for path in (("utils", "login_errors.py"), ("files", "errors.py")):  # Kinds of error, as single words.
        with open(os.path.join(SRC, *path), encoding="utf-8") as source:
            for node in ast.parse(source.read()).body:
                if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                    words |= words_in(node.value.value)
    for path in source_files():
        words |= words_in(os.path.splitext(os.path.basename(path))[0])
        if path == TARGET:
            continue
        with open(path, encoding="utf-8") as source:
            tree = ast.parse(source.read())
        for text in log_texts(tree):
            words |= words_in(text)
        words |= {word for node in ast.walk(tree) if isinstance(node, ast.ClassDef)
                  and node.name.endswith(("Error", "Exception", "Dropped", "Differs", "Needed", "Old", "Changed", "Answer",
                                          "Ended", "Key", "Version", "Refused", "Superseded")) for word in words_in(node.name)}
    return words


def write(words):
    body = "\n".join(textwrap.wrap(" ".join(sorted(words)), 118))
    with open(TARGET, "w", encoding="utf-8", newline="\n") as target:
        target.write(
            '"""Made by packaging/log_words.py: the only words of the log that go into the file for reporting a fault."""\n'
            f'WORDS = frozenset("""\n{body}\n""".split())\n')


if __name__ == "__main__":
    write(collect())
