# Is a team better than one agent?

AgentOS has an orchestrator that plans, writes tests, hands out work and reviews it. That costs time and money. This folder measures whether what comes out is
really better than what one coding agent builds alone, with the same model.

This page was written before anything was measured: what gets built, how it's judged, and which numbers count as "better". The results are at the end, whichever way they
came out.

## What is compared

For every task there are three results, all by the same model at the same effort:

- **One agent, one go.** It gets the task and works until it says it's finished.
- **One agent, kept at it.** The same agent, in the same conversation, is then told to check its work point by point and to fix what's wrong. Again and again, until it has cost as
  much as AgentOS did on this task, or has found nothing to change twice in a row.
- **AgentOS.** `agentos run --yes` with its usual settings. It may only use that one model, for the orchestrator and for every agent.

The second one matters most. A team uses more tokens than one agent, so the question is whether that money is better spent on a team than on letting one agent look again.

Everyone gets the same words:

> Build what SPEC.md describes. Follow it exactly and completely: it gets checked afterwards with tests you don't see, for every rule in it. Use only Python and its standard library. Work
> offline: don't download anything, and don't look outside this folder. Test your work before you finish.

## What gets built

| Task | What it is | Judged by |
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

The first four are judged only by tests that other people wrote. Everyone finds the text of the standard next to `SPEC.md`, so the rules can be looked up. CommonMark's comes without its examples, because
those are the tests. A few cases may still be about something that the text leaves open. That's the same for everyone.

Practice showed how much this matters. In the first three rounds there was no such text, and in the fourth the one for `mustache` still lacked a few sentences. Every solution made the same seven mistakes there,
whoever built it, because nobody could have known better from what they had. With those sentences, in the fifth round, four were left, and again the same four for everyone.

For the others we wrote the tests, so there are three safeguards:

- Every test quotes the sentences of `SPEC.md` that it's about.
- Before anything was measured, we compared every single check with these sentences once more, because practice had shown one that asked for something its text doesn't say. Whatever could also be read in
  another way was taken out, or the text now says it plainly. That was the case in 19 places.
- Each task has a solution in `reference/` that passes all of them. We put 150 single mistakes into those of the four tasks above, one at a time. The tests notice 146. The other four are about things that the specs leave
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

Each task is built three times. What counts is how many of the hidden tests pass, in percent, and every task counts the same. AgentOS is compared with both of the others in the same way:

- The difference is the average over the tasks. Its 95% interval comes from drawing tasks, and builds within them, again and again at random (10,000 times).
- The p-value comes from the tasks alone: if AgentOS made no difference, each task would be as likely to come out for one side as for the other. It's the share of all 256 combinations that are at
  least as far apart as what was measured.
- AgentOS is **better** only if the whole interval is above zero and p is below 0.05. It's **worse** if the whole interval is below zero and p is below 0.05. Anything else is **open**: then this can't tell.

## What this can't tell

- These are tasks with an exact description, in Python, without a user interface. Whether a team also has better ideas or makes nicer pages isn't measured.
- It's about one model. With a stronger one, a single agent makes fewer mistakes, so there is less to gain. A weaker one also leads less well.
- The official test collections are public, so models may have seen them in training. That's the same for all sides.
- AgentOS normally picks a different model for each job. Here it can't, because then nobody could say whether the team or the model made the difference.

## Do it yourself

```bash
python3 benchmark/bench.py run my-run --agent sonnet --times 3
```

`--agent` is any agent that AgentOS knows, `--effort` is low to max, and `--tasks split` tries it with the smallest one. What's finished is kept, so you can stop it with Ctrl+C, and the same command goes on from there. Shutting
the sides off takes Linux and root. On other computers it works too, but then it's up to the models not to look anywhere else. This uses real models and costs real money, or a part of your plan's limits.

```bash
python3 benchmark/bench.py report my-run
```

This writes `results/my-run/README.md`. `bench.py grade my-run` runs the hidden tests again on what was built then, and `bench.py check` runs them on the solutions that are known to be right. Those for the four standards are thin
wrappers around well-known libraries, so they need `--python` with one that has `markdown-it-py`, `jsonschema` and `jmespath`. They pass everything, except for 7 cases that the `jsonschema` library doesn't manage.

## Results

Nothing has been measured yet.
