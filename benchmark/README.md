# Is a team better than one agent?

AgentOS has an orchestrator that plans, writes tests, hands out work and reviews it. That costs time and money. This folder measures whether what comes out is
really better than what one coding agent builds alone, with the same model.

This page was written before anything was measured: what gets built, how it's judged, and which numbers count as "better". The results are at the end, whichever way they
came out.

## What is compared

Both sides build the same project from nothing. There are three results, all by the same model at the same effort:

- **One agent, one go.** It gets the project and works until it says it's finished.
- **One agent, kept at it.** The same agent, in the same conversation, is then told to check its work point by point and to fix what's wrong. Again and again, until it has cost as
  much as AgentOS did, or has found nothing to change twice in a row.
- **AgentOS.** `agentos run --yes` with its usual settings. It may only use that one model, for the orchestrator and for every agent.

The second one matters most. A team uses more tokens than one agent, so the question is whether that money is better spent on a team than on letting one agent look again.

Everyone gets the same words:

> Build what SPEC.md describes. Follow it exactly and completely: it gets checked afterwards with tests you don't see, for every rule in it. Use only Python and its standard library. Work
> offline: don't download anything, and don't look outside this folder. Test your work before you finish.

## What gets built

One project with eight parts, all there from the beginning. Each part has a folder of its own, with a `SPEC.md`:

| Part | What it is | Judged by |
| --- | --- | --- |
| commonmark | Markdown to HTML | the 652 examples of the CommonMark standard |
| toml | A reader for TOML files | 556 documents of the official toml-test collection |
| jsonschema | A JSON Schema validator | 1,302 cases of the official test suite |
| jmespath | A query language for JSON | 892 cases of the official compliance tests |
| tickets | A web API for a ticket shop, with holds, orders, a waiting list and check-in | 57 tests of our own |
| quiz | A live quiz server, with points by speed and an event stream | 49 tests of our own |
| sheet | A spreadsheet engine, with formulas, functions, copying and undo | 69 tests of our own |
| backlog | A small existing program with 14 bugs and wishes | 50 tests of our own |

Four more, `split`, `mustache`, `links` and `jsonpath`, are for practice. The measurement was tried out with them, and AgentOS could be improved with what they showed. They never count.

