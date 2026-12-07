"""One optional, private header on an Alloy reply, removed before LiveKit receives any words."""
from contextlib import aclosing
from contextvars import ContextVar

OPEN = "<voice-direction>"
CLOSE = "</voice-direction>"
LIMIT = 240
instructions = ContextVar("alloy_instructions", default="")


class Header:
    """Read just the leading control across token boundaries. Ordinary text streams immediately."""
    def __init__(self):
        self.held = ""
        self.state = "opening"
        self.direction = ""

    def feed(self, words: str) -> str:
        if self.state == "words":
            return words
        if self.state == "separator":
            words = words.lstrip(" \r\n\t")
            if words:
                self.state = "words"
            return words
        if self.state == "discard":
            _, newline, words = words.partition("\n")
            if newline:
                self.state = "words"
                return words
            return ""
        self.held += words
        head = self.held.lstrip(" \t\r\n")
        if self.state == "opening":
            if not head.startswith(OPEN):
                if OPEN.startswith(head):
                    return ""
                self.state = "words"
                words, self.held = self.held, ""
                return words
            self.state = "direction"
        line, newline, rest = head[len(OPEN):].partition("\n")
        value, closed, tail = line.partition(CLOSE)
        if closed:
            value = value.strip()
            self.direction = value if len(value) <= LIMIT and "<" not in value and ">" not in value else ""
            self.held, self.state = "", "separator"
            return self.feed(tail + newline + rest)
        if newline or len(line) > LIMIT + len(CLOSE):
            self.held, self.state = "", "words" if newline else "discard"
            return rest
        return ""

    def finish(self) -> str:
        # An interrupted generation can end halfway through the reserved opening.
        head = self.held.lstrip()
        if self.state == "opening" and not (len(head) > 1 and OPEN.startswith(head)):
            return self.held
        return ""


def split(text: str) -> tuple[str, str]:
    header = Header()
    words = header.feed(text) + header.finish()
    return words, header.direction


def say_greeting(session, source):
    """Submit cached or still-streaming words to say(), which bypasses the agent's LLM node."""
    header = Header()
    if isinstance(source, str):
        words = header.feed(source) + header.finish()
    else:
        async def streamed():
            async with aclosing(source):
                async for chunk in source:
                    if part := header.feed(chunk):
                        yield part
                if part := header.finish():
                    yield part
        words = streamed()
    speech = session.say(words)
    # The header is shared only with this handle. A streaming greeting fills it before
    # the first clean words reach synthesis, even when the TTS node started earlier.
    speech._greeting_delivery = header
    return speech
