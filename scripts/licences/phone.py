"""The licences of everything inside the phone's app. android/app/licences.gradle calls it during the build:

    python phone.py collected.json licences.txt

collected.json: {"libraries": [{"group", "name", "version", "file"}], "poms": {"group:name:version": file},
"projects": {":path": folder}, "map": the source map that Metro wrote with the JavaScript}
"""
import json
import os
import re
import sys

from book import REPO, Book, Component, is_licence_file, read
from jars import Pom, add_archive

APP = os.path.join(REPO, "ClipCascade_Mobile", "src")


def package_of(path):
    """The folder of the npm package that a file belongs to, None for the app's own files."""
    path = path.replace("\\", "/")
    before, marker, after = path.rpartition("/node_modules/")
    if not marker:
        return None
    names = after.split("/")
    return before + marker + "/".join(names[:2] if names[0].startswith("@") else names[:1])


def add_npm(book, folder):
    about = json.loads(read(os.path.join(folder, "package.json")))
    licence = about.get("license") or about.get("licenses") or ""
    if isinstance(licence, dict):
        licence = licence.get("type", "")
    elif isinstance(licence, list):
        licence = " OR ".join(entry.get("type", "") for entry in licence)
    texts = [(name, read(os.path.join(folder, name))) for name in sorted(os.listdir(folder)) if is_licence_file(name)]
    place = about.get("repository") or about.get("homepage") or ""
    place = place.get("url", "") if isinstance(place, dict) else place
    place = re.sub(r"^(git\+)?(git:|ssh:|https?:)//(git@)?", "https://", re.sub(r"\.git$", "", place))
    if re.fullmatch(r"(github:)?[\w.-]+/[\w.-]+", place):
        place = "https://github.com/" + place.removeprefix("github:")
    book.add(Component(f"npm:{about['name']}", about["name"], about.get("version"), licence, texts, place))


def gather(book, collected):
    folders = {package_of(source) for source in json.loads(read(collected["map"]))["sources"]}
    for path, folder in collected["projects"].items():
        package = package_of(folder + "/")
        if package:
            folders.add(package)
        else:
            component = book.add(Component(f"gradle:{path.strip(':')}", "ClipCascade's own part for reading pictures"
                                           if path == ":reading" else path, "", "GPL-3.0"))
            book.add_inside(component)
    for folder in sorted(folders - {None}):
        add_npm(book, folder)

    def above(*name):
        path = collected["poms"].get(":".join(name))
        if path is None:
            return None
        with open(path, "rb") as source:
            return Pom(source.read())

    for library in sorted(collected["libraries"], key=lambda entry: (entry["group"], entry["name"])):
        name = library["group"], library["name"], library["version"]
        add_archive(book, *name, library["file"], above(*name), above)


def main(collected, target):
    version = re.search(r"APP_VERSION = '([^']+)'", read(os.path.join(APP, "AppVersion.js"))).group(1)
    book = Book("app for Android", version)
    gather(book, json.loads(read(collected)))
    book.write(target)


if __name__ == "__main__":
    main(*sys.argv[1:])
