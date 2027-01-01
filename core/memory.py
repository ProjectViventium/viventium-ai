"""Her memory: found by meaning beside the word match (core/life.py), and what she keeps, shown and changed.

A local index of Life's own text (read in place; the index lives in Light's state, never in Life or a repo),
embedded by a small local model. Recall:

  per_turn(words)   before she answers: the word match as before, plus the nearest passage by meaning,
                    in the same space and within a fixed wait, so her first word is never later for it
  deep(talk, seen)  the memory search of the Deep memory cortex, after every answer (brain/rounds.py): a wider
                    look across Life with the last few turns; the cortex then judges, on its card's place, what of it
                    bears on the turn (the search alone cannot tell a true match from small talk)
  search(words)     the recall tool: the word search over all of Life, plus the nearest passages by meaning
Every passage says where it comes from and when (core/life.cite) and goes through core/life.current: what the user
asked to forget is never brought back, and what they corrected says what is true now. When the search by meaning is not
there (its server away, no index yet), recall says so: words only. Without it, all of it falls back to the word match.
A limit in his words ("only my plans") keeps a search to those Life folders.

What she keeps, shown and changed (by voice: brain/memory_tools.py; on screen: settings/memory.py):

  inspect(about)                every place in her memory that bears on it, item by item, with where it comes from
  correct(old, new, passages)   from now on she goes by what he says is true (`new`, his words), about the passages
                                it names (as recall showed them) and, in the conversation, what said the old words
  forget(what, passages)        she does not bring it up again: the passages it names, and what said those words
                                in the conversation before; or a whole conversation, by its summary's reference
  undo(change)                  the change no longer holds
  changes()                     what was changed, newest first
A change writes one line, to Light's private change list (core/life.ledger), and nothing else: his notes are never
edited by it (the night's Sleep writes a correction into them under his Life's own rule; deleting from his notes is an
ordinary request for a Worker). Every reader applies the list, and every model that reads his Life is told it in words.

    python -m core.memory refresh | stats | search "<what you want to find>"
"""
import fcntl
import hashlib
import contextvars
import json
import logging
import os
import re
import secrets
import sqlite3
import subprocess
import threading
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import numpy as np

from core import life
from core.state import STATE_ROOT, closed_dir, closed_file

INDEX = STATE_ROOT / "memory" / "index.sqlite"
EMBED_URL = os.environ.get("EMBED_URL", "http://127.0.0.1:11437")  # Light's own small Ollama for the embedding model (vx serve_embed)
EMBED_MODEL = os.environ.get("EMBED_MODEL", "qwen3-embedding:0.6b")
# How the index cuts a file into passages and numbers them. An index made another way is built again, once, on this
# Mac's embedding server (no guessing where an old passage starts; the earlier cut numbered a passage from a
# blank line above it).
CHUNKER = "4"
# What is found without being asked for stays out of the sensitive folders (as her core view does) and out of
# code and tool output; the recall tool's word search still reaches all of Life when she chooses to look.
AUTO_SKIP = life.SEARCH_SKIP | set(filter(None, os.environ.get(
    "MEMORY_AUTO_SKIP", "Projects,Workspaces,Finance,Health,Legal").split(",")))
ASK = ("Instruct: Given what was just said in a conversation, retrieve the user's own notes and past "
       "conversations that bear on it\nQuery: ")  # (this model family expects the task with the query)
CHUNK, MAX_FILE, BATCH = 900, 1_000_000, 32
LEAST = 40  # characters a passage needs to be searched by meaning; a shorter one ("Dog: Rex") by its words
# Her search by words reads the same index (an FTS5 table over the passages already there, kept in
# step by triggers as Hermes Agent keeps its messages_fts (NousResearch/hermes-agent, persistence/sqlite/_schema_ddl.py
# _FTS_TRIGGERS, MIT); words first and kept, then meaning, words alone when meaning is down, as OpenClaw does
# (openclaw/openclaw, extensions/memory-core/src/memory/manager-search-orchestration.ts, MIT). Before, every question
# ran ripgrep over all of Life, and a large Life ran past its time limit.
TEXT_FORM = "2"  # the text layer's own form (meta 'text'): another form is made again from the passages there, never
# by embedding again (CHUNKER is the vectors'). 2: each passage's file path is a second column of its words
# Found by words only, never by meaning, so never brought up unasked (per_turn, deep): the sensitive folders, and a
# note too big to embed. Recall reaches them when she looks.
WORDS_ONLY = tuple(sorted(AUTO_SKIP - life.SEARCH_SKIP))
TEXT_MAX = 20_000_000  # bytes of one note her words search reads, at most
FRESH = 120.0  # s: new and changed notes reach her search by words this soon after a turn (a text-only refresh)
WORD_ROWS = 2000  # passages one search by words weighs, at most (the best by BM25)
# A passage's path as words of it, in SQL (life.path_words: never a summary's, never the record's place)
PATH_WORDS = ("CASE WHEN {row}path LIKE 'Memory/Conversations/%' OR {row}path LIKE '@%' THEN '' ELSE {row}path END")
QUERY = 6000  # characters searched as one (about 1,500 tokens; its server reads 8,192, vx serve_embed): longer, in parts
# Seconds her turn waits for the per-turn search by meaning; later than this, words only. A warm server answers in tens
# of milliseconds, so the wait ends as soon as it does: the bound binds only on a server waking from idle, which can
# take a few tenths of a second. At 0.15 s, the first message after a long quiet spell lost its meaning half.
TURN_WAIT = float(os.environ.get("MEMORY_TURN_WAIT", "0.8"))
# Behind a search that came later than that, or not at all: a Mac this slow, or this busy, would take the whole wait from
# every reply and give nothing for it. One that answers in time again gets the whole wait again, and so do the first words
# a minute later: a server waking up is what the whole wait is for.
LATE_WAIT = min(0.3, TURN_WAIT)
LATE_FOR = 60.0  # s
_late = 0.0  # (when the newest per-turn search by meaning was found late, by the clock that runs on while a Mac sleeps; 0: in time)
_newest: object = None  # (that search: an older one that ends behind it says nothing about the server as it is now)
TURN_ASK = 5.0  # seconds the per-turn request itself may take: never hung up at her turn's wait (it finishes, warm)
ANSWER_ROOM = 900  # characters a found conversation summary may add: what came of it (life.answer_lines), at most
ANSWERED_FILES = 3  # summaries found by words whose answering parts recall adds, at most (with ANSWER_ROOM each)
NEAR = float(os.environ.get("MEMORY_NEAR", "0.60"))        # per turn: how alike a passage must be to be shown
# How alike a passage must be for the memory page's own look (_inspect). Deep Memory has no line: a score on
# their bare words cannot tell what matters to them (a key fact ranked below nine loosely related notes), so
# its helper is given the nearest few on every turn and judges them, and looks again in its own words when they miss.
DEEP_NEAR = float(os.environ.get("MEMORY_DEEP_NEAR", "0.40"))
# Her conversation record in the same index: each message as it stands now, its place SAID and its line its row (never a
# Life file: only a search that asks for the record is given them, so they never take a Life passage's place).
SAID = "@conversation"
SAID_ROLES = ("user", "assistant", "worker")
SAID_TOP_UP = 2.0  # s a top-up of the record in the index embeds for, at most, newest first (no turn waits for it)
SAID_ROOM = 700    # characters of one message found in the record, with the messages just before and after it
SAID_HITS = 4      # messages of the record her recall shows, at most
CLOSE = 0.05       # finds by meaning this close count as alike: then the user's words and Workers' results first, then the newest
OLDER = 0.05       # a message found by meaning weighs this much less per e-fold of its age in days before the question
SEEN = 0.05        # and this much less when her conversation carries it in full (she reads it already)
_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="memory")
_loaded: tuple | None = None  # (index mtime and Life, matrix, rows, how many passages, the last one's id)


def embed(texts: list[str], timeout: float = 120.0) -> np.ndarray:
    """Unit vectors for these texts from the local embedding model. Raises when it does not answer (why_not says why
    in words)."""
    body = json.dumps({"model": EMBED_MODEL, "input": texts, "keep_alive": -1}).encode()
    if os.environ.get("VX_RUNTIME") == "live":
        # A managed model belongs to this launch. Never give a note, question or record to another
        # listener, HTTP proxy or redirect target. Independent test benches supply their own endpoint.
        import http.client
        port = _loopback_port()
        if port is None or not _server_id():
            raise OSError("No verified local embedding server")
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
        try:
            connection.request("POST", "/api/embed", body=body, headers={"Content-Type": "application/json"})
            with connection.getresponse() as reply:
                if reply.status != 200:
                    raise OSError("Local embedding model did not answer")
                vectors = np.asarray(json.load(reply)["embeddings"], dtype=np.float32)
        finally:
            connection.close()
    else:
        request = urllib.request.Request(EMBED_URL + "/api/embed", data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            vectors = np.asarray(json.load(reply)["embeddings"], dtype=np.float32)
    return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-9)


def folders(root: Path) -> list[Path]:
    """Life's own folders (capitalised, as Life/AGENTS.md lays them out), minus AUTO_SKIP."""
    return [d for d in sorted(root.iterdir()) if d.is_dir() and d.name[:1].isupper() and d.name not in AUTO_SKIP]


def words_only(rel: str) -> bool:
    """A Life file found by her words alone, never by meaning (WORDS_ONLY folders)."""
    return rel.split("/", 1)[0] in WORDS_ONLY


def _files(root: Path) -> dict[str, tuple[int, int]]:
    with life.one_pass():  # (each summary judged once, the change list and the record read once)
        return _files_now(root)


def _files_now(root: Path) -> dict[str, tuple[int, int]]:
    """Every note her index holds: the notes of Life's own folders (minus SEARCH_SKIP) and its CURRENT.md, each by its
    time and size; the sensitive folders' and the big ones (over MAX_FILE) by their words alone."""
    found = {}
    tops = [d for d in sorted(root.iterdir()) if d.is_dir() and d.name[:1].isupper() and d.name not in life.SEARCH_SKIP]
    for folder in tops:
        for at, dirs, names in os.walk(folder):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for name in names:
                if name.startswith(".") or os.path.splitext(name)[1].lower() not in (".md", ".txt"):
                    continue
                path = Path(at, name)
                rel = str(path.relative_to(root))
                try:
                    stat = path.stat()
                except OSError:
                    continue
                if not (0 < stat.st_size <= TEXT_MAX) or not path.is_file() or life.source(rel, root).get("unreadable"):
                    continue
                found[rel] = (stat.st_mtime_ns, stat.st_size)
    current = root / "CURRENT.md"  # (what is going on now: by meaning too, Deep Memory's first place)
    try:
        if current.is_file() and 0 < (stat := current.stat()).st_size <= TEXT_MAX:
            found["CURRENT.md"] = (stat.st_mtime_ns, stat.st_size)
    except OSError:
        pass
    return found


def _wants_vectors(rel: str, size: int) -> bool:
    """Whether a note's passages are searched by meaning too (else by its words alone)."""
    return not words_only(rel) and size <= MAX_FILE


def pieces(text: str, least: int = LEAST) -> list[tuple[int, str]]:
    """A file as passages of about CHUNK characters, cut at blank lines, each with the number of its first line with
    words on it (a passage starting after blank lines was numbered from the blank); `least` characters each, at least
    (1: every passage with words, as her search by words reads them)."""
    out, block, start, size = [], [], 1, 0

    def put() -> None:
        lead = next((i for i, line in enumerate(block) if line.strip()), len(block))
        out.append((start + lead, "\n".join(block[lead:]).strip()))
    for number, line in enumerate(text.split("\n"), 1):
        # Flush before a normal line would cross the ceiling. Identity headers from older
        # summaries are skipped too; their line numbers still belong to the original file.
        if line.startswith(("- **row digests:**", "- **rows:**")):
            if block:
                put()
                block, size = [], 0
            continue
        if len(line) > 2 * CHUNK:
            if block:
                put()
                block, size = [], 0
            # One long paragraph still has its original line number in every piece.
            count = (len(line) + CHUNK - 1) // CHUNK
            width = (len(line) + count - 1) // count
            for offset in range(0, len(line), width):
                out.append((number, line[offset:offset + width]))
            continue
        if block and size + len(line) + 1 > 2 * CHUNK:
            put()
            block, size = [], 0
        if not block:
            start = number
        block.append(line)
        size += len(line) + 1
        if (not line.strip() and size >= CHUNK) or size >= 2 * CHUNK:
            put()
            block, size = [], 0
    if block:
        put()
    return [(n, piece) for n, piece in out if len(piece) >= max(least, 1)]


def _damaged(error: BaseException) -> bool:
    """SQLite itself says that the file is damaged (a power cut in the middle of a write), or no database any more: its
    codes CORRUPT and NOTADB. Never a busy, full or unreadable disk."""
    return isinstance(error, sqlite3.DatabaseError) and getattr(error, "sqlite_errorcode", 0) & 0xFF in (
        sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB)


def _mark() -> Path:
    """Beside a damaged index, until the one made in its place is whole: empty while its words are owed too, then "meaning"."""
    return INDEX.with_suffix(".damaged")


def _owed() -> str:
    """What the index being made again still lacks: "all", "meaning" (its words are whole), "" when none is."""
    try:
        return _mark().read_text() or "all"
    except OSError:
        return ""


def _to_make_again(error: BaseException) -> bool:
    """A reader met a damaged index: marked, for the next refresh (the one writer). False for any other error."""
    if not _damaged(error):
        return False
    said = "her memory index is damaged, it is made again from the notes: %s"
    try:
        closed_file(_mark(), "x").close()
        logging.getLogger("viventium.memory").warning(said, error)
    except FileExistsError:
        pass
    except OSError as e:
        logging.getLogger("viventium.memory").warning(said + "; not marked yet: %s", error, e)
    return True


def _sound() -> bool:
    """SQLite's own check of the whole file, and of the words in it. A disk that cannot be read is not a damaged file: that
    is raised."""
    try:
        with closing(sqlite3.connect(f"file:{INDEX}?mode=rw", uri=True, timeout=30)) as db:
            said = db.execute("PRAGMA integrity_check(1)").fetchone()[0]
            if said == "ok" and db.execute("SELECT count(*) FROM sqlite_master WHERE name IN ('chunks_fts', 'meta')").fetchone() == (2,) \
                    and db.execute("SELECT 1 FROM meta WHERE key='text' AND value=?", (TEXT_FORM,)).fetchone():
                # Then FTS5's own check of the words against the passages: SQLite's leaves out the table of their lengths, which
                # each ranked search reads. It changes nothing, and is about as much work again. (Words not made whole yet are
                # _text_layer's to make.)
                db.execute("INSERT INTO chunks_fts(chunks_fts, rank) VALUES ('integrity-check', 1)")
                db.rollback()
    except sqlite3.DatabaseError as e:
        if not _damaged(e):
            raise
        return False
    code = re.search(r"error code=(\d+)", said)  # (a page it could not read: told in a row, not as an error)
    if "failed to get page" in said or code and int(code[1]) & 0xFF not in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB):
        raise sqlite3.OperationalError(said)
    return said == "ok"


def _throw_away() -> None:
    """The damaged index, under the writer's lock: it is made from the notes alone, so nothing is lost, and no copy of it
    stays (it may hold what they asked to forget). Marked first, so a second cut at any point goes on from here; what is
    left of its journal then, SQLite drops itself beside a new, empty file."""
    closed_file(_mark(), "w").close()
    for name in ("", "-journal", "-wal", "-shm"):
        Path(f"{INDEX}{name}").unlink(missing_ok=True)


_MAKING = threading.Lock()


