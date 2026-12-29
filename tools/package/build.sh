#!/usr/bin/env bash
# Build the native Apple silicon app and its drag-to-Applications disk image.
set -euo pipefail
umask 077
root=$(cd "$(dirname "$0")/../.." && pwd)
out=${1:?Usage: build.sh NEW_OUTPUT_DIR VERSION BUILD_NUMBER}
version=${2:?Supply a version such as 0.1.0}
build=${3:?Supply an increasing build number}
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ && "$build" =~ ^[0-9]+$ ]]
# VX_SIGN_STANDIN=1: a dry run of the signed build with no Apple account (ad-hoc, with hardened runtime). It is never
# combined with a real identity, so an ad-hoc signature can never reach a release.
if [ -n "${VX_SIGN_STANDIN:-}" ] && [ "${VX_SIGN_IDENTITY:--}" != - ]; then
  echo "VX_SIGN_STANDIN is a dry run: it signs ad-hoc only, never with $VX_SIGN_IDENTITY" >&2; exit 1
fi
# The release certificate (signing.sh) is not Apple's, so two things a Developer ID settles are said by the release:
# VX_SIGN_TIMESTAMP=yes|no, whether Apple's time service signs for it, and VX_SIGN_LIBRARY=yes|no, whether the launcher
# needs leave to load Sparkle, which carries the same certificate but no team. With the updater in, only yes makes an app
# that opens.
own=$(bash "$root/tools/package/signing.sh" id 2>/dev/null || true)
if [ -n "$own" ] && [ "${VX_SIGN_IDENTITY:--}" = "$own" ]; then
  for said in "${VX_SIGN_TIMESTAMP:-}" "${VX_SIGN_LIBRARY:-}"; do
    case "$said" in yes|no) ;; *) echo "The release certificate needs VX_SIGN_TIMESTAMP and VX_SIGN_LIBRARY, yes or no" >&2; exit 1 ;; esac
  done
  : "${VX_SIGN_KEYCHAIN:?The release certificate needs VX_SIGN_KEYCHAIN, the file that holds its key}"
  if [ "$VX_SIGN_LIBRARY" = no ] && [ -n "${VX_UPDATE_FEED:-}${VX_UPDATE_PUBLIC_KEY:-}" ]; then
    echo "VX_SIGN_LIBRARY=no with the updater in: macOS would not load Sparkle, and the app stops at launch. Say yes" >&2; exit 1
  fi
else
  own=
fi
mkdir "$out"
out=$(cd "$out" && pwd)
tmp=$(mktemp -d "$out/.build.XXXXXXXX")
layout="$tmp/layout"
volume="$tmp/volume"
app_name="Viventium AI.app"
app="$layout/$app_name"
image="$tmp/Viventium AI.dmg"
mounted=
cleanup() {
  if [ -n "$mounted" ]; then hdiutil detach "$volume" || return; fi
  rm -rf "$tmp"
}
trap cleanup EXIT
# The private output directory contains a bundle that any user can read and open.
umask 022
bin="$app/Contents/MacOS/Viventium"
peer="$app/Contents/Helpers/ViventiumNearby"
mkdir -p "$app/Contents/Helpers" "$app/Contents/MacOS" "$app/Contents/Resources" "$tmp/AppIcon.iconset" "$volume"
python3 "$root/tools/package/export.py" --payload "$app/Contents/Resources/Light"
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$root" python3 -c 'import json; from settings import setup_catalog; print(json.dumps(setup_catalog()))' \
  > "$app/Contents/Resources/SetupAccounts.json"
sparkle=
flags=()
if [ -n "${VX_UPDATE_FEED:-}${VX_UPDATE_PUBLIC_KEY:-}" ]; then
  : "${VX_UPDATE_FEED:?Both the feed URL and EdDSA public key are required}"
  : "${VX_UPDATE_PUBLIC_KEY:?Both the feed URL and EdDSA public key are required}"
  sparkle=$(python3 "$root/tools/package/sparkle.py" "${VX_SPARKLE_CACHE:-$out/.sparkle}")
  mkdir -p "$app/Contents/Frameworks"
  ditto "$sparkle/Sparkle.framework" "$app/Contents/Frameworks/Sparkle.framework"
  cp "$sparkle/LICENSE" "$app/Contents/Resources/Sparkle-LICENSE.txt"
  flags=(-F "$sparkle" -framework Sparkle -Xlinker -rpath -Xlinker @executable_path/../Frameworks)
