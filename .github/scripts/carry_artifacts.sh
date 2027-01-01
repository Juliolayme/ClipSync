#!/usr/bin/env bash
# Download previous-release artifacts for platforms that were NOT bumped
# in this release, so the new release contains a full snapshot.
#
# Inputs (env):
#   BUMPED_KEYS   - JSON array of bumped version.json keys
#   OUT_DIR       - directory to write downloaded artifacts into
#   GH_TOKEN      - github token (set by workflow)
#
# Asset names are static (no version suffix). Mapping:
#   windows                       -> ClipCascade.exe, ClipCascade.msi
#   macos                         -> Apple Silicon and Intel macOS ZIPs
#   linux_gui OR linux_non_gui    -> ClipCascade_Linux.zip, ClipCascade_Linux.tar.xz
#   android                       -> ClipCascade.apk
#   server                        -> ClipCascade-Server-JRE_21.jar, clipcascade-may-chu.tar.gz,
#                                    ClipCascade-May-chu-Windows.zip, docker-compose.yml (if there),
#                                    ClipCascade-Server-licences.txt (if there)
#
# A platform that no release has had yet is left out, with a warning. Only a part
# of its files missing is an error. publish_release.sh knows the files that no
# release may lack.

set -euo pipefail

: "${BUMPED_KEYS:?BUMPED_KEYS env var required}"
: "${OUT_DIR:?OUT_DIR env var required}"

mkdir -p "$OUT_DIR"

is_bumped() {
  echo "$BUMPED_KEYS" | jq -e --arg k "$1" 'index($k) != null' >/dev/null
}

PREV_TAG=$(gh release list --limit 50 --json tagName,isDraft \
  --jq '[.[] | select(.isDraft==false) | .tagName] | map(select(startswith("v"))) | .[0] // ""')
PREVIOUS=""
if [ -n "$PREV_TAG" ]; then
  PREVIOUS=$(gh release view "$PREV_TAG" --json assets --jq '.assets[].name')
fi
had() { grep -qxF -- "$1" <<<"$PREVIOUS"; }

CARRY_OVER=()

# keep <platform> <file>...
keep() {
  local platform=$1 file
  shift
  for file in "$@"; do
    if had "$file"; then
      CARRY_OVER+=("$@")
      return
    fi
  done
  echo "::warning::$platform is not in this release: it was not built now, and the release before does not have it."
}

if ! is_bumped windows; then
  keep Windows "ClipCascade.exe" "ClipCascade.msi"
fi
if ! is_bumped macos; then
  keep macOS "ClipCascade-Apple_macOS.ARM_M-Series.zip" "ClipCascade-Apple_macOS.Intel-Series.zip"
fi
# Linux package is built fresh if EITHER linux variant bumped; carry over only
# when neither was bumped.
if ! is_bumped linux_gui && ! is_bumped linux_non_gui; then
  keep Linux "ClipCascade_Linux.zip" "ClipCascade_Linux.tar.xz"
fi
if ! is_bumped android; then
  keep Android "ClipCascade.apk"
fi
if ! is_bumped server; then
  keep Server "ClipCascade-Server-JRE_21.jar" "clipcascade-may-chu.tar.gz" "ClipCascade-May-chu-Windows.zip"
  # The first is only there when this project publishes a Docker image, the second since the
  # packages carry their licences.
  for file in docker-compose.yml ClipCascade-Server-licences.txt; do
    if had "$file"; then CARRY_OVER+=("$file"); fi
  done
fi

if [ ${#CARRY_OVER[@]} -eq 0 ]; then
  echo "Nothing to carry over."
  exit 0
fi

echo "Assets to carry over: ${CARRY_OVER[*]}"

echo "Carrying assets from previous release: $PREV_TAG"

PATTERNS=()
for a in "${CARRY_OVER[@]}"; do
  PATTERNS+=("--pattern" "$a")
done

if ! gh release download "$PREV_TAG" \
  --dir "$OUT_DIR" \
  "${PATTERNS[@]}"; then
  echo "::error::Failed to download required carry-over assets from $PREV_TAG." >&2
  exit 1
fi

# gh can succeed when only some patterns match. Verify every expected file
# before allowing the workflow to compose notes or publish a release.
missing=0
for a in "${CARRY_OVER[@]}"; do
  if [ ! -s "$OUT_DIR/$a" ]; then
    echo "::error::Missing or empty carry-over asset from $PREV_TAG: $a" >&2
    missing=1
  fi
done
if [ "$missing" -ne 0 ]; then
  exit 1
fi

echo "Carried-over assets:"
ls -la "$OUT_DIR" || true
