#!/usr/bin/env python3
"""What is new, from one source: the top entry of CHANGELOG.md. The app's text after an update (brain/whats-new.md,
told to her greeting and uploaded as the release's notes) is written from it, never by hand.

The part of the top entry taken is everything above its first ### heading: its opening line and its big moments.
HTML comments (the picture's slot) and picture lines are left out, a list item loses its "- " and becomes its own
lines, and every line is wrapped at the changelog's width. Two fixed lines close it: where the whole list is, and where
the installed version shows. The text keeps its size: at most nine lines under its title, or nothing is written.

    python3 tools/package/whats_new.py                     write brain/whats-new.md
    python3 tools/package/whats_new.py --check [--version 0.5.1]
        exit 1, with one line, when brain/whats-new.md is not the text the top entry makes (or that entry is not
        this version's); the release runs this before it builds anything
"""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys
import textwrap

ROOT = Path(__file__).resolve().parents[2]
CHANGELOG = 'CHANGELOG.md'
NOTES = 'brain/whats-new.md'
TITLE = '# What is new'
TAIL = ('Everything else is in the changelog.',
        'Open Settings, then This Mac, to see your version and why an update has not been installed yet.')
WIDTH = 118  # (the changelog's own line width)
MOST_LINES = 9  # (under the title, the two closing lines counted)


def top_entry(changelog: str) -> tuple[str, list[str]]:
    """The newest entry: its version (the heading's first word) and its lines up to the next entry."""
    lines = changelog.splitlines()
    starts = [n for n, line in enumerate(lines) if line.startswith('## ')]
    if not starts:
        raise ValueError('The changelog has no entry (a "## VERSION ..." heading)')
    end = starts[1] if len(starts) > 1 else len(lines)
    return lines[starts[0]][3:].split()[0], lines[starts[0] + 1:end]


def items(body: list[str]) -> list[str]:
    """The entry's part above its first ### heading, as items: a paragraph or a list item, each joined into one line."""
    head = []
    for line in body:
        if line.startswith('### '):
            break
        head.append(line)
    text = re.sub(r'<!--.*?-->', '', '\n'.join(head), flags=re.S)
    found, current = [], []
    for line in text.splitlines() + ['']:
        stripped = line.strip()
        if not stripped or stripped.startswith('![') or line.startswith('- '):
            if current:
                found.append(' '.join(current))
            current = [stripped[2:].strip()] if line.startswith('- ') else []
            continue
        current.append(stripped)
    return [item for item in found if item]


def made(changelog: str) -> str:
    """brain/whats-new.md as the changelog's top entry makes it."""
    version, body = top_entry(changelog)
    lines = [wrapped for item in items(body)
             for wrapped in textwrap.wrap(item, WIDTH, break_long_words=False, break_on_hyphens=False)]
    if not lines:
        raise ValueError(f'The top entry ({version}) has no opening line or big moments above its first ### heading')
    lines += TAIL
    if len(lines) > MOST_LINES:
        raise ValueError(f'The top entry ({version}) makes {len(lines)} lines of What is new, more than {MOST_LINES}: '
                         'shorten its opening line or its big moments')
    return '\n'.join([TITLE, '', *lines]) + '\n'


def check(root: Path = ROOT, version: str | None = None) -> str:
    """'' when brain/whats-new.md is what the top entry makes (and that entry is this version's), else why not."""
    changelog = (root / CHANGELOG).read_text()
    top, _ = top_entry(changelog)
    if version and top != version:
        return f'The changelog\'s top entry is {top}, not {version}: write this release\'s entry first'
    want = made(changelog)
    have = (root / NOTES).read_text() if (root / NOTES).exists() else ''
    if have != want:
        return (f'{NOTES} differs from the changelog\'s top entry ({top}): run python3 tools/package/whats_new.py '
                f'and commit {NOTES}')
    return ''


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--check', action='store_true', help='compare only; exit 1 with one line when they differ')
    parser.add_argument('--version', help='with --check: the top entry must be this version')
    parser.add_argument('--root', type=Path, default=ROOT, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        if args.check:
            why = check(args.root, args.version)
            print(why or f'{NOTES} is the changelog\'s top entry', file=sys.stderr if why else sys.stdout)
            return 1 if why else 0
        text = made((args.root / CHANGELOG).read_text())
    except (ValueError, OSError) as error:
        print(f'What is new: {error}', file=sys.stderr)
        return 1
    (args.root / NOTES).write_text(text)
    print(f'wrote {NOTES}: {len(text.splitlines()) - 2} lines')
    return 0


if __name__ == '__main__':
    sys.exit(main())
