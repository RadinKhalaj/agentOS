"""Start each vendor's real CLI the way AgentOS does. Needs them installed, but no logins: getting as
far as "you're not logged in" proves the launcher, the flags and the JSON schema all got through."""

import asyncio
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agentos import config, prompts, system  # noqa: E402
from agentos.adapters import Turn, run_agent  # noqa: E402


async def main() -> int:
    system.setup_console()
    print(system.describe())
    agents, bad = config.load(None).agents, 0
    for name in ("opus", "astra", "neon", "grok"):
        agent = agents[name]
        print(f"\n{name}: {system.resolve([agent.resolve_cli(), '--version'])}")
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            turn = Turn('Say "hi" & stop', Path(tmp), readonly=True, schema=prompts.REVIEW, timeout=60)
            r = await run_agent(agent, turn, lambda *a: None)
        print(f"  offline={r.offline} {r.error[:600]}")
        bad += not (r.ok or r.offline)
    return bad


sys.exit(asyncio.run(main()))
