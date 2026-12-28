#!/usr/bin/env bash
# Boots an emulator, runs the prebuilt test APKs and pulls the Android output.
# Usage: run_on_emulator.sh <api-level> <apk-dir> <output.json>
set -euo pipefail
API=$1 APKS=$2 OUTPUT=$3
TOOLS="$ANDROID_HOME/cmdline-tools/latest/bin"
ADB="$ANDROID_HOME/platform-tools/adb"
# avdmanager and the emulator otherwise disagree when XDG_CONFIG_HOME is set.
export ANDROID_AVD_HOME="$PWD/avd"
mkdir -p "$ANDROID_AVD_HOME"
IMAGE="system-images;android-$API;google_apis;x86_64"

(yes || true) | "$TOOLS/sdkmanager" --licenses >/dev/null || true
"$TOOLS/sdkmanager" --install platform-tools emulator "$IMAGE" >/dev/null
echo no | "$TOOLS/avdmanager" create avd --force --name gate1 --package "$IMAGE" --device pixel_5
"$ANDROID_HOME/emulator/emulator" -avd gate1 -no-window -no-audio -no-boot-anim -no-snapshot \
  -gpu swiftshader_indirect -memory 3072 >emulator.log 2>&1 &
EMULATOR=$!
trap '"$ADB" emu kill >/dev/null 2>&1 || true' EXIT

if ! timeout 420 bash -c "until [ \"\$('$ADB' shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')\" = 1 ]; do kill -0 $EMULATOR || exit 1; sleep 3; done"; then
  echo "::error::Emulator API $API did not boot"; tail -50 emulator.log; exit 1
fi
[ "$("$ADB" shell getprop ro.build.version.sdk | tr -d '\r')" = "$API" ] || { echo "::error::wrong API level"; exit 1; }

"$ADB" install -r "$APKS/app-debug.apk"
"$ADB" install -r "$APKS/app-debug-androidTest.apk"
"$ADB" logcat -c || true
"$ADB" shell am instrument -w com.clipcascade.test/androidx.test.runner.AndroidJUnitRunner | tee instrument.log
# `am instrument` exits 0 even when tests fail, so the exact summary is required.
if ! tr -d '\r' <instrument.log | grep -qx 'OK (4 tests)'; then
  echo "::error::Android device tests failed on API $API"
  "$ADB" logcat -d -b all >logcat.txt || true
  grep -E "clipcascade|lowmemorykiller|am_kill|am_proc_died|am_crash|Fatal signal|F DEBUG|AndroidRuntime|TestRunner" logcat.txt | tail -150
  exit 1
fi
"$ADB" exec-out run-as com.clipcascade cat files/gate1_android_output.json >"$OUTPUT"
