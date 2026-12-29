# practice-1

This was practice: these tasks were used to try out the measurement and to improve AgentOS, so they prove nothing.

**This can't tell whether AgentOS does better than one agent that had one go.** It passed 46.9% of the hidden tests, and the other one 95.0%. That's 48.1 points less (95% interval -96.2 to +0.0, p = 1.000).

**This can't tell whether AgentOS does better than one agent that was kept at it.** It passed 46.9% of the hidden tests, and the other one 98.1%. That's 51.2 points less (95% interval -96.2 to -6.2, p = 0.500).

![How many of the hidden tests passed, for each task and side](chart.svg)

| Task | Hidden tests | One agent, one go | One agent, kept at it | AgentOS |
| --- | ---: | ---: | ---: | ---: |
| mustache | 184 | 96.2% | 96.2% | 0.0% |
| split | 16 | 93.8% | 100.0% | 93.8% |
| **All tasks** |  | **95.0%** | **98.1%** | **46.9%** |
| Passed every test |  | 0 of 2 | 1 of 2 | 0 of 2 |

What it took, on average:

| For one build | One agent, one go | One agent, kept at it | AgentOS |
| --- | ---: | ---: | ---: |
| Minutes | 2 | 3 | 11 |
| Dollars, as the CLI counts them | 0.03 | 0.05 | 0.15 |

## What was measured

- 2 matches, each with both sides, begun on 2026-12-29.
- Everyone was `claude-haiku-5-5` at medium effort. AgentOS 0.17.0 (commit `d8247ef`, with changes that were not committed), claude 2.1.358 (Claude Code), Python 3.13.18.
- AgentOS used 1 to 2 agents and 1 to 2 tasks. 48% of what it cost was the orchestrator's: planning, writing tests and reviewing.
- In 1 of 2 matches AgentOS brought its work into the branch by itself, in 0 after `agentos land`, and in 1 there was nothing to bring in.
- The agent that was kept at it checked its work 3 to 4 more times. In 2 of 2 matches it found nothing more to change before it had cost as much as AgentOS.
- Both sides were shut off: they could see only their own folder, and reach only the service of their model.
- No match was cut off.

[How this works, and the rule for the answers](../../README.md). Each `.json` here is the record of a match, and the `.tar.xz` next to it has what both sides built. `python3 benchmark/bench.py grade practice-1` runs the hidden tests on that again, and `report` writes this page.
