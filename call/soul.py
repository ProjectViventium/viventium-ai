"""Her face's driver: what she feels, as one short word to every page of theirs, as it happens.

Two feeds. Fast: the marks she writes for her voice ([laugh], [sigh]), shown when that word is really played (Played).
Smart: what her Feelings commit about their words (felt), and her levels, the lasting state. No model, no words, no
waiting: whatever goes wrong here, her answer never knows. What a word looks like is the page's (call/ui/lib/soul).

    kinds    surprise angry sad stressed laugh heart spark, in size 1 small, 2 clear, 3 strong
    on the wire   "feel:<kind>:<size>" on the room's topic viv.soul (call/agent.py RoomActivity)
"""
import contextlib
from collections import deque

from livekit.agents.voice import io

KINDS = ("surprise", "angry", "sad", "stressed", "laugh", "heart", "spark")

# The marks her voices document (brain/prompts/feelings: xAI's tags, Chatterbox's tokens) that are a feeling. The others
# are breath, timing and manner. Never a word she says, and never a word of theirs.
MARKS = {"[laugh]": ("laugh", 2), "[giggle]": ("laugh", 2), "[chuckle]": ("laugh", 1), "[cry]": ("sad", 3),
         "[sigh]": ("sad", 1), "[groan]": ("sad", 1), "[sniff]": ("sad", 1), "[gasp]": ("surprise", 2)}

# What her Feelings said moved her (brain/feelings_kernel.py: cause, and band and way) -> what her face does. The first row
# that fits a message is its one reaction: the kind decides, how strongly she was moved only sets the size. A slight move
# shows for the first three they asked to see; for the others her levels move, and that is all.
UP, DOWN, ANY = "up", "down", None
FELT = (("surprise", ("surprise",), (), 1),
        ("angry", ("conflict",), (("vigilance", UP),), 2),
        ("sad", ANY, (("mood", DOWN),), 1),
        ("sad", ("loss", "setback"), ((ANY, DOWN),), 1),
        ("stressed", ("risk_or_boundary", "uncertainty"), (("vigilance", UP),), 2),
        ("laugh", ("playful_exchange",), (("play", UP), ("mood", UP)), 1),
        ("heart", ("connection_bid", "care_signal", "praise"), (("care", UP), ("connection", UP), ("mood", UP)), 2),
        ("spark", ("progress", "praise", "new_information"), (("mood", UP), ("energy", UP), ("drive", UP)), 2))
SIZE = {"slight": 1, "clear": 2, "strong": 3}


def felt(moved: list[dict]) -> tuple[str, int] | None:
    """The one reaction of what her Feelings committed for one message (typed moves: band, direction, strength, cause)."""
    for kind, causes, moves, least in FELT:
        size = max((SIZE[m["strength"]] for m in moved if (causes is ANY or m["cause"] in causes) and
                    (not moves or any(band in (ANY, m["band"]) and way == m["direction"] for band, way in moves))), default=0)
        if size >= least:
            return kind, size
    return None


class Line:
    """One reply as it is written: how long its shown words are, and where its marks stand in them."""

    def __init__(self, played: "Played") -> None:
        self.played, self.text, self.marks = played, "", deque()

    def words(self, piece: str) -> None:
        if not self.text and piece.strip():
            self.played.lines.append(self)
        self.text += "".join(piece.split())

    def mark(self, mark: str) -> None:
        if shows := MARKS.get(mark.lower()):
            if shows[0] == "surprise" and not self.text:  # (it opens her reply: seen before it is heard)
                self.played.show(*shows)
            else:
                self.marks.append((len(self.text), shows))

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
