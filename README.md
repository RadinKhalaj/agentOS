<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/logo-dark.svg">
  <img src="assets/logo-light.svg" alt="AgentOS" height="72">
</picture>

Type an idea and watch several models build it side by side. Take the version you like, and a team of coding agents goes on from there, while it
runs in the middle of your window and you point at whatever should change. Built for hackathons.

One orchestrator model leads the team. It can be Claude, GPT, Gemini, Grok or anything else with a CLI, and it decides
how many agents the job needs and what each one is: its role, model, effort and instructions. They build at the same time,
each in its own checkout. What passes its check and opens in a browser goes into the product right away, so that others can build on it. Meanwhile
the orchestrator writes tests for it, runs them and reviews it, and what isn't good enough goes back. Only what it has approved
lands in your branch, as commits **by you**.

**[The guide (PDF, 46 pages)](guide/AgentOS-Guide.pdf)** shows how to work fast with it, what every feature is for and when to use it. Its third page has
the ten habits that save the most time. If this is your first hackathon, start with [Path](#at-a-hackathon), which has every step with a time.

![A simulated run: the product runs in the middle of the window, a heading in it is pointed at, and the chat with the orchestrator is next to it](assets/window.png)

```
             goal ──► orchestrator ──► team + plan ──► you approve
                                                          │
           ┌───────────────────┬───────────────────┬──────┴───────────┐
     realtime backend     frontend & design     data import       demo & docs      one git worktree each
       on astra              on fable            on sonnet          on neon
           └───────────────────┴─────────┬─────────┴──────────────────┘
               check ► open it in a browser ► merge, and others build on it
                                         │
          orchestrator's edge-case tests ► its review ► approved ◄── sent back with feedback if it fails
                                         │
                  test and review the whole ──► your branch ──► push (only what was approved)
```

## Set up

You need Python 3.11+ and git, on Windows, macOS or Linux. AgentOS has no dependencies and no API keys of its own: it drives
the coding CLIs you're already logged in to, or gives them the API keys you add. Install the ones you want; it works with whatever it finds.

| Agent | Model | CLI | Log in |
|---|---|---|---|
| `opus`, `fable`, `sonnet` | Claude Opus 5.6, Fable 5.2, Sonnet 5.6 | [`claude`](https://code.claude.com/docs) | `claude`, then `/login` |
| `astra` | GPT-6.3 Astra | [`codex`](https://developers.openai.com/codex) | `codex login` |
| `neon` | Gemini 4 Neon | [`agy`](https://antigravity.google/docs/cli) (Google plan) or [`gemini`](https://geminicli.com) (API key) | run `agy`, or set `GEMINI_API_KEY` |
| `grok` | Grok 4.6 | `grok`, from `npm i -g @xai-official/grok` | `grok login`, or set `XAI_API_KEY` |
| any model of OpenRouter, DeepSeek, Mistral or Groq | your choice | `opencode`, from `npm i -g opencode-ai` | `agentos keys add openrouter` |
| your own | anything | `opencode`, or any command | see [Configure](#configure) |

No subscription? Use an API key instead, for any of them:

```bash
agentos keys add openai
```

The services are `openai`, `google`, `anthropic`, `xai`, `openrouter`, `deepseek`, `mistral` and `groq`. The key is checked, then kept in a file
in your user folder, and given only to the CLI that needs it, not to your project's own commands. If you're also logged in with a
subscription, the key is used, and billed. `agentos keys` lists them and `agentos keys remove openai` takes one away.

```bash
pipx install git+https://github.com/RadinKhalaj/agentOS
```

On Windows, install [Git for Windows](https://git-scm.com) first: AgentOS runs commands in the Git Bash that comes with
it, so plans and tests work the same everywhere. AgentOS itself runs from PowerShell, cmd or Windows Terminal. If you
don't have `pipx`:

```powershell
py -m pip install --user pipx; py -m pipx ensurepath
```

Then put it on your desktop:

```bash
agentos desktop
```

That adds an AgentOS icon on Windows, macOS or Linux. It opens a window that starts with your projects: make a new one, open
or continue one, or paste a link to join a teammate's session. The window uses Edge or Chrome; without either it opens in
your normal browser. Closing it stops your agents, and you can continue where they left off. `agentos desktop --remove`
takes the icon away.

If you'd rather use a terminal, in your project's repo:

```bash
agentos init
```

```bash
agentos doctor --ping
```

`doctor --ping` sends each agent a tiny real request. Do this before the hackathon starts: it catches expired logins and
models your plan doesn't include.

## Use

Want to look around first? This runs everything with pretend agents, in a small project of its own. It needs no account and costs nothing:

```bash
agentos simulate
```

For real work, start it in your project:

```bash
agentos
```

This opens a window in your browser. Tell the orchestrator what you want. It looks through your repository first, without
changing anything, and comes back with a team and a plan. It sees your last commit, so commit new changes before you start,
and name the files that matter most ("read `docs/spec.md` first").

Nothing is built until you press **Start the team**. Then you can watch it from two sides, and switch between them above the picture:
**Product** is what is being built, running, and **Team** is who builds it.

### See it before it's built

Type your idea and press **Sketch it first**. Three models each make a page you can click through, and each goes another way: a clear one, a
bold one and a simple one. That usually takes a few minutes. They stand next to each other, running, as on a computer or as on a phone.

![Three sketches of one idea side by side, each by another model and in another style, with a button under each to build it](assets/sketches.png)

- **Open one** and use it. Press **Point**, click on something in it and say what should be different, and whoever made it changes that.
- **Build this one** gives it to the team, which builds the real thing to look and work like it.
- **Sketch 3 more** if none is right yet. You can say what the next ones should be like.

A sketch is one page with made-up contents. Nothing in your project changes until you have one built.

### Race for the first version

Type your idea and press **Race**, and nobody waits for a plan. Two or three models each build the whole first version at the same time, in a way
of their own: a natural one, a bold one and a simple one. They grow next to each other, running, and they are what you see first if you open the window meanwhile. You can open any
of them and try it out while it's being built.

![Three versions of the whole product side by side, each by another model. One is ready, two are still being built, and under each is a button to take it](assets/race.png)

- **Take this one** whenever you like, even if it isn't finished yet. The others stop. The team tests and checks the one you took like any other
  work, goes on from there, and brings over what the others did better.
- **Say something** in the chat while they build, and all of them hear it.
- **None of these?** Say what you miss, and you get new ones.
- **You don't have to be there.** Once all of them are ready, you have ten minutes to pick one. Then the orchestrator does. **I need longer** stops the clock.
- **One builder** is the quickest way to something small: it builds the whole thing in one go, and the team goes on from there.

It works from a sketch too (**Race to build it**), and for the next version of something that exists already: then all of them go on from what is there, and what works now has to work
afterwards too. Until you take one, three builders use about three times as much of your plans as one. What they made is kept on branches. In a terminal it's
`agentos run --race "a habit tracker"`, and you can say how many, or who:

```bash
agentos run --race "opus, astra" "a habit tracker with streaks"
```

### Watch it grow

Press **Product**. From the first piece that opens in a browser, what is merged runs in the middle of the window, and after every merge the newest
version is in its place. You can use it there, go to its other pages, or look at it the way a phone shows it.

- **You don't have to set that up.** Plain pages just open. If a command starts the project, such as `npm run dev`, the plan names it and
  you see it before you say yes, or AgentOS finds it in the project and asks you first. It runs on your computer, in a checkout of its own.
- **It stays up.** If the newest version doesn't start, you go on with the one before it and see why. **Have it fixed** gives that to the team,
  with the error.
- **Logging in with Google, GitHub and the like** only works at the address you registered with them. Fix the port in the start command, say
  `start = "npm run dev -- --port 3000"` in the [settings](#configure), and log in at `http://localhost:3000` in your browser. The product you
  have open keeps that port. Checks of new work take others, and while you rehearse the demo there, it makes room and comes back by itself.
- **Look over someone's shoulder.** The menu above it also has what each agent is working on right now, before anybody has checked it.
- **Every version is kept**, with its picture, under **Versions**. Click one and it runs as it was then. If that was better, go back to it: what came
  after it is kept on a branch.
- **Your teammates see it too**, as pictures that are taken after every merge, and can point at those.

### Point at it

Press **Point**, click on anything in the product, or drag over an area, and say what should change: "larger", "say what it does", "sort these by
date". An agent gets that with everything it needs: what you pointed at, where it comes from in the source, and how it looks now.

- **It doesn't wait for the plan.** While the team is busy, whoever built that part does it if they are free, or someone joins just for that.
  After a run, no plan is needed at all. It's tested and checked like everything else, only in one go, so it usually takes minutes.
- **Show me 3 ways** is for when you don't know what would be better. Three models do it, each in its own way, and you try them out in place. Only the
  one you take is tested and merged, also with a change if you say one. If you don't pick one within ten minutes, the orchestrator does.
- **A number** marks the place until it's done.

![Three ways to do the same thing, by three models, each running in place, with a button under each to take it](assets/ways.png)

### The team

![The same run from the other side: the orchestrator in the middle and its team around it, each with what they are doing right now](assets/team.png)

Each agent's dial shows what it's doing right now, a dotted line
joins whoever is working to the orchestrator, and the line at the bottom fills in as tasks are merged. Click anyone to see
their brief, tests and log. You chat with the orchestrator, and it directs everyone else.

The picture stands still by itself: only its words, numbers, marks and colours change. You can move everyone in it. Drag an
agent or an orchestrator where you want it, on a phone after holding it for a moment, or use Shift and the arrow keys. The
window remembers it for this project, and **Tidy up** puts everyone back.

### When a run is over

Say what's next in the same window: "now add a search", "make the header blue", or something else entirely. The orchestrator
chooses the team again for each prompt, so a small change gets a small team, and a big one gets more people.

**Everyone hears the whole story first.** Before anyone starts, the orchestrators and all agents are told what happened in this
project so far: what you asked for and said, who built what and in which files, what was decided and agreed, and how it ended.
Those who are new get to know it too. You can read it under **Show all messages**.

- **Work that hasn't landed**, because you stopped the last run or something in it was missing, is where the next one starts.
  Both land together. If you'd rather begin again without it, say so.
- **Just ask** if you only want to know something: "which database did we take?" You get an answer, and nothing is built.
- **Come back later.** Close the window, and `agentos` shows the last run the next time and goes on from it.

`agentos run "..."` stays open after a run too: type what's next in the window or right there in the terminal.

### Your team, your call

The orchestrator designs the team, and you can change it whenever you like: before you start, while you look at the plan, or
in the middle of the run.

- **Add an agent** with a role, a model and a brief. The orchestrator finds work for them.
- **Click an agent** to change its model, effort, role or brief.
- **Remove an agent** by clicking it and pressing **Remove from the team**. Its unfinished work moves to the others, who
  carry on from its files. Once a run has started, the last agent can't be removed.
- **Click the orchestrator** to put another model in charge, change how hard it thinks, or tell it how to lead ("keep the
  team small", "be strict about accessibility"). This works at any moment, even while it's thinking: the new one takes over
  with the plan, tests and history intact. It always has to test and review everything, whatever you tell it.
- **Any model your tools offer**, not just the ones in the table above. AgentOS asks Codex and Grok which models your
  account has and lists them all wherever you pick a model. They're only used if you pick them or name one ("put
  gpt-6.2-sol in charge"). For anything else, see [Configure](#configure).
- **Say which agents may be used** with **any agent** under the chat box: only Astra, Opus and Sonnet, for example. Or tell the
  orchestrator, "only use Astra, Opus and Sonnet" or "no Fable". It holds for the team, whoever steps in, second reviewers and testers.
  The orchestrator has to be one of them too, unless you put another in charge yourself. The project remembers it.
- **Say how hard they think**: for a model, or for one orchestrator or agent. See [below](#how-hard-they-think).
- **Pick a team size** next to the chat box, or `-n 3` on the command line.
- **More than one orchestrator**, for big projects: see [below](#several-orchestrators).
- Or just say it: "do this with two agents", "put Grok on the frontend".

**Start with a team you like.** The menu next to the team size has a few that come with AgentOS, and those you saved. Save the team of
a run under **Dashboard**, **Library**, or with `agentos packs save "My team"`, and start with it anywhere: `agentos run --team my-team`.

From a terminal: `agentos team`, `agentos team add "Mobile developer" -m grok`, `agentos team set ID -m opus`,
`agentos team remove ID`, `agentos team set orchestrator -m grok -b "Keep it simple"`. And `agentos only astra opus sonnet`,
`agentos only not fable`, or `agentos only all` to lift it.

### How hard they think

Every orchestrator and every agent thinks at an effort: low, medium, high, extra high or max. More effort finds more, and it takes
longer and costs more. If you change nothing, each model thinks as usual, and the orchestrator can pick another effort for an agent
when it plans.

- **For an orchestrator or an agent:** click it and choose under **Effort**. Before you start, you can also choose it for the one that
  leads right under the chat box, next to its model, and for several under **orchestrators as needed**.
- **For a model**, whoever runs on it: press **any agent** under the chat box and choose next to its name.
- **In the chat:** "Opus should think at max effort", "everyone at low effort", "the tester can think less".
- **In a terminal:**

```bash
agentos effort opus max
```

`agentos effort` alone shows what is set, `agentos effort opus usual` takes it back, and `agentos effort b-dev low` is for one agent of
the run. For one run only, there is `agentos run --effort "opus max, sonnet low" "..."`.

What you set for one of them counts first, then what you set for its model, then what the plan says. It counts from the next step on: what
someone is doing right now goes on as it was. The window and `agentos effort` remember it for the project. What you say in the chat is for
this run.

| Tool | Levels |
|---|---|
| Claude Code | low, medium, high, extra high, max |
| Codex | what the model offers: usually low to max, for some low to extra high |
| Grok | low to extra high |
| Antigravity | low, medium, high |
| OpenCode | whatever the model offers under these names |
| Gemini CLI | can't be changed |

If you ask for more than a model takes, it gets the closest it has.

### At a hackathon

Building is only half of it. The rest is in **Dashboard**, **Hackathon**, and all of it is optional.

![The Hackathon tab in a simulation: how much time is left, the autopilot at work, and every step with what is done and what is next](assets/hackathon.png)

**Never been to one?** Start under **Path**. It lists every step from the event's page to handing it in, with a time for each, and shows what is
done and what is next. Or press **Take it from here**: the autopilot takes the steps by itself. It gets ideas and has the best one built, lets the
judges look and has the team do what they say for as long as that helps, then rehearses, writes the pitch, makes the slides and records the video. You
still say yes to each plan, and to the commands that run on your computer, and it hands nothing in. It asks models and starts runs without
asking you each time, so it uses your accounts. You can switch it off at any time. If it needs you, the bell tells you, and so does a
phone with **Notify me**.

1. **Say what the event asks for.** Paste the address of its page, or its text. AgentOS finds the deadline, what is judged and how much each
   part counts, who judges, the prizes and the rules. You check it, and from then on plans, tests and reviews go by that. Runs end in
   time to rehearse, and you're told when to stop adding features, when to freeze the code and when to hand it in. If time gets short,
   the orchestrator drops what matters least.
2. **Get ideas.** Models from different companies suggest projects, and the best ones for what is judged, and for the time you have, are picked.
   **Build this** gives one to the team, and **Sketch it first** shows you what it [could look like](#see-it-before-its-built).
3. **Let judges look.** Models play the jury, and you say who is on it: how many there are, up to twelve, and what each of them knows
   best, such as two engineers, a doctor and an investor. If you don't know, an engineer, a designer and a sponsor look at it. Each scores
   the project from their own field on what your event judges, asks what they would ask, and says what to change first. **Have the team
   do this** does that. Ask them again to see whether it helped. They can't watch your demo, so they go by the code, your pitch, and the
   pictures from your last rehearsal if nothing was merged since.
4. **Look at the prizes and the rules.** You see which prizes are within reach and what is missing for each, and what the rules want: what is
   met, what is broken, and what only you can see to. **Have the team put this right** takes care of what is broken.
5. **Rehearse the demo.** A fresh copy of the project is set up, started and opened in a browser, also at the size of a phone and without
   internet. You see what a judge will see, and what goes wrong: a package that nobody added to `package.json`, a key that isn't in the
   repository, an empty page. It needs Chrome or Edge for the pictures.
6. **Show it.** The last version that went well in a rehearsal is kept. **Start the safe version** runs that one in a folder of its own, so
   what you show on stage works, whatever the team changed since. **Put it online** is for judges who want to try it: an address and a
   QR code that work as long as your computer runs it. That needs `cloudflared`, like sharing [from
   anywhere](#your-whole-hackathon-team-in-one-session). At busy times it takes up to 20 minutes until the address works, so do it well before the
   judges come.
7. **Write the pitch.** You get the text to hand in, what to say and show in the minutes you have, answers to what they may ask, and what
   to do if the demo fails. Change what you like, then practise with a clock. It's kept as `.agentos/pitch.md` and
   `.agentos/submission.md` on the host's computer. Git ignores that folder, so neither is in your repository.
8. **Make the slides** from the pitch, with pictures from your rehearsal. They are one file, `.agentos/slides.html`, that opens in any browser and
   needs no network, or a PDF. The arrow keys turn the pages, `F` fills the screen, and `S` opens a second window with what to say and a clock.
9. **Record the video.** AgentOS opens the project in a browser and does what the pitch says: it types, clicks and scrolls, with the words as
   captions. **Speak over it** adds your voice with your browser's microphone. It needs Chrome or Edge, and a project that opens in a
   browser. Watch it before you hand it in.
10. **Practise the questions.** A judge asks what yours may ask. You answer, and hear how it sounded, what would be better, and what they
    would ask next.
11. **Hand it in.** A list shows whether everything is committed, pushed and public, whether the README says how to start it, whether you
    rehearsed since the last change, whether there is a video, and what breaks the rules.

The judges are models. They are good at finding what's weak, but a real jury may see it differently. Read the event's rules yourself too: some don't
allow work from before the start, or want to know which AI tools you used.

Your teammates can use the tab too. Because the project's own commands run on the host's computer, the host has to agree to them once before
anyone can rehearse. Only the host can show it, put it online, record the video, or switch on the autopilot. People who only watch see how much time is left, and nothing else of this.

In the terminal, `agentos hackathon` shows where you are and what to do next:

```bash
agentos hackathon https://the-events-page
```

```bash
agentos hackathon --ends 18:00 --judged-on "Originality 40, Technology 30, Impact 30" --demo 3
```

```bash
agentos hackathon --jury "2 engineers, a doctor, an investor"
```

`--jury 5` is enough if you only know how many there are, and `--jury "Doctor: is it safe for patients"` says what one of them looks for.

After that: `agentos hackathon ideas`, `judges`, `prizes`, `rehearse`, `show`, `online`, `pitch`, `slides`, `video`, `questions` and `check`. `ideas
--build 1` builds the first idea, `judges --fix` does what the judges said, and `prizes --fix` puts right what breaks the rules. `show` runs the version
that went well in a rehearsal, or with `--newest` the newest one. `--again` writes a new pitch, or makes the slides or the video anew. `over` makes it a
project like any other again. `agentos hackathon auto` opens the window with the autopilot switched on.

### See everything

**Dashboard**, at the top of the window, opens next to the chat. You never need it: the orchestrator tells you what matters.

| | |
|---|---|
| **Overview** | who is doing what, how much is merged, and how busy it has been |
| **Hackathon** | the way through the event, ideas, judges, prizes, rehearsals, the video, the pitch, the slides and handing it in. See [At a hackathon](#at-a-hackathon) |
| **Tasks** | which task needs which, and the longest chain |
| **Timeline** | when each task was built, checked, waiting for you and merged |
| **Cost** | tokens and dollars per agent and per task, including the orchestrator's own |
| **Models** | how often each model got it right the first time, and what a task took. For this run, or all your projects |
| **Terminals** | the commands each agent runs and what they print, once a command has finished |
| **Activity** | everything that happened, searchable, also in earlier runs of the project |
| **Project** | how the project is doing, maintenance and pull requests. Only on the computer it runs on |
| **Library** | saved teams, what others share, and moving your settings to another computer. Only on the computer it runs on |

The **bell** keeps what needed you, failed or got merged, and can also tell you while you're in another window. The button next to it
switches between light, dark and whatever your computer uses. Teammates see the same for the current run, but not your earlier runs.

**Approve tasks yourself.** Tick **Ask me before this is merged** on a task, or **before each task is merged** under the plan, or just
tell the orchestrator which ones you want to see. It waits with that task once it's tested and reviewed, shows you what changes, and
goes on with the rest. Asking for changes sends it back to the agent. `approve = "all"` in the settings makes that the rule. With `--yes`
only what you tick yourself counts.

### Show it what you mean

Attach files with the paperclip next to the chat box: the hackathon brief, a mockup, a logo, some data. On a computer you can
also drop them on the window or paste a screenshot. On a phone you can pick a photo, take one, or choose a file. Every agent can open them, also those on
your teammates' computers. A message can have 20 files of up to 25 MB each.

They stay out of the project's history. If a file belongs in the project, say so, and an agent puts it where it should go.
Whether an agent can look at a picture or a PDF depends on its model and tool. Models working from a phone only read text.

### Agents that talk to each other

Agents work on their own, from conventions the orchestrator writes. When some of them need to work something out together,
they get a conversation. The orchestrator decides when that is and who takes part: in its plan, or when a review shows that
two agents' work doesn't fit together. You can also ask it to: "let them agree on the error format first". Say who if you want to; otherwise it picks.

**Reply from**, under the chat box, lets a particular agent answer you itself. So does starting a message with `@ID:`, or just
saying "let the backend engineer explain". If the answer calls for a change, the orchestrator still makes it.

The agents pause and take turns. Each sees everything said so far and can look at its own unfinished work. When they agree,
the orchestrator writes down the outcome; if they can't, it decides. From then on everyone builds, and is tested and
reviewed, against that outcome.

**You can read everything.** **Show all messages**, under the chat box, shows every message between the orchestrator, the agents and you: briefs,
handoff notes, work sent back, conversations and decisions. Filter it by agent. In a terminal, `agentos talk` prints the
same. If you want to pick who talks yourself, use `agentos talk ID ID "topic"`.

### Several orchestrators

One orchestrator is right for most projects, and it's what you get unless you or the first one decide otherwise. If a project has
big parts that can be built side by side, several can share it. Each leads its own part: it tests and reviews the work there and
answers you about it.

![Three orchestrators in a simulation: the lead orchestrator on top, below it the two it leads, and in the box of each the agents it leads](assets/orchestrators.png)

**You see who leads whom.** The lead orchestrator is on top, with a line to each one it leads. Each of those has a box with its
agents in it. An agent that two of them share stands between their boxes.

Press **orchestrators as needed** under the chat box to choose:

- **How many.** 1 to 5, or **As needed**: the first one looks at the project and decides.
- **Who leads the others.** Choose one, or **nobody, they are equals**, or let the first one decide. A lead orchestrator settles
  what the others can't agree on, can change everything and has the last word on what lands. Equals decide about their own parts,
  and nothing lands before all of them say that theirs is ready. Left open, two are equals, and from three on usually one leads.
- **Who they are.** Pick the model of each and name its part, such as "Backend". What you leave open, the first one chooses.

**You choose who leads which agent.** Drag an agent into another orchestrator's box, and you're asked who leads it from now on:
that one, or both. Or click the agent and tick who leads it, or click an orchestrator and tick its agents. **Add an agent** in a box
gives that orchestrator a new one. What you leave open, the plan decides. A lead orchestrator leads the others and no agents, unless
you put one under it. **Which agents may be used**, when you click an orchestrator, says what its agents may run on.

**Who talks to whom.** With a lead orchestrator, the others talk to it and not to each other. What one has to know from another, it
passes on. Two of them get a direct line if the lead or you want that: click one and tick the other under **Talks directly with**, or
tell the lead in the chat. Without a lead, all of them talk to each other. Agents hear from those who lead them. They go
through how their parts fit together before any work starts, and check at the end that everyone is ready. You can read all of it under
**Show all messages**.

**When one needs another agent.** The lead orchestrator adds agents by itself. The others ask, and you decide. A question comes up
above the chat box: who it would be, why, and what it would do. Change its model or tell them something if you like, then press
**Add it** or **Don't add it**. Until then the agent stands in the picture with a dashed outline. Only its own work waits, and everything
else goes on.

- **You have two minutes, and a timer shows them:** on top of the question, on the agent in the picture and at the top of the window.
  In the last half minute it turns red. Click it at the top to get to the question.
- **When the time is up, the request goes to the lead orchestrator.** It decides in your place and says why in the chat, so nothing stands
  still while you're away. If they are equals, one of the others decides. Your answer still counts if it comes first.
- **After a no**, the work goes to the agents there are, and nobody asks for the same one again.
- **If you ask for another agent yourself**, it joins right away.
- **Another time to answer** is one line in the [settings](#configure): `answer_minutes` under `[orchestrator]`. With `0` it waits for
  you. With `--yes` nobody is asked, and the lead decides at once.

**Talking to them yourself.** **Goes to**, under the chat box, sends a message to the lead, to all of them or to a single one. If they
are equals, it goes to all unless you pick one. Writing `@all` or `@backend` first does the same. Each answers for its own part.

You can change all of this in the middle of a run too, with **Orchestrators** at the top left. In a terminal:

```bash
agentos run -o opus,astra --lead opus "a delivery app with a kitchen screen"
```

```bash
agentos run --orchestrators 3 "a delivery app with a kitchen screen"
```

```bash
agentos team add orchestrator -m grok --part "Kitchen screen"
```

| | |
|---|---|
| `agentos team` | who leads whom |
| `agentos team lead backend` | that one leads the others. `none` makes them equals, `auto` leaves it to the first one |
| `agentos team set ID --led-by backend` | who leads an agent. Two names with a comma share it |
| `agentos team connect backend app` | these two talk to each other directly. `disconnect` ends that |
| `agentos team approve` | say yes to another agent that one asked for. `decline` says no. Words after the agent's ID go along |
| `agentos say --to all "..."` | say something to all of them |

Every orchestrator plans, tests and reviews with its own model calls, so more of them cost more.

### Your whole hackathon team, in one session

Press **Share** in the window and send your teammates the link. It opens in any browser on Windows, macOS, Linux or a phone,
with nothing to install. Everyone is in the same live session at the same time: they see the same agents and messages, talk
to the orchestrator, change the team and approve the plan. They see [the product](#watch-it-grow) too, can point at it, and can have sketches made. Names show who said and changed what, and who is here now. If two
people write at once, the orchestrator handles the messages one after the other, so it notices when they disagree.

- **On the same Wi-Fi** works right away. The first time, Windows asks whether Python may use the network: allow it for the
  kind of network you're on. Many campus and venue networks keep computers apart; then use the other one.
- **From anywhere** goes through a free [Cloudflare tunnel](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/do-more-with-tunnels/trycloudflare/),
  which needs no account. Install it once: `winget install --id Cloudflare.cloudflared` or `brew install cloudflared`. On a network that blocks UDP it goes over TCP instead.
  If the network blocks that too, or too many people on it have asked for a tunnel, AgentOS says so. A phone's hotspot helps with both.
  Cloudflare makes each new address known within seconds, or at busy times within 2 to 20 minutes, and nobody can open a link before
  that. So AgentOS looks by itself, and gives you the links once they work. Share a while before you need them, and don't stop and
  share again while you wait: a new address waits from the beginning. On the same Wi-Fi there is no such wait.

Teammates who have AgentOS themselves can also paste the link under **Join a teammate's session** in the desktop app. They
don't need any agents or logins for that.

**Share** also shows the first link as a QR code, for joining from a phone.

There is a second link for people who should only watch, such as judges. Under **Share** you see everyone who is in, and
decide for each of them whether they may talk to the orchestrator, approve plans, change the team and use their own accounts.
**Remove** ends someone's access at once and changes the links, without disturbing the others. Only the host can stop the run
or the sharing. Stopping the sharing ends everyone's access, and the old links never work again: each time you share, you get
new ones to send. If the connection to Cloudflare ends by itself, or your computer changes to another network, the window
tells you to share again.

The host's computer has to stay on. Someone with the first link can have agents run commands there: send it only to people
you trust with that. On Wi-Fi the connection is encrypted with a certificate the host's computer makes itself, a new one each
time you share (this uses `openssl`, which comes with Git for Windows). Browsers warn about such certificates, so your
teammates have to choose to continue; **Share** shows the fingerprint to compare if you want to be sure. The Cloudflare
connection is encrypted up to Cloudflare and from there to you.

From a terminal: `agentos run --share`, `agentos run --share internet`, or during a run `agentos share`,
`agentos share internet` and `agentos share off`. There too, links from anywhere come once they work.

#### Everyone on their own accounts

By default everything runs on the host's logins. Teammates who have AgentOS and an agent CLI installed can bring their own:

```bash
agentos join "the link"
```

**Connect my agents** on their page shows the full command. On a new computer, `agentos connect "the link"` does the same step by
step, signing in to Claude, Codex and GitHub first. While it keeps running:

- **What someone asks for is done by their own agents**, on their own computer, with their own plan or API key. Where they
  don't have an agent, or it has hit its limit, the host's is used. Where the host can't either, another teammate's.
- **Logins and API keys never leave their computer.** The task, the project's files and the result travel; files that git
  ignores, like `.env`, don't. Agents there always run in `guarded` mode, whatever the host has set.
- **Their name is on their commits**, from their own git settings.
- **Finished work they asked for is pushed to GitHub from their computer, with their login**, if they said yes to that when
  joining. That is when they gave the goal of the run. It has to be finished, approved and landed first, it only goes to the
  branch and repository they agreed to, and it never overwrites what others pushed. `--no-push` turns it off. What
  the host asks for, the host pushes.

Planning, tests and reviews run on the host's account, because they decide what gets merged. Only if the host's can't be used does a
teammate's take over. The host needs at least one agent CLI of their own to start. If someone's computer drops out, another account goes on with their tasks.

#### From a phone or tablet

Everything works in the phone's browser, with nothing to install. To also bring your own agents, press **Connect my agents** on the
session's page. There are two ways:

| You have | Do this |
|---|---|
| an **API key** from OpenAI, Google, Anthropic, xAI, OpenRouter, DeepSeek, Mistral, Groq or a similar service | **Use my API keys** opens the phone app, below. The model then works from the phone itself. |
| a Claude, ChatGPT or Grok **subscription** | **Open the cloud computer**. It is on your own GitHub account ([Codespaces](https://github.com/features/codespaces)) with AgentOS and the agents' CLIs installed. Paste your link there, then sign in. API keys work there too. |

Both need a link that works **From anywhere**.

GitHub accounts include free hours for the cloud computer each month. It stops 30 minutes after you last used it and nothing ran,
which you can [change](https://github.com/settings/codespaces). Open it again there to go on, and delete it there when you're done. Your logins and keys are on that computer, so treat it like your own.

**The phone app** is a web page, for Android and iPhone alike: **[radinkhalaj.github.io/agentOS](https://radinkhalaj.github.io/agentOS/)**.
It shows the session, and does what you ask for on your keys' accounts:

- Keys are kept encrypted in your browser, and each is only sent to its own service. The app has an address of its own, so the session's
  page, which comes from the host's computer, can't see them.
- Models can read and change the project's files there, but not run commands. The host's computer runs the tests, as always.
- They only work while the app is on your screen, which stays on meanwhile. When you leave, the host's agents take over.
- Your phone doesn't push to GitHub, so finished work goes out from the host's computer, unless you're also connected from a computer.

Add it to your home screen to open it like any other app: in Chrome with **Install the app** on its first page, in Safari with **Share >
Add to Home Screen**. **Notify me** then tells you when the plan is ready, the autopilot needs you, an orchestrator asks for another agent (and how long
you have to answer) or the project is finished, also while the app is closed. On an iPhone that takes iOS 17.4 or later and the app on the home screen.
It starts empty there, so add your keys in that one. In Chrome on Android you can also share a session's link to it.

On the same Wi-Fi the host's computer uses a certificate of its own, and a phone's browser may not let the app connect to it.

The app is the folder `docs/`, published by GitHub Pages. To host your own copy, turn on Pages for your fork (**Settings > Pages**, branch
`main`, folder `/docs`) and set `AGENTOS_APP` to its address on the computer that hosts sessions.

### Until it passes

An agent stays on its task and keeps its memory of it. If the tests or the review fail, the work goes back with the reasons,
to the same agent or to one the orchestrator thinks is a better fit. If it still fails after `max_revisions` tries, the
orchestrator reads the code, works out what is going wrong and gives the task a fresh start: with the same agent, another
one, or another model. Only after `max_handovers` of those does a task count as failed, so that one impossible task can't
use up all of your time and money. If nobody on the team has the skill, it can hire someone who does.

### Who does what, and when

- **Nobody waits in line.** Finished work goes into the product as soon as it passes its own check and opens in a browser, and whoever needs it starts
  right then. Its tests and the review run meanwhile. What they find is put right on top, and what is never approved comes out again. The checks of the
  whole start as soon as everything is in. `merge = "checked"` under `[run]` has everything approved before it goes in, which takes longer.
- **The longest chain goes first.** The orchestrator estimates each task, and whatever the most work is waiting for starts
  first. Those tasks are underlined at the bottom of the window: they decide when everything is done.
- **Nobody sits idle.** Someone with nothing left to do takes a waiting task from a busy teammate, unless it could touch files that
  are being worked on, or you gave it to that teammate yourself.
- **The model fits the task.** Each task is rated easy, normal or hard, and can run on a different model than its owner usually does.
  The orchestrator goes by price and by how each model's work has held up on your computer so far. Set `spend` to `"low"` or
  `"best"` to push it one way.

### What it remembers

AgentOS remembers the last eight runs of a project: what you asked for and said, who built what in which files, and how it ended. It also
keeps what was decided and why. The next run starts from there. The orchestrator plans with it, and [everyone on the team hears
it](#when-a-run-is-over) before they start. Decisions hold until they are replaced, and whoever comes back has their notes. You can
also settle something yourself by telling the orchestrator. Click the orchestrator to see what was decided.

```bash
agentos memory
```

It also learns from what went wrong. When work had to be redone, the orchestrator writes down what would have prevented it, and plans
with that the next time. It sees how its time estimates compare to what each model really took.

This stays on your computer, in `.agentos/memory.json`. Remove one thing with `agentos memory --forget "Database"`, or everything with
`--forget all`.

### Several projects at once

Each project has its own window, and they run at the same time. **Projects**, at the top, lists them all: who is working, how far they
are, and which ones wait for you. In a terminal: `agentos projects`.

### Several computers at once

Your other computers can take work too, each with the agents that are signed in there. AgentOS has to be installed on them. If you can reach
one with `ssh` without typing a password:

```bash
agentos run --on me@desktop "a habit tracker"
```

Or set `machines = ["me@desktop"]` under `[run]`. Without SSH, press **Share** and open **Use another computer of yours**: it shows a
command to run over there. The work is spread over all of them, and every change is still tested, reviewed and committed on the first one.
Only the project's files go there. If a computer drops out, its tasks go on elsewhere.

### Keep a project healthy

```bash
agentos health
```

This runs the project's tests and linters on a copy and looks for known vulnerabilities, dependencies that are out of date and secrets
in git. It uses no model. After a few runs, **Dashboard**, **Project** shows how that changes over time.

```bash
agentos maintain
```

This does the same check, and if something needs fixing, a team fixes it on a branch of its own. Everything is tested and reviewed as usual, but **nothing
reaches your branch until you accept it**, in the window or with `agentos maintain --accept`. `--decline` drops it. To have it done by itself:

```bash
agentos maintain --every week --day Sunday --at 04:30
```

Your computer has to be on, and you get a notification when something is ready. If nothing needs fixing, no model is used. Otherwise it works for an hour or $5 at
most, which you can change under `[maintenance]`. The money limit only counts [what the CLIs report](#costs). Stop it with `--every never`.

**Architecture.** In projects that AgentOS started, or that have an `ARCHITECTURE.md`, the orchestrator keeps that file up to date: what the
parts are, how they fit together, and a diagram. `docs = "off"` under `[run]` stops that, `"always"` does it everywhere.

### Pull requests

```bash
agentos pull-requests on
```

From then on, every finished run of this project is pushed to GitHub as a branch and opened as a pull request, as you and **without asking first**. While one
is open, the next run's work is added to it. You merge it yourself. It uses the login `git` and `gh` already have; if that can't open
one, you get a link that does. It's off unless you switch it on, per project.

### Share teams, agents and settings

A *pack* is one file with a team, agents or settings. Export yours with `agentos export`, and add one with
`agentos import FILE`. Keys and logins are never in it.

```bash
agentos community
```

This lists what others have shared, and `agentos community add NAME` adds one. You first see what is in it, including any commands it would run. To share your
own, `agentos community share NAME` opens GitHub with everything filled in. It's listed [here](community) once it has been looked at.

### From the terminal

```bash
agentos run "a habit tracker with streaks and a shareable public page"
```

```bash
agentos run -f BRIEF.md --time 5h
```

```bash
agentos run -o google "a multiplayer drawing game"
```

`-o` picks who leads: a vendor (`anthropic`, `openai`, `google`, `grok`), an agent (`astra`) or a model id. Without it,
the first installed of opus, astra, grok, neon, fable, sonnet leads. The team can mix every vendor whoever leads it.
Several names with commas are [several orchestrators](#several-orchestrators).

It prints the team and plan and opens the same window. Approve it, or say what to change. While it runs, type in the
terminal or the window to steer: "use Postgres instead", "add a landing page", "what's left?".

| | |
|---|---|
| `agentos say "..."` | message the orchestrator from another terminal. Attach a file with `-f mockup.png`. `--to` says who it's for |
| `agentos status` | where things stand |
| `agentos stop`, `agentos resume` | pause and continue; also recovers from a crash or closed laptop |
| `agentos hackathon` | what the event asks for, and what to do next. Then `ideas`, `judges`, `prizes`, `rehearse`, `show`, `online`, `pitch`, `slides`, `video`, `questions`, `check`, `auto` |
| `agentos only` | which agents may be used: `astra opus sonnet`, `not fable`, `all`. For one run: `agentos run --only "astra, opus"` |
| `agentos effort` | how hard they think: `opus max`, `b-dev low`, `opus usual`. For one run: `agentos run --effort "opus max"` |
| `agentos check` | have the orchestrator test and review commits you haven't pushed yet |
| `agentos land` | merge a run that finished with gaps |
| `agentos ui` | look back at the last run |
| `agentos app` | the desktop app, from a terminal |
| `agentos graph` | the project's versions in the last run: what builds on what, and which passed their checks |
| `agentos rollback` | take a run that hasn't landed back to an earlier version |
| `agentos clean` | delete leftover branches and worktrees, the copies of files you attached, and sketches and pictures of the product |

### A pane per agent

```bash
agentos run --panes "a habit tracker"
```

Run it inside [tmux](https://github.com/tmux/tmux), [zellij](https://zellij.dev) or [cmux](https://cmux.com) and you get a
new window, tab or workspace with a live pane for each team member. More open as the orchestrator hires. Already running?
Use `agentos panes`. To always have them, set `panes = true` under `[run]`.

| | Works on | |
|---|---|---|
| tmux | macOS, Linux, WSL | also works from outside tmux: it prints the `tmux attach` command |
| zellij | macOS, Linux, Windows | start inside zellij; tested with 0.46 |
| cmux | macOS | start inside cmux |

The panes only watch, so you can close them freely. To talk to the team, type where you started the run. For a single
agent without a multiplexer, use `agentos watch NAME`.

Useful flags for `run`: `--time 3h` scopes the plan to fit and wraps up when time runs out, `--race` has several models [build the whole first
version](#race-for-the-first-version) at once, `--yes` skips plan approval, `-v` prints everything the agents do.

**Tips.** Put real detail in the brief: must-have features, stack, design taste. What the event asks for goes [here](#at-a-hackathon), once. Put API keys in `.env`
before starting; every agent gets a copy and it is never committed. Commit your own changes first, because agents start
from your last commit.

## Nothing gets through unchecked

- **Your words are the measure:** the goal, and every document it points to. The plan is only the team's reading of them, so whoever builds,
  tests or reviews goes back to what you wrote. Where it leaves something open that has to be decided, the orchestrator decides it once and writes
  it down with its other decisions, so nobody sees it differently later.
- **Agents go over their work once more** before anyone else looks at it, unless it was easy. They still have everything in mind, so that's quick,
  and it finds what was forgotten. `self_review = "always"` or `"off"` changes that.
- **Every task passes two gates.** To get into the product, its own check has to pass together with everyone else's work, and it has to open in a
  browser. To get into your branch, the orchestrator's tests have to pass too, and its review has to approve it. In between, others can build on it
  already, and corrections are put on top. **Versions** shows which of them are still being tested.
- **What is never approved comes out again**, and stays on a branch of its own. If others have built on it by then, the last review decides what
  becomes of it. A run that ends with something in it that wasn't approved doesn't land by itself.
- **Every task** gets edge-case tests written by the orchestrator, from what was asked for and not just from what was
  built. It tries them out while it writes them. Code without tests never lands, and a failing test can't be overruled by a good
  review. The agents can't change these tests: the originals are put back before every run. They are committed with the work, so you keep them.
- **It's opened in a browser** that nobody sees, on a computer and on a phone, before it's merged. Work that stops the product from opening, leaves it
  empty or adds errors goes straight back with what went wrong, and so does work after which it no longer fits a phone. The orchestrator gets the
  pictures for its review, and a "before" and "after" to compare. It needs Chrome or Edge. `browser = "off"` under `[checks]` switches it off.
- **Tasks line up to be merged.** Each one gets everyone else's finished work first, and what has been checked by then is checked again on exactly that.
  So work that only breaks together with someone else's is found right there.
- **What works has to keep working.** Once the project's own check and its linters pass, work that breaks them isn't merged but sent back.
- **Pieces built side by side** get tests of how they work together, and every task's tests run again on the merged result, in a
  fresh checkout with nothing left over from earlier work (and in a container, if you have Docker or Podman).
- **Dependencies are looked up** at [osv.dev](https://osv.dev) by their exact version in the lock file (npm, yarn, pnpm, Python, Rust, Go, Ruby, PHP).
  Work that adds one with a serious known hole goes back once to have it replaced; after that the orchestrator decides. Known
  malware never gets in. This sends the names and versions of your dependencies to osv.dev, which Google runs. `vulnerabilities = "off"`
  under `[checks]` stops that.
- **Test coverage** is measured if your stack has a tool for it, with the new lines that no test runs. To insist on a minimum, set
  `min_coverage = 60` under `[checks]`. Click the orchestrator to see this and the dependencies.
- **Hard tasks get a second reviewer:** another model, from another company if you have one, that isn't told who built it. The
  orchestrator checks what it finds and decides. `second_review = "always"` does this for every task.
- **A QA agent uses the result** like a person would, in a copy that is thrown away, and goes through what you asked for sentence by sentence. The
  orchestrator has to answer every problem it finds: it gets fixed, or the log says why it can stay. QA is left out if there was only one task and
  that was easy or had no code, or if less than ten minutes are left. `qa = "always"` or `"off"` changes that.
- **Every push** goes through a git `pre-push` hook. Commits from a completed run pass straight through. Anything else, such
  as your own commits, is tested and reviewed first, which takes a few minutes. If it isn't approved, the push is blocked
  and you're told why.
- **Every result is tied to a commit.** `agentos checks` lists each check and test with the exact commit it ran on.
- **If the orchestrator can't answer**, work waits for it or its fallback. Nothing lands without it.

It's still a model's judgement plus the tests it thought of, so look at the result yourself too. The hook can't be made
absolute: `git push --no-verify` skips it when you're at the deadline, and pushes made outside this clone don't see it.
Set `check_pushes = false` to turn it off.

## What happens when things go wrong

- **An agent hits a rate limit, crashes or times out:** another model takes over the role and its partial work. When Claude Code or Codex say at what time a used-up limit is back, that's when the
  agent is asked again. If there's nobody else, the run waits until then and goes on by itself.
- **A check, test or review fails:** the task goes back to the same agent with the feedback, twice at most.
- **Two agents touch the same lines:** the later one resolves the conflict. When the result passes its tests and the review, you see
  how it was resolved and decide whether it's merged. The others work on meanwhile. With `--yes` or `conflicts = "auto"` you aren't asked.
- **The project took a wrong turn:** press **Versions** and go back to one from before. What came after is kept on a branch, unfinished
  work comes along, and the orchestrator plans again what's still needed. It can also decide to go back by itself.
- **A task still fails:** whatever depends on it is held, the partial work stays on a branch and comes out of the product, and the orchestrator plans a follow-up.
- **The orchestrator's own test or check command is wrong:** it corrects it and runs it again, and the agent isn't blamed. That goes for every test it
  has written, also for those of earlier work that a follow-up shows to be wrong.
- **AgentOS or the computer crashes:** start `agentos` again in the project, and it picks the run up where it was. `--fresh` starts
  a new one instead. If something breaks inside AgentOS while it runs, it goes on from the last saved state by itself, twice at most.
- **The [autopilot](#at-a-hackathon) can't go on:** it says why under **Path** and stops. Put that right or take the step yourself, then press **Go on**. If
  only the prizes, the slides or the video don't work out, it goes on without them.
- **A service can't be reached:** it waits and tries again a few times before another model takes over.
- **The combined check fails at the end:** nothing lands on its own. You decide with `agentos land`, or go back to the last
  version that worked with `agentos rollback`.

## Commits are yours

Agents only edit files. AgentOS makes every commit, one per task, using your git name and email, or a [teammate's](#everyone-on-their-own-accounts) for what they asked for. Anything an agent commits
itself is folded into that commit, and AI co-author and "generated with" lines are removed. AgentOS refuses to run if git's
identity is unset or belongs to an AI tool. `agentos init` also adds a `commit-msg` hook that removes those lines when you
use the CLIs directly. AgentOS never pushes from your
computer unless you switched on [pull requests](#pull-requests) for the project, or joined a teammate's session and
[agreed to that](#everyone-on-their-own-accounts).

## Configure

Settings live in `.agentos/config.toml`, which git ignores. `agentos init` writes one with every option explained. Put the
same file at `~/.config/agentos/config.toml` (Windows: `%APPDATA%\agentos\config.toml`) to reuse it everywhere.

```toml
[orchestrator]
agent = "openai"                      # or leave it on "auto"
instructions = "Keep the team small"  # how it should lead
count = 1                             # how many orchestrators. 0, the default, leaves it to the first one
answer_minutes = 5                    # how long the timer runs when one asks for another agent. 2 unless you change it

[run]
max_agents = 8                        # the most the orchestrator may hire
only = ["astra", "opus", "sonnet"]    # nobody else gets work
max_handovers = 4                     # fresh starts for a task that keeps failing
merge = "checked"                     # test and approve everything before it goes into the product. "early" is faster, and the default
approve = "all"                       # show me every task before it's merged
conflicts = "auto"                    # don't ask me about resolved merge conflicts
pick_minutes = 0                      # never pick a version or a way for me. 10 unless you change it
spend = "low"                         # the cheapest model that can do each task. Or "balanced", "best"
live = false                          # don't run the product in the window while it's being built

[project]
start = "npm run dev -- --port $PORT" # what starts the product, if the plan doesn't say it or gets it wrong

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

A program that can do more, like pick a model, continue a session or report what it cost, can be described as a plugin, and several agents can
use it. `agentos init` writes an example into the settings, and [this one](community/aider.toml) is for aider.

`good_at` and `price` (like `"2 / 10"`, dollars per million tokens in and out) are what the orchestrator reads when handing out work, so tune them to your experience.

### Safety

Agents run commands on your machine without asking you each time. `autonomy = "guarded"` (the default) keeps each CLI's own
protection: Claude's auto mode, Codex's workspace sandbox (with network, so installs work), Gemini's edit-only mode, Grok's
auto mode and sandbox (on Linux the sandbox needs `bubblewrap`; without it Grok runs in auto mode alone).
`"yolo"` turns all of that off; use it only in a container or VM. In either mode, AgentOS runs the plan's setup and check
commands and the orchestrator's tests itself. If Docker or Podman is running, it does so in a container that sees only the project's
checkout: no other files, logins or git history. If not, they run directly on your computer, and AgentOS says so at the start. Set
`containers = "always"` under `[sandbox]` to never allow that. The first run builds the image, which takes a few minutes. The agents'
own CLIs don't run in the container. [The product](#watch-it-grow) in the middle of the window does, if it needs a command. Your project doesn't when you [rehearse](#at-a-hackathon), show or record it, or put it online, because that is
meant to be like the demo. You agree to its commands first. With `containers = "always"` none of that is possible, and the autopilot stops there.
You see the setup and check commands before approving, but not the tests or any follow-up tasks, which come later.

### Costs

Every task costs at least three model calls (build, write tests, review), and one more unless it's easy (going over it again). Agents running in parallel use up plan limits quickly.
QA adds a call, and a second reviewer adds one each time a task is reviewed. To spend less, set `spend = "low"`, lead with a cheaper model (`-o sonnet`), [rule out](#your-team-your-call) expensive ones, or lower `max_agents`. `max_cost_usd` stops new tasks past a limit,
but it only counts what the CLIs report in dollars: Claude, Grok and opencode do, Codex, Gemini and Antigravity don't.

A [race](#race-for-the-first-version) takes one long call for each version and one that plans what comes next, and one more if the orchestrator has to pick for you. The version that's taken is then tested
and reviewed like any task.

A [sketch](#see-it-before-its-built) takes one call, one more if it opens with errors, and one for each change. What you [point at](#point-at-it) takes two: one to change it, and one to test and
check it. Three ways take four.

[At a hackathon](#at-a-hackathon), getting ideas takes four calls each time, asking the judges one for each of them and one more, and reading the event's page, writing the pitch, looking at the prizes, making the slides, deciding what the video shows and practising a question take one each.
A rehearsal uses no model, except the first time, to find out how the project is started. The autopilot takes all of these steps, some of them more than
once, and starts up to nine runs: one to build, up to three for the judges, and up to five for the rules and the rehearsals.

## Develop

```bash
python3 tests/parallel.py
```

Tests use fake CLIs that speak each vendor's real output format, so they are free and need no logins.

| File | |
|---|---|
| `live.py`, `place.py`, `running.py` | the product in the middle of the window: when it runs, where, and the command that starts it |
| `front.py`, `page.js` | what stands between the window and the product: one address that stays, and pointing at things in it |
| `product.js` | the Product side of the window |
| `pins.py` | what you point at becomes a task, and several ways to do it |
| `sketch.py` | clickable sketches of an idea |
| `race.py` | several models each build the whole first version, and the team goes on from one of them |
| `eyes.py`, `sight.py` | opening every result in a browser, the pictures, and what goes back because of it |
| `talks.py` | conversations between agents |
| `app.py`, `home.html` | the desktop app: icon, window, start screen |
| `lend.py` | teammates working with their own agents, accounts and GitHub logins |
| `docs/` | the phone app, a web page of its own. `.devcontainer/` is the cloud computer behind **Connect my agents** |
| `notices.py` | what is worth a notification |
| `push.py` | notifications to phones |
| `history.py` | looking back: earlier runs, and searching them |
| `sandbox.py` | containers for setup, checks and tests |
| `files.py` | files attached to a message, and getting them to every agent |
| `keys.py` | API keys, kept and given only to the CLI they are for |
| `faults.py` | what went wrong with an agent, in one vocabulary |
| `share.py` | teammates joining the session from their own computers |
| `guide/` | the guide, as a PDF and the page it's printed from |
| `packs.py`, `teams/` | saved teams, agents and settings, and the list in `community/` |
| `simulate.py`, `pretend.py` | the pretend agents, and what they build |
| `health.py`, `maintain.py` | how a project is doing, and having that fixed by itself |
| `pulls.py` | pull requests |
| `machines.py` | your other computers, over SSH |
| `orchestrator.py` | the run loop: team, plan, schedule, test, review, merge |
| `leads.py`, `leads.js` | several orchestrators: who they are, whom they lead and how they talk |
| `hiring.py` | another agent during a run: who may add one, who has to ask, and what happens if you don't answer |
| `stage.js` | the picture in the window: who leads whom, and moving everyone |
| `hackathon.py` | what an event asks for, and its clock |
| `coach.py` | ideas, judges, prizes, the pitch and what goes with it |
| `pilot.py` | the way through an event, and the autopilot |
| `slides.py` | the slides |
| `film.py`, `film.html` | the video of the demo |
| `rehearse.py`, `viewer.py` | going through the demo, in a real browser |
| `booth.py`, `event.js` | the Hackathon tab |
| `qr.py` | QR codes |
| `mainline.py` | the merge queue, resolved conflicts, what comes out again, going back to an earlier version |
| `audit.py` | vulnerable dependencies and test coverage |
| `memory.py` | what is remembered between runs |
| `gate.py` | the check before a push |
| `adapters.py` | launching each CLI and reading its output. New CLIs go here |
| `gitops.py` | worktrees, commits, merging, attribution, hooks |
| `panes.py` | a pane per agent in tmux, zellij, cmux |
| `system.py` | what differs between Windows, macOS and Linux |
| `prompts.py` | everything the models are told |
| `server.py`, `ui.html` | the window (localhost only, token protected) |
| `board.js`, `board.css` | the dashboard and the bell in it |
| `cli.py`, `config.py` | commands and settings |
