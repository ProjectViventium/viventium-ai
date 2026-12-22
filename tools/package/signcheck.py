#!/usr/bin/env python3
"""What Apple's notary service and Sparkle will check, checked first on this Mac, with no Apple account or network.

  signcheck.py APP --release      Developer ID rules: every Mach-O is signed by one "Developer ID Application" identity,
                                  with hardened runtime and a secure timestamp, and none may be debugged.
  signcheck.py APP --stand-in     The same signing with an ad-hoc signature (a dry run of the signed build): hardened
                                  runtime everywhere; the test-only library exception only where Sparkle is in the app.
  signcheck.py APP --certificate  A release with no Developer ID: every Mach-O signed by the one certificate that
                                  release-signing.json names, with hardened runtime, and none may be debugged. Asked of
                                  codesign, not read: an app can claim any requirement it likes, or our identifier.
                                  With Sparkle in the app, its launcher must have leave to load it.
  ... --feed URL --update-key KEY The app carries exactly this update feed and EdDSA public key (a wrong key strands
                                  every install: no later update could be accepted).
  ... --previous OLD_APP          Sparkle's own update policy (Sparkle 2.10.1, SUUpdateValidator.m) from the installed
                                  app OLD_APP to APP, for an archive whose EdDSA signature matched the installed key.

Every Mach-O in the app must be one the build makes (a stray binary, or one inside an archive, is refused by the
notary service). Each failure is one line; the exit status is 0 only when every check passes.
"""
import argparse
import hashlib
import json
import plistlib
import re
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

PIN = Path(__file__).resolve().parent / 'release-signing.json'  # the one certificate (signing.sh make)
IDENTIFIER = 'ai.viventium.light'
LAUNCHER = 'Contents/MacOS/Viventium'
NEARBY = 'Contents/Helpers/ViventiumNearby'
SPARKLE = 'Contents/Frameworks/Sparkle.framework'
SPARKLE_CODE = [f'{SPARKLE}/Versions/B/{part}' for part in (
    'Sparkle', 'Autoupdate', 'Updater.app/Contents/MacOS/Updater',
    'XPCServices/Installer.xpc/Contents/MacOS/Installer', 'XPCServices/Downloader.xpc/Contents/MacOS/Downloader')]
MAGIC = {b'\xfe\xed\xfa\xce', b'\xfe\xed\xfa\xcf', b'\xce\xfa\xed\xfe', b'\xcf\xfa\xed\xfe', b'\xca\xfe\xba\xbe',
         b'\xbe\xba\xfe\xca'}
ARCHIVES = ('.zip', '.whl', '.jar', '.tar', '.tgz', '.tar.gz', '.tar.xz', '.tar.bz2')
DEBUGGABLE = 'com.apple.security.get-task-allow'
NO_LIBRARY_CHECK = 'com.apple.security.cs.disable-library-validation'


def is_macho(head: bytes) -> bool:
    if head[:4] not in MAGIC:
        return False
    # (a Java class file starts with the same bytes as a universal binary; a universal binary has a few slices)
    return head[:4] not in (b'\xca\xfe\xba\xbe',) or 0 < int.from_bytes(head[4:8], 'big') < 20


def machos(app: Path) -> tuple[list[str], list[str]]:
    """Every Mach-O file in the app (by its first bytes, never by name), and every one inside an archive."""
    found, packed = [], []
    for path in sorted(app.rglob('*')):
        if path.is_symlink() or not path.is_file():
            continue
        with path.open('rb') as f:
            head = f.read(8)
        if is_macho(head):
            found.append(path.relative_to(app).as_posix())
        elif path.name.endswith(ARCHIVES):
            packed += [f'{path.relative_to(app).as_posix()}!{name}' for name in archived_machos(path)]
    return found, packed


def archived_machos(path: Path) -> list[str]:
    try:
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as z:
                return [i.filename for i in z.infolist() if not i.is_dir() and is_macho(z.open(i).read(8))]
        with tarfile.open(path) as t:
            return [m.name for m in t.getmembers() if m.isfile() and is_macho(t.extractfile(m).read(8))]
    except (OSError, tarfile.TarError, zipfile.BadZipFile):
        return []


