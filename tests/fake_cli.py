#!/usr/bin/env python3
"""Stands in for claude, codex or gemini, depending on the name it is run as.

As a worker it runs each "SH: ..." line of its prompt. As the orchestrator it answers from
$FAKE/<plan|review|final|steer>.json, a list of replies used in order (the last one repeats).
"""
import fcntl
import json
import os
import re
import subprocess
import sys
from pathlib import Path

name, args, prompt = Path(sys.argv[0]).name, sys.argv[1:], sys.stdin.read()
fake = Path(os.environ["FAKE"])


def emit(**ev):
    print(json.dumps(ev), flush=True)


def next_reply(kind):
    replies = json.loads((fake / f"{kind}.json").read_text())
    with open(fake / f"{kind}.n", "a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        n = len(f.read())
        f.write("x")
    return replies[min(n, len(replies) - 1)]


with open(fake / "calls.jsonl", "a") as f:
    f.write(json.dumps({"cli": name, "args": args, "prompt": prompt, "cwd": os.getcwd()}) + "\n")

if (fake / f"{name}.fail").exists():
    print((fake / f"{name}.fail").read_text(), file=sys.stderr)
    sys.exit(1)

schema = None
if "--json-schema" in args:
    schema = json.loads(args[args.index("--json-schema") + 1])
elif "--output-schema" in args:
    schema = json.loads(Path(args[args.index("--output-schema") + 1]).read_text())
elif "matching this JSON Schema" in prompt:
    schema = json.loads(prompt[prompt.rindex("\n") + 1:])

session = "sess-" + str(os.getpid())
if name == "claude":
    emit(type="system", subtype="init", session_id=session)
elif name == "codex":
    emit(type="thread.started", thread_id=session)
else:
    print("Warning: some banner")
    emit(type="init", session_id=session)

data, text = None, "handoff: did it"
if schema:
    kind = next(k for k, key in (("plan", "conventions"), ("review", "verdict"), ("final", "done"), ("steer", "reply"))
                if key in schema["required"])
    data = next_reply(kind)
    text = json.dumps(data)
else:
    if "conflict markers" in prompt:
        for path in Path(".").glob("*.txt"):
            path.write_text(re.sub(r"^(<{7}|={7}|>{7}).*\n", "", path.read_text(), flags=re.M))
    for cmd in re.findall(r"^SH: (.*)$", prompt, re.M):
        subprocess.run(cmd, shell=True)

if name == "claude":
    emit(type="assistant", message={"content": [{"type": "tool_use", "name": "Bash", "input": {"command": "ls"}}]})
    emit(type="result", is_error=False, result=text, structured_output=data, total_cost_usd=0.01,
         usage={"input_tokens": 5, "output_tokens": 5}, session_id=session)
elif name == "codex":
    emit(type="item.completed", item={"type": "agent_message", "text": text})
    emit(type="turn.completed", usage={"input_tokens": 5, "output_tokens": 5})
else:
    for part in (text[:4], text[4:]):
        emit(type="message", role="assistant", content=part, delta=True)
    emit(type="result", status="success", stats={"total_tokens": 10})
