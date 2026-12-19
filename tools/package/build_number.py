#!/usr/bin/env python3
"""A release's build number against what already shipped: it must be above every earlier release's.

The update feed orders releases by build number, not by tag or version. An installed app is offered a release only
when that release's build number is higher than its own, so a release built with a number at or below one already
shipped would never reach the people who have that one. (The comparing is Sparkle's, which the app links: the feed
tool writes each release's CFBundleVersion into the feed, and tools/package/build.sh writes the build number there.)

What shipped is read from CHANGELOG.md: every entry's heading names its release number in the part that starts with
"release" ("## VERSION · release 10 · DATE"); every number in that part counts. The top entry is the release being
made and is left out (tools/package/whats_new.py checks first that it is this version's).

    python3 tools/package/build_number.py BUILD
        exit 1, with one line, when BUILD is not above every earlier entry's release number, or an earlier entry
        names none; the release runs this before it builds anything
"""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
CHANGELOG = 'CHANGELOG.md'


def shipped(changelog: str) -> int:
    """The highest release number an entry below the top one names; 0 when there is no earlier entry."""
    highest = 0
    for heading in [line for line in changelog.splitlines() if line.startswith('## ')][1:]:
        parts = [part.strip() for part in heading[3:].split('·')]
        numbers = [int(n) for part in parts if part.lower().startswith('release') for n in re.findall(r'\d+', part)]
        if not numbers:
            raise ValueError(f'The changelog entry "{heading[3:].strip()}" names no release number')
        highest = max(highest, *numbers)
    return highest


def check(root: Path = ROOT, build: str = '') -> str:
    """'' when the build number is above every release an earlier entry names, else why not."""
    if not re.fullmatch(r'\d+', build):
        return f'The build number must be a whole number, not "{build}"'
    highest = shipped((root / CHANGELOG).read_text())
    if int(build) <= highest:
        return (f'The build number {build} is not above {highest}, the highest release the changelog lists: the update '
                'feed orders releases by build number, so an installed app would never be offered this one')
    return ''


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('build', help='the build number this release will carry')
    parser.add_argument('--root', type=Path, default=ROOT, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        why = check(args.root, args.build)
    except (ValueError, OSError) as error:
        why = str(error)
    print(why or f'build number {args.build} is above every earlier release in the changelog',
          file=sys.stderr if why else sys.stdout)
    return 1 if why else 0


if __name__ == '__main__':
    sys.exit(main())
