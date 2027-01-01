"""What went wrong, as a few dated words and numbers a person can choose to send (the app's "Save a report", tools/menubar/main.swift).

One line each in logs/facts.log: when, what kind, and name=value. Keep the requested model and diagnostic labels.
Leave chat words out. A refusal sentence is scrubbed before it is written. The file stays small, and
a line that cannot be written stops nothing and says nothing. vx (fact) and the app (fact) write the same file."""
from __future__ import annotations  # (a first setup runs downloads on macOS's own Python)

from contextvars import ContextVar
import errno
from functools import lru_cache
import json
import math
import os
import re
import time
from urllib.parse import quote

FILE_MOST = 262_144  # bytes, and one older copy beside it (vx fact, tools/menubar/main.swift factsMost)
request_items = ContextVar("request_items", default=())
WORD = re.compile(r"[A-Za-z0-9_.:-]{1,64}")


def _logs():
    try:
        from core.state import logs
    except Exception:  # noqa: BLE001 (macOS's own Python cannot read that module)
        from pathlib import Path

        from core.paths import data
        return data("logs", Path(__file__).resolve().parents[1])
    return logs()


_checked = {}


def _expire(file, now):
    """Keep at most two weeks. Roll the active piece at a week even on a quiet Mac."""
    if _checked.get(file, 0) > now:
        return
    previous = file.with_name("facts.log.1")
    for part in (previous, file):
        try:
            with part.open("rb") as handle:
                first = float(handle.readline(64).split()[0])
            if first < now - 14 * 86400:
                part.unlink()
            elif part == file and first < now - 7 * 86400:
                os.replace(file, previous)
        except (OSError, IndexError, ValueError):
            pass
    _checked.clear()
    _checked[file] = now + 3600


# Known sentences need only their code. Never keep a prefix or suffix.
DIAGNOSTICS = {
    "out of extra usage": "spent",
    "usage credits": "usage_credits",
    "monthly spend limit": "monthly_spend_limit",
    "Third-party apps now draw from your extra usage": "third_party_usage",
    "The long context beta is not yet available": "long_context_beta",
    "You've hit your weekly limit": "weekly",
    "You've hit your session limit": "session",
    "5-hour limit": "session",
    "Claude Opus is not available with the Claude Pro plan": "opus",
    "This organization has been disabled": "disabled",
    "Invalid effort level": "effort",
    "max_tokens must be greater than thinking.budget_tokens": "budget",
    "orphaned tool_result in conversation history": "orphan",
    "duplicate tool_use ID in conversation history": "duplicate",
    "due to tool use concurrency issues": "parallel",
    "Failed to decrypt web search result content": "history",
    "Prompt is too long": "context",
}


def diagnostic(quote: str) -> str:
    return "api" if quote == "API Error" else next((code for label, code in DIAGNOSTICS.items() if label in quote), "unlisted")


KNOWN = set("Claude Anthropic Code ChatGPT OpenAI Codex Grok API Opus Sonnet Haiku Fable Max Pro Team Enterprise Plus Business Free I HTTP OAuth SSO".split())
# Shared even with an ordinary long chat. Only for redaction, never to infer the cause.
PLAIN = set(re.findall(r"\w+", " ".join(DIAGNOSTICS).casefold())) | set(
    "a an and as at by for it its of on or please that try again later you "
    "access account approval billing error exceeded hour hours minutes model models permit plan "
    "region request requests requires resets status unavailable workspace".split())


@lru_cache(maxsize=1)
def _instructions():
    """Exact lines we shipped. A system message can also contain their edits, memory and files."""
    try:
        from brain import prompts
        return {line for row in prompts._ledger()["prompts"] if row["category"] in ("character", "channel", "closing")
                for line in prompts.shipped(row["id"]).splitlines()}
    except (ImportError, OSError, ValueError, KeyError, TypeError):
        return set()


