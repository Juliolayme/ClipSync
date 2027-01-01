#!/usr/bin/env bash
# Builds the library with which the Android app reads pictures, but for this
# computer, tests the code around it and reads a folder of PNG pictures with both.
# The same steps and the same numbers as on a phone, only faster to try.
# Usage: reading_trial.sh <pictures> <folder for what was read> [<folder to build in>]
# Needs Java, cmake, ninja, a C++ compiler and the font DejaVu Sans. Then count the mistakes with
#        docs/v1/ocr_trial/read_trial.py --read-by-phone <pictures> <folder with what was read>
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
mkdir -p "$2"
WORK=$(realpath -m "${3:-$ROOT/ClipCascade_Mobile/src/android/reading/build/computer}")
cmake -S "$ROOT/ClipCascade_Mobile/src/android/reading/src/main/cpp" -B "$WORK" -G Ninja -DSOURCES="$WORK-sources" >/dev/null
ninja -C "$WORK" reading | tail -1
"$ROOT/scripts/v1/android_core_tests.sh" --reading "$WORK/libreading.so" "$1" "$2"