def signature(code: Path) -> dict:
    """codesign's own account of one code object: its flags, authorities, timestamp, team and entitlements."""
    shown = subprocess.run(['codesign', '-d', '--verbose=4', str(code)], capture_output=True, text=True)
    info = {'signed': shown.returncode == 0, 'flags': '', 'authority': [], 'timestamp': False, 'team': None,
            'entitlements': {}}
    for line in shown.stderr.splitlines():
        key, _, value = line.partition('=')
        if key == 'CodeDirectory v' and 'flags=' in line:
            info['flags'] = line.split('flags=', 1)[1].split()[0]
        elif key == 'Authority':
            info['authority'].append(value)
        elif key == 'Timestamp':
            info['timestamp'] = True
        elif key == 'TeamIdentifier':
            info['team'] = None if value == 'not set' else value
    listed = subprocess.run(['codesign', '-d', '--entitlements', '-', '--xml', str(code)], capture_output=True)
    if listed.returncode == 0 and listed.stdout.strip():
        try:
            info['entitlements'] = plistlib.loads(listed.stdout)
        except Exception:
            info['entitlements'] = {'(unreadable)': True}
    info['valid'] = subprocess.run(['codesign', '--verify', '--strict', str(code)], capture_output=True).returncode == 0
    return info


def meets(code: Path, requirement: str) -> bool:
    """Whether the signature itself meets a requirement: codesign's answer, whatever the code says of itself."""
    return subprocess.run(['codesign', '--verify', '--strict', f'-R={requirement}', str(code)], capture_output=True).returncode == 0


def certificate(code: Path) -> str:
    """The SHA-256 of the certificate that signed it, or an empty value."""
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run(['codesign', '-d', f'--extract-certificates={folder}/c', str(code)], capture_output=True)
        leaf = Path(folder) / 'c0'
        return hashlib.sha256(leaf.read_bytes()).hexdigest() if leaf.is_file() else ''


def asked_for(app: Path) -> str:
    """The app's designated requirement: what macOS keeps beside everything a person allows this app."""
    shown = subprocess.run(['codesign', '-d', '-r-', str(app)], capture_output=True, text=True).stdout
    return next((line.split('=> ', 1)[1].strip() for line in shown.splitlines() if line.startswith('designated => ')), '')


def check(app: Path, mode: str, pin: dict | None = None) -> list[str]:
    fails = []
    if mode == 'certificate' and not (pin and re.fullmatch('[0-9a-f]{40}', pin.get('sha1', '')) and re.fullmatch('[0-9a-f]{64}', pin.get('sha256', ''))):
        return [f'there is no release certificate yet ({PIN.name}, made once by signing.sh make)']
    found, packed = machos(app)
    sparkle = (app / SPARKLE).is_dir()
    expected = [LAUNCHER, NEARBY] + (SPARKLE_CODE if sparkle else [])
    for stray in sorted(set(found) - set(expected)):
        fails.append(f'{stray}: a Mach-O the build does not make (the notary service checks every one)')
    for missing in sorted(set(expected) - set(found)):
        fails.append(f'{missing}: missing')
    for inside in packed:
        fails.append(f'{inside}: a Mach-O inside an archive (the notary service refuses unsigned code in archives)')
    teams = set()
    for rel in [r for r in expected if r in found]:
        info = signature(app / rel)
        if not info['signed']:
            fails.append(f'{rel}: not signed'); continue
        if not info['valid']:
            fails.append(f'{rel}: its signature does not verify (codesign --verify --strict)')
        flags = info['flags']
        if 'runtime' not in flags:
            fails.append(f'{rel}: no hardened runtime (flags {flags or "none"})')
        if info['entitlements'].get(DEBUGGABLE):
            fails.append(f'{rel}: {DEBUGGABLE} (a debuggable build is refused by the notary service)')
        library = info['entitlements'].get(NO_LIBRARY_CHECK)
        if mode == 'release':
            if not info['authority'] or not info['authority'][0].startswith('Developer ID Application:'):
                fails.append(f'{rel}: not signed by a Developer ID Application identity')
            if not info['timestamp']:
                fails.append(f'{rel}: no secure timestamp (sign with --timestamp)')
            if library:
                fails.append(f'{rel}: {NO_LIBRARY_CHECK} (the stand-in exception must never ship)')
            teams.add(info['team'])
        else:
            if mode == 'certificate':
                if not meets(app / rel, f'certificate leaf = H"{pin["sha1"]}"') or certificate(app / rel) != pin['sha256']:
                    fails.append(f'{rel}: not signed by the release certificate')
            elif 'adhoc' not in flags:
                fails.append(f'{rel}: a {mode} build is signed ad-hoc only (flags {flags})')
            if mode == 'certificate' and rel == LAUNCHER and sparkle and library is not True:
                fails.append(f'{rel}: no {NO_LIBRARY_CHECK}: macOS would not load Sparkle, and the app stops at launch')
            if library and not (rel == LAUNCHER and sparkle):
                fails.append(f'{rel}: {NO_LIBRARY_CHECK} only on the launcher, and only with Sparkle in the app')
    if mode == 'certificate':
        # (for a certificate that signed itself, leaf and root are the same one; codesign writes either word)
        wanted = [f'identifier "{IDENTIFIER}" and certificate {place} = H"{pin["sha1"]}"' for place in ('root', 'leaf')]
        asked = asked_for(app)
        if asked not in wanted or not meets(app, asked):
            fails.append(f'macOS would not keep what a person allowed over an update: the app is known by {asked or "its build alone"}')
    if mode == 'release' and len(teams) > 1:
        fails.append(f'more than one team signs this app: {sorted(map(str, teams))}')
    whole = subprocess.run(['codesign', '--verify', '--deep', '--strict', str(app)], capture_output=True, text=True)
    if whole.returncode != 0:
        fails.append(f'the app does not verify as a whole: {whole.stderr.strip().splitlines()[-1:]}')
    return fails


