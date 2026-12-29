"""One go of a single agent, started with the same code that AgentOS uses for its own agents. Reads from stdin what to do, and prints how it went."""
import asyncio
import json
import sys
import time
from pathlib import Path

from agentos.adapters import Turn, run_agent
from agentos.config import Agent


def said(kind: str, text: str) -> None:
    print(json.dumps([kind, text[:2000]]), flush=True)


if __name__ == "__main__":
    ask, begun = json.load(sys.stdin), time.monotonic()
    r = asyncio.run(run_agent(Agent(**ask["agent"]), Turn(ask["words"], Path.cwd(), session=ask["session"], timeout=ask["minutes"] * 60, before=tuple(ask["before"])), said))
    print(json.dumps({"ok": r.ok, "kind": r.kind, "error": r.error[:1000], "session": r.session, "cost": r.cost, "tokens": r.tokens, "total": r.total, "seconds": time.monotonic() - begun}), flush=True)
