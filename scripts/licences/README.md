# The licences of what is inside each package

Each build writes one text file, `licences.txt`: what ClipCascade itself is, where the source of this very version is, a list of everything inside the package, and the licence of each part in its own words. A text that several parts share is there once. **A build stops when a part has no licence text, or a licence that nobody has looked at yet.**

| Package | Made by | It looks at | Where people find it |
|---|---|---|---|
| `ClipCascade.exe`, `ClipCascade.app` | `desktop.py`, called by the `.spec` files | The files that PyInstaller packs, and the metadata of the pip packages that own them | In the app: **Trợ giúp**, **Giấy phép…** |
| `ClipCascade.apk` | `phone.py`, called by `android/app/licences.gradle` in a release build | The libraries that Gradle resolved, with their `.pom`, and the files in Metro's source map | In the app: **Cài đặt**, **Giới thiệu**, **Giấy phép** |
| Server `.jar` | `server.py`, run after Maven | The `.jar` files inside it, and the `.pom` files in Maven's folder | A file beside the `.jar`, and `/licences` in the Docker image |

The kit has all three in `Giay phep`. Nothing is downloaded beyond what the builds fetch anyway.

## When a build stops here

The message names every part that is missing something. Look it up at the project itself, then add it to `known.py`:

- **unknown licence**: a new way of writing a licence goes into `NAMES`. A licence that is new here goes into `IDS`, and if its words are the same for everybody also into `STANDARD`, with its text in `texts/`. First ask whether it can go along with the GPL-3.0, and write it down in `docs/v1/LICENSE_NOTE.md` if that is not plain.
- **no text for MIT** (or another one with a line about copyright): put the project's own text into `texts/` and name it in `COMPONENTS`.
- **nobody has looked up x.dll**: a library inside a pip package. Add it to `INSIDE`.
- **nobody has looked at what is compiled into x.so**: look at the project's sources, add what comes from others to `INSIDE` and the library to `NATIVE`.

Some packages are not pinned to one version, `cryptography` for example. A new version can then bring a new part and stop a build of the same source. That is on purpose.

## What the scripts cannot see

What is compiled into a library without a trace is written by hand in `INSIDE`: WebRTC, React Native and Hermes in the phone's app, libvpx and Opus in aiortc, OpenSSL in cryptography. Look at these when their version changes.

## Where the texts come from

The well-known licences are those of Debian (`/usr/share/common-licenses`) and SPDX (`spdx/license-list-data`). Every other text is the unchanged licence file of the project with that name, taken from its repository on GitHub on 1 January 2027, or from its mirror there. `spongycastle.txt` was a web page and lost its tags, `dtoa.txt` is the beginning of `external/dtoa/dtoa.c` in Hermes, `libjpeg-ijg.txt` is a section of `README.ijg` in libjpeg-turbo, `python-more.txt` is `Doc/license.rst` of Python 3.12.10.
