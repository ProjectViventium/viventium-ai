"""Her face's driver: what she feels, as one short word to every page of theirs, as it happens.

Two feeds. Fast: the marks she writes in her reply, her own expression (OWN: silent, brain/prompts/light/own_face.md) and
her voice's sounds ([laugh], [sigh]), shown when that word is really played (Played).
Smart: what her Feelings commit about their words (felt), and her levels, the lasting state. No model, no words, no
waiting: whatever goes wrong here, her answer never knows. What a word looks like is the page's (call/ui/lib/soul).

    kinds    surprise angry sad sigh stressed laugh heart spark, in size 1 small, 2 clear, 3 strong
    on the wire   "feel:<kind>:<size>" on the room's topic viv.soul (call/agent.py RoomActivity)
"""
import contextlib
import re
from collections import deque

from livekit.agents.voice import io

from speech import delivery

KINDS = ("surprise", "angry", "sad", "sigh", "stressed", "laugh", "heart", "spark")

# The marks her voices document (brain/prompts/feelings: xAI's tags, Chatterbox's tokens) that are a feeling. The others
# are breath, timing and manner; a groan too: she gives it to a pun. Never a word she says, and never a word of theirs.
MARKS = {"[laugh]": ("laugh", 2), "[giggle]": ("laugh", 2), "[chuckle]": ("laugh", 1), "[cry]": ("sad", 3),
         "[sigh]": ("sigh", 1), "[sniff]": ("sad", 1), "[gasp]": ("surprise", 2)}

# Her own expression, the closed set her instructions name: only for her face, never a sound. Taken out of what is shown,
# said and kept as every mark is (brain/queen.py CONTROLS).
OWN = {"[surprised]": ("surprise", 2), "[happy]": ("spark", 2), "[amused]": ("laugh", 2), "[touched]": ("heart", 2),
       "[sad]": ("sad", 2), "[worried]": ("stressed", 2), "[angry]": ("angry", 2)}
_WORDS = "(?:" + "|".join(mark[1:-1] for mark in OWN) + ")"
MARK = rf"\[{_WORDS}(?:, ?{_WORDS})*\](?!\()"  # (two in one go too; "[Happy](address)" is a link of hers)
_OWN = re.compile(MARK + r"[ \t]*", re.I)
_OPENS = re.compile(rf"(?:{MARK}\s*)*", re.I)
_BEGUN = re.compile(r"\[[a-z, ]{0,24}\]?", re.I)


def unmarked(text: str) -> str:
    """Her words exactly as she wrote them, without a mark for her face."""
    return _OWN.sub("", text)


class Opening:
    """The first characters of her reply. Two things are looked for exactly there: her voice's private direction
    (speech/delivery.py) and a tool's name written out (names; called: whether words are such a call). Where one follows
    her opening mark, it goes first, and is found as ever. Nothing else waits here: a bracket still open is held by every
    reader of her words anyway."""

    def __init__(self, names=(), called=lambda words: False) -> None:
        self.names, self.called, self.held, self.done = names, called, "", False

    def feed(self, words: str) -> str:
        if self.done:
            return words
        self.held += words
        return self._read()

    def finish(self) -> str:
        return "" if self.done else self._read(last=True)

    def _read(self, last: bool = False) -> str:
        head = self.held.lstrip()
        marks = _OPENS.match(head).group(0)
        rest = head[len(marks):]
        if not last and (not rest or _BEGUN.fullmatch(rest)):
            return ""  # (nothing yet, or one more mark: what comes after it decides)
        if not marks:
            return self._go(self.held)
        if rest.startswith(delivery.OPEN):
            way, closed, words = rest.partition(delivery.CLOSE)
            waits = not words.strip() if closed else "\n" not in rest and len(rest) <= delivery.LIMIT + len(delivery.OPEN)
            if waits and not last:
                return ""
            return self._go(f"{way}{closed}\n{marks.rstrip()} {words.lstrip()}" if closed else rest)
        begun, name = len(rest) > 1 and delivery.OPEN.startswith(rest), rest.strip("`'\" ").lower()
        if not last and (delivery.OPEN.startswith(rest) or any(one.startswith(name) for one in self.names)):
            return ""  # (it may still become one)
        return self._go(rest if begun or self.called(rest) else self.held)

    def _go(self, words: str) -> str:
        self.held, self.done = "", True
        return words


def opened(source):
    """A line said as it is (her hello: whole, or a stream still being written), its first characters in order."""
    opening = Opening()
    if isinstance(source, str):
        return opening.feed(source) + opening.finish()

    async def streamed():
        async with contextlib.aclosing(source):
            async for piece in source:
                if words := opening.feed(piece):
                    yield words
            if words := opening.finish():
                yield words
    return streamed()