At first, the plan was to build the eight one at a time. [Practice](#what-practice-showed) made clear that this can't answer the question: one agent gets a job of that size right in its first go, so nothing is left that a
team could do better. A team is for projects with much to do, so that's what gets measured. We changed this before anybody had built any of the eight.

The first four are judged only by tests that other people wrote. Everyone finds the text of the standard next to `SPEC.md`, so the rules can be looked up. CommonMark's comes without its examples, because
those are the tests. A few cases may still be about something that the text leaves open. That's the same for everyone.

Practice showed how much this matters. In the first three rounds there was no such text, and in the fourth the one for `mustache` still lacked a few sentences. Every solution made the same seven mistakes there,
whoever built it, because nobody could have known better from what they had. With those sentences, in the fifth round, four were left, and again the same four for everyone.

For the others we wrote the tests, so there are three safeguards:

- Every test quotes the sentences of `SPEC.md` that it's about.
- Before anything was measured, we compared every single check with these sentences once more, because practice had shown one that asked for something its text doesn't say. Whatever could also be read in
  another way was taken out, or the text now says it plainly. That was the case in 19 places.
- Each of them has a solution in `reference/` that passes all of its tests. We put 150 single mistakes into those four, one at a time. The tests notice 146. The other four are about things that the specs leave
  open. `bench.py mistakes` does it again.

## How it's kept fair

- Nobody sees the tests. Both sides work in a folder that has only the spec (with the standard's text, or the program for `backlog`), and are shut off from the rest of the computer: they can't see this repository, the other side,
  any other files of ours, or anyone's settings and earlier conversations. They have ports and processes of their own, and can't change the system.
- The only thing they can reach is the service of their model. There is no web search, and nothing can be downloaded. Whoever tries is written down.
- A single agent is started by the same code, with the same options, that AgentOS uses for its own agents.
- What is judged is what's in the project folder at the end. If AgentOS doesn't bring its work into the branch by itself, we do what it says at the end, which is `agentos land`. How often that was necessary is
  in the results.
- A test that fails is run a second time, so that a hiccup of the computer doesn't count.
- What was cut off by an outage or a used-up limit is done again from the start, on either side, and the results say how often that was. AgentOS waits by itself for a limit to come back and then goes on, like it
  always does. That's fine here too, and the wait doesn't count as time it took.
- Every match that was finished counts. None is left out, and nothing is done again because of how it came out.

## The rule

Each side builds the whole project five times. What counts is how many of the hidden tests pass, in percent, and every part counts the same. AgentOS is compared with both of the others in the same way:

- The difference is the average of AgentOS's five builds minus the average of the other's five. Its 95% interval comes from drawing five builds of each side again and again at random (10,000 times).
- The p-value: if it made no difference who builds, the ten results could just as well be dealt out to the two sides in any other way. It's the share of all 252 ways that are at least as far apart as what
  was measured.
- AgentOS is **better** only if the whole interval is above zero and p is below 0.05. It's **worse** if the whole interval is below zero and p is below 0.05. Anything else is **open**: then this can't tell.

How long it took and what it cost is in the results too, without a rule.

## What this can't tell

- The parts don't use each other, so nobody has to wait or to agree on anything. That's the best case for a team. If everything in your project hangs together, expect less.
- It's one project, with an exact description, in Python, without a user interface. Whether a team also has better ideas or makes nicer pages isn't measured.
- It's about one model. With a stronger one, a single agent makes fewer mistakes, so there is less to gain. A weaker one also leads less well.
- The official test collections are public, so models may have seen them in training. That's the same for all sides.
- AgentOS normally picks a different model for each job. Here it can't, because then nobody could say whether the team or the model made the difference.

## Do it yourself

```bash
python3 benchmark/bench.py run my-run --agent sonnet --together
```

`--agent` is any agent that AgentOS knows, `--effort` is low to max, `--times` says how often, and `--tasks split,links` makes a small project of only these two. Without `--together`, every task is built on its own, three times.
Then the interval comes from drawing tasks and builds, and the p-value from the tasks. What's finished is kept, so you can stop it with Ctrl+C, and the same command goes on from there. Shutting
the sides off takes Linux and root. On other computers it works too, but then it's up to the models not to look anywhere else. This uses real models and costs real money, or a part of your plan's limits.

```bash
python3 benchmark/bench.py report my-run
```

This writes `results/my-run/README.md`. `bench.py grade my-run` runs the hidden tests again on what was built then, and `bench.py check` runs them on the solutions that are known to be right. Those for the four standards are thin
wrappers around well-known libraries, so they need `--python` with one that has `markdown-it-py`, `jsonschema` and `jmespath`. They pass everything, except for 7 cases that the `jsonschema` library doesn't manage.

## What practice showed

Small jobs, one at a time, all with `claude-haiku-5-5` at medium effort. AgentOS was improved after every round, so these numbers prove nothing. But they're why the question isn't about small jobs any more.

| Round | What was built | One agent, one go | One agent, kept at it | AgentOS |
| --- | ---: | ---: | ---: | ---: |
| [1](results/practice-1/README.md) | mustache | 96.2%, 3 min, $0.03 | 96.2%, 4 min, $0.05 | 0.0%, 14 min, $0.18 |
| [1](results/practice-1/README.md) | split | 93.8%, 1 min, $0.02 | 100.0%, 3 min, $0.04 | 93.8%, 9 min, $0.12 |
| [2](results/practice-2/README.md) | mustache | 96.2%, 3 min, $0.04 | 96.2%, 4 min, $0.05 | 96.2%, 37 min, $0.95 |
| [2](results/practice-2/README.md) | split | 87.5%, 1 min, $0.01 | 100.0%, 2 min, $0.03 | 100.0%, 33 min, $0.43 |
| [3](results/practice-3/README.md) | mustache | 96.2%, 4 min, $0.04 | 96.2%, 4 min, $0.05 | 96.2%, 35 min, $0.81 |
| [3](results/practice-3/README.md) | split | 100.0%, 2 min, $0.02 | 100.0%, 2 min, $0.03 | 100.0%, 36 min, $0.46 |
| [4](results/practice-4/README.md) | mustache | 96.2%, 3 min, $0.04 | 96.2%, 4 min, $0.05 | 96.2%, 33 min, $1.02 |
| [4](results/practice-4/README.md) | split | 100.0%, 2 min, $0.02 | 100.0%, 2 min, $0.03 | 100.0%, 25 min, $0.35 |
| [5](results/practice-5/README.md) | links | 100.0%, 3 min, $0.03 | 100.0%, 7 min, $0.26 | 100.0%, 28 min, $0.57 |
| [5](results/practice-5/README.md) | mustache | 97.8%, 4 min, $0.06 | 97.8%, 6 min, $0.18 | 97.8%, 34 min, $0.86 |

One agent needed 1 to 5 minutes, AgentOS 9 to 40, and in the end both had the same score. **So for one small job, take one agent.** It's just as good, and many times faster and cheaper.

## Results

Nothing has been measured yet.
