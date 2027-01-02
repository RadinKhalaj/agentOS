#!/usr/bin/env python3
"""Stands in for claude, codex, gemini or grok, depending on the name it is run as.

As a worker it runs each "SH: ..." line of its prompt. As the orchestrator it answers from
$FAKE/<plan|tests|review|final|steer>.json, a list of replies used in order (the last one repeats). If such a reply has
"SH", it runs that first. One with "FOR" is only about the task with this title, whichever call comes first. In $FAKE/work.json
are commands for a worker whose prompt has none.
"""
import json
import os
import re
import subprocess
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agentos.system import shell  # noqa: E402

if sys.argv[1:] == ["--version"]:
    print("0.0 (stand-in)")
    sys.exit()
sys.stdin.reconfigure(encoding="utf-8")
sys.stdout.reconfigure(encoding="utf-8")
name, args, prompt = Path(sys.argv[0]).stem, sys.argv[1:], sys.stdin.read()
if "--prompt-file" in args:
    prompt = Path(args[args.index("--prompt-file") + 1]).read_text(encoding="utf-8")
fake = Path(os.environ["FAKE"])

if args == ["debug", "models"]:  # what codex offers. gpt-6.3-astra is already one of our agents
    levels = [{"effort": e, "description": "x"} for e in ("low", "medium", "high", "xhigh", "max", "ultra")]
    print(json.dumps({"models": [{"slug": "gpt-6.2-sol", "visibility": "list", "priority": 2, "description": "everyday work", "supported_reasoning_levels": levels[:4]},
                                 {"slug": "gpt-6.3-astra", "visibility": "list", "priority": 1, "supported_reasoning_levels": levels}, {"slug": "secret", "visibility": "hide"}]}))
    sys.exit()
if args == ["models"]:
    print("Default model: grok-4.6\n\nAvailable models:\n  * grok-4.6 (default)\n  - grok-4.5")
    sys.exit()


def emit(**ev):
    print(json.dumps(ev), flush=True)


def claim(kind):
    n = 0
    while True:  # creating a file is atomic everywhere; appending to a shared one is not on Windows
        try:
            os.close(os.open(fake / f"{kind}.{n}", os.O_CREAT | os.O_EXCL))
            return n
        except FileExistsError:
            n += 1


def next_reply(kind):
    me = re.search(r"^You are the [^\n]* \(id (orchestrator(?:-\d+)?)", prompt, re.M)  # said if there are several: each can have its own replies
    if me and (fake / f"{kind}-{me[1]}.json").exists():
        kind = f"{kind}-{me[1]}"
    replies = json.loads((fake / f"{kind}.json").read_text(encoding="utf-8"))
    about = re.search(r"^# (?:Under test|Task): (.*?)(?: \(by [^()]*\))?$", prompt, re.M)
    meant = [(r.pop("FOR", "") if isinstance(r, dict) else "", r) for r in replies]
    title = about[1] if about and about[1] in [x for x, _ in meant] else ""
    replies = [r for x, r in meant if x == title]
    return replies[min(claim(f"{kind}-{zlib.crc32(title.encode())}" if title else kind), len(replies) - 1)]


(fake / f"call.{claim('call')}").write_text(
    json.dumps({"cli": name, "args": args, "prompt": prompt, "cwd": os.getcwd()}), encoding="utf-8")

if (fake / f"{name}.fail").exists():
    print((fake / f"{name}.fail").read_text(encoding="utf-8"), file=sys.stderr)
    sys.exit(1)

effort = next((args[i + 1] for i, x in enumerate(args) if x in ("--effort", "--reasoning-effort")), "")
levels = fake / f"{name}.levels"  # how hard its model can think, if a test says so
if effort and levels.exists() and effort not in levels.read_text(encoding="utf-8").split():
    print(json.dumps({"error": {"message": f"Unsupported value: '{effort}' is not supported with this model.", "param": "reasoning.effort", "code": "unsupported_value"}}), file=sys.stderr)
    sys.exit(1)

