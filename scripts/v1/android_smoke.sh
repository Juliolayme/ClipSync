#!/usr/bin/env bash
# Boots an emulator and walks through the trial APK in Vietnamese and English,
# saves screenshots and prints every visible text with its position.
# With a server jar it also signs in and syncs with a second device.
# Usage: android_smoke.sh <api-level> <apk> <output-dir> [<server.jar>]
set -euo pipefail
API=$1 APK=$2 OUT=$3 SERVER_JAR=${4:-}
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
SMOKE="$ROOT/ClipCascade_Mobile/scripts/smoke"
mkdir -p "$OUT"
TOOLS="$ANDROID_HOME/cmdline-tools/latest/bin"
ADB="$ANDROID_HOME/platform-tools/adb"
export ANDROID_AVD_HOME="$PWD/avd"
mkdir -p "$ANDROID_AVD_HOME"
IMAGE="system-images;android-$API;google_apis;x86_64"

BACKGROUND=()
stop_all() {
  "$ADB" emu kill >/dev/null 2>&1 || true
  for pid in "${BACKGROUND[@]}"; do kill "$pid" 2>/dev/null || true; done
}
trap stop_all EXIT

wait_for_url() { # url, seconds
  timeout "$2" bash -c "until curl -skf -o /dev/null '$1'; do sleep 1; done"
}

WALK=()
if [ -n "$SERVER_JAR" ]; then
  # A throwaway server with a throwaway password, only on this runner.
  WORK=$(mktemp -d)
  PASSWORD="Trial-$(openssl rand -hex 8)"
  JAR=$(realpath "$SERVER_JAR")
  (cd "$WORK" && CC_ADMIN_INITIAL_PASSWORD="$PASSWORD" CC_PORT=8080 exec java -jar "$JAR") >"$OUT/server.log" 2>&1 &
  BACKGROUND+=($!)
  # Two wrong places to sign in to: an untrusted certificate, and a web page
  # that is not ClipCascade.
  openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=10.0.2.2" -addext "subjectAltName=IP:10.0.2.2" \
    -keyout "$WORK/key.pem" -out "$WORK/cert.pem" 2>/dev/null
  mkdir "$WORK/page" && echo "<h1>Router</h1>" >"$WORK/page/login"
  python3 - "$WORK" <<'PY' >/dev/null 2>&1 &
import functools, http.server, ssl, sys, threading
handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=sys.argv[1] + "/page")
secure = http.server.ThreadingHTTPServer(("0.0.0.0", 8443), handler)
context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain(sys.argv[1] + "/cert.pem", sys.argv[1] + "/key.pem")
secure.socket = context.wrap_socket(secure.socket, server_side=True)
threading.Thread(target=secure.serve_forever, daemon=True).start()
http.server.ThreadingHTTPServer(("0.0.0.0", 8090), handler).serve_forever()
PY
  BACKGROUND+=($!)
  "$SMOKE/clip-helper/build.sh" "$WORK/helper.apk" "$ROOT/ClipCascade_Mobile/src/android/app/debug.keystore"
  if ! wait_for_url http://localhost:8080/login 120; then
    echo "::error::The server did not start"; tail -50 "$OUT/server.log"; exit 1
  fi
  python3 "$SMOKE/peer.py" http://localhost:8080 admin "$PASSWORD"
  WALK=(8080 "$PASSWORD" "$WORK/helper.apk")
fi

(yes || true) | "$TOOLS/sdkmanager" --licenses >/dev/null || true
"$TOOLS/sdkmanager" --install platform-tools emulator "$IMAGE" >/dev/null
echo no | "$TOOLS/avdmanager" create avd --force --name v1 --package "$IMAGE" --device pixel_5
"$ANDROID_HOME/emulator/emulator" -avd v1 -no-window -no-audio -no-boot-anim -no-snapshot \
  -gpu swiftshader_indirect -memory 3072 >emulator.log 2>&1 &
EMULATOR=$!
if ! timeout 420 bash -c "until [ \"\$('$ADB' shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')\" = 1 ]; do kill -0 $EMULATOR || exit 1; sleep 3; done"; then
  echo "::error::Emulator API $API did not boot"; tail -50 emulator.log; exit 1
fi

# On a slow runner parts of Android itself can stop responding right after the
# start, and their dialog would cover the app. The walk still finds crashes and
# hangs of ClipCascade in the log.
"$ADB" shell settings put global hide_error_dialogs 1
timeout 120 bash -c "until '$ADB' shell dumpsys window 2>/dev/null | grep -q 'mCurrentFocus.*Launcher'; do sleep 2; done" || true
sleep 20
"$ADB" install -r "$APK"
"$ADB" logcat -c || true
if ! python3 -u "$SMOKE/walk.py" "$ADB" "$OUT" "${WALK[@]}"; then
  "$ADB" logcat -d | grep -E " E AndroidRuntime|ReactNativeJS|ReactNative:|TileService|CustomTile|ActivityTaskManager.*clipcascade" | tail -60 || true
  exit 1
fi
