"""One text file with the licences of everything inside a package. See README.md in this folder.

    book = Book("Windows app", "3.15.0")
    book.add(Component("pypi:av", "av", "13.1.0", licence="BSD-3-Clause", texts=[...]))
    book.write("licences.txt")     # Fails, and names every part whose licence or text is missing.
"""
import datetime
import fnmatch
import os
import re
import subprocess

import known

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
SOURCE = "https://github.com/Juliolayme/ClipSync"
ORIGINAL = "https://github.com/Sathvik-Rao/ClipCascade"
LINE = "=" * 78
LICENCE_FILE = re.compile(r"(licen[sc]e|copying|copyright|notice|unlicense)([._ -].*)?", re.I)
NOT_TEXT = (".docx", ".rtf", ".py", ".pyc", ".html", ".class", ".json")


class Component:
    """A part of a package: `key` is what known.py calls it, `texts` are (label, text) pairs found with it."""

    def __init__(self, key, name, version="", licence="", texts=(), url="", parent=None, note=""):
        self.key, self.name, self.version, self.url, self.parent = key, name, str(version or ""), url or "", parent
        self.licence, self.texts, self.note = licence or "", list(texts), note


def is_licence_file(name):
    return bool(LICENCE_FILE.fullmatch(name)) and not name.lower().endswith(NOT_TEXT)


def decode(data):
    for encoding in ("utf-8-sig", "latin-1"):
        try:
            return data.decode(encoding).replace("\r\n", "\n").replace("\r", "\n")
        except UnicodeDecodeError:
            pass


def read(path):
    with open(path, "rb") as source:
        return decode(source.read())


def own_text(name):
    """A text that is kept in the folder `texts`, with an @ one elsewhere in the repository."""
    if name == "GPL-3.0":
        name = "@LICENSE"
    return read(os.path.join(REPO, name[1:]) if name.startswith("@") else os.path.join(HERE, "texts", f"{name}.txt"))


def find(table, key):
    """What known.py says of a part. The longest name that fits wins."""
    fitting = [name for name in table if fnmatch.fnmatchcase(key, name)]
    return table[max(fitting, key=len)] if fitting else None


def spdx(raw):
    """The short names of a licence, from whatever a package calls it. None if nobody has looked at it yet."""
    raw = " ".join(str(raw or "").split())
    if not raw:
        return None
    if raw.lower() in known.NAMES:
        return known.NAMES[raw.lower()]
    words = re.sub(r"[()]", " ", raw.replace("/", " OR ")).split()
    if all(word in known.IDS or word.upper() in ("AND", "OR", "WITH") for word in words):
        return raw.replace("/", " OR ")
    return None


def lacks_text(expression, has_own):
    """The licences in an expression like "(A OR B) AND C" whose text is nowhere. Of an OR, one is enough."""
    tokens = re.findall(r"[()]|[^\s()]+", expression)

    def either():
        answers = [both()]
        while tokens and tokens[0].upper() == "OR":
            tokens.pop(0)
            answers.append(both())
        return min(answers, key=len)

    def both():
        missing = one()
        while tokens and tokens[0].upper() in ("AND", "WITH"):
            tokens.pop(0)
            missing = missing + one()
        return missing

    def one():
        token = tokens.pop(0)
        if token == "(":
            missing = either()
            tokens.pop(0)
            return missing
        return [] if has_own or token in known.STANDARD else [token]

    return either()


def _squeeze(text):
    return re.sub(r"\W+", "", text).lower()


