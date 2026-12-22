#!/bin/bash
# Build from the lockfile without changing shared checkouts. Pass signing options
# as xcodebuild arguments, e.g. DEVELOPMENT_TEAM="$TEAM". Requires macOS and APFS.
set -euo pipefail
cd "$(dirname "$0")/.."
output="${BUILD_ROOT:-$HOME/Library/Developer/Xcode/DerivedData/Light-Receiver}"
mkdir -p "$output"
common=(-project Light.xcodeproj -scheme Light -destination 'generic/platform=iOS' -derivedDataPath "$output/Build")
source_packages="${RESOLVED_PACKAGES:-$output/Resolved}"
if [[ -z "${RESOLVED_PACKAGES:-}" ]]; then
    xcodebuild "${common[@]}" -resolvePackageDependencies -onlyUsePackageVersionsFromResolvedFile \
        -clonedSourcePackagesDirPath "$source_packages"
fi
packages=$(mktemp -d "$output/Receiver.XXXXXXXX")
trap 'rm -rf "$packages"' EXIT  # (this build's own copy of the packages: a new one each time)
python3 tools/recovery_stats.py "$source_packages" "$packages/Packages"
config="${CONFIGURATION:-Debug}"
flags='$(inherited) VIV_FRESH_RTP'
if [[ "$config" = Debug ]]; then flags='$(inherited) DEBUG VIV_FRESH_RTP'; fi
xcodebuild "${common[@]}" -configuration "$config" -disableAutomaticPackageResolution \
    -clonedSourcePackagesDirPath "$packages/Packages" \
    "SWIFT_ACTIVE_COMPILATION_CONDITIONS=$flags" "$@" build
