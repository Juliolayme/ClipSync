"""The licences of everything inside the finished server jar.

    python server.py ClipCascade-Server-JRE_21.jar licences.txt [folder of Maven's repository]

It looks into the jar itself, and for the rest at the .pom files that Maven fetched to build it.
"""
import functools
import os
import re
import sys
import zipfile

from book import REPO, Book, Component, own_text, read
from jars import add_archive, pom_file

LIBRARIES = "BOOT-INF/lib/"
VERSION = "ClipCascade_Server/ClipCascade_Backend/src/main/java/com/acme/clipcascade/constants/ServerConstants.java"
PAGES = "ClipCascade_Server/ClipCascade_Backend/src/main/resources/"
OWN = (  # What is among the server's own files and comes from others: (its file, name, version, licence, text, address)
    ("static/assets/js/sha3.min.js", "js-sha3", "0.8.0", "MIT", "js-sha3", "https://github.com/emn178/js-sha3"),
    ("static/assets/js/stomp.umd.min.js", "StompJS", "", "Apache-2.0", None, "https://github.com/stomp-js/stompjs"),
    ("captcha/RobotoMono.ttf", "Roboto Mono", "", "OFL-1.1", f"@{PAGES}captcha/OFL.txt",
     "https://github.com/googlefonts/RobotoMono"),
    ("static/assets/fonts/be-vietnam-pro-latin-400.woff2", "Be Vietnam Pro", "", "OFL-1.1",
     f"@{PAGES}static/assets/fonts/OFL.txt", "https://github.com/bettergui/BeVietnamPro"),
)


def coordinates(repository):
    """Maven's name for every file that it has fetched: file name -> (group, artifact, version)."""
    names = {}
    for folder, _, files in os.walk(repository):
        for file in files:
            if file.endswith(".jar"):
                group, artifact, version = os.path.relpath(folder, repository).rsplit(os.sep, 2)
                names[file] = (group.replace(os.sep, "."), artifact, version)
    return names


def gather(book, jar, repository):
    names = coordinates(repository)
    above = functools.partial(pom_file, repository)
    with zipfile.ZipFile(jar) as packed:
        inside = packed.namelist()
        for file, name, version, licence, text, url in OWN:
            if f"BOOT-INF/classes/{file}" not in inside:
                book.problems.append(f"{name}: {file} is not in the jar any more")
            book.add(Component(f"web:{name}", name, version, licence, [(text, own_text(text))] if text else [], url))
        for entry in sorted(name for name in inside if name.startswith(LIBRARIES) and name.endswith(".jar")):
            file = entry[len(LIBRARIES):]
            if file not in names:
                # Spring's own tool for unpacking is put in by its plugin and not from the repository.
                tool = re.fullmatch(r"(spring-boot-jarmode-tools)-(.+)\.jar", file)
                if not tool:
                    book.problems.append(f"{file}: Maven's repository {repository} does not have it")
                    continue
                names[file] = ("org.springframework.boot", tool[1], tool[2])
            group, artifact, version = names[file]
            with packed.open(entry) as source:
                add_archive(book, group, artifact, version, source, above(group, artifact, version), above)
        if any(name.startswith("org/springframework/boot/loader/") for name in inside):
            book.add(Component("maven:org.springframework.boot:spring-boot-loader",
                               "org.springframework.boot:spring-boot-loader", "", "Apache-2.0",
                               url="https://spring.io/projects/spring-boot"))


def main(jar, target, repository=os.path.expanduser("~/.m2/repository")):
    version = re.search(r'APP_VERSION = "([^"]+)"', read(os.path.join(REPO, VERSION))).group(1)
    book = Book("server", version)
    gather(book, jar, repository)
    book.write(target)


if __name__ == "__main__":
    main(*sys.argv[1:])
