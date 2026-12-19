#!/usr/bin/env bash
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
cd "$root"
# The release runs on the project's pinned Python (.python-version), not on whatever python3 is first in PATH.
# release.py's steps and build.sh call python3 themselves, so the pinned one goes first in PATH for the whole run.
pin=$(tr -d '[:space:]' < .python-version)
pinned=$(uv python find --system --no-python-downloads "$pin") || {
  echo "release.sh needs Python $pin: uv python install $pin" >&2; exit 1; }
first=$(mktemp -d "${TMPDIR:-/tmp}/release-python.XXXXXX")
trap 'rm -rf "$first"' EXIT
ln -s "$pinned" "$first/python3"
PATH="$first:$PATH" python3 tools/package/release.py "$@"
