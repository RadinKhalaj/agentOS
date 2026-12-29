# practice-7

This was practice: these tasks were used to try out the measurement and to improve AgentOS, so they prove nothing.

**This can't tell whether AgentOS does better than one agent that had one go.** It passed 99.1% of the hidden tests, and the other one 97.4%. That's 1.7 points more. With one build on each side, nobody can say how much of that is chance.

**This can't tell whether AgentOS does better than one agent that was kept at it.** It passed 99.1% of the hidden tests, and the other one 97.4%. That's 1.7 points more. With one build on each side, nobody can say how much of that is chance.

![How many of the hidden tests passed, for each task and side](chart.svg)

| Part | Hidden tests | One agent, one go | One agent, kept at it | AgentOS |
| --- | ---: | ---: | ---: | ---: |
| jsonpath | 715 | 99.7% | 99.7% | 99.7% |
| links | 26 | 100.0% | 100.0% | 100.0% |
| mustache | 184 | 96.2% | 96.2% | 96.7% |
| split | 16 | 93.8% | 93.8% | 100.0% |
| **All parts** |  | **97.4%** | **97.4%** | **99.1%** |
| Passed every test |  | 1 of 4 | 1 of 4 | 2 of 4 |

What it took, on average:

| For one build | One agent, one go | One agent, kept at it | AgentOS |
| --- | ---: | ---: | ---: |
| Minutes | 13 | 15 | 46 |
| Dollars, as the CLI counts them | 0.82 | 1.16 | 2.60 |
| Tokens, including what was read again | 6,269,731 | 11,444,384 | 27,888,906 |

## What was measured

- 1 match, each with both sides, begun on 2026-12-29. In each of them, both built the whole project with its 4 parts.
- Everyone was `claude-haiku-5-5` at medium effort. AgentOS 0.18.0 (commit `71fbd73`), claude 2.1.358 (Claude Code), Python 3.13.18.
- AgentOS used 4 agents and 8 tasks. 41% of what it cost was the orchestrator's: planning, writing tests and reviewing.
- In 1 of 1 matches AgentOS brought its work into the branch by itself, in 0 after `agentos land`, and in 0 there was nothing to bring in.
- The agent that was kept at it checked its work 3 more times. In 1 of 1 matches it found nothing more to change before it had cost as much as AgentOS.
- Both sides were shut off: they could see only their own folder, and reach only the service of their model.
- Things that look like someone wanted help from outside: 3. They are in the records under `odd`.
- No match was cut off.

[How this works, and the rule for the answers](../../README.md). Each `.json` here is the record of a match, and the `.tar.xz` next to it has what both sides built. `python3 benchmark/bench.py grade practice-7` runs the hidden tests on that again, and `report` writes this page.
