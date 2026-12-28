#!/usr/bin/env bash
# Boots an emulator, opens the trial APK in Vietnamese and English, saves
# screenshots and prints every visible text with its position.
# Usage: android_smoke.sh <api-level> <apk> <output-dir>
set -euo pipefail
API=$1 APK=$2 OUT=$3
mkdir -p "$OUT"
TOOLS="$ANDROID_HOME/cmdline-tools/latest/bin"
ADB="$ANDROID_HOME/platform-tools/adb"
export ANDROID_AVD_HOME="$PWD/avd"
mkdir -p "$ANDROID_AVD_HOME"
IMAGE="system-images;android-$API;google_apis;x86_64"

(yes || true) | "$TOOLS/sdkmanager" --licenses >/dev/null || true
"$TOOLS/sdkmanager" --install platform-tools emulator "$IMAGE" >/dev/null
echo no | "$TOOLS/avdmanager" create avd --force --name v1 --package "$IMAGE" --device pixel_5
"$ANDROID_HOME/emulator/emulator" -avd v1 -no-window -no-audio -no-boot-anim -no-snapshot \
  -gpu swiftshader_indirect -memory 3072 >emulator.log 2>&1 &
EMULATOR=$!
trap '"$ADB" emu kill >/dev/null 2>&1 || true' EXIT
if ! timeout 420 bash -c "until [ \"\$('$ADB' shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')\" = 1 ]; do kill -0 $EMULATOR || exit 1; sleep 3; done"; then
  echo "::error::Emulator API $API did not boot"; tail -50 emulator.log; exit 1
fi

read_screen() { # name
  "$ADB" exec-out screencap -p >"$OUT/$1.png"
  "$ADB" shell uiautomator dump /sdcard/ui.xml >/dev/null
  "$ADB" exec-out cat /sdcard/ui.xml >"$OUT/$1.xml"
  echo "=== $1"
  python3 - "$OUT/$1.xml" <<'PY'
import sys, xml.etree.ElementTree as ET
for node in ET.parse(sys.argv[1]).iter("node"):
    text = node.get("text") or node.get("content-desc")
    if text:
        print(node.get("bounds"), node.get("class", "").split(".")[-1], repr(text))
PY
}

"$ADB" install -r "$APK"
"$ADB" logcat -c || true
for locale in vi-VN en-US; do
  "$ADB" shell am force-stop com.clipcascade
  "$ADB" shell cmd locale set-app-locales com.clipcascade --user 0 --locales "$locale" || true
  "$ADB" shell am start -W -n com.clipcascade/.MainActivity
  sleep 12
  read_screen "login-$locale"
  grep -q "com.clipcascade" "$OUT/login-$locale.xml" || { echo "::error::App is not on screen"; "$ADB" logcat -d | grep -E "AndroidRuntime|ReactNativeJS" | tail -60; exit 1; }
done
if "$ADB" logcat -d | grep -E "FATAL EXCEPTION|ReactNativeJS.*(TypeError|ReferenceError)"; then
  echo "::error::The app logged a crash"; "$ADB" logcat -d | grep -E "AndroidRuntime|ReactNativeJS" | tail -60; exit 1
fi
