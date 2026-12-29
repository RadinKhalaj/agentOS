"""What is worth telling someone who isn't looking. Decided once, here, for the bell in the window, notifications on this
computer and those on phones alike."""

from __future__ import annotations

from .prompts import span

NEEDS, BAD, GOOD, REPLY, INFO = "needs", "bad", "good", "reply", "info"
RANK = (NEEDS, BAD, GOOD, REPLY)  # what may interrupt you, most important first. The rest waits under the bell


def about(kind: str, text: str, state: dict, task: dict | None = None, to=()) -> tuple[str, str] | None:
    """(level, title) for something that just happened, if it is news."""
    title = task["title"] if task else ""
    if kind == "plan":
        return NEEDS, "The plan is ready"
    if kind == "ask":
        return NEEDS, f"{title} needs your OK"
    if kind == "result":
        return (GOOD, "The project is finished") if state.get("status") == "done" else (BAD, "The run is over, but not everything worked")
    if kind == "error":
        return BAD, f"{title} failed" if title else "The run failed"
    if kind == "done":
        return INFO, f"{title} is merged" if title else "It's in your branch"
    if kind == "rollback":
        return INFO, "The project went back to an earlier version"
    if kind == "chat" and text.startswith("orchestrator: ") or kind == "msg" and "you" in to:
        return REPLY, "The orchestrator answered" if kind == "chat" else "An agent answered you"
    return None


def news(events: list[dict]) -> tuple[str, str] | None:
    """The one thing to say about several events at once."""
    found = [e for e in events if e.get("tell") and e["tell"][0] in RANK]
    if not found:
        return None
    e = min(reversed(found), key=lambda e: RANK.index(e["tell"][0]))  # the latest of the most important
    text = "Look at it and approve it, or ask for changes." if e["kind"] == "plan" else e["text"].removeprefix("orchestrator: ").removeprefix(e["tell"][1] + ". ")
    if e.get("wait"):  # somebody else decides after that
        long = span(e["wait"])
        text = f"{long[:1].upper()}{long[1:]} to answer. {text}"
    return e["tell"][1], text
