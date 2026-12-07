"""Apple Speech Synthesis Manager commands supported by Light's system voice."""
import re

# A command never needs more than these two words. If it is unfinished, keep its surrounding prose.
LIMITS = {"slnc": (100, 1000), "rate": (90, 250)}
COMMAND = re.compile(r"\[\[(slnc|rate) ([0-9]{1,4})\]\]")
HEAD = re.compile(r"\[\[[ \t]*[a-z]+(?:[ \t]+[+-]?[0-9][\w.+-]*)?", re.I)
# Other Apple commands are withheld from speech. Unrelated double-bracket text can still appear in a transcript.
DISPLAY_COMMAND = re.compile(r"\[\[[ \t]*(?:slnc|rate|char|cmnt|ctxt|dlim|emph|inpt|nmbr|pbas|pmod|rset|sync|vers|volm|xtnd)\b", re.I)


def take(text: str, *, allow: bool, final: bool = False, display: bool = False) -> tuple[int, str] | None:
    """Consume one double-bracket item at the start, or wait for the end of a streaming command."""
    close = text.find("]")
    newline = text.find("\n")
    if close < 0 or 0 <= newline < close:
        if not final and newline < 0:
            return None
        head = HEAD.match(text)
        end = head.end() if head else 2
        return end, text[:end] if display and not DISPLAY_COMMAND.match(text) else ""
    if close + 1 == len(text) and not final:
        return None  # the second closing bracket may arrive in the next chunk
    end = close + (2 if text.startswith("]]", close) else 1)
    token = text[:end]
    if display and not DISPLAY_COMMAND.match(token):
        return end, token
    valid = COMMAND.fullmatch(token)
    if allow and valid:
        low, high = LIMITS[valid[1]]
        amount = int(valid[2])
        if low <= amount <= high:
            return end, f"[[{valid[1]} {amount}]]"
    return end, ""


def clean(text: str, *, allow: bool, display: bool = False) -> str:
    """Validate complete synthesis input or remove commands from transcript prose."""
    parts = []
    while (i := text.find("[[")) >= 0:
        prefix = text[:i]
        end, token = take(text[i:], allow=allow, final=True, display=display)
        text = text[i + end:]
        if display and not token and prefix.endswith(" ") and text.startswith(" "):
            prefix = prefix[:-1]
        parts.extend((prefix, token))
    return "".join(parts) + text if parts else text