fi
printf '%s\n' "$version" > "$app/Contents/Resources/Light/.vx-version"
python3 - "$app/Contents/Resources/Light" <<'IDENTITY'
import hashlib, sys
from pathlib import Path
root = Path(sys.argv[1])
file = root / '.vx-release'
file.write_text(hashlib.sha256((file.read_text() + (root / '.vx-version').read_text()).encode()).hexdigest() + ' packaged\n')
IDENTITY
source=$(cat "$app/Contents/Resources/Light/.vx-release")
swiftc -target arm64-apple-macos15.0 -O -module-cache-path "$tmp/modules" \
  -o "$bin" "$root/tools/menubar/main.swift" ${flags[@]+"${flags[@]}"}
swiftc -target arm64-apple-macos15.0 -O -module-cache-path "$tmp/modules" \
  -o "$peer" "$root/tools/nearby/main.swift"
for side in 16 32 128 256 512; do
  "$bin" "$root" --icon "$tmp/AppIcon.iconset/icon_${side}x${side}.png" "$side"
  "$bin" "$root" --icon "$tmp/AppIcon.iconset/icon_${side}x${side}@2x.png" "$((side * 2))"
done
iconutil -c icns -o "$app/Contents/Resources/AppIcon.icns" "$tmp/AppIcon.iconset"
cat >"$app/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleIdentifier</key><string>ai.viventium.light</string>
  <key>CFBundleName</key><string>Viventium AI</string>
  <key>CFBundleDisplayName</key><string>Viventium AI</string>
  <key>NSHumanReadableCopyright</key><string>© 2026 xPerfect.ai</string>
  <key>CFBundleExecutable</key><string>Viventium</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$version</string>
  <key>CFBundleVersion</key><string>$build</string>
  <key>LSMinimumSystemVersion</key><string>15.0</string>
  <key>LSApplicationCategoryType</key><string>public.app-category.productivity</string>
  <key>LSUIElement</key><true/>
  <key>NSLocalNetworkUsageDescription</key><string>Viventium AI connects to your paired iPhone nearby for chat and calls.</string>
  <key>NSBonjourServices</key><array><string>_viventium._tcp</string><string>_viventium._udp</string></array>
  <key>NSCalendarsFullAccessUsageDescription</key><string>Viventium AI reads your coming events so it knows your days ahead.</string>
  <key>NSCalendarsUsageDescription</key><string>Viventium AI reads your coming events so it knows your days ahead.</string>
  <key>NSDocumentsFolderUsageDescription</key><string>Viventium AI keeps what it learns about you here, in a folder called Life. What it reads here can go to the AI you connect, so it gets to know you.</string>
  <key>NSDesktopFolderUsageDescription</key><string>Files you ask for can be saved here. Viventium AI also looks for recent work on your Desktop, to help you pick up where you left off. What it reads here can go to the AI you connect.</string>
  <key>NSDownloadsFolderUsageDescription</key><string>Files you ask for can be saved here. Viventium AI also looks for recent notes and files, to know what you are working on. What it reads here can go to the AI you connect.</string>
  <key>NSMicrophoneUsageDescription</key><string>So you can talk with Viventium AI. It listens only while the microphone is on.</string>
  <key>NSCameraUsageDescription</key><string>Record a video note to send in your conversation.</string>
  <key>ViventiumPackaged</key><true/>
  <key>ViventiumSource</key><string>$source</string>
</dict></plist>
EOF
if [ -n "$sparkle" ]; then
  python3 - "$app/Contents/Info.plist" <<'PYLIST'
import base64, os, plistlib, sys
from urllib.parse import urlparse
url = os.environ['VX_UPDATE_FEED']
if urlparse(url).scheme not in ('https', 'http') or (urlparse(url).scheme == 'http' and urlparse(url).hostname not in ('localhost', '127.0.0.1')):
    raise SystemExit('The update feed must use HTTPS (loopback HTTP is allowed for local QA)')
key = os.environ['VX_UPDATE_PUBLIC_KEY']
if len(base64.b64decode(key, validate=True)) != 32:
    raise SystemExit('The update public key must be a base64 Ed25519 public key')
with open(sys.argv[1], 'rb') as f: info = plistlib.load(f)
info.update(SUFeedURL=url, SUPublicEDKey=key, SUEnableAutomaticChecks=True,
            SUAutomaticallyUpdate=True, SUVerifyUpdateBeforeExtraction=True, SURequireSignedFeed=True)