def update_settings(app: Path, feed: str, key: str) -> list[str]:
    """The update feed and EdDSA public key the app carries, against the release's own."""
    with (app / 'Contents/Info.plist').open('rb') as f:
        info = plistlib.load(f)
    fails = []
    if info.get('SUFeedURL') != feed:
        fails.append(f'the app\'s update feed is {info.get("SUFeedURL")!r}, not {feed!r}')
    if info.get('SUPublicEDKey') != key:
        fails.append("the app's update key is not the release's key (every install would be stranded)")
    return fails


def public_key(app: Path):
    with (app / 'Contents/Info.plist').open('rb') as f:
        return plistlib.load(f).get('SUPublicEDKey')


def update_policy(old: Path, new: Path, mode: str) -> list[str]:
    """Sparkle 2.10.1's decision for an app update whose archive passed its EdDSA check with the installed key
    (SUVerifyUpdateBeforeExtraction): SUUpdateValidator's basic policy, then the update's own code signature."""
    fails = []
    old_key, new_key = public_key(old), public_key(new)
    old_signed = subprocess.run(['codesign', '-d', str(old)], capture_output=True).returncode == 0
    new_signed = subprocess.run(['codesign', '-d', str(new)], capture_output=True).returncode == 0
    if old_key and not new_key:
        fails.append('the update has no EdDSA key where the installed app has one (Sparkle refuses a removed key)')
    if old_signed and not new_signed:
        fails.append('the installed app is signed and the update is not (Sparkle refuses it)')
    if new_signed and subprocess.run(['codesign', '--verify', '--strict', str(new)], capture_output=True).returncode:
        fails.append("the update's code signature is broken (Sparkle refuses it)")
    if old_key and new_key and old_key != new_key:
        if mode != 'release':
            fails.append('the EdDSA key changed: only a Developer ID disk image from the same team may change it')
        else:
            old_team, new_team = signature(old)['team'], signature(new)['team']
            if not old_team or old_team != new_team:
                fails.append('the EdDSA key changed without the same Developer ID team on both (Sparkle refuses it)')
    return fails


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('app', type=Path)
    kind = parser.add_mutually_exclusive_group(required=True)
    kind.add_argument('--release', action='store_const', dest='mode', const='release')
    kind.add_argument('--stand-in', action='store_const', dest='mode', const='stand-in')
    kind.add_argument('--certificate', action='store_const', dest='mode', const='certificate')
    parser.add_argument('--previous', type=Path)
    parser.add_argument('--feed')
    parser.add_argument('--update-key')
    args = parser.parse_args()
    pin = json.loads(PIN.read_text()) if PIN.is_file() else None
    fails = check(args.app, args.mode, pin)
    if args.previous:
        fails += update_policy(args.previous, args.app, args.mode)
    if args.feed is not None or args.update_key is not None:
        fails += update_settings(args.app, args.feed, args.update_key)
    for fail in fails:
        print('FAIL', fail)
    found, _ = machos(args.app)
    print(f'{"PASS" if not fails else "FAIL"}: {len(found)} Mach-O file(s), {args.mode} rules'
          + (', with the update policy from the installed app' if args.previous else ''))
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