def _nameless(words, sent=()):
    """A provider's sentence for the saved report, without the names of people and organizations in it."""
    # Compare only on an unlisted refusal. Request text is never a field of the record.
    shared = set()
    for item in sent or request_items.get():
        parts = (item.get("content"),) if isinstance(item, dict) else (
            getattr(item, "text_content", None), getattr(item, "arguments", None), getattr(item, "output", None))
        text = " ".join(str(part) for part in parts if part)
        if (item.get("role") if isinstance(item, dict) else getattr(item, "role", None)) == "system":
            text = " ".join(line for line in text.splitlines() if line not in _instructions())
        shared.update(re.findall(r"\w+", text.casefold()))
    shared.difference_update(PLAIN)
    words = re.sub(r"\w+", lambda m: "…" if m[0].casefold() in shared else m[0], words)
    said = words.split()
    bare = [re.sub(r"^\W+|\W+$|['’]s\W*$", "", word) for word in said]
    named = [word[:1].isupper() and word not in KNOWN for word in bare]
    first = [not at or said[at - 1][-1:] in ".!?:" for at in range(len(said))]
    # The first word of a sentence has a capital in any case. It is a name where the next word is one.
    out = ["…" if named[at] and (not first[at] or at + 1 < len(said) and named[at + 1] and not first[at + 1]) else word
           for at, word in enumerate(said)]
    return " ".join(out)


# Messages and Responses request fields. Ordinary words qualify only inside a path.
_KEYS = ("tool_use_id|tool_use|tool_result|tool_choice|parent_tool_use_id|is_error|input_schema|input_examples|"
         "server_tool_use|web_search_tool_result|user_location|allowed_domains|blocked_domains|allowed_callers|"
         "defer_loading|eager_input_streaming|max_tool_calls|max_content_tokens|session_id|api_key|inference_geo|"
         "max_tokens|budget_tokens|cache_control|top_k|top_p|stop_reason|stop_sequences|web_search|max_uses|"
         "user_id|file_id|media_type|end_turn|output_config|output_format|service_tier|context_management|"
         "mcp_servers|disable_parallel_tool_use|parallel_tool_calls|previous_response_id|call_id|max_output_tokens")
_PARTS = ("content|role|text|type|image|document|source|data|id|name|custom|input|inputSchema|description|"
          "properties|required|strict|schema|format|effort|thinking|signature|ttl|enabled|function|parameters|"
          "display|citations|title|context|url|city|region|country|timezone")
_FIELD = re.compile(rf"(?:{_KEYS}|anthropic-beta|anthropic-version|"
                    rf"(?:messages|tools|system|thinking|output_config|metadata)"
                    rf"(?:\.(?:{_KEYS}|{_PARTS})|(?<![0-9])\.[0-9]{{1,3}}|\[[0-9]{{1,3}}\])+)")


def _report_words(raw, sent, *, job=False):
    from core.accounts import _account_words
    # Jobs keep up to 300 characters after both filters. Other reports keep their original cutoff.
    limit, cutoff = (300, None) if job else (200, 200)
    public = _account_words(raw, limit=cutoff)
    safe = _nameless(public, sent)[:limit].rstrip()
    if "…" not in safe or "\0" in raw:
        return safe
    # Mark before each field in a separate copy. Quotes, phone numbers and id: can consume several words.
    marked, fields = raw.split(), {}
    for i, word in enumerate(marked):
        name = word[:-1] if word[-1] in ".,:;!?" else word
        if len(name) > 1 and name[0] + name[-1] in ('""', "''", "``", "“”", "‘’"):
            name = name[1:-1]
        if _FIELD.fullmatch(name):
            tag = f"\0{i}\0"
            marked[i] = tag + " " + word
            # An id or index can share its gap with the following value. Check the entire
            # number run without the dotted prefix, which can hide the field by itself.
            end = word.rpartition(".")[2]
            if end == "id:" and i + 1 < len(marked):
                word += " …"
            elif end.isdecimal():
                j = i + 1
                while j < len(marked) and marked[j][0].isdecimal():
                    j += 1
                if j > i + 1 and _account_words(" ".join([end, *marked[i + 1:j]])).startswith("…"):
                    word += " …"
            fields[tag] = word
    if not fields:
        return safe
    # Never re-evaluate adjacent names or cut off the original reason to make room.
    out, room, seen = safe.split(), limit - len(safe), []
    for word in _account_words(" ".join(marked), limit=cutoff).split():
        if word not in fields:
            seen.append(word)
        elif len(seen) < len(out):
            i, field = len(seen), fields.pop(word)
            cost = len(field) - len(out[i])
            if "…" in out[i] and cost <= room and not (field.endswith(" …") and re.search(r"….*\w", out[i])):
                out[i] = field
                room -= cost
    return " ".join(out) if not fields and seen == public.split() else safe


