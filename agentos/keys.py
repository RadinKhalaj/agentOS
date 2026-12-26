"""API keys the user added with `agentos keys`. Each is kept in a file only they can read, and only given to the CLI it is for:
not to the project's own commands, and not to other vendors' CLIs."""

from __future__ import annotations

import json
import os
import re
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass

from . import system


@dataclass(frozen=True)
class Service:
    title: str
    var: str  # what its CLI reads the key from
    cli: str
    site: str
    check: str  # an address that only answers to a key that works
    package: str


SERVICES = {
    "anthropic": Service("Anthropic (Claude)", "ANTHROPIC_API_KEY", "claude", "platform.claude.com", "https://api.anthropic.com/v1/models", "@anthropic-ai/claude-code"),
    "openai": Service("OpenAI (GPT)", "CODEX_API_KEY", "codex", "platform.openai.com", "https://api.openai.com/v1/models", "@openai/codex"),
    "google": Service("Google (Gemini)", "GEMINI_API_KEY", "gemini", "aistudio.google.com", "https://generativelanguage.googleapis.com/v1beta/openai/models", "@google/gemini-cli"),
    "xai": Service("xAI (Grok)", "XAI_API_KEY", "grok", "console.x.ai", "https://api.x.ai/v1/models", "@xai-official/grok"),
    "openrouter": Service("OpenRouter", "OPENROUTER_API_KEY", "opencode", "openrouter.ai", "https://openrouter.ai/api/v1/key", "opencode-ai"),
    "deepseek": Service("DeepSeek", "DEEPSEEK_API_KEY", "opencode", "platform.deepseek.com", "https://api.deepseek.com/models", "opencode-ai"),
    "mistral": Service("Mistral", "MISTRAL_API_KEY", "opencode", "console.mistral.ai", "https://api.mistral.ai/v1/models", "opencode-ai"),
    "groq": Service("Groq", "GROQ_API_KEY", "opencode", "console.groq.com", "https://api.groq.com/openai/v1/models", "opencode-ai"),
}


def path():
    from .config import global_path
    return global_path().parent / "keys.json"


def saved() -> dict[str, dict]:
    """{service: {"key": ..., "models": [...]}}. The models are only for services without agents of their own."""
    try:
        found = json.loads(path().read_text(encoding="utf-8"))
        return {n: {"key": str(d["key"]), "models": [str(m) for m in d.get("models", [])]} for n, d in found.items() if n in SERVICES}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def _write(all: dict) -> None:
    path().parent.mkdir(parents=True, exist_ok=True)
    new = path().with_suffix(".new")
    new.unlink(missing_ok=True)
    with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        json.dump(all, f)
    os.replace(new, path())


def save(service: str, key: str, models=()) -> None:
    _write({**saved(), service: {"key": key, "models": list(models)}})


def remove(service: str) -> bool:
    all = saved()
    had = all.pop(service, None) is not None
    if had:
        _write(all)
    return had


def env(cli: str) -> dict[str, str]:
    """What this CLI is started with, on top of the usual environment."""
    return {SERVICES[n].var: d["key"] for n, d in saved().items() if SERVICES[n].cli == cli}


def agents() -> dict[str, dict]:
    """The models of other services that the user added, as agents."""
    return {name(m): {"cli": SERVICES[n].cli, "model": m, "max_parallel": 3, "good_at": f"general coding work, through {SERVICES[n].title}"}
            for n, d in saved().items() for m in d["models"]}


def name(model: str) -> str:
    return re.sub(r"[^\w.-]+", "-", model.split("/", 1)[-1])[:60]


def works(service: str, key: str) -> str:
    """Empty if the service takes the key, else why not. Raises OSError if it can't be asked. Uses no tokens."""
    s = SERVICES[service]
    head = {"x-api-key": key, "anthropic-version": "2026-10-21"} if service == "anthropic" else {"Authorization": f"Bearer {key}"}
    try:
        with urllib.request.urlopen(urllib.request.Request(s.check, headers={**head, "User-Agent": "agentos"}), timeout=20):
            return ""
    except urllib.error.HTTPError as e:
        with e:
            if e.code in (400, 401, 403):
                return f"{s.title} doesn't accept this key"
        raise OSError(f"{s.title} answered with HTTP {e.code}") from None


def models(service: str, key: str) -> list[str]:
    """What its CLI can run with this key. Only asked of opencode, which has many services behind it."""
    s = SERVICES[service]
    try:
        out = subprocess.run(system.resolve([s.cli, "models", service]), env={**os.environ, s.var: key}, capture_output=True,
                             stdin=subprocess.DEVNULL, timeout=60, encoding="utf-8", errors="replace").stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return [x.strip() for x in out.splitlines() if x.startswith(service + "/")]
