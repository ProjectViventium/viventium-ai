#!/usr/bin/env python3
"""How often each released file was downloaded: per release, per file, and a total. A person runs it by hand; nothing
in the app or the release calls it.

It reads the public release list of the project's GitHub repository with one unauthenticated GET to GitHub's releases
API (the newest 100 releases; it says so when there may be more). The repository is the one the Homebrew cask
downloads from (tools/package/homebrew/viventium-ai.rb), unless --repo or PUBLIC_RELEASE_REPOSITORY names another.
GitHub counts a file's downloads itself.

    python3 tools/package/download_counts.py [--repo OWNER/NAME] [--json]
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
import urllib.request

CASK = Path(__file__).resolve().parent / 'homebrew' / 'viventium-ai.rb'
API = 'https://api.github.com/repos/{repo}/releases?per_page={page}'
PAGE = 100  # (GitHub's largest page: one GET, the newest 100 releases)


def repository() -> str:
    """OWNER/NAME of the public repository, from the cask's download URL (one place names it)."""
    found = re.search(r'https://github\.com/([\w.-]+/[\w.-]+)/releases/download/', CASK.read_text())
    if not found:
        raise ValueError(f'No GitHub release URL in {CASK.name}')
    return found[1]


def fetch(repo: str) -> list:
    """The one network call: GitHub's public list of releases, unauthenticated."""
    request = urllib.request.Request(API.format(repo=repo, page=PAGE), headers={
        'Accept': 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28',
        'User-Agent': 'download-counts'})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def counted(releases: list) -> dict:
    """Per release (newest first, as GitHub lists them) and per file its download count, and the totals."""
    rows = []
    for release in releases:
        files = [{'name': asset['name'], 'downloads': int(asset.get('download_count') or 0)}
                 for asset in release.get('assets') or []]
        rows.append({'tag': release.get('tag_name') or '', 'published': release.get('published_at'),
                     'draft': bool(release.get('draft')), 'prerelease': bool(release.get('prerelease')),
                     'files': files, 'downloads': sum(f['downloads'] for f in files)})
    return {'releases': rows, 'downloads': sum(r['downloads'] for r in rows), 'complete': len(releases) < PAGE}


def printed(summary: dict, repo: str) -> str:
    lines = [f'Downloads of {repo}\'s released files (GitHub\'s own counts)']
    for release in summary['releases']:
        marks = ', '.join(m for m, on in (('draft', release['draft']), ('pre-release', release['prerelease'])) if on)
        when = (release['published'] or '')[:10]
        lines.append(f"{release['tag'] or '(no tag)'}{' (' + marks + ')' if marks else ''}"
                     f"{'  ' + when if when else ''}: {release['downloads']}")
        lines += [f"  {f['downloads']:>8}  {f['name']}" for f in release['files']] or ['  (no files)']
    lines.append(f"Total: {summary['downloads']} downloads in {len(summary['releases'])} releases")
    if not summary['complete']:
        lines.append(f'Only the newest {PAGE} releases were read: there may be more.')
    return '\n'.join(lines)


def main(argv=None, get=fetch) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--repo', help='OWNER/NAME (default: PUBLIC_RELEASE_REPOSITORY, else the cask\'s repository)')
    parser.add_argument('--json', action='store_true', help='print the counts as JSON')
    args = parser.parse_args(argv)
    try:
        repo = args.repo or os.environ.get('PUBLIC_RELEASE_REPOSITORY') or repository()
        releases = get(repo)
        if not isinstance(releases, list):
            raise ValueError(f'GitHub did not answer with a list of releases: {str(releases)[:200]}')
    except (ValueError, OSError) as error:
        print(f'Download counts not read: {error}', file=sys.stderr)
        return 1
    summary = counted(releases)
    print(json.dumps({'repository': repo, **summary}, indent=1) if args.json else printed(summary, repo))
    return 0


if __name__ == '__main__':
    sys.exit(main())
