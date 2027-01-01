"""The licences of everything that PyInstaller puts into the desktop app. The .spec files call it:

    import desktop
    a.datas += desktop.licences(a, "build/licences.txt")
"""
import importlib.metadata
import json
import os
import re
import sys
import sysconfig

from book import REPO, Book, Component, decode, is_licence_file, read, spdx
import known

APP = os.path.join(REPO, "ClipCascade_Desktop", "src")
# Microsoft's runtime comes with Python and from Windows itself.
MICROSOFT = re.compile(r"(vcruntime|msvcp|concrt|vcomp|mfc|ucrtbase|api-ms-win-).*\.dll", re.I)


def _real(path):
    return os.path.normcase(os.path.realpath(path))


def _inside(path, folder):
    return path.startswith(_real(folder).rstrip(os.sep) + os.sep)


def app_version():
    sys.path.insert(0, APP)
    from core.constants import APP_VERSION
    return APP_VERSION


def project_key(name):
    return "pypi:" + re.sub(r"[-_.]+", "-", name).lower()


class Installed:
    """The packages that pip has installed, and which of their files they own."""

    def __init__(self, **where):
        self.of_file = {}
        self.by_key = {}
        for distribution in importlib.metadata.distributions(**where):
            key = project_key(distribution.metadata["Name"])
            if key in self.by_key:
                continue  # The first one on the path is the one that is imported.
            self.by_key[key] = distribution
            for file in distribution.files or ():
                self.of_file.setdefault(_real(distribution.locate_file(file)), key)


def texts_of(distribution):
    """(path, text) of every licence that came with a package. The path starts inside its folder for licences."""
    for file in distribution.files or ():
        path = file.as_posix()
        if "/_vendor/" in path:
            continue  # Packages inside a package, see add_package.
        in_folder = ".dist-info/licenses/" in path
        if (in_folder or is_licence_file(file.name)) and not path.lower().endswith((".docx", ".rtf", ".py", ".pyc")):
            source = distribution.locate_file(file)
            if os.path.isfile(source):
                yield path.split(".dist-info/licenses/", 1)[-1].replace(".wheel-licenses/", ""), read(source)


def licence_of(distribution):
    about = distribution.metadata
    stated = [about.get("License-Expression"), about.get("License")]
    stated += [line.rsplit(" :: ", 1)[-1] for line in about.get_all("Classifier") or () if line.startswith("License ::")]
    for raw in stated:
        if raw and len(raw) < 300 and spdx(raw):
            return raw
    return next((raw for raw in stated if raw and len(raw) < 300), "")


def homepage(distribution):
    about = distribution.metadata
    links = dict(line.split(", ", 1) for line in about.get_all("Project-URL") or () if ", " in line)
    wanted = {name.lower(): link for name, link in links.items()}
    for name in ("source", "source code", "repository", "github", "code", "homepage"):
        if name in wanted:
            return wanted[name]
    return about.get("Home-page") or next(iter(links.values()), "")


def add_package(book, key, distribution, files, vendored=()):
    found = list(texts_of(distribution))
    extra = known.INSIDE.get(key, ())
    shared = tuple(pattern.split("/")[0] + "/" for facts in extra for pattern in facts["own"] if "/" in pattern)
    wheel = [(path, text) for path, text in found if shared and "/" in path]
    component = book.add(Component(
        key, distribution.metadata["Name"], distribution.version, licence_of(distribution),
        [pair for pair in found if pair not in wheel], homepage(distribution)))

    def own(pattern):
        if "/" not in pattern:
            return [pair for pair in found if pair[0] == pattern]
        folder = re.compile(re.escape(pattern[:pattern.index("/")]).replace(r"\*", "[^/]*") + "/")
        return [pair for pair in wheel if folder.match(pair[0])]

    book.add_inside(component, files, own)
    if vendored:  # setuptools brings copies of other packages along.
        for file in distribution.files or ():
            if re.search(r"/_vendor/[^/]+\.dist-info/METADATA$", file.as_posix()):
                other = importlib.metadata.Distribution.at(os.path.dirname(distribution.locate_file(file)))
                if not any(_real(other.locate_file(name)) in vendored for name in other.files or ()):
                    continue
                folder = os.path.join(other.locate_file(""), os.path.basename(file.parent))
                texts = [(name, read(os.path.join(where, name))) for where, _, names in sorted(os.walk(folder))
                         for name in names if is_licence_file(name)]
                book.add(Component(project_key(other.metadata["Name"]), other.metadata["Name"], other.version,
                                   licence_of(other), texts, homepage(other), component))
    for file in distribution.files or ():  # Newer wheels list what was compiled into them.
        if file.as_posix().endswith(".cyclonedx.json"):
            add_listed(book, component, json.loads(decode(distribution.locate_file(file).read_bytes())))
    return component