with open(sys.argv[1], 'wb') as f: plistlib.dump(info, f)
PYLIST
  if [[ "${VX_PUBLIC_UPDATE_COUNT:-}" == yes && "$VX_UPDATE_FEED" == https://www.viventium.ai/updates/appcast.xml &&
        -z "${VX_SIGN_STANDIN:-}" && ( -n "$own" || "${VX_SIGN_IDENTITY:-}" == "Developer ID Application: "* ) ]]; then
    plutil -insert ViventiumCountUpdates -bool YES "$app/Contents/Info.plist"
  fi
fi
plutil -lint "$app/Contents/Info.plist"
ln -s /Applications "$layout/Applications"
# Sign real nested bundles inside-out. Never use --deep for signing.
# A real identity: hardened runtime and a secure timestamp on every part (the notary service requires both).
# The stand-in: hardened runtime, ad-hoc; with Sparkle in, the launcher may load Sparkle's ad-hoc framework only through
# the test-only library exception (a Developer ID build loads it as its own team's code).
identity=${VX_SIGN_IDENTITY:--}
sign_options=()
app_options=()
# Under the hardened runtime the app reads Calendar only with its entitlement (My days ahead's calendar note), and asks
# for the microphone only with its own (her voice in the menu bar: call/mac_voice.py, the app's child).
calendar_entitlement='<key>com.apple.security.personal-information.calendars</key><true/>'
microphone_entitlement='<key>com.apple.security.device.audio-input</key><true/>'
camera_entitlement='<key>com.apple.security.device.camera</key><true/>'
if [ "$identity" != - ]; then sign_options=(--options runtime --timestamp)
  library=""
  if [ -n "$own" ]; then
    if [ "$VX_SIGN_TIMESTAMP" = no ]; then sign_options=(--options runtime --timestamp=none); fi
    sign_options+=(--keychain "$VX_SIGN_KEYCHAIN")
    if [ -n "$sparkle" ] && [ "$VX_SIGN_LIBRARY" = yes ]; then library='<key>com.apple.security.cs.disable-library-validation</key><true/>'; fi
  fi
  cat >"$tmp/app.entitlements" <<APP
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>$calendar_entitlement$microphone_entitlement$camera_entitlement$library</dict></plist>
APP
  app_options=(--entitlements "$tmp/app.entitlements")
elif [ -n "${VX_SIGN_STANDIN:-}" ]; then
  sign_options=(--options runtime)
  library=""
  if [ -n "$sparkle" ]; then library='<key>com.apple.security.cs.disable-library-validation</key><true/>'; fi
  cat >"$tmp/standin.entitlements" <<STANDIN
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>$calendar_entitlement$microphone_entitlement$camera_entitlement$library</dict></plist>
STANDIN
  app_options=(--entitlements "$tmp/standin.entitlements")
fi
if [ -n "$sparkle" ]; then
  framework="$app/Contents/Frameworks/Sparkle.framework/Versions/B"
  # (Sparkle's own order and commands; its Downloader keeps the entitlements it ships with)
  codesign --force ${sign_options[@]+"${sign_options[@]}"} --sign "$identity" "$framework/XPCServices/Installer.xpc"
  codesign --force ${sign_options[@]+"${sign_options[@]}"} --preserve-metadata=entitlements --sign "$identity" \
    "$framework/XPCServices/Downloader.xpc"
  for code in "$framework/Autoupdate" "$framework/Updater.app" "$app/Contents/Frameworks/Sparkle.framework"; do
    codesign --force ${sign_options[@]+"${sign_options[@]}"} --sign "$identity" "$code"
  done
fi
codesign --force ${sign_options[@]+"${sign_options[@]}"} --sign "$identity" "$peer"
codesign --force ${sign_options[@]+"${sign_options[@]}"} ${app_options[@]+"${app_options[@]}"} --sign "$identity" "$app"
bash "$root/tools/package/dmg.sh" "$layout" "$image"
hdiutil attach -readonly -noautoopen -nobrowse -mountpoint "$volume" "$image"
mounted=1
codesign --verify --deep --strict --verbose=2 "$volume/$app_name"
ditto "$volume/$app_name" "$tmp/Applications/$app_name"
hdiutil detach "$volume"
mounted=
codesign --verify --deep --strict --verbose=2 "$tmp/Applications/$app_name"
if [ -n "$own" ]; then bash "$root/tools/package/signing.sh" check "$tmp/Applications/$app_name"; fi
bash "$root/tools/package/check-launch.sh" "$tmp/Applications/$app_name"
mv "$layout" "$out/DMG layout"
mv "$image" "$out/Viventium AI.dmg"
