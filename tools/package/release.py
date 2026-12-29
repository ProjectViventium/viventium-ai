#!/usr/bin/env python3
"""Release plan and gates. Dry run does not build, sign, use a key or write to GitHub.

Three ways to run it:
  (default)    a Developer ID release: notarized and stapled, the app before its disk image, Gatekeeper asked of both
  --own-certificate   a release with no Developer ID, signed with the one certificate of signing.sh (Apple's steps are
               left out; macOS asks for Open Anyway at the first open, and keeps what a person allowed over updates)
  --stand-in   every local step for real, signed ad-hoc with hardened runtime, with no account, key or release
A release is never signed ad-hoc: macOS would take every update for a new app and ask all its questions again.

Tags: vX.Y.Z-BUILD, the app version and the build number, so a second build of a version has a tag and a page of its own
and the first one's stay as they are. The disk image is Viventium-AI-VERSION-BUILD.dmg (the feed's file), and
Viventium-AI.dmg beside it is the same bytes under the fixed name the front page's "latest" link asks for. The update key
is read from the maintainer's Keychain (UPDATE_KEY_ACCOUNT), never a file, and must be the key the built app carries.
"""
import argparse
import base64
import json
import os
from pathlib import Path
import plistlib
import re
import shlex
import subprocess
import sys
from urllib.parse import urlparse
import xml.etree.ElementTree as ET

NS = 'http://www.andymatuschak.org/xml-namespaces/sparkle'
FIXED_NAME = 'Viventium-AI.dmg'  # releases/latest/download/Viventium-AI.dmg


def gate_feed(file, tag, prefix, *, prune=False):
    tree = ET.parse(file)
    channel = tree.getroot().find('channel')
    if channel is None:
        raise ValueError('Appcast has no channel')
    excluded = 0
    for item in list(channel.findall('item')):
        enclosures = item.findall('.//enclosure')
        signed = bool(enclosures) and all(e.get('{' + NS + '}edSignature') for e in enclosures)
        if not signed:
            if not prune:
                raise ValueError('Appcast contains an unsigned item')
            channel.remove(item); excluded += 1; continue
        for e in enclosures:
            signature = base64.b64decode(e.get('{' + NS + '}edSignature'), validate=True)
            if len(signature) != 64:
                raise ValueError('Invalid update signature')
            if not e.get('url', '').startswith(prefix.rstrip('/') + '/' + tag + '/'):
                raise ValueError('Every item URL must be pinned to the release tag')
    said = [(item.findtext('{' + NS + '}version'), *(e.get('url') for e in item.iter('enclosure'))) for item in channel.iter('item')]
    if not prune and said != [(tag.rsplit('-')[-1], f'{prefix.rstrip("/")}/{tag}/Viventium-AI-{tag[1:]}.dmg')]:
        raise ValueError('The feed must hold one item: this build and its disk image')
    if prune:
        tree.write(file, encoding='utf-8', xml_declaration=True)
    return excluded