def _fields(values):
    sent = values.pop("_sent", ())
    for name, value in values.items():
        if value is None:
            continue
        if name in ("model", "actual", "account", "plan_kind", "program_version", "source", "method"):
            if label := _label(value):
                yield f"{name}=" + quote(label, safe=":/@+[]")
            continue
        if name == "quote":
            if not isinstance(value, str) or values.get("http") not in range(400, 600):
                continue
            value = diagnostic(value)
            # Only an attributed provider error may supply words for the report.
            if value == "unlisted" and (values.get("who") or values.get("kind")):
                if words := _report_words(values["quote"], sent, job=values.get("step") == "jobs"):
                    yield "words=" + quote(words, safe="")
        if isinstance(value, bool):
            value = "yes" if value else "no"
        elif isinstance(value, float):
            value = str(int(value)) if value.is_integer() else f"{value:g}" if math.isfinite(value) else "other"
        yield f"{name}={value if WORD.fullmatch(str(value)) else 'other'}"


def fact(kind: str, /, **values) -> int | None:
    """Return the file identity only for a complete line. A value of None is left out."""
    try:
        now = time.time()
        if kind == "refusal" and values.get("who") == "claude_plan":
            slot = ("extra", values["who"], values.get("account", "own"), values.get("position"))
            values["extra"] = "off" if values.get("code") == "extra_usage_not_enabled" else _last.get(slot, "unknown")
        said = [f"{now:.1f}", kind, *_fields(values)]
        file = _logs() / "facts.log"
        _expire(file, now)
        out = os.open(file, os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            line = (" ".join(said) + "\n").encode()
            # A full disk may leave a prefix. Separate it without rewriting any concurrent append.
            end = os.lseek(out, 0, os.SEEK_END)
            if end and os.pread(out, 1, end - 1) != b"\n":
                line = b"\n" + line
            if os.write(out, line) != len(line):
                return None
            written = os.fstat(out)
        finally:
            os.close(out)
        if written.st_size > FILE_MOST:
            os.replace(file, file.with_name("facts.log.1"))
        return written.st_ino
    except Exception:  # noqa: BLE001 (what it notes goes on without it)
        pass


def why(error) -> tuple[str, int | None]:
    """Why a server gave no answer, in one word (the sign-in's own words, core/chatgpt_sign_in Unopened, and a few it does not need),
    with the number that came along, if one did. Never the request, a name or the error's text."""
    import socket
    import ssl
    word, number, seen = "other", None, 0
    while error is not None and seen < 12:  # (a library keeps the socket's own error behind its own)
        seen += 1
        kind, code = type(error).__name__, getattr(error, "code", None)
        if isinstance(error, ssl.SSLCertVerificationError):
            code = getattr(error, "verify_code", None)
            return "certificate_failed", code if isinstance(code, int) else None
        if kind == "HTTPError" and isinstance(code, int):
            return "http", code
        if kind == "ProxyError" or isinstance(error, OSError) and str(error).startswith("Tunnel connection failed"):
            code = re.match(r"(?:Tunnel connection failed: )?([1-5]\d\d)\b", str(error))  # (what the proxy itself answered: 407 wants a name and a password)
            return "proxy_failed", int(code[1]) if code else None
        found = ("dns_failed" if isinstance(error, socket.gaierror) else
                 "timed_out" if isinstance(error, TimeoutError) or "Timeout" in kind else
                 "cut" if isinstance(error, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)) or kind in (
                     "IncompleteRead", "RemoteProtocolError", "RemoteDisconnected", "ReadError") else
                 "unreachable" if isinstance(error, ConnectionRefusedError) or kind == "ConnectError" or getattr(error, "errno", None) in (
                     errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ENETDOWN, errno.EHOSTDOWN, errno.EADDRNOTAVAIL) else None)
        if found and word in ("other", "unreachable"):
            word = found
            number = getattr(error, "errno", None) if found == "unreachable" else None  # (61: nothing listens there; 51: no way there)
        behind = getattr(error, "reason", None)  # (urllib's)
        error = behind if isinstance(behind, BaseException) else error.__cause__ or error.__context__
    return word, number if isinstance(number, int) else None


