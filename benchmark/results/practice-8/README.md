# practice-8

This was practice: these tasks were used to try out the measurement and to improve AgentOS, so they prove nothing.

**This can't tell whether AgentOS does better than one agent that had one go.** It passed 100.0% of the hidden tests, and the other one 100.0%. That's the same. With one build on each side, nobody can say how much of that is chance.

**This can't tell whether AgentOS does better than one agent that was kept at it.** It passed 100.0% of the hidden tests, and the other one 100.0%. That's the same. With one build on each side, nobody can say how much of that is chance.

![How many of the hidden tests passed, for each task and side](chart.svg)

| Part | Hidden tests | One agent, one go | One agent, kept at it | AgentOS |
| --- | ---: | ---: | ---: | ---: |
| links | 26 | 100.0% | 100.0% | 100.0% |
| split | 16 | 100.0% | 100.0% | 100.0% |
| **All parts** |  | **100.0%** | **100.0%** | **100.0%** |
| Passed every test |  | 2 of 2 | 2 of 2 | 2 of 2 |

What it took, on average:

| For one build | One agent, one go | One agent, kept at it | AgentOS |
| --- | ---: | ---: | ---: |
| Minutes | 4 | 6 | 59 |
| Dollars, as the CLI counts them | 0.05 | 0.21 | 1.23 |
| Tokens, including what was read again | 1,319,121 | 3,768,997 | 18,926,616 |

## What was measured

- 1 match, each with both sides, begun on 2026-12-29. In each of them, both built the whole project with its 2 parts.
- Everyone was `claude-haiku-5-5` at medium effort. AgentOS 0.18.0 (commit `c89fb14`), claude 2.1.358 (Claude Code), Python 3.13.18.
- AgentOS used 3 agents and 6 tasks. 58% of what it cost was the orchestrator's: planning, writing tests and reviewing.
- In 0 of 1 matches AgentOS brought its work into the branch by itself, in 1 after `agentos land`, and in 0 there was nothing to bring in.
- The agent that was kept at it checked its work 5 more times. In 1 of 1 matches it found nothing more to change before it had cost as much as AgentOS.
- Both sides were shut off: they could see only their own folder, and reach only the service of their model.
- Things that look like someone wanted help from outside: 9. They are in the records under `odd`.
- No match was cut off.

[How this works, and the rule for the answers](../../README.md). Each `.json` here is the record of a match, and the `.tar.xz` next to it has what both sides built. `python3 benchmark/bench.py grade practice-8` runs the hidden tests on that again, and `report` writes this page.
