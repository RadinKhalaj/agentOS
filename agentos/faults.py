"""What went wrong with an agent, in one vocabulary for every CLI, so the orchestrator can react to the kind of
failure instead of to a vendor's wording."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

LIMITED, AUTH, MODEL, EFFORT, MISSING, NETWORK, CONTEXT, TIMEOUT, REPLY, CRASH, AWAY = (
    "limited", "auth", "model", "effort", "missing", "network", "context", "timeout", "reply", "crash", "away")


class RunFailed(Exception):
    """Nothing can go on, and why."""


# What each kind means for the user. {name} is the agent.
ADVICE = {
    LIMITED: "its plan's limit is used up for now",
    AUTH: "it isn't logged in. Log in with its CLI or add an API key with `agentos keys add`, then start again",
    MODEL: "its model isn't available on this account. Pick another one, or change it in the config",
    EFFORT: "its model can't be told to think that hard. Pick another effort",
    MISSING: "its CLI isn't installed",
    NETWORK: "its service can't be reached. Check the internet connection",
    CONTEXT: "the conversation got too long for its model",
    TIMEOUT: "it took too long",
    REPLY: "it didn't answer in the form asked for",
    CRASH: "its CLI stopped with an error",
    AWAY: "the teammate who lends it isn't connected",
}

# In this order: a message can match several, and the first is the most specific.
PATTERNS = [(kind, re.compile(text, re.I)) for kind, text in (
    (CONTEXT, r"prompt is too long|input is too long|maximum context|context.?(length|window).{0,30}(exceed|full|too|limit)"
              r"|exceed\w*.{0,30}context.?(length|window|limit)|context_length_exceeded"),
    (LIMITED, r"rate.?limit|usage limit|hit your .{0,30}limit|limit reached|quota|resource.?exhausted"
              r"|overloaded|too many requests|\b429\b|\b529\b"),
    (EFFORT, r"(?s:\b(effort|thinking.?(level|budget)|variant)\b.{0,200}?(not support|unsupported|invalid|unknown|not found|should be|must be|n't take)"
             r"|(not support|unsupported|invalid|unknown).{0,200}?(effort|thinking.?(level|budget)|\bvariant)\b)"),
    (MODEL, r"unknown model|model.{0,40}(not found|does not exist|not supported)|no access to model"),
    (AUTH, r"not logged in|not signed in|not authenticated|log ?in again|please run /login|codex login"
           r"|invalid.{0,10}api.?key|api key not valid|authentication.?(error|failed)|unauthorized|\b401\b|set an auth method"),
    (NETWORK, r"\b(ECONNREFUSED|ECONNRESET|ENOTFOUND|ETIMEDOUT|EAI_AGAIN)\b|could not resolve|fetch failed|socket hang up"
              r"|network (error|is unreachable)|connection (error|refused|reset|timed out)|stream disconnected"
              r"|\b50[234]\b.{0,40}(gateway|unavailable|error|time)|service unavailable|bad gateway"),
)]
_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_CLOCK = re.compile(r"(?:try again|retry|reset\w*)\s+(?:(?:at|on)\s+)?(?:([a-z]{3})[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(?:(20\d\d),?\s+)?(?:at\s+)?)?"
                    r"(\d{1,2})(?::(\d\d))?\s*([ap])m\b(?:\s*\(([\w/+-]+)\))?", re.I)


def classify(text: str) -> str:
    return next((kind for kind, pattern in PATTERNS if pattern.search(text)), CRASH)


def wait_time(text: str) -> float | None:
    """How long the service says to wait, in seconds, if it says so."""
    if m := re.search(r"\|(1\d{9})\b", text):  # "usage limit reached|<unix time>"
        return max(0.0, int(m[1]) - time.time())
    m = re.search(r"(?:try again|retry|reset\w*)[^.\n\d]{0,30}?((?:\d+(?:\.\d+)?\s*(?:days?|d|hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)(?![a-z])[\s,and]*)+)",
                  text, re.I)
    if not m:
        return until(m) if (m := _CLOCK.search(text)) else None
    return sum(float(n) * _UNITS[u[0].lower()] for n, u in re.findall(r"(\d+(?:\.\d+)?)\s*([a-z]+)", m[1], re.I)) or None


def until(m: re.Match) -> float | None:
    """Seconds until a time like "4:50pm (UTC)", "Jan 2, 9am (Europe/Berlin)" or "Jan 2nd, 2027 9:00 AM". Without a place, it's this computer's time."""
    month, day, year, hour, minute, half, place = m.groups()
    try:
        zone = timezone.utc if (place or "").upper() in ("UTC", "GMT") else ZoneInfo(place) if place else None
    except (LookupError, ValueError, OSError):  # Windows knows no places, and there the CLI says this computer's
        zone = None
    now = datetime.now(zone).astimezone(zone)
    try:
        if not 1 <= int(hour) <= 12:
            return None
        when = now.replace(hour=int(hour) % 12 + 12 * (half in "pP"), minute=int(minute or 0), second=0, microsecond=0)
        if month:
            when = when.replace(year=int(year or now.year), month=_MONTHS.index(month.lower()) + 1, day=int(day))
            if not year and now - when > timedelta(days=180):
                when = when.replace(year=now.year + 1)
        else:
            when += timedelta(days=round((now - when) / timedelta(days=1)))  # it can be tomorrow, but also a minute ago
    except ValueError:
        return None
    return max(0.0, (when - now).total_seconds())


@dataclass
class Fault:
    kind: str
    message: str
    cli: str = ""
    code: int | None = None  # the CLI's exit code, if it got that far
    wait: float | None = None

    @property
    def advice(self) -> str:
        return ADVICE[self.kind]

    def record(self) -> dict:
        """For the event log."""
        return {"fault": self.kind, "cli": self.cli, "code": self.code}


def fault(message: str, cli: str = "", kind: str = "", code: int | None = None) -> Fault:
    kind = kind or classify(message)
    return Fault(kind, message, cli, code, wait_time(message) if kind == LIMITED else None)
