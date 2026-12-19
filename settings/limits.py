"""How much is left of a subscription, as its own Worker jobs last reported it: xPerfect keeps what each harness
wrote in a job's own records (GET /v1/provider-accounts/reported-limits). Nothing is asked of any tool, and Light reads
no sign-in. `reported_line()` is how Settings says it.

The shape (xPerfect's): {"plan"?: "pro", "windows": [{"id", "minutes", "used_percent", "resets_at"}], "checked_at"}
(times in seconds since 1970). {} means nothing is known, and the row says so: never a guess.
"""
import datetime as dt
import math

FIVE_HOURS, WEEK = 300, 7 * 24 * 60  # minutes
LOW = 20  # % left: a window under it says so
NOT_KNOWN = "How much is left: not known"
AHEAD = 400 * 86400  # s: a reset further ahead than this is not a real one (a broken record never breaks the page)
SKEW = 300  # s: a report time further ahead of this Mac's clock than this is not a real one


def _number(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def current(limits: dict, now: float) -> dict:
    """What of a kept report is still true: only well-formed windows with a reset time still to come."""
    found = limits.get("windows") if isinstance(limits, dict) else None
    windows = [w for w in found if isinstance(w, dict) and _number(w.get("minutes"))
               and _number(w.get("used_percent")) is not None
               and now < (_number(w.get("resets_at")) or 0) <= now + AHEAD] if isinstance(found, list) else []
    return {**limits, "windows": windows} if windows else {}


def _label(minutes: float) -> str:
    if minutes == WEEK:
        return "week"
    if minutes < 24 * 60:
        return f"{max(1, round(minutes / 60))} h"
    return f"{round(minutes / 1440)} days"


def _clock(when: dt.datetime) -> str:
    hour = when.hour % 12 or 12
    return f"{hour}{':%02d' % when.minute if when.minute else ''} {'am' if when.hour < 12 else 'pm'}"


def _resets(at: float, now: float) -> str:
    when, today = dt.datetime.fromtimestamp(at).astimezone(), dt.datetime.fromtimestamp(now).astimezone()
    if when.date() == today.date():
        return f"resets {_clock(when)}"
    if (when.date() - today.date()).days < 7:
        return f"resets {when.strftime('%a')} {_clock(when)}"
    return f"resets {when.strftime('%b')} {when.day}"


def reported_line(limits: dict, now: float) -> str:
    """This Mac's own sign-in: what its own jobs last reported (never asked), with its time: "... · as of 9:33 pm"
    ("as of Mon 9:33 pm" on another day). NOT_KNOWN before its first job, or once every window it reported has reset."""
    try:
        said = line(limits, now)
        at = _number((limits or {}).get("checked_at"))
        if said == NOT_KNOWN or at is None or not 0 < at <= now + SKEW:
            return NOT_KNOWN
        when, today = dt.datetime.fromtimestamp(at).astimezone(), dt.datetime.fromtimestamp(now).astimezone()
    except (OverflowError, OSError, ValueError):  # (a time no clock can show: not known, and the page still opens)
        return NOT_KNOWN
    return f"{said} · as of {'' if when.date() == today.date() else when.strftime('%a') + ' '}{_clock(when)}"


def line(limits: dict, now: float) -> str:
    """The one line under an account's row: "5 h: 60% left · week: 30% left · resets Thu 9 pm" (the reset of the window
    with least left), "Low" first when a window has under 20% left. NOT_KNOWN when nothing is known."""
    limits = current(limits, now)
    windows = sorted(limits.get("windows") or [], key=lambda w: (w["minutes"] != FIVE_HOURS, w["minutes"]))
    parts = [f"{_label(w['minutes'])}: {round(100 - w['used_percent'])}% left" for w in windows]
    if not parts:
        return NOT_KNOWN
    tight = min(windows, key=lambda w: (100 - w["used_percent"], w["minutes"]), default=None)
    if tight and _number(tight.get("resets_at")) and tight["resets_at"] > now:
        parts.append(_resets(tight["resets_at"], now))
    low = any(100 - w["used_percent"] < LOW for w in windows)
    return ("Low · " if low else "") + " · ".join(parts)
