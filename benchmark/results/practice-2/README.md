# practice-2

This was practice: these tasks were used to try out the measurement and to improve AgentOS, so they prove nothing.

**This can't tell whether AgentOS does better than one agent that had one go.** It passed 98.1% of the hidden tests, and the other one 91.8%. That's 6.2 points more (95% interval +0.0 to +12.5, p = 1.000).

**This can't tell whether AgentOS does better than one agent that was kept at it.** It passed 98.1% of the hidden tests, and the other one 98.1%. That's 0.0 points more (95% interval +0.0 to +0.0, p = 1.000).

![How many of the hidden tests passed, for each task and side](chart.svg)

| Task | Hidden tests | One agent, one go | One agent, kept at it | AgentOS |
| --- | ---: | ---: | ---: | ---: |
| mustache | 184 | 96.2% | 96.2% | 96.2% |
| split | 16 | 87.5% | 100.0% | 100.0% |
| **All tasks** |  | **91.8%** | **98.1%** | **98.1%** |
| Passed every test |  | 0 of 2 | 1 of 2 | 1 of 2 |

What it took, on average:

| For one build | One agent, one go | One agent, kept at it | AgentOS |
| --- | ---: | ---: | ---: |
| Minutes | 2 | 3 | 35 |
| Dollars, as the CLI counts them | 0.02 | 0.04 | 0.69 |
| Tokens, including what was read again | 394,323 | 946,469 | 8,375,428 |

## What was measured

- 2 matches, each with both sides, begun on 2026-12-29.
- Everyone was `claude-haiku-5-5` at medium effort. AgentOS 0.17.0 (commit `d8247ef`, with changes that were not committed), claude 2.1.358 (Claude Code), Python 3.13.18.
- AgentOS used 1 agent and 3 to 4 tasks. 58% of what it cost was the orchestrator's: planning, writing tests and reviewing.
- In 0 of 2 matches AgentOS brought its work into the branch by itself, in 2 after `agentos land`, and in 0 there was nothing to bring in.
- The agent that was kept at it checked its work 2 to 4 more times. In 2 of 2 matches it found nothing more to change before it had cost as much as AgentOS.
- Both sides were shut off: they could see only their own folder, and reach only the service of their model.
- No match was cut off.

[How this works, and the rule for the answers](../../README.md). Each `.json` here is the record of a match, and the `.tar.xz` next to it has what both sides built. `python3 benchmark/bench.py grade practice-2` runs the hidden tests on that again, and `report` writes this page.
