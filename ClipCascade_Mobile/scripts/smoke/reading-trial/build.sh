#!/usr/bin/env bash
# Builds ReadPictures for app_process with the SDK command line tools, without Gradle.
# Usage: build.sh <output.jar>
set -euo pipefail
OUT=$(realpath -m "$1")
cd "$(dirname "$0")"
TOOLS=$(ls -d "$ANDROID_HOME"/build-tools/3[4-9]* | sort -V | tail -1)
JAR=$(ls "$ANDROID_HOME"/platforms/android-3[4-9]*/android.jar | sort -V | tail -1)
WORK=$(mktemp -d)
javac --release 11 -cp "$JAR" -d "$WORK" ReadPictures.java
"$TOOLS/d8" --min-api 26 --lib "$JAR" --output "$OUT" "$WORK"/com/clipcascade/trial/*.class
