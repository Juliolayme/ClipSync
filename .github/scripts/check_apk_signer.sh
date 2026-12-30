#!/usr/bin/env bash
# Stops a release whose APK carries the public debug key of the trial builds:
# anybody could then make an "update" for it.
# Usage: check_apk_signer.sh <apk>. APKSIGNER can name the tool.
set -euo pipefail
apk=$1
signer=${APKSIGNER:-$(ls -d "$ANDROID_HOME"/build-tools/*/ | sort -V | tail -1)apksigner}
certificates=$("$signer" verify --print-certs "$apk")
grep -E 'certificate (DN|SHA-256 digest)' <<<"$certificates"
if ! grep -q 'certificate SHA-256 digest' <<<"$certificates"; then
  echo "::error::The APK is not signed." >&2
  exit 1
fi
# The debug key comes with every React Native project. Its name could be used for another key too, so both count.
if grep -qiE 'CN=Android Debug|fac61745dc0903786fb9ede62a962b399f7348f0bb6f899b8332667591033b9c' <<<"$certificates"; then
  echo "::error::The APK is signed with the debug key of the trial builds. See docs/v1/PHAT_HANH.md." >&2
  exit 1
fi
