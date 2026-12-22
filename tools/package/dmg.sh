#!/bin/bash
# Both the first build and the final (possibly stapled) app use the same Finder layout.
set -euo pipefail
umask 077
layout=${1:?Usage: dmg.sh APP_LAYOUT NEW_DMG [PREBUILT_LAYOUT_TOOL]}
output=${2:?Supply the new disk image path}
case "$output" in *.dmg) ;; *) exit 2 ;; esac
test ! -e "$output" && test ! -L "$output" || exit 2
test -d "$layout/Viventium AI.app" && test ! -L "$layout/Viventium AI.app" || exit 2
test -L "$layout/Applications" && test "$(readlink "$layout/Applications")" = /Applications || exit 2
work=$(mktemp -d "$(dirname "$output")/.dmg.XXXXXXXX")
volume="$work/volume"
mounted=
detach() {
  if [ -n "$mounted" ]; then
    hdiutil detach "$volume" || return 1
    mounted=
  fi
}
cleanup() {
  detach || return 1
  rm -rf "$work"
}
trap cleanup EXIT
tool=${3:-}
if [ -z "$tool" ]; then
  tool="$work/layout"
  swiftc -target arm64-apple-macos15.0 -module-cache-path "$work/modules" \
    "$(dirname "$0")/dmg.swift" -o "$tool"
fi
mkdir "$volume"
umask 022
# Keep room for both TIFF resolutions and filesystem overhead, even with a small bundle.
kb=$(du -skA "$layout" | awk '{print $1}')
hdiutil create -volname "Viventium AI" -srcfolder "$layout" -size "$((kb * 5 / 4 + 24576))k" \
  -fs HFS+ -format UDRW "$work/source.dmg"
hdiutil attach -readwrite -noautoopen -nobrowse -mountpoint "$volume" "$work/source.dmg"
mounted=1
"$tool" art "$volume" "$(dirname "$0")/drag-window.webp"
"$tool" layout "$volume"
cp "$volume/.DS_Store" "$work/store"
cp "$volume/.background/Install.tiff" "$work/art"
detach
hdiutil convert "$work/source.dmg" -format UDZO -o "$work/final.dmg"
hdiutil attach -readonly -noautoopen -nobrowse -mountpoint "$volume" "$work/final.dmg"
mounted=1
cmp "$volume/.DS_Store" "$work/store"
cmp "$volume/.background/Install.tiff" "$work/art"
test "$(readlink "$volume/Applications")" = /Applications
codesign --verify --deep --strict "$volume/Viventium AI.app"
detach
mv "$work/final.dmg" "$output"