def add_listed(book, parent, listed):
    for item in listed.get("components", ()):
        if not item.get("purl", "").startswith("pkg:cargo/"):
            continue
        licences = [entry.get("expression") or entry.get("license", {}).get("id") or
                    entry.get("license", {}).get("name") or "" for entry in item.get("licenses", ())]
        name = item["name"]
        book.add(Component(f"cargo:{name}", f"{name} (Rust)", item.get("version"), " AND ".join(filter(None, licences)),
                           url=f"https://crates.io/crates/{name}", parent=parent))


def add_python(book, files):
    folders = (sys.base_prefix, sysconfig.get_path("stdlib"))
    for folder in folders:
        path = os.path.join(folder, "LICENSE.txt")
        if os.path.isfile(path):
            texts = [("LICENSE.txt", read(path))]
            break
    else:
        texts = []
    component = book.add(Component("python", "Python", sys.version.split()[0], texts=texts))
    book.add_inside(component, files)


def gather(book, entries, work, installed=None):
    """`entries`: PyInstaller's (name inside, path on this computer, kind) of everything it packs."""
    installed = installed or Installed()
    packages, vendored, python_files, microsoft = {}, set(), set(), False
    python = {_real(folder) for folder in (sys.base_prefix, sysconfig.get_path("stdlib"),
                                           sysconfig.get_path("platstdlib"))}
    for name, source, kind in entries:
        if not source or kind in ("OPTION", "SYMLINK"):
            continue
        path, file = _real(source), os.path.basename(source)
        key = installed.of_file.get(path)
        if key:
            libraries = packages.setdefault(key, set())
            if "/_vendor/" in source.replace(os.sep, "/"):
                vendored.add(path)
            if re.search(r"\.(libs|dylibs)$", os.path.basename(os.path.dirname(source))):
                libraries.add(file)
        elif _inside(path, work) or _inside(path, APP):
            pass  # Made by the build, or our own.
        elif MICROSOFT.fullmatch(file):
            microsoft = True
        elif any(_inside(path, folder) for folder in python) and "site-packages" not in path:
            if re.search(r"\.(dll|dylib)$|\.so\.", file, re.I) and not re.fullmatch(r"python3?\d*\.dll", file, re.I):
                python_files.add(file)
            elif file in ("Tcl", "Tk"):
                python_files.add(file)
        else:
            book.problems.append(f"{name}: nobody knows whose it is ({source})")
    add_python(book, python_files)
    packages.setdefault("pypi:pyinstaller", set())
    for key in sorted(packages):
        add_package(book, key, installed.by_key[key], packages[key], vendored)
    if microsoft:
        found = [pair for pair in texts_of(installed.by_key["pypi:tesserocr"])
                 if pair[0].startswith(("vc14_runtime/", "ucrt/"))] if "pypi:tesserocr" in installed.by_key else []
        book.add(Component("system:msvc", "Microsoft Visual C++ runtime", texts=found))


def licences(analysis, target):
    """Write the file, and say where it goes in the app. Stops the build if a licence is missing."""
    book = Book({"win32": "app for Windows", "darwin": "app for macOS"}.get(sys.platform, "app for Linux"), app_version())
    work = os.path.dirname(os.path.abspath(target))
    gather(book, [*analysis.scripts, *analysis.pure, *analysis.binaries, *analysis.datas], work)
    book.write(target)
    return [("licences.txt", os.path.abspath(target), "DATA")]
