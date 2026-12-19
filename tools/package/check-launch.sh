#!/usr/bin/env bash
# Load the signed app's libraries without starting or changing an installation.
set -euo pipefail
app=${1:?Usage: check-launch.sh APP_BUNDLE}
tmp=$(mktemp -d "${TMPDIR:-/tmp}/viventium-launch.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT
"$app/Contents/MacOS/Viventium" --icon "$tmp/icon.png" 32
test -s "$tmp/icon.png"
echo 'PASS: copied signed app launched and rendered its icon'
