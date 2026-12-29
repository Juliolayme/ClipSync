"""Prints which license each library inside the server jar names in its own files."""
import io
import re
import sys
import zipfile

with zipfile.ZipFile(sys.argv[1]) as jar:
    for name in sorted(n for n in jar.namelist() if n.startswith("BOOT-INF/lib/") and n.endswith(".jar")):
        found = set()
        with zipfile.ZipFile(io.BytesIO(jar.read(name))) as library:
            for entry in library.namelist():
                if entry == "META-INF/MANIFEST.MF":
                    text = re.sub(r"\r?\n ", "", library.read(entry).decode("utf-8", "replace"))
                    found |= {"manifest: " + v.strip()[:160] for v in re.findall(r"^Bundle-License: *(.+)$", text, re.M)}
                elif entry.startswith("META-INF/maven/") and entry.endswith("pom.xml"):
                    text = library.read(entry).decode("utf-8", "replace")
                    for block in re.findall(r"<license>(.*?)</license>", text, re.S):
                        label = re.search(r"<name>\s*(.*?)\s*</name>", block, re.S)
                        found.add("pom: " + (label.group(1) if label else "?"))
                elif re.fullmatch(r"(META-INF/)?(LICENSE|LICENCE|COPYING|NOTICE)[^/]*", entry, re.I):
                    lines = [l.strip() for l in library.read(entry).decode("utf-8", "replace").splitlines() if l.strip()]
                    found.add(f"{entry}: {' '.join(lines[:2])[:120]}")
        print(name.removeprefix("BOOT-INF/lib/"), "|", "; ".join(sorted(found)) or "names none")
