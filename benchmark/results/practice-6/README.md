# practice-6

This was practice: these tasks were used to try out the measurement and to improve AgentOS, so they prove nothing.

**This can't tell whether AgentOS does better than one agent that had one go.** It passed 99.7% of the hidden tests, and the other one 99.7%. That's the same. With one build on each side, nobody can say how much of that is chance.

**This can't tell whether AgentOS does better than one agent that was kept at it.** It passed 99.7% of the hidden tests, and the other one 99.7%. That's the same. With one build on each side, nobody can say how much of that is chance.

![How many of the hidden tests passed, for each task and side](chart.svg)

| Task | Hidden tests | One agent, one go | One agent, kept at it | AgentOS |
| --- | ---: | ---: | ---: | ---: |
| jsonpath | 715 | 99.7% | 99.7% | 99.7% |
| **All tasks** |  | **99.7%** | **99.7%** | **99.7%** |
| Passed every test |  | 0 of 1 | 0 of 1 | 0 of 1 |

What it took, on average:

| For one build | One agent, one go | One agent, kept at it | AgentOS |
| --- | ---: | ---: | ---: |
| Minutes | 13 | 15 | 81 |
| Dollars, as the CLI counts them | 0.54 | 0.83 | 2.01 |
| Tokens, including what was read again | 4,501,781 | 8,607,853 | 22,367,423 |

## What was measured

- 1 match, each with both sides, begun on 2026-12-29.
- Everyone was `claude-haiku-5-5` at medium effort. AgentOS 0.18.0 (commit `9dfa47c`), claude 2.1.358 (Claude Code), Python 3.13.18.
- AgentOS used 2 agents and 4 tasks. 65% of what it cost was the orchestrator's: planning, writing tests and reviewing.
- In 1 of 1 matches AgentOS brought its work into the branch by itself, in 0 after `agentos land`, and in 0 there was nothing to bring in.
- The agent that was kept at it checked its work 3 more times. In 1 of 1 matches it found nothing more to change before it had cost as much as AgentOS.
- Both sides were shut off: they could see only their own folder, and reach only the service of their model.
- No match was cut off.

[How this works, and the rule for the answers](../../README.md). Each `.json` here is the record of a match, and the `.tar.xz` next to it has what both sides built. `python3 benchmark/bench.py grade practice-6` runs the hidden tests on that again, and `report` writes this page.
