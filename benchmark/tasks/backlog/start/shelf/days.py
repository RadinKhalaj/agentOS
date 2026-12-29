"""Days are texts like 2026-01-31."""
import os
from datetime import date


def today() -> str:
    """What SHELF_TODAY says, or else the computer."""
    return os.environ.get("SHELF_TODAY") or date.today().isoformat()


def between(first: str, last: str) -> int:
    return (date.fromisoformat(last) - date.fromisoformat(first)).days
