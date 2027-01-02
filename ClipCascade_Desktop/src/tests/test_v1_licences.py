"""The licences that go with the packages: scripts/licences and utils/licences.py. With small made-up packages."""
import importlib.metadata
import io
import json
import os
import re
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

import v1_support

REPO = os.path.dirname(os.path.dirname(v1_support.SRC_DIR))
SCRIPTS = os.path.join(REPO, "scripts", "licences")
sys.path.insert(0, SCRIPTS)
import book  # noqa: E402
import desktop  # noqa: E402
import known  # noqa: E402
import phone  # noqa: E402
import server  # noqa: E402
from book import Book, Component  # noqa: E402
from utils import licences  # noqa: E402

MIT = "MIT License\n\nCopyright (c) 2020 {}\n\nPermission is hereby granted, free of charge, to any person."
POM = """<project xmlns="http://maven.apache.org/POM/4.0.0"><groupId>org.example</groupId><artifactId>{0}</artifactId>
<version>1.0</version>{1}</project>"""


def jar(files):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return data.getvalue()


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.book = Book("app for a test", "1.2.3")

    def file(self, name, content=""):
        path = os.path.join(self.folder, *name.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as target:
            target.write(content if isinstance(content, bytes) else content.encode("utf-8"))
        return path

    def listed(self):
        return {component.name: component.licence for component in self.book.components}


class TestBook(Case):
    def test_clipcascade_itself_comes_first(self):
        text = self.book.text()
        self.assertIn("ClipCascade 1.2.3, app for a test", text)
        self.assertRegex(text, r"https://github\.com/Juliolayme/ClipSync/tree/[0-9a-f]{40}\n")
        self.assertIn("https://github.com/Sathvik-Rao/ClipCascade", text)
        self.assertRegex(text, r"This is a changed version.*\n.*\n.*last changed on \d{4}-\d\d-\d\d")
        with open(os.path.join(REPO, "LICENSE"), encoding="utf-8") as licence:
            self.assertIn(licence.read().strip("\n").rstrip(), text)

    def test_what_is_missing_stops_the_build_with_all_of_it_at_once(self):
        self.book.add(Component("npm:a", "a", "1", "Somebody's own"))
        self.book.add(Component("npm:b", "b", "2", "MIT"))
        self.book.add(Component("npm:c", "c", "3", ""))
        with self.assertRaises(SystemExit) as stopped:
            self.book.write(os.path.join(self.folder, "x.txt"))
        for words in ("3 to solve", "npm:a 1: unknown licence \"Somebody's own\"", "npm:b 2: no text for MIT",
                      "npm:c 3: unknown licence ''"):
            self.assertIn(words, str(stopped.exception))
        self.assertFalse(os.path.exists(os.path.join(self.folder, "x.txt")))

    def test_every_text_is_there_once_with_the_names_of_all_it_is_for(self):
        apache = book.own_text("Apache-2.0")
        self.book.add(Component("npm:a", "a", "1", "Apache 2.0"))
        self.book.add(Component("npm:b", "b", "2", "Apache-2.0", [("LICENSE", "  " + apache.replace("\n", "\n  "))]))
        self.book.add(Component("npm:c", "c", "3", "Apache-2.0", [("LICENSE", "See apache.org")]))
        self.book.add(Component("npm:d", "d", "4", "MIT", [("LICENSE", MIT.format("D"))]))
        self.book.add(Component("npm:e", "e", "5", "MIT", [("LICENSE", MIT.format("E"))]))
        text = self.book.text()
        self.assertEqual(text.count("TERMS AND CONDITIONS FOR USE, REPRODUCTION, AND DISTRIBUTION"), 1)
        self.assertIn("For: a 1, b 2, c 3\n", text)
        self.assertIn("Copyright (c) 2020 D\n", text)
        self.assertIn("Copyright (c) 2020 E\n", text)

    def test_a_filled_in_apache_licence_keeps_its_line_about_copyright(self):
        filled = book.own_text("Apache-2.0").replace("[yyyy] [name of copyright owner]", "2019 Somebody").replace(
            "{yyyy} {name of copyright owner}", "2019 Somebody")
        self.assertIn("2019 Somebody", filled)
        self.book.add(Component("npm:a", "a", "1", "Apache-2.0", [("LICENSE", filled)]))
        self.assertIn("Copyright 2019 Somebody", self.book.text())

    def test_expressions(self):
        for raw, expected in (("MIT/Apache-2.0", "MIT OR Apache-2.0"), ("The MIT License", "MIT"), ("Proprietary", None),
                              ("(MIT AND BSD-3-Clause)", "(MIT AND BSD-3-Clause)"), ("", None)):
            self.assertEqual(book.spdx(raw), expected, raw)
        for expression, missing in (("MIT OR Apache-2.0", []), ("MIT AND Apache-2.0", ["MIT"]),
                                    ("(MIT OR Apache-2.0) AND Unicode-3.0", []), ("MIT OR BSD-3-Clause", ["MIT"]),
                                    ("GPL-3.0-or-later WITH GCC-exception-3.1", [])):
            self.assertEqual(book.lacks_text(expression, False), missing, expression)
            self.assertEqual(book.lacks_text(expression, True), [])

    def test_our_own_table_is_whole(self):
        used = set()
        tables = [entry for entry in known.COMPONENTS.values()] + [part for parts in known.INSIDE.values() for part in parts]
        for entry in tables:
            used |= set(entry.get("texts", ()))
            if entry.get("licence"):
                self.assertIsNotNone(book.spdx(entry["licence"]), entry)
                self.assertEqual(book.lacks_text(entry["licence"], bool(entry.get("texts") or entry.get("own"))),
                                 [] if "name" in entry else mock.ANY, entry)
        used |= set(filter(None, known.STANDARD.values())) | {text for *_, text, _ in server.OWN if text}
        for name in used:
            self.assertGreater(len(book.own_text(name)), 100, name)
        kept = {name[:-4] for name in os.listdir(os.path.join(SCRIPTS, "texts")) if name.endswith(".txt")}
        self.assertEqual(kept - used, set(), "a text that nothing uses")


class TestDesktop(Case):
    def package(self, name, files, **about):
        metadata = f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0\n" + "".join(
            f"{key.replace('_', '-')}: {value}\n" for key, value in about.items())
        place = f"site-packages/{name}-1.0.dist-info"
        files = {f"{place}/METADATA": metadata, **{key.format(place): text for key, text in files.items()}}
        record = [self.file(key, text) and key.removeprefix("site-packages/") for key, text in files.items()]
        self.file(f"{place}/RECORD", "".join(f"{key},,\n" for key in record))

    def gather(self, *names):
        entries = [(name, os.path.join(self.folder, *name.split("/")), "PYMODULE") for name in names]
        site = os.path.join(self.folder, "site-packages")
        desktop.gather(self.book, entries, os.path.join(self.folder, "build"), desktop.Installed(path=[site]))

    def test_whose_everything_is(self):
        self.package("PyInstaller", {"{}/licenses/COPYING.txt": "With an exception"}, License="GPL-2.0-or-later")
        self.package("Good_One", {"site-packages/good/__init__.py": "", "{}/LICENSE": MIT.format("Good")}, License="MIT")
        self.package("unused", {"site-packages/unused.py": ""}, License="Whatever")
        self.package("av", {"site-packages/av.libs/libx264-164.dll": "", "site-packages/av.libs/libnew-1.dll": "",
                            "{}/LICENSE.txt": MIT.format("PyAV")}, License="BSD")
        self.file("build/made.pyc")
        self.file("elsewhere/strange.dll")
        self.file("site-packages/nobody.py")
        self.gather("site-packages/good/__init__.py", "site-packages/av.libs/libx264-164.dll", "build/made.pyc",
                    "site-packages/av.libs/libnew-1.dll", "elsewhere/strange.dll", "site-packages/nobody.py")
        listed = self.listed()
        self.assertEqual((listed["Good_One"], listed["av"], listed["x264"]), ("MIT", "BSD-3-Clause", "GPL-2.0-or-later"))
        self.assertIn("PyInstaller", listed)
        self.assertNotIn("unused", listed)
        self.assertNotIn("x265", listed)
        problems = [line for line in self.book.problems if not line.startswith("python")]
        self.assertEqual(len(problems), 3, problems)
        for words in ("nobody has looked up libnew-1.dll", "elsewhere/strange.dll: nobody knows whose",
                      "site-packages/nobody.py: nobody knows whose"):
            self.assertTrue(any(words in line for line in problems), words)

    def test_packages_inside_a_package(self):
        place = "site-packages/tools/_vendor/inner"
        self.package("PyInstaller", {"{}/COPYING.txt": "x" * 20}, License="GPL-2.0-or-later")
        self.package("tools", {
            "site-packages/tools/__init__.py": "", f"{place}/__init__.py": "", "{}/LICENSE": MIT.format("Tools"),
            f"{place}-2.0.dist-info/METADATA": "Metadata-Version: 2.1\nName: inner\nVersion: 2.0\nLicense: BSD\n",
            f"{place}-2.0.dist-info/RECORD": "inner/__init__.py,,\n",
            f"{place}-2.0.dist-info/LICENSE": "Inner's own words"}, License="MIT")
        self.gather("site-packages/tools/__init__.py")
        self.assertNotIn("inner", self.listed())
        self.gather("site-packages/tools/__init__.py", f"{place}/__init__.py")
        self.assertEqual(self.listed()["inner"], "BSD-3-Clause")
        self.book.problems = []
        self.assertIn("Inner's own words", self.book.text())

    def test_what_a_wheel_lists_itself(self):
        listed = {"components": [{"name": "base64", "version": "1", "purl": "pkg:cargo/base64@1",
                                  "licenses": [{"expression": "MIT OR Apache-2.0"}]},
                                 {"name": "zlib", "purl": "pkg:generic/zlib"}]}
        self.package("PyInstaller", {"{}/COPYING.txt": "x" * 20}, License="GPL-2.0-or-later")
        self.package("rusty", {"site-packages/rusty.py": "", "{}/LICENSE": MIT.format("R"),
                               "{}/sboms/r.cyclonedx.json": json.dumps(listed)}, License_Expression="MIT")
        self.gather("site-packages/rusty.py")
        self.assertEqual(self.listed()["base64 (Rust)"], "MIT OR Apache-2.0")
        self.assertNotIn("zlib (Rust)", self.listed())

    def test_the_packages_of_this_computer(self):
        """What the app uses is installed here as well, so nothing of it may be unknown."""
        for name in ("aioice", "aiortc", "certifi", "cffi", "charset-normalizer", "cryptography", "idna", "keyring",
                     "pillow", "plyer", "pycryptodome", "pyee", "pylibsrtp", "pystray", "requests", "urllib3",
                     "websocket-client", "xxhash", "beautifulsoup4"):
            try:
                distribution = importlib.metadata.distribution(name)
            except importlib.metadata.PackageNotFoundError:
                continue  # Not every system has all of them.
            desktop.add_package(self.book, desktop.project_key(name), distribution, ())
        self.assertEqual(self.book.problems, [])