def git(*arguments):
    try:
        return subprocess.run(["git", "-C", REPO, *arguments], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


class Book:
    def __init__(self, package, version):
        self.package, self.version = package, version
        self.components, self.problems = [], []
        self._standard = {name: _squeeze(own_text(name)) for name in set(known.STANDARD.values()) if name}

    def add(self, component):
        """Take a part in, with what known.py knows of it and of what was built into it."""
        facts = find(known.COMPONENTS, component.key) or {}
        licence = facts.get("licence") or spdx(component.licence)
        if licence is None:
            self.problems.append(f"{component.key} {component.version}: unknown licence {component.licence!r}")
            licence = ""
        component.texts += [(name, own_text(name)) for name in facts.get("texts", ())]
        component.url = facts.get("url") or component.url
        component.note = facts.get("note") or component.note
        component.licence = licence
        if licence:
            missing = lacks_text(licence, bool(component.texts))
            if missing:
                self.problems.append(f"{component.key} {component.version}: no text for {' and '.join(missing)}")
        for name in re.findall(r"[^\s()]+", licence):
            # Some packages only name the licence and say where it is. Then its words are added.
            text = known.STANDARD.get(name)
            if text and not any(self._has(found, text) for _, found in component.texts):
                component.texts.append((text, own_text(text)))
        self.components.append(component)
        return component

    def add_inside(self, component, files=None, own=lambda pattern: []):
        """Take in what was built into a part. Of `files`, the libraries beside it, each has to belong to something."""
        left = set(files or ())
        for facts in known.INSIDE.get(component.key, ()):
            matching = {file for file in left if any(fnmatch.fnmatchcase(file, name) for name in facts["files"])}
            if not matching and not facts["always"]:
                continue
            left -= matching
            texts = [(name, own_text(name)) for name in facts["texts"]]
            for pattern in facts["own"]:
                found = own(pattern)
                if not found and pattern == facts["own"][0]:
                    self.problems.append(f"{component.key} {component.version}: no licence of {facts['name']} in it")
                texts += found
            self.add(Component(f"inside:{facts['name']}", facts["name"], licence=facts["licence"], texts=texts,
                               url=facts["url"], note=facts["note"], parent=component))
        for file in sorted(left):
            self.problems.append(f"{component.key} {component.version}: nobody has looked up {file}, add it to INSIDE")

    def _has(self, found, name):
        """Whether the terms of a well-known licence stand in a text. Its first and last words may differ."""
        words = self._standard[name]
        middle = words[len(words) // 3:][:400]
        return middle in _squeeze(found)

    def _pieces(self):
        """Every text once, with the parts that it is for."""
        pieces = []  # [squeezed, text, labels]
        by_words = {}
        for component in self.components:
            label = f"{component.name} {component.version}".strip()
            for _, text in component.texts:
                words = self._same_as_standard(_squeeze(text))
                if not words:
                    continue
                if words not in by_words:
                    standard = words[1:] if words.startswith("=") else None
                    by_words[words] = [own_text(standard) if standard else text, []]
                    pieces.append(by_words[words])
                if label not in by_words[words][1]:
                    by_words[words][1].append(label)
        return pieces

    def _same_as_standard(self, words):
        """Copies of the Apache licence that differ only in the empty form at their end are one text."""
        apache = self._standard["Apache-2.0"]
        start = apache.index("termsandconditionsforuse")
        end = apache.index("endoftermsandconditions")
        body = apache[start:end]
        if body in words:
            before, after = words.split(body, 1)
            blank = ("yyyynameofcopyrightowner" in after or not re.search(r"copyright(c)?(19|20)\d\d", after))
            if "copyright" not in before and len(before) < 120 and len(after) < 1400 and blank:
                return "=Apache-2.0"
        for name, standard in self._standard.items():
            if words == standard:
                return f"={name}"
        return words

    def own_part(self):
        commit = git("rev-parse", "HEAD") or os.environ.get("GITHUB_SHA", "")
        if not commit:
            self.problems.append("ClipCascade itself: its exact version is unknown, this is no git repository")
        day = git("log", "-1", "--format=%cs") or datetime.date.today().isoformat()
        return "\n".join((
            f"ClipCascade {self.version}, {self.package}", "",
            "ClipCascade is free software under the GNU General Public License, version 3 (GPL-3.0).",
            "You may use it, pass it on and change it under the terms of that licence, which is the",
            "first text below. There is no warranty.", "",
            "This is a changed version. The original is ClipCascade by Sathvik Rao Poladi:",
            f"    {ORIGINAL}",
            f"This version was last changed on {day}. Its source code, and how to build it:",
            f"    {SOURCE}/tree/{commit}", "",
            "It uses the work of many other people. What is inside is listed next, and their licences",
            "follow after that, in their own words.",
        ))

    def text(self):
        head = self.own_part()
        if self.problems:
            raise SystemExit("Licences of the {}: {} to solve, see scripts/licences/README.md\n  {}".format(
                self.package, len(self.problems), "\n  ".join(self.problems)))
        parts = [head, f"{LINE}\nWhat is inside\n{LINE}", "\n".join(self._list())]
        gpl = [own_text("GPL-3.0"), ["ClipCascade"]]
        pieces = self._pieces()
        for piece in pieces:
            if _squeeze(piece[0]) == _squeeze(gpl[0]):
                gpl[1] += piece[1]
        pieces = [gpl] + [piece for piece in pieces if _squeeze(piece[0]) != _squeeze(gpl[0])]
        for text, labels in pieces:
            parts.append(f"{LINE}\n{_wrap('For: ' + ', '.join(labels))}\n{LINE}\n\n{text.strip(chr(10)).rstrip()}")
        return "\n\n".join(parts) + "\n"

    def _list(self):
        for component in self.components:
            inside = "    " if component.parent else ""
            yield f"{inside}{component.name} {component.version}".rstrip() + f" | {component.licence}"
            for extra in (component.url, component.note):
                if extra:
                    yield f"{inside}    {extra}"

    def write(self, path):
        text = self.text()
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as target:
            target.write(text)
        print(f"Licences of the {self.package}: {len(self.components)} parts, {len(self._pieces())} texts, "
              f"{len(text.encode('utf-8')) / 1024:.0f} KB")
        return text


def _wrap(text, width=78):
    lines, line = [], ""
    for word in text.split(" "):
        if line and len(line) + 1 + len(word) > width:
            lines.append(line)
            line = word
        else:
            line = f"{line} {word}" if line else word
    return "\n".join(lines + [line])
