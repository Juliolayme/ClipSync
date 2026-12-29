#!/usr/bin/env bash
# Tests the parts of the Android app that need no phone, on any computer with
# Java. The app has no unit test libraries, so this uses the Kotlin compiler and
# the JUnit that every Gradle distribution brings along; nothing is downloaded.
# Usage: android_core_tests.sh [<Gradle folder>]
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
APP="$ROOT/ClipCascade_Mobile/src/android/app/src"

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
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

mapfile -t SOURCES < <(ls "$APP"/main/java/com/clipcascade/{files,link}/*.kt | grep -v '/Android[^/]*$'; ls "$APP"/test/java/com/clipcascade/{files,link}/*.kt)
java -cp "$COMPILER" org.jetbrains.kotlin.cli.jvm.K2JVMCompiler \
  -no-stdlib -no-reflect -jvm-target 17 -cp "$LIBRARIES" -d "$WORK" "${SOURCES[@]}"
mapfile -t TESTS < <(cd "$APP/test/java" && ls com/clipcascade/{files,link}/*Test.kt | sed 's|/|.|g; s|\.kt$||')
# Little memory, so that a file kept in it would not go unnoticed.
java -Xmx400m -Dclipcascade.root="$ROOT" -cp "$WORK:$LIBRARIES" org.junit.runner.JUnitCore "${TESTS[@]}"
