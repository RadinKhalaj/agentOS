"""Days are texts like 2026-01-31."""
import os
import re
from datetime import date, timedelta


def today() -> str:
    """What SHELF_TODAY says, or else the computer."""
    return os.environ.get("SHELF_TODAY") or date.today().isoformat()


def between(first: str, last: str) -> int:
    return (date.fromisoformat(last) - date.fromisoformat(first)).days


def later(day: str, days: int) -> str:
    return (date.fromisoformat(day) + timedelta(days)).isoformat()


def check(text: str) -> str:
    try:
        if re.fullmatch(r"\d{4}-\d\d-\d\d", text):
            return date.fromisoformat(text).isoformat()
    except ValueError:
        pass
    raise ValueError(f"{text!r} isn't a day like 2026-01-31")