# What her Feelings said moved her (brain/feelings_kernel.py: cause, and band and way) -> what her face does. The first row
# that fits a message is its one reaction: the kind decides, how strongly she was moved only sets the size. A slight move
# shows, small, where its cause names a surprise or a loss (the last two rows); any other moves her levels, and that is all.
# Nor is being watchful a reaction, as at a question back: it is anger or worry once her mood falls with it, or once it is strong.
UP, DOWN, ANY = "up", "down", None
FELT = (("surprise", ("surprise",), (), 2),
        ("angry", ("conflict",), (("vigilance", UP),), 3),
        ("angry", ("conflict",), (("mood", DOWN),), 2),
        ("sad", ("loss", "setback"), (("mood", DOWN), ("connection", DOWN), ("drive", DOWN)), 2),
        ("stressed", ("risk_or_boundary", "uncertainty"), (("vigilance", UP),), 3),
        ("stressed", ("risk_or_boundary", "uncertainty"), (("mood", DOWN),), 2),
        ("sad", ANY, (("mood", DOWN),), 2),
        ("laugh", ("playful_exchange",), (("play", UP), ("mood", UP)), 2),
        ("heart", ("connection_bid", "care_signal", "praise"), (("care", UP), ("connection", UP), ("mood", UP)), 2),
        ("spark", ("progress", "praise", "new_information"), (("mood", UP), ("energy", UP), ("drive", UP)), 2),
        ("surprise", ("surprise",), (), 1),
        ("sad", ("loss", "setback"), (("mood", DOWN),), 1))
SIZE = {"slight": 1, "clear": 2, "strong": 3}


def felt(moved: list[dict]) -> tuple[str, int] | None:
    """The one reaction of what her Feelings committed for one message (typed moves: band, direction, strength, cause)."""
    wary = any((m["band"], m["direction"]) == ("vigilance", UP) and m["strength"] != "slight" for m in moved)
    for kind, causes, moves, least in FELT:
        if kind == "angry" and not wary:  # (somebody's quarrel, told to her, saddens her)
            continue
        size = max((SIZE[m["strength"]] for m in moved if (causes is ANY or m["cause"] in causes) and
                    (not moves or any((m["band"], m["direction"]) == move for move in moves))), default=0)
        if size >= least:
            return kind, size
    return None


class Line:
    """One reply as it is written: how long its shown words are, and where its marks stand in them."""

    def __init__(self, played: "Played") -> None:
        self.played, self.text, self.marks, self.own, self.first = played, "", deque(), None, None

    def words(self, piece: str) -> None:
        if not self.text and piece.strip():
            self.played.lines.append(self)
        self.text += "".join(piece.split())

    def mark(self, mark: str) -> None:
        here, own = len(self.text), OWN.get(re.split("[],]", mark.lower())[0] + "]")
        if not (shows := own or MARKS.get(mark.lower())):
            return
        # At one place what she says her face does stands, the first she says; her voice's sound there is only heard, or
        # makes the same feeling stronger.
        stands = self.own[1] if self.own and self.own[0] == here else None
        if stands and (own or shows[0] != stands[0] or shows[1] <= stands[1]):
            return
        if own or stands:
            while self.marks and self.marks[-1][0] == here:
                beside = self.marks.pop()[1]
                shows = beside if beside[0] == shows[0] and beside[1] > shows[1] else shows
            self.own = here, shows
        if self.text or not (own or shows[0] == "surprise"):
            self.marks.append((here, shows))
        elif self.first != shows:  # (it opens her reply: seen before she is heard)
            self.first = shows
            self.played.show(*shows)

    def end(self) -> None:
        if not self.text:  # (only a sound: no word of it will be played)
            for _, shows in self.marks:
                self.played.show(*shows)
        with contextlib.suppress(Exception):  # (typed: a mark after the last word, which has already been shown)
            self.played.follow("")


class Played(io.TextOutput):
    """Her words as they are really played: LiveKit paces them to her voice for the captions and hands each piece on here
    (typed chat: as they appear). Spaces are never counted, so a caption's own spacing moves nothing."""

    def __init__(self, show, next_in_chain: io.TextOutput | None = None) -> None:
        super().__init__(label="Soulface", next_in_chain=next_in_chain)
        self._show, self.lines, self.now, self.heard = show, deque(maxlen=8), None, ""

    def show(self, kind: str, size: int) -> None:
        with contextlib.suppress(Exception):  # never in the way of her words
            self._show(kind, size)

    def line(self) -> Line:
        return Line(self)

    async def capture_text(self, text: str) -> None:
        with contextlib.suppress(Exception):
            self.follow("".join(text.split()))
        if self.next_in_chain:
            await self.next_in_chain.capture_text(text)

    def follow(self, piece: str) -> None:
        self.heard += piece
        if self.now is None and self.heard:
            # (the newest that begins so: an older one still here was cut off before its first word, and never plays)
            self.now = next((line for line in reversed(self.lines) if line.text.startswith(self.heard[:len(line.text)])), None)
            if self.now:
                self.lines.clear()
        while self.now and self.now.marks and self.now.marks[0][0] <= len(self.heard):
            self.show(*self.now.marks.popleft()[1])

    def flush(self) -> None:
        self.now, self.heard = None, ""
        if self.next_in_chain:
            self.next_in_chain.flush()
