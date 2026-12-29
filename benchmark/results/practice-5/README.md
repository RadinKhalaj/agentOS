# practice-5

This was practice: these tasks were used to try out the measurement and to improve AgentOS, so they prove nothing.

**This can't tell whether AgentOS does better than one agent that had one go.** It passed 98.9% of the hidden tests, and the other one 98.9%. That's 0.0 points more (95% interval +0.0 to +0.0, p = 1.000).

**This can't tell whether AgentOS does better than one agent that was kept at it.** It passed 98.9% of the hidden tests, and the other one 98.9%. That's 0.0 points more (95% interval +0.0 to +0.0, p = 1.000).

![How many of the hidden tests passed, for each task and side](chart.svg)

| Task | Hidden tests | One agent, one go | One agent, kept at it | AgentOS |
| --- | ---: | ---: | ---: | ---: |
| links | 26 | 100.0% | 100.0% | 100.0% |
| mustache | 184 | 97.8% | 97.8% | 97.8% |
| **All tasks** |  | **98.9%** | **98.9%** | **98.9%** |
| Passed every test |  | 1 of 2 | 1 of 2 | 1 of 2 |

What it took, on average:

| For one build | One agent, one go | One agent, kept at it | AgentOS |
| --- | ---: | ---: | ---: |
| Minutes | 4 | 6 | 31 |
| Dollars, as the CLI counts them | 0.05 | 0.22 | 0.72 |
| Tokens, including what was read again | 1,012,912 | 2,917,575 | 8,330,396 |

## What was measured

- 2 matches, each with both sides, begun on 2026-12-29.
- Everyone was `claude-haiku-5-5` at medium effort. AgentOS 0.18.0 (commit `c57e99c`), claude 2.1.358 (Claude Code), Python 3.13.18.
- AgentOS used 1 to 3 agents and 3 tasks. 63% of what it cost was the orchestrator's: planning, writing tests and reviewing.
- In 1 of 2 matches AgentOS brought its work into the branch by itself, in 1 after `agentos land`, and in 0 there was nothing to bring in.
- The agent that was kept at it checked its work 3 to 4 more times. In 2 of 2 matches it found nothing more to change before it had cost as much as AgentOS.
- Both sides were shut off: they could see only their own folder, and reach only the service of their model.
- Things that look like someone wanted help from outside: 1. They are in the records under `odd`.
- 3 attempts were cut off by an outage or a used-up limit and done again. They are in `cut-off.jsonl`.

[How this works, and the rule for the answers](../../README.md). Each `.json` here is the record of a match, and the `.tar.xz` next to it has what both sides built. `python3 benchmark/bench.py grade practice-5` runs the hidden tests on that again, and `report` writes this page.
