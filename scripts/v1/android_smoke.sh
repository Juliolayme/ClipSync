#!/usr/bin/env bash
# Boots an emulator and walks through the trial APK in Vietnamese and English,
# saves screenshots and prints every visible text with its position.
# With a server jar it also signs in and syncs with a second device.
# Usage: android_smoke.sh <api-level> <apk> <output-dir> [<server.jar> <part of the walk>]
set -euo pipefail
API=$1 APK=$2 OUT=$3 SERVER_JAR=${4:-} PART=${5:-use}
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
SMOKE="$ROOT/ClipCascade_Mobile/scripts/smoke"
mkdir -p "$OUT"
TOOLS="$ANDROID_HOME/cmdline-tools/latest/bin"
ADB="$ANDROID_HOME/platform-tools/adb"
export ANDROID_AVD_HOME="$PWD/avd"
mkdir -p "$ANDROID_AVD_HOME"
IMAGE="system-images;android-$API;google_apis;x86_64"

BACKGROUND=()
SERVER=
stop_all() {
  "$ADB" emu kill >/dev/null 2>&1 || true
  for pid in "${BACKGROUND[@]}"; do kill "$pid" 2>/dev/null || true; done
  if [ -n "$SERVER" ]; then "$SERVER" stop || true; "$SERVER" stop direct || true; fi
}
trap stop_all EXIT

# The slowest preparation runs beside the others.
(
  (yes || true) 2>/dev/null | "$TOOLS/sdkmanager" --licenses >/dev/null || true
  "$TOOLS/sdkmanager" --install platform-tools emulator "$IMAGE" >/dev/null
) &
SDK=$!

WALK=()
if [ -n "$SERVER_JAR" ]; then
  # A throwaway server with a throwaway password, only on this runner.
  WORK=$(mktemp -d)
  PASSWORD="Trial-$(openssl rand -hex 8)"
  SERVER="$WORK/server.sh"
  cat >"$SERVER" <<SH
#!/usr/bin/env bash
set -euo pipefail
# "direct" is a second server that only introduces the devices to each other.
if [ "\${2:-}" = direct ]; then
  mkdir -p "$WORK/direct"; cd "$WORK/direct"
  export CC_PORT=8081 CC_P2P_ENABLED=true CC_P2P_STUN_URL=
else
  cd "$WORK"
  export CC_PORT=8080
fi
if [ "\$1" = stop ]; then
  [ -f pid ] || exit 0
  kill "\$(cat pid)" 2>/dev/null || true
  while kill -0 "\$(cat pid)" 2>/dev/null; do sleep 0.5; done
  exit 0
fi
# The Share tab needs a server that offers it, and room for large files in between.
if [[ "$PART" = share* ]]; then export CC_SHARE_ENABLED=true CC_FILE_RELAY_LIMIT_MiB=2000; fi
# The same for links. Share stays off there, because the app has to show them without it.
if [[ "$PART" = computer || "$PART" = links ]]; then export CC_LINKS_ENABLED=true; fi
# Blocked names stay blocked for as long as the walk needs to look at them.
CC_ADMIN_INITIAL_PASSWORD="$PASSWORD" CC_LOCK_TIMEOUT_SECONDS=600 nohup java -jar "$(realpath "$SERVER_JAR")" >>"$(realpath "$OUT")/server.log" 2>&1 &
echo \$! >pid
timeout 120 bash -c "until curl -sf -o /dev/null http://localhost:\$CC_PORT/login; do sleep 1; done"
SH
  chmod +x "$SERVER"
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
  if ! "$SERVER" start; then
    echo "::error::The server did not start"; tail -50 "$OUT/server.log"; exit 1
  fi
  python3 "$SMOKE/peer.py" http://localhost:8080 admin "$PASSWORD"
  if [ "$PART" = keys ]; then
    python3 "$SMOKE/key_peer.py" http://localhost:8080 "$PASSWORD"
    "$SERVER" start direct
    python3 "$SMOKE/key_peer.py" http://localhost:8081 "$PASSWORD" direct
    "$SERVER" stop direct
  fi
  if [ "$PART" = pair ]; then
    python3 "$SMOKE/whole_computer.py" http://localhost:8080 "$PASSWORD"
  fi
  if [[ $PART == *direct ]]; then
    "$SERVER" start direct
    python3 "$SMOKE/peer.py" http://localhost:8081 admin "$PASSWORD" direct
    "$SERVER" stop direct
  fi
  WALK=("$PART" 8080 "$PASSWORD" "$WORK/helper.apk" "$SERVER")
fi

wait "$SDK"
# The camera of the emulator looks into a room. This hangs a picture right in
# front of it, which the walk replaces with the QR codes to scan.
export SCENE_FOLDER="$ANDROID_HOME/emulator/resources"
cat >"$SCENE_FOLDER/Toren1BD.posters" <<'POSTERS'
poster wall
size 1.2 1.2
position 0.28 -0.19 -1.8
rotation 0 0 0
default poster.png
POSTERS
echo no | "$TOOLS/avdmanager" create avd --force --name v1 --package "$IMAGE" --device pixel_5
"$ANDROID_HOME/emulator/emulator" -avd v1 -no-window -no-audio -no-boot-anim -no-snapshot \
  -camera-back virtualscene -camera-front emulated -gpu swiftshader_indirect -memory 3072 >emulator.log 2>&1 &
EMULATOR=$!
wait_for_boot() {
  if ! timeout 420 bash -c "until [ \"\$('$ADB' shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')\" = 1 ]; do kill -0 $EMULATOR || exit 1; sleep 3; done"; then
    echo "::error::Emulator API $API did not boot"; tail -50 emulator.log; exit 1
  fi
}
wait_for_boot
if [ "$API" -lt 33 ]; then
  # No language for each app yet, so the whole phone speaks Vietnamese.
  # The connection can drop for a moment right after the start.
  for _ in 1 2 3 4 5; do "$ADB" root && break; sleep 5; "$ADB" wait-for-device; done
  sleep 3; "$ADB" wait-for-device
  "$ADB" shell "settings put system system_locales vi-VN; setprop persist.sys.locale vi-VN; sync"
  "$ADB" reboot; sleep 10; "$ADB" wait-for-device
  wait_for_boot
  echo "phone language: $("$ADB" shell getprop persist.sys.locale)"
fi

# On a slow runner parts of Android itself can stop responding right after the
# start, and their dialog would cover the app. The walk still finds crashes and
# hangs of ClipCascade in the log.
"$ADB" shell settings put global hide_error_dialogs 1
timeout 120 bash -c "until '$ADB' shell dumpsys window 2>/dev/null | grep -q 'mCurrentFocus.*Launcher'; do sleep 2; done" || true
sleep 10
# Some minutes after the start Google Play services opens its own "Set up
# Nearby Share" window over whatever is on screen. ClipCascade does not use it.
"$ADB" shell pm disable-user --user 0 com.google.android.gms || true
"$ADB" install -r "$APK"
"$ADB" logcat -c || true
if ! python3 -u "$SMOKE/walk.py" "$ADB" "$OUT" "${WALK[@]}"; then
  echo "The emulator about its camera:"; grep -iE "camera|scene|poster" emulator.log | tail -20 || true
  "$ADB" logcat -d | grep -iE "The camera |camera.*( E | F )" | tail -20 || true
  "$ADB" logcat -d | grep -E " E AndroidRuntime|ReactNativeJS|ReactNative:|TileService|CustomTile|ActivityTaskManager.*clipcascade" | tail -60 || true
  exit 1
fi