schema = None
if "--json-schema" in args:
    schema = json.loads(args[args.index("--json-schema") + 1])
elif "--output-schema" in args:
    schema = json.loads(Path(args[args.index("--output-schema") + 1]).read_text(encoding="utf-8"))
elif "matching this JSON Schema" in prompt:
    schema = json.loads(prompt[prompt.rindex("\n") + 1:])

session = "sess-" + str(os.getpid())
if name in ("claude", "codex") and (flag := next((x for x in ("--resume", "resume") if x in args), "")):
    session = args[args.index(flag) + 1]
if name in ("claude", "grok"):
    emit(type="system", subtype="init", session_id=session)
elif name == "codex":
    emit(type="thread.started", thread_id=session)
else:
    print("Warning: some banner")
    emit(type="init", session_id=session)

note = fake / "note.txt"  # what a worker says at the end, if a test wants something else
data, text = None, note.read_text(encoding="utf-8") if note.exists() else "handoff: did it"
if schema:
    kind = "glance" if {"verdict", "cases"} <= {*schema["required"]} else next(k for k, key in (("opinion", "findings"), ("qa", "tried"), ("rest", "better"), ("pick", "pick"), ("plan", "conventions"), ("handover", "advice"), ("talk", "settled"), ("conclude", "outcome"), ("tests", "cases"), ("review", "verdict"), ("final", "done"), ("steer", "reply"), ("answer", "change"), ("docs", "text"), ("part", "ready"),
                                      ("facts", "judged_on"), ("ideas", "ideas"), ("choice", "picked"), ("jury", "marks"), ("todo", "todo"), ("start", "start"), ("kit", "tagline"), ("permit", "requests"),
                                      ("check", "instead"), ("mend", "commands"), ("fit", "chances"), ("deck", "slides"), ("walk", "scenes"), ("grill", "improve"))
                if key in schema["required"])
    data = next_reply(kind)
    if kind == "permit":  # the same about everyone who is asked for
        data = {"requests": [{"id": i, **data} for i in schema["properties"]["requests"]["items"]["properties"]["id"]["enum"]]}
    if isinstance(data, dict) and (cmd := data.pop("SH", "")):
        subprocess.run([*shell(), cmd])
    text = json.dumps(data)
else:
    if "conflict markers" in prompt:
        for path in Path(".").glob("*.txt"):
            path.write_text(re.sub(r"^(<{7}|={7}|>{7}).*\n", "", path.read_text(encoding="utf-8"), flags=re.M), newline="\n")
    told = re.findall(r"^SH: (.*)$", prompt, re.M)
    for cmd in told or ([next_reply("work")] if (fake / "work.json").exists() else []):  # what it does if the prompt doesn't say
        subprocess.run([*shell(), cmd])
    if (own := Path("note.tmp")).exists():  # what it says at the end, if that depends on who it is
        text = own.read_text(encoding="utf-8")
        own.unlink()

calls = 1
if name in ("claude", "codex"):  # like the real ones, they report what the whole session has used
    used = fake / f"{session}.used"
    calls += int(used.read_text()) if used.exists() else 0
    used.write_text(str(calls))
if name in ("claude", "grok"):
    emit(type="assistant", message={"content": [{"type": "tool_use", "name": "Bash", "input": {"command": "ls"}}]})
    emit(type="result", is_error=False, result=text, structured_output=data, total_cost_usd=0.01 * calls,
         usage={"input_tokens": 5, "output_tokens": 5}, modelUsage={"stand-in": {"inputTokens": 5 * calls, "outputTokens": 5 * calls}}, session_id=session)
elif name == "codex":
    emit(type="item.completed", item={"type": "agent_message", "text": text})
    emit(type="turn.completed", usage={"input_tokens": 5 * calls, "output_tokens": 5 * calls})
else:
    for part in (text[:4], text[4:]):
        emit(type="message", role="assistant", content=part, delta=True)
    emit(type="result", status="success", stats={"total_tokens": 10})
