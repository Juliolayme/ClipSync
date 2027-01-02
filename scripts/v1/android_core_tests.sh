#!/usr/bin/env bash
# Tests the parts of the Android app that need no phone, on any computer with
# Java. The app has no unit test libraries, so this uses the Kotlin compiler and
# the JUnit that every Gradle distribution brings along; nothing is downloaded.
# Scanning needs ZXing, which is there once Gradle has built the app.
# Usage: android_core_tests.sh [<Gradle folder>]
#        android_core_tests.sh --phone <folder>
#        android_core_tests.sh --reading <libreading.so> <pictures> <folder for what was read>
# The second only builds the code for sending files as a program without a phone,
# for scripts/v1/e2e/phone_program.py, and writes how to start it to <folder>/classpath.
# The third tests only the reading of pictures, with the library that reading_trial.sh
# built for this computer, and reads all PNG pictures of a folder.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
APP="$ROOT/ClipCascade_Mobile/src/android/app/src"
PHONE=
READING=
if [ "${1:-}" = --phone ]; then PHONE=$2; shift 2; fi
if [ "${1:-}" = --reading ]; then READING=$(realpath "$2") PICTURES=$(realpath "$3") TEXTS=$(realpath "$4"); shift 4; fi

LIB=
for home in "${1:-}" "${GRADLE_USER_HOME:-$HOME/.gradle}"/wrapper/dists/gradle-*/*/gradle-* "${GRADLE_HOME:-}" \
    "$(dirname "$(dirname "$(readlink -f "$(command -v gradle || echo /none/bin/gradle)")")")"; do
  if [ -n "$home" ] && ls "$home"/lib/kotlin-compiler-embeddable-*.jar "$home"/lib/junit-4*.jar >/dev/null 2>&1; then
    LIB="$home/lib"
    break
  fi
done
if [ -z "$LIB" ]; then
  echo "No Gradle distribution found. Run ./gradlew --version in ClipCascade_Mobile/src/android first."
  exit 1
fi
echo "Using $LIB"

jars() { (cd "$LIB" && for name in "$@"; do printf '%s:' "$LIB"/$name; done); }
COMPILER=$(jars 'kotlin-compiler-embeddable-*.jar' 'kotlin-stdlib-[0-9]*.jar' 'kotlin-script-runtime-*.jar' \
  'kotlin-reflect-*.jar' 'kotlinx-coroutines-core-jvm-*.jar' 'trove4j-*.jar' 'annotations-[0-9]*.jar')
LIBRARIES=$(jars 'kotlin-stdlib-[0-9]*.jar' 'kotlinx-serialization-core-jvm-*.jar' 'kotlinx-serialization-json-jvm-*.jar' \
  'junit-4*.jar' 'hamcrest-core-*.jar')
if [ -n "$PHONE" ]; then
  mkdir -p "$PHONE"
  mapfile -t SOURCES < <(ls "$APP"/main/java/com/clipcascade/{files,held,keys,share}/*.kt | grep -v '/Android[^/]*$')
  java -cp "$COMPILER" org.jetbrains.kotlin.cli.jvm.K2JVMCompiler -nowarn \
    -no-stdlib -no-reflect -jvm-target 17 -cp "$LIBRARIES" -d "$PHONE" "${SOURCES[@]}" "$ROOT/scripts/v1/e2e/phone/Phone.kt"
  printf '%s:%s' "$PHONE" "$LIBRARIES" >"$PHONE/classpath"
  exit
fi
PARTS=files,keys,link,pause,share,find,held,reading,scan
if [ -n "$READING" ]; then PARTS=reading; fi
ZXING=$(ls "${GRADLE_USER_HOME:-$HOME/.gradle}"/caches/modules-2/files-2.1/com.google.zxing/core/*/*/core-*[0-9].jar 2>/dev/null | tail -1 || true)
if [ -n "$ZXING" ]; then
  echo "Using $ZXING"
  LIBRARIES+="$ZXING:"
elif [ -n "$READING" ]; then
  :
elif [ -n "${CI:-}" ]; then
  echo "ZXing is missing. Build the app first."
  exit 1
else
  echo "Without the tests for scanning: build the app once to get ZXing."
  PARTS=files,keys,link,pause,share,find,held,reading
fi
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

of_parts() { for part in ${PARTS//,/ }; do ls "$1/com/clipcascade/$part"/$2; done; }
mapfile -t SOURCES < <(of_parts "$APP/main/java" '*.kt' | grep -v '/Android[^/]*$'; of_parts "$APP/test/java" '*.kt')
if [ -z "$READING" ]; then SOURCES+=("$APP"/main/java/com/clipcascade/look/Pace.kt "$APP"/test/java/com/clipcascade/look/*.kt); fi # The rest there only draws.
java -cp "$COMPILER" org.jetbrains.kotlin.cli.jvm.K2JVMCompiler \
  -no-stdlib -no-reflect -jvm-target 17 -cp "$LIBRARIES" -d "$WORK" "${SOURCES[@]}"
mapfile -t TESTS < <(cd "$APP/test/java" && of_parts . '*Test.kt' | sed 's|^\./||' | sed 's|/|.|g; s|\.kt$||')
if [ -z "$READING" ]; then TESTS+=(com.clipcascade.look.PaceTest); fi
if [ -n "$READING" ]; then
  START=(java "-Dclipcascade.root=$ROOT" "-Dclipcascade.reading=$READING" -cp "$WORK:$LIBRARIES")
  "${START[@]}" org.junit.runner.JUnitCore "${TESTS[@]}"
  exec "${START[@]}" com.clipcascade.reading.ReadPicturesKt "$PICTURES" "$TEXTS"
fi
# Little memory, so that a file kept in it would not go unnoticed.
java -Xmx400m -Dclipcascade.root="$ROOT" -cp "$WORK:$LIBRARIES" org.junit.runner.JUnitCore "${TESTS[@]}"
