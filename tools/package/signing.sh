#!/usr/bin/env bash
# The one certificate every release is signed with, until a Developer ID takes its place.
#
# macOS keeps what a person allowed (folders, microphone, calendar) for the signature it was given to. An ad-hoc
# signature is new in every build, so every update asked again. With one certificate the signature stays the same:
#   identifier "ai.viventium.light" and certificate root = H"THIS CERTIFICATE"
# Never the identifier alone: any program can name itself so, and would be handed the microphone.
#
#   signing.sh make         once, ever: the certificate and its key, in a keychain file of their own, and the certificate's
#                           hashes in release-signing.json here. The keychain stays open until it is locked.
#   signing.sh open         opens that keychain for a release; macOS asks the maintainer first, for its password
#   signing.sh use COMMAND  runs one command that signs. codesign finds the key only while its keychain is on this Mac's search
#                           list, so it is there for that command alone; the list is put back as it was, also after a failure
#   signing.sh lock         locks it again, after every release (it also locks itself when the Mac sleeps)
#   signing.sh id           the certificate's SHA-1, the name codesign knows it by
#   signing.sh check APP    refuses an app that this certificate did not sign, whatever the app says of itself
#
# A lost key costs every person one more round of macOS's questions. A stolen one cannot be taken back: whoever has it can
# sign a program that inherits what they allowed. So the key never enters a repository, a test Mac or a chat.
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
pin="$here/release-signing.json"
keychain=${VX_SIGN_KEYCHAIN:-$HOME/Library/Keychains/viventium-release-signing.keychain-db}
item="Viventium release signing"
account=viventium-ai
stop() { echo "signing.sh: $*" >&2; exit 1; }
hash_of() { sed -n 's/.*"sha1": *"\([0-9a-f]\{40\}\)".*/\1/p' "$pin" 2>/dev/null; }
# (a password goes to Apple's tool through a pipe: never on a command line, that other programs can read, and never to disk)
quietly() { printf '%s\n' "$1" | security -i >/dev/null 2>&1; }

# In a subshell of its own, so its trap ends with it.
use() (
  before=()
  while IFS= read -r one; do before+=("$one"); done < <(security list-keychains -d user | sed -n 's/^ *"\(.*\)" *$/\1/p' | grep -vxF "$keychain")
  [ ${#before[@]} -gt 0 ] || stop "this Mac's list of keychains was not read"
  trap 'security list-keychains -d user -s "${before[@]}"' EXIT
  security list-keychains -d user -s "${before[@]}" "$keychain"
  "$@"
)

make() {
  for there in "$pin" "$keychain"; do [ ! -e "$there" ] || stop "there is one already: $there. A second one would make every Mac ask again."; done
  ! security find-generic-password -a "$account" -s "$item" >/dev/null 2>&1 || stop "its password is already in the login keychain"
  work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
  cat > "$work/certificate.cnf" <<'CNF'
[req]
distinguished_name = name
x509_extensions = use
prompt = no
[name]
CN = Viventium AI release signing
O = xPerfect.ai
[use]
basicConstraints = critical,CA:false
keyUsage = critical,digitalSignature
extendedKeyUsage = critical,codeSigning
subjectKeyIdentifier = hash
CNF
  VX_WORD=$(/usr/bin/openssl rand -hex 32); export VX_WORD
  # (the key is written down only in its password's own encryption, and its folder is gone at the end)
  /usr/bin/openssl req -x509 -sha256 -newkey rsa:3072 -days 7300 -config "$work/certificate.cnf" -passout env:VX_WORD \
    -keyout "$work/key.pem" -out "$work/certificate.pem" 2>/dev/null
  /usr/bin/openssl pkcs12 -export -inkey "$work/key.pem" -passin env:VX_WORD -in "$work/certificate.pem" \
    -out "$work/both.p12" -passout env:VX_WORD -name "$item"
  rm -f "$work/key.pem"
  quietly "create-keychain -p $VX_WORD \"$keychain\"" || stop "the keychain file was not made"
  undo() { security delete-keychain "$keychain" >/dev/null 2>&1 || true; stop "$*; nothing was kept"; }
  security set-keychain-settings -l "$keychain" || undo "its lock was not set"
  quietly "unlock-keychain -p $VX_WORD \"$keychain\"" || undo "it did not open"
  # Only codesign may use the key, and only while the keychain is open.
  quietly "import \"$work/both.p12\" -k \"$keychain\" -P $VX_WORD -T /usr/bin/codesign" || undo "the key was not taken in"
  quietly "set-key-partition-list -S apple-tool:,apple: -s -k $VX_WORD \"$keychain\"" || undo "codesign was not let in"
  sha1=$(/usr/bin/openssl x509 -in "$work/certificate.pem" -noout -fingerprint -sha1 | sed 's/.*=//; s/://g' | tr A-F a-f)
  sha256=$(/usr/bin/openssl x509 -in "$work/certificate.pem" -noout -fingerprint -sha256 | sed 's/.*=//; s/://g' | tr A-F a-f)
  cp /usr/bin/true "$work/try"
  use /usr/bin/codesign --force --timestamp=none --keychain "$keychain" --sign "$sha1" "$work/try" 2>/dev/null || undo "it could not sign"
  # (-T "": no program reads the password without the maintainer's Allow)
  quietly "add-generic-password -a $account -s \"$item\" -T \"\" -w $VX_WORD" || undo "its password was not kept"
  unset VX_WORD
  printf '{\n "sha1": "%s",\n "sha256": "%s"\n}\n' "$sha1" "$sha256" > "$pin"; chmod 644 "$pin"
  echo "Made. The key: $keychain (open until signing.sh lock)"
  echo "Its password: the login keychain, \"$item\". Keep a copy of both offline."
  echo "SHA-1   $sha1"; echo "SHA-256 $sha256"
  echo "Commit tools/package/release-signing.json: a release is built only for the certificate it names."
}

open_() {
  [ -f "$keychain" ] || stop "no key on this Mac: $keychain"
  word=$(security find-generic-password -a "$account" -s "$item" -w) || stop "its password was not given"
  quietly "unlock-keychain -p $word \"$keychain\"" || stop "the keychain did not open"
}

case "${1:-}" in
  make) make ;;
  open) open_ ;;
  use) shift; [ $# -gt 0 ] && [ -f "$keychain" ] || stop "use COMMAND..., with the key on this Mac"; use "$@" ;;
  lock) if [ -f "$keychain" ]; then security lock-keychain "$keychain"; fi ;;
  id) name=$(hash_of); [ -n "$name" ] || stop "there is no release certificate yet (signing.sh make)"; echo "$name" ;;
  check) exec python3 -B "$here/signcheck.py" "${2:?Usage: signing.sh check APP}" --certificate ;;
  *) stop "make, open, use COMMAND, lock, id or check APP" ;;
esac
