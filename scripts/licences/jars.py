"""What a .jar or .aar says of its licence: in the files inside it and in the .pom that Maven and Gradle fetched with it."""
import fnmatch
import io
import os
import re
import zipfile
from xml.etree import ElementTree

import known
from book import Component, decode, is_licence_file, spdx


def _plain(tag):
    return tag.rsplit("}", 1)[-1]


class Pom:
    def __init__(self, data):
        root = ElementTree.fromstring(re.sub(rb"<!DOCTYPE[^>]*>", b"", data))
        self.fields = {_plain(child.tag): child for child in root}
        self.parent = None
        if "parent" in self.fields:
            above = {_plain(child.tag): (child.text or "").strip() for child in self.fields["parent"]}
            self.parent = (above.get("groupId", ""), above.get("artifactId", ""), above.get("version", ""))

    def value(self, name):
        field = self.fields.get(name)
        return " ".join((field.text or "").split()) if field is not None else ""

    @property
    def licences(self):
        """Names, or addresses where there is no name."""
        found = []
        for entry in self.fields["licenses"] if "licenses" in self.fields else ():
            about = {_plain(child.tag): " ".join((child.text or "").split()) for child in entry}
            names = [about.get("name"), about.get("url")]
            found.append(next((name for name in names if name and spdx(name)), names[0] or names[1] or ""))
        return [name for name in found if name]

    @property
    def url(self):
        address = self.value("url")
        return address if address.startswith("http") and "${" not in address and "maven.apache.org" not in address else ""


def stated(pom, above):
    """(licence, address) of a .pom. What it does not say itself, it has from the one above it."""
    licences, url = [], ""
    while pom is not None and not licences:
        licences, url = pom.licences, url or pom.url
        if licences:
            break
        pom = above(*pom.parent) if pom.parent else None
    names = list(dict.fromkeys(spdx(name) or name for name in licences))
    if len(names) < 2:
        return "".join(names), url
    # Maven does not say whether one may choose. All of them are kept, and known.py says so where it is known.
    return " AND ".join(f"({name})" if " " in name else name for name in names), url


class Archive:
    """The texts about licences in a .jar or .aar, and the parts that were built into it under their own name."""

    def __init__(self, source):
        self.texts, self.parts, self.manifest, self.compiled = [], [], "", []
        self._read(source, "")

    def _read(self, source, where):
        with zipfile.ZipFile(source) as archive:
            for name in archive.namelist():
                base = name.rsplit("/", 1)[-1]
                folder = name.rsplit("/", 2)[-2].lower() if name.count("/") else ""
                if name.endswith("/"):
                    continue
                if name.endswith(".jar") and (name == "classes.jar" or name.startswith("libs/")):
                    self._read(io.BytesIO(archive.read(name)), f"{where}{name}!/")
                elif re.search(r"\.(so|dll|jnilib|dylib)$", base):
                    self.compiled.append(base)
                elif name.upper() == "META-INF/MANIFEST.MF":
                    words = re.sub(r"\n ", "", decode(archive.read(name)))
                    line = re.search(r"^Bundle-License: *(.+)$", words, re.M)
                    self.manifest = self.manifest or (re.split(r'[;,]', line[1].strip())[0].strip('" ') if line else "")
                elif re.fullmatch(r"META-INF/maven/[^/]+/[^/]+/pom\.xml", name):
                    self.parts.append((tuple(name.split("/")[2:4]), archive.read(name)))
                elif (is_licence_file(base) or folder in ("license", "licenses", "licence", "licences")) \
                        and not re.search(r"\.(class|png|html|json|xml|properties|docx|rtf)$", base, re.I):
                    self.texts.append((f"{where}{name}", decode(archive.read(name))))


def add_archive(book, group, artifact, version, source, pom, above):
    """Take a library in. `pom` and above(group, artifact, version) are `Pom`s or None."""
    archive = Archive(source)
    versions = {}
    for (inner_group, inner_artifact), data in archive.parts:
        if (inner_group, inner_artifact) == (group, artifact):
            pom = pom or Pom(data)
        else:
            versions[inner_group, inner_artifact] = Pom(data)
    licence, url = stated(pom, above) if pom is not None else ("", "")
    if not spdx(licence) and spdx(archive.manifest):
        licence = archive.manifest
    component = book.add(Component(f"maven:{group}:{artifact}", f"{group}:{artifact}", version,
                                   licence or archive.manifest, archive.texts, url))
    book.add_inside(component)
    if archive.compiled and not any(fnmatch.fnmatchcase(component.key, name) for name in known.NATIVE):
        book.problems.append(f"{component.key} {version}: nobody has looked at what is compiled into "
                             f"{', '.join(sorted(set(archive.compiled)))}, see NATIVE")
    for (inner_group, inner_artifact), inner in sorted(versions.items()):
        inner_licence, inner_url = stated(inner, above)
        inner_version = inner.value("version") or (inner.parent or ("", "", ""))[2]
        book.add(Component(f"maven:{inner_group}:{inner_artifact}", f"{inner_group}:{inner_artifact}",
                           "" if "${" in inner_version else inner_version, inner_licence,
                           archive.texts if not spdx(inner_licence) else [], inner_url, component))
    return component


def pom_file(folder, group, artifact, version):
    """Where Maven keeps a .pom that it has fetched."""
    path = os.path.join(folder, *group.split("."), artifact, version, f"{artifact}-{version}.pom")
    if not os.path.isfile(path):
        return None
    with open(path, "rb") as source:
        return Pom(source.read())