class TestJars(Case):
    def test_the_server(self):
        apache = "<licenses><license><name>Apache License, Version 2.0</name></license></licenses>"
        above = ("<parent><groupId>org.example</groupId><artifactId>all</artifactId><version>1.0</version></parent>")
        libraries = {
            "says": ({"META-INF/LICENSE": "See apache.org", "META-INF/licenses/ASM": "ASM: Copyright (c) INRIA"}, apache),
            "silent": ({"a.class": "x"}, above),
            "unknown": ({"a.class": "x"}, ""),
            "compiled": ({"linux/libx.so": "x"}, apache),
        }
        self.file("m2/org/example/all/1.0/all-1.0.pom", POM.format("all", apache))
        packed = {f"BOOT-INF/classes/{file}": "x" for file, *_ in server.OWN}
        for name, (files, pom) in libraries.items():
            data = jar(files)
            self.file(f"m2/org/example/{name}/1.0/{name}-1.0.jar", data)
            self.file(f"m2/org/example/{name}/1.0/{name}-1.0.pom", POM.format(name, pom))
            packed[f"BOOT-INF/lib/{name}-1.0.jar"] = data
        packed["BOOT-INF/lib/nowhere-1.0.jar"] = jar({})
        server.gather(self.book, self.file("server.jar", jar(packed)), os.path.join(self.folder, "m2"))
        listed = self.listed()
        self.assertEqual((listed["org.example:says"], listed["org.example:silent"]), ("Apache-2.0", "Apache-2.0"))
        self.assertEqual(listed["Roboto Mono"], "OFL-1.1")
        self.assertEqual(len(self.book.problems), 3, self.book.problems)
        self.assertIn("org.example:compiled 1.0: nobody has looked at what is compiled into libx.so",
                      self.book.problems.pop(0))
        self.assertIn("nowhere-1.0.jar", self.book.problems[0])
        self.assertIn("org.example:unknown 1.0: unknown licence ''", self.book.problems[1])
        self.book.problems = []
        self.assertIn("ASM: Copyright (c) INRIA", self.book.text())

    def test_the_phone(self):
        modules = f"{self.folder}/node_modules"
        for name, about, files in (
                ("@a/b", {"license": "MIT", "repository": {"url": "git+https://github.com/a/b.git"}}, ["LICENSE"]),
                ("deep/node_modules/c", {"license": "ISC"}, ["license.md"]),
                ("linked", {"licenses": [{"type": "MIT"}]}, ["LICENCE"]), ("not-in-it", {}, [])):
            self.file(f"node_modules/{name}/package.json", json.dumps({
                "name": name.split("node_modules/")[-1], "version": "1", **about}))
            for file in files:
                self.file(f"node_modules/{name}/{file}", MIT.format(name))
        sources = ["__prelude__", f"{self.folder}/App.js", f"{modules}/@a/b/lib/x.js", f"{modules}/deep/node_modules/c/y.js"]
        aar = jar({"classes.jar": jar({"META-INF/LICENSE.txt": MIT.format("the library")})})
        phone.gather(self.book, {
            "map": self.file("x.map", json.dumps({"sources": sources})),
            "projects": {":linked": f"{modules}/linked/android", ":reading": f"{self.folder}/android/reading"},
            "libraries": [{"group": "org.example", "name": "lib", "version": "1.0", "file": self.file("lib.aar", aar)}],
            "poms": {"org.example:lib:1.0": self.file("lib.pom", POM.format(
                "lib", "<licenses><license><name>The MIT License</name></license></licenses>"))},
        })
        self.assertEqual(self.book.problems, [])
        listed = self.listed()
        self.assertEqual([listed[name] for name in ("@a/b", "c", "linked", "org.example:lib")], ["MIT", "ISC", "MIT", "MIT"])
        self.assertNotIn("not-in-it", listed)
        self.assertIn("Leptonica 1.87.0", listed)
        self.assertEqual(listed["Be Vietnam Pro"], "OFL-1.1")
        text = self.book.text()
        self.assertIn("Copyright (c) 2020 the library", text)
        self.assertIn("    https://github.com/a/b\n", text)


