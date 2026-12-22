#!/usr/bin/env python3
"""A release's build number against what already shipped: it must be above every earlier release's.

The update feed orders releases by build number, not by tag or version. An installed app is offered a release only
when that release's build number is higher than its own, so a release built with a number at or below one already
shipped would never reach the people who have that one. (The comparing is Sparkle's, which the app links: the feed
tool writes each release's CFBundleVersion into the feed, and tools/package/build.sh writes the build number there.)

What shipped is read from CHANGELOG.md: every entry's heading names its release number in the part that starts with
"release" ("## VERSION · release 10 · DATE"); every number in that part counts. The top entry is the release being
made (tools/package/whats_new.py checks first that it is this version's): it must name this very build, because the
next release is compared with it.

The same earlier releases must be named in the app, each with its stamp (tools/menubar/main.swift, the trusted list of
replaceUnfinishedSetup): a first setup that stopped before Python was there is taken over only from a release on that
list, and someone who then opens a later release would otherwise read "Setup could not resume safely" every time.

    python3 tools/package/build_number.py BUILD
        exit 1, with one line, when BUILD is not above every earlier entry's release number, is not the top entry's,
        an entry names none, or the app's list lacks the stamp of an earlier release; the release runs this before it builds anything
"""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
CHANGELOG = 'CHANGELOG.md'
APP = 'tools/menubar/main.swift'
RESUMABLE = 63  # (the first release whose unfinished setup a later app looks at: it holds core/update_gate.py)


def named(changelog: str) -> list[list[int]]:
    """The release numbers each entry's heading names, newest entry first."""
    entries = []
    for heading in [line for line in changelog.splitlines() if line.startswith('## ')]:
        parts = [part.strip() for part in heading[3:].split('·')]
        numbers = [int(n) for part in parts if part.lower().startswith('release') for n in re.findall(r'\d+', part)]
        if not numbers:
            raise ValueError(f'The changelog entry "{heading[3:].strip()}" names no release number')
        entries.append(numbers)
    return entries


def shipped(changelog: str) -> int:
    """The highest release number an entry below the top one names; 0 when there is no earlier entry."""
    return max((n for numbers in named(changelog)[1:] for n in numbers), default=0)


def unlisted(root: Path, changelog: str) -> list[int]:
    """Earlier releases the app's trusted list does not name with a stamp of their own ("STAMP packaged"  // release N)."""
    earlier = sorted({n for numbers in named(changelog)[1:] for n in numbers if n >= RESUMABLE})
    if not earlier:
        return []
    listed = (root / APP).read_text().partition('trusted: Set<String> = [')[2].partition(']')[0]
    rows = re.findall(r'"([0-9a-f]{64} packaged)",?[ ]*// release (\d+)$', listed, re.M)
    stamps = [stamp for stamp, _ in rows]
    own = {int(n) for stamp, n in rows if stamps.count(stamp) == 1}
    return [n for n in earlier if n not in own]


def check(root: Path = ROOT, build: str = '') -> str:
    """'' when the build number is above every release an earlier entry names and the app names their stamps, else why not."""
    if not re.fullmatch(r'\d+', build):
        return f'The build number must be a whole number, not "{build}"'
    changelog = (root / CHANGELOG).read_text()
    highest = shipped(changelog)
    if int(build) <= highest:
        return (f'The build number {build} is not above {highest}, the highest release the changelog lists: the update '
                'feed orders releases by build number, so an installed app would never be offered this one')
    top = max(next(iter(named(changelog)), [0]))
    if int(build) != top:
        return (f"The changelog's top entry names release {top}, not this build, {build}: the next release is compared "
                'with that heading, so it names the build that ships')
    if missing := unlisted(root, changelog):
        return (f"{APP}'s trusted list does not name the stamp of " + ', '.join(f'release {n}' for n in missing)
                + ': an unfinished first setup of it could never go on in this one. Add the line in '
                "Contents/Resources/Light/.vx-release of that release's app, followed by // release and its number")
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
    print(why or f'build number {args.build} is above every earlier release in the changelog, and the app names their stamps',
          file=sys.stderr if why else sys.stdout)
    return 1 if why else 0


if __name__ == '__main__':
    sys.exit(main())