def _open() -> sqlite3.Connection:
    # Only the user can access her index. Create it with mode 0600 in a folder made 0700 (SQLite
    # gives its journal the database file's mode). Only when it is made, and one thread at a time: a second
    # descriptor closed on a database another connection of this process has open would drop SQLite's locks on it.
    with _MAKING:
        closed_dir(INDEX.parent)
        try:
            os.close(os.open(INDEX, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        except FileExistsError:
            pass
    db = sqlite3.connect(INDEX, timeout=30)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, mtime_ns INTEGER, size INTEGER);
        CREATE TABLE IF NOT EXISTS chunks(id INTEGER PRIMARY KEY, path TEXT, line INTEGER, text TEXT, vec BLOB);
        CREATE INDEX IF NOT EXISTS chunks_path ON chunks(path);
        CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
        CREATE TRIGGER IF NOT EXISTS chunks_taken AFTER DELETE ON chunks BEGIN
            INSERT OR REPLACE INTO meta VALUES('taken', COALESCE((SELECT value FROM meta WHERE key='taken'), 0) + 1);
        END;""")  # (passages taken out, counted: a search's copy of the index then reads it all again, _index)
    return db


def _text_layer(db: sqlite3.Connection, root: Path) -> None:
    """The index's words, under the writer's lock: the FTS5 table over the passages there (external content, its
    triggers keep it in step with every write: Hermes Agent's _FTS_TRIGGERS), and the files' two marks (embedded: 0
    while a file's vectors wait for the embedding server; words: 0 while its short passages are not in yet). Made once;
    another TEXT_FORM makes the table again from the passages, never the vectors."""
    columns = {row[1] for row in db.execute("PRAGMA table_info(files)")}
    with db:
        if "embedded" not in columns:
            db.execute("ALTER TABLE files ADD COLUMN embedded INTEGER DEFAULT 1")
        if "words" not in columns:
            db.execute("ALTER TABLE files ADD COLUMN words INTEGER DEFAULT 0")
        if (db.execute("SELECT value FROM meta WHERE key='text'").fetchone() or [""])[0] != TEXT_FORM:
            db.execute("DROP TABLE IF EXISTS chunks_fts")
            for name in ("chunks_fts_in", "chunks_fts_out", "chunks_fts_up"):
                db.execute(f"DROP TRIGGER IF EXISTS {name}")
            # (a passage's file path is a second column of its words, as FTS5 tokenizes it: its folders and its name
            # name what the text may never repeat. Never a summary's path, whose name came from its title, nor the
            # record's place: life.path_words' rule, here as the content view's)
            db.execute("DROP VIEW IF EXISTS chunks_words")
            db.executescript(f"""
                CREATE VIEW chunks_words AS SELECT id, text, {PATH_WORDS.format(row='')} AS path FROM chunks;
                CREATE VIRTUAL TABLE chunks_fts USING fts5(text, path, content='chunks_words', content_rowid='id',
                                                           tokenize='unicode61 remove_diacritics 2');
                CREATE TRIGGER chunks_fts_in AFTER INSERT ON chunks BEGIN
                    INSERT INTO chunks_fts(rowid, text, path) VALUES (new.id, new.text, {PATH_WORDS.format(row='new.')});
                END;
                CREATE TRIGGER chunks_fts_out AFTER DELETE ON chunks BEGIN
                    INSERT INTO chunks_fts(chunks_fts, rowid, text, path)
                        VALUES ('delete', old.id, old.text, {PATH_WORDS.format(row='old.')});
                END;
                CREATE TRIGGER chunks_fts_up AFTER UPDATE OF text ON chunks BEGIN
                    INSERT INTO chunks_fts(chunks_fts, rowid, text, path)
                        VALUES ('delete', old.id, old.text, {PATH_WORDS.format(row='old.')});
                    INSERT INTO chunks_fts(rowid, text, path) VALUES (new.id, new.text, {PATH_WORDS.format(row='new.')});
                END;""")
            db.execute("INSERT INTO chunks_fts(chunks_fts) VALUES ('rebuild')")
            db.execute("INSERT OR REPLACE INTO meta VALUES('text', ?)", (TEXT_FORM,))


def _loopback_port() -> int | None:
    """The port of the configured meaning model (EMBED_URL, as the configuration that starts it gives it) when it is
    plain HTTP on this Mac's loopback address; None for any other address."""
    try:
        where = urllib.parse.urlsplit(EMBED_URL)
        port = where.port
    except ValueError:
        return None
    if where.scheme != "http" or where.hostname != "127.0.0.1" or where.path.strip("/") or where.query or not port:
        return None
    return port


def _server_id() -> str:
    """Passive identity of the meaning model that vectors are made with, never a request to it. In her live launch
    (VX_RUNTIME=live, which vx exports to the parts it starts) it is the recorded local embedding process listening on
    the configured port; nothing else counts there. Outside it (the bench, a test, a probe) the run's own configuration
    supplies the endpoint and no process of ours is recorded for it, so the endpoint it names is the identity."""
    if os.environ.get("MEMORY_EMBED") == "off":
        return ""
    if os.environ.get("VX_RUNTIME") != "live":
        return f"endpoint:{EMBED_URL.rstrip('/')}" if EMBED_URL else ""
    port = _loopback_port()
    if port is None:
        return ""
    from core.state import logs
    try:
        target = logs() / "embed-model.pid"
        if target.is_symlink() or target.stat().st_size > 20:
            return ""
        pid = int(target.read_text())
        if pid <= 1:
            return ""
        from core import processes
        from core.again import listening
        file = logs() / "processes" / f"{pid}.json"
        if file.is_symlink() or file.stat().st_size > 1024:
            return ""
        record = json.loads(file.read_text())
        rows = processes.table()
        group, state, birth = rows[pid]
        if (group != pid or state.startswith("Z") or record.get("pid") != pid
                or record.get("name") != "embed-model" or not processes.same(record, pid, birth, file)):
            return ""
        for child, (leader, status, started) in rows.items():
            if leader == pid and not status.startswith("Z") and listening(child, port):
                return f"{pid}:{birth}/{child}:{started}"
    except Exception:  # noqa: BLE001  (missing or unproved owner: no readiness claim)
        pass
    return ""


def _batch(texts: list[str], size: int, timeout: float = 120.0) -> np.ndarray:
    """Do not mark text indexed on a short, invalid or incompatible embedding response."""
    vectors = np.asarray(embed(texts, timeout=timeout), dtype=np.float32)
    if (vectors.ndim != 2 or len(vectors) != len(texts) or not vectors.shape[1]
            or (size and vectors.shape[1] * vectors.itemsize != size) or not np.isfinite(vectors).all()):
        raise OSError("Incomplete or incompatible embeddings")
    return vectors


def _vector_size() -> int:
    if os.environ.get("MEMORY_EMBED") == "off":
        return 0
    try:
        probe = _batch(["ready"], 0, timeout=10.0)
        return probe.nbytes if probe.any() else 0
    except Exception:  # noqa: BLE001  (away, slow or refusing: words only this time)
        return 0


_WIDTH = "CASE WHEN vec IS NULL THEN NULL WHEN typeof(vec)='blob' THEN length(vec) ELSE 0 END"


def _prepare_vectors(db: sqlite3.Connection, size: int) -> None:
    """Retain words, retry invalid widths and incomplete files, including an older partial batch."""
    with db:
        changed = db.execute("UPDATE chunks SET vec=NULL WHERE vec IS NOT NULL AND "
                             "(typeof(vec) != 'blob' OR length(vec) != ?)", (size,))
        if changed.rowcount:
            db.execute("INSERT OR REPLACE INTO meta VALUES('taken', COALESCE((SELECT value FROM meta WHERE key='taken'), 0) + 1)")
        missing = [(path,) for path, count in db.execute(
            "SELECT DISTINCT f.path, f.size FROM files f JOIN chunks c ON c.path=f.path "
            "WHERE f.embedded=1 AND c.vec IS NULL AND length(c.text)>=?", (LEAST,)) if _wants_vectors(path, count)]
        db.executemany("UPDATE files SET embedded=0 WHERE path=?", missing)
        db.execute("INSERT OR REPLACE INTO meta VALUES('vector_bytes', ?)", (str(size),))
        # Made by the background writer, never on opening Settings. SQLite maintains it even on a partial repair.
        db.execute(f"CREATE INDEX IF NOT EXISTS chunks_width ON chunks({_WIDTH})")


def _expected_size(db: sqlite3.Connection) -> int:
    row = db.execute("SELECT value FROM meta WHERE key='vector_bytes'").fetchone()
    return int(row[0]) if row and str(row[0]).isdigit() else 0


def refresh(seconds: float | None = None, vectors: bool = True) -> dict:
    """Bring the index up to date with Life: new and changed files in, removed ones dropped. Words first: every note's
    passages are searchable by words when this ends, with their vectors when the embedding server answered (else
    later: the next refresh that can embeds them). vectors False: words only (the quick refresh after a turn).
    One refresh at a time (a second caller returns at once); `seconds` stops a long first build early, and
    the next refresh continues where it stopped. An index that SQLite calls damaged is thrown away and made again."""
    root = life.life()
    if not root:
        return {"life": False}
    began = time.monotonic()
    with closed_file(INDEX.with_suffix(".lock"), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return {"busy": True}
        with closed_file(INDEX.with_suffix(".fresh"), "w"):
            pass  # (its time: when the notes were last looked at, fresh_words; before anything here can fail)
        # A search that met damage marked it (_to_make_again). A cut can also leave pages of two writes side by side that no
        # search trips over: its answers are then wrong or short, and nothing says so. So each refresh but the quick one
        # after a turn has SQLite read the whole file first (half a second of work for 20,000 passages); without search
        # by meaning the quick one too, for there is no other. No turn waits for it: it runs beside her (fresh_words).
        if (_owed() or vectors or os.environ.get("MEMORY_EMBED") == "off") and INDEX.exists() and not _sound():
            logging.getLogger("viventium.memory").warning("her memory index is damaged, it is made again from the notes")
            _throw_away()
        try:
            return _refresh_owed(root, began, seconds, vectors)
        except sqlite3.DatabaseError as e:
            if not _damaged(e):
                raise
            logging.getLogger("viventium.memory").warning("her memory index is damaged, it is made again from the notes: %s", e)
        _throw_away()
        return _refresh_owed(root, time.monotonic(), seconds, vectors)


def _refresh_owed(root: Path, began: float, seconds: float | None, vectors: bool) -> dict:
    """One refresh. While one is made again (_mark): the words of every note first, so her search by words is whole again
    soon, then their meaning; the mark goes when nothing is owed any more, in this refresh or a later one."""
    if not _owed():
        return _refresh(root, began, seconds, vectors)
    done = _refresh(root, began, seconds, False)
    if done.get("more"):
        return done
    if os.environ.get("MEMORY_EMBED") != "off":
        with closed_file(_mark(), "w") as mark:
            mark.write("meaning")
        if not vectors:
            return done
        done = _refresh(root, began, seconds, True)
        # (still owed while it gets on, or its server is not there; a note the model refuses each time ends it, as in any index)
        if done.get("more") or "vectors" in done and (done["embedded"] or not _vector_size()):
            return done
    _mark().unlink(missing_ok=True)
    return done


def _refresh(root: Path, began: float, seconds: float | None, vectors: bool) -> dict:
    """refresh() under its lock."""
    done: dict = {"embedded": 0, "removed": 0, "files": 0, "words": 0}
    with closing(_open()) as db:
        with db:
            previous = dict(db.execute("SELECT key, value FROM meta"))
            if (previous.get("model", EMBED_MODEL) != EMBED_MODEL or previous.get("life", str(root)) != str(root)
                    or previous.get("chunker") != CHUNKER):
                # A word-only rebuild under a different identity cannot inherit the previous model's receipt.
                db.execute("DELETE FROM meta WHERE key IN ('embedding_server', 'vector_bytes')")
                db.execute("DELETE FROM chunks")
                db.execute("DELETE FROM files")
            db.executemany("INSERT OR REPLACE INTO meta VALUES(?,?)",
                           (("model", EMBED_MODEL), ("life", str(root)), ("chunker", CHUNKER)))
        _text_layer(db, root)
        now = _files(root)
        if vectors:
            with db:
                db.execute("DELETE FROM meta WHERE key='embedding_server'")
        owner = _server_id() if vectors else ""
        size = _vector_size() if vectors else 0
        if size:
            _prepare_vectors(db, size)
        had = {p: ((m, s), e, w) for p, m, s, e, w in db.execute("SELECT path, mtime_ns, size, embedded, words FROM files")}
        for path in [p for p in had if now.get(p) != had[p][0]]:
            with db:
                db.execute("DELETE FROM chunks WHERE path=?", (path,)); db.execute("DELETE FROM files WHERE path=?", (path,))
            done["removed"] += path not in now
        server = bool(size)
        if vectors and not server:
            done["vectors"] = "later: the embedding server did not answer"
        new = [p for p in now if now[p] != had.get(p, (None,))[0]]
        waiting = [p for p in now if p in had and had[p][0] == now[p] and not had[p][1] and server]  # (vectors owed)
        short = [p for p in now if p in had and had[p][0] == now[p] and not had[p][2] and p not in waiting]
        # (words first: the notes that need no embedding, then the rest, each in its folder's order)
        for path in sorted(new + waiting, key=lambda p: (_wants_vectors(p, now[p][1]) and server, p)) + sorted(short):
            if seconds is not None and time.monotonic() - began > seconds:
                done["more"] = True
                break
            try:
                text = (root / path).read_text(errors="replace")
            except OSError:
                continue
            every = pieces(text, least=1)
            if path in short:  # (an older index: its short passages added, its vectors kept as they are)
                with db:
                    for line, piece in every:
                        if len(piece) < LEAST:
                            db.execute("INSERT INTO chunks(path, line, text, vec) VALUES(?,?,?,NULL)", (path, line, piece))
                    db.execute("UPDATE files SET words=1 WHERE path=?", (path,))
                done["words"] += 1
                continue
            wanted = server and _wants_vectors(path, now[path][1])
            vectors_of: dict[int, bytes] = {}
            if wanted:
                long = [i for i, (_, piece) in enumerate(every) if len(piece) >= LEAST or _short_line(piece)]
                try:
                    for i in range(0, len(long), BATCH):
                        batch = long[i:i + BATCH]
                        texts = [f"{path}\n{_heading(every, j)}{every[j][1]}" for j in batch]
                        for at, vector in zip(batch, _batch(texts, size)):
                            vectors_of[at] = vector.tobytes()
                except Exception as e:  # noqa: BLE001  (its server went away: words now, vectors on a later refresh)
                    server, wanted, vectors_of = False, False, {}
                    done["vectors"] = f"later: {why_not(e)}"
            with db:  # a file's passages and its row land together: a stopped build never half-knows a file
                db.execute("DELETE FROM chunks WHERE path=?", (path,))
                for i, (line, piece) in enumerate(every):
                    db.execute("INSERT INTO chunks(path, line, text, vec) VALUES(?,?,?,?)",
                               (path, line, piece, vectors_of.get(i)))
                db.execute("INSERT OR REPLACE INTO files(path, mtime_ns, size, embedded, words) VALUES(?,?,?,?,1)",
                           (path, *now[path], int(wanted or not _wants_vectors(path, now[path][1]))))
            done["embedded"] += len(vectors_of)
            done["files"] += 1
        if not done.get("more") and server:
            try:
                done["short"] = _short_vectors(db, began, seconds)
                done.update(_refresh_said(db, began, seconds))
            except life.Unreadable:
                done["said"] = "unreadable"  # (nothing of it added or kept while the change list cannot be read)
            except Exception as e:  # noqa: BLE001  (keep the words, retry an interrupted embedding pass)
                if _damaged(e):
                    raise
                done["said"] = f"not now: {why_not(e)}"
                done["vectors"] = f"later: {why_not(e)}"
            if owner and "vectors" not in done and not done.get("more"):
                if owner != _server_id():
                    done["vectors"] = "later: the embedding server changed"
                else:
                    with db:
                        db.execute("INSERT OR REPLACE INTO meta VALUES('embedding_server', ?)", (owner,))
    return {**done, "seconds": round(time.monotonic() - began, 1)}


def _short_line(piece: str) -> bool:
    """A passage under LEAST with a line that is no heading ("# Food / - I do not eat olives."): searched by meaning
    too, with its note's heading beside it when it has none of its own (_heading); she is shown the passage itself."""
    return len(piece) < LEAST and any(line.strip() and not line.lstrip().startswith("#") for line in piece.split("\n"))


def _heading(every: list[tuple[int, str]], at: int) -> str:
    """The heading a short passage stands under, for its vector alone ("# Diet\n"); nothing for a long passage or one
    that holds its heading."""
    if len(every[at][1]) >= LEAST or every[at][1].lstrip().startswith("#"):
        return ""
    return next((piece.split("\n")[0] + "\n" for _, piece in reversed(every[:at]) if piece.lstrip().startswith("#")), "")


def _short_vectors(db: sqlite3.Connection, began: float, seconds: float | None) -> int:
    """An index from before short lines had vectors: theirs now, in the time left, each with its note's heading. Only
    rows with none; every vector there is kept, nothing is built again. A search's copy then reads it all again."""
    away = " ".join("AND c.path NOT LIKE ?" for _ in WORDS_ONLY)  # (a note searched by its words alone keeps none)
    rows = [(row, path, line, text) for row, path, line, text, size in db.execute(
        "SELECT c.id, c.path, c.line, c.text, f.size FROM chunks c JOIN files f ON f.path = c.path WHERE c.vec IS NULL "
        f"AND f.embedded=1 AND f.size <= ? AND length(c.text) < ? {away}",
        (MAX_FILE, LEAST, *(f"{folder}/%" for folder in WORDS_ONLY))).fetchall()
        if _wants_vectors(path, size) and _short_line(text)][:4000]
    added = 0
    for i in range(0, len(rows), BATCH):
        if seconds is not None and time.monotonic() - began > seconds:
            break
        batch = rows[i:i + BATCH]
        heads = [(db.execute("SELECT text FROM chunks WHERE path=? AND line<? AND ltrim(text) LIKE '#%' ORDER BY line DESC "
                             "LIMIT 1", (path, line)).fetchone() or [""])[0].split("\n")[0]
                 if not text.lstrip().startswith("#") else "" for _, path, line, text in batch]
        vectors = _batch([f"{path}\n{head}\n{text}" if head else f"{path}\n{text}"
                          for (_, path, _, text), head in zip(batch, heads)], _expected_size(db))
        with db:
            for (row, *_), vector in zip(batch, vectors):
                db.execute("UPDATE chunks SET vec=? WHERE id=? AND vec IS NULL", (vector.tobytes(), row))
            db.execute("INSERT OR REPLACE INTO meta VALUES('taken', COALESCE((SELECT value FROM meta WHERE key='taken'), 0) + 1)")
        added += len(batch)
    return added


def deep_words(words: str, seen: tuple[str, ...] = (), limit: int = 5) -> list[dict]:
    """Deep Memory's second look by words too (her recall's word search), as passages its helper reads: only what
    comes up by itself (never the folders found only when asked for), as the files stand now (forgets and corrections
    held), none it was shown already. Each with all its lines: they are bounded already (life.RECALL_LINE_ROOM and
    life.LABEL_ROOM each); cut at 900 in the file's order, the best of four lines, when last, fell out."""
    try:
        hits, _ = life.search_hits(words, files=limit, until=time.monotonic() + 0.85)
    except life.Unreadable:
        return []
    out, seen = [], frozenset(seen)
    for hit in hits:
        path = hit["path"]
        keys = [f"{path}:{n}" for n, _ in hit.get("lines") or []]
        if words_only(path) or not keys or not is_new({"path": path, "keys": keys}, seen):
            continue
        body = "\n".join(f"{line}" for _, line in hit["lines"])
        out.append({"path": path, "line": hit["lines"][0][0], "source": hit["source"], "keys": keys,
                    "text": f"({hit['source']}) {body}",
                    "score": 0.0, "by": "words"})
    return out


def _who(row: dict) -> str:
    """Who a message of the record is from, in plain words (a message heard nearby is never theirs)."""
    if row.get("heard"):
        return "heard nearby (maybe not said to you, maybe someone else's)"
    if row.get("notice"):
        return "a notice shown to them"
    if "own" in row:
        return "they said, or only passed on (forwarded or quoted: the lines that begin with >)"
    return {"user": "they said", "assistant": "you said", "worker": "a Worker's result"}.get(row.get("role"), "said")


def _said_text(row: dict, text: str) -> str:
    """A message's words as her search reads them: a Worker's result by its plain words (work_words)."""
    return work_words(text) if row.get("role") == "worker" else text.strip()


def _said_pieces(text: str) -> list[str]:
    """A message as the index cuts it: whole, or a long one in parts of about CHUNK characters (no least size: "I am
    in Elmsworth until Tuesday" is a fact too)."""
    if len(text) <= 2 * CHUNK:
        return [text] if text else []
    count = (len(text) + CHUNK - 1) // CHUNK
    width = (len(text) + count - 1) // count
    return [text[at:at + width] for at in range(0, len(text), width)]


_SAID: dict = {}  # (the record's messages as they stand now, and the record and change list they were read from)


def said_rows() -> dict[int, tuple[dict, str]]:
    """Every message of the record as every reader shows it now, by its row: (the message, its words as her search reads
    them). The change list applied (life.summary_input: what he asked to forget is gone, a correction first, and a
    change made on a summary's line carried onto the messages that summary stands for), a message left with nothing
    not there. Read again only when the record or the change list moved. Raises life.Unreadable."""
    from core import relationship
    life.in_force()  # (a list that cannot be read raises here, whatever was read before it)
    try:
        key = (relationship._record_key(relationship.LOG.stat()), life.revision(), str(relationship.LOG))
    except OSError:
        return {}
    if _SAID.get("key") != key:
        rows = life.summary_input([row for row in life.numbered() if row.get("role") in SAID_ROLES])
        _SAID.update(key=key, rows={row["row"]: (row, text) for row in rows if (text := _said_text(row, row["text"]))})
    return _SAID["rows"]


def searched() -> dict[int, tuple[dict, str]]:
    """The record's messages her search may find: said_rows (the change list applied) less withheld_rows. Raises
    life.Unreadable."""
    said = said_rows()
    withheld = withheld_rows() if said else frozenset()
    return {n: found for n, found in said.items() if n not in withheld} if withheld else said


def withheld_rows() -> frozenset[int]:
    """Once per pass (one recall, one turn's look: life.one_pass), as below; outside a pass, worked out each time."""
    return life._once(("memory", "withheld_rows"), _withheld_rows_now)


def _withheld_rows_now() -> frozenset[int]:
    """The rows of the record no reader carries, besides what the change list takes out: the stretch of a summary that
    is there and cannot be read (nobody can tell what a change carried from it: it fails closed). A summary whose file
    was changed or deleted withholds nothing: nothing typed tells his hand edit from her own night routine's rewrite of
    it, so the conversation's own messages stay hers (to take something out, he asks her to forget it). Kept while the
    summaries' files, her summary index, the record and the change list are as they were (a few milliseconds a turn).
    Raises life.Unreadable when it cannot be worked out (a folder or her index that cannot be read, an unreadable
    summary whose stretch is not known, the change list): then every caller carries nothing of the record."""
    root = life.life()
    if not root:
        return frozenset()
    from core import relationship
    life.in_force()  # (a list that cannot be read raises here, whatever was worked out before)
    try:
        record = relationship._record_key(relationship.LOG.stat()) if relationship.LOG.exists() else None
    except OSError as e:
        raise life.Unreadable(f"the conversation record cannot be read ({e.strerror or type(e).__name__})") from e
    state = _summaries_state(root)  # (read before the rows are worked out: a change meanwhile is seen next time)
    key = (state, record, life.revision(), str(relationship.LOG))
    if _HIDDEN.get("key") != key:
        if _HIDDEN.get("key") and _appended(_HIDDEN["key"], key, _HIDDEN.get("tail", b"")):
            _HIDDEN["key"], _HIDDEN["tail"] = key, _tail(relationship.LOG, record)
            return _HIDDEN["rows"]  # (only new messages since: none of them is in a summary that is there)
        _HIDDEN.update(key=None, rows=_hidden(root))
        _HIDDEN["key"], _HIDDEN["tail"] = key, _tail(relationship.LOG, record)
    return _HIDDEN["rows"]


def _tail(log: Path, record) -> bytes:
    """The record's last bytes as they were when withheld_rows was worked out (what an append keeps as it was)."""
    if not record:
        return b""
    try:
        with log.open("rb") as f:
            f.seek(max(0, record[4] - 256))
            return f.read(min(256, record[4]))
    except OSError:
        return b""


def _appended(old: tuple, new: tuple, tail: bytes) -> bool:
    """Whether the record only grew since `old` (the record is only ever appended to: core/relationship.append): the
    same summaries, change list and file, longer, its earlier last bytes where they were. Then the rows withheld are the
    same (before, every new message made each recall read every summary again, about 0.4 s on 3,200 of them)."""
    (state, record, revision, log), (state2, record2, revision2, log2) = old, new
    if state != state2 or revision != revision2 or log != log2 or not record or not record2 or not tail:
        return False
    if record[:2] != record2[:2] or record2[4] < record[4]:
        return False
    return _tail(Path(log2), record) == tail


_HIDDEN: dict = {}  # (withheld_rows, and the state it was worked out from)


# The summary writer's own file while it writes (core/life._publish: f".{target.name}.{os.getpid()}.part", then renamed
# into place): never a summary, and gone a moment later.
WRITING = re.compile(r"\..+\.\d+\.part")
SCAN_TRIES = 3  # looks at the summaries' folders, at most, while entries vanish under them (a writer renaming its file)


def _summaries_state(root: Path) -> tuple:
    """What the stretches withheld depend on besides the record and the change list: every file under
    Memory/Conversations and her summary index, by place, identity, mode, size and times (an edit, a deletion, a new
    summary or a permission changes it). One stat each, a few milliseconds for a thousand. An entry gone between the
    listing and its stat is not unreadable: it is not there, and the folders are looked at again (SCAN_TRIES); a
    writer's own file in the making (WRITING) is passed over. Raises life.Unreadable when one that is there cannot be
    looked at, or when the folders still change under it after SCAN_TRIES looks."""
    def fail(error: OSError) -> None:
        raise error
    top = root / "Memory" / "Conversations"
    for _ in range(SCAN_TRIES):
        try:
            state, vanished = [], False
            for folder, _, files in os.walk(top, onerror=fail) if os.path.lexists(top) else ():
                for name in files:
                    if WRITING.fullmatch(name):
                        continue
                    try:
                        st = os.stat(os.path.join(folder, name))
                    except FileNotFoundError:
                        vanished = True  # (renamed or removed since the listing: not there)
                        continue
                    state.append((folder, name, st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns, st.st_ctime_ns))
            index = life._summary_index_path(root / "Memory")
            st = index.stat() if index.exists() else None
        except FileNotFoundError:
            continue  # (a folder gone since the walk listed it: look again)
        except OSError as e:
            raise life.Unreadable(f"her conversation summaries cannot be looked at ({e.strerror or type(e).__name__})") \
                from e
        if not vanished:
            return (str(root), tuple(state), st and (st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns, st.st_ctime_ns))
    raise life.Unreadable("her conversation summaries kept changing while they were looked at")


def _indexed_rows(path: Path, rel: str) -> frozenset[int]:
    """The rows a summary of hers stood for, by her own index alone (its file need not open). Raises life.Unreadable
    when there is no such identity."""
    entry = life._read_summary_index(life._summary_index_path(path)).get(rel)
    versions = life._her_versions(entry)
    try:
        return frozenset(ref["row"] for ref in json.loads(versions[-1]["row digests"])
                         if isinstance(ref, dict) and ref.get("row"))
    except (IndexError, KeyError, TypeError, ValueError) as e:
        raise life.Unreadable("a conversation summary cannot be read and its messages are not known") from e


def _hidden(root: Path) -> frozenset[int]:
    """withheld_rows, worked out once per pass: the stretch of every summary that is there and cannot be read (by its
    record rows, else by her index; raises when neither knows them)."""
    hidden: set[int] = set()
    with life.one_pass():
        index = life._summary_index_path(root / "Memory")
        if index.exists():
            life._read_summary_index(index)  # (her index that cannot be read: an unreadable summary's stretch unknown)
        for path in life._summaries():
            rel = str(path.relative_to(root))
            held = life.source(rel, root)
            if held.get("superseded") or not os.path.lexists(path):
                continue  # (written again since, or gone since the listing: it withholds nothing)
            if not os.access(path, os.R_OK):  # (a file that cannot be opened: its stretch by her index, or raises)
                hidden |= _indexed_rows(path, rel)
            elif held.get("unreadable"):
                rows = life._stood(rel)[1]
                if not rows:
                    try:
                        rows = _indexed_rows(path, rel)
                    except life.Unreadable:
                        rows = frozenset()  # (readable, and no message of the record found for it: none to withhold)
                hidden |= rows
    return frozenset(hidden)


def said_now() -> dict[int, tuple[dict, list[str]]]:
    """The record's messages the index may hold (searched: never a withheld one), each with its pieces. Raises
    life.Unreadable."""
    return {n: (row, _said_pieces(text)) for n, (row, text) in searched().items()}


def retire_messages(refs) -> bool:
    """Remove old words and vectors now, including when no embedding service is running."""
    if not refs or not INDEX.exists():
        return True
    try:
        with closing(sqlite3.connect(f"file:{INDEX}?mode=rw", uri=True, timeout=.25)) as db, db:
            db.executemany("DELETE FROM chunks WHERE path=? AND line=?", ((SAID, r["row"]) for r in refs))
        return True
    except sqlite3.Error:
        return False  # life._retry_copies retries this change


def _refresh_said(db: sqlite3.Connection, began: float, seconds: float | None) -> dict:
    """The record's messages in the index as they stand now: a message forgotten or changed since leaves it at once,
    then the ones not in it yet are embedded, newest first, until `seconds` (the next refresh or top-up goes on). A
    message already there as it stands is never embedded again."""
    revision = life.revision()
    want, had, missing = said_now(), {}, set()
    for line, text, absent in db.execute("SELECT line, text, vec IS NULL FROM chunks WHERE path=? ORDER BY id", (SAID,)):
        had.setdefault(line, []).append(text)
        if absent:
            missing.add(line)
    gone = [n for n in had if n not in want or had[n] != want[n][1]]
    with db:
        for n in gone:
            db.execute("DELETE FROM chunks WHERE path=? AND line=?", (SAID, n))
    todo = [n for n in sorted(want, reverse=True) if n in gone or n not in had or n in missing]
    done = {"said": 0, "dropped": len(gone)}
    for at in range(0, len(todo), BATCH):
        if seconds is not None and time.monotonic() - began > seconds:
            done["more"] = True
            break
        parts = [(n, piece) for n in todo[at:at + BATCH] for piece in want[n][1]]
        vectors = _batch([f"{_who(want[n][0])}\n{piece}" for n, piece in parts], _expected_size(db), timeout=30.0)
        with db:  # A forget during embedding must win even if it already cleared the index.
            db.execute("BEGIN IMMEDIATE")
            if revision != life.revision():
                return {**done, "more": True}
            for n in missing.intersection(todo[at:at + BATCH]):
                db.execute("DELETE FROM chunks WHERE path=? AND line=?", (SAID, n))
            for (n, piece), vector in zip(parts, vectors):
                db.execute("INSERT INTO chunks(path, line, text, vec) VALUES(?,?,?,?)", (SAID, n, piece, vector.tobytes()))
        done["said"] += len(parts)
    return done


_topping = threading.Lock()
_topped: tuple | None = None  # (the record and its changes as the last whole top-up left them)


def top_up() -> None:
    """The record's newest messages into the index, in the background, one top-up at a time and never waited for (a
    turn's search uses what is there, and says what is not). Only into an index that exists (refresh builds it), and
    only when the record or its changes moved since the last one ended whole."""
    global _topped
    if not life.life() or not (INDEX.exists() or _owed()):
        return
    fresh_words()
    if os.environ.get("MEMORY_EMBED") == "off" or _owed():  # (one made again takes the record in itself, at its end)
        return
    try:
        from core import relationship
        key = (relationship._record_key(relationship.LOG.stat()), life.revision())
    except OSError:
        return
    if key == _topped or not _topping.acquire(blocking=False):
        return

    def run() -> None:
        global _topped
        try:
            with closed_file(INDEX.with_suffix(".lock"), "w") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)  # (a refresh running: it does this too)
                db = sqlite3.connect(f"file:{INDEX}?mode=rw", uri=True, timeout=5)
                try:
                    if (db.execute("SELECT value FROM meta WHERE key='model'").fetchone() or [""])[0] == EMBED_MODEL:
                        if not _refresh_said(db, time.monotonic(), SAID_TOP_UP).get("more"):
                            _topped = key
                finally:
                    db.close()
        except Exception as e:  # noqa: BLE001  (no server, no index, busy: the next turn tries again)
            _to_make_again(e)
            logging.getLogger("viventium.memory").info("the record's top-up gave way: %s", type(e).__name__)
        finally:
            _topping.release()
    threading.Thread(target=run, name="memory-said", daemon=True).start()


_fresh: dict = {"run": None}


def fresh_words() -> None:
    """New and changed notes into her search by words, at most every FRESH seconds: a refresh of words alone in a
    process of its own, at low priority, never waited for (a walk of a large Life in her own process would take turns
    from her). The embedding of what changed waits for the next whole refresh: this one, while it is made again."""
    if os.environ.get("MEMORY_FRESH") == "off" or (_fresh["run"] is not None and _fresh["run"].poll() is None):
        return
    try:  # (every refresh marks its start: FRESHED)
        if time.time() - INDEX.with_suffix(".fresh").stat().st_mtime < FRESH:
            return
    except OSError:
        pass  # (no refresh marked yet: one now)
    whole = _owed() and os.environ.get("MEMORY_EMBED") != "off"
    try:
        _fresh["run"] = subprocess.Popen(
            [os.sys.executable, "-m", "core.memory", "refresh", *([] if whole else ["--words"])], cwd=str(Path(__file__).resolve().parents[1]),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            preexec_fn=lambda: os.nice(10))
    except OSError as e:
        logging.getLogger("viventium.memory").info("the quick refresh of her words could not start: %s", e)


def _fold(text: str) -> str:
    """Text as her search by words compares it: lower case, accents and marks taken off (as unicode61 with
    remove_diacritics reads it), so a line found by the index is found again in its file."""
    if text.isascii():  # (most lines: nothing to take off; the long way spent most of a word search's time)
        return text.lower()
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))


def word_pattern(words: list[str]) -> re.Pattern:
    """Where any of these words starts a word in folded text ("book" finds "booking"; "e-bike" finds "e-bike")."""
    return re.compile(r"(?<!\w)(" + "|".join(life.word_regex(_fold(w)) for w in words) + ")")


def _match(words: list[str]) -> str:
    """An FTS5 query for any of these words, each a quoted phrase matched as a prefix (a hyphen, a quote or a word
    FTS5 keeps for itself is never read as its syntax: Hermes Agent's _sanitize_fts5_query, MIT)."""
    return " OR ".join('"' + w.replace('"', '""') + ('"' if life.whole_word(w) else '"*') for w in words if w.strip())


def word_rows(words: list[str], within: tuple[str, ...] = (), wait: float = 1.0, beside: tuple[str, ...] = ()) -> list[tuple] | None:
    """The passages of her index holding any of these words, best first by BM25: (path, line, text, the file's time),
    at most WORD_ROWS, never a message of the record (said_words reads those as they stand). `within`: only below
    those Life folders. `beside`: only those that hold one of these words too. None when the index has no words of this
    Life yet, or not all of them (the caller searches the files themselves)."""
    root = life.life()
    if not root or not words or not INDEX.exists() or _owed() == "all":
        return None
    try:
        db = sqlite3.connect(f"file:{INDEX}?mode=ro", uri=True, timeout=max(0.05, wait))
    except sqlite3.Error:
        return None
    try:
        meta = dict(db.execute("SELECT key, value FROM meta WHERE key IN ('life', 'text')").fetchall())
        if meta.get("life") != str(root) or meta.get("text") != TEXT_FORM:
            return None
        where, args = "", [f"({_match(words)}) AND ({_match(beside)})" if beside else _match(words)]
        if within:
            where = " AND (" + " OR ".join("substr(c.path, 1, ?) = ?" for _ in within) + ")"
            for folder in within:
                prefix = folder.rstrip("/") + "/"
                args += [len(prefix), prefix]
        rows = db.execute(
            "SELECT c.path, c.line, c.text, COALESCE(f.mtime_ns, 0) FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.rowid "
            f"LEFT JOIN files f ON f.path = c.path WHERE chunks_fts MATCH ? AND c.path != ?{where} ORDER BY rank LIMIT ?",
            [args[0], SAID, *args[1:], WORD_ROWS]).fetchall()
        return rows
    except sqlite3.Error as e:  # (no table yet, busy past its wait, a query it cannot read: the files themselves)
        _to_make_again(e)
        logging.getLogger("viventium.memory").info("her search by words fell back to the files: %s", e)
        return None
    finally:
        db.close()


_index_lock = threading.Lock()  # (one load at a time: a search that comes while one runs waits for it, never a second)


def warm() -> None:
    """Her start: the index loaded in the background, so her first search finds it ready. Nothing waits for it; a
    search that comes while it loads waits for that load (_index_lock), never starts a second one."""
    if life.life() and os.environ.get("MEMORY_EMBED") != "off":
        _pool.submit(_warm)


def _warm() -> None:
    try:
        _index()
    except Exception as e:  # (a search later says what is wrong, in its own words; the start never fails on it)
        logging.getLogger("viventium.memory").info("the index was not loaded at the start: %s", type(e).__name__)


def _index() -> tuple[np.ndarray, list[tuple[str, int, str]]]:
    """The whole index in memory (a few thousand passages), reloaded when a refresh has changed it. A damaged one holds
    nothing until it is made again whole: half of it would answer "there is nothing"."""
    with _index_lock:
        try:
            if not _owed():
                return _index_now()
        except sqlite3.DatabaseError as e:
            if not _to_make_again(e):
                raise
        return np.zeros((0, 1), dtype=np.float32), []


def _index_now() -> tuple[np.ndarray, list[tuple[str, int, str]]]:
    global _loaded
    root = life.life()
    try:
        there = INDEX.stat()
        stamp = (there.st_mtime_ns, there.st_ino, str(root), EMBED_MODEL, CHUNKER)  # (another file: read whole, never added to)
    except OSError:
        return np.zeros((0, 1), dtype=np.float32), []
    if not root:  # no Life folder: no memory (a test without one never reads an index built from a real one)
        return np.zeros((0, 1), dtype=np.float32), []
    if _loaded is None or _loaded[0] != stamp:
        db = _open()
        mine = (db.execute("SELECT value FROM meta WHERE key='life'").fetchone() or [""])[0] == str(root) and (
            db.execute("SELECT value FROM meta WHERE key='chunker'").fetchone() or [""])[0] == CHUNKER
        mine = mine and (db.execute("SELECT value FROM meta WHERE key='model'").fetchone() or [""])[0] == EMBED_MODEL
        width = _expected_size(db)
        taken = (db.execute("SELECT value FROM meta WHERE key='taken'").fetchone() or ["0"])[0]
        # Only what was added since, when nothing was taken out (a top-up adds the record's newest messages every few
        # turns: the whole index read again each time took longer than a turn's wait). How far it was read is the
        # newest id among the rows read, never a max(id) read apart from them: a top-up committing between the two
        # reads listed its passages twice on the next reload
        kept = _loaded if _loaded is not None and _loaded[0][1:] == stamp[1:] and _loaded[2] and _loaded[3] == taken else None
        if not mine or (kept and width and kept[1].shape[1] * kept[1].itemsize != width):
            kept = None
        since = kept[4] if kept else 0
        rows = db.execute("SELECT id, path, line, text, vec FROM chunks WHERE id > ? AND vec IS NOT NULL",
                          (since,)).fetchall() if mine else []  # (a passage found by words alone has no vector)
        db.close()
        if rows:
            if not width and kept:
                width = kept[1].shape[1] * kept[1].itemsize
            if not width and isinstance(rows[0][4], bytes):
                width = len(rows[0][4])
            if not width or width % 4 or any(not isinstance(r[4], bytes) or len(r[4]) != width for r in rows):
                return np.zeros((0, 1), dtype=np.float32), []
        matrix = np.frombuffer(b"".join(r[4] for r in rows), dtype=np.float32).reshape(len(rows), -1) if rows \
            else np.zeros((0, 1), dtype=np.float32)
        listed = [(r[1], r[2], r[3]) for r in rows]
        if since:
            matrix, listed = (np.vstack([kept[1], matrix]) if rows else kept[1]), kept[2] + listed
        _loaded = (stamp, matrix, listed, taken, max([since] + [r[0] for r in rows]))
    return _loaded[1], _loaded[2]


class Near(list):
    """What a search by meaning found, best first, and whether it could search at all: `answered` False means it could
    not (`why` says why, in words), so an empty result is never read as "nothing there". Each call has its own: two
    searches at once never share a reason."""

    def __init__(self, hits=(), answered: bool = True, why: str = ""):
        super().__init__(hits)
        self.answered, self.why = answered, why
        self.said, self.unsaid = [], 0  # (the record's messages, when asked for: nearest)


def answered(found) -> bool:
    """Whether a search's result came from a search that ran (a plain list, as before: yes)."""
    return getattr(found, "answered", True)


def why_not(e: BaseException) -> str:
    """Why the embedding server gave no vectors, in words: too slow, refused, or not there."""
    reason = getattr(e, "reason", e)
    if isinstance(e, urllib.error.HTTPError):
        return f"its model refused the request ({e.code})"
    if isinstance(reason, (socket.timeout, TimeoutError)) or isinstance(e, (socket.timeout, TimeoutError)):
        return "it did not answer in time"
    return "its model is not running"


def windows(text: str) -> list[str]:
    """A query as the search by meaning reads it: whole when it fits, else in parts of about QUERY characters cut at a
    line or a sentence, each searched: the end of a long dictation, where a constraint often is, as much as its start."""
    rest, out = text.strip(), []
    while len(rest) > QUERY:
        cut = max(rest.rfind("\n", 0, QUERY), rest.rfind(". ", 0, QUERY))
        cut = cut + 1 if cut > QUERY // 2 else QUERY
        out.append(rest[:cut].strip())
        rest = rest[cut:].strip()
    return out + ([rest] if rest else [])


def nearest(query: str | list[str], k: int = 6, under: tuple[str, ...] = (), timeout: float = 5.0,
            spans: bool = False, said: tuple | None = None) -> Near:
    """The passages closest in meaning to `query` (all of it: a long one in parts, each passage scored by the part it
    is closest to; a list: each of its texts so, the closest of all of them scoring a passage): (how alike 0..1, file, line, text), best first, each as it stands now (core/life.current, by the
    passages a change names; a conversation forgotten whole is not searched). `under` keeps it to files below those
    Life folders. spans: each with the last line of the file it runs to, too (a look offers the passage by its own
    lines, never its first line alone). Empty and not answered (Near) when there is no index or the embedding server did not answer, with why. One pass: the change list, her index and each summary read once for all of it (before,
    with line forgets carried, every passage had read them again, and the search took seconds).
    said: (how many, below which row; 0 for all[, rows never found, rows weighed SEEN less]) the messages of her
    conversation record closest to it too (_said_near), from the
    same query, in `.said`: (how alike, SAID, row, the piece found), each message once and as it stands now; `.unsaid`
    counts the messages the index does not hold yet (the result is not whole)."""
    with life.one_pass():
        found = _nearest(query, k, under, timeout, said)
    if spans:
        return found
    out = Near([hit[:4] for hit in found], found.answered, found.why)
    out.said, out.unsaid = found.said, found.unsaid
    return out


def _nearest(query: str | list[str], k: int, under: tuple[str, ...], timeout: float,
             said: tuple | None = None) -> Near:
    if os.environ.get("MEMORY_EMBED") == "off":
        return Near(answered=False)
    matrix, rows = _index()
    if not rows:
        return Near(answered=False, why=("its index is being built again" if _owed() or INDEX.exists() and _stale() else
                                         "no index yet") if life.life() else "")
    parts = list(dict.fromkeys(part for text in ([query] if isinstance(query, str) else query) for part in windows(text)))
    if not parts:
        return Near()
    try:
        asked = np.concatenate([_batch([ASK + part for part in parts[i:i + BATCH]], 0, timeout=timeout)
                                for i in range(0, len(parts), BATCH)])
    except Exception as e:  # noqa: BLE001 (the server did not answer: said, and the word match still answers)
        return Near(answered=False, why=why_not(e))
    if asked.shape[1] != matrix.shape[1]:
        return Near(answered=False, why="its index was built by another model")
    scores = (matrix @ asked.T).max(axis=1)
    in_record = np.array([path == SAID for path, _, _ in rows])
    found_said, unsaid = _said_near(scores, in_record, rows, *said) if said else ([], 0)
    scores = np.where(in_record, -1.0, scores)  # (a Life search never gives a message's place to one)
    if under:
        scores = np.where([path.startswith(tuple(u.rstrip("/") + "/" for u in under)) for path, _, _ in rows], scores, -1.0)
    changes, out = life.in_force(), []  # (Unreadable: the caller says it, nothing is shown)
    gone = life.skipped(changes)
    for i in np.argsort(-scores)[:k * 3 if changes else k]:
        if scores[i] <= 0:
            break
        path, line, text = rows[i]
        if path in gone:
            continue
        found = _passage_span(path, line, text)  # (read again from the file: numbered as it is, never a stale copy)
        if found is None:
            continue
        now, line, end = found
        if changes:
            now = life.current(now, 0.0, changes, path, first=line)
            if not now.strip():
                continue
        out.append((float(scores[i]), path, line, now, end))
        if len(out) == k:
            break
    found = Near(out)
    found.said, found.unsaid = found_said, unsaid
    return found


def _said_near(scores: np.ndarray, in_record: np.ndarray, rows: list, k: int, below: int,
               skip: frozenset[int] = frozenset(), last: frozenset[int] = frozenset()) -> tuple[list, int]:
    """The record's messages closest to the query (its scores), below row `below` (0: all), each once and only while
    its index piece is still one of its pieces as it stands now (a message forgotten or changed since its top-up is
    not found until it is embedded again): best first, each weighed by how long before the question it was said
    (OLDER), alike ones (CLOSE) his and Workers' first, then the newest. And
    how many messages the index does not hold as they stand now (not yet in it, or changed since). Never the rows in
    `skip`; the rows in `last` (what her conversation carries) weigh SEEN less."""
    said, cache = searched(), {}  # (Unreadable: the caller says it)

    def now(n: int) -> tuple[dict | None, list[str]]:
        if n not in cache:
            row, text = said.get(n, (None, ""))
            cache[n] = (row, _said_pieces(text))
        return cache[n]
    held: dict[int, list[str]] = {}
    for i in np.flatnonzero(in_record):
        held.setdefault(rows[i][1], []).append(rows[i][2])
    unsaid = sum(1 for n, (_, text) in said.items() if (not below or n < below) and held.get(n) != (
        [text] if len(text) <= 2 * CHUNK else _said_pieces(text)))
    # When it was asked: the record's newest message (the user's words this turn are in it). A message weighs less the longer
    # before that it was said (OLDER), so the user's own words of an hour before outrank a near copy of a talk from ten days
    # back: typed time, never what the words say. Its date goes with it (said_block), for her mind to judge.
    asked = max((_when(row) or 0.0 for row, _ in said.values()), default=0.0)

    def weight(n: int, score: float) -> float:
        when = _when(now(n)[0] or {}) or asked  # (a message with no readable time: no age weight)
        return score - OLDER * float(np.log1p(max(0.0, asked - when) / 86400)) - (SEEN if n in last else 0.0)
    best: dict[int, tuple[float, str, float]] = {}
    keep = in_record & (scores > 0)
    if below:
        keep &= np.array([line < below for _, line, _ in rows])
    if skip:  # (before the shortlist: a long message skipped never fills it with its own pieces)
        keep &= np.array([line not in skip for _, line, _ in rows])
    places = np.flatnonzero(keep)
    for i in places[np.argsort(-scores[places])][:k * 16]:  # (wide: a newer find may stand far down by meaning alone)
        n, piece = rows[i][1], rows[i][2]
        if n in best or n in skip or piece not in now(n)[1]:
            continue
        best[n] = (float(scores[i]), piece, weight(n, float(scores[i])))
    ranked, rest = [], sorted(best.items(), key=lambda kv: -kv[1][2])
    while rest:  # (the finds within CLOSE of the best one left, as one band)
        band = [kv for kv in rest if rest[0][1][2] - kv[1][2] <= CLOSE]
        rest = rest[len(band):]
        ranked += sorted(band, key=lambda kv: (_later(now(kv[0])[0]), -kv[0]))
    return [(score, SAID, n, piece) for n, (score, piece, _) in ranked[:k]], unsaid


def _when(row: dict) -> float | None:
    """A message's time, or None when it has none that reads as one."""
    try:
        return float(row.get("t"))
    except (TypeError, ValueError):
        return None


def _later(row: dict) -> int:
    """Where a message goes among alike finds: his own words and Workers' results first, her words and words only heard
    nearby after (her reply is not evidence about him)."""
    return 1 if row.get("role") == "assistant" or row.get("heard") else 0


def _passage_now(path: str, line: int, text: str) -> tuple[str, int] | None:
    """An indexed passage as its file holds it now, at the line it was indexed at (the index's own cut numbers it
    exactly: CHUNKER), as many lines as it was embedded with. None when the file no longer has it there (edited since:
    the next refresh embeds it again) or is gone; never a guess at where it moved."""
    found = _passage_span(path, line, text)
    return found[:2] if found else None


def _passage_span(path: str, line: int, text: str) -> tuple[str, int, int] | None:
    """_passage_now, with the last line of the file the passage runs to."""
    if life.source(path).get("unreadable"):
        return None
    lines = life._file_lines(path)
    if lines is None or not 0 < line <= len(lines):
        return None
    passage = text.strip().split("\n")
    if len(lines[line - 1]) > 2 * CHUNK:
        # The line may have many indexed pieces. Match the exact piece and retain
        # that bound when it is recalled; never expand it back to the whole line.
        return (text, line, line) if any(piece == text for _, piece in pieces(lines[line - 1])) else None
    if lines[line - 1].strip() != passage[0].strip():
        return None
    end = min(line - 1 + len(passage), len(lines))
    last = end
    while last >= line and not lines[last - 1].strip():
        last -= 1
    # A chunk can end on a heading while its body starts in the next chunk. Bring the same
    # section context as word search, before nearest() applies changes to the original lines.
    if context := life.heading_context(lines, last):
        end = max(end, context[-1][0])
    return "\n".join(lines[line - 1:end]), line, end


def _stale() -> bool:
    """Whether the index on disk was cut another way (CHUNKER), or is damaged, and is waiting to be built again."""
    try:
        db = _open()
        try:
            return (db.execute("SELECT value FROM meta WHERE key='chunker'").fetchone() or [""])[0] != CHUNKER
        finally:
            db.close()
    except sqlite3.Error as e:
        return _damaged(e)


def answers(path: str, shown_from: int = 0, shown_to: int = -1, room: int = ANSWER_ROOM,
            changes: list[dict] | None = None) -> str:
    """What came of the conversation a find is in, beside the passage that matched: a summary's answering parts
    (life.answer_lines: what was decided, promised and found in it) outside the lines already shown (shown_from to
    shown_to), as whole lines within room; "" for any other file, or when nothing more answers. The passage that
    matches a request is often its Goals: the places found were under the parts that answer."""
    lines = [(n, text) for n, text in life.answer_lines(path, changes) if not shown_from <= n <= shown_to]
    return life.whole_lines("\n".join(text for _, text in lines), room) if lines and room > 0 else ""


def shown(path: str, line: int, text: str, room: int) -> str:
    """A passage found by meaning as she is shown it: the section it starts under (heard nearby is never shown as his),
    then its lines within `room`, each correction and mark whole (core/life.whole_lines)."""
    if room <= 0:
        return ""
    head = life.section_at(life._file_lines(path) or [], line, path)
    rendered = life.labelled(life.whole_lines(text, room), head, room)
    return rendered if len(rendered) <= room else ""


NOTE_WAIT = float(os.environ.get("MEMORY_NOTE_WAIT", "3"))  # s: the whole per-turn note, at most (then none)
_turns = ThreadPoolExecutor(max_workers=2, thread_name_prefix="memory-turn")  # (its own: never behind deep work)


def per_turn(text: str, limit_chars: int = 700, below: int | None = None) -> tuple[str, list[str]]:
    """This turn's memory note and what of Life it showed, by line (passage_keys): the word match
    (core/life.related_hits) and the nearest passage by meaning from the same folders, in the space the word match had
    alone, each saying where it comes from. Her turn waits TURN_WAIT for the meaning search (LATE_WAIT behind a late
    one); if it has not answered by then the turn goes on with words only (the request itself finishes: never hung up at her wait), and the log says why.
    The whole note gets NOTE_WAIT: her reply never waits on it longer (nothing on her reply path
    waits unbounded); without it she answers from the conversation, and recall is still hers to call.
    It looks in her conversation record too, by words and by meaning: the messages before row `below`, the first one her
    conversation carries (None: as a new one carries it, relationship.carried_from), the newest first."""
    if limit_chars <= 0:
        return "", []
    work = _turns.submit(_per_turn, text, limit_chars, below)
    try:
        return work.result(timeout=NOTE_WAIT)
    except Exception:  # noqa: BLE001  (late, or failed: no note this turn, never a wait)
        logging.getLogger("viventium.memory").warning("the per-turn memory note gave way after %.1f s", NOTE_WAIT)
        return "", []


@life.one_pass()  # (the change list and each summary read once for all of it, not once for each part)
def _per_turn(text: str, limit_chars: int, below: int | None = None) -> tuple[str, list[str]]:
    global _newest
    began, wait = time.monotonic(), LATE_WAIT if 0 <= time.time() - _late < LATE_FOR else TURN_WAIT
    _newest = mine = object()

    def late(so: bool) -> None:
        global _late
        if mine is _newest:
            _late = time.time() if so else 0.0
    if below is None:
        from core import relationship
        try:
            below = relationship.carried_from()
        except OSError:
            below = 0
    below = below or 1  # (nothing carried: every message is older; none at all: nothing of the record)
    try:  # (lines only heard nearby are never in the note: they never take its places among the finds by meaning)
        heard = frozenset(n for n, (row, _) in said_rows().items() if row.get("heard"))
    except life.Unreadable:
        heard = frozenset()
    meaning = _pool.submit(nearest, text, 3, life.SEARCH_DIRS, TURN_ASK, False,
                           (3, below, heard) if below > 1 else None)
    # The record's newest messages, for the turns after this one, never waited for: once this search is done (answered,
    # failed, or late and finished), so it has her embedding server to itself: a batch sent
    # beside it holds the answer back.
    meaning.add_done_callback(lambda _: late(time.monotonic() - began > TURN_WAIT))
    meaning.add_done_callback(lambda _: top_up())
    try:
        words = life.related_hits(text)
        said = said_words(text, below, least=2, most=3) if below > 1 else []
    except life.Unreadable as e:
        return life.UNREADABLE_NOTE.format(why=e)[:limit_chars], []
    try:
        found = meaning.result(timeout=max(wait - (time.monotonic() - began), 0.01))
    except Exception as e:  # noqa: BLE001 (late, or Life unreadable: words only this turn)
        if not meaning.done():  # (still out: the next turn may come before it does)
            late(True)
        found = Near(answered=False, why=f"it did not answer within {wait:g} s" if isinstance(e, TimeoutError)
                     else f"it failed ({type(e).__name__})")
    if not answered(found) and found.why:
        logging.getLogger("viventium.memory").info("the per-turn search by meaning gave nothing: %s", found.why)
    near = [hit for hit in found if hit[0] >= NEAR and hit[1] not in {path for path, _ in words[:2]}]
    # (never a message only heard nearby: unasked, words that may be someone else's are not brought up; recall shows
    # them, marked as heard)
    try:
        own = {n for n, (row, _) in said_rows().items() if not row.get("heard")}
    except life.Unreadable:
        own = set()
    said = [hit for hit in said if hit[1] in own][:1]
    near_said = [hit for hit in getattr(found, "said", []) if hit[0] >= NEAR and hit[2] in own]
    # Two places: the best word match; the nearest by meaning, a Life passage or a message of the record, whichever is
    # closer; then a message holding its words; then the second word match.
    places = [("file", *words[0])] if words else []
    if near or near_said:
        closer = near and (not near_said or near[0][0] >= near_said[0][0])
        places.append(("near", near[0]) if closer else ("said", near_said[0][2], near_said[0][3]))
    places += [("said", n, "") for _, n, _ in said if n not in {p[1] for p in places if p[0] == "said"}] + \
        [("file", *hit) for hit in words[1:2]]
    places = places[:2]
    room = limit_chars if len(places) == 1 else max(0, (limit_chars - 2) // 2)
    blocks, named = [], []
    for kind, *place in places:
        if kind == "said":
            block = said_block(place[0], room, ref=False, heard=False, words=text, piece=place[1], below=below)
        elif kind == "near":
            score, path, line, passage = place[0]
            block = life.note_block(path, body := shown(path, line, passage, room), room)
        else:
            block = life.note_block(place[0], place[1], room)
        # (never past its size, whatever a correction or a long passage holds: a place that does not fit is left out)
        if block and len("\n\n".join([*blocks, block])) <= limit_chars:
            blocks.append(block)
            if kind == "file":  # (what of Life it showed, by line: its lines begin with their number)
                named += [f"{place[0]}:{m[1]}" for m in re.finditer(r"(?m)^(\d+):", block)]
            elif kind == "near":
                named += passage_keys(path, line, passage, body)
    return "\n\n".join(blocks), named


def said_words(text: life.Query, below: int = 0, least: int = 1, most: int = 3, skip=(), last=(), among=None) -> list[tuple[int, int, str]]:
    """The messages of her conversation record that hold the most of these words (life._keywords), as they stand now
    (a word a forget took out is not found), before row `below` (0: all), never the rows in `skip` (his words this
    turn): (how many of the words, row, its words), at least `least` of them, the most first, then his words and
    Workers' results, then the newest; among as many words, the rows in `last` (what her conversation carries in full)
    after the others. A word is found at the start of a word ("book" finds "booking")."""
    words = life._keywords(text)
    if len(words) < least:
        return []
    pattern = re.compile(r"(?<!\w)(" + "|".join(map(life.word_regex, words)) + ")", re.IGNORECASE)
    exact = life._exact(text)
    said, found = searched(), []
    if among is not None:
        said = {n: said[n] for n in among if n in said}
    for n, (row, text) in said.items():
        if (below and n >= below) or n in skip:
            continue
        if len(held := {m.lower() for m in pattern.findall(text)}) >= least:
            found.append((held, (n in last, _later(row), -n), (len(held), n, text)))
    return life._ranked(found, exact)[:most]


def said_block(n: int, room: int, ref: bool = True, heard: bool = True, words: life.Query = "", piece: str = "",
               below: int = 0, skip: set[int] | frozenset[int] = frozenset()) -> str:
    """One message of the record as she is shown it, never longer than `room`: who said it, where and when, its words as
    they stand now (a long one around what was found: `piece`, the part found by meaning, else the first of `words`;
    its correction first, whole), then the messages just before and after it in the same conversation (shorter), so it
    can be understood. ref: with its reference (row:<n>:<digest>), for a change to name it. heard: False, no message
    only heard nearby around it (the per-turn note, unasked). below: no message around it from row `below` on (what
    she already carries). skip: omit those rows from the surrounding messages too. "" when it is gone or does not fit."""
    import datetime as dt
    said = searched()
    if n not in said:
        return ""
    row, text = said[n]

    def where(item: dict) -> str:
        place = {"telegram": " on Telegram", "typed": " in the chat", "call": " on a call"}.get(item.get("channel"), "")
        try:
            when = f", {dt.datetime.fromtimestamp(float(item.get('t'))):%-d %b %Y %H:%M}"
        except (TypeError, ValueError, OverflowError, OSError):
            when = ""  # (a time that cannot be read: said without one)
        return f"{_who(item)}{place}{when}"
    mark = f" (row:{n}:{row['digest']})" if ref else ""
    head = f"From the conversation{mark}, {where(row)}:\n"
    around, more = {}, []
    for distance in range(1, 13):
        for m, side in ((n - distance, "Just before it"), (n + distance, "Just after it")):
            if (below and m >= below) or m in skip or m not in said:
                continue
            other, words_there = said[m]
            if other.get("call_id") != row.get("call_id") or (not heard and other.get("heard")):
                continue
            line = f"{_who(other)}: {' '.join(words_there.split())}"
            if side in around:
                more.append((side, line))
            else:
                around[side] = f"{side}, {line}"
    each = min(240, max(0, (room - len(head)) // 4))
    around = {side: life.cut(line, each) for side, line in around.items()} if each >= 60 else {}
    left = room - len(head) - sum(len(line) + 1 for line in around.values())
    body = _found_in(text, left, words, piece)
    left -= len(body)
    for side, line in more:
        if side not in around or len(line) + 3 > left:
            break
        if side == "Just before it":
            around[side] = f"{side}, {line} / " + around[side][len(side) + 2:]
        else:
            around[side] += " / " + line
        left -= len(line) + 3
    out = head + "\n".join([body, *around.values()])
    return out if body and len(out) <= room else ""


def _found_in(text: str, room: int, words: life.Query = "", piece: str = "") -> str:
    """A message within `room`, around what was found in it: whole when it fits; else its correction (whole, first) and
    the part around the piece found by meaning, or around the matched words, each cut said by "…". "" when even
    its correction does not fit."""
    if len(text) <= room:
        return text
    lead = life.ANNOTATION.match(text)
    lead = lead.group(0) if lead and life.FIX in lead.group(0) else ""
    rest, room = text[len(lead):], room - len(lead) - 2
    if room < 40:
        return ""
    at = rest.find(piece) if piece else -1
    if at < 0 and (keys := life._keywords(words)):
        if isinstance(words, tuple):
            around = word_pattern(keys), frozenset(map(_fold, life._exact(words)))
            if shown := life._around(rest, room + 2, around):
                return lead + shown
        found = re.search(r"(?<!\w)(" + "|".join(map(life.word_regex, keys)) + ")", rest, re.IGNORECASE)
        at = found.start() if found else -1
    start = max(0, min(max(at, 0) - room // 3, len(rest) - room))
    part = rest[start:start + room]
    return lead + ("…" if start else "") + part + ("…" if start + room < len(rest) else "")


def related(text: str, limit_chars: int = 700) -> str:
    return per_turn(text, limit_chars)[0]


def deep(talk: list[tuple[str, str]], seen: tuple[str, ...] = (), limit: int = 5, each: int = 900) -> Near:
    """Deep Memory's candidates: what in Life is nearest in meaning to the last few turns (role, words), each message
    on its own (talk_parts; a long one in parts: nearest), beyond what she was already shown (by line: is_new). Up to
    `limit` passages, the closest first, DEEP_PER_FILE per file, each starting with where it comes from and when.
    Candidates only: the cortex decides which of them bear on the talk. Not answered (Near) when its search could not run, with why: never "nothing
    found". One pass, as nearest."""
    with life.one_pass():
        return _deep(talk, seen, limit, each)


def talk_parts(talk: list[tuple[str, str]]) -> list[str]:
    """What Deep memory searches with: each of the last four messages on its own (a long one in parts: nearest), the
    closest of them scoring a passage. Joined into one query, older messages can outweigh the newest words: on a real
    request the earlier find came sixth of the five passages kept, and second with each message on its own. (Each line
    on its own as well ranked it second too, but asked the embedding server for twice the text: on a slower Mac, past
    its wait.)"""
    return list(dict.fromkeys(words.strip() for _, words in talk[-4:] if words.strip()))


DEEP_SAID = 4  # messages of the record Deep Memory may find, at most (beside its Life passages)
DEEP_PER_FILE = 1  # passages of one file in one search by meaning (variety); over a look's searches, more may come


def said_key(n: int) -> str:
    """How a message of the record is named among what she was shown (Queen._shown, Deep Memory's `seen`): by its row,
    so one message found never hides another."""
    return f"{SAID}:{n}"


def passage_keys(path: str, line: int, text: str, body: str | None = None) -> list[str]:
    """How a passage of Life is named among what she was shown: each of its nonblank lines, "path:line" (recorded: by
    file, one passage handed back, or two lines in the per-turn note, hid the whole file for the rest of the
    conversation; Deep Memory found a fact of the old saved memory 4 times in 31, her first look 25). body: what of it
    she was shown, when cut to its room (a passage runs to 1,785 characters): a line not in it whole is not shown. A
    file changed since moves its line numbers: at worst a passage is shown again."""
    flat = " ".join(body.split()) if body is not None else None
    keys = [f"{path}:{line + i}" for i, words in enumerate(text.split("\n"))
            if words.strip() and (flat is None or " ".join(words.split()) in flat)]
    if not keys and flat:  # (one line longer than the room, shown cut: that line)
        keys = [f"{path}:{line + i}" for i, words in enumerate(text.split("\n")) if words.strip()][:1]
    return keys


def is_new(find: dict, seen) -> bool:
    """Whether a find shows something not shown yet: one of its lines (a message of the record: its row). A path alone
    among `seen` is that whole file, as before."""
    return find["path"] not in seen and any(key not in seen for key in find.get("keys") or [find["path"]])


def _deep(talk: list[tuple[str, str]], seen: tuple[str, ...], limit: int, each: int) -> Near:
    # Life, CURRENT.md among it, and every message between them by meaning, from the same query: never a message
    # her conversation carries now (she reads it already, the user's words this turn among them), never one only heard nearby
    try:  # (the talk comes from her conversation as it stands: by row, where it is kept; never by its words here)
        try:
            skip = in_view() | frozenset(n for n, (row, _) in said_rows().items() if row.get("heard"))
        except life.Unreadable:
            skip = None
        near = nearest(talk_parts(talk), k=12, said=(DEEP_SAID, 0, skip) if skip is not None else None)
    except life.Unreadable as e:
        return Near(answered=False, why=f"Life could not be read ({e})")
    if not near.answered:
        return Near(answered=False, why=near.why)
    found, files, seen = [], {}, frozenset(seen)
    for score, path, line, text in near:  # (best first: past `limit` of them none can be among the last `limit`)
        if len(found) >= limit:
            break
        if files.get(path, 0) >= DEEP_PER_FILE or path in seen:
            continue
        where = life.cite(path, her=True)
        if each <= len(where) + 3:
            continue
        body = shown(path, line, text, each - len(where) - 3)
        keys = passage_keys(path, line, text, body) if body else []
        if not keys or not is_new({"path": path, "keys": keys}, seen):  # (what it would show again, shown already)
            continue
        try:  # (what came of it, when the find is in a conversation summary: its own room, beside the passage)
            more = answers(path, line, line + text.count("\n"))
        except life.Unreadable:
            more = ""
        files[path] = files.get(path, 0) + 1
        found.append({"path": path, "line": line, "source": where, "keys": keys,
                      "text": f"({where}) " + body + (f"\n…\n{more}" if more else ""), "score": round(score, 3)})
    for score, _, n, piece in near.said:  # (a message: who said it, where and when, and the messages around it)
        if said_key(n) in seen or said_key(n) in files:
            continue
        try:
            block = said_block(n, each, ref=False, heard=False, piece=piece, skip=skip)
            row = searched().get(n, ({}, ""))[0]
        except life.Unreadable:
            continue
        if not block:
            continue
        files[said_key(n)] = 1
        found.append({"path": said_key(n), "line": 0, "name": "a past message", "source": "a past conversation with them",
                      "text": block, "score": round(score, 3), "ref": {"row": n, "digest": row.get("digest")}})
    found.sort(key=lambda f: -f["score"])
    return Near(found[:limit])


def _with_answers(hits: list[dict]) -> None:
    """Her word search's hits that are conversation summaries (the first ANSWERED_FILES of them): each with what came of
    it among its lines (answers), its matched lines first kept, in file order, within ANSWER_ROOM."""
    for hit in [h for h in hits if life.kind_of(h.get("path", "")) == "summary"][:ANSWERED_FILES]:
        have, room, extra = {n for n, _ in hit.get("lines") or []}, ANSWER_ROOM, []
        for n, text in life.answer_lines(hit["path"]):
            if n in have:
                continue
            if len(text) + 1 > room:
                break
            extra.append((n, text))
            room -= len(text) + 1
        if extra:
            hit["lines"] = sorted([*hit.get("lines", []), *extra])


def search(question: str, only: tuple[str, ...] = (), wait: float | None = None, words: str = "", now=(),
           far: float | None = None, carried=()) -> str:
    """The recall tool: the word search over all of Life (core/life.search), or only the folders his words limit it to,
    then the nearest passages by meaning from files it did not already show, each with where it comes from and when;
    and, unless it is limited to folders, the messages of her conversation record that hold its words or are nearest
    in meaning, each with who said it, when and where, and the messages around it. The search by meaning reads the
    question; the word search uses the question and any extra exact words. now: the rows of his words this turn
    and whole messages already carried. Only the carried rows can be an answer. Other messages she may have seen
    weigh a little less (in_view: she
    has them in front of her); the messages it finds are weighed by how long before the question they were said
    (_said_near), each with its date. She asked for it, so she reads and judges the result; what it could not search
    is said, never taken as "nothing there". wait: one deadline from here through the written result: what each
    half found by then is given, a half that did not finish is said."""
    end = None if wait is None else time.monotonic() + wait
    try:
        within = life.folders_named(only) if only else ()
    except OSError:
        return life.search_notice({"Life could not be listed"}, False)
    if only and not within:
        return f"There is no folder called {', '.join(only)} in their Life: nothing was searched."
    with life.one_pass():  # (one recall: the change list, the record and each summary read once)
        return _search(question, within, end, (words, question) if words else question, set(now), far, carried)


def in_view() -> frozenset[int]:
    """The record's messages a new conversation carries (relationship.carried_from, as the per-turn note reads it; whole
    or as an excerpt, and an open session's own window may differ): her mind has them in front of her, so in her
    recall's record half they weigh a little less (SEEN) than what it does not hold, and are still found. Read only
    (never relationship.recent, which writes the excerpts' files); anything unreadable: no weight at all."""
    from core import relationship
    try:
        first = relationship.carried_from()
        return frozenset(n for n in searched() if n >= first) if first else frozenset()
    except Exception:  # noqa: BLE001 (a soft weight: never what stops a recall)
        return frozenset()


def _by_words(words: life.Query, within: tuple[str, ...], issues: set[str], until: float | None = None) -> tuple[list[dict], int]:
    hits, matched = life.search_hits(words, only=within, issues=issues, until=until)
    _with_answers(hits)
    return hits, matched


# Said when her recall found nothing (before she says she does not know, a Worker looks further).
# (a question is already the ask: she looks, never offers to look and waits for a yes)
LOOK_FURTHER = ("Their question already asks you to find it: send a Worker now to look further for it (their Life "
                "folder, files, apps and everything it can access), never an offer to look and never a question back, "
                "before you say you do not have it. Then, if it is still not found, say only that you do not have it.")
RENDER_ROOM = 0.15  # s of a recall's deadline kept for writing its result
WORDS_FAR = 4.0  # s: the far limit of her recall's words and record halves, only against a real fault (they finish;
#                    reached, it is said as the half that did not finish)


def _viewed(fn, *args):
    """One half of her recall, with what her conversation carries worked out in its own thread (in_view: inside the
    recall's deadline, never before it starts)."""
    return fn(*args, in_view())


def _search(question: str, within: tuple[str, ...], end: float | None, words: life.Query,
            now: set[int] = frozenset(), far_s: float | None = None, carried=()) -> str:
    """Her recall's halves at once, each in its own thread on this recall's pass: the word search over all of Life, the
    word search over her conversation record, and the search by meaning (of both). In sequence, a word search slowed
    by a busy Mac took all of recall's time, and the search by meaning (tens of milliseconds) never ran. With `wait`,
    what each half found by then is given, and a half that did not finish says so (never "nothing there"); it may
    still finish in its own thread, unread."""
    issues: set[str] = set()
    record = not within  # (a limit to the user's folders leaves the conversation out)
    halves = None if end is None else end - RENDER_ROOM  # (the meaning half ends in time for the result to be written)
    # (the words and the record always finish: they are what must never be lost; only a real fault meets WORDS_FAR)
    far = None if end is None else time.monotonic() + (WORDS_FAR if far_s is None else far_s)

    def left() -> float | None:
        return None if halves is None else max(0.0, halves - time.monotonic())

    def left_far() -> float | None:
        return None if far is None else max(0.0, far - time.monotonic())
    pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="recall")
    try:
        words_half = pool.submit(contextvars.copy_context().run, _by_words, words, within, issues, far)
        meaning_half = pool.submit(contextvars.copy_context().run, _viewed, lambda view: nearest(
            question, k=6, under=within, timeout=2.0 if halves is None else max(0.1, min(2.0, left() or 0.1)),
            said=(SAID_HITS, 0, frozenset(now), view) if record else None))
        said_half = pool.submit(contextvars.copy_context().run, _viewed, lambda view: said_words(
            words, 0, 1, SAID_HITS, now, view)) if record else None
    finally:
        pool.shutdown(wait=False)
    try:
        hits, matched = words_half.result(timeout=left_far())
    except TimeoutError:  # (a set of its own: the late half still writes)
        hits, matched, issues = [], 0, {"it did not finish in time"}
    except life.Unreadable as e:
        return life.UNREADABLE_NOTE.format(why=e)
    try:
        meaning = meaning_half.result(timeout=left())
    except TimeoutError:
        meaning = Near(answered=False, why="it did not finish in time")
    except life.Unreadable as e:
        return life.UNREADABLE_NOTE.format(why=e)
    try:
        said = said_half.result(timeout=left_far()) if said_half else []
    except TimeoutError:
        said, issues = [], issues | {"the conversation's messages were not all read in time"}
    except life.Unreadable as e:
        return life.UNREADABLE_NOTE.format(why=e)
    seen = {hit["path"] for hit in hits}
    near = [hit for hit in meaning if hit[1] not in seen][:3]
    why = "" if answered(meaning) else getattr(meaning, "why", "")
    # Explicit recall has no caller's character limit: reserve enough room for
    # every source and its complete correction, unlike the automatic turn note.
    room = max(1800, sum(len(f"[{h['name']}] {h['source']}\n") +
                         sum(len(f"{n}: {line}") + 1 for n, line in h["lines"]) + 2 for h in hits))
    by_word = life.render(hits, matched, limit_chars=room) if life.life() and life._keywords(words) else life.search(words)
    def recalled(path, line, text):
        # A passage found by meaning whole, as the index cut it (at most 2 x CHUNK characters), with its section; a
        # corrected one whole whatever its length. Past that cut only the lines a heading brings after it are left out.
        label = life.section_at(life._file_lines(path) or [], line, path)
        whole = len(text) if life.FIX in text or life.FIX in label else min(len(text), 2 * CHUNK)
        room = whole + len(label) + 12
        more = answers(path, line, line + text.count("\n"))  # (what came of it, when it is a conversation summary)
        return shown(path, line, text, room) + (f"\n…\n{more}" if more else "")
    by_meaning = "\n\n".join(f"[{life.name_of(path)}] {life.cite(path, her=True)}\n{recalled(path, line, text)}"
                               for _, path, line, text in near)  # (a summary by its date and short id: life.name_of)
    # (each half its own share first, then the rest of either: the messages holding its words, the nearest by meaning;
    # each once, never the user's words this turn)
    pieces = {n: piece for _, _, n, piece in getattr(meaning, "said", []) if n not in now}
    by_words, by_meaning_rows = [n for _, n, _ in said], list(pieces)
    half = SAID_HITS // 2
    rows = list(dict.fromkeys(by_words[:half] + by_meaning_rows[:half] + by_words + by_meaning_rows))[:SAID_HITS]
    from_record = "\n\n".join(filter(None, (  # (each around what was found in it: its words, else its piece)
        said_block(n, SAID_ROOM, words=words if n in by_words else "", piece="" if n in by_words else pieces[n], skip=now)
        for n in rows)))
    notice = life.search_notice(issues, bool(hits))
    if notice:
        notice += "\n\n"
        if not hits:
            by_word = ""
    limit = ""
    if why:
        fallback = "" if issues else ": this is what the words alone found"
        limit = f"\n\n(Search by meaning is not available right now ({why}){fallback}.)"
    elif record and (unsaid := getattr(meaning, "unsaid", 0)):
        limit = (f"\n\n(The search by meaning cannot find {unsaid:,} of the conversation's messages yet: they are still "
                 "being added to it. The words were looked for in all of them.)")
    if not life.life():
        return by_word
    unanswered = (
        "If the results do not answer the question, tell the user about the search limit."
        if issues else
        "What it shows, with this conversation, is what you have on it. When nothing here answers what they ask: their question already asks "
        "you to find it: send a Worker now to look further for it (their Life folder, files, apps and everything it can "
        "access), never an offer to look and never a question back, before you say you do not have it; then say only "
        "that you do not have it, not where you looked, and never that a note or a conversation lacks it."
    )
    # (said with every result, whatever it holds: never a hint of a forget, and never a claim on the user's notes)
    head = ("From the user's Life memory" + (f", only {', '.join(within)}, as they asked" if within else
                                             " and your conversation with them") + ". When you "
            "use something from it, say in a few words where and when it comes from (a past conversation and its date, "
            "their notes): never a file name aloud. Their own notes and their own words come first; a line under Heard "
            "nearby may be someone else's, and one under Assistant suggestions is only what Viventium said"
            + (', as is a message marked "you said": what they said, or a Worker found, comes before it' if record
               else "") + ". " + unanswered + "\n\n")
    if not by_meaning and not from_record:
        if not hits:  # (nothing at all: a Worker looks before she says she does not know)
            if record and carried and not issues and said_words(words, most=1, among=carried):
                return "The messages that hold this are already in this conversation. Answer from them."
            return (notice + by_word + limit + "\n\n" + LOOK_FURTHER).strip()
        return (head if hits or issues else "") + (notice + by_word + limit).strip()
    out = head + notice + (by_word if hits else "")
    if from_record:
        out += ("\n\n" if hits else "") + "From the conversation:\n\n" + from_record
    if by_meaning:
        out += ("\n\nAlso close by meaning:\n\n" if hits or from_record else "Closest by meaning:\n\n") + by_meaning
    return out + limit


# -- What she keeps, shown and changed: one line in the change list (core/life.ledger) is all a change writes --

ORDER = {"core": 0, "saved": 1, "kept": 1, "summary": 2, "sensitive": 3, "conversation": 4, "original": 5, "history": 6}


def _new_id() -> str:
    return "m" + secrets.token_hex(6)  # (random: two changes in one moment never share an id)


def _message(ref: str) -> tuple[dict | None, str]:
    """The message a look names: row:<n>:<digest>, checked against its original line. A direct row:<n> or
    said:<time> resolves once to a row and digest; a shared timestamp is refused.
    (message with its row, why not)."""
    rows = life.numbered()
    if ref.startswith("row:"):
        n, _, digest = ref[4:].partition(":")
        found = [row for row in rows if n.isdigit() and row["row"] == int(n)]
        if found and digest and found[0]["digest"] != digest:
            return None, "That message has changed since the look. Its reference is stale; look again."
    else:
        try:
            t = float(ref[5:])
        except ValueError:
            return None, f"{ref} is not a message a look showed."
        found = [row for row in rows if abs(float(row.get("t") or 0) - t) < 1e-6]
        if len(found) > 1:
            return None, (f"More than one message was said at {ref[5:]}: name the one meant by its row, as a look shows "
                          "it (row:<n>). Nothing was changed.")
    found = [row for row in found if row.get("role") in ("user", "assistant", "worker")]
    return (found[0], "") if found else (None, f"{ref} is not a message a look showed.")


def _passages(refs, shown: dict | None = None) -> tuple[list[dict], list[dict], str]:
    """The places a change is about, as recall or a look showed them: "People/Wendell.md:3" (a line of a Life file, kept
    with its words as they read now) or "row:<n>" (a message of the conversation, by its row in the record, kept with
    its words; "said:<time>" is resolved to its row once, now). shown: the
    mark of the line the page showed for each place (its id: core/life.line_mark): a place that no longer holds it is
    refused (a
    page left open while the file changed must never change the line that is there now).
    (passages, messages, why not)."""
    root = life.life()
    passages, messages = [], []
    for ref in refs or ():
        ref = str(ref).strip().strip("[]()").strip()
        if not ref:
            continue
        if ref.startswith(("said:", "row:")):
            row, why = _message(ref)
            if row is None:
                return [], [], why
            if shown is not None and ref in shown and shown[ref] != row["digest"]:
                return [], [], "That message has changed since the page showed it; look again."
            if not any(m["row"] == row["row"] for m in messages):
                messages.append({"row": row["row"], "digest": row["digest"], "text": str(row.get("text") or "")})
            continue
        asked, _, number = ref.rpartition(":")
        rel = life.file_named(asked) or asked  # (a summary, by the name recall gives it: its date and short id)
        if not rel or not number.isdigit() or ".." in rel or rel.startswith("/") or not root:
            return [], [], f'"{ref}" is not a place recall showed: give the file and the line, like People/Robin.md:3.'
        try:
            lines = (root / rel).read_text(errors="replace").split("\n")
        except OSError:
            return [], [], f"There is no {asked} in their Life."
        if not 1 <= int(number) <= len(lines) or not lines[int(number) - 1].strip():
            return [], [], f"{asked} has no line {number} with words on it."
        if shown is not None and ref in shown and shown[ref] != life.line_mark(lines[int(number) - 1]):
            return [], [], ("That line has changed since the page showed it: nothing was changed. Look again, and act "
                            "on what it says now.")
        if rel == f"Views/{life.CORE_NAME}" and life.core_title(lines[int(number) - 1]):
            return [], [], "That is a title of what is kept in mind, not something it keeps: nothing was changed."
        twins = [n for n, line in enumerate(lines, 1) if life._same(line, lines[int(number) - 1])]
        # (a line kept in mind says the section it is under: the one written again for it, wherever it moves)
        section = life._section_of(lines, int(number)) if rel == f"Views/{life.CORE_NAME}" else ""
        passages.append({"path": rel, "line": int(number), "text": lines[int(number) - 1],
                         "nth": twins.index(int(number)) + 1, "of": len(twins),  # (identical lines are separate places)
                         **({"section": section} if section else {})})
    return passages, messages, ""


def _place(root: Path, rel: str, line: int | None = None) -> dict:
    found = life.source(rel, root)
    return {"path": rel, "line": line, "kind": found["kind"], "source": life.cite(rel, root), "date": found["date"]}


_TURN: contextvars.ContextVar = contextvars.ContextVar("memory_turn", default=None)


def within_turn(turn, fn, *args):
    """fn(*args) as a change made for her tool: its write begins before the tool gives way, or never (core/life.Turn)."""
    token = _TURN.set(turn)
    try:
        return fn(*args)
    finally:
        _TURN.reset(token)


def _key(change: dict) -> tuple:
    """What a change is, without its id or time: the same change asked again is the same key."""
    refs = lambda name: tuple((r.get("row"), r.get("digest")) for r in change.get(name, []))  # noqa: E731
    return (change.get("kind"), change.get("said"), change.get("words"), change.get("file"), change.get("replaces"),
            tuple((p.get("path"), p.get("line"), p.get("text")) for p in change.get("passages", [])),
            refs("messages"), refs("rows"))


STALE_EDIT = "This memory changed, so your earlier edit was not saved."


def _shown_now(entry: dict, view: str, changes: list[dict]) -> tuple[str, dict | None]:
    """The words a fresh page would show and the correction now in force at that place."""
    places, messages = entry["passages"], entry["messages"]
    if len(places) + len(messages) != 1:
        return "", None
    if messages:
        ref = messages[0]
        rows = life.row_changes(changes)
        if not rows.matches(ref):
            return "", None
        row = ref["row"]
        text = life.row_now(row, changes=rows)
        if rows.record[row - 1].get("role") == "worker":
            text = work_words(text)
        fix = next((c for c in reversed(rows.by_row.get(row, [])) if c["kind"] == "correct"), None)
        return life.cut(text, 400).strip(), fix
    place = places[0]
    path, number = place["path"], place["line"]
    lines = life._file_lines(path)
    if not lines or number > len(lines) or lines[number - 1] != place["text"]:
        return "", None
    named = life.line_changes(path, lines, changes, whole=True)
    left, fix = life.changed_line(place["text"], named.get(number, []))
    standing = fix["said"] if fix else (left or "").strip().lstrip("-*• ").strip()
    if view == "standing" or (view == "page" and path == f"Views/{life.CORE_NAME}" and entry["words"] == standing):
        return standing, fix
    return _look_text(life.current(place["text"], 0.0, changes, path, first=number)).strip(), fix


def _keep(entry: dict, later: str = "", after: str | None = None) -> dict:
    """The change, kept: its one line in the change list, written whole or not at all (core/life.record_change), under
    the list's lock. The same change already in force is not written twice (three tries left three
    identical forgets, and one "put it back" left it forgotten). When the disk did not confirm a line written, it may
    have been kept: said so, never "nothing was changed"; when its tool gave way before it was written, it never is."""
    try:
        with life.change_lock():
            if entry.get("kind") in ("forget", "correct"):
                changes = life.in_force()
                if later:
                    text, fix = _shown_now(entry, later, changes)
                    if text and fix and _key(fix) == _key(entry):
                        return {"ok": True, "already": True, **fix}
                    # A search shows the full passage. After a save the row shows just the words on its receipt.
                    current, revision = (fix["said"], fix["id"]) if fix else (text, "")
                    matches = (entry["words"] == text if after is None else
                               (after, entry["words"]) == (revision, current))
                    if not text or not matches:
                        return {"ok": False, "why": STALE_EDIT,
                                "look": [{"text": current, "change": revision}] if text else []}
                elif same := next((c for c in changes if _key(c) == _key(entry)), None):
                    return {"ok": True, "already": True, **same}
            # Keep non-content source coordinates with identity, so a later restore can
            # retire legacy prose even if its original row is no longer in the record.
            rows = life.record_rows()
            sources = []
            for ref in entry.get("messages", []) + entry.get("rows", []):
                if life.matches(ref):
                    row = rows[ref["row"] - 1]
                    sources.append({"row": ref["row"], "digest": ref["digest"],
                                    "call": row.get("call_id", ""), "t": row.get("t", 0)})
            if sources:
                entry["sources"] = sources
            life.record_change(entry, _TURN.get())
    except life.TooLate:
        return {"ok": False, "late": True, "why": "Nothing was changed: their memory was too slow just now"}
    except life.Unconfirmed as e:
        return {"ok": False, "maybe": True, "id": entry["id"],
                "why": f"It may have been kept ({e}): look at the changes to see whether it is there."}
    except life.Unreadable as e:
        return {"ok": False, "why": f"Nothing was changed: {e}."}
    except OSError as e:
        return {"ok": False, "why": f"It could not be kept ({e.strerror or e}): nothing was changed."}
    return {"ok": True, **entry}


def _carry(passages: list[dict]) -> dict:
    """A change on a summary's lines is carried onto the messages that summary stands for: when that
    conversation is written again (a retired older summary's rebuild, one of hers written again), the writer is given
    those messages with its words left out or corrected, and every reader of the new summary applies it by its words,
    as on the old one (core/life.summary_input, _names). {"carry": [{row, digest}]} or {}."""
    refs, seen = [], set()
    for p in passages:
        if life.kind_of(p.get("path", "")) == "summary":
            for ref in life.summary_stretch(p["path"]):
                if ref["row"] not in seen:
                    seen.add(ref["row"])
                    refs.append(ref)
    return {"carry": refs} if refs else {}


def _quietly(fn, *args) -> list:
    """What else to offer after a change is kept: empty when it cannot be found now (a search that gave way), never an
    error after the write (the change was kept, and she was told it failed)."""
    try:
        return fn(*args)
    except life.Unreadable:
        return []


FROM_MOST = 6  # messages a forget of a summary's line offers as where it may have come from


def _came_from(passages: list[dict], messages: list[dict], words: str, also: list[dict]) -> list[dict]:
    """A change on a summary's lines, naming no message: the messages of that conversation it may have come from, as a
    look shows them, the ones sharing most words with the line or the change first (the line's words
    are the summary's, not his, so the message that said it stayed, and came back when the conversation was written
    again). For her to name too, in the same turn; never applied by themselves. A few, never one already offered."""
    if messages:
        return []
    lines = [p["text"] for p in passages if life.kind_of(p.get("path", "")) == "summary"]
    if not lines:
        return []
    record, seen = life.record_rows(), {i["id"] for i in also}
    rows = [{**record[ref["row"] - 1], "row": ref["row"]} for p in passages if life.kind_of(p.get("path", "")) == "summary"
            for ref in life.summary_stretch(p["path"]) if 0 < ref["row"] <= len(record) and record[ref["row"] - 1]]
    if any(i["kind"] == "conversation" and int(i["id"].split(":")[1]) in {r["row"] for r in rows} for i in also):
        return []  # (a message of it holds those very words: already offered, as also holding them)
    words_of = set(life._keywords(" ".join(lines) + " " + (words or "")))
    look = [item for item in _conversation(sorted({r["row"]: r for r in rows}.values(), key=lambda r: r["row"]))
            if item["id"] not in seen]
    def shared(item: dict) -> int:
        return len(words_of & set(life._keywords(item["text"])))
    return sorted(look, key=lambda item: (-shared(item), int(item["id"].split(":")[1])))[:FROM_MOST]


def _also(words: str, passages: list[dict], messages: list[dict], now, *, issues: set[str]) -> list[dict]:
    """Other places that hold these words and the change does not name: for her to judge (name them too if they are
    about the same thing): lines of Life, and messages of the conversation (row:<n>). Never applied by
    themselves."""
    if not words:
        return []
    named = {(p["path"], p["line"]) for p in passages}
    said = {f"row:{m['row']}:{m['digest']}" for m in messages}
    found = [i for i in inspect(words, limit=16, now=now, issues=issues)
             if not i.get("unreadable") and life.holds(i["text"], words)
             and ((i["path"], i["line"]) not in named if i["kind"] != "conversation" else i["id"] not in said)]
    return [i for i in found if not i.get("now")][:5] + [i for i in found if i.get("now")][:3]


def _remaining(sources: list[dict]) -> list[dict]:
    rows, kept = searched(), {}
    end = len(life.record_rows()) + 1
    for source in sources:
        n = source["row"]
        if n in rows:
            kept[n] = _said(*rows[n], 0, whole=True)
        for i in range(n + 1, end):
            if i not in rows or rows[i][0].get("call_id", "") != source["call"]:
                continue
            if rows[i][0].get("role") == "assistant":
                kept[i] = _said(*rows[i], 0, whole=True)
            break
    return list(kept.values())


def _after_change(done: dict, old: str, about: str, passages: list[dict], messages: list[dict], now) -> dict:
    if done["ok"]:
        issues: set[str] = set()
        try:
            also = _also(old, passages, messages, now, issues=issues)
        except life.Unreadable as e:
            also = []
            issues.add(str(e))
        done["also"] = also
        if messages and done["kind"] == "forget" and done.get("by") == "voice":
            done["remaining"] = _quietly(_remaining, done.get("sources", []))
        done["from"] = _quietly(_came_from, passages, messages, about, also)
        if warning := life.search_notice(issues, bool(also)):
            done["warning"] = warning
    return done


STILL_LINES, STILL_SAID = 6, 8  # what the memory page offers after a forget: lines of Life, and messages
STILL_WAIT = float(os.environ.get("MEMORY_STILL_WAIT", "6"))  # s: her quick helper's look at what is offered, at most


def still_kept(what: str, named=(), *, issues: set[str] | None = None) -> list[dict]:
    """Every other place her memory still keeps that holds what was just forgotten, for the memory page to offer, one
    click each, with the same receipt and Undo: lines of Life (her standing view, his notes, summaries,
    sensitive files, originals and history: her own search reads them all), then what was said in conversation, the
    messages a new conversation picks up first (relationship.recent: before, the page never offered a message, and
    her own call opener, carried into the next chat, told her a forgotten plan existed). Found by the word match and
    the search by meaning; then her quick helper reads them and leaves out those that say nothing of it (before,
    a title, a heading and a Worker's note on another page were offered, each sharing only a word). A place that
    holds those very words is never left out, and when no helper can read them, the search's places are offered
    (which of them is the same thing is then his to judge). Raises life.Unreadable."""
    from core import helpers, relationship
    named = {_named_place(ref) for ref in named}
    judged = helpers.available()  # (with a judge, every line of a passage found by meaning is put to it: inspect)
    # (never a summary that cannot be read: nothing of it reaches her, so it keeps nothing of it)
    found = [i for i in inspect(what, whole=judged, issues=issues) if i["id"] not in named and not i.get("now")
             and i["kind"] != "other" and not i.get("unreadable")]
    first = relationship.carried_from()
    carried = set(range(first, len(life.record_rows()) + 1)) if first else set()
    said = {i["id"]: i for i in found if i["kind"] == "conversation"}
    # (the carried messages are looked at whole, never only within the look's newest few that hold a word)
    for item in _said_words(life._keywords(what), rows=carried):
        if item["id"] not in named:
            said.setdefault(item["id"], item)
    messages = sorted(said.values(), key=lambda i: (int(i["id"].split(":")[1]) not in carried, -i["score"],
                                                    -int(i["id"].split(":")[1])))
    lines = [i for i in found if i["kind"] != "conversation" and not i.get("also")]
    also, fixes = [i for i in found if i.get("also")], _corrections_on(what)
    if judged:  # (twice the room each, so a place that says nothing of it never takes the room of one that does)
        put = (fixes, lines[:2 * STILL_LINES], also[:2 * STILL_LINES], messages[:2 * STILL_SAID])
        nothing = _says_nothing(what, [i for group in put for i in group])
        if nothing is not None:  # (every place it reads as holding it, all of them: none may drop out of the forget)
            kept = [[{k: v for k, v in i.items() if k != "also"} for i in group if i["id"] not in nothing] for group in put]
            return kept[0] + sorted(kept[1] + kept[2], key=lambda i: -i["score"]) + kept[3]
    # (no helper read them: the search's own places, each passage by its one line, as many as before)
    return fixes + lines[:STILL_LINES] + messages[:STILL_SAID]


def _named_place(ref) -> str:
    """A place as the page names it (life.name_of): a summary's line named by its file is the same place."""
    ref = str(ref).strip()
    rel, _, number = ref.rpartition(":")
    if number.isdigit() and life.kind_of(rel) == "summary":
        return f"{life.name_of(rel)}:{number}"
    return ref


# What her quick helper is asked about the places a forget's search found (core/helpers.py: on this Mac on every
# profile here, since the page's own process holds no online key; listed in brain/prompts/ledger.json).
STILL_ASK = ("The user asked Viventium, their AI companion, to forget something. A search then found the places below "
             "in what Viventium keeps: each may say it, or may only share a word with it. Which of them say nothing of "
             "what was forgotten, in any words: not it, not a part of it, not an earlier or another version of the same "
             "thing? A title or a heading that names something else, or a note on another subject, says nothing of it. "
             "When unsure, a place says something of it. Answer with one JSON object and nothing else: "
             '{"nothing": [the numbers of the places that say nothing of it]}')


JUDGE_ROOM = 1500  # characters of one place her helper reads; a longer one is never left out (it may hold it further on)


def _whole(item: dict) -> str:
    """A place as her helper reads it, whole as it stands now (the page shows its first 400 characters): a message by
    its row (a Worker's result in plain words), a line of Life by its place."""
    if item.get("kind") == "conversation" and str(item.get("id", "")).startswith("row:"):
        n, rows = int(item["id"].split(":")[1]), life.record_rows()
        if 0 < n <= len(rows) and rows[n - 1]:
            text = life.row_now(n, str(rows[n - 1].get("text") or ""))
            return work_words(text) if rows[n - 1].get("role") == "worker" else text
    elif item.get("path") and item.get("line"):
        every = life._file_lines(item["path"]) or []
        if 0 < item["line"] <= len(every):
            now = life.current(every[item["line"] - 1], 0.0, None, item["path"], first=item["line"]).strip()
            return life.LEAD.sub("", now, count=1).strip() or now
    return str(item.get("text", ""))


def _says_nothing(what: str, places: list[dict]) -> set[str] | None:
    """The ids of the places her quick helper reads as saying nothing of what was forgotten, each read whole up to
    JUDGE_ROOM; never one that holds those very words, nor one longer than that. None when no helper answered, or its
    answer cannot be read: then every place found is offered."""
    from core import helpers
    if not places:
        return set()
    with life.one_pass():
        whole = [_whole(p) or p.get("text", "") for p in places]
    listed = "\n".join(f"[{n}] ({p.get('source', '')}) {life.cut(' '.join(text.split()), JUDGE_ROOM)}"
                        for n, (p, text) in enumerate(zip(places, whole), 1))
    began = time.monotonic()
    try:
        answer = helpers.ask([{"role": "system", "content": STILL_ASK},
                              {"role": "user", "content": f"What the user asked Viventium to forget:\n{what}\n\n"
                                                          f"The places the search found:\n{listed}"}],
                             max_tokens=200, wait=STILL_WAIT, json_out=True)
    except Exception:  # noqa: BLE001  (no answer: every place is offered)
        return None
    said = helpers.json_object(answer.text)
    numbers = said.get("nothing") if isinstance(said, dict) else None
    if not isinstance(numbers, list):
        logging.getLogger("viventium.memory").info("still kept: no reading of %d places (%s)", len(places),
                                                   answer.route or "no helper answered")
        return None
    out = {places[n - 1]["id"] for n in numbers if isinstance(n, int) and not isinstance(n, bool)
           and 0 < n <= len(places) and len(whole[n - 1]) <= JUDGE_ROOM and not life.holds(whole[n - 1], what.strip())}
    logging.getLogger("viventium.memory").info("still kept: %s read %d places in %.1f s, %d say nothing of it",
                                               answer.route, len(places), time.monotonic() - began, len(out))
    return out


STILL_CORRECTIONS = 3


def _corrections_on(what: str) -> list[dict]:
    """The corrections her standing note says in words (life.corrections_told) that share a word with what was just
    forgotten: in every conversation she is told each one, so a fact he forgot that a correction holds is still kept
    there (a correction written into what is kept in mind, then that line forgotten). Offered with
    their Undo, first (they reach her in every conversation). Retrieval only: his to judge."""
    words = set(life._keywords(what))
    if not words:
        return []
    out = []
    for c in life.corrections_told():
        shared = words & set(life._keywords(f'{c.get("said", "")} {c.get("words", "")}'))
        if shared:
            day = time.strftime("%-d %b %Y", time.localtime(float(c["at"])))
            out.append({"id": f"change:{c['id']}", "kind": "correction", "change": c["id"], "path": "", "line": None,
                        "text": f'Corrected: {c.get("said", "")}', "source": f"your correction, {day}",
                        "date": time.strftime("%Y-%m-%d", time.localtime(float(c["at"]))),
                        "score": round(len(shared) / len(words), 3)})
    return sorted(out, key=lambda i: -i["score"])[:STILL_CORRECTIONS]


def _look_first(about: str, what: str, now=()) -> dict:
    """No place named: nothing is kept ("Kept" was said while recall still gave both lines). The
    places that hold it, as a look gives them, for her to name and call again."""
    issues: set[str] = set()
    try:  # (never a summary that cannot be read: its reason can be a change by the user, and it is no place to name)
        found = [item for item in inspect(about, limit=40, now=now, issues=issues) if not item.get("unreadable")]
    except life.Unreadable as e:
        return {"ok": False, "why": f"Nothing was changed: {e}."}
    # Their own words of this turn are offered last, never left out: when nothing else holds them they are
    # the place ("My door code is 1234. Actually, forget that I told you my code."); their request alone is never all that is
    # offered while an earlier message holds the words (the swim class's new time).
    earlier = [i for i in found if not i.get("now")]
    held = [i for i in earlier if life.holds(i["text"], about)] or earlier
    # Lines of Life and what was said, both: "what I said about it" is a message, and lines (ranked first) had pushed
    # every message out of the look (she then named the summary's lines and never the message).
    places = ([i for i in held if i["kind"] != "conversation"][:6] + [i for i in held if i["kind"] == "conversation"][:4]
              + [i for i in found if i.get("now")][:3])
    warning = life.search_notice(issues, bool(places))
    why = "Nothing was kept. Try the search again." if warning else "No matching place was found. Nothing was kept."
    if places:
        why = ("Nothing was kept yet: name the places it is about, as these show them (the file and line, or "
               "the full row:<n>:<digest> for a message), and call again.")
    return {"ok": False, "look": places, "what": what, "why": why, **({"warning": warning} if warning else {})}


def correct(old: str, new: str, passages=(), by: str = "voice", call: str = "", replaces: str = "",
            shown: dict | None = None, now=(), *, later: str = "", after: str | None = None) -> dict:
    """From now on she goes by `new` (what he says is true, in his words): every reader shows it first on the passages
    it names (as recall or a look showed them), and every model told of his Life is told it. replaces: the id of an
    earlier correction it corrects again (its places are this one's too). With no linked places, a look comes back
    first and nothing is kept. His notes are not changed. {"ok", "id", ..., "also": other places holding the old words}."""
    old, new = (old or "").strip(), (new or "").strip()
    if len(new) < 2:
        return {"ok": False, "why": "Say what is true now, in their words."}
    if old and old == new:
        return {"ok": False, "why": "That is already what it says."}
    found, messages, why = _passages(passages, shown)
    if why:
        return {"ok": False, "why": STALE_EDIT if later else why}
    if replaces:
        try:
            earlier = next((c for c in life.in_force() if c["id"] == replaces and c["kind"] == "correct"), None)
        except life.Unreadable as e:
            return {"ok": False, "why": f"Nothing was changed: {e}."}
        if earlier is None:
            return {"ok": False, "why": f"There is no correction {replaces} still in force to correct again."}
        found += [p for p in earlier.get("passages", []) if p not in found]
        messages += [m for m in earlier.get("messages", []) if m not in messages]
        old = old or earlier.get("words", "")
    if not found and not messages:
        return _look_first(old or new, new, now)
    if by == "page" and not later and len(found) + len(messages) == 1:
        later = "page"  # Older pages omitted the view when saving online.
    done = _keep({"id": _new_id(), "at": time.time(), "kind": "correct", "said": new, "words": old, "passages": found,
                  "messages": messages, "by": by, "call": call, **({"replaces": replaces} if replaces else {}),
                  **_carry(found)}, later=later, after=after)
    return _after_change(done, old, old or new, found, messages, now)


def forget(what: str, passages=(), by: str = "voice", call: str = "", shown: dict | None = None, now=(),
           *, request: dict | None = None) -> dict:
    """Leave out the sentences of the passages it names that hold these words (the named line,
    when its words are not in it), and of the messages it names; a whole conversation when `what` is its summary's
    reference (Memory/Conversations/…). With no place named nothing is kept: a look comes back, for her to name the
    places. His notes are not changed: deleting from them is a separate request, for a Worker."""
    what = (what or "").strip()
    root = life.life()
    named = [str(p).strip().strip("[]()").strip() for p in passages or () if str(p).strip()]
    ref = _reference(root, what) if root else ""
    if root and not ref and (files := [(p, rel) for p in named if ":" not in p and (rel := _reference(root, p))]):
        # (the conversation given as its place, by its name or its file: the summary it is, never the name as a file;
        # the real model's first call after the names came in was this, and it raised)
        ref, named = files[0][1], [p for p in named if p != files[0][0]]
    if ref:
        return _forget_summary(root, ref, by, call, named, shown)
    if len(what) < 2:
        return {"ok": False, "why": "Say what not to bring up, in their words."}
    found, messages, why = _passages(passages, shown)
    if why:
        return {"ok": False, "why": why}
    if not found and not messages:
        return _look_first(what, what, now)
    if request and life.matches(request) and all(m["row"] != request["row"] for m in messages):
        text = life.row_text(request["row"])
        if life.holds(text, what):
            messages.append({**request, "text": text})
    if messages and len(life._keywords(what)) >= 2:  # Two distinct search words, as in life.related_hits.
        named, copying = {m["row"] for m in messages}, False
        quote = life.words_pattern(what.rstrip(".!?…"))
        for n, (row, text) in searched().items():
            text = life.ANNOTATION.sub("", text)
            if row["role"] == "user" and life.holds(text, what):
                copying = n in named  # A later independent repeat has its own replies.
            elif copying and row["role"] == "assistant" and n not in named and life.holds(text, what):
                if any(quote.fullmatch(s.strip().rstrip(".!?…")) for s in (*text.splitlines(), *life._quoted(text))):
                    messages.append({"row": n, "digest": row["digest"], "text": text})
    done = _keep({"id": _new_id(), "at": time.time(), "kind": "forget", "said": what, "words": what, "passages": found,
                  "messages": messages, "by": by, "call": call, **({"request": request} if request else {}), **_carry(found)})
    return _after_change(done, what, what, found, messages, now)


def _reference(root: Path, what: str) -> str:
    """The summary `what` names, as its place in Life: by its name (its date and short id, life.name_of, as recall and
    the memory page name it) or by its file. "" when it names none."""
    rel = what.split(":", 1)[0].strip()
    if named := life.file_named(rel):
        return named
    if rel.startswith("Memory/Conversations/") and rel.endswith(".md") and ".." not in rel and (root / rel).is_file():
        return rel
    return ""


def _span(meta: dict) -> dict | None:
    """The messages a summary was written from: its conversation and its first and last minute."""
    import datetime as dt
    call = life.summary_call(meta.get("source_ref", ""))
    exact = re.match(r"\s*([\d.]+) to ([\d.]+)\s*$", meta.get("span", ""))
    if exact and call:  # (a newer summary says exactly which messages it covers)
        return {"call": call, "from": float(exact.group(1)), "to": float(exact.group(2))}
    try:
        start = dt.datetime.strptime(meta["started"], "%Y-%m-%d %H:%M").timestamp()
        end = dt.datetime.strptime(meta["ended"], "%Y-%m-%d %H:%M").timestamp() + 60
    except (KeyError, ValueError):
        return None
    return {"call": call, "from": start, "to": end} if call else None


def _forget_summary(root: Path, rel: str, by: str, call: str = "", passages=(), shown: dict | None = None) -> dict:
    """A whole conversation: its summary stays in Life (Light's own file, never deleted) and is skipped by every reader;
    its messages, named once now by their recorded row identities, are not brought into a new conversation, the
    night, a Worker's brief, a part's conversation or a later summary; the standing view's rebuild and the night are told, so what was learned
    from it goes too. An older summary (one with no row identity) cannot name its messages: a look comes back with
    them first, and the forget names them (_forget_older)."""
    path = root / rel
    text = path.read_text(errors="replace")
    title = text.split("\n", 1)[0].lstrip("# ").strip()
    head = life._summary_meta_text(text)
    if life._older(head) and "rows" not in head:
        return _forget_older(rel, head, title, passages, shown, by, call)
    try:
        meta = life._summary_meta(path)
    except (life.Unreadable, OSError) as e:
        return {"ok": False, "why": f"Nothing was changed: {e}."}
    span = _span(meta)
    if "row digests" in meta:
        try:
            rows = json.loads(meta["row digests"])
            if not isinstance(rows, list) or not all(life._row_ref(row) for row in rows):
                raise ValueError("invalid references")
        except (TypeError, ValueError):
            return {"ok": False, "why": "This summary's message references cannot be read. Nothing was changed."}
    else:
        return {"ok": False, "why": "This summary's message references have no digest and are stale. Nothing was changed."}
    if some := [p for p in passages or () if not str(p).startswith("all:")]:  # (only some of its messages: those alone)
        return _forget_some(rel, title, {ref["row"] for ref in rows}, some, shown, by, call)
    return _keep({"id": _new_id(), "at": time.time(), "kind": "forget", "said": f'the conversation "{title}"', "words": "",
                  "file": rel, "title": title, "span": span, "rows": rows, "passages": [], "messages": [],
                  "by": by, "call": call, "sha": hashlib.sha256(text.encode()).hexdigest()})


def _forget_older(rel: str, head: dict, title: str, passages, shown: dict | None, by: str, call: str) -> dict:
    """An older summary forgotten whole. Its file cannot say which messages it covers, so the first call
    is a look: that conversation's messages as the record keeps them now (core/life.older_stretch: its stated
    minutes), each by its row, and one reference for all of them together ("all:<mark>", a mark of exactly those
    references). The forget then names them, all of them at once by that reference, or some by their rows; it is
    refused when the conversation changed since the look. The change names the file (so the summary is retired and
    skipped) and exactly those rows (left out everywhere). Undo brings every one of them back."""
    try:
        look, every = _older_look(rel)
    except life.Unreadable as e:
        return {"ok": False, "why": f"Nothing was changed: {e}."}
    named = [str(p).strip() for p in passages or () if str(p).strip()]
    asked = {"ok": False, "conversation": rel, "title": title, "look": look, "all": every}
    if look and not named:
        return {**asked, "why": (
            f"This older summary does not name its messages, so nothing was changed yet. These are the {len(look)} "
            f'messages of that conversation ("{title}") as the record keeps them now. To forget the whole '
            f"conversation, call again with what {life.name_of(rel)} and passages {every}; to forget only some, name "
            "those (row:<n>:<digest>).")}
    if named == [every] or not (look or named) or (look and set(named) == {item["id"] for item in look}):
        # (all of it at once, or each of its messages named, or nothing of it left to name: the file never read again)
        # Every message of its stretch, those already forgotten one by one too: an undo of one of those never brings it
        # back into a rebuild of the conversation the user forgot whole.
        rows = [{"row": row["row"], "digest": row["digest"]} for row in life.older_stretch(rel)
                if row.get("role") in ("user", "assistant", "worker")]
    elif any(p.startswith("all:") for p in named):
        return {**asked, "why": ("That conversation changed since the look, so nothing was changed: these are its "
                                 f"messages now; to forget all of them, passages {every}.")}
    else:  # (only some: those messages alone, never the conversation whole)
        return _forget_some(rel, title, {row["row"] for row in life.older_stretch(rel)}, named, shown, by, call)
    record = life.record_rows()
    times = [float(record[r["row"] - 1].get("t") or 0) for r in rows]
    try:
        call_of = (_span(head) or {}).get("call", "")
    except (TypeError, ValueError, OverflowError):
        call_of = ""
    return _keep({"id": _new_id(), "at": time.time(), "kind": "forget", "said": f'the conversation "{title}"', "words": "",
                  "file": rel, "title": title, "rows": rows, "passages": [], "messages": [], "by": by, "call": call,
                  "sha": hashlib.sha256(life._file_text(life.life() / rel).encode()).hexdigest(),
                  **({"span": {"call": call_of, "from": min(times), "to": max(times)}} if times else {})})


def _forget_some(rel: str, title: str, own: set[int], named, shown: dict | None, by: str, call: str) -> dict:
    """Some messages of one conversation, named with its summary: those messages alone are forgotten (left out
    everywhere; an older summary holding them is retired and written again without them), never the conversation
    whole. A message of another conversation, or a line of a file, is refused (one message named
    with day 1's file had hidden that whole conversation, and a row of day 3 was taken as day 1's)."""
    found, messages, why = _passages(named, shown)
    if why:
        return {"ok": False, "why": why}
    if found:
        return {"ok": False, "why": ("Name that conversation's messages, as its look gives them (row:<n>:<digest>), "
                                     "not lines of a file. Nothing was changed.")}
    if not messages or any(m["row"] not in own for m in messages):
        return {"ok": False, "why": (f'Name messages of that conversation ("{title}") only, as its look gives them; '
                                     f"{'one of those is not' if messages else 'nothing named is'} one of its messages. "
                                     "Nothing was changed.")}
    count = len(messages)
    done = _keep({"id": _new_id(), "at": time.time(), "kind": "forget",
                  "said": f"what was said in {count} message{'s' if count > 1 else ''} of that conversation ({title})",
                  "words": "", "passages": [], "messages": messages, "by": by, "call": call})
    if done.get("ok") and life._his(life.life() / rel):  # (never rewrite a summary edited by the user)
        done["lines"] = _quietly(_his_lines, rel, messages)
    return done


def _his_lines(rel: str, messages: list[dict]) -> list[dict]:
    """The lines of a summary he edited that share words with these messages (the message was forgotten,
    and his edit still said it, while she said "Kept"): for her to name too, as the lines of his notes."""
    words = set(life._keywords(" ".join(m.get("text", "") for m in messages)))
    every = life._file_lines(rel) or []
    hits = [(len(words & set(life._keywords(line))), n, line) for n, line in enumerate(every, 1)
            if line.strip() and not line.startswith(("#", "- **")) and words & set(life._keywords(line))]
    return [{"id": f"{life.name_of(rel)}:{n}", "path": rel, "line": n, "text": line.strip(), "source": life.cite(rel)}
            for _, n, line in sorted(hits, key=lambda h: (-h[0], h[1]))[:6]]


def _older_look(rel: str) -> tuple[list[dict], str]:
    """An older summary's conversation as a look shows it, and the one reference for all of its messages."""
    look = _conversation(life.older_stretch(rel))
    return look, "all:" + hashlib.sha256(",".join(item["id"] for item in look).encode()).hexdigest()[:16]


def older_look(what: str) -> dict | None:
    """The look an older summary's forget gives, without asking for the forget (the memory page shows it first; nothing
    is changed): {look, all, title}. None when `what` is not an older summary (one of hers is forgotten whole at
    once). Raises life.Unreadable."""
    root = life.life()
    rel = _reference(root, what) if root else ""
    if not rel:
        return None
    text = (root / rel).read_text(errors="replace")
    head = life._summary_meta_text(text)
    if not (life._older(head) and "rows" not in head):
        return None
    look, every = _older_look(rel)
    return {"look": look, "all": every, "title": text.split("\n", 1)[0].lstrip("# ").strip()}


def _conversation(rows: list[dict]) -> list[dict]:
    """A conversation's messages as a look shows them, oldest first: each as it stands now, by its row (one left out is
    not shown: it is already forgotten)."""
    changes, out = life.in_force(), []
    for row in rows:
        if row.get("role") not in ("user", "assistant", "worker"):
            continue
        text = life.row_now(row["row"], str(row.get("text") or ""), changes)
        if text.strip():
            out.append(_said(row, text, 1.0))
    return out


def undo(change_id: str = "", by: str = "voice", call: str = "") -> dict:
    """The change no longer holds (the newest still in force when no id is given): nothing to put back anywhere, since
    no change ever edited a file. Which change is chosen under the list's lock, with its write: a change still being
    written is waited for, never passed over for the one before it (a second "put it back" took the next
    change down, and the door code came back)."""
    try:
        with life.change_lock():
            entry = next((c for c in reversed(life.in_force()) if c["id"] == change_id or not change_id), None)
            if entry is None:
                return {"ok": False, "why": "There is no change of that kind to undo."}
            done = _keep({"id": _new_id(), "at": time.time(), "kind": "undo", "of": entry["id"], "by": by, "call": call})
    except life.Unreadable as e:
        return {"ok": False, "why": f"Nothing was changed: {e}."}
    if done["ok"] and by == "page" and entry["kind"] == "forget":
        from core import relationship
        try:
            when = time.strftime("%-d %b at %H:%M", time.localtime(entry["at"]))
            relationship.append("assistant", f"You undid the request to forget from {when}.", "typed", notice=True)
        except OSError:
            done["warning"] = "Memory was restored, but the chat could not be updated."
    return {**done, "of": entry} if done["ok"] else done


def changes(limit: int = 30) -> list[dict]:
    """What was corrected and forgotten, newest first, each saying whether it still holds, and where the lines it
    names stand now: "moved" when one was edited since (it applies to the lines of that file holding its words),
    "gone" when one is no longer there at all. Raises life.Unreadable."""
    rows = life.ledger()
    undone = {r.get("of") for r in rows if r.get("kind") == "undo"}
    forgotten = [c for c in life.in_force(rows) if c["kind"] == "forget"]
    out = []
    for row in reversed(rows):
        if row.get("edit") or row.get("withdrawn") or row.get("kind") not in ("correct", "forget"):
            continue
        # History and Undo need the id and date, never a second copy of what was withdrawn.
        hidden = row["kind"] == "forget" or any(life._takes_whole(c, row) for c in forgotten)
        shown = {} if hidden else row
        out.append({"id": row["id"], "at": row["at"], "kind": row["kind"], "by": row.get("by", ""),
                    "said": shown.get("said", ""), "words": shown.get("words", ""), "title": shown.get("title", ""),
                    "places": len(row.get("passages", [])) + len(row.get("messages", [])), "undone": row["id"] in undone,
                    "where": _standing_of(row)})
        if len(out) == limit:
            break
    return out


def _standing_of(change: dict) -> str:
    """Where a change's named lines stand now, said truly (an edited line was said to be gone while it
    showed again): "" all as named; "moved" one edited since, its words still in that file and applied there; "edited"
    one edited since so that its words are no longer in it: that line shows again, as it is now, and needs forgetting
    or correcting once more; "gone" one no longer there at all."""
    state = ""
    if any(not life.matches(ref) for ref in change.get("messages", []) + change.get("rows", [])):
        return "stale"
    for passage in change.get("passages", []):
        how, _ = life.placed(passage)
        if how == "exact":
            continue
        lines = life._file_lines(passage.get("path", "")) or []
        words = change.get("words", "")
        if how == "moved" and words and any(life.holds(line, words) for line in lines):
            state = state or "moved"
        elif how == "moved" and any(_alike(line, passage.get("text", "")) for line in lines):
            state = "edited" if state != "gone" else state
        else:
            return "gone"
    return state


def _alike(line: str, named: str) -> bool:
    """A line that is most of a named line's words (an edit of it, not a different note): for what the page says."""
    theirs = {w for w in re.findall(r"\w{3,}", named.casefold())}
    if not theirs:
        return False
    return len(theirs & set(re.findall(r"\w{3,}", line.casefold()))) / len(theirs) >= 0.6


def inspect(about: str, limit: int = 40, now=(), whole: bool = False, *, issues: set[str] | None = None) -> list[dict]:
    """Every place in her memory that bears on `about`, as it stands now, item by item: her standing view, saved
    notes, conversation summaries, sensitive files, then originals and what was said in conversation. Each item:
    {id (a place a change names: name:line for a line of a Life file, a summary named by its date and short id,
    life.name_of; row:<n>:<digest> for a message, its row in the record), kind, path (its place in Life), line,
    source, date, text, score}. The word match (every line holding a word of it) and the nearest by meaning; it reads,
    it never changes. A passage found by meaning is offered by its own lines, never by its title, a heading or a
    summary's bookkeeping ("Choosing a new sofa" and "Unresolved questions" were offered as places
    still keeping a fact): by its first line of words, unless the word match found a line of it already; whole: by
    every line of words in it (for a judge of which say it: still_kept). now: the rows of his own words in this turn
    (the request being made): each holding a word of it comes after everything else, marked "now", never left out
    ("My door code is 1234. Actually, forget that." was refused as held nowhere)."""
    root = life.life()
    if not root or not about.strip():
        return []
    with life.one_pass():  # (a look reads the change list, the record and each summary once)
        return _inspect(root, about, limit, set(now), whole, issues)


def _worded(rel: str, number: int, line: str) -> bool:
    """A line that says something of its own: not empty, not a title or a heading (a passage's label), not a summary's
    bookkeeping, not an empty section's "none" (Light's summary format)."""
    bare = life.LEAD.sub("", line.strip(), count=1).strip()
    return bool(bare) and not life.HEADING.match(line) and not (life.kind_of(rel) == "core" and life.core_title(line)) \
        and not life.bookkeeping(rel, number, line) and bare.casefold() not in ("none", "none.") \
        and not line.startswith(("- **row digests:**", "- **rows:**"))


def _look_text(text: str) -> str:
    return life.cut(life.LEAD.sub("", text.strip(), count=1).strip() or text.strip(), 400)


def _inspect(root: Path, about: str, limit: int, now: set[int], whole: bool = False,
             issues: set[str] | None = None) -> list[dict]:
    words, items, changes_now, also = life._keywords(about), {}, life.in_force(), set()
    gone = life.skipped(changes_now)
    if words:
        found = life.rg(["-i", "-n", "-w", "--no-ignore", "-g", "*.md", "-g", "*.txt", "--max-count", "40",
                         *[part for word in words for part in ("-e", word)], str(root)], issues=issues).splitlines()
        for raw in found:
            path, _, rest = raw.partition(":")
            number, _, text = rest.partition(":")
            if not number.isdigit():
                continue
            rel = str(Path(path).relative_to(root))
            low = text.casefold()
            score = sum(1 for w in words if re.search(rf"(?<!\w){re.escape(w)}(?!\w)", low)) / len(words)
            items[(rel, int(number))] = score
    for hit in nearest(about, k=8, timeout=2.0, spans=True):
        score, rel, line, end = hit[0], hit[1], hit[2], hit[4] if len(hit) > 4 else hit[2]
        if score < DEEP_NEAR:
            continue
        every = life._file_lines(rel) or []
        own = [n for n in range(line, min(end, len(every)) + 1) if _worded(rel, n, every[n - 1])]
        if not own:
            continue
        covered = any((rel, n) in items for n in own)  # (a line of it the words found stands for it)
        if not whole:
            if not covered:
                items[(rel, own[0])] = score
            continue
        for n in own:  # (every line of it; those beyond its one line above are "also": put to a judge, else not shown)
            if (rel, n) not in items:
                items[(rel, n)] = score
                if covered or n != own[0]:
                    also.add((rel, n))
    out = []
    for (rel, line), score in items.items():
        kind = life.kind_of(rel)
        if kind == "other" or rel in gone or life.superseded(rel):
            continue
        if issue := life.source(rel, root).get("unreadable"):
            out.append({"id": life.name_of(rel, root), **_place(root, rel), "text": f"This summary cannot be read: {issue}.",
                        "unreadable": issue, "score": round(score, 3)})
            continue
        every = life._file_lines(rel)
        if every is None:
            life._search_problem("a matching file could not be read", issues)
            continue
        if not 0 < line <= len(every):
            continue  # the line is no longer there
        raw = every[line - 1]  # the line as it is in the file now
        if kind == "core" and (life.core_title(raw) or life.HEADING.match(raw)):
            continue  # (a title of what is kept in mind is the runtime's, never a place to change)
        if life.bookkeeping(rel, line, raw) or raw.startswith(("- **row digests:**", "- **rows:**")):
            continue  # (a summary's own bookkeeping says nothing about the user)
        text = life.current(raw, 0.0, changes_now, rel, first=line)
        if not text.strip():
            continue
        place = _place(root, rel, line)
        if head := life.HEADING.match(raw):  # (a title or a heading its words found: said to be one, never alone)
            place["source"] = (("the title of " if len(head.group(1)) == 1 else "a heading in ")
                               + ("a " if kind == "summary" else "") + place["source"])
        out.append({"id": f"{life.name_of(rel, root)}:{line}", **place, "text": _look_text(text),
                    "mark": life.line_mark(raw), "score": round(score, 3), **({"also": True} if (rel, line) in also else {})})
    said = _said_words(words, now)
    out += [i for i in said if not i.get("now")][:10]
    out.sort(key=lambda i: (-i["score"], ORDER.get(i["kind"], 9), -(_stamp(i["date"]))))
    # (the lines "also" put to a judge never take the room of what a look gives: they come after it)
    return ([i for i in out if not i.get("also")][:limit] + [i for i in out if i.get("also")]
            + [i for i in said if i.get("now")])


def _stamp(date: str) -> float:
    import datetime as dt
    try:
        return dt.datetime.fromisoformat(date).timestamp()
    except ValueError:
        return 0.0


def _said_words(words: list[str], now=(), rows: set[int] | None = None) -> list[dict]:
    """What was said in conversation that holds these words, newest first, as it stands now (never edited), each a place
    a change names by its row (row:<n>). His own words of this turn (`now`) come last, oldest first, marked "now":
    never counted against the others' room. rows: only these rows of the record, every one of them that holds a word
    (the messages a new conversation picks up: still_kept)."""
    if not words:
        return []
    out, mine, changes = [], [], life.in_force()
    first = min(now) if now else 0
    for row in reversed(life.numbered()):
        if rows is not None:
            if row["row"] not in rows:
                continue
        elif len(out) == 20 and (not now or row["row"] < first):
            break
        this_turn = row["row"] in now
        if row.get("role") not in ("user", "assistant", "worker") or (rows is None and len(out) == 20 and not this_turn):
            continue
        text = life.row_now(row["row"], str(row.get("text") or ""), changes)
        if not text.strip():
            continue
        if row.get("role") == "worker":  # (a Worker's result by its plain words: its own form never matches a word)
            text = work_words(text)
        score = sum(1 for w in words if re.search(rf"(?<!\w){re.escape(w)}(?!\w)", text.casefold())) / len(words)
        if not score:
            continue
        if this_turn:
            mine.append({**_said(row, text, score * 0.9), "now": True, "source": "you said it just now, in this very request"})
        else:
            out.append(_said(row, text, score * 0.9))
    return out + mine[::-1]


def _said(row: dict, text: str, score: float, *, whole=False) -> dict:
    """One message as a look shows it: its full reference (row:<n>:<digest>), who said it, where and when, its words as
    they stand now; a Worker's result as a result of background work, in plain words (work_words)."""
    import datetime as dt
    who = "a notice the app showed" if row.get("notice") else "heard nearby" if row.get("heard") else {
        "user": "you said", "assistant": "Viventium AI said", "worker": "a result of background work"}.get(row.get("role"), "said")
    where = {"telegram": "on Telegram", "typed": "in the chat", "call": "on a call"}.get(row.get("channel"), "")
    when = dt.datetime.fromtimestamp(float(row.get("t") or 0))
    return {"id": f"row:{row['row']}:{row['digest']}", "mark": row["digest"], "kind": "conversation", "path": "",
            "line": None, "source": f"{who} {where}, {when:%-d %b %Y}".replace("  ", " "),
            "date": when.date().isoformat(), "score": round(score, 3),
            **({"whole": True} if whole else {}),
            "text": life.cut(work_words(text) if row.get("role") == "worker" else text, len(text) if whole else 400)}


# A Worker's result as her record keeps it (brain/queen._result and Workers._failed write it): 'The background work for
# "<user request>" (job <id>) finished: <what it found>[ Files it made or changed, on this Mac: <paths> (a Worker cannot
# send anything to their chat).]', or "needs their answer to go on: …", "ended as <state>: …", "could not start (…).".
_WORK = re.compile(r'The background work for "(?P<asked>.*)" (?:\(job [^)]*\) )?(?P<how>finished: |needs their answer to '
                   r'go on: |ended as (?P<state>[\w-]+): |could not start\b)(?P<rest>.*)\Z', re.S)
_MADE = re.compile(r"\s*Files it made or changed, on this Mac: (?P<files>.*?) \(a Worker cannot send anything to their "
                   r"chat\)\.(?:\n\nFor reference, what the files it made hold.*)?\s*\Z", re.S)  # (brain/queen._held)
_SOUGHT = re.compile(r" \((?:these \d+ )?in your own working folder: [^)]*\)")  # (brain/queen._places_of)
_LOCAL = re.compile(r"\[([^\]]*)\]\(https?://(?:127\.0\.0\.1|localhost)[:/][^)]*\)|https?://(?:127\.0\.0\.1|localhost)[:/]\S*")


def work_words(text: str) -> str:
    """A Worker's result in plain words, as the memory page and her looks show it: what was asked and what came of it,
    the names of the files it made, never its job id, an address on this Mac or a path ('The background
    work for "Compare the train times at http://127.0.0.1:9000/..." (job call_...) finished' was once offered on the page)."""
    def plain(words: str) -> str:
        return " ".join(_LOCAL.sub(lambda m: m.group(1) or "", words).split())
    m = _WORK.match((text or "").strip())
    if not m:
        return plain(text or "")
    rest, files = _SOUGHT.sub("", m.group("rest")), []
    if made := _MADE.search(rest):
        files = [Path(f.strip()).name for f in made.group("files").split(",") if f.strip()]
        rest = rest[:made.start()]
    how = m.group("how")
    came = (f"Found: {plain(rest)}" if how.startswith("finished") else f"It asks: {plain(rest)}" if how.startswith("needs")
            else f"It ended as {m.group('state')}: {plain(rest)}" if m.group("state") else "It could not start.")
    return (f"Asked: “{plain(m.group('asked'))}”. {came}" + (f" It made {', '.join(files)}." if files else "")).strip()


LOOK_PAGE = 30  # messages of one conversation her look lists (a 240-turn call was 60,803 characters)


def reminders(what: str) -> list[dict]:
    """An instruction to remind is independent. Offer it for explicit cancellation, never silently stop it."""
    from core import schedules
    if not what:
        return []
    return [{"id": "reminder:" + item["id"], "mark": life.line_mark(item.get("set", "") + item["what"]),
             "kind": "reminder", "path": "", "text": item.get("words") or item["what"],
             "source": "A reminder you set"}
            for item in schedules.upcoming()
            if any(text and (life.holds(what, text) or life.holds(text, what))
                   for text in (item.get("words"), item.get("what")))]


def told(receipt: dict) -> str:
    """A change's receipt as she reads it, to say in her own words: what she will do from now on, where it was noted,
    what else holds the same words, that their own notes are not changed, and how to undo."""
    def where(places: list[dict], most: int = 5) -> str:
        return "; ".join(f"{p['id']} ({life.theirs(p['source'])}): {p['text'] if p.get('whole') else p['text'][:160]}" if p.get("id") else
                         f"{life.theirs(life.cite(p['path']))} ({life.name_of(p['path'])}:{p['line']})"
                         for p in places[:most])  # (a summary by its date and short id, never its file: life.name_of)

    if receipt.get("conversation") and not receipt.get("ok"):  # (an older conversation's look: a page of its messages)
        look = receipt.get("look", [])
        more = (f"\n(The first {LOOK_PAGE} of its {len(look)} messages are shown; passages {receipt['all']} names every "
                "one of them.)" if len(look) > LOOK_PAGE else "")
        return receipt["why"] + "".join(f"\n- {p['id']} ({life.theirs(p['source'])}): {life.cut(p['text'], 160)}"
                                        for p in look[:LOOK_PAGE]) + more
    warning = f" {receipt['warning']}" if receipt.get("warning") else ""
    if receipt.get("look") is not None and not receipt.get("ok"):  # (every place of the look, for her to name)
        return receipt["why"] + (" Where it is: " + where(receipt["look"], len(receipt["look"])) + "."
                                 if receipt["look"] else "") + warning
    if not receipt.get("ok"):
        return receipt.get("why", "That could not be changed.")

    tail = (" Their own notes are not changed by this. Tell them in a few words what you will do from now on, and that "
            f'"put it back" undoes it. Change id {receipt["id"]}.')
    if "of" in receipt:  # an undo
        was = receipt["of"]
        if was["kind"] == "correct":
            return (f'Put back: you no longer go by "{was.get("said")}"; what was there before holds again. Tell them in '
                    "a few words.")
        return (f'Put back: you may bring up {was.get("said") if was.get("file") else chr(34) + was.get("said", "") + chr(34)} '
                "again. Tell them in a few words.")
    if receipt.get("kind", "forget") == "forget":
        tail += " Their backups stay as they are. A Worker they send can still read their notes."
        if reminders(receipt.get("words", "")):
            tail += " A reminder still stands. Ask if they want to cancel it."
    if receipt.get("file"):
        return ("Kept: you will not bring up anything from the conversation again. Its summary stays "
                "in their Life, and you no longer read it." + tail)
    if receipt.get("lines"):  # (the user's summary edit still covers these messages)
        return ("Noted for what was said in that message, but their own edited copy of that conversation's summary "
                "still says it, and is read as it is: it is not forgotten yet. Name its lines too, now, in another "
                f"forget with what and these places, before you tell them it is forgotten: {where(receipt['lines'])}.")
    if receipt.get("already"):
        tail = " It was already noted, the same way: nothing more was needed." + tail
    count = len(receipt["passages"]) + len(receipt.get("messages", []))
    named = (f" Noted on {count} place(s)" + (f": {where(receipt['passages'])}" if receipt["passages"] else "") + "."
             if count else "")
    also = (" Also holding those words, not named (name them too if they are about the same thing, with the change id "
            f"as replaces for a correction): {where(receipt['also'], len(receipt['also']))}." if receipt.get("also") else "")
    if receipt.get("from"):  # (a summary's line, in its own words: the message that said it is still there)
        also += (" That is a line of a summary of a conversation, in the summary's own words: the message it came from is "
                 "still in what was said, unchanged, and would be summarized again from. These may be it (name the ones "
                 "that said it too, now, by their full row:<n>:<digest>"
                 + (", with the change id as replaces" if receipt["kind"] == "correct" else "")
                 + f"): {where(receipt['from'], len(receipt['from']))}.")
    if receipt["kind"] == "correct":
        was = f' (instead of "{receipt["words"]}")' if receipt.get("words") else ""
        return f'Kept: from now on you go by "{receipt["said"]}"{was}.' + named + also + warning + tail
    if kept := receipt.get("remaining"):
        also += " Still in the conversation: " + where(kept, len(kept))
    return ("Kept: leave out the named words at the named places." + named + also + warning
            + " If they want it deleted from their own notes, that is a separate request, for a Worker (hand_off_to)."
            + tail)


def status(*, page: bool = False) -> dict:
    """What her memory runs on now, each part with its own state (they fail on their own): the Life folder; the
    search by meaning (its index, its model); the conversation record and the days a new conversation carries; the
    standing view and when it was written; the change list."""
    import datetime as dt
    from core import relationship
    root = life.life()
    core_file = root / "Views" / life.CORE_NAME if root else None
    try:
        record = len(life.record_rows())
    except OSError:
        record = 0
    index = stats(page=page) if root else {"index": False}
    model = bool(index.pop("model_ready", False))
    built = life.core_applied(core_file) if core_file and core_file.exists() else 0  # (whole, or a section since)
    return {"life": bool(root), "index": index, "meaning": bool(model and index.get("vector_bytes")),
            "model": model,
            "record": record, "carried_days": relationship.RECENT_SPAN / 86400,  # (a new conversation's span: core/relationship.recent)
            "core": dt.datetime.fromtimestamp(built).isoformat(timespec="minutes") if built else "",
            "core_due": bool(root and life.core_is_stale()) if built else False, **_list_state()}


def _list_state() -> dict:
    try:
        return {"changes": len([c for c in life.ledger() if not c.get("edit") and c.get("kind") in ("correct", "forget")])}
    except life.Unreadable as e:
        return {"changes": 0, "unreadable": str(e)}


def stats(*, page: bool = False) -> dict:
    if not INDEX.exists():
        return {"index": False}
    try:
        return _stats(page)
    except sqlite3.DatabaseError as e:
        if not _to_make_again(e):
            raise
        return {"index": False}


def _stats(page: bool = False) -> dict:
    with closing(_open()) as db:  # (as every reader: while its writer holds it, or was cut in the middle, it waits or puts it right)
        db.execute("BEGIN")
        meta = dict(db.execute("SELECT key, value FROM meta"))
        current = (meta.get("model") == EMBED_MODEL and meta.get("life") == str(life.life())
                   and meta.get("chunker") == CHUNKER)
        width = _expected_size(db)
        # (two lookups, one at each end: min and max in one visit every vector. An index made before has no widths yet:
        # the page goes by what its writer noted, and the writer lays them at its next look)
        if page:
            laid = db.execute("SELECT 1 FROM sqlite_master WHERE type='index' AND name='chunks_width'").fetchone()
            low, high = (db.execute(f"SELECT {end}({_WIDTH}) FROM chunks INDEXED BY chunks_width").fetchone()[0]
                         for end in ("min", "max")) if laid else (width, width)
        else:  # the full diagnostic still reads the actual vectors, including damaged pages
            low, high = db.execute("SELECT min(CASE WHEN typeof(vec)='blob' THEN length(vec) ELSE 0 END), "
                                   "max(length(vec)) FROM chunks WHERE vec IS NOT NULL").fetchone()
        ready = (current and os.environ.get("MEMORY_EMBED") != "off" and (low is None or low == high == width)
                 and bool(meta.get("embedding_server")) and meta["embedding_server"] == _server_id())
        return {"files": db.execute("SELECT count(*) FROM files").fetchone()[0],
                "passages": db.execute("SELECT count(*) FROM chunks").fetchone()[0],
                "model": meta.get("model", ""), "model_ready": ready,
                "vector_bytes": width if width and low == high == width else 0,
                "bytes": INDEX.stat().st_size}


def _refresh_command(options: list[str]) -> int:
    result = refresh(seconds=60, vectors=False) if "--words" in options else refresh()
    print(json.dumps(result))
    if "--require-model" in options and (result.get("busy") or result.get("life") is False or result.get("more")
                                         or "vectors" in result or not stats().get("model_ready")):
        return 1  # Local keeps word search and retries meaning on the next keeper pass.
    return 0


if __name__ == "__main__":  # python -m core.memory refresh | stats | search "<query>"
    import sys
    if sys.argv[1] == "refresh":
        sys.exit(_refresh_command(sys.argv[2:]))
    elif sys.argv[1] == "stats":
        print(json.dumps(stats()))
    elif sys.argv[1] == "search":
        hits = nearest(" ".join(sys.argv[2:]), k=6)
        print("\n\n".join(f"[{path}:{line}] ({score:.2f})\n{text[:500]}" for score, path, line, text in hits)
              or "Nothing found by meaning. Is the index built (python -m core.memory refresh)?")
