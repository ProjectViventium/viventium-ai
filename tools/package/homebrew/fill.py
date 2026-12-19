#!/usr/bin/env python3
"""Fill the Homebrew cask template from a release's versioned disk image, Viventium-AI-VERSION-BUILD.dmg: its version
and build come from the name, its SHA-256 from its bytes. The cask downloads that versioned file, the one the release's
feed names. Prints the cask, or writes it with --output (for the tap's Casks/viventium-ai.rb)."""
import argparse
import hashlib
from pathlib import Path
import re
import sys

TEMPLATE = Path(__file__).with_name('viventium-ai.rb')


def fill(image, template=TEMPLATE):
    found = re.fullmatch(r'Viventium-AI-(\d+\.\d+\.\d+)-(\d+)\.dmg', Path(image).name)
    if not found:
        raise ValueError('Give the versioned disk image, Viventium-AI-VERSION-BUILD.dmg')
    digest = hashlib.sha256()
    with Path(image).open('rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            digest.update(block)
    text = Path(template).read_text()
    text = text[text.index('cask "'):]  # (the template's own note stays out of the tap)
    for field, value in (('version', f'{found[1]},{found[2]}'), ('sha256', digest.hexdigest())):
        placeholder = f'  {field} "{field.upper()}"\n'
        if text.count(placeholder) != 1:
            raise ValueError(f'The template needs exactly one {field} placeholder line')
        text = text.replace(placeholder, f'  {field} "{value}"\n')
    return text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    cask = fill(args.image)
    if args.output:
        args.output.write_text(cask)
    else:
        sys.stdout.write(cask)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (ValueError, OSError) as error:
        print(f'Cask not filled: {error}', file=sys.stderr)
        sys.exit(1)
