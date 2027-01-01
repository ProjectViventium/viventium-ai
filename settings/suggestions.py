"""Private choices for the writing box. Only the page server keeps the result."""
import ctypes
import hashlib
import json
import os
import re
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
from collections import Counter
from contextlib import closing, suppress
from pathlib import Path

import yaml

from core import life

APP_FOLDERS = (Path("/Applications"), Path("/System/Applications"), Path.home() / "Applications")
COMPUTER = dict(id="computer", name="Computer", kind="computer", icon=False)
DOMAIN = r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}"
SITE = re.compile(r"(?<!\S)@(?:https?://)?(" + DOMAIN + ")"
                  r"(?=\.?[\s,;!?)\]]|\.?$|[/#?])", re.ASCII)
PATH = re.compile(r"[/\\]\S*[/\\]|[\w.~-]+[/\\]\S|file://")


def _id(text):
    return hashlib.sha256(text.encode()).hexdigest()[:24]


def _open(path, flags):
    # On macOS refuse a link anywhere in the path, including a plugin or its version.
    if not hasattr(os, "O_NOFOLLOW_ANY") and any(p.is_symlink() for p in Path(path).parents):
        raise PermissionError
    return os.open(path, flags | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW_ANY", os.O_NOFOLLOW))


def _children(folder, watch=None, recursive=True):
    with suppress(OSError):
        fd = _open(folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            if watch is not None:
                watch[str(folder)] = recursive
            return [folder / name for name in sorted(os.listdir(fd)) if not name.startswith(".")]
        finally:
            os.close(fd)
    return []


def _roots(watch):
    home = Path.home()
    for source, var, dot in (("chatgpt", "CODEX_HOME", ".codex"), ("claude", "CLAUDE_CONFIG_DIR", ".claude"),
                             ("grok", "GROK_HOME", ".grok")):
        root = Path(os.environ.get(var) or home / dot)
        yield source, root / "skills", watch
        if source == "chatgpt":
            yield source, root / "skills/.system", None
            yield source, home / ".agents/skills", watch
        # Installed plugins only. Never search a marketplace checkout or a skill's examples.
        for market in _children(root / "plugins/cache", watch):
            for plugin in _children(market):
                for version in _children(plugin):
                    yield source, version / "skills", None
    if root := life.life():
        yield None, root / "Skills", watch  # A portable skill by itself has no named installer.


def _skill(file):
    with open(file, "rb", opener=_open) as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 256 * 1024:
            return
        if stream.readline(16).removeprefix(b"\xef\xbb\xbf").rstrip() != b"---":
            return
        header = bytearray()
        while len(header) < 16384:
            line = stream.readline(16384 - len(header))
            if not line:
                return
            if line.rstrip() == b"---":
                break
            header.extend(line)
        else:
            return
    # Compose only. Other YAML fields, tags and aliases never become Python objects.
    doc = yaml.compose(header.decode(), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
    if not isinstance(doc, yaml.MappingNode):
        return
    fields = {}
    for key, value in doc.value:
        if key.value in ("name", "description"):
            if key.value in fields or not isinstance(value, yaml.ScalarNode) or value.tag != "tag:yaml.org,2002:str":
                return
            fields[key.value] = value.value
    name, about = fields.get("name", ""), fields.get("description", "")
    if not re.fullmatch(r"[\w][\w.:-]{0,95}", name) or not about.strip():
        return
    # A description can itself name a private file. Keep the command in that case.
    return name, "" if PATH.search(about) else " ".join(about.split())[:180]


def commands(watch=None):
    rows = {}
    for source, folder, observe in _roots(watch):
        # One native watch covers the cache, including its version folders.
        for child in _children(folder, observe):
            with suppress(OSError, ValueError, yaml.YAMLError, RecursionError, OverflowError):
                # Allow one installer link here. _open still rejects every further link.
                # Edits outside the watched roots appear on the next 60 second refresh.
                if child.is_symlink():
                    child = folder / child.readlink()
                if pair := _skill(child / "SKILL.md"):
                    name, about = pair
                    key = name.casefold()
                    row = rows.setdefault(key, {"id": key, "name": name, "about": about, "from": []})
                    if source and source not in row["from"]:
                        row["from"].append(source)
    return [rows[key] for key in sorted(rows)]


# One local metadata read for all bundles, including system apps on the read only volume.
# Foundation only. No Apple events, Launch Services enumeration or browser history.
DATES = """ObjC.import('Foundation')
function run(paths) {
  return JSON.stringify(paths.map(path => {
    try {
      const item = $.NSMetadataItem.alloc.initWithURL($.NSURL.fileURLWithPath(path))
      const last = item.valueForAttribute('kMDItemLastUsedDate')
      return last.isNil() ? 0 : last.timeIntervalSince1970
    } catch (_) { return 0 }
  }))
}"""


def _mac(script, paths):
    if paths:
        with suppress(OSError, ValueError, subprocess.SubprocessError):
            data = subprocess.check_output(["/usr/bin/osascript", "-l", "JavaScript", "-e", script, *paths],
                                           stderr=subprocess.DEVNULL, timeout=5)
            return dict(zip(paths, json.loads(data), strict=True))
    return {}


def _bundles(watch=None):
    for root in APP_FOLDERS:
        for folder in (root, root / "Utilities"):
            for path in _children(folder, watch, recursive=False):
                path = path.resolve() if path.is_symlink() else path  # (macOS keeps Safari elsewhere and puts a link here)
                if path.suffix.lower() != ".app":
                    continue
                with suppress(OSError):
                    info = path.lstat()
                    if stat.S_ISDIR(info.st_mode):
                        yield path, _id(f"{path}:{info.st_ino}:{info.st_mtime_ns}")


def _bundle_date(path):
    # Outside Spotlight the bundle may still carry macOS's last use time.
    if sys.platform == "darwin":
        with suppress(OSError):
            fd = _open(path, os.O_RDONLY | os.O_DIRECTORY)
            try:
                date = (ctypes.c_int64 * 2)()
                if ctypes.CDLL(None).fgetxattr(fd, b"com.apple.lastuseddate#PS", date, 16, 0, 0) == 16:
                    return date[0] + date[1] / 1e9
            finally:
                os.close(fd)
    return 0


def apps(watch=None):
    paths = dict(_bundles(watch))
    dates = _mac(DATES, paths)
    found = {}
    for path in sorted(paths, key=lambda p: (-(dates.get(p) or _bundle_date(p)), p.stem.casefold())):
        found.setdefault(path.stem.casefold(), path)
    return [dict(id=paths[path], name=path.stem, kind="app", icon=True) for path in found.values()]


# Draw the Finder icon at exactly 64 pixels even on a Retina display. No application is opened.
ICONS = """ObjC.import('AppKit')
function run(paths) {
  return JSON.stringify(paths.map(path => {
    const image = $.NSWorkspace.sharedWorkspace.iconForFile(path)
    const bitmap = $.NSBitmapImageRep.alloc
      .initWithBitmapDataPlanesPixelsWidePixelsHighBitsPerSampleSamplesPerPixelHasAlphaIsPlanarColorSpaceNameBytesPerRowBitsPerPixel(
        null, 64, 64, 8, 4, true, false, $.NSDeviceRGBColorSpace, 0, 0)
    $.NSGraphicsContext.setCurrentContext($.NSGraphicsContext.graphicsContextWithBitmapImageRep(bitmap))
    image.drawInRect($.NSMakeRect(0, 0, 64, 64))
    const png = bitmap.representationUsingTypeProperties($.NSBitmapImageFileTypePNG, $({}))
    return ObjC.unwrap(png.base64EncodedStringWithOptions(0))
  }))
}"""


def icons(ids):
    # Resolve only inside Applications again. A request never supplies a path.
    paths = {path: key for path, key in _bundles() if key in ids}
    return {paths[path]: data for path, data in _mac(ICONS, paths).items()}


def websites():
    from core import attachments, relationship
    if not relationship.LOG.exists():
        return []
    with life.one_pass():
        changes = life.in_force()
        rows = [dict(row, row=n) for n, row in enumerate(changes.record, 1)
                if row and row.get("role") == "user" and not row.get("heard") and "own" not in row
                and not row.get("note") and ("@" in (row.get("text") or "") or n in changes.edits)
                and (row.get("channel") == "typed" or
                     row.get("channel") == "call" and attachments.line_key(row.get("item")))]
        if not rows:
            return []
        from core import memory
        withheld = memory.withheld_rows()
        names = {}
        for row in reversed(life.summary_input(rows)):
            if row["row"] in withheld:
                continue
            text = life.ANNOTATION.sub(r"\1", row["text"])
            if row.get("files") and text == attachments.reference_text(row["files"]):
                continue
            for site in reversed(SITE.findall(text.lower())):
                names[site] = dict(id="web:" + site, name=site, kind="website", icon=False)
                if len(names) == 40:
                    return list(names.values())
    return list(names.values())


BROWSERS = ("Google/Chrome", "Microsoft Edge", "BraveSoftware/Brave-Browser", "Arc/User Data")
WEB = re.compile(r"https?://(" + DOMAIN + r")\.?(?::[0-9]+)?(?:[/?#]|$)", re.ASCII | re.I)


def _readable(path):
    # Ask about existing access before listing a browser or opening a profile. Never request access.
    if sys.platform != "darwin":
        return os.access(path, os.R_OK, follow_symlinks=False)
    with suppress(AttributeError, OSError, ValueError):
        lib = ctypes.CDLL(None)
        check = lib.sandbox_check
        check.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int)  # variadic on Apple silicon
        flags = 1 | ctypes.c_int.in_dll(lib, "SANDBOX_CHECK_NO_REPORT").value  # SANDBOX_FILTER_PATH
        return check(os.getpid(), b"file-read-data", flags, os.fsencode(path)) == 0
    return False


def _clone(fd, target):
    # The descriptor form of clonefile keeps the link checks made by _open.
    with suppress(AttributeError, OSError):
        return ctypes.CDLL(None).fclonefileat(fd, -2, os.fsencode(target), 0) == 0  # AT_FDCWD
    return False


def _copy(source, target):
    with open(source, "rb", opener=_open) as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise PermissionError
        if _clone(stream.fileno(), target):
            target.chmod(0o600)
            return
        if info.st_size >= 50_000_000:
            raise OSError("History too large to copy")
        with open(target, "xb", opener=lambda path, flags: os.open(path, flags, 0o600)) as out:
            # A live database can grow while we read it. Never follow it past the limit.
            while chunk := stream.read(1024 * 1024):
                if out.tell() + len(chunk) > info.st_size:
                    raise OSError("History changed")
                out.write(chunk)


def _visits(profile, since, now):
    scores = Counter()
    source = profile / "History"
    if not stat.S_ISDIR(profile.lstat().st_mode) or not _readable(source):
        return scores
    with tempfile.TemporaryDirectory(prefix="viventium-sites-", dir=os.getenv("TMPDIR")) as folder:
        copy = Path(folder) / "History"
        _copy(source, copy)
        # Recent deletions may still be in the write ahead log. SQLite sees only our private copies.
        wal = profile / "History-wal"
        try:
            wal.lstat()
        except FileNotFoundError:
            pass
        else:
            if not _readable(wal):
                return scores
            _copy(wal, copy.with_name(wal.name))
        with closing(sqlite3.connect(copy.as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("PRAGMA temp_store=MEMORY")
            db.execute("PRAGMA trusted_schema=OFF")
            # Group ids before reading URLs. A typed address counts twice. Skip embedded frames.
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='visits'").fetchone():
                query = """
                    SELECT urls.url, recent.score FROM (
                        SELECT url, sum(1 + ((transition & 255) = 1)) AS score FROM visits
                        WHERE visit_time BETWEEN ? AND ? AND (transition & 255) NOT IN (3, 4)
                        GROUP BY url
                    ) recent JOIN urls ON urls.id = recent.url
                """
            else:  # Only totals available. Limit these by the last visit.
                query = """
                    SELECT url, visit_count + typed_count FROM urls
                    WHERE last_visit_time BETWEEN ? AND ? AND visit_count > 0
                """
            for url, weight in db.execute(query, (since, now)):
                if not (found := WEB.match(url)):
                    continue
                site = found[1].lower().removeprefix("www.")
                if ("." in site and len(site) <= 253 and not site.startswith(("accounts.", "login.", "auth.", "sso."))
                        and not site.endswith((".local", ".internal", ".test", ".localhost"))):
                    scores[site] += weight
    return scores


def browser_sites():
    from core import acquaint
    if acquaint.permissions().get("browser") is False:
        return []
    support = Path.home() / "Library/Application Support"
    now = int((time.time() + 11644473600) * 1_000_000)  # Chromium microseconds since 1601
    scores = Counter()
    for browser in BROWSERS:
        root = support / browser
        if not _readable(root):
            continue
        for profile in _children(root):
            with suppress(OSError, sqlite3.Error, ValueError, TypeError):
                scores.update(_visits(profile, now - 90 * 86400 * 1_000_000, now))
    # The page drops duplicates of up to 40 sites from the conversation, then takes 40.
    return [dict(id="web:" + site, name=site, kind="website", icon=False, quiet=True)
            for site, _ in scores.most_common(80)]


def show(watch=None):
    places = [COMPUTER, *apps(watch)]
    with suppress(OSError, ValueError, TypeError, KeyError):
        places.extend(websites())
    body = dict(commands=commands(watch), places=places)
    return dict(body, stamp=_id(json.dumps(body)))