class TestInTheApp(Case):
    def test_the_packed_app_shows_the_file_of_its_build(self):
        address = f"{licences.PROJECT_URL}/tree/{'ab' * 20}"
        self.file(licences.FILE_NAME, f"ClipCascade\n    {address}\nGiấy phép")
        with mock.patch.object(sys, "_MEIPASS", self.folder, create=True):
            text, source = licences.read()
        self.assertEqual(source, address)
        self.assertTrue(text.endswith("Giấy phép"))
        with mock.patch.object(sys, "_MEIPASS", os.path.join(self.folder, "empty"), create=True):
            self.assertRaises(FileNotFoundError, licences.read)

    def test_from_its_source_it_still_says_what_it_is(self):
        text, source = licences.read()
        self.assertEqual(source, licences.PROJECT_URL)
        for words in (licences.GITHUB_URL, "GPL-3.0", "changed version", "TERMS AND CONDITIONS"):
            self.assertIn(words, text)

    def test_both_builds_put_it_in(self):
        for name in ("ClipCascade_win.spec", "ClipCascade_macos.spec"):
            with open(os.path.join(v1_support.SRC_DIR, name), encoding="utf-8") as spec:
                self.assertTrue(re.search(r"^a\.datas \+= desktop\.licences\(a, .*'licences\.txt'\)\)$", spec.read(), re.M))


if __name__ == "__main__":
    unittest.main()