def _ways(error) -> list:
    """The ways out a request tried (whether by the proxy macOS names, why it gave nothing, its number): core/chatgpt_sign_in _ask and
    core/chatgpt_responses _Ways leave them on their error."""
    while error is not None and not getattr(error, "ways", None):
        error = error.__cause__ or error.__context__
    return error.ways if error is not None else []


def causes(error) -> str:
    """For a log line, where both ways out were down: why each was, in the report's words."""
    ways = _ways(error)
    return ", ".join(f"{'by the proxy' if proxy else 'without it'}: {word}{'' if number is None else f' {number}'}"
                     for proxy, word, number in ways) if len(ways) > 1 else ""


BLOCKERS = {"Bitdefender": "filter", "ESET": "filter", "Netskope": "company", "Zscaler": "company"}


def denied(url, status, headers):
    """Only an explicit denial on this request can identify a blocker. Never save a proxy name or free text."""
    if status not in (403, 451):
        return
    from urllib.parse import urlsplit
    # A proxy may quote its name. Separators inside quoted details never start a new parameter or proxy.
    names = {p.lower(): p for p in BLOCKERS}
    field = re.sub(r'"((?:[^"\\]|\\.)*)"', lambda m: names.get(m[1].lower(), "?"), headers.get("Proxy-Status", ""))
    product = None
    for entry in field.split(",") if '"' not in field else ():
        name, *params = (part.strip() for part in entry.split(";"))
        if {"error=http_request_denied", "error=destination_ip_prohibited"}.intersection(params):
            if product := names.get(name.lower()):
                break
    fact("way", at=urlsplit(url).hostname, why="http", n=status, blocker=product)
    return product


def missed(url: str, error) -> None:
    """A server that gave nothing: which one (the report knows a few by name), and why, a line for each way it was tried by."""
    try:
        from urllib.parse import urlsplit
        for proxy, word, number in _ways(error) or [(None, *why(error))]:
            fact("way", at=urlsplit(url).hostname, proxy=proxy, why=word, n=number, error=type(error).__name__ if word == "other" else None)
    except Exception:  # noqa: BLE001
        pass


# A fact is a projection, never a copy of an event. Even an error can quote the whole question.

step = ContextVar("report_step", default="chat")
setup_connection = ContextVar("setup_connection", default=None)
_last = {}


def _previous():
    """Settings checks can run in a fresh process. Reuse the last known values from the same record."""
    latest = {}
    try:
        cutoff = time.time() - 14 * 86400
        with (_logs() / "facts.log").open("rb") as file:
            file.seek(max(0, os.fstat(file.fileno()).st_size - FILE_MOST))
            for line in file.read(FILE_MOST).decode("ascii", "replace").split("\n")[:-1]:
                if not line.partition(" ")[2].startswith(("choice ", "access ", "window ", "program ", "vacated ")):
                    continue
                parts = line.split()
                if len(parts) < 3:
                    continue
                if float(parts[0]) < cutoff:
                    continue
                fields = dict(p.split("=", 1) for p in parts[2:] if "=" in p)
                if parts[1] == "vacated":
                    who = fields.get("who", "")
                    for key, old in list(latest.items()):
                        if old.get("who") in (who, who + "_plan") and old.get("position") == fields.get("position"):
                            del latest[key]
                else:
                    latest[_slot(parts[1], fields)] = fields
    except Exception:  # noqa: BLE001 (no record must be needed to open Settings or answer)
        pass
    return latest


def see_order(provider, order, changed=False):
    """Chat and Settings keep separate caches. Each must forget a reused row before its next observation."""
    key = ("display", provider)
    if changed or _last.get(key, order) != order:
        _last.clear()
    _last[key] = order


def _slot(kind, fields):
    if kind == "choice":
        return kind, fields.get("step"), fields.get("position")
    if kind == "access":
        return kind, fields.get("who"), fields.get("position")
    if kind == "window" and "index" in fields:
        return kind, fields.get("who"), fields.get("position"), fields["index"]
    return (kind, *(fields.get(k) for k in ("who", "method", "position", "step", "account", "span", "minutes")))


def _copy(path):
    try:
        return path.stat().st_ino
    except OSError:
        return None


