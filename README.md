# AgentOS

One orchestrator model running a team of coding agents on your project, in parallel. Built for hackathons.

You describe what you want. The orchestrator (Claude Opus 5.6 by default) splits it into tasks and assigns each to
the model that suits it. The agents build at the same time, each in its own checkout. The orchestrator tests, reviews
and merges their work, then lands it in your branch as commits **by you**.

```
             goal ──► orchestrator ──► plan ──► you approve
                                                  │
              ┌──────────────┬──────────────┬─────┴────────┐
            fable          sonnet         astra          neon       one git worktree each
              └──────────────┴──────┬───────┴──────────────┘
                     check ► review ► merge ◄── sent back with feedback if it fails
                                    │
                    test and review the whole ──► your branch
```

## Set up

You need Python 3.11+, git, and macOS, Linux or WSL. AgentOS has no dependencies and no API keys of its own: it drives
the coding CLIs you're already logged in to. Install the ones you want; it works with whatever it finds.

| Agent | Model | CLI | Log in |
|---|---|---|---|
| `opus`, `fable`, `sonnet` | Claude Opus 5.6, Fable 5.2, Sonnet 5.6 | [`claude`](https://code.claude.com/docs) | `claude`, then `/login` |
| `astra` | GPT-6.3 Astra | [`codex`](https://developers.openai.com/codex) | `codex login` |
| `neon` | Gemini 4 Neon | [`agy`](https://antigravity.google/docs/cli) (Google plan) or [`gemini`](https://geminicli.com) (API key) | run `agy`, or set `GEMINI_API_KEY` |
| your own | anything | `opencode`, or any command | see [Configure](#configure) |

```bash
pipx install git+https://github.com/RadinKhalaj/agentOS
```

Then, in your project's repo:

```bash
agentos init
```

```bash
agentos doctor --ping
```

`doctor --ping` sends each agent a tiny real request. Do this before the hackathon starts: it catches expired logins and
models your plan doesn't include.

## Use

```bash
agentos run "a habit tracker with streaks and a shareable public page"
```

```bash
agentos run -f BRIEF.md --time 5h
```

It prints the plan and opens a dashboard. Approve it, or say what to change. While it runs, type in the terminal or the
dashboard to steer: "use Postgres instead", "add a landing page", "what's left?".

| | |
|---|---|
| `agentos say "..."` | message the orchestrator from another terminal |
| `agentos status` | where things stand |
| `agentos stop`, `agentos resume` | pause and continue; also recovers from a crash or closed laptop |
| `agentos land` | merge a run that finished with gaps |
| `agentos ui` | look back at the last run |
| `agentos clean` | delete leftover branches and worktrees |

Useful flags for `run`: `--time 3h` scopes the plan to fit and wraps up when time runs out, `--yes` skips plan approval,
`-v` prints everything the agents do.

**Tips.** Put real detail in the brief: judging criteria, must-have features, stack, design taste. Put API keys in `.env`
before starting; every agent gets a copy and it is never committed. Commit your own changes first, because agents start
from your last commit.

## What happens when things go wrong

- **An agent hits a rate limit, crashes or times out:** another one takes over its partial work. The orchestrator has fallbacks too.
- **A check or review fails:** the task goes back to the same agent with the feedback, twice at most.
- **Two agents touch the same lines:** the later one resolves the conflict before merging.
- **A task still fails:** whatever depends on it is held, the partial work stays on a branch, and the orchestrator plans a follow-up.
- **The combined check fails at the end:** nothing lands on its own. You decide with `agentos land`.

## Commits are yours

Agents only edit files. AgentOS makes every commit, one per task, using your git name and email. Anything an agent commits
itself is folded into that commit, and AI co-author and "generated with" lines are removed. AgentOS refuses to run if git's
identity is unset or belongs to an AI tool. `agentos init` also adds a `commit-msg` hook that removes those lines when you
use the CLIs directly. It never pushes.

## Configure

Settings live in `.agentos/config.toml`, which git ignores. `agentos init` writes one with every option explained. Put the
same file at `~/.config/agentos/config.toml` to reuse it everywhere.

```toml
[orchestrator]
agent = "opus"

[agents.sonnet]
max_parallel = 4

[agents.glm]                          # any provider, through opencode
cli = "opencode"
model = "opencode/glm-5.3-flash-free"
good_at = "cheap boilerplate"

[agents.aider]                        # or any program that takes a prompt and edits files
cli = "command"
command = ["aider", "--yes", "--no-auto-commits", "--message-file", "{prompt_file}"]
good_at = "small edits"
```

`good_at` is what the orchestrator reads when handing out work, so tune it to your experience.

### Safety

Agents run commands on your machine without asking you each time. `autonomy = "guarded"` (the default) keeps each CLI's own
protection: Claude's auto mode, Codex's workspace sandbox (with network, so installs work), Gemini's edit-only mode.
`"yolo"` turns all of that off; use it only in a container or VM. In either mode, AgentOS runs the plan's setup and check
commands unsandboxed. You see those before approving, but follow-up tasks added later aren't shown for approval.

### Costs

Every task costs at least two model calls (build and review), and agents running in parallel use up plan limits quickly.
To spend less, set `review = false`, disable `fable`, or lower `max_parallel`. `max_cost_usd` stops new tasks past a limit,
but it only counts what the CLIs report in dollars: Claude and opencode do, Codex, Gemini and Antigravity don't.

## Develop

```bash
python3 -m unittest discover -s tests
```

Tests use fake CLIs that speak each vendor's real output format, so they are free and need no logins.

| File | |
|---|---|
| `orchestrator.py` | the run loop: plan, schedule, check, review, merge |
| `adapters.py` | launching each CLI and reading its output. New CLIs go here |
| `gitops.py` | worktrees, commits, merging, attribution |
| `prompts.py` | everything the models are told |
| `server.py`, `ui.html` | the dashboard (localhost only, token protected) |
| `cli.py`, `config.py` | commands and settings |
