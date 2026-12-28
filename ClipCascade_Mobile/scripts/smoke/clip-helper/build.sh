#!/usr/bin/env bash
# Builds the helper app with the SDK command line tools, without Gradle.
# Usage: build.sh <output.apk> <debug.keystore>
set -euo pipefail
OUT=$(realpath -m "$1") KEYSTORE=$(realpath "$2")
cd "$(dirname "$0")"
TOOLS=$(ls -d "$ANDROID_HOME"/build-tools/3[4-9]* | sort -V | tail -1)
JAR=$(ls "$ANDROID_HOME"/platforms/android-3[4-9]*/android.jar | sort -V | tail -1)
WORK=$(mktemp -d)
"$TOOLS/aapt2" link -o "$WORK/app.apk" --manifest AndroidManifest.xml -I "$JAR"
javac --release 11 -cp "$JAR" -d "$WORK/classes" ClipHelper.java
"$TOOLS/d8" --min-api 26 --lib "$JAR" --output "$WORK" "$WORK"/classes/com/clipcascade/cliphelper/*.class
(cd "$WORK" && zip -q app.apk classes.dex)
"$TOOLS/zipalign" -f 4 "$WORK/app.apk" "$OUT"
"$TOOLS/apksigner" sign --ks "$KEYSTORE" --ks-pass pass:android --key-pass pass:android "$OUT"