def changed(kind, slot, **fields):
    """Reuse a value only while the copy holding it is still in the report."""
    try:
        file = _logs() / "facts.log"
        _expire(file, time.time())
        key = (kind, slot)
        current = _copy(file)
        prior, copy = _last.get(key, (None, None))
        same = prior == fields
        if kind == "reach" and prior:
            same = all(prior.get(k) == fields.get(k) for k in ("outcome", "issuer", "error"))
        if same and copy and (copy == current or copy == _copy(file.with_name("facts.log.1"))):
            return
        if len(_last) >= 256:
            _last.clear()
        if prior is None and current and (kind == "access" or fields.get("position") is not None):
            if _last.get("generation") != current:
                _last["previous"] = _previous()
                _last["generation"] = current
            saved = dict(p.split("=", 1) for p in _fields(fields))
            if _last["previous"].get(_slot(kind, saved)) == saved:
                _last[key] = fields, current
                return
        if (written := fact(kind, **fields)) is not None:
            _last[key] = fields, written
    except Exception:  # noqa: BLE001 (recording is optional)
        pass


def choice(value, options):
    return value if isinstance(value, str) and value in options else None


def amount(value, upper=9_999_999):
    return value if type(value) in (int, float) and 0 <= value <= upper else None


def _label(value):
    return value[:120] if isinstance(value, str) and value and value.isprintable() else None


model = _label
EFFORT = ("none", "minimal", "low", "medium", "high", "xhigh", "max", "auto", "off")


def program(path):
    path = str(path)
    locations = (("bundled", "/.viventium" in path or "/Viventium AI.app/" in path or "/Viventium Light/" in path),
                 ("shared", path.startswith(("/opt/homebrew/", "/usr/local/"))),
                 ("user", path.startswith("/Users/")))
    return next((name for name, matches in locations if matches), "other")


def plan_of(status):
    from core.accounts import _PLAN_KINDS
    tier = {"default_claude_max_5x": "max5", "default_claude_max_20x": "max20"}.get(str(status.get("rateLimitTier")))
    return tier or choice(str(status.get("subscriptionType") or status.get("planType")).lower(), _PLAN_KINDS)


def window(who, data, account="own", name=None, position=None):
    if not isinstance(data, dict):
        return
    span = choice(name or data.get("rateLimitType"), ("primary", "secondary", "five_hour", "seven_day",
                  "seven_day_opus", "seven_day_sonnet", "seven_day_cowork", "overage", "monthly"))
    used = amount(data.get("utilization"), 1)
    extra = choice(data.get("overageStatus"), ("allowed", "allowed_warning", "rejected", "disabled"))
    if data.get("overageDisabledReason") == "monthly_spend_limit_reached":
        extra = "monthly"
    elif data.get("overageDisabledReason") in ("out_of_credits", "extra_usage_exhausted"):
        extra = "exhausted"
    elif data.get("overageDisabledReason"):
        extra = "disabled"
    if extra:
        _last["extra", who, account, position] = {"allowed": "on", "allowed_warning": "on", "disabled": "off"}.get(extra, extra)
    changed("window", (who, account, span, position), who=who, account=account, span=span, position=position,
            minutes=amount(data.get("windowDurationMins")), used=round(used * 100, 2) if used is not None else amount(data.get("usedPercent"), 100),
            reset=amount(data.get("resetsAt"), 9_999_999_999), extra=extra,
            extrareset=amount(data.get("overageResetsAt"), 9_999_999_999),
            status=choice(data.get("status"), ("allowed", "allowed_warning", "rejected")))


