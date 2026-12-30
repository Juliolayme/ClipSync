#!/usr/bin/env bash
# Says before the builds which secrets and variables are missing. Every variable
# here is "true" or "false", never the value itself. See docs/v1/PHAT_HANH.md.
set -euo pipefail
missing=()
need() { local name; for name in "$@"; do [ "${!name:-false}" = true ] || missing+=("$name"); done; }
if [ "${ANDROID:-false}" = true ]; then
  need ANDROID_KEYSTORE_BASE64 ANDROID_KEYSTORE_PASSWORD ANDROID_KEY_PASSWORD ANDROID_KEYSTORE_FILENAME ANDROID_KEY_ALIAS
fi
if [ "${DOCKER:-false}" = true ]; then need DOCKERHUB_USERNAME DOCKERHUB_TOKEN; fi
if [ ${#missing[@]} -gt 0 ]; then
  echo "::error::Not set under Settings > Secrets and variables > Actions: ${missing[*]}. Nothing was built or published. See docs/v1/PHAT_HANH.md." >&2
  exit 1
fi
echo "Everything that signs and publishes is there."
