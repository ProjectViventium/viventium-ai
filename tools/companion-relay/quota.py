"""One locked, durable, prepaid payload allowance shared by all routes."""
from array import array
import asyncio
from datetime import datetime, timezone
import fcntl
from hashlib import blake2b
import math
import os
from pathlib import Path
import stat
import zlib

LIMIT = 60_000_000_000  # the ceiling: the record below holds eleven digits


def affordable(usd, fixed, per_gb, overhead=1.15):
    """The payload bytes a month's money cap buys: the cap less the host's own monthly price, at the outbound price
    per GB, with room for transport headers and TLS. Never above LIMIT; a cap at or below the host's price buys none."""
    if not (all(map(math.isfinite, (usd, fixed, per_gb, overhead))) and per_gb > 0 and fixed >= 0 and overhead >= 1):
        raise ValueError("invalid relay budget")
    return max(0, min(LIMIT, int((usd - fixed) / per_gb / overhead * 1e9)))


def budget(env=os.environ):
    """RELAY_MONTHLY_USD (default 50), RELAY_FIXED_USD (the host, default 18), RELAY_USD_PER_GB (default 0.087)."""
    return affordable(float(env.get("RELAY_MONTHLY_USD", "50")), float(env.get("RELAY_FIXED_USD", "18")),
                      float(env.get("RELAY_USD_PER_GB", "0.087")))
BLOCK = 1024 * 1024
SHARES = 20  # on a relay open to every Mac, no single one uses more than a twentieth of the month
STORE = Path("/home/data")


def utc_month():
    now = datetime.now(timezone.utc)
    return now.year * 100 + now.month


def record(month, reserved):
    line = f"v1 {month:06d} {reserved:011d}".encode("ascii")
    return line + b" " + f"{zlib.crc32(line):08x}\n".encode("ascii")


class Quota:
    """Reserve a block on disk *before* any of its bytes can be forwarded.

    A crash loses unused credit. A bad, locked or partially written state
    never grants a fresh allowance. Only the first directory creation can
    initialize an empty state file.

    share: the most one Mac may use of the month (all of it when not given). What each has used is kept in memory only,
    in a fixed table under a mark made with this start's own salt: no Mac's key and no address is stored, and a restart
    counts anew. Whoever asks says its marks, each with the shares it may use (the Mac 1, all behind one address more).
    """
    def __init__(self, root=STORE, *, limit=LIMIT, block=BLOCK, month=utc_month, share=None):
        self.limit, self.block, self.clock = limit, block, month
        self.share = limit if share is None else share
        self.salt, self.used = os.urandom(16), array("Q", bytes(8 << 16))
        self.credit = 0
        self.failed = False
        self.pending = None
        self.fd = None
        directory = Path(root) / "relay-quota"
        self.path = directory / "state"
        try:
            directory.mkdir(mode=0o700, parents=True)
            first = True
        except FileExistsError:
            first = False
        if not stat.S_ISDIR(directory.lstat().st_mode):
            raise OSError("quota directory unavailable")
        flags = os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK
        if first:
            flags |= os.O_CREAT | os.O_EXCL
        self.fd = os.open(self.path, flags, 0o600)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._check_file()
            if first:
                self.month, self.reserved = self.clock(), 0
                self._store(self.month, self.reserved)
            else:
                self.month, self.reserved = self._read()
                if self.month > self.clock():
                    raise OSError("quota clock moved backwards")
        except BaseException:
            os.close(self.fd)
            self.fd = None
            raise

    def _check_file(self):
        info = os.fstat(self.fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or not os.path.samestat(info, self.path.lstat())):
            raise OSError("quota file unavailable")

    def _read(self):
        raw = os.pread(self.fd, 64, 0)
        try:
            _, date, size, _ = raw.split(b" ")
            month, reserved = int(date), int(size)
            if (month < 197001 or not 1 <= month % 100 <= 12
                    or not 0 <= reserved <= max(LIMIT, self.limit) or raw != record(month, reserved)
                    or os.fstat(self.fd).st_size != len(raw)):
                raise ValueError
        except ValueError:
            raise OSError("quota state corrupt") from None
        return month, reserved

    def _store(self, month, reserved):
        data = record(month, reserved)
        if os.pwrite(self.fd, data, 0) != len(data):
            raise OSError("quota write incomplete")
        os.fsync(self.fd)
        if self._read() != (month, reserved):
            raise OSError("quota not durable")

    def _commit(self, month, reserved):
        self._check_file()
        if self._read() != (self.month, self.reserved):
            raise OSError("quota state changed")
        self._store(month, reserved)

    async def _reserve(self, month):
        try:
            previous = self.reserved if self.month == month else 0
            amount = min(self.block, self.limit - previous)
            if self.month != month:
                self.credit = 0
                self.used = array("Q", bytes(8 << 16))
            await asyncio.to_thread(self._commit, month, previous + amount)
            self.month, self.reserved = month, previous + amount
            self.credit += amount
        except Exception:
            self.failed = True
        finally:
            self.pending = None

    def mark(self, name):
        return int.from_bytes(blake2b(name.encode(), key=self.salt, digest_size=2).digest())

    def _within(self, size, marks):
        return all(self.used[mark] + size <= self.share * shares for mark, shares in marks)

    def available(self, marks=()):
        month = self.clock()
        if month < self.month:
            self.failed = True
        return (not self.failed and self.fd is not None
                and (self.month != month or self._within(1, marks)
                     and (self.credit > 0 or self.reserved < self.limit)))

    async def debit(self, size, marks=()):
        if type(size) is not int or size <= 0 or size > self.limit:
            return False
        while self.available(marks):
            current = self.clock()
            if self.pending is None:
                if current == self.month and not self._within(size, marks):
                    return False
                if current == self.month and self.credit >= size:
                    self.credit -= size
                    for mark, _ in marks:
                        self.used[mark] += size
                    return True
                if current == self.month and self.limit - self.reserved + self.credit < size:
                    return False
                self.pending = asyncio.create_task(self._reserve(current))
            # A disconnected peer cannot cancel another peer's durable write.
            await asyncio.shield(self.pending)
        return False

    async def close(self):
        if self.pending:
            await asyncio.shield(self.pending)
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None