def response(assistant, result):
    """Extract the refusal for Settings and the saved report. Routing uses typed error fields."""
    import json
    from core import accounts
    error = assistant.get("error") or result.get("error")
    body = error if isinstance(error, dict) else result
    # A chat block may carry a structured error. Its prose is never a refusal sentence.
    words = result.get("result") if result.get("is_error") else None
    raw = words
    from_chat = not isinstance(words, str) or not words
    if from_chat:
        message = assistant.get("message")
        blocks = message.get("content") if isinstance(message, dict) else None
        raw = next((b.get("text") for b in blocks if isinstance(b, dict) and b.get("type") == "text"), "") if isinstance(blocks, list) else ""
    if isinstance(raw, str) and raw.startswith(("API Error:", "{")) and len(raw) < 16384:
        try:
            envelope = json.loads(re.sub(r"^API Error: [45][0-9]{2}\s*", "", raw))
            if isinstance(envelope, dict) and isinstance(envelope.get("error"), dict):
                body = envelope
                if from_chat:
                    body["error"].pop("message", None)
        except (ValueError, RecursionError):
            pass
    inner = body.get("error") if isinstance(body.get("error"), dict) else body
    words = inner.get("message") if isinstance(inner.get("message"), str) else words
    quote = words[:16384] if isinstance(words, str) and words.strip() else None
    http = next((int(n) for n in (result.get("api_error_status"), assistant.get("api_error_status"))
                 if isinstance(n, (str, int)) and re.fullmatch("[1-5][0-9]{2}", str(n))), None)
    rid = body.get("request_id") or result.get("request_id") or assistant.get("request_id")
    usage = result.get("usage")
    tokens = None
    if isinstance(usage, dict) and amount(usage.get("input_tokens")) is not None:
        tokens = sum(amount(usage.get(k)) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
    return body, dict(http=http, kind=choice(error, accounts.KINDS) or choice(inner.get("type"), accounts.KINDS),
                      code=choice(inner.get("code"), accounts.KINDS), quote=quote, tokens=tokens,
                      request=rid if isinstance(rid, str) and re.fullmatch(r"req_[A-Za-z0-9]{16,48}", rid) else None)


def http_error(error):
    """Keep a server status before the plan translates the code to its own status."""
    import json
    body = getattr(error, "body", None)
    if isinstance(body, (str, bytes)) and len(body) < 16384:
        try:
            body = json.loads(body)
        except (ValueError, RecursionError):
            body = None
    _, error.native_report = response({}, {"api_error_status": error.status_code, "request_id": getattr(error, "request_id", None),
                                           "error": body.get("error", body) if isinstance(body, dict) else {}})
    reply = getattr(error.__cause__, "response", None)
    url = getattr(getattr(reply, "_request", None), "url", "")
    if reply is not None and (product := denied(str(url), error.status_code, getattr(reply, "headers", {}))):
        error.native_report["blocker"] = product


def native_error(error):
    """Validate the projection again when crossing an exception boundary."""
    fields = getattr(error, "native_report", None)
    if not isinstance(fields, dict):
        return {}
    _, safe = response({}, {"api_error_status": fields.get("http"), "request_id": fields.get("request"),
                            "error": {"type": fields.get("kind"), "code": fields.get("code")}})
    words = fields.get("quote")
    if isinstance(product := fields.get("blocker"), str) and product in BLOCKERS:
        safe["blocker"] = product
    safe.update(tokens=amount(fields.get("tokens")), quote=words[:16384] if isinstance(words, str) else None)
    return safe


def reached(url, started, *, headers=None, error=None, issuer=None, phase=None, outcome=None):
    """Measure an actual request. No probe of another service or a disabled account."""
    try:
        from urllib.parse import urlsplit
        host = urlsplit(url).hostname
        if not host or host not in (
            "auth.x.ai", "api.x.ai", "api.grok.com", "chatgpt.com", "api.openai.com", "auth.openai.com",
            "api.anthropic.com", "claude.ai", "downloads.claude.ai", "github.com", "codeload.github.com",
            "objects.githubusercontent.com", "release-assets.githubusercontent.com", "registry.npmjs.org", "nodejs.org",
            "huggingface.co", "cdn-lfs.huggingface.co", "cas-bridge.xethub.hf.co", "pypi.org", "files.pythonhosted.org",
            "viventium.ai", "releases.astral.sh", "ghcr.io", "brew.sh", "registry.ollama.ai"):
            return
        state = outcome or (why(error)[0] if error else "reached")
        if headers and headers.get("Date") and not headers.get("Age"):
            from email.utils import parsedate_to_datetime
            try:
                skew = round(time.time() - parsedate_to_datetime(headers["Date"]).timestamp())
                changed("clock", host, at=host, seconds=skew if abs(skew) > 60 else 0)
            except (ValueError, TypeError, OverflowError):
                pass
        changed("reach", (host, phase), at=host, phase=phase, outcome=state, issuer=issuer,
                error=type(error).__name__ if state == "other" and error else None,
                ms=round((time.perf_counter() - started) * 1000) if started is not None else None)
    except Exception:  # noqa: BLE001
        pass


def position(harness, account=""):
    """Match Accounts even when a sign-in is resting or off. Keep the ordinal only."""
    from core import accounts
    try:
        positions = {}
        accounts.added(accounts.PLANS[harness], positions)
        return positions.get(harness + ("@" + account if account else ""))
    except Exception:  # noqa: BLE001 (a concurrent removal must not prevent a check)
        return None


def access(who, signed, enabled, plan="", *, method="subscription", position=1, added=False, version="", path=None, total=None, windows=None):
    reported = plan
    plan = str(plan or "").lower().replace(" ", "")
    plan = {"max5x": "max5", "max20x": "max20"}.get(plan, plan)
    owner = None
    if plan in ("team", "enterprise", "business", "edu"):
        owner = "company"
    elif plan in ("free", "pro", "max", "max5", "max20", "plus", "go"):
        owner = "personal"
    changed("access", (who, position), who=who, account="added" if added else "own",
            method=method, on=signed, use=enabled, position=position, total=total, windows=windows, owner=owner,
            plan_kind=plan if owner else reported, program_version=version, source=program(path) if path else None)


def settings(rows, env, saved, choices, reported):
    """Only from Settings' completed look, no additional account or permission check."""
    from core import accounts
    from settings import catalog
    for row in rows:
        key = row.get("key") or {}
        if key.get("name"):
            access(key["name"], key.get("on"), key.get("use"), method="key")
        if mind := row.get("mind"):
            access(mind["id"], mind.get("on"), mind.get("use"), mind.get("plan"),
                   method=mind.get("transport") or "browser")
        if not (plan := row.get("plan")):
            continue
        who = plan["id"]
        program_id = next((k for k, v in accounts.PLANS.items() if v == who), "")
        entries = {"": plan, **{item["id"]: item for item in plan.get("accounts", [])}}
        visible = [i for i in plan.get("order") or entries if i or not plan.get("removed")]
        accounts.report_order(who, visible)
        for index, key_id in enumerate(visible, 1):
            entry = entries[key_id]
            extra = entry is not plan
            limit = (reported["accounts"].get(entry["id"]) if extra else reported["this_mac"].get(program_id)) or {}
            windows = limit.get("windows") or []
            access(who, entry.get("status") == "ready" if extra else entry.get("on"), entry.get("use"),
                   entry.get("plan_name") or limit.get("plan"), position=index, added=extra, total=len(visible), windows=len(windows))
            for order, item in enumerate(windows, 1):
                changed("window", (who, index, order), who=who, position=index, index=order,
                        account="added" if extra else "own", minutes=amount(item.get("minutes")),
                        used=amount(item.get("used_percent"), 100), reset=amount(item.get("resets_at"), 9_999_999_999),
                        observed=amount(limit.get("checked_at"), 9_999_999_999))
    for part, role in (("mind", "chat"), ("talk", "voice"), ("listen", "hearing"), ("hands", "Workers"), ("manager", "manager")):
        selected = choices[part]
        names = selected.get("use", [selected.get("id")])
        if part == "hands":
            changed("choice", (role, 0), step=role, position=0, total=len(names))
        for pos, name in enumerate(names, 1):
            spec = catalog.option(part, name) or {}
            provider = {"mind": "QUEEN", "talk": "TTS", "listen": "STT"}.get(part)
            who = (spec.get("env", {}).get(provider) or env.get(provider)) if provider else spec.get("harness")
            actual = (spec.get("env", {}).get(provider + "_MODEL") or env.get(provider + "_MODEL")) if provider else spec.get("exact")
            effort = selected.get("effort")
            kept = (saved.get("last") or {}).get(part) or {}
            chosen = any(isinstance(v, dict) and v.get("id") == name for v in kept.values())
            if part == "hands":
                chosen = (saved.get("workers") or {}).get("chosen")
            changed("choice", (role, pos), who=who,
                    step=role, position=pos, by="hand" if chosen else "app",
                    model=model(actual), effort=choice(effort.get(name) if isinstance(effort, dict) else effort, EFFORT))