def plan(args):
    if not re.fullmatch(r'v\d+\.\d+\.\d+-\d+', args.tag):
        raise ValueError('The release tag must be vX.Y.Z-BUILD')
    if args.tag[1:] != f'{args.version}-{args.build}':
        raise ValueError('The release tag must equal the app version and the build number')
    if urlparse(args.url_prefix).scheme != 'https':
        raise ValueError('Release downloads need a public HTTPS URL')
    if args.app:
        with (args.app / 'Contents/Info.plist').open('rb') as f:
            info = plistlib.load(f)
        if info['CFBundleShortVersionString'] != args.version:
            raise ValueError('The built app version does not match the release tag')
    if args.appcast:
        # Dry run copies and filters in memory only. Never modifies the input feed.
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / 'appcast.xml'; copy.write_bytes(args.appcast.read_bytes())
            excluded = gate_feed(copy, args.tag, args.url_prefix, prune=True)
            print(f'Excluded {excluded} unsigned item(s). Signed feed must be regenerated after filtering.')
    out = args.output.absolute()
    build = out / 'build'
    layout = build / 'DMG layout'
    app = layout / 'Viventium AI.app'
    app_zip = out / 'Viventium-AI-app.zip'
    archives = out / 'updates'  # (the feed is made from this folder: the disk image alone)
    dmg = archives / f'Viventium-AI-{args.version}-{args.build}.dmg'
    fixed = out / FIXED_NAME  # (beside the updates folder, never in it: the feed is made from that whole folder)
    feed = out / 'appcast.xml'
    sparkle = Path(args.sparkle).absolute() / 'bin'
    profile = ['--keychain-profile', '${NOTARY_PROFILE}', '--wait']
    account = ['--account', '${UPDATE_KEY_ACCOUNT}']
    # The app is notarized and stapled before its disk image is made, so a first open finds its ticket offline; then
    # the disk image itself. Each step's kind: 'local' runs everywhere; 'apple' needs the Developer ID account and
    # Apple's service ('notary': its local preparation); 'key' reads the update key from the Keychain; 'publish'
    # writes the draft release.
    # What is new is checked first, before anything is built: the app's text after an update must be the text the
    # changelog's top entry makes, and that entry this version's (tools/package/whats_new.py). Then the build number:
    # the feed orders releases by it, so it must be above every release the changelog's earlier entries name
    # (tools/package/build_number.py).
    return [
        ('check what is new', 'local', ['python3', 'tools/package/whats_new.py', '--check', '--version', args.version]),
        ('check build number', 'local', ['python3', 'tools/package/build_number.py', args.build]),
        ('build', 'local', ['tools/package/build.sh', str(build), args.version, args.build]),
        ('verify app', 'local', ['codesign', '--verify', '--deep', '--strict', str(app)]),
        ('check app', 'local', ['python3', 'tools/package/signcheck.py', str(app), '--release',
                                '--feed', '${VX_UPDATE_FEED}', '--update-key', '${VX_UPDATE_PUBLIC_KEY}']),
        ('zip app', 'notary', ['ditto', '-c', '-k', '--keepParent', str(app), str(app_zip)]),
        ('notarize app', 'apple', ['xcrun', 'notarytool', 'submit', str(app_zip), *profile]),
        ('staple app', 'apple', ['xcrun', 'stapler', 'staple', str(app)]),
        ('validate app', 'apple', ['xcrun', 'stapler', 'validate', str(app)]),
        ('make disk image', 'local', ['bash', 'tools/package/dmg.sh', str(layout), str(dmg)]),
        ('sign disk image', 'local', ['codesign', '--timestamp', '--sign', '${DEVELOPER_ID_APPLICATION}', str(dmg)]),
        ('notarize disk image', 'apple', ['xcrun', 'notarytool', 'submit', str(dmg), *profile]),
        ('staple disk image', 'apple', ['xcrun', 'stapler', 'staple', str(dmg)]),
        ('validate disk image', 'apple', ['xcrun', 'stapler', 'validate', str(dmg)]),
        ('Gatekeeper: disk image', 'apple', ['spctl', '--assess', '--type', 'open', '--context',
                                             'context:primary-signature', '--verbose=2', str(dmg)]),
        ('Gatekeeper: app', 'apple', ['spctl', '--assess', '--type', 'execute', '--verbose=2', str(app)]),
        # The fixed name is copied once the disk image's bytes are final (signed, and in a Developer ID release
        # stapled), then compared byte for byte.
        ('copy fixed name', 'local', ['cp', str(dmg), str(fixed)]),
        ('compare fixed name', 'local', ['cmp', str(dmg), str(fixed)]),
        ('check update key', 'key', [str(sparkle / 'generate_keys'), *account, '-p']),
        ('sign update', 'key', [str(sparkle / 'sign_update'), *account, str(dmg)]),
        ('make feed', 'key', [str(sparkle / 'generate_appcast'), *account, '--maximum-deltas', '0',
                              '--download-url-prefix', args.url_prefix.rstrip('/') + '/' + args.tag + '/',
                              '-o', str(feed), str(archives)]),
        ('verify feed', 'key', [str(sparkle / 'sign_update'), *account, '--verify', str(feed)]),
        ('draft release', 'publish', ['gh', 'release', 'create', args.tag, str(dmg), str(fixed), str(feed), '--draft',
                                      '--verify-tag', '--latest',
                                      '--repo', '${PUBLIC_RELEASE_REPOSITORY}',
                                      '--title', f'Viventium AI {args.version} (build {args.build})',
                                      '--notes-file', 'brain/whats-new.md']),
    ]


def assets(steps):
    """The files the draft release uploads: the versioned disk image, the same bytes under the fixed name, the feed."""
    draft = next(cmd for name, _, cmd in steps if name == 'draft release')
    return draft[4:draft.index('--draft')]


def left_out(name, kind, way):
    """A release with our own certificate leaves out Apple's steps, and signs no disk image: macOS judges an image that
    carries a signature, and stops one Apple does not know before the installer's window is seen. Without one the window
    opens, and the one stop comes at the app, where that window says how to go on. The app is signed all the same, and
    the feed's signature covers the image's bytes."""
    return way == 'certificate' and (kind in ('apple', 'notary') or name == 'sign disk image')


def shaped(name, cmd, way, env):
    """One step's command for this way of running: values from the environment; ad-hoc signing in place of the
    Developer ID; the check's own rules; and, in a stand-in built with no updater, no feed or key to compare."""
    rules = {'release': '--release', 'certificate': '--certificate', 'stand-in': '--stand-in'}[way]
    if way == 'stand-in':
        cmd = ['-' if s == '${DEVELOPER_ID_APPLICATION}' else s for s in cmd]
        if name == 'sign disk image':
            cmd = [s for s in cmd if s != '--timestamp']
    if way == 'certificate' and name == 'build':
        cmd = ['bash', 'tools/package/signing.sh', 'use', *cmd]
    if name == 'check app':
        cmd = [rules if s == '--release' else s for s in cmd]
        if way == 'stand-in' and not env.get('VX_UPDATE_FEED'):
            cmd = cmd[:cmd.index('--feed')]
    return [env.get(s[2:-1], s) if s.startswith('${') and s.endswith('}') else s for s in cmd]


def stand_in(args, steps):
    """Every local step for real, with an ad-hoc signature and hardened runtime and no Apple account (build.sh
    VX_SIGN_STANDIN=1). Apple's steps, the update key's and the draft are printed, never run, and counted NOT RUN."""
    if os.environ.get('VX_SIGN_IDENTITY') or os.environ.get('DEVELOPER_ID_APPLICATION'):
        raise ValueError('A stand-in signs ad-hoc only: unset VX_SIGN_IDENTITY and DEVELOPER_ID_APPLICATION')
    args.output.mkdir()
    (args.output / 'updates').mkdir()
    env = {**os.environ, 'VX_SIGN_STANDIN': '1'}
    results = []
    for name, kind, cmd in steps:
        cmd = shaped(name, cmd, 'stand-in', env)
        if kind not in ('local', 'notary'):
            results.append((name, 'NOT RUN', 'needs ' + {'apple': "the Developer ID account and Apple's service",
                                                       'key': 'the update key in his Keychain',
                                                       'publish': 'a real release'}[kind]))
            print(f'NOT RUN  {name}: {shlex.join(cmd)}')
            continue
        run = subprocess.run(cmd, env=env, text=True, capture_output=True)
        said = (run.stdout + run.stderr).strip().splitlines()
        results.append((name, 'PASS' if run.returncode == 0 else 'FAIL', said[-1] if said else ''))
        print(f'{results[-1][1]:<8} {name}: {results[-1][2]}')
        if run.returncode:
            print(run.stdout + run.stderr, file=sys.stderr)
            break
    ran = [r for r in results if r[1] != 'NOT RUN']
    print(f'Stand-in: {sum(r[1] == "PASS" for r in ran)}/{len(ran)} local steps passed; '
          f'{len(results) - len(ran)} NOT RUN without the account, the key or a release.')
    return 0 if all(r[1] == 'PASS' for r in ran) and len(results) == len(steps) else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--dry-run', action='store_true')
    way = parser.add_mutually_exclusive_group()
    way.add_argument('--own-certificate', action='store_true', help='a release signed with our one certificate, with no Developer ID')
    way.add_argument('--stand-in', action='store_true', help='run the local steps for real, signed ad-hoc')
    parser.add_argument('tag'); parser.add_argument('version'); parser.add_argument('build')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--url-prefix', required=True)
    parser.add_argument('--sparkle', default='sparkle')
    parser.add_argument('--app', type=Path)
    parser.add_argument('--appcast', type=Path)
    args = parser.parse_args()
    steps = plan(args)
    if args.stand_in:
        if args.dry_run:
            raise ValueError('A stand-in builds for real: leave out --stand-in for a dry run')
        return stand_in(args, steps)
    way = 'certificate' if args.own_certificate else 'release'
    if args.dry_run:
        print('Environment: VX_UPDATE_FEED, VX_UPDATE_PUBLIC_KEY, UPDATE_KEY_ACCOUNT, PUBLIC_RELEASE_REPOSITORY'
              + (', VX_SIGN_KEYCHAIN, VX_SIGN_TIMESTAMP, VX_SIGN_LIBRARY; VX_SIGN_IDENTITY=$(tools/package/signing.sh id)'
                 if args.own_certificate else ', NOTARY_PROFILE, VX_SIGN_IDENTITY=$DEVELOPER_ID_APPLICATION'))
        for name, kind, cmd in steps:
            skipped = left_out(name, kind, way)
            print(f'# {name}' + (' (left out: no Developer ID)' if skipped else ''))
            if not skipped:
                print(shlex.join(shaped(name, cmd, way, {})))
        print(('After each notarization: require Accepted. Gatekeeper must accept both. ' if not args.own_certificate else
               'Before the build: tools/package/signing.sh open. After it: tools/package/signing.sh lock. ')
              + "Before the draft: the Keychain's key equals the app's, feed signatures and tag-pinned URLs.")
        print('Draft assets: ' + ', '.join(assets(steps)))
        print('Publishing the draft is the rollout. No publication is done by this tool.')
        print("The feed is the site's: copy appcast.xml into the site's updates folder, commit, and after the deploy "
              'GET VX_UPDATE_FEED and compare it byte for byte with this appcast.xml.')
        return 0
    # This private development checkout is never a release source. A reviewed clean export is required.
    if not Path('.vx-export-files').is_file():
        raise ValueError('Release only from a separately reviewed sanitized source export')
    top = subprocess.check_output(['git', 'rev-parse', '--show-toplevel'], text=True).strip()
    if Path(top).resolve() != Path.cwd().resolve():
        raise ValueError('The sanitized source needs its own clean Git history')
    tag = subprocess.check_output(['git', 'describe', '--tags', '--exact-match', 'HEAD'], text=True).strip()
    if tag != args.tag or subprocess.check_output(['git', 'status', '--porcelain'], text=True).strip():
        raise ValueError('Build only the clean source commit named by the release tag')
    required = ['UPDATE_KEY_ACCOUNT', 'PUBLIC_RELEASE_REPOSITORY', 'VX_UPDATE_FEED', 'VX_UPDATE_PUBLIC_KEY']
    required += (['VX_SIGN_KEYCHAIN', 'VX_SIGN_TIMESTAMP', 'VX_SIGN_LIBRARY'] if args.own_certificate else
                 ['DEVELOPER_ID_APPLICATION', 'NOTARY_PROFILE'])
    for key in required:
        if not os.environ.get(key):
            raise ValueError('Missing release input: ' + key)
    if args.own_certificate:
        if os.environ.get('DEVELOPER_ID_APPLICATION'):
            raise ValueError('A Developer ID replaces our own certificate: leave out --own-certificate')
        pin = Path('tools/package/release-signing.json')
        if not pin.is_file():
            raise ValueError('There is no release certificate yet: the maintainer makes it once (tools/package/signing.sh make)')
        os.environ['VX_SIGN_IDENTITY'] = json.loads(pin.read_text())['sha1']
    elif not os.environ['DEVELOPER_ID_APPLICATION'].startswith('Developer ID Application:'):
        raise ValueError('Developer ID is required')
    else:
        os.environ['VX_SIGN_IDENTITY'] = os.environ['DEVELOPER_ID_APPLICATION']
    args.output.mkdir()
    (args.output / 'updates').mkdir()
    for name, kind, cmd in steps:
        if left_out(name, kind, way):
            continue
        cmd = shaped(name, cmd, way, os.environ)
        result = subprocess.run(cmd, check=True, text=True,
                                capture_output=name.startswith(('notarize', 'Gatekeeper', 'check update key')))
        if name == 'build':
            with (args.output / 'build/DMG layout/Viventium AI.app/Contents/Info.plist').open('rb') as f:
                if plistlib.load(f)['CFBundleShortVersionString'] != args.version:
                    raise ValueError('Built app version differs from tag')
        if name.startswith('notarize') and not re.search(r'status:\s*Accepted\b', result.stdout):
            raise ValueError(f'Notarization was not Accepted ({name}); read its log with xcrun notarytool log')
        if name.startswith('Gatekeeper') and 'source=Notarized Developer ID' not in result.stdout + result.stderr:
            raise ValueError(f'{name} did not accept it as notarized Developer ID')
        if name == 'check update key' and result.stdout.strip() != os.environ['VX_UPDATE_PUBLIC_KEY']:
            raise ValueError("The Keychain's update key is not the key this app carries: every install would be stranded")
        if name == 'make feed':
            gate_feed(args.output / 'appcast.xml', args.tag, args.url_prefix)
    print('Draft assets: ' + ', '.join(assets(steps)))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (ValueError, OSError, KeyError, subprocess.SubprocessError) as error:
        print(f'Release stopped: {error}', file=sys.stderr)
        sys.exit(1)
