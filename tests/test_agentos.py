import argparse
import asyncio
import base64
import contextlib
import faulthandler
import gzip
import hashlib
import html
import http.client
import http.server
import io
import itertools
import json
import os
import re
import shutil
import signal
import socket
import socketserver
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from agentos import __version__, config
from agentos import gitops as g
from agentos import app as desktop
from agentos import orchestrator as O
from agentos import prompts as P
from agentos import (adapters, audit, booth, coach, eyes, faults, files, film, front, hackathon, health, hiring, history, leads, lend, live, machines, mainline, maintain, notices, packs, panes, pilot, pins, place, race,
                     pretend, pulls, push, qr, rehearse, running, sandbox, server, share, sight, simulate, sketch, slides, system, viewer)
from agentos.adapters import ADAPTERS, Turn, emptied, extract_json, run_agent, run_shell
from agentos import cli
from agentos.cli import minutes
from agentos.gate import pushed
from agentos.leads import arrange, choose, new_lead
from agentos.memory import Memory, Record
from agentos.orchestrator import Orchestrator, Store, chains, edit_team, new_state, new_task, overlap, runs_dir
from agentos.server import Dashboard, Server

opens, share.opens, share.LOOK_AGAIN = share.opens, lambda address: True, (0.05, 0.05, 0.05)  # a test's address isn't one that Cloudflare knows

NODE, BROWSER = shutil.which("node"), desktop.browser()  # before tests change where programs are looked for
FAKE_CLI = Path(__file__).with_name("fake_cli.py")
OK = {"verdict": "approve", "feedback": "fine", "decisions": [], "talk_with": [], "fixer": ""}
DONE = {"found": [], "done": True, "summary": "built it", "decisions": [], "lessons": [], "fix_tests": "", "fix_check": "", "rollback": "", "team": [], "tasks": []}
STEER = {"reply": "ok", "allow": [], "efforts": [], "cancel": [], "assign": [], "ask_first": [], "remove": [], "change": [], "talks": [], "decisions": [], "ask": [], "team": [], "tasks": []}
NO_TESTS = {"cases": [], "files": [], "command": "", "reason": "nothing to run"}
REST = {"says": "The main path works.", "better": [], "conventions": "", "verify": "", "lint": "", "coverage": "", "decisions": [], "team": [], "tasks": []}  # what comes after a first version
GLANCE = {"verdict": "approve", "feedback": "just what you said", **NO_TESTS}  # tests and a verdict in one go, for what the user has pointed at


def P_known(root):
    """How the project is set up and started, as far as someone said so."""
    return {k: v for k, v in place.known(root).items() if k in ("start", "setup")}


def within(work, seconds):
    """Nothing may get stuck. How long it takes is no part of any test, and on Windows every program takes longer to start."""
    return asyncio.wait_for(work, seconds * (3 if system.WINDOWS else 1))


def tests(path, script, command=None):
    return {"cases": [{"name": path, "checks": "works"}], "files": [{"path": path, "content": script}],
            "command": command or f"sh {path}", "reason": ""}


def only(title, *replies):
    """These are only about the task with this title. Once something is in the product, nobody waits for it any more, so it isn't said whose tests and whose review come first."""
    return [{**r, "FOR": title} for r in replies]


WHOLE = "How the pieces work together"  # what the tests for everything together are called


def member(mid, model="sonnet", **kw):
    return {"id": mid, "role": f"{mid} expert", "model": model, "effort": "default", "instructions": "be good", **kw}


def task(tid, prompt, agent="sonnet", deps=(), verify="", commit=None, owner=None):
    """`agent` is the model; unless an owner is given, plan() makes a team member per task."""
    return {"id": tid, "title": tid.title(), "owner": owner or f"{tid}-dev", "_model": agent, "prompt": prompt,
            "depends_on": list(deps), "files": [], "verify": verify, "commit": commit or f"Add {tid}"}


def staffed(tasks, team=None):
    team = team or [member(t["owner"], t["_model"]) for t in tasks]
    return {"team": team, "tasks": [{k: v for k, v in t.items() if k != "_model"} for t in tasks]}


def plan(*tasks, verify="", setup="", team=None, lint="", coverage="", allow=(), efforts=(), start=""):
    return {"allow": [*allow], "efforts": [*efforts], "reply": "", "summary": "s", "conventions": "c", "talks": [], "decisions": [], "setup": setup, "start": start, "verify": verify, "lint": lint, "coverage": coverage, **staffed(tasks, team)}


class Base(unittest.TestCase):
    def run(self, result=None):
        """When a test fails, what its runs did says more than the line it failed at."""
        def bad():
            return len(result.failures) + len(result.errors) if result else 0
        before = bad()
        super().run(result)
        if bad() > before:
            for store in getattr(self, "stores", [])[-3:]:
                print(f"\n--- a run in {self.id()}: {store.state['status']} {store.state['error']}", *(f"{t['id']} on {t['agent']}: {t['status']} {t['error'][:300]}" for t in store.state["tasks"]),
                      *(f"{e['kind']:<8}{e['task']:<4}{e['text'][:300]!r}" for e in store.events[-120:] if e["kind"] not in ("text", "tool", "out")), sep="\n", file=sys.stderr)
        return result

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.fake, self.root, bin_ = self.tmp / "fake", self.tmp / "repo", self.tmp / "bin"
        for d in (self.fake, self.root, bin_):
            d.mkdir()
        for cli in ("claude", "codex", "gemini", "grok"):
            self.install(bin_, cli)
        if system.WINDOWS:
            keep = {**os.environ, "PATH": f"{bin_};{os.environ['PATH']}"}
        else:
            keep = {"PATH": f"{bin_}:/usr/local/bin:/usr/bin:/bin"}
        for var in panes.INSIDE.values():
            keep.pop(var, None)
        env = {**keep, "PYTHONPATH": str(FAKE_CLI.parent.parent), "FAKE": str(self.fake), "HOME": str(self.tmp),
               "XDG_CACHE_HOME": str(self.tmp / "cache"), "XDG_CONFIG_HOME": str(self.tmp / "config"),
               "GIT_CONFIG_GLOBAL": str(self.tmp / "gitconfig"), "GIT_CONFIG_NOSYSTEM": "1"}
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        system.Group.notes, system.commands_elsewhere = None, ""  # a run in an earlier test set these
        self.stores = []
        self.addCleanup(lambda: [store.close() for store in self.stores])
        self.git("config", "--global", "user.name", "Dev")
        self.git("config", "--global", "user.email", "dev@example.com")
        self.git("config", "--global", "init.defaultBranch", "main")
        self.git("init", "-q")
        (self.tmp / "config" / "agentos").mkdir(parents=True)  # SandboxTests is where containers are tested
        (self.tmp / "config" / "agentos" / "config.toml").write_text('[orchestrator]\ncount = 1\n[sandbox]\ncontainers = "off"\n[run]\nqa = "off"\ndocs = "off"\nself_review = "off"\n[checks]\nbrowser = "off"\n')  # SightTests is where a browser is
        self.replies(tests=[NO_TESTS], review=[OK], final=[DONE], steer=[STEER], check=[{"instead": "", "why": ""}], glance=[GLANCE])

    def install(self, bin_, cli):
        """Put a fake CLI on PATH, the way npm would on this system."""
        if not system.WINDOWS:
            script = f"#!/bin/sh\nexec '{sys.executable}' '{self.tmp}/impl/{cli}.py' \"$@\"\n"
            (bin_ / cli).write_text(script)
            (bin_ / cli).chmod(0o755)
        else:
            (bin_ / f"{cli}.cmd").write_text(
                f'@ECHO off\nSET "_prog={sys.executable}"\n"%_prog%"  "%~dp0\\..\\impl\\{cli}.py" %*\n')
        impl = self.tmp / "impl"
        impl.mkdir(exist_ok=True)
        (impl / f"{cli}.py").write_text(
            f"__file__ = {str(FAKE_CLI)!r}\nexec(compile(open(__file__, encoding='utf-8').read(), __file__, 'exec'))\n",
            encoding="utf-8")

    def git(self, *a, cwd=None):
        return subprocess.run(["git", *a], cwd=cwd or self.root, check=True, capture_output=True,
                              encoding="utf-8").stdout.strip()

    def replies(self, **kinds):
        for kind, value in kinds.items():
            (self.fake / f"{kind}.json").write_text(json.dumps(value))

    def calls(self):
        files = sorted(self.fake.glob("call.*"), key=lambda p: int(p.suffix[1:]))
        return [json.loads(text) for p in files if (text := p.read_text(encoding="utf-8"))]  # empty: cut off while starting

    def make(self, auto=True, minutes=None, goal="build a thing", last=None, **run):
        self.assertEqual(os.environ.get("FAKE"), str(self.fake), "the stand-ins are gone, so this would start real agents")
        g.ensure_commit(self.root)
        g.add_excludes(self.root)
        cfg = config.load(self.root)
        cfg.run.update(run)
        state = new_state(self.root, goal, minutes)
        if last:
            O.go_on(state, last)
        self.store = Store(runs_dir(self.root) / state["id"], state)
        self.stores.append(self.store)
        return Orchestrator(self.root, cfg, self.store, auto_approve=auto)

    def go(self, orch):
        async def main():
            await within(orch.execute(), 60)
        asyncio.run(main())
        return orch.s

    def go_and(self, orch, *edits, when=lambda s: any(t["spans"] for t in s["tasks"])):
        """Run it, and do something meanwhile."""
        async def run():
            job = asyncio.create_task(orch.execute())
            while not when(orch.s):
                await asyncio.sleep(0.02)
            for e in edits:
                orch.submit(*(e if isinstance(e, tuple) else ("team", json.dumps(e))))
            await within(job, 40)
        asyncio.run(run())
        return orch.s

    def crew(self, s):
        return [m["id"] for m in s["team"] if not m.get("gone")]

    def by_id(self, s):
        return {t["id"]: t for t in s["tasks"]}


class RunTests(Base):
    def test_parallel_tasks_with_dependency_land_as_users_commits(self):
        self.replies(plan=[plan(
            task("base", "SH: echo base > base.txt"),
            task("ui", "SH: cat base.txt > ui.txt", "astra", ["base"]),
            task("api", "SH: cat base.txt > api.txt", "neon", ["base"], verify="test -f api.txt"),
            verify="cat base.txt ui.txt api.txt")])
        s = self.go(self.make())
        self.assertEqual((s["status"], s["error"]), ("done", ""))
        self.assertEqual((self.root / "ui.txt").read_text(), "base\n")
        log = self.git("log", "--format=%an <%ae>|%cn|%s")
        self.assertEqual(set(x.rsplit("|", 1)[0] for x in log.splitlines()), {"Dev <dev@example.com>|Dev"})
        self.assertEqual({x.rsplit("|", 1)[1] for x in log.splitlines()}, {"Initial commit", "Add base", "Add ui", "Add api"})
        self.assertEqual(self.git("branch", "--format=%(refname:short)"), "main")
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual({c["cli"] for c in self.calls()}, {"claude", "codex", "gemini"})

    def test_agents_own_commits_and_ai_credits_do_not_survive(self):
        commit = ("git add -A && git -c user.name=Claude -c user.email=noreply@anthropic.com commit -qm "
                  "'x\n\nCo-Authored-By: Claude <noreply@anthropic.com>'").replace("\n", " ")
        self.replies(plan=[plan(task("a", f"SH: echo 1 > a.txt; {commit}; echo 2 > b.txt",
                                     commit="Add a\n\nCo-Authored-By: Claude Opus <noreply@anthropic.com>"))])
        self.assertEqual(self.go(self.make())["status"], "done")
        full = self.git("log", "--all", "--format=%an %ae %cn %ce %B")
        self.assertNotIn("anthropic", full.lower())
        self.assertNotIn("claude", full.lower())
        self.assertEqual(self.git("ls-files").split(), ["a.txt", "b.txt"])

    def test_failed_check_and_review_are_sent_back_in_the_same_session(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt", verify="test -f fixed || (echo 'SH: touch fixed'; false)"))],
                     review=[{"verdict": "revise", "feedback": "SH: touch reviewed", "decisions": [], "talk_with": [], "fixer": ""}, OK])
        s = self.go(self.make())
        self.assertEqual(s["status"], "done")
        self.assertEqual(self.by_id(s)["a"]["revisions"], 2)
        self.assertEqual(sorted(self.git("ls-files").split()), ["a.txt", "fixed", "reviewed"])
        reviews = [c["prompt"] for c in self.calls() if "reviewing one agent's work" in c["prompt"]]
        self.assertEqual(["# What you have sent it back for\n1. SH: touch reviewed\n" in p for p in reviews], [False, True])  # so it can't ask for the opposite
        self.assertEqual(sum("--resume" in c["args"] for c in self.calls()), 2)
        self.assertAlmostEqual(s["cost"], 0.01 * len(self.calls()))  # each of them once, though the CLI reports the whole session
        self.assertEqual(s["tokens"], 10 * len(self.calls()))

    def test_check_artifacts_are_not_committed(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt", verify="echo junk > coverage.out"),
                                verify="echo junk > a.lock; echo changed > a.txt")])
        self.assertEqual(self.go(self.make())["status"], "done")
        self.assertEqual(self.git("ls-files"), "a.txt")
        self.assertEqual((self.root / "a.txt").read_text(), "1\n")

    def test_merge_conflict_is_resolved_by_the_agent(self):
        self.replies(plan=[plan(task("a", "SH: echo aaa > same.txt"), task("b", "SH: sleep 1; echo bbb > same.txt"))])
        s = self.go(self.make(max_revisions=0))
        self.assertEqual(s["status"], "done", s)
        self.assertEqual(sorted((self.root / "same.txt").read_text().split()), ["aaa", "bbb"])
        self.assertEqual(self.git("log", "--merges", "--format=%h"), "")

    def test_rate_limited_agent_is_replaced(self):
        (self.fake / "codex.fail").write_text("You've hit your usage limit")
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt", "astra"))])
        orch = self.make()
        s = self.go(orch)
        self.assertEqual(s["status"], "done")
        self.assertNotEqual(self.by_id(s)["a"]["agent"], "astra")
        self.assertIn("astra", orch.cooling)

    def test_orchestrator_falls_back_to_another_vendor(self):
        (self.fake / "claude.fail").write_text("Not logged in. Please run /login")
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt", "sonnet"))])
        s = self.go(self.make())
        self.assertEqual(s["status"], "done", s["error"])
        self.assertEqual(s["agents"]["opus"]["state"], "offline")

    def test_failure_blocks_dependents_keeps_work_and_does_not_land(self):
        self.replies(plan=[plan(task("good", "SH: echo 1 > good.txt"),
                                task("bad", "SH: echo 1 > bad.txt", verify="false"), task("child", "x", deps=["bad"]))],
                     final=[{**DONE, "done": False, "summary": "gaps"}])
        s = self.go(self.make(max_revisions=0, max_handovers=0))
        t = self.by_id(s)
        self.assertEqual((s["status"], t["bad"]["status"], t["child"]["status"]), ("partial", "failed", "blocked"))
        self.assertFalse((self.root / "good.txt").exists())
        self.assertIn("bad.txt", self.git("ls-tree", "--name-only", t["bad"]["kept_branch"]))
        self.assertIn("landed on main", Orchestrator(self.root, config.load(self.root), self.store).land())
        self.assertTrue((self.root / "good.txt").exists())

    def test_failing_combined_check_blocks_landing_even_if_model_says_done(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), verify="false")])
        s = self.go(self.make())
        self.assertEqual((s["status"], s["landed"]), ("partial", ""))

    def test_follow_up_round(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))],
                     final=[{**DONE, "done": False, **staffed([task("a", "SH: echo 2 > b.txt", deps=["a"])])}, DONE])
        s = self.go(self.make())
        self.assertEqual((s["status"], s["round"], [t["id"] for t in s["tasks"]]), ("done", 1, ["a", "a-2"]))
        self.assertTrue((self.root / "b.txt").exists())

    def test_deadline_stops_open_tasks(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), task("slow", "SH: echo 1 > s.txt; sleep 50"))])
        orch, start = self.make(minutes=5), []
        tell = orch.on_event

        def soon(e):  # however slow this machine is, the quick one gets done
            tell(e)
            if (e["task"], e["text"]) == ("a", "tested and approved"):
                start.append(time.time())
                orch.s["deadline"] = time.time() + 2
        orch.on_event = soon
        s = self.go(orch)
        self.assertLess(time.time() - start[0], 20)
        t = self.by_id(s)
        self.assertEqual((s["status"], t["a"]["status"], t["slow"]["status"]), ("partial", "done", "cancelled"))
        self.assertTrue(t["slow"]["kept_branch"])

    def test_steering_adds_and_cancels(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt; sleep 30"))],
                     steer=[{"reply": "switching", **STEER, "cancel": ["a"], **staffed([task("b", "SH: echo 1 > b.txt")])}])
        orch = self.make()

        async def main():
            job = asyncio.create_task(orch.execute())
            while not orch.jobs:
                await asyncio.sleep(0.05)
            await asyncio.sleep(0.5)
            orch.submit("message", "do b instead")
            await within(job, 25)
        asyncio.run(main())
        t = self.by_id(orch.s)
        self.assertEqual((t["a"]["status"], t["b"]["status"], orch.s["status"]), ("cancelled", "done", "done"))
        self.assertEqual([c["who"] for c in orch.s["chat"]], ["you", "orchestrator"])

    def test_cancelling_during_a_merge_records_the_merge(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))])
        orch, real = self.make(), g.advance

        def slow(*a):
            at_it.append(1)
            time.sleep(1)
            return real(*a)
        at_it = []

        async def main():
            job = asyncio.create_task(orch.execute())
            while not at_it:
                await asyncio.sleep(0.02)
            await asyncio.sleep(0.2)
            await orch.cancel(orch.s["tasks"][0], "changed my mind")
            await within(job, 20)
        orch.cfg.run["merge"] = "checked"  # it's approved by then. EarlyTests is where it isn't
        with mock.patch.object(g, "advance", slow):
            asyncio.run(main())
        self.assertEqual((orch.s["tasks"][0]["status"], orch.s["status"]), ("done", "done"))
        self.assertTrue((self.root / "a.txt").exists())

    def test_plan_feedback_then_approve_then_stop_and_resume(self):
        self.replies(plan=[plan(task("old", "x")), plan(task("new", "SH: echo 1 > n.txt; test -f go || (touch go; sleep 30)"))])
        orch = self.make(auto=False)

        async def until(cond):
            while not cond():
                await asyncio.sleep(0.05)

        async def main():
            job = asyncio.create_task(orch.execute())
            await until(lambda: orch.s["status"] == "approval")
            orch.submit("message", "different please")
            await until(lambda: orch.s["status"] == "approval" and orch.s["tasks"][0]["id"] == "new")
            self.assertFalse(orch.jobs)
            orch.submit("approve")
            await until(lambda: orch.s["tasks"][0]["session"])
            await asyncio.sleep(0.5)
            orch.submit("stop")
            with self.assertRaises(asyncio.CancelledError):
                await job
        asyncio.run(within(main(), 30))
        self.assertEqual((orch.s["status"], orch.s["tasks"][0]["status"]), ("stopped", "pending"))
        orch.store.save()
        store = Store.open(orch.store.path)
        self.stores.append(store)
        store.state["status"] = "running"
        s = self.go(Orchestrator(self.root, orch.cfg, store))
        self.assertEqual(s["status"], "done")
        self.assertTrue(any("--resume" in c["args"] for c in self.calls()))

    def test_circular_plan_is_retried(self):
        self.replies(plan=[plan(task("a", "x", deps=["b"]), task("b", "x", deps=["a"])), plan(task("a", "SH: echo > a.txt"))])
        self.assertEqual(self.go(self.make())["status"], "done")

    def test_env_file_is_copied_but_never_committed(self):
        (self.root / ".env").write_text("KEY=secret\n")
        self.replies(plan=[plan(task("a", "SH: grep -c KEY .env > a.txt"))])
        self.assertEqual(self.go(self.make())["status"], "done")
        self.assertEqual((self.root / "a.txt").read_text(), "1\n")
        self.assertEqual(self.git("ls-files"), "a.txt")

    def test_landing_never_overwrites_uncommitted_work(self):
        self.replies(plan=[plan(task("a", "SH: echo theirs > a.txt"))])
        orch = self.make()
        (self.root / "a.txt").write_text("mine\n")
        s = self.go(orch)
        self.assertEqual((s["status"], s["landed"]), ("done", ""))
        self.assertEqual((self.root / "a.txt").read_text(), "mine\n")


class TeamTests(Base):
    def test_orchestrator_designs_the_team(self):
        team = [member("api", "opus", role="Realtime backend engineer", effort="low", instructions="Mind the sockets."),
                member("ui", "astra"), member("idle", "neon")]
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt", owner="api"), task("b", "SH: echo 1 > b.txt", owner="api"),
                                task("c", "SH: echo 1 > c.txt", owner="ui"), team=team)])
        s = self.go(self.make())
        self.assertEqual(s["status"], "done", s["error"])
        self.assertEqual([m["id"] for m in s["team"]], ["api", "ui"])
        work = [c for c in self.calls() if "Realtime backend engineer on a team" in c["prompt"]]
        self.assertEqual(len(work), 2)
        self.assertIn("Mind the sockets.", work[0]["prompt"])
        self.assertEqual(work[0]["args"][work[0]["args"].index("--effort") + 1], "low")
        # One member does one task at a time, even though both were ready at the start.
        (a,), (b,) = (t["spans"] for t in s["tasks"][:2])
        self.assertGreaterEqual(b["start"], a["end"])

    def test_every_vendor_can_orchestrate(self):
        for lead, cli in (("anthropic", "claude"), ("openai", "codex"), ("google", "gemini"), ("grok", "grok")):
            with self.subTest(lead):
                for f in self.fake.iterdir():
                    f.unlink()
                self.replies(plan=[plan(task(cli, f"SH: echo 1 > {cli}.txt"))], tests=[NO_TESTS], review=[OK], final=[DONE])
                orch = self.make()
                orch.cfg.orchestrator["agent"] = orch.cfg.find(lead)
                s = self.go(orch)
                self.assertEqual((s["status"], s["error"]), ("done", ""))
                self.assertEqual([c["cli"] for c in self.calls()], [cli, "claude", cli, cli, cli])
                time.sleep(1)  # run ids have one-second resolution

    def test_auto_orchestrator_is_whatever_is_installed(self):
        self.assertEqual(config.load(None).leaders(), ["opus", "astra", "grok", "neon", "fable", "sonnet"])
        next((self.tmp / "bin").glob("claude*")).unlink()
        self.assertEqual(config.load(None).leaders(), ["astra", "grok", "neon"])
        only = config.build(config._merge(config.DEFAULTS, {"orchestrator": {"agent": "xai", "fallback": []}}))
        self.assertEqual(only.leaders(), ["grok"])


class EditedTeamTests(Base):
    """Whatever the user does to the team, the work gets done."""

    def test_other_models_of_an_installed_cli_can_be_picked(self):
        cfg = config.load(None)
        cfg.discover()
        self.assertEqual(set(cfg.extra), {"claude-haiku-5-5", "gpt-6.2-sol", "grok-4.5"})
        self.assertFalse(set(cfg.extra) & set(cfg.leaders()))  # never used unless someone asks
        self.replies(plan=[plan(task("a", "SH: sleep 2; echo 1 > a.txt", "opus"))], steer=[STEER])
        orch = self.make()
        orch.cfg.discover()
        s = self.go_and(orch, {"op": "change", "id": "orchestrator", "model": "gpt-6.2-sol"},
                        {"op": "add", "role": "Painter", "model": "grok-4.5"}, ("message", "let Claude Haiku 5.5 do the docs"))
        self.assertEqual((s["status"], s["orchestrator"], s["team"][-1]["agent"]), ("done", "gpt-6.2-sol", "grok-4.5"))
        self.assertEqual(list(s["more"]), ["claude-haiku-5-5"])
        led = [c for c in self.calls() if "gpt-6.2-sol" in c["args"]]
        self.assertTrue(led and all(c["cli"] == "codex" for c in led))
        orch.notice("use claude-haiku-5-5, please.")
        self.assertIn("claude-haiku-5-5", orch.agents)

    def test_removing_a_busy_agent_hands_its_work_over(self):
        once = "[ -f $FAKE/x ] || { touch $FAKE/x; echo half > a.txt; sleep 30; }; echo whole >> a.txt"
        self.replies(plan=[plan(task("a", f"SH: {once}", "opus"), task("b", "SH: sleep 1; echo 1 > b.txt", "astra"))])
        s = self.go_and(self.make(), {"op": "remove", "id": "a-dev"}, when=lambda s: (self.fake / "x").exists())
        self.assertEqual((s["status"], self.crew(s)), ("done", ["b-dev"]))
        self.assertEqual({t["owner"] for t in s["tasks"]}, {"b-dev"})
        self.assertEqual((self.root / "a.txt").read_text().split(), ["half", "whole"])  # it carried on, not started over

    def test_down_to_one_agent_and_no_further(self):
        self.replies(plan=[plan(*(task(x, f"SH: sleep 0.3; echo 1 > {x}.txt") for x in "abc"))])
        s = self.go_and(self.make(), *({"op": "remove", "id": f"{x}-dev"} for x in "abc"))
        self.assertEqual((s["status"], self.crew(s)), ("done", ["c-dev"]))
        self.assertTrue(any("only one left" in e["text"] for e in self.store.events))

    def test_changing_the_model_mid_task(self):
        self.replies(plan=[plan(task("a", "SH: [ -f $FAKE/x ] || { touch $FAKE/x; sleep 30; }; echo 1 > a.txt", "opus"))])
        s = self.go_and(self.make(), {"op": "change", "id": "a-dev", "model": "astra", "effort": "low"},
                        when=lambda s: (self.fake / "x").exists())
        self.assertEqual((s["status"], s["tasks"][0]["agent"], s["tasks"][0]["owner"]), ("done", "astra", "a-dev"))

    def test_added_agent_gets_work_even_if_the_orchestrator_finds_none(self):
        self.replies(plan=[plan(*(task(x, f"SH: sleep 0.5; echo 1 > {x}.txt", owner="solo") for x in "abc"),
                                team=[member("solo")])])
        s = self.go_and(self.make(), {"op": "add", "role": "Second pair of hands", "model": "grok"})
        self.assertEqual((s["status"], self.crew(s)), ("done", ["solo", "second-pair-of-hands"]))
        self.assertIn("second-pair-of-hands", {t["owner"] for t in s["tasks"]})
        self.assertIn("Second pair of hands on a team", "".join(c["prompt"] for c in self.calls() if c["cli"] == "grok"))

    def test_new_orchestrator_takes_over_mid_run(self):
        self.replies(plan=[plan(task("a", "SH: sleep 1; echo 1 > a.txt"))])
        edit = {"op": "change", "id": "orchestrator", "model": "grok", "effort": "high", "instructions": "Be strict about typos."}
        s = self.go_and(self.make(), edit)
        self.assertEqual((s["status"], s["orchestrator"], s["lead"]["effort"]), ("done", "grok", "high"))
        led = [c for c in self.calls() if "How the user wants you to lead" in c["prompt"]]
        self.assertEqual({c["cli"] for c in led}, {"grok"})
        self.assertGreaterEqual(len(led), 2)  # tests or review of the task, and the final look
        self.assertIn("Be strict about typos.", led[0]["prompt"])

    def test_orchestrator_swapped_while_it_is_thinking(self):
        async def run():
            orch = self.make()
            real, asked = orch.call, []

            async def call(agent, turn, task="", **how):
                asked.append(agent.name)
                if len(asked) == 1:
                    await asyncio.sleep(60)
                return await real(agent, turn, task, **how)
            orch.call = call
            job = asyncio.create_task(orch.execute())
            while not asked:
                await asyncio.sleep(0.02)
            orch.submit("team", json.dumps({"op": "change", "id": "orchestrator", "model": "grok"}))
            await within(job, 40)
            return orch.s, asked
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))])
        s, asked = asyncio.run(run())
        self.assertEqual((s["status"], asked[1]), ("done", "grok"))

    def test_orchestrator_cannot_be_removed_and_can_be_changed_by_chat(self):
        self.replies(plan=[plan(task("a", "SH: sleep 1; echo 1 > a.txt"))],
                     steer=[{**STEER, "change": [{"id": "orchestrator", "model": "astra", "effort": "default"}]}])
        s = self.go_and(self.make(), {"op": "remove", "id": "orchestrator"}, {"op": "change", "id": "orchestrator", "model": "nope"},
                        ("message", "let astra lead"))
        self.assertEqual((s["status"], s["orchestrator"]), ("done", "astra"))
        self.assertEqual(sum("the orchestrator wasn't changed" in e["text"] for e in self.store.events), 2)

    def test_task_that_needed_the_others_waits_and_tries_again(self):
        self.replies(plan=[plan(task("tests", "SH: echo x >> t.txt", verify="test -f lib.txt"),
                                task("lib", "SH: sleep 3; echo 1 > lib.txt"))])
        s = self.go(self.make(max_revisions=0))
        self.assertEqual((s["status"], [t["status"] for t in s["tasks"]]), ("done", ["done", "done"]))
        self.assertEqual(s["tasks"][0]["after"], ["lib"])

    def test_orchestrator_can_assign_and_change_the_team_when_asked(self):
        self.replies(plan=[plan(task("a", "SH: sleep 1; echo 1 > a.txt"), task("b", "SH: echo 1 > b.txt", deps=["a"]),
                                task("c", "SH: sleep 1; echo 1 > c.txt"))],
                     steer=[{**STEER, "assign": [{"task": "b", "owner": "c-dev"}], "remove": ["b-dev"],
                             "change": [{"id": "c-dev", "model": "neon", "effort": "default"}]}])
        s = self.go_and(self.make(), ("message", "do it with two, c on gemini"))
        self.assertEqual((s["status"], self.crew(s)), ("done", ["a-dev", "c-dev"]))
        self.assertEqual([(t["owner"], t["agent"]) for t in s["tasks"]][1:], [("c-dev", "neon")] * 2)

    def test_editing_before_the_start(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), task("b", "SH: echo 1 > b.txt"))])
        s = self.go_and(self.make(auto=False), {"op": "remove", "id": "a-dev"}, {"op": "change", "id": "b-dev", "model": "grok"},
                        {"op": "add", "role": "Painter", "model": "nope"}, ("approve", ""),
                        when=lambda s: s["status"] == "approval")
        self.assertEqual((s["status"], self.crew(s), {t["agent"] for t in s["tasks"]}), ("done", ["b-dev"], {"grok"}))
        self.assertTrue(any("nope isn't available" in e["text"] for e in self.store.events))

    def test_chosen_members_and_size_shape_the_plan(self):
        self.replies(plan=[plan(*(task(x, f"SH: echo 1 > {x}.txt") for x in "abcd"))])
        orch = self.make()
        team = []
        edit_team(team, {"op": "add", "role": "Game designer", "model": "neon"}, orch.agents)
        orch.s.update(team=team, size=2)
        s = self.go(orch)
        self.assertEqual((s["status"], len(self.crew(s))), ("done", 2))
        self.assertIn("game-designer", {t["owner"] for t in s["tasks"]})
        prompt = self.calls()[0]["prompt"]
        self.assertIn("game-designer: Game designer (on neon)", prompt)
        self.assertIn("exactly 2", prompt)


class LimitTests(Base):
    """The user says which agents may be used. Whatever the orchestrator hands out, and to whomever, it's one of those."""

    def used(self):
        """Which models were really called."""
        models = {a.model: n for n, a in config.load(None).agents.items()}
        return {models.get(next((x for x in c["args"] if x in models), ""), c["cli"]) for c in self.calls()}

    def test_naming_them(self):
        cfg = config.load(None)
        cfg.discover()
        for said, names in (("astra, opus and sonnet", ["astra", "opus", "sonnet"]), ("only Claude", ["opus", "fable", "sonnet"]), ("not fable", ["opus", "sonnet", "astra", "neon", "grok"]),
                            ("all", []), ("all but claude, codex", ["neon", "grok"]), ("GPT-6.3-astra", ["astra"]), ("opus claude-haiku-5-5 opus", ["opus", "claude-haiku-5-5"])):
            with self.subTest(said):
                self.assertEqual(cfg.named(said), names)
        for wrong, why in (("sonner", "Did you mean sonnet"), ("", "say which"), ("not", "say which"), ("not claude codex gemini grok", "nobody"), ("not all", "no agent called")):
            with self.subTest(wrong), self.assertRaisesRegex(config.ConfigError, why):
                cfg.named(wrong)
        self.assertTrue(all(cfg.mentions(t) for t in ("Only use Sonnet.", "just astra opus and sonner", "nothing from OpenAI, please", "use claude-opus-5-6")))
        self.assertFalse(cfg.mentions("Build a shop with only two pages and no login. Use neat colours and the best model of a car."))

    def test_nothing_goes_to_anyone_else(self):
        p = plan(task("a", "SH: echo 1 > a.txt", "fable"), task("b", "SH: echo 1 > b.txt", "opus"), task("c", "SH: echo 1 > c.txt", "astra"),
                 task("d", "SH: echo bad > d.txt", "grok", verify="grep good d.txt"))
        p["tasks"][1]["model"] = "grok"
        (self.fake / "codex.fail").write_text("You've hit your usage limit")  # so someone has to stand in for astra
        self.replies(plan=[p], opinion=[{"findings": [], "summary": "ok"}], qa=[{"tried": ["it"], "problems": [], "summary": "works"}],
                     handover=[{"finished": False, "owner": "a-dev", "model": "neon", "advice": "SH: echo good > d.txt", "role": "Fixer", "brief": ""}])
        s = self.go(self.make(only=["astra", "opus", "sonnet"], second_review="always", qa="always", max_revisions=0))
        self.assertEqual(s["status"], "done", s["error"])
        self.assertEqual(self.used(), {"astra", "opus", "sonnet"})
        self.assertLessEqual({t["agent"] for t in s["tasks"]} | {m["agent"] for m in s["team"]}, {"astra", "opus", "sonnet"})
        first = self.calls()[0]
        self.assertIn("The user doesn't allow fable, neon, grok, so nothing may run on them.", first["prompt"])
        self.assertNotIn("- fable (", first["prompt"])
        schema = json.loads(first["args"][first["args"].index("--json-schema") + 1])["properties"]
        self.assertEqual(schema["team"]["items"]["properties"]["model"]["enum"], ["opus", "sonnet", "astra"])
        self.assertIn("fable", schema["allow"]["items"]["enum"])

    def test_the_orchestrator_is_one_of_them_unless_you_put_someone_else_in_charge(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt", "opus"))])
        s = self.go(self.make(only=["sonnet", "astra"]))
        self.assertEqual((s["status"], s["orchestrator"], s["tasks"][0]["agent"] in ("sonnet", "astra")), ("done", "astra", True))
        (self.fake / "plan.0").unlink()
        self.replies(plan=[plan(task("b", "SH: echo 1 > b.txt", "opus"))])
        orch = self.make(only=["sonnet", "astra"])
        orch.cfg.orchestrator["agent"] = "grok"
        s = self.go(orch)
        self.assertEqual((s["status"], s["orchestrator"], s["tasks"][0]["agent"] in ("sonnet", "astra")), ("done", "grok", True))
        orch.cooling["grok"] = time.time() + 60  # and who fills in for them is one of the others
        self.assertEqual(orch.may_lead(), ["grok", "astra", "sonnet"])

    def test_changed_during_a_run(self):
        once = "[ -f $FAKE/x ] || { touch $FAKE/x; echo half > a.txt; sleep 30; }; echo whole >> a.txt"
        self.replies(plan=[plan(task("a", f"SH: {once}", "fable"), task("b", "SH: echo 1 > b.txt", "sonnet", deps=["a"]))])
        s = self.go_and(self.make(), ("only", json.dumps(["nope"])), ("only", json.dumps(["astra", "neon"])), when=lambda s: (self.fake / "x").exists())
        self.assertEqual((s["status"], s["orchestrator"], s["only"]), ("done", "astra", ["astra", "neon"]))
        self.assertEqual({t["agent"] for t in s["tasks"]}, {"astra", "neon"})
        self.assertEqual((self.root / "a.txt").read_text().split(), ["half", "whole"])  # it carried on, not started over
        self.assertEqual([n for n, a in s["agents"].items() if a["allowed"]], ["astra", "neon"])
        self.assertEqual(config.load(self.root).run["only"], ["astra", "neon"])  # remembered for the project
        said = [e["text"] for e in self.store.events]
        self.assertTrue(any("only astra and neon" in t for t in said) and any("stays as it was: no agent called 'nope'" in t for t in said))

    def test_before_the_start(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt", "fable"))])
        s = self.go_and(self.make(auto=False), ("only", json.dumps(["grok"])), {"op": "change", "id": "a-dev", "model": "opus"}, ("approve", ""), when=lambda s: s["status"] == "approval")
        self.assertEqual((s["status"], s["team"][0]["agent"], s["tasks"][0]["agent"]), ("done", "grok", "grok"))
        self.assertTrue(any("opus isn't available here. Choose from grok" in e["text"] for e in self.store.events))

    def test_said_in_the_goal(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt", "fable"), allow=["astra", "sonnet"])])
        s = self.go(self.make(goal="build a thing. only use astra and sonner"))
        self.assertEqual((s["status"], s["only"], s["tasks"][0]["agent"], s["orchestrator"]), ("done", ["astra", "sonnet"], "astra", "astra"))
        self.assertEqual(config.load(self.root).run["only"], [])  # for this run
        (self.fake / "plan.0").unlink()
        self.replies(plan=[plan(task("b", "SH: echo 1 > b.txt", "fable"), allow=["astra"])])
        self.assertEqual(self.go(self.make(goal="build another"))["only"], [])  # nobody asked for that

    def test_said_in_chat(self):
        self.replies(plan=[plan(task("a", "SH: [ -f $FAKE/x ] || { touch $FAKE/x; sleep 30; }; echo 1 > a.txt", "fable"))],
                     steer=[{**STEER, "allow": ["opus"], **staffed([task("b", "SH: echo 1 > b.txt", "fable")])}])
        s = self.go_and(self.make(), ("message", "stop using fable, only opus from now on"), when=lambda s: (self.fake / "x").exists())
        self.assertEqual((s["status"], {t["agent"] for t in s["tasks"]}, s["only"]), ("done", {"opus"}, ["opus"]))

    def test_a_teammate_can_only_rule_out_more(self):
        orch = self.make(only=["astra", "opus"])
        orch.said_only(["astra", "fable"], "only astra and fable", "Bo")
        self.assertEqual(orch.s["only"], ["astra"])
        orch.said_only(["fable"], "only fable", "Bo")
        self.assertEqual(orch.s["only"], ["astra"])
        orch.said_only(["astra", "fable"], "only astra and fable", "")
        self.assertEqual(orch.s["only"], ["astra", "fable"])
        orch.said_only([*orch.agents], "you can use every one again, also opus", "")
        self.assertEqual(orch.s["only"], [])

    def test_what_was_said_last_counts(self):
        orch = self.make()
        orch.limit(["astra"])
        again = lambda: Orchestrator(self.root, config.load(self.root), self.store).s["only"]
        self.assertEqual(again(), ["astra"])  # said during the run, so it still holds when that goes on
        time.sleep(0.01)
        config.allow(self.root, config.load(self.root), ["opus", "sonnet"])
        self.assertEqual(again(), ["opus", "sonnet"])
        config.allow(self.root, config.load(self.root), [])
        self.assertEqual(again(), [])
        (self.root / ".agentos" / "config.toml").write_text('[run]\nonly = ["Grok", "gpt-6.2-sol"]\n')
        self.assertEqual(config.load(self.root).run["only"], [])  # what you chose in the window wins over the file
        (self.root / ".agentos" / "project.json").unlink()
        cfg = config.load(self.root)
        self.assertEqual((cfg.run["only"], [*cfg.staff()], cfg.leaders()), (["grok", "gpt-6.2-sol"], ["grok"], ["grok"]))
        cfg.discover()  # one that isn't used unless you name it
        self.assertEqual([*cfg.staff()], ["grok", "gpt-6.2-sol"])

    def test_nobody_left(self):
        orch = self.make(only=["opus"])
        next((self.tmp / "bin").glob("claude*")).unlink()
        orch = self.make(only=["opus"])
        self.assertIn("you allow only opus, which can't work here", self.go(orch)["error"])
        with self.assertRaisesRegex(ValueError, "nobody left"):
            orch.limit(["fable", "sonnet"])

    def test_a_teammates_agents_too(self):
        orch = self.make(only=["opus", "claude-haiku-5-5"])
        orch.agents = {"opus": orch.agents["opus"]}
        orch.helpers = lend.Helpers()
        orch.helpers.offer("Bo", {"agents": [{"name": "astra", "cli": "codex"}, {"name": "claude-haiku-5-5", "cli": "claude", "more": True}, {"name": "grok-4.5", "cli": "grok", "more": True}]})
        orch.meet_helpers()
        self.assertEqual((orch.staff(), orch.able()), (["opus", "claude-haiku-5-5"],) * 2)
        self.assertEqual(orch.may_lead(), ["opus"])

    def test_a_saved_team_is_put_on_them(self):
        cfg = config.load(None)
        cfg.limit(["astra", "sonnet"])
        self.assertLessEqual({e["model"] for p in packs.mine().values() if p.get("team") for e in packs.staff(p, cfg)}, {"astra", "sonnet"})

    def agentos(self, *args):
        p = subprocess.run([sys.executable, "-m", "agentos", *args], cwd=self.root, capture_output=True, encoding="utf-8", stdin=subprocess.DEVNULL, timeout=60)
        return p.returncode, p.stdout + p.stderr

    def test_from_the_terminal(self):
        g.ensure_commit(self.root)
        self.assertIn("Any agent may be used", self.agentos("only")[1])
        code, said = self.agentos("only", "astra", "opus", "and", "sonnet")
        self.assertEqual(code, 0, said)
        self.assertIn("only these in this project: astra, opus, sonnet", said)
        self.assertRegex(said, r"yes  opus .*\n.*no   fable")
        self.assertIn("Did you mean sonnet?", self.agentos("only", "sonner")[1])
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt", "fable"))])
        code, said = self.agentos("run", "-y", "--no-open", "build a")
        self.assertEqual((code, self.used()), (0, {"opus", "astra"}), said)  # astra costs what fable does
        for f in self.fake.glob("call.*"):
            f.unlink()
        self.replies(plan=[{}, plan(task("b", "SH: echo 1 > b.txt", "fable"))])
        code, said = self.agentos("run", "-y", "--no-open", "--only", "not claude, codex", "build b")
        self.assertEqual((code, self.used() & {"opus", "fable", "sonnet", "astra"}), (0, set()), said)
        self.assertEqual(config.load(self.root).run["only"], ["astra", "opus", "sonnet"])  # that was for one run
        self.assertIn("Any agent", self.agentos("only", "all")[1])
        next((self.tmp / "bin").glob("grok*")).unlink()
        self.assertIn("nobody left", self.agentos("only", "grok")[1])


class EffortTests(Base):
    """How hard everyone thinks: what the user says about one of them comes first, then about its model, then what the plan says, then the settings."""
    LEVELS = [*config.EFFORTS]

    def make(self, *a, **kw):
        real = config.load

        def load(root):  # like a real start, which asks the CLIs what they offer
            cfg = real(root)
            cfg.discover()
            return cfg
        with mock.patch.object(config, "load", load):
            return super().make(*a, **kw)

    def effort(self, call):
        args = call["args"]
        return next((args[i + 1] for i, x in enumerate(args) if x in ("--effort", "--reasoning-effort")), "")

    def at(self, words):
        """How hard whoever worked on the task with these words was told to think."""
        return [self.effort(c) for c in self.calls() if words in c["prompt"] and not {"--json-schema", "--output-schema"} & {*c["args"]}]

    def agentos(self, *args):
        p = subprocess.run([sys.executable, "-m", "agentos", *args], cwd=self.root, capture_output=True, encoding="utf-8", stdin=subprocess.DEVNULL, timeout=60)
        return p.returncode, p.stdout + p.stderr

    def test_however_someone_puts_it(self):
        cfg = config.load(None)
        cfg.discover()
        every = {"opus": "max", "fable": "max", "sonnet": "max", "astra": "max", "grok": "xhigh"}  # each as near to it as it gets, and Gemini's CLI has no such setting
        for said, new in (("opus max", {"opus": "max"}), ("opus=xhigh sonnet=low", {"opus": "xhigh", "sonnet": "low"}), ("astra and opus at high effort", {"astra": "high", "opus": "high"}),
                          ("max for opus", {"opus": "max"}), ("Opus to Extra High, sonnet: low", {"opus": "xhigh", "sonnet": "low"}), ("low sonnet high opus", {"sonnet": "low", "opus": "high"}),
                          ("openai max", {"astra": "max"}), ("gpt-6.2-sol xhigh", {"gpt-6.2-sol": "xhigh"}), ("opus usual", {"opus": ""}), ("maximum", every), ("all max", every),
                          ("everyone usual", dict.fromkeys(cfg.installed(), ""))):
            with self.subTest(said):
                self.assertEqual(cfg.tuning(said), new)
        for wrong, why in (("opus", "say which one and how hard"), ("opus harder", "say which one"), ("", "say which one"), ("opus max sonnet", "say which one"), ("sonner max", "Did you mean sonnet"),
                           ("grok max", "grok takes low, medium, high, xhigh or usual"), ("gpt-6.2-sol max", "takes low, medium, high, xhigh or usual"), ("neon high", "gemini has no setting for it")):
            with self.subTest(wrong), self.assertRaisesRegex(config.ConfigError, why):
                cfg.tuning(wrong)
        with self.assertRaisesRegex(config.ConfigError, "effort is low, medium, high, xhigh or max"):
            cfg.heed({"opus": "harder"})

    def test_what_each_takes(self):
        cfg = config.load(None)
        cfg.discover()
        have = lambda n: (cfg.agents.get(n) or cfg.extra[n]).levels()
        self.assertEqual((have("opus"), have("astra"), have("gpt-6.2-sol"), have("grok"), have("neon")), (self.LEVELS, self.LEVELS, self.LEVELS[:4], self.LEVELS[:4], []))
        grok = cfg.agents["grok"]
        self.assertEqual([grok.at(e).effort for e in ("low", "max", "", "harder", None)], ["low", "xhigh", grok.effort, grok.effort, grok.effort])
        self.assertEqual(cfg.agents["neon"].at("max").effort, cfg.agents["neon"].effort)
        self.assertEqual(config.nearest("low", ["high", "max"]), "high")
        own = lambda *command: config.Agent("x", ["command"], "m", "high", command=[*command])
        self.assertEqual((own("ai", "{prompt}").levels(), own("ai", "--think={effort}", "{prompt}").levels()), ([], self.LEVELS))
        turn = Turn("what is {model} at {effort}?", self.root)
        self.assertEqual(ADAPTERS["command"].build(own("ai", "--think={effort}", "{prompt}").at("max"), turn, self.tmp)[0], ["ai", "--think=max", turn.prompt])

    def test_who_wins(self):
        """The same in the program and in the window, whatever was said about whom."""
        wants = lambda plan, you, model: you or model or plan  # what counts, from who said it
        cases, out = [], []
        for plan_, you, model, levels in itertools.product(("", "low", "max"), ("", "high", "max"), ("", "medium", "xhigh"), (self.LEVELS, self.LEVELS[:3], [], None)):
            x = {"effort": you or plan_, **({"effort_by": "you"} if you else {})}
            s = {"efforts": {"m": model} if model else {}, "thinks": {} if levels is None else {"m": {"usual": "medium", "levels": levels}}}
            wish = wants(plan_, you, model)
            cases.append((x, s))
            out.append(wish if levels is None or not wish else config.nearest(wish, levels) if levels else "")
        self.assertEqual([leads.runs_at(s, x, "m") for x, s in cases], out)
        self.assertEqual(leads.runs_at({"efforts": {"m": "max"}}, {"effort": "", "effort_by": "you"}, "m"), "max")  # you said as usual for its model, and that's what you said about the model
        if not NODE:
            return
        js = (Path(config.__file__).parent / "leads.js").read_text(encoding="utf-8")
        part = re.search(r"/\* ---- how hard they think ---- \*/\n(.*?)\n/\* ---- ", js, re.S)[1]
        script = f"let S = {{}}, lobby = null\n{part}\nprocess.stdout.write(JSON.stringify({json.dumps(cases)}.map(([x, s]) => (S = s, effortOf(x, 'm')))))"
        p = subprocess.run([NODE, "-"], input=script, capture_output=True, encoding="utf-8")
        self.assertEqual(json.loads(p.stdout or json.dumps(p.stderr)), out)

    def test_everyone_is_told(self):
        config.set_efforts(self.root, config.load(self.root), {"astra": "max", "sonnet": "xhigh"})
        team = [member("a", "opus", effort="xhigh"), member("b", "astra", effort="low"), member("c", "sonnet"), member("d", "neon", effort="high"), member("e", "grok", effort="max")]
        self.replies(plan=[plan(*(task(m["id"], f"Part {m['id']}.\nSH: echo 1 > {m['id']}.txt", owner=m["id"]) for m in team), team=team)], qa=[{"tried": ["it"], "problems": [], "summary": "works"}],
                     opinion=[{"findings": [], "summary": "ok"}])
        s = self.go(self.make(second_review="always", qa="always"))
        self.assertEqual((s["status"], s["error"]), ("done", ""), [e["text"] for e in self.store.events if e["kind"] == "warn"])
        usual = config.load(None).agents
        self.assertEqual([self.at(f"Part {x}.")[0] for x in "abcde"], ["xhigh", "max", "xhigh", "", "xhigh"])  # neon can't be told, and grok has no max
        self.assertEqual(self.effort(self.calls()[0]), usual["opus"].effort)
        self.assertTrue(all(self.effort(c) == "max" for c in self.calls() if c["cli"] == "codex"))  # also as a second reviewer or tester
        first = self.calls()[0]
        self.assertIn("The user wants it to think at max effort, so default is that.", first["prompt"])
        self.assertIn("Its effort can't be changed", first["prompt"])
        self.assertEqual(json.loads(first["args"][first["args"].index("--json-schema") + 1])["properties"]["team"]["items"]["properties"]["effort"]["enum"], ["default", *self.LEVELS])

    def test_changed_during_a_run(self):
        self.replies(plan=[plan(task("a", "Part a.\nSH: touch $FAKE/x; sleep 1; echo 1 > a.txt"), task("b", "Part b.\nSH: echo 1 > b.txt", "opus", ["a"]), task("c", "Part c.\nSH: echo 1 > c.txt", deps=["a"]))])
        s = self.go_and(self.make(), ("effort", json.dumps({"sonnet": "max", "opus": "low"})), ("effort", json.dumps({"neon": "high"})), ("effort", "nonsense"), ("effort", json.dumps({"opus": 3})),
                        {"op": "change", "id": "b-dev", "effort": "high"}, {"op": "change", "id": "orchestrator", "effort": "xhigh"}, {"op": "change", "id": "a-dev", "effort": "hardest"},
                        when=lambda s: (self.fake / "x").exists())
        self.assertEqual((s["status"], s["efforts"], s["lead"]["effort"], s["lead"]["effort_by"]), ("done", {"sonnet": "max", "opus": "low"}, "xhigh", "you"))
        self.assertEqual([self.at(f"Part {x}.")[0] for x in "abc"], ["medium", "high", "max"])  # what is being worked on goes on as it was
        self.assertEqual(self.effort(self.calls()[-1]), "xhigh")  # the last look
        self.assertEqual(config.load(self.root).efforts, {"sonnet": "max", "opus": "low"})  # remembered for the project
        said = "\n".join(e["text"] for e in self.store.events)
        for part in ("you said how hard they think: sonnet at max effort and opus at low effort", "b-dev expert: opus at high effort", "the orchestrator: opus at extra high effort", "gemini has no setting for it", "effort is low, medium"):
            self.assertIn(part, said)

    def test_back_to_usual(self):
        orch = self.make()
        orch.set_efforts({"opus": "max", "astra": "low"}, keep=True)
        orch.set_efforts({"opus": "max"}, keep=True)  # nothing new
        orch.set_efforts({"opus": ""}, keep=True)
        self.assertEqual((orch.s["efforts"], config.load(self.root).efforts), ({"astra": "low"}, {"astra": "low"}))
        self.assertEqual([e["text"] for e in self.store.events], ["you said how hard they think: opus at max effort and astra at low effort", "you said how hard they think: opus at usual effort"])
        self.assertEqual((orch.choose("astra").effort, orch.choose("opus").effort), ("low", config.load(None).agents["opus"].effort))

    def test_said_in_the_goal(self):
        self.replies(plan=[plan(task("a", "Part a.\nSH: echo 1 > a.txt"), efforts=[{"model": "sonnet", "effort": "max"}])])
        s = self.go(self.make(goal="build a thing, sonnet should think hard"))
        self.assertEqual((s["status"], s["efforts"], self.at("Part a.")), ("done", {"sonnet": "max"}, ["max"]))
        self.assertEqual(config.load(self.root).efforts, {})  # for this run
        (self.fake / "plan.0").unlink()
        self.replies(plan=[plan(task("b", "SH: echo 1 > b.txt"), efforts=[{"model": "sonnet", "effort": "max"}])])
        self.assertEqual(self.go(self.make(goal="build another"))["efforts"], {})  # nobody asked for that

    def test_said_in_chat(self):
        self.replies(plan=[plan(task("a", "SH: until [ -f $FAKE/steer.1 ]; do sleep 0.1; done; sleep 1; echo 1 > a.txt"), task("b", "Part b.\nSH: echo 1 > b.txt", "grok", ["a"]), task("c", "Part c.\nSH: echo 1 > c.txt", "astra", ["a"]))],
                     steer=[{**STEER, "efforts": [{"model": "grok", "effort": "medium"}], "change": [{"id": "b-dev", "model": "", "effort": "low"}, {"id": "c-dev", "model": "", "effort": "max"}]},
                            {**STEER, "change": [{"id": "b-dev", "model": "grok", "effort": "default"}, {"id": "c-dev", "model": "opus", "effort": "same"}, {"id": "orchestrator", "model": "", "effort": "low"}]}])
        s = self.go_and(self.make(), ("message", "grok at medium effort, b less than that, and c as hard as it can"), ("message", "b as usual after all, c on opus, and you quicker"))
        self.assertEqual((s["status"], s["efforts"], config.load(self.root).efforts), ("done", {"grok": "medium"}, {}))
        self.assertEqual((self.at("Part b."), self.at("Part c."), self.by_id(s)["c"]["agent"], self.effort(self.calls()[-1])), (["medium"], ["max"], "opus", "low"), [e["text"] for e in self.store.events if e["kind"] == "team"])

    def test_a_model_that_doesnt_take_it(self):
        (self.fake / "codex.levels").write_text("low medium high")
        self.replies(plan=[plan(task("a", "Part a.\nSH: echo 1 > a.txt", "astra"), task("b", "Part b.\nSH: echo 1 > b.txt", "astra", deps=["a"]))])
        orch = self.make()
        orch.set_efforts({"astra": "max"})
        s = self.go(orch)
        self.assertEqual((s["status"], self.by_id(s)["a"]["agent"]), ("done", "astra"), [e["text"] for e in self.store.events if e["kind"] == "warn"])
        self.assertEqual((self.at("Part a.")[:3], self.at("Part b.")[0]), (["max", "xhigh", "high"], "high"))
        self.assertEqual([e["text"] for e in self.store.events if "can't be told" in e["text"]], ["astra can't be told to think at max effort, so it goes on at high effort"])
        self.assertEqual({self.effort(c) for c in self.calls() if c["cli"] == "codex"}, {"max", "xhigh", "high"})
        self.assertEqual(sum(self.effort(c) != "high" for c in self.calls() if c["cli"] == "codex"), 2)  # asked for it just once
        self.assertEqual((s["thinks"]["astra"]["levels"], leads.runs_at(s, {}, "astra")), (["low", "medium", "high"], "high"))  # and so does the window

    def test_a_model_that_fails_for_another_reason(self):
        (self.fake / "codex.fail").write_text("Unsupported value for reasoning.effort, or whatever")  # it says so whatever it gets
        self.replies(plan=[plan(task("a", "Part a.\nSH: echo 1 > a.txt", "astra"))])
        orch = self.make()
        orch.set_efforts({"astra": "xhigh"})
        s = self.go(orch)
        self.assertEqual(s["status"], "done", s["error"])
        self.assertNotEqual(self.by_id(s)["a"]["agent"], "astra")
        self.assertEqual([self.effort(c) for c in self.calls() if c["cli"] == "codex"][-1], "")
        self.assertEqual((orch.agents["astra"].levels(), orch.agents["astra"].effort), (self.LEVELS, config.load(None).agents["astra"].effort))  # so we learned nothing about it

    def test_a_teammates(self):
        orch = self.make()
        orch.agents.pop("astra")
        orch.helpers = lend.Helpers()
        orch.helpers.offer("Bo", {"agents": [{"name": "astra", "cli": "codex", "effort": "high", "takes": ["max", "low", "ultra", "high"]}, {"name": "opus", "cli": "claude"}, {"name": "gemini-5", "cli": "phone", "takes": []}]})
        orch.meet_helpers()
        have = lambda n: orch.lent[n]["Bo"].levels()
        self.assertEqual((have("astra"), have("opus"), have("gemini-5")), (["low", "high", "max"], self.LEVELS[:3], []))  # an older AgentOS doesn't say what it takes
        orch.set_efforts({"astra": "xhigh", "opus": "max"})
        self.assertEqual((orch.s["efforts"], orch.choose("astra").effort), ({"astra": "high", "opus": "max"}, "high"))
        self.assertEqual((orch.tuned(orch.lent["opus"]["Bo"]).effort, orch.choose("opus").effort), ("high", "max"))
        with self.assertRaisesRegex(config.ConfigError, "phone has no setting for it"):
            orch.set_efforts({"gemini-5": "low"})

    def test_what_was_said_last_counts(self):
        orch = self.make()
        orch.set_efforts({"opus": "max"})
        again = lambda: Orchestrator(self.root, config.load(self.root), self.store).s["efforts"]
        self.assertEqual(again(), {"opus": "max"})  # said during the run, so it still holds when that goes on
        time.sleep(0.01)
        config.set_efforts(self.root, config.load(self.root), {"astra": "low"})
        self.assertEqual(again(), {"astra": "low"})
        (self.root / ".agentos" / "config.toml").write_text('[orchestrator]\nagent = "opus"\neffort = "xhigh"\n[agents.sonnet]\neffort = "max"\n')
        cfg = config.load(self.root)
        self.assertEqual((cfg.agents["sonnet"].effort, cfg.efforts, cfg.orchestrator["effort"], cfg.orchestrator["effort_by"]), ("max", {"astra": "low"}, "xhigh", "you"))
        config.set_efforts(self.root, cfg, {"sonnet": "low", "opus": "low"})
        orch = self.make()
        self.assertEqual((orch.choose("sonnet").effort, orch.effort(orch.s["lead"], "opus")), ("low", "xhigh"))  # said about the orchestrator itself
        (self.root / ".agentos" / "config.toml").write_text('[orchestrator]\neffort = "hard"\n')
        with self.assertRaisesRegex(config.ConfigError, "orchestrator.effort"):
            config.load(self.root)

    def test_several_orchestrators_and_a_saved_team(self):
        models, c = ["opus", "astra"], choose({"agent": "opus", "count": 0, "others": [], "lead": "auto"}, ["opus", "astra"])
        arrange(c, [], {"op": "set", "many": 2, "head": "auto", "rows": [{"id": "orchestrator", "model": "opus", "area": "Screens", "effort": "max"}, {"id": "", "model": "astra", "area": "Backend", "effort": "low"}]}, models)
        self.assertEqual([(x["effort"], x["effort_by"]) for x in (c["lead"], *c["leads"])], [("max", "you"), ("low", "you")])
        arrange(c, [], {"op": "set", "many": 2, "head": "auto", "rows": [{"id": "orchestrator", "model": "opus", "area": "Screens"}, {"id": "orchestrator-2", "model": "astra", "area": "Data", "effort": ""}]}, models)
        self.assertEqual([x["effort"] for x in (c["lead"], *c["leads"])], ["max", ""])  # nothing was said about the first one
        with self.assertRaisesRegex(ValueError, "effort is low, medium"):
            arrange(c, [], {"op": "change", "id": "orchestrator-2", "effort": "hardest"}, models)
        p = packs.of_team("Duo", [{"id": "x", "role": "Cook", "agent": "opus", "effort": "xhigh", "instructions": "Taste it."}], c["lead"], "for tests", c)
        self.assertEqual((p["lead"]["effort"], p["team"][0]["effort"]), ("max", "xhigh"))
        self.assertEqual(packs.parse(packs.dump(p)), p)
        with self.assertRaisesRegex(packs.PackError, "team member 1: effort is low, medium, high, xhigh or max"):
            packs.parse(packs.dump(p).replace('"xhigh"', '"hard"'))

    def test_from_the_terminal(self):
        g.ensure_commit(self.root)
        self.assertRegex(self.agentos("effort")[1], r"opus +high +Takes low, medium, high, xhigh or max\n(.*\n)*.*neon .*gemini has no setting for it")
        code, said = self.agentos("effort", "opus=max", "sonnet", "extra", "high")
        self.assertEqual((code, config.load(self.root).efforts), (0, {"opus": "max", "sonnet": "xhigh"}), said)
        self.assertRegex(said, r"opus +max +you set it, usually high\. Takes low")
        code, said = self.agentos("effort", "grok", "max")
        self.assertEqual((code, "grok takes low, medium, high, xhigh or usual" in said), (1, True), said)
        self.replies(plan=[plan(task("a", "Part a.\nSH: echo 1 > a.txt"))])
        code, said = self.agentos("run", "-y", "--no-open", "--effort", "sonnet low", "build a")
        self.assertEqual((code, self.at("Part a."), self.effort(self.calls()[-1])), (0, ["low"], "max"), said)
        self.assertEqual(config.load(self.root).efforts, {"opus": "max", "sonnet": "xhigh"})  # that was for one run
        self.agentos("effort", "all", "usual")
        self.assertEqual(config.load(self.root).efforts, {})
        self.assertIn("say low, medium, high, xhigh, max or usual", self.agentos("team", "set", "a-dev", "-e", "harder")[1])

    def test_while_a_window_is_open(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))])
        p = subprocess.Popen([sys.executable, "-u", "-m", "agentos", "run", "--no-open"], cwd=self.root, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        base, token = next(re.search(r"http://\S+", line)[0] for line in p.stdout if "http://" in line).split("/#")
        threading.Thread(target=p.stdout.read, daemon=True).start()

        def call(path, text=None):
            req = urllib.request.Request(base + path, None if text is None else json.dumps({"text": text}).encode(), {"X-Token": token})
            with urllib.request.urlopen(req, timeout=5) as r:
                return json.loads(r.read())

        def lobby(ready):
            for _ in range(200):
                if ready(d := call("/api/state")["lobby"]):
                    return d
                time.sleep(0.05)
            self.fail(json.dumps(d))
        d = lobby(lambda d: d["thinks"])
        self.assertEqual((d["efforts"], d["thinks"]["astra"], d["thinks"]["neon"]["levels"]), ({}, {"usual": config.load(None).agents["astra"].effort, "levels": self.LEVELS}, []))
        call("/api/effort", json.dumps({"opus": "max", "grok": "max"}))
        self.assertEqual(lobby(lambda d: d["efforts"])["efforts"], {"opus": "max", "grok": "xhigh"})
        call("/api/effort", "nonsense")
        call("/api/team", json.dumps({"op": "change", "id": "orchestrator", "effort": "low"}))
        call("/api/team", json.dumps({"op": "add", "role": "Painter", "model": "opus"}))
        d = lobby(lambda d: d["team"])
        self.assertEqual((d["leader"]["effort"], d["leader"]["effort_by"], d["team"][0]["effort"]), ("low", "you", ""))
        self.agentos("effort", "sonnet", "low")  # the window hears of it
        self.assertEqual(lobby(lambda d: "sonnet" in d["efforts"])["efforts"], {"opus": "max", "grok": "xhigh", "sonnet": "low"})
        call("/api/message", "build a")
        while call("/api/state")["state"]["status"] != "approval":
            time.sleep(0.05)
        code, said = self.agentos("effort", "painter", "high")
        self.assertRegex(said, r"orchestrator +low effort on opus, set by you\n +painter +high effort on opus, set by you\n +a-dev +low effort on sonnet, as you set for sonnet")
        self.agentos("effort", "painter", "usual")
        self.assertRegex(self.agentos("effort", "opus", "xhigh")[1], r"orchestrator +low effort on opus, set by you\n +painter +extra high effort on opus, as you set for opus")
        self.assertRegex(self.agentos("team")[1], r"painter .*on opus at extra high effort")
        call("/api/approve", "")
        d = lobby(lambda d: d)  # and it's still so for what comes next
        self.assertEqual((d["efforts"], d["leader"]["effort"]), (config.load(self.root).efforts, "low"))
        self.assertEqual(d["efforts"], {"opus": "xhigh", "grok": "xhigh", "sonnet": "low"})
        self.assertEqual({self.effort(c) for c in self.calls() if "claude-opus" in " ".join(c["args"]) and "--json-schema" in c["args"]}, {"low"})

    def test_simulated(self):
        with mock.patch.dict(os.environ, {simulate.PACE: "0"}):
            root, orch = Simulated.simulated(self, "a todo app, with atlas at max effort and penny low")
            s = self.go(orch)
        self.assertEqual((s["status"], s["efforts"], self.calls()), ("done", {"atlas": "max", "penny": "low"}, []))
        self.assertEqual({m["id"]: leads.runs_at(s, m, m["agent"]) for m in s["team"]}, {"foundation-engineer": "max", "interface-designer": "", "application-engineer": "max"})
        self.assertEqual(simulate.one_of("The interface designer at low effort, and you think at max effort", ["interface-designer"], "orchestrator"),
                         [{"id": "interface-designer", "model": "", "effort": "low"}, {"id": "orchestrator", "model": "", "effort": "max"}])


class TalkTests(Base):
    """Agents talk to each other when the user or the orchestrator wants it, and all of it is on the record."""
    go_and = EditedTeamTests.go_and

    def said(self):
        return [(e["sender"], e["to"], e["text"]) for e in self.store.events if e["kind"] == "msg" and e["talk"]]

    def say(self, text, settled=False):
        return {"message": text, "settled": settled}

    def conclude(self, outcome, **changes):
        return {"outcome": outcome, "changes": [{"member": f"{m}-dev", "what": w} for m, w in changes.items()], "team": [], "tasks": []}

    def test_planned_conversation_comes_first_and_binds_everyone(self):
        p = plan(task("a", "SH: echo 1 > a.txt", "opus"), task("b", "SH: echo 1 > b.txt", "astra"))
        p["talks"] = [{"members": ["a-dev", "b-dev"], "topic": "the date format"}]
        self.replies(plan=[p], talk=[self.say("ISO dates?"), self.say("ISO is fine", True), self.say("good", True)],
                     conclude=[self.conclude("Dates are ISO 8601.")])
        s = self.go(self.make())
        self.assertEqual((s["status"], s["talks"][0]["status"]), ("done", "done"))
        self.assertEqual(self.said(), [
            ("orchestrator", ["a-dev", "b-dev"], "the date format"), ("a-dev", ["b-dev"], "ISO dates?"),
            ("b-dev", ["a-dev"], "ISO is fine"), ("a-dev", ["b-dev"], "good"),
            ("orchestrator", ["a-dev", "b-dev"], "Dates are ISO 8601.")])
        prompts = [c["prompt"] for c in self.calls()]
        self.assertIn("ISO dates?", next(p for p in prompts if "(id b-dev)" in p))
        for start in ("You are the a-dev expert on", "You are the orchestrator reviewing"):  # built and reviewed against it
            self.assertTrue(all("Dates are ISO 8601." in p for p in prompts if p.startswith(start) and "Your turn" not in p), start)

    def test_user_starts_one_mid_task_and_the_work_carries_on_in_its_session(self):
        slow = "[ -f $FAKE/x ] || { touch $FAKE/x; sleep 30; }; echo 1 > a.txt"
        self.replies(plan=[plan(task("a", f"SH: {slow}", "opus"), task("b", "SH: sleep 1; echo 1 > b.txt", "astra"))],
                     talk=[self.say("call it id", True)], conclude=[self.conclude("The field is `id`.", a=f"SH: {slow}")])
        s = self.go_and(self.make(), ("talk", json.dumps({"members": ["a-dev", "b-dev"], "topic": "field names"})),
                        when=lambda s: (self.fake / "x").exists())
        self.assertEqual(s["status"], "done", s["error"])
        self.assertEqual(self.said()[0], ("you", ["a-dev", "b-dev"], "field names"))
        mine = [c for c in self.calls() if c["cli"] == "claude" and c["cwd"].endswith("/a".replace("/", os.sep)) and "--resume" in c["args"]]
        self.assertGreaterEqual(len(mine), 2)  # it spoke, and then carried on, in the session it was building in
        self.assertIn("What you have to change", mine[-1]["prompt"])

    def test_they_cannot_agree_so_the_orchestrator_decides(self):
        p = plan(task("a", "SH: echo 1 > a.txt"), task("b", "SH: echo 1 > b.txt"))
        p["talks"] = [{"members": ["a-dev", "b-dev"], "topic": "tabs or spaces"}]
        self.replies(plan=[p], talk=[self.say("no")], conclude=[self.conclude("Spaces.")])
        s = self.go(self.make())
        self.assertEqual((s["status"], len(s["talks"][0]["messages"]), s["talks"][0]["outcome"]), ("done", 8, "Spaces."))
        self.assertTrue(any("They did not settle it" in c["prompt"] for c in self.calls()))

    def test_review_and_chat_can_start_one(self):
        self.replies(plan=[plan(task("a", "SH: echo x >> a.txt"), task("b", "SH: sleep 4; echo 1 > b.txt"))],
                     review=[*only("A", {"verdict": "revise", "feedback": "SH: echo y >> a.txt", "decisions": [], "talk_with": ["b-dev"], "fixer": ""}, OK), OK],
                     talk=[self.say("ok", True)], conclude=[self.conclude("Settled.", b="go on\nSH: echo 1 > b.txt")],
                     steer=[{**STEER, "talks": [{"members": ["a-dev", "b-dev"], "topic": "from the chat"}]}])
        s = self.go(self.make())
        self.assertEqual((s["status"], s["talks"][0]["by"], s["talks"][0]["members"]), ("done", "orchestrator", ["a-dev", "b-dev"]))
        for n in self.fake.glob("*.[0-9]*"):
            n.unlink()
        (self.root / "a.txt").unlink()
        self.git("commit", "-qam", "again")
        self.replies(review=[OK], plan=[plan(task("a", "SH: sleep 2; echo 2 > a2.txt"), task("b", "SH: sleep 2; echo 2 > b2.txt"))],
                     conclude=[self.conclude("Settled.", a="go on\nSH: echo 2 > a2.txt", b="go on\nSH: echo 2 > b2.txt")])
        s = self.go_and(self.make(), ("message", "have them talk"))
        self.assertEqual((s["status"], s["talks"][0]["topic"]), ("done", "from the chat"))

    def test_the_user_picks_who_replies(self):
        self.replies(plan=[plan(task("a", "SH: sleep 2; echo 1 > a.txt", "opus"), task("b", "SH: echo 1 > b.txt", "astra"))],
                     answer=[{"message": "because", "change": ""}], steer=[{**STEER, "ask": ["b-dev"]}])
        s = self.go_and(self.make(), ("message", "@a-dev: why?"), ("message", "@nobody: hm"), ("message", "let b explain"))
        self.assertEqual(s["status"], "done")
        told = [(e["sender"], e["to"], e["text"]) for e in self.store.events if e["kind"] == "msg" and "you" in (e["sender"], *e["to"])]
        self.assertIn(("you", ["a-dev"], "why?"), told)
        self.assertEqual(sorted(x[0] for x in told if x[1] == ["you"])[0], "a-dev")
        self.assertIn(("b-dev", ["you"], "because"), told)
        self.assertEqual(sum("mid-project. The user has sent" in c["prompt"] for c in self.calls()), 2)  # not for "@a-dev"

    def test_an_answer_that_needs_a_change_reaches_the_orchestrator(self):
        self.replies(plan=[plan(task("a", "SH: sleep 2; echo 1 > a.txt"))], answer=[{"message": "passed on", "change": "make it blue"}],
                     steer=[{**STEER, **staffed([task("blue", "SH: echo 1 > blue.txt", owner="a-dev")], [member("a-dev")])}])
        s = self.go_and(self.make(), ("message", "@a-dev make it blue"))
        self.assertEqual((s["status"], [t["id"] for t in s["tasks"]]), ("done", ["a", "blue"]))

    def test_bad_requests_are_explained(self):
        self.replies(plan=[plan(task("a", "SH: sleep 1; echo 1 > a.txt"))])
        s = self.go_and(self.make(), *(("talk", json.dumps(x)) for x in (
            {"members": ["a-dev", "ghost"], "topic": "x"}, {"members": ["a-dev"], "topic": "x"}, {"topic": "x"}, 7)))
        self.assertEqual((s["status"], s["talks"]), ("done", []))
        self.assertEqual(sum("no conversation was started" in e["text"] for e in self.store.events), 4)

    def test_briefs_handoffs_and_send_backs_are_on_the_record(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))],
                     review=[{"verdict": "revise", "feedback": "SH: echo 2 > a.txt", "decisions": [], "talk_with": [], "fixer": ""}, OK])
        self.go(self.make())
        self.assertEqual([(e["sender"], e["to"]) for e in self.store.events if e["kind"] == "msg"], [
            ("orchestrator", ["everyone"]), ("orchestrator", ["a-dev"]), ("a-dev", ["orchestrator"]),
            ("orchestrator", ["a-dev"]), ("a-dev", ["orchestrator"])])


class Several(Base):
    """Runs with several orchestrators."""
    A, B, C = "orchestrator", "orchestrator-2", "orchestrator-3"
    WORK = "sleep 1.5; "
    go_and = EditedTeamTests.go_and

    def one(self, i=B, area="Backend", model="astra", **kw):
        return {"id": i, "area": area, "model": model, "effort": "default", "instructions": "the server", **kw}

    def split(self, *tasks, leads=None, head="none", own="Screens", lines=(), **led):
        """A plan whose tasks belong to orchestrators: split(task(...), ..., a=["orchestrator"], b=["orchestrator-2"]) says who leads each task's agent."""
        p = {**plan(*tasks), "leads": [self.one()] if leads is None else leads, "head": head, "own_part": own, "lines": [*lines]}
        for t, m in zip(p["tasks"], p["team"]):
            m["leads"] = led.get(t["id"], [self.A])
            t["lead"] = m["leads"][-1]
        return p

    def two(self, **kw):
        return self.split(task("a", f"SH: {self.WORK}echo 1 > a.txt"), task("b", f"SH: {self.WORK}echo 1 > b.txt"), a=[self.A], b=[self.B], **kw)

    def setUp(self):
        super().setUp()
        steer = {**STEER, "tell": [], "leads": [], "led": [], "parts": [], "head": "", "lines": []}
        self.steer = lambda **kw: {**steer, **kw}
        self.replies(plan=[self.two()], talk=[{"message": "fits", "settled": True}], conclude=[{"outcome": "Ports: 8000.", "changes": [], "team": [], "tasks": []}],
                     part=[{"ready": True, "says": "all good"}], steer=[steer], review=[{**OK, "tell": []}], final=[{**DONE, "tell": []}])

    def make(self, many=0, leads=(), head="auto", **kw):
        orch = super().make(**kw)
        orch.s.update(many=many, leads=[*leads], head=head)
        return orch

    def three(self, lines=(), work=WORK, **kw):
        """One leads two others, and each of those has an agent."""
        return self.split(task("b", f"SH: {work}echo 1 > b.txt"), task("c", f"SH: {work}echo 1 > c.txt"), leads=[self.one(model="opus"), self.one(self.C, "App", "grok")],
                          head=self.A, own="", lines=lines, **{"b": [self.B], "c": [self.C], **kw})

    def schema(self, call):
        return json.loads(call["args"][call["args"].index("--json-schema") + 1])["properties"]

    def prompts(self, text, who=""):
        return [c for c in self.calls() if text in c["prompt"] and (not who or re.search(rf"\(id {who}[,)]", c["prompt"]))]

    def msgs(self):
        return [(e["sender"], e["to"], e["text"]) for e in self.store.events if e["kind"] == "msg"]

    def texts(self, kind="team"):
        return [e["text"] for e in self.store.events if e["kind"] == kind]

    def cli(self, *args):
        p = subprocess.run([sys.executable, "-m", "agentos", *args], cwd=self.root, stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", timeout=60)
        return p.returncode, p.stdout + p.stderr


class LeadsTests(Several):
    """Several orchestrators: how many, who they are, and who leads what."""

    def test_the_first_one_chooses_and_each_reviews_its_own_part(self):
        s = self.go(self.make())
        self.assertEqual((s["status"], s["error"]), ("done", ""), self.texts("warn"))
        x = s["leads"][0]
        self.assertEqual((x["id"], x["area"], x["agent"], x["on"], x["by"], s["lead"]["area"], s["head"], s["many"]), (self.B, "Backend", "astra", "astra", "", "Screens", "none", 0))
        self.assertEqual({t["id"]: t["lead"] for t in s["tasks"]}, {"a": self.A, "b": self.B})
        for i, me, cli in (("a", self.A, "claude"), ("b", self.B, "codex")):
            (review,) = [c for c in self.prompts("reviewing one agent's work") if c["cwd"].endswith(os.sep + i)]
            self.assertEqual((review["cli"], f"(id {me}" in review["prompt"]), (cli, True))
        self.assertTrue((self.root / "a.txt").exists() and (self.root / "b.txt").exists())
        self.assertIn((self.B, ["b-dev"]), [(m[0], m[1]) for m in self.msgs()])
        self.assertEqual({u["who"] for u in s["usage"]}, {self.A, self.B, "a-dev", "b-dev"})
        self.assertTrue(all(e.get("boss") == self.B for e in self.store.events if e["kind"] == "review" and e["task"] == "b"))

    def test_exactly_as_many_as_you_say(self):
        self.replies(plan=[self.split(*(task(i, f"SH: echo 1 > {i}.txt") for i in "abcd"), leads=[], own="")])
        s = self.go(self.make(many=3))
        self.assertEqual((s["status"], s["error"]), ("done", ""))
        self.assertIn("exactly 3 orchestrators", self.calls()[0]["prompt"])
        self.assertIn("The plan was rejected", self.calls()[1]["prompt"])  # it is asked again, and then we divide the work ourselves
        self.assertEqual([x["id"] for x in s["leads"]], [self.B, "orchestrator-3"])
        self.assertEqual({t["lead"] for t in s["tasks"]}, {self.A, self.B, "orchestrator-3"})
        self.assertEqual(len({s["orchestrator"], *(x["agent"] for x in s["leads"])}), 3)  # different models

    def test_you_choose_who_orchestrates_and_the_rest_is_filled_in(self):
        mine = {"id": self.B, "area": "", "agent": "grok", "effort": "", "instructions": "", "only": [], "by": "user", "on": ""}
        s = self.go(self.make(many=2, leads=[mine], head=self.B))
        x = s["leads"][0]
        self.assertEqual((s["status"], x["area"], x["agent"], x["instructions"], s["head"]), ("done", "Backend", "grok", "the server", self.B))
        self.assertIn("it runs on grok", self.calls()[0]["prompt"])
        self.assertIn(f"wants {self.B} to be the lead orchestrator", self.calls()[0]["prompt"])
        (final,) = self.prompts("Every task has finished or stopped. The current directory has the combined")
        self.assertEqual((final["cli"], "You are the lead orchestrator (id orchestrator-2). You lead the others." in final["prompt"]), ("grok", True))
        self.assertEqual([m["leads"] for m in s["team"]], [[self.A], [self.A]])

    def test_one_is_enough_leaves_no_trace(self):
        self.replies(plan=[self.split(task("a", "SH: echo 1 > a.txt"), leads=[], own="", head=self.A)])
        s = self.go(self.make())
        self.assertEqual((s["status"], s["leads"], s["talks"]), ("done", [], []))
        self.assertFalse(any("leads" in m for m in s["team"]) or any("lead" in t for t in s["tasks"]))
        self.assertFalse(self.prompts("the only orchestrator"))

    def test_a_shared_agent_works_for_both(self):
        self.replies(plan=[{**self.split(task("a", "SH: echo 1 > a.txt", owner="x"), task("b", "SH: echo 1 > b.txt", owner="x")),
                            "team": [member("x", leads=[self.A, self.B])]}])
        p = json.loads((self.fake / "plan.json").read_text())
        p[0]["tasks"][1]["lead"] = self.B
        self.replies(plan=p)
        s = self.go(self.make())
        self.assertEqual((s["status"], s["team"][0]["leads"], [t["lead"] for t in s["tasks"]]), ("done", [self.A, self.B], [self.A, self.B]))
        self.assertIn("x (shared with the Backend orchestrator)", self.prompts("reviewing one agent's work", self.A)[0]["prompt"])
        self.assertIn("led by orchestrator and orchestrator-2", self.prompts("reviewing one agent's work", self.A)[0]["prompt"])

    def test_a_lead_leads_the_others_and_no_agents(self):
        p = self.three(b=[self.A])  # the plan says that the first one leads an agent itself
        p["tasks"][0]["lead"] = self.A
        self.replies(plan=[p])
        s = self.go(self.make())
        self.assertEqual((s["status"], s["head"], s["lead"].get("area", "")), ("done", self.A, ""), self.texts("warn"))
        self.assertEqual(([m["leads"] for m in s["team"]], [t["lead"] for t in s["tasks"]]), ([[self.B], [self.C]], [self.B, self.C]))
        self.assertFalse(self.prompts("reviewing one agent's work", self.A) or self.prompts("Every task has finished or stopped. The lead", self.A))
        self.assertEqual(len(self.prompts("Every task has finished or stopped. The lead orchestrator is about to decide")), 2)
        (final,) = self.prompts("Every task has finished or stopped. The current directory has the combined")
        self.assertIn("You have no agents of your own.", final["prompt"])
        self.assertFalse({"tasks", "team"} & {*self.schema(final)})
        # It briefs the others, and they brief their agents.
        said = self.msgs()
        self.assertEqual({m[1][0] for m in said if m[0] == self.A} - {self.B, self.C}, set())
        self.assertIn((self.A, [self.B, self.C], "c"), said)

    def test_two_are_equals_unless_you_want_a_lead(self):
        self.replies(plan=[self.two(head=self.A)])
        self.assertEqual(self.go(self.make())["head"], "none")
        (self.fake / "plan.0").unlink()
        self.replies(plan=[self.split(task("a", "SH: echo 2 > a.txt"), task("b", "SH: echo 2 > b.txt"), a=[self.A], b=[self.B], head="none")])
        s = self.go(self.make(head=self.A))
        self.assertEqual((s["status"], s["head"], [m["leads"] for m in s["team"]]), ("done", self.A, [[self.B], [self.B]]), self.texts("warn"))
        self.assertIn("If there are others, you are the lead orchestrator", self.calls()[-1]["prompt"] + "".join(c["prompt"] for c in self.prompts("Design the team")))

    def test_changing_the_number_in_the_plan_feedback(self):
        self.replies(plan=[self.two(), self.split(task("a", "SH: echo 1 > a.txt"), leads=[], own="")])
        orch = self.make(auto=False, many=2)

        async def main():
            job = asyncio.create_task(orch.execute())
            for n, (kind, text) in enumerate((("message", "one orchestrator is enough"), ("approve", ""))):
                while orch.s["status"] != "approval" or len(self.store.events) and self.texts("plan") == [] or len(self.texts("plan")) <= n:
                    await asyncio.sleep(0.02)
                orch.submit(kind, text)
            await within(job, 40)
        asyncio.run(main())
        self.assertEqual((orch.s["status"], orch.leads(), orch.s["many"]), ("done", [self.A], 1))

    def test_a_second_opinion_keeps_to_what_an_orchestrators_agents_may_run_on(self):
        self.replies(opinion=[{"findings": [], "summary": "fine"}])
        orch = self.make(second_review="always")
        orch.s["leads"] = [{"id": self.B, "area": "Backend", "agent": "astra", "effort": "", "instructions": "", "only": ["sonnet", "grok"], "by": "user", "on": ""}]
        s = self.go(orch)
        self.assertEqual(s["status"], "done", self.texts("warn"))
        said = {e["task"]: e["text"] for e in self.store.events if e["kind"] == "opinion"}
        self.assertRegex(said["b"], "from grok")

    def test_choosing_them_before_a_run(self):
        models, team = ["opus", "astra", "grok"], [{"id": "api", "role": "API"}, {"id": "ui", "role": "UI"}]
        c = choose({"agent": "opus", "count": 0, "others": [], "lead": "auto"}, models)
        self.assertEqual((c["many"], c["leads"], c["head"]), (0, [], "auto"))
        arrange(c, team, {"op": "set", "many": 3, "head": "2", "rows": [{"id": self.A, "model": "opus", "area": "Screens"}, {"id": "", "model": "astra", "area": "Backend"}, {"id": "", "model": "", "area": ""}]}, models)
        self.assertEqual(([x["agent"] for x in c["leads"]], c["many"], c["head"], c["lead"]["area"]), (["astra", ""], 3, self.B, "Screens"))
        arrange(c, team, {"op": "change", "id": self.B, "crew": ["api", "ui"], "only": ["astra"]}, models)
        arrange(c, team, {"op": "change", "id": self.A, "crew": ["ui"]}, models)
        self.assertEqual([m["leads"] for m in team], [[self.B], [self.A, self.B]])
        # Nothing is changed by half.
        before = json.dumps(c)
        for e in ({"op": "set", "many": 9, "head": "auto", "rows": [{"id": self.A, "model": "opus", "area": ""}]}, {"op": "set", "many": 0, "head": "auto", "rows": [{"id": self.A, "model": "opus", "area": ""}, {"id": "", "model": "nope", "area": ""}]}):
            with self.assertRaises(ValueError):
                arrange(c, team, e, models)
        self.assertEqual(json.dumps(c), before)
        # Taking the lead off leaves it open who leads, and its agents to the others or the plan.
        arrange(c, team, {"op": "remove", "id": self.B}, models)
        self.assertEqual((c["many"], c["head"], "leads" in team[0], team[1]["leads"]), (2, "auto", False, [self.A]))
        arrange(c, team, {"op": "many", "id": "1"}, models)
        self.assertEqual((c["leads"], [m.get("leads") for m in team]), ([], [None, None]))

    def test_settings(self):
        path = self.tmp / "config" / "agentos" / "config.toml"
        text = path.read_text().replace("count = 1", 'agent = "opus"\ncount = 3\nothers = ["codex"]\nlead = "openai"')
        path.write_text(text)
        cfg = config.load(self.root)
        c = choose(cfg.orchestrator, cfg.choices())
        self.assertEqual((c["many"], c["leads"][0]["agent"], c["head"]), (3, cfg.find("codex"), self.B))
        for old, new, why in (('lead = "openai"', 'lead = "sonnet"', "one of the orchestrators"), ("count = 3", "count = 6", "count"), ('["codex"]', '["astra", "grok", "gemini", "sonnet", "fable"]', "up to 4")):
            path.write_text(text.replace(old, new))
            with self.assertRaisesRegex(config.ConfigError, why):
                config.load(self.root)

    def test_from_the_terminal(self):
        code, out = self.cli("run", "--yes", "--no-open", "-o", "opus,astra", "--lead", "astra", "build it")
        self.assertEqual(code, 0, out)
        s = Store.peek(next(runs_dir(self.root).glob("*")))
        self.assertEqual((s["orchestrator"], s["leads"][0]["agent"], s["many"], s["head"]), ("opus", "astra", 2, self.B))
        out = self.cli("team")[1]
        self.assertRegex(out, r"orchestrator-2 +Lead orchestrator on astra")
        self.assertRegex(out, r"b-dev .*led by the Screens orchestrator")
        for args, why in ((("--lead", "grok"), "isn't one of the orchestrators"), (("--orchestrators", "7"), "say 1 to 5"), (("-o", "opus,astra,grok", "--orchestrators", "2"), "you named 3")):
            code, out = self.cli("run", "--yes", "--no-open", *args, "x")
            self.assertNotEqual(code, 0)
            self.assertIn(why, out)
        self.assertIn("Name just one", self.cli("check", "-o", "opus,astra")[1])

    def test_the_terminals_edits(self):
        s = {"lead": {"area": "Screens"}, "leads": [new_lead([], "Backend", "astra", "user")], "head": "auto", "team": [{"id": "api"}, {"id": "ui"}]}
        ask = lambda op, *who, **kw: cli.team_edit(s, argparse.Namespace(**{"op": op, "who": who, "model": None, "effort": None, "brief": None, "led_by": "", "part": None, "agents": None, "only": None, **kw}))
        self.assertEqual(ask("lead", "backend"), {"op": "head", "id": self.B})
        self.assertEqual(ask("lead", "none")["id"], "none")
        e = ask("add", "orchestrator", model="grok", part="Data", agents="api, ui", only="astra")
        self.assertEqual((e["kind"], e["area"], e["crew"], e["only"]), (self.A, "Data", ["api", "ui"], ["astra"]))
        self.assertEqual(ask("add", "Tester", led_by="screens,2")["leads"], [self.A, self.B])
        self.assertEqual(ask("remove", "Backend", "orchestrator")["id"], self.B)
        for op, who, kw in (("add", ["Tester"], {"part": "x"}), ("set", ["backend"], {"led_by": "1"}), ("add", ["orchestrator"], {"agents": "nobody"}), ("lead", ["frontend"], {})):
            with self.assertRaises(cli.Fail):
                ask(op, *who, **kw)

    def test_a_saved_team_brings_its_orchestrators(self):
        s = self.go(self.make(many=2))
        p = packs.of_team("Duo", s["team"], s["lead"], "for tests", s)
        self.assertEqual((p["lead"]["area"], p["leads"][0]["area"], p["head"], [m["led_by"] for m in p["team"]]), ("Screens", "Backend", "none", [["Screens"], ["Backend"]]))
        self.assertEqual(packs.parse(packs.dump(p)), p)
        packs.save(p)
        self.replies(plan=[self.split(task("a", "SH: echo 2 > a2.txt"), task("b", "SH: echo 2 > b2.txt"), a=[self.A], b=[self.B])])
        code, out = self.cli("run", "--yes", "--no-open", "--team", "duo", "again")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(list(runs_dir(self.root).glob("*"))), 2)
        s = Store.peek(O.latest_run(self.root))
        self.assertEqual((s["many"], s["head"], s["leads"][0]["area"], [m["leads"] for m in s["team"][:2]]), (2, "none", "Backend", [[self.A], [self.B]]))
        for old, new, why in (('led_by = ["Backend"]', 'led_by = ["Moon"]', "led_by"), ('head = "none"', 'head = "Moon"', "head should"), ('area = "Screens"', 'area = "Backend"', "different names")):
            with self.assertRaisesRegex(packs.PackError, why):
                packs.parse(packs.dump(p).replace(old, new))

    def test_simulated(self):
        with mock.patch.dict(os.environ, {simulate.PACE: "0"}):
            root, orch = Simulated.simulated(self, "3 orchestrators for a todo app")
            orch.s["many"] = 0
            s = self.go(orch)
        self.assertEqual((s["status"], s["error"], len(s["leads"])), ("done", "", 2))
        self.assertEqual((s["head"], {t["lead"] for t in s["tasks"]}), (self.A, {self.B, self.C}))
        self.assertEqual([(m["role"], m.get("gone")) for m in s["team"] if m["role"] == simulate.TESTER], [(simulate.TESTER, None)])  # one asked for that, and as nobody is there the lead one said yes
        self.assertTrue([c for c in s["chat"] if c["text"].startswith("I decided: the ")])
        hits = history.search(runs_dir(root), "parts fit")["hits"]
        self.assertTrue(any("orchestrator" in h.get("from", "") for h in hits))

    def test_names(self):
        s = {"lead": {"area": ""}, "leads": [], "head": "auto"}
        self.assertEqual((leads.called(s, self.A), leads.head(s)), ("orchestrator", self.A))
        x = leads.edit_leads(s, {"op": "add", "area": "Mobile app orchestrator"}, ["opus"])
        y = leads.edit_leads(s, {"op": "add", "area": "mobile App"}, ["opus"])
        z = leads.edit_leads(s, {"op": "add", "model": "opus"}, ["opus"])
        self.assertEqual([leads.called(s, i) for i in leads.everyone(s)], ["lead orchestrator", "Mobile app orchestrator", "mobile App 2 orchestrator", "fourth orchestrator"])
        s["head"] = "none"
        self.assertEqual((leads.called(s, self.A), leads.head(s)), ("first orchestrator", ""))
        find = lambda name: leads.find_lead(s, name)
        self.assertEqual([find(n) for n in ("mobile-app", "Mobile app orchestrator", "4", "fourth", "orchestrator-3", "first", "lead", "nobody", "")],
                         [x["id"], x["id"], z["id"], z["id"], y["id"], self.A, "", "", ""])
        leads.edit_leads(s, {"op": "add"}, ["opus"])
        for bad in ({"op": "add"}, {"op": "change", "id": "orchestrator-7"}, {"op": "change", "id": x["id"], "model": "nope"}, {"op": "change", "id": x["id"], "only": ["nope"]}):
            self.assertRaises(ValueError, leads.edit_leads, s, bad, ["opus"])
        s["head"] = x["id"]
        leads.edit_leads(s, {"op": "remove", "id": x["id"]}, ["opus"])
        self.assertEqual((leads.head(s), leads.new_lead(s["leads"], "", "")["id"]), (self.A, "orchestrator-6"))


class LeadTalkTests(Several):
    """Which of several orchestrators talks to whom, and how you talk to them."""

    def test_they_talk_before_the_work_starts(self):
        self.replies(talk=[{"message": "which port?", "settled": False}, {"message": "8000", "settled": True}],
                     conclude=[{"outcome": "Ports: 8000.", "changes": [{"member": self.B, "what": "listen on 8000"}], "team": [], "tasks": []}])
        s = self.go(self.make())
        self.assertEqual(s["status"], "done", self.texts("warn"))
        talk = s["talks"][0]
        self.assertEqual((talk["members"], talk["by"], [m["from"] for m in talk["messages"]]), ([self.A, self.B], self.A, [self.B, self.A, self.B]))
        self.assertGreater(min(t["spans"][0]["start"] for t in s["tasks"]), talk["messages"][-1]["t"])
        self.assertTrue(all("Ports: 8000." in c["prompt"] for c in self.prompts("Your task:")))
        (told,) = self.prompts("this changes in your part: listen on 8000")
        self.assertIn(f"(id {self.B}", told["prompt"])
        self.assertIn("You lead this part: Backend. the server", self.msgs()[1][2])

    def test_you_talk_to_all_or_to_one(self):
        self.replies(steer=[self.steer(reply="from the first")], **{f"steer-{self.B}": [self.steer(reply="from the backend"), self.steer(reply="")]})
        s = self.go_and(self.make(), ("message", "@backend: how is it?"), ("message", "all of you: hello"), ("message", "@orchestrator: and you?"))
        self.assertEqual(s["status"], "done")
        said = [(c["who"], c.get("boss", self.A), c["text"]) for c in s["chat"]]
        self.assertEqual([x for x in said if x[0] == self.A], [(self.A, self.B, "from the backend"), (self.A, self.A, "from the first"), (self.A, self.A, "from the first")])
        self.assertEqual([len(self.prompts("The user has sent you a message", i)) for i in (self.A, self.B)], [2, 2])
        self.assertTrue(any(e.get("tell") == ["reply", "The Backend orchestrator answered"] or e.get("tell") == ("reply", "The Backend orchestrator answered") for e in self.store.events))

    def test_with_a_lead_a_message_goes_to_it_unless_you_say_all(self):
        self.replies(plan=[self.three()])
        s = self.go_and(self.make(), ("message", "faster"), ("message", "@all: hello"))
        self.assertEqual((s["status"], s["head"]), ("done", self.A))
        self.assertEqual([len(self.prompts("The user has sent you a message", i)) for i in (self.A, self.B, self.C)], [2, 1, 1])
        self.assertIn("lead orchestrator", self.prompts("Every task has finished or stopped. The current directory has the combined")[0]["prompt"])
        self.assertIn("- The user: faster", self.prompts("@all", self.B)[0]["prompt"] if self.prompts("@all", self.B) else self.prompts("The user has sent you a message", self.B)[0]["prompt"])

    def test_the_lead_passes_on_what_you_want_and_the_others_do_it(self):
        self.replies(plan=[self.three(work="sleep 3; ")], **{
            f"steer-{self.A}": [self.steer(reply="The backend does it.", tell=[{"to": self.B, "what": "log every login"}], tasks=[{"not": "looked at"}])],
            f"steer-{self.B}": [self.steer(reply="on it", **staffed([task("log", "SH: echo 1 > log.txt", owner="b-dev")], [member("b-dev")]))]})
        s = self.go_and(self.make(), ("message", "I want to see who logs in"))
        self.assertEqual((s["status"], s["tasks"][-1]["id"], s["tasks"][-1]["lead"], s["tasks"][-1]["owner"]), ("done", "log", self.B, "b-dev"), self.texts("warn"))
        (asked,) = self.prompts("The user has sent you a message")
        self.assertFalse({"tasks", "team", "assign", "cancel"} & {*self.schema(asked)})
        self.assertEqual(self.schema(asked)["tell"]["items"]["properties"]["to"]["enum"], [self.B, self.C])
        self.assertIn("# Message from the lead orchestrator\nlog every login", self.prompts("log every login", self.B)[0]["prompt"])
        self.assertEqual([m for m in self.msgs() if "log every login" in m[2] or m[2] == "on it"], [(self.A, [self.B], "log every login"), (self.B, [self.A], "on it")])
        self.assertEqual([(c["who"], c["text"]) for c in s["chat"]], [("you", "I want to see who logs in"), (self.A, "The backend does it.")])
        self.assertIn("Later request from the user: I want to see who logs in", s["goal"])

    def test_the_others_talk_to_each_other_through_the_lead(self):
        self.replies(plan=[self.three()], **{
            f"review-{self.B}": [{**OK, "tell": [{"to": self.A, "what": "the route is /v2"}]}],
            f"steer-{self.A}": [self.steer(reply="passed on", tell=[{"to": self.C, "what": "call /v2"}])], f"steer-{self.C}": [self.steer(reply="we call /v2", tell=[{"to": self.A, "what": "round and round"}])]})
        s = self.go(self.make())
        self.assertEqual((s["status"], s["chat"]), ("done", []), self.texts("warn"))
        (review,) = self.prompts("reviewing one agent's work", self.B)
        self.assertEqual(self.schema(review)["tell"]["items"]["properties"]["to"]["enum"], [self.A])
        self.assertIn("You talk to that one, not to the others.", review["prompt"])
        said = [m for m in self.msgs() if "/v2" in m[2] or "passed on" in m[2] or "round" in m[2]]
        self.assertEqual(said, [(self.B, [self.A], "the route is /v2"), (self.A, [self.C], "call /v2"), (self.A, [self.B], "passed on"), (self.C, [self.A], "we call /v2"),
                                (self.A, [self.B], "The App orchestrator says: we call /v2")])

    def test_what_is_for_someone_out_of_reach_goes_to_the_lead(self):
        orch = self.make(many=3, leads=[new_lead([], "Backend", "opus", "user"), new_lead([{"id": self.B}], "App", "grok", "user")], head=self.A)
        self.assertEqual((orch.reach(self.B), orch.reach(self.A)), ([self.A], [self.B, self.C]))
        with mock.patch.object(orch, "aside", lambda work: work.close()):
            orch.tell(self.B, [{"to": self.C, "what": "use /v2"}, {"to": self.B, "what": "me"}, {"to": "nobody", "what": "x"}, {"to": self.A, "what": " "}])
            self.assertEqual(self.msgs(), [(self.B, [self.A], "For the App orchestrator: use /v2")])
            orch.connect([self.C, self.B])
            self.assertEqual((orch.s["lines"], orch.reach(self.B), orch.reach(self.C)), ([[self.B, self.C]], [self.A, self.C], [self.A, self.B]))
            orch.tell(self.B, [{"to": self.C, "what": "use /v3"}])
            self.assertEqual(self.msgs()[-1], (self.B, [self.C], "use /v3"))
            orch.connect([self.B, self.C], False)
            self.assertEqual((orch.s["lines"], orch.reach(self.B)), ([], [self.A]))
        for ids, why in (([self.A, self.B], "all of them directly"), ([self.B], "name two"), ([self.B, "x"], "name two")):
            with self.assertRaisesRegex(ValueError, why):
                orch.connect(ids)
        orch.put_ahead("none")
        self.assertEqual(orch.reach(self.B), [self.A, self.C])
        with self.assertRaisesRegex(ValueError, "directly anyway"):
            orch.connect([self.B, self.C])

    def test_a_direct_line_from_the_plan_or_from_you(self):
        self.replies(plan=[self.three(lines=[{"who": [self.B, self.C], "open": True}, {"who": ["who", self.B], "open": True}])], **{f"review-{self.B}": [{**OK, "tell": [{"to": self.C, "what": "the route is /v2"}]}]})
        s = self.go_and(self.make(), {"op": "line", "ids": [self.B, self.C], "on": False}, {"op": "line", "ids": [self.C, self.B]}, {"op": "line", "ids": [self.A, self.B]}, {"op": "line"})
        self.assertEqual((s["status"], s["lines"]), ("done", [[self.B, self.C]]), self.texts("warn"))
        self.assertIn((self.B, [self.C], "the route is /v2"), self.msgs())
        (review,) = self.prompts("reviewing one agent's work", self.B)
        self.assertEqual(self.schema(review)["tell"]["items"]["properties"]["to"]["enum"], [self.A, self.C])
        self.assertIn("You talk to that one and directly to the App orchestrator, not to the others.", review["prompt"])
        self.assertIn("except for the Backend orchestrator and the App orchestrator, who have a line of their own", self.prompts("Every task has finished or stopped. The current directory has the combined")[0]["prompt"])
        self.assertEqual([t for t in self.texts() if "directly" in t or "again" in t], ["the lead orchestrator let the Backend orchestrator and the App orchestrator talk to each other directly from now on",
                         "you had the Backend orchestrator and the App orchestrator talk through the lead orchestrator again", "you let the App orchestrator and the Backend orchestrator talk to each other directly from now on"])
        self.assertEqual(sum("wasn't changed" in t for t in self.texts("warn")), 2)

    def test_before_the_work_starts_each_talks_to_the_lead_only(self):
        self.replies(plan=[self.three(work="")], **{f"talk-{self.A}": [{"message": "8000 for both", "settled": True}], f"talk-{self.B}": [{"message": "which port?", "settled": False}],
                                                   f"talk-{self.C}": [{"message": "I need a login", "settled": False}]},
                     conclude=[{"outcome": "Ports: 8000.", "changes": [{"member": self.B, "what": "listen on 8000"}]}])
        s = self.go(self.make())
        self.assertEqual(s["status"], "done", self.texts("warn"))
        talk = s["talks"][0]
        self.assertEqual([(m["from"], m["to"]) for m in talk["messages"]], [(self.B, [self.A]), (self.C, [self.A]), (self.A, [self.B, self.C])])
        self.assertIn((self.B, [self.A], "which port?"), self.msgs())
        turns = self.prompts("in a conversation.")
        self.assertEqual(len(turns), 3)
        self.assertIn("which port?", turns[2]["prompt"])
        self.assertIn("haven't heard each other", turns[2]["prompt"])
        self.assertFalse(any("which port?" in c["prompt"] for c in self.prompts("in a conversation.", self.C)))
        (told,) = self.prompts("this changes in your part: listen on 8000")
        self.assertIn("# Message from the lead orchestrator", told["prompt"])
        self.assertNotIn("tasks", self.schema(self.prompts("What they had to settle")[0]))

    def test_the_lead_has_an_orchestrator_call_its_agents_together(self):
        p = self.split(*(task(i, f"SH: sleep 3; echo 1 > {i}.txt") for i in "bcd"), leads=[self.one(model="opus"), self.one(self.C, "App", "grok")], head=self.A, own="", b=[self.B], c=[self.B], d=[self.C])
        on = [{"member": f"{i}-dev", "what": f"use 8000\nSH: echo 1 > {i}.txt"} for i in "bc"]
        self.replies(plan=[p], **{f"steer-{self.A}": [self.steer(talks=[{"members": ["b-dev", "c-dev"], "topic": "Which port?"}])], f"conclude-{self.B}": [{"outcome": "Ports: 8000.", "changes": on, "team": [], "tasks": []}]})
        s = self.go_and(self.make(), ("message", "have them agree on a port"))
        talk = s["talks"][1]
        self.assertEqual((s["status"], talk["by"], talk["members"]), ("done", self.B, ["b-dev", "c-dev"]), self.texts("warn"))
        self.assertIn((self.A, [self.B]), [(m[0], m[1]) for m in self.msgs() if "Which port?" in m[2]])
        self.assertIn((self.B, ["b-dev", "c-dev"], "Which port?"), self.msgs())
        self.assertFalse([m for m in self.msgs() if m[0] == self.A and "b-dev" in m[1]])

    def test_agents_of_different_orchestrators_hear_it_from_their_own(self):
        p = self.three(work="")
        p["talks"] = [{"members": ["b-dev", "c-dev"], "topic": "Which port?"}]
        self.replies(plan=[p], conclude=[{"outcome": "Ports: 8000.", "changes": [{"member": "c-dev", "what": "call 8000"}]}])
        s = self.go(self.make())
        self.assertEqual(s["status"], "done", self.texts("warn"))
        (talk,) = [t for t in s["talks"] if "b-dev" in t["members"]]
        said = [(e["sender"], e["to"], e["text"]) for e in self.store.events if e["kind"] == "msg" and e["talk"] == talk["id"]]
        self.assertEqual(said[:3], [(self.A, [self.B, self.C], "Which port?"), (self.B, ["b-dev"], "Which port?"), (self.C, ["c-dev"], "Which port?")])
        self.assertEqual(said[-5:], [(self.A, [self.B, self.C], "Ports: 8000."), (self.B, ["b-dev"], "Ports: 8000."), (self.C, ["c-dev"], "Ports: 8000."), (self.A, [self.C], "call 8000"), (self.C, ["c-dev"], "call 8000")])
        self.assertIn(("b-dev", ["c-dev"]), [x[:2] for x in said])
        orch = self.make(many=3, leads=[new_lead([], "Backend", "opus", "user"), new_lead([{"id": self.B}], "App", "grok", "user")], head=self.A)
        orch.s["team"] = [{"id": "x", "role": "X", "leads": [self.B]}, {"id": "y", "role": "Y", "leads": [self.C]}, {"id": "z", "role": "Z", "leads": [self.B, self.C]}]
        for who, to, way in ((self.B, ["x", "y", "z"], [(self.B, ["x", self.A, "z"]), (self.A, [self.C]), (self.C, ["y"])]), (self.A, ["z"], [(self.A, [self.B]), (self.B, ["z"])]),
                             (self.B, [self.B, self.C], [(self.B, [self.A]), (self.A, [self.C])]), ("you", ["x", self.C], [("you", ["x", self.C])])):
            before = len(self.store.events)
            orch.send(who, to, "hello")
            self.assertEqual([(e["sender"], e["to"]) for e in self.store.events[before:]], way)
        orch.s["head"], before = "none", len(self.store.events)
        orch.send(self.B, ["y", self.C], "hello")
        self.assertEqual([(e["sender"], e["to"]) for e in self.store.events[before:]], [(self.B, ["y", self.C])])

    def test_one_tells_another_and_gets_an_answer(self):
        self.replies(**{f"review-{self.B}": [{**OK, "tell": [{"to": self.A, "what": "the route is /v2"}]}]}, steer=[self.steer(reply="noted, thanks", tell=[{"to": self.B, "what": "x"}])])
        s = self.go(self.make())
        self.assertEqual(s["status"], "done")
        self.assertIn((self.B, [self.A], "the route is /v2"), self.msgs())
        self.assertIn((self.A, [self.B], "noted, thanks"), self.msgs())
        (heard,) = self.prompts("# Message from the Backend orchestrator")
        self.assertEqual((heard["prompt"].count("the route is /v2") > 0, s["chat"]), (True, []))


class LeadChangeTests(Several):
    """Several orchestrators: what changes during a run, and how it ends."""

    def test_agents_you_put_under_the_lead_stay_there(self):
        self.replies(plan=[self.three()], **{f"steer-{self.A}": [self.steer(tasks=[], tell=[])]})
        orch = self.make(many=3, head=self.A, leads=[new_lead([], "Backend", "opus", "user"), new_lead([{"id": self.B}], "App", "grok", "user")])
        edit_team(orch.s["team"], {"op": "add", "role": "Scout", "model": "sonnet", "leads": [self.A]}, orch.pickable(), orch.s["leads"])
        p = self.three()
        p["tasks"].append({**p["tasks"][0], "id": "s", "title": "S", "owner": "scout", "prompt": "SH: echo 1 > s.txt", "lead": self.B})
        self.replies(plan=[p])
        s = self.go_and(orch, ("message", "go on"))
        self.assertEqual((s["status"], {m["id"]: m["leads"] for m in s["team"]}["scout"], self.by_id(s)["s"]["lead"]), ("done", [self.A], self.A), self.texts("warn"))
        self.assertIn("led by orchestrator\n", self.calls()[0]["prompt"] + "\n")
        self.assertIn("tasks", self.schema(self.prompts("The user has sent you a message")[0]))
        self.assertIn("Your agents: scout.", self.prompts("reviewing one agent's work", self.A)[0]["prompt"])

    def test_who_leads_can_change_and_change_back(self):
        self.replies(plan=[self.split(task("a", "SH: sleep 2; echo 1 > a.txt"), task("b", "SH: sleep 2; echo 1 > b.txt"), task("c", "SH: sleep 2; echo 1 > c.txt"), a=[self.A], b=[self.B], c=[self.C],
                                      leads=[self.one(model="opus"), self.one(self.C, "App", "grok")])])
        orch = self.make(head="none")
        seen = []
        look = lambda: seen.append(({m["id"]: m["leads"] for m in orch.crew()}, {t["id"]: t["lead"] for t in orch.s["tasks"]}))
        real = orch.put_ahead
        with mock.patch.object(orch, "put_ahead", lambda *a: (real(*a), look())):
            s = self.go_and(orch, {"op": "head", "id": self.A}, {"op": "head", "id": "none"}, {"op": "head", "id": self.B})
        self.assertEqual(s["status"], "done", self.texts("warn"))
        self.assertEqual(seen, [({"a-dev": [self.B], "b-dev": [self.B], "c-dev": [self.C]}, {"a": self.B, "b": self.B, "c": self.C}),
                                ({"a-dev": [self.A], "b-dev": [self.B], "c-dev": [self.C]}, {"a": self.A, "b": self.B, "c": self.C}),
                                ({"a-dev": [self.A], "b-dev": [self.A], "c-dev": [self.C]}, {"a": self.A, "b": self.A, "c": self.C})])
        self.assertTrue(any("b-dev expert is led by the Screens orchestrator now" in t for t in self.texts()), self.texts())

    def test_an_orchestrator_that_joins_by_message_brings_in_its_own_agents(self):
        self.replies(plan=[self.three(work="sleep 3; ")], **{f"steer-{self.A}": [self.steer(reply="there is one for data now", leads=[self.one("orchestrator-9", "Data", "opus")])],
                                                            "steer-orchestrator-4": [self.steer(reply="started", **staffed([task("data", "SH: echo 1 > data.txt", owner="dba")], [member("dba")]))]})
        s = self.go_and(self.make(), ("message", "I want another orchestrator for the data"))
        self.assertEqual((s["status"], s["leads"][-1]["id"], s["tasks"][-1]["id"], s["tasks"][-1]["lead"], s["team"][-1]["leads"]), ("done", "orchestrator-4", "data", "orchestrator-4", ["orchestrator-4"]), self.texts("warn"))
        self.assertIn("You have just joined", self.prompts("You have just joined")[0]["prompt"])

    def test_nobody_changes_the_work_of_others_directly(self):
        slow = self.split(task("a", "SH: sleep 3; echo 1 > a.txt"), task("b", "SH: sleep 3; echo 1 > b.txt"), a=[self.A], b=[self.B])
        self.replies(plan=[slow], steer=[self.steer(cancel=["b"])])
        s = self.go_and(self.make(), ("message", "@first: drop b"), when=lambda s: all(t["spans"] for t in s["tasks"]) and s["tasks"])
        self.assertEqual([t["status"] for t in s["tasks"]], ["done", "done"])
        self.setUp()  # the lead has the other one do it
        self.replies(plan=[self.three(work="sleep 3; ")], **{f"steer-{self.A}": [self.steer(cancel=["b"], tell=[{"to": self.B, "what": "drop b"}])], f"steer-{self.B}": [self.steer(cancel=["b", "c"])]})
        s = self.go_and(self.make(), ("message", "drop b"), when=lambda s: all(t["spans"] for t in s["tasks"]) and s["tasks"])
        self.assertEqual([t["status"] for t in s["tasks"]], ["cancelled", "done"])

    def test_adding_changing_and_removing_during_a_run(self):
        busy = [task(i, f"SH: sleep 2; echo 1 > {i}.txt", owner=f"{i[0]}-dev") for i in ("a1", "a2", "b1", "b2")]
        self.replies(plan=[{**plan(*busy, team=[member("a-dev"), member("b-dev")])}], steer=[
            self.steer(leads=[self.one(self.B, "Data", "")], led=[{"member": "b-dev", "leads": [self.B]}]), self.steer()])
        orch = self.make(many=1)
        s = self.go_and(orch, {"op": "add", "kind": "orchestrator", "model": "astra", "area": "", "effort": "high"})
        x = s["leads"][0]
        self.assertEqual((s["status"], x["area"], x["agent"], x["effort"], s["many"]), ("done", "Data", "astra", "high", 2), self.texts("warn"))
        self.assertEqual([m.get("leads") for m in s["team"]], [[self.A], [self.B]])
        self.assertIn("I added another orchestrator", self.prompts("I added another")[0]["prompt"])

    def test_a_removed_ones_work_goes_on(self):
        s = self.go_and(self.make(), {"op": "change", "id": self.B, "model": "grok"}, {"op": "remove", "id": self.B}, {"op": "remove", "id": self.A})
        self.assertEqual((s["status"], s["leads"][0]["gone"], s["many"]), ("done", True, 1), self.texts("warn"))
        self.assertFalse(any("lead" in t for t in s["tasks"]) or any("leads" in m for m in s["team"]))
        self.assertTrue(any("the team needs an orchestrator" in t for t in self.texts("warn")))

    def test_sharing_an_agent_and_choosing_the_lead_by_hand(self):
        s = self.go_and(self.make(), {"op": "head", "id": self.B}, {"op": "change", "id": "a-dev", "leads": [self.A, self.B]}, {"op": "change", "id": "b-dev", "leads": [self.B]}, {"op": "change", "id": self.B, "only": ["grok"]},
                        {"op": "head", "id": "orchestrator-9"}, {"op": "change", "id": "a-dev", "leads": ["who"]})
        self.assertEqual((s["status"], s["team"][0]["leads"], s["head"], s["leads"][0]["only"], s["team"][1]["agent"]), ("done", [self.A, self.B], self.B, ["grok"], "grok"), self.texts("warn"))
        self.assertIn("a-dev expert is shared by the Screens orchestrator and the lead orchestrator now", self.texts())
        self.assertEqual(sum("wasn't changed" in t for t in self.texts("warn")), 2)

    def test_a_task_stays_with_the_agents_of_its_orchestrator(self):
        p = self.split(task("a", "SH: echo 1 > a.txt"), task("b", "SH: echo no > b.txt", verify="grep yes b.txt"), a=[self.A], b=[self.B])
        self.replies(plan=[p], handover=[{"finished": False, "owner": "a-dev", "model": "grok", "advice": "SH: echo yes > b.txt", "role": "", "brief": ""}])
        s = self.go(self.make(max_revisions=0))
        self.assertEqual((s["status"], s["tasks"][1]["owner"], s["tasks"][1]["lead"]), ("done", "b-dev", self.B))
        (asked,) = self.prompts("One task keeps failing")
        self.assertIn(f"(id {self.B}", asked["prompt"])

    def test_a_rate_limited_one_is_replaced_by_another_model(self):
        (self.fake / "codex.fail").write_text("You've hit your usage limit")
        s = self.go(self.make())
        self.assertEqual((s["status"], s["leads"][0]["agent"]), ("done", "astra"))
        self.assertNotIn(s["leads"][0]["on"], ("", "astra"))

    def test_the_lead_says_what_is_missing_and_the_others_add_it(self):
        self.replies(plan=[self.three(work="")], final=[{**DONE, "done": False, "tell": [{"to": self.B, "what": "there is no log"}, {"to": self.B, "what": "nor a port"}]}, {**DONE, "tell": []}],
                     **{f"steer-{self.B}": [self.steer(reply="added", **staffed([task("log", "SH: echo 1 > log.txt", owner="b-dev")], [member("b-dev")]))]})
        s = self.go(self.make())
        self.assertEqual((s["status"], s["round"], s["tasks"][-1]["id"], s["tasks"][-1]["lead"]), ("done", 1, "log", self.B), self.texts("warn"))
        (asked,) = self.prompts("the project isn't done without this")
        self.assertIn("there is no log\n\nnor a port", asked["prompt"])
        (self.fake / "plan.0").unlink()
        self.replies(plan=[self.split(task("d", "SH: echo 2 > d.txt"), task("e", "SH: echo 2 > e.txt"), leads=[self.one(model="opus"), self.one(self.C, "App", "grok")], head=self.A, d=[self.B], e=[self.C])],
                     final=[{**DONE, "done": False, "tell": [{"to": self.C, "what": "it is ugly"}]}], **{f"steer-{self.B}": [self.steer()]})
        s = self.go(self.make())
        self.assertEqual((s["status"], s["landed"], s["round"]), ("partial", "", 1))
        self.assertIn("nobody could do anything about it", s["result"])

    def test_equals_land_only_when_all_are_ready(self):
        more = self.steer(reply="on it", **staffed([task("c", "SH: echo 1 > c.txt", owner="b-dev")], [member("b-dev")]))
        self.replies(part=[{"ready": False, "says": "c is missing"}, {"ready": True, "says": "now it is"}], **{f"steer-{self.B}": [more]})
        s = self.go(self.make())
        self.assertEqual((s["status"], s["round"], s["tasks"][-1]["id"], s["tasks"][-1]["lead"]), ("done", 1, "c", self.B), self.texts("warn"))
        self.assertTrue((self.root / "c.txt").exists())
        self.assertEqual(len(self.prompts("Every task has finished or stopped. The current directory has the combined")), 1)

    def test_equals_do_not_land_against_one_who_is_not_ready(self):
        self.replies(part=[{"ready": False, "says": "it leaks"}])
        s = self.go(self.make())
        self.assertEqual((s["status"], s["landed"]), ("partial", ""))
        self.assertIn("the Backend orchestrator says: it leaks", s["result"])


class Hiring(Several):
    """Runs in which an orchestrator that doesn't lead the others needs another agent."""

    def setUp(self):
        super().setUp()
        self.replies(plan=[self.three()], permit=[{"add": True, "why": "It pays off"}], **{f"steer-{self.B}": [self.extra(), self.steer(reply="fine")]})

    def extra(self, why="Nobody here knows databases", deps=(), assign=(), **kw):
        return self.steer(team=[{**member("db", "grok"), "role": "Database engineer", "why": why, "user_asked": False, **kw}], assign=[*assign],
                          tasks=[{k: v for k, v in task("tables", "SH: echo 1 > tables.txt", owner="db", deps=deps).items() if k != "_model"}])

    def heard(self, text, who=""):
        """What an orchestrator was told that had this message in it."""
        return [c for c in self.prompts("# Message from", who) if text in c["prompt"].split("# Message from")[1]]

    def asks(self, orch, then=lambda orch: None, first=("message", "@backend: is the database covered?"), until=lambda s: hiring.requests(s)):
        """Have the backend orchestrator ask for an agent, and do something once it has."""
        async def run():
            job = asyncio.create_task(orch.execute())
            while not any(t["spans"] for t in orch.s["tasks"]):
                if orch.s["status"] == "approval":
                    orch.submit("approve")
                await asyncio.sleep(0.02)
            orch.submit(*first)
            while not until(orch.s) and not job.done():
                await asyncio.sleep(0.01)
            if after := then(orch):
                await after
            await within(job, 40)
        asyncio.run(run())
        return orch.s

    def answers(self, ok, **kw):
        def then(orch):
            (a,) = hiring.requests(orch.s)
            self.seen = json.loads(json.dumps({"ask": a, "team": orch.s["team"], "tasks": orch.s["tasks"], "crew": [m["id"] for m in orch.crew()]}))
            orch.submit("answer", json.dumps({"id": a["id"], "ok": ok, **kw}))
        return then


class HiringTests(Hiring):
    """It asks, and you say yes or no."""

    def test_you_say_yes(self):
        s = self.asks(self.make(auto=False), self.answers(True))
        self.assertEqual((s["status"], s["error"], s["asks"]), ("done", "", []), self.texts("warn"))
        a, before = self.seen["ask"], self.seen["team"][-1]
        self.assertEqual((a["boss"], a["why"], a["takes"], a["then"], a["turn"]), (self.B, "Nobody here knows databases", [], self.A, ""))
        self.assertAlmostEqual(a["until"] - a["t"], 120, delta=2)
        self.assertEqual(a["minutes"], 2)  # a window draws how much of that is left
        self.assertEqual((before["gone"], before["asked"], before["leads"], self.seen["crew"]), (True, "open", [self.B], ["b-dev", "c-dev"]))
        m, t = s["team"][-1], s["tasks"][-1]
        self.assertEqual((m["id"], m.get("gone"), m.get("asked"), m["leads"], m["agent"]), ("db", None, None, [self.B], "grok"))
        self.assertEqual((t["owner"], t["lead"], t["status"], t["agent"]), ("db", self.B, "done", "grok"))
        self.assertGreater(t["spans"][0]["start"], a["t"])
        self.assertTrue((self.root / "tables.txt").exists())
        self.assertIn("you added Database engineer, on grok, which the Backend orchestrator asked for", self.texts())
        (e,) = [e for e in self.store.events if e["kind"] == "ask"]
        self.assertEqual((e["text"], e["tell"], e["wait"], e["then"], e["boss"]), ("The Backend orchestrator asks for another agent. Database engineer, on grok. Nobody here knows databases",
                         ("needs", "The Backend orchestrator asks for another agent"), 2, "lead orchestrator", self.B))
        self.assertEqual(notices.news([e]), ("The Backend orchestrator asks for another agent", "2 minutes to answer. Database engineer, on grok. Nobody here knows databases"))
        self.assertFalse(self.prompts("asks for a Database engineer"))  # nobody else had to decide
        (asked,) = self.heard("is the database covered?", self.B)
        self.assertIn("You can't add an agent by yourself, but you can ask for one", asked["prompt"])
        self.assertIn("if they haven't after 2 minutes, the lead orchestrator does", asked["prompt"])
        self.assertLessEqual({"why", "user_asked"}, {*self.schema(asked)["team"]["items"]["properties"]})

    def test_you_say_no_and_why(self):
        self.replies(**{f"steer-{self.B}": [self.extra(), self.steer(reply="sure"), self.extra(why="Again")]})
        s = self.asks(self.make(auto=False), self.answers(False, text="We use a file"))
        self.assertEqual((s["status"], self.crew(s), s["tasks"][-1]["owner"], s["tasks"][-1]["lead"]), ("done", ["b-dev", "c-dev"], "b-dev", self.B), self.texts("warn"))
        self.assertTrue((self.root / "tables.txt").exists())  # the work gets done all the same
        self.assertIn("you said no to the Database engineer that the Backend orchestrator asked for: We use a file. The work goes to b-dev expert", self.texts())
        self.assertIn(("you", [self.B], "We use a file"), self.msgs())
        (told,) = self.heard("You asked for another agent, the Database engineer. I said no, and this: We use a file", self.B)
        self.assertIn("the answer was no, so don't ask for them again: Database engineer (We use a file)", told["prompt"])

    def test_nobody_is_asked_twice_for_the_same(self):
        self.replies(**{f"steer-{self.B}": [self.extra(), {**self.extra(why="Again"), "tasks": [{k: v for k, v in task("more", "SH: echo 1 > more.txt", owner="db").items() if k != "_model"}]}]})

        def no(orch):
            self.answers(False)(orch)
            orch.submit("message", "@backend: and now?")
        s = self.asks(self.make(auto=False), no)
        self.assertEqual((s["status"], len(self.texts("ask")), self.crew(s)), ("done", 1, ["b-dev", "c-dev"]))
        self.assertEqual({t["id"]: t["owner"] for t in s["tasks"]}, {"b": "b-dev", "c": "c-dev", "tables": "b-dev", "more": "b-dev"})

    def test_an_agent_you_asked_for_yourself_joins_right_away(self):
        self.replies(**{f"steer-{self.B}": [self.extra(user_asked=True)]})
        s = self.asks(self.make(auto=False), first=("message", "@backend: get someone for the database"), until=lambda s: len(s["team"]) > 2)
        self.assertEqual((s["status"], self.crew(s), self.texts("ask")), ("done", ["b-dev", "c-dev", "db"], []))

    def test_what_a_teammate_wants_is_up_to_you(self):
        self.replies(**{f"steer-{self.B}": [self.extra(user_asked=True)]})
        s = self.asks(self.make(auto=False), self.answers(True), first=("message", "@backend: get someone for the database", "Maya"))
        self.assertEqual((s["status"], len(self.texts("ask")), self.crew(s)), ("done", 1, ["b-dev", "c-dev", "db"]))
        self.assertNotIn("user_asked", self.schema(self.heard("get someone for the database", self.B)[0])["team"]["items"]["properties"])

    def test_you_can_answer_in_the_chat(self):
        orch = self.make(auto=False)

        def yes(orch):
            (a,) = hiring.requests(orch.s)
            self.replies(steer=[{**self.steer(reply="It is coming"), "requests": [{"id": a["id"], "add": True}]}])
            orch.submit("message", "yes, get the database engineer")
        s = self.asks(orch, yes)
        self.assertEqual((s["status"], self.crew(s)), ("done", ["b-dev", "c-dev", "db"]))
        (told,) = self.heard("yes, get the database engineer")
        self.assertIn("the Backend orchestrator asks for another agent, a Database engineer, on grok. Nobody here knows databases", told["prompt"])

    def test_you_can_put_it_on_another_model(self):
        s = self.asks(self.make(auto=False), self.answers(True, model="sonnet", effort="max"))
        self.assertEqual((s["status"], s["team"][-1]["agent"], s["tasks"][-1]["agent"]), ("done", "sonnet", "sonnet"))
        (work,) = [c["args"] for c in self.calls() if "tables.txt" in c["prompt"] and c["cwd"].endswith(os.sep + "tables") and "--json-schema" not in c["args"]]
        self.assertEqual(work[work.index("--effort") + 1], "max")
        self.assertIn("you added Database engineer, on sonnet at max effort, which the Backend orchestrator asked for", self.texts())

    def test_waiting_work_goes_along(self):
        """It wants the new agent to take over a task that nobody has started yet. Until you say yes, it stays where it is."""
        p = self.split(task("b", "SH: sleep 2.5; echo 1 > b.txt"), task("later", "SH: echo 1 > later.txt", owner="b-dev"), task("c", "SH: echo 1 > c.txt"), leads=[self.one(model="opus"), self.one(self.C, "App", "grok")], head=self.A, own="")
        p["team"] = [{**member("b-dev"), "leads": [self.B]}, {**member("c-dev"), "leads": [self.C]}]
        for t in p["tasks"]:
            t["lead"] = self.C if t["id"] == "c" else self.B
        self.replies(plan=[p], **{f"steer-{self.B}": [{**self.extra(), "tasks": [], "assign": [{"task": "later", "owner": "db"}]}]})
        s = self.asks(self.make(auto=False), self.answers(True))
        self.assertEqual((self.seen["ask"]["takes"], [t["owner"] for t in self.seen["tasks"]]), (["later"], ["b-dev", "b-dev", "c-dev"]))
        self.assertEqual((s["status"], [t["owner"] for t in s["tasks"]]), ("done", ["b-dev", "db", "c-dev"]))

    def test_a_question_without_a_point_goes_away(self):
        self.replies(**{f"steer-{self.B}": [self.extra(), {**self.steer(cancel=["tables"], reply="dropped"), "requests": []}]})
        s = self.asks(self.make(auto=False), lambda orch: orch.submit("message", "@backend: forget the database"))
        self.assertEqual((s["status"], s["asks"], s["team"][-1]["asked"], s["tasks"][-1]["status"]), ("done", [], "dropped", "cancelled"))
        self.assertIn("nobody has to decide about the Database engineer any more, because there is nothing left for it to do", self.texts())

    def test_two_at_once(self):
        two = self.extra()
        two["team"].append({**member("paint", "grok"), "role": "Painter", "why": "", "user_asked": False})
        two["tasks"].append({k: v for k, v in task("look", "SH: echo 1 > look.txt", owner="paint").items() if k != "_model"})
        self.replies(**{f"steer-{self.B}": [two, self.steer()]})

        def answer(orch):
            a, b = [a["id"] for a in hiring.requests(orch.s)]
            for i, ok in ((b, False), (a, True), (b, True)):  # the last one is too late
                orch.submit("answer", json.dumps({"id": i, "ok": ok}))
        s = self.asks(self.make(auto=False), answer)
        self.assertEqual((s["status"], self.crew(s), {t["id"]: t["owner"] for t in s["tasks"]}), ("done", ["b-dev", "c-dev", "db"], {"b": "b-dev", "c": "c-dev", "tables": "db", "look": "b-dev"}))
        self.assertIn("The Backend orchestrator asks for another agent. Painter, on grok", self.texts("ask"))

    def test_after_a_conversation_too(self):
        """Two of its own agents have talked something over, and find that somebody is missing."""
        p = self.split(task("b", "SH: sleep 1.5; echo 1 > b.txt"), task("b2", "SH: sleep 1.5; echo 1 > b2.txt"), task("c", "SH: echo 1 > c.txt"), leads=[self.one(model="opus"), self.one(self.C, "App", "grok")], head=self.A, own="",
                       b=[self.B], b2=[self.B], c=[self.C])
        found, on = self.extra(), [{"member": f"{i}-dev", "what": f"write it\nSH: echo 1 > {i}.txt"} for i in ("b", "b2")]
        self.replies(plan=[p], **{f"steer-{self.B}": [self.steer(talks=[{"topic": "who stores it?", "members": ["b-dev", "b2-dev"], "wait": False}]), self.steer()],
                                  f"conclude-{self.B}": [{"outcome": "Nobody can.", "changes": on, "team": found["team"], "tasks": found["tasks"], "tell": []}]})
        s = self.asks(self.make(auto=False), self.answers(True), first=("message", "@backend: who stores it?"))
        self.assertEqual((s["status"], self.seen["ask"]["boss"], self.crew(s)), ("done", self.B, ["b-dev", "b2-dev", "c-dev", "db"]), self.texts("warn"))
        self.assertEqual([t["status"] for t in s["tasks"]], ["done"] * 4)

    def test_after_a_conversation_before_anything_is_merged(self):
        """Tasks for those who are there are left out then, because they still change their own work. The one for whoever is missing isn't."""
        asked = self.tmp / "asked"
        waits = f"SH: until [ -e '{asked.as_posix()}' ]; do sleep 0.1; done; echo 1 > "
        p = self.split(task("b", waits + "b.txt"), task("b2", waits + "b2.txt"), task("c", "SH: echo 1 > c.txt", deps=["b"]), leads=[self.one(model="opus"), self.one(self.C, "App", "grok")], head=self.A, own="", b=[self.B], b2=[self.B], c=[self.C])
        found, on = self.extra(), [{"member": f"{i}-dev", "what": f"write it\nSH: echo 1 > {i}.txt"} for i in ("b", "b2")]
        again = {k: v for k, v in task("b-again", "SH: echo 2 > b.txt", owner="b-dev").items() if k != "_model"}
        self.replies(plan=[p], **{f"steer-{self.B}": [self.steer(talks=[{"topic": "who stores it?", "members": ["b-dev", "b2-dev"], "wait": False}]), self.steer()],
                                  f"conclude-{self.B}": [{"outcome": "Nobody can.", "changes": on, "team": found["team"], "tasks": [again, {**found["tasks"][0], "depends_on": ["b-again"]}], "tell": []}]})

        def then(orch):
            asked.touch()
            return self.answers(True)(orch)
        s = self.asks(self.make(auto=False), then, first=("message", "@backend: who stores it?"))
        self.assertNotIn("done", [t["status"] for t in self.seen["tasks"]])
        self.assertEqual((s["status"], self.crew(s), [(t["id"], t["owner"], t["status"]) for t in s["tasks"]]), ("done", ["b-dev", "b2-dev", "c-dev", "db"], [
            ("b", "b-dev", "done"), ("b2", "b2-dev", "done"), ("c", "c-dev", "done"), ("tables", "db", "done")]), self.texts("warn"))

    def started(self, stdin):
        """`agentos run` as a program of its own. Its agents go on once there is a file `go`. Returns what it prints, and a way to wait for something."""
        self.replies(plan=[self.three(work="while [ ! -f $FAKE/go ]; do sleep 0.1; done; ")])
        p = subprocess.Popen([sys.executable, "-u", "-m", "agentos", "run", "--no-open", "-o", "sonnet,opus,grok", "--lead", "sonnet", "build it"], cwd=self.root,
                             stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        out = []
        threading.Thread(target=lambda: out.extend(p.stdout), daemon=True).start()

        def wait(ready):
            for _ in range(300):
                if (path := O.latest_run(self.root)) and ready(s := Store.peek(path)):
                    return s
                time.sleep(0.1)
            self.fail("".join(out))
        wait(lambda s: s["status"] == "approval")
        return out, wait

    @unittest.skipIf(system.WINDOWS, "needs a pseudo terminal")
    def test_from_the_runs_own_terminal(self):
        import pty
        mine, its = pty.openpty()
        self.addCleanup(os.close, mine)
        self.addCleanup(os.close, its)
        two = self.extra()
        two["team"].append({**member("paint", "grok"), "role": "Painter", "why": "", "user_asked": False})
        two["tasks"].append({k: v for k, v in task("look", "SH: echo 1 > look.txt", owner="paint").items() if k != "_model"})
        self.replies(**{f"steer-{self.B}": [two, self.steer()]})
        out, wait = self.started(its)
        say = lambda text: os.write(mine, text.encode() + b"\n")
        say("y")
        wait(lambda s: any(t["spans"] for t in s["tasks"]))
        say("@backend: is the database covered?")
        wait(lambda s: len(hiring.requests(s)) == 2)
        say("yes")  # to which?
        wait(lambda s: "There are 2 open questions" in "".join(out))
        self.assertRegex("".join(out), r"like this: yes db\n +db +add the Database engineer that the Backend orchestrator asks for\?\n +paint +add the Painter that")
        self.assertEqual(len(hiring.requests(wait(lambda s: True))), 2)
        say("no paint")
        wait(lambda s: len(hiring.requests(s)) == 1)
        say("yes")
        s = wait(lambda s: not s["asks"])
        self.assertEqual([(m["id"], m.get("asked")) for m in s["team"][2:]], [("db", None), ("paint", "no")])
        (self.fake / "go").touch()
        s = wait(lambda s: s["ended"])
        self.assertEqual((s["status"], self.crew(s)), ("done", ["b-dev", "c-dev", "db"]), "".join(out))

    def test_which_question_a_yes_is_for(self):
        s = {"asks": [{"id": "1", "task": "db"}, {"id": "2", "kind": hiring.AGENT, "member": "DB-2", "boss": self.B}, {"id": "3", "task": "please"}], "head": self.A, "lead": {},
             "leads": [new_lead([], "Backend", "opus", "user")], "tasks": [{"id": "db", "title": "Tables"}, {"id": "please", "title": "Manners"}], "team": [{"id": "DB-2", "role": "Expert"}]}
        meant = lambda line: "".join(a["id"] for a in cli.questions(s, line))
        self.assertEqual([meant(x) for x in ("yes", "n", "yes db", "NO db-2", "y please", "yes thanks", "yesterday", "", "db")], ["123", "123", "1", "2", "3", "", "", "", ""])
        self.assertRegex(cli.which_one(s, s["asks"]), r"^There are 3 open questions\. Say which one you mean, like this: yes db\n +db +merge Tables\?\n +DB-2 +add the Expert that the Backend orchestrator asks for\?\n +please +merge Manners\?$")
        self.assertEqual(cli.questions({}, "yes"), [])

    def test_from_another_terminal(self):
        out, wait = self.started(subprocess.DEVNULL)
        subprocess.run([sys.executable, "-c", "from agentos import cli; cli.cmd_send('approve')"], cwd=self.root, check=True, capture_output=True)
        wait(lambda s: any(t["spans"] for t in s["tasks"]))
        code, said = self.cli("team", "approve")
        self.assertEqual((code, "nobody is asking for another agent right now" in said), (1, True), said)
        self.assertEqual(self.cli("say", "--to", "backend", "is the database covered?")[1].strip(), "sent")
        wait(hiring.requests)
        for cmd in ("team", "status"):
            self.assertRegex(self.cli(cmd)[1], r"\ndb +Database engineer on grok, for the Backend orchestrator  Nobody here knows databases\. The lead orchestrator decides at \d\d:\d\d:\d\d if nobody has by then\n")
        self.assertIn("say which one: db. For example: agentos team decline db", self.cli("team", "decline", "painter")[1])
        self.assertEqual(self.cli("team", "approve", "db", "only the tables", "-m", "sonnet", "-e", "extra high")[1].strip(), "sent")
        wait(lambda s: not s["asks"])
        self.assertNotIn("Asked for", self.cli("team")[1])
        (self.fake / "go").touch()
        s = wait(lambda s: s["ended"])
        self.assertEqual((s["status"], s["team"][-1]["id"], s["team"][-1]["agent"], self.crew(s)), ("done", "db", "sonnet", ["b-dev", "c-dev", "db"]), "".join(out))
        for says in ("Nobody here knows databases. Type yes or no. If you don't within 2 minutes, the lead orchestrator decides.",
                     "you added Database engineer, on sonnet at extra high effort, which the Backend orchestrator asked for, and said: only the tables"):
            self.assertIn(says, "".join(out))

    def test_what_the_terminal_says(self):
        ev = {"kind": "ask", "text": "Another agent. Why not?", "wait": 2, "then": "lead orchestrator"}
        self.assertEqual([cli.how_to_answer({**ev, **x}) for x in ({}, {"text": "Another agent. Painter, on grok"}, {"wait": None}, {"wait": 0})],
                         [" Type yes or no. If you don't within 2 minutes, the lead orchestrator decides.", ". Type yes or no. If you don't within 2 minutes, the lead orchestrator decides.", " Type yes or no.", ""])
        self.assertEqual(cli.how_to_answer({"kind": "ask", "text": "Two changed it."}), " Type yes or no, or see the changes in the window.")
        self.assertEqual(cli.how_to_answer({"kind": "ask", "text": "The lead orchestrator decides now", "now": "lead orchestrator"}), ". If you're quicker, your yes or no counts.")
        for here in (True, False):  # elsewhere, such as in `agentos watch`, nobody can type an answer
            with contextlib.redirect_stdout(io.StringIO()) as said:
                cli.print_event({"t": 0, "task": "", "agent": "", **ev}, False, here=here)
            self.assertEqual("Type yes or no" in said.getvalue(), here)

    def test_how_long_you_have_is_up_to_you(self):
        path = self.root / ".agentos" / "config.toml"
        path.parent.mkdir(exist_ok=True)
        for text, want in (("5", 5), ("0.5", 0.5), ("0", None)):
            path.write_text(f"[orchestrator]\nanswer_minutes = {text}\n")
            self.assertEqual(self.make(auto=False).patience(), want)
        self.assertEqual(self.make().patience(), 0)
        for text, says in (("-1", "should be from 0 to 1440"), ('"2"', "should be a number")):
            path.write_text(f"[orchestrator]\nanswer_minutes = {text}\n")
            with self.assertRaisesRegex(config.ConfigError, says):
                config.load(self.root)
        self.assertEqual([P.span(n) for n in (0.5, 1, 2, 1.5)], ["30 seconds", "a minute", "2 minutes", "1.5 minutes"])


class StandInTests(Hiring):
    """You haven't answered in time, or nobody leads the others."""

    def test_the_lead_orchestrator_decides_if_you_do_not(self):
        orch = self.make(auto=False)
        orch.cfg.orchestrator["answer_minutes"] = 0.02
        s = self.asks(orch)
        self.assertEqual((s["status"], self.crew(s), s["asks"]), ("done", ["b-dev", "c-dev", "db"], []), self.texts("warn"))
        (asked,) = self.prompts("asks for a Database engineer")
        self.assertIn(f"(id {self.A}", asked["prompt"])
        for part in ("You are the lead orchestrator of a team", "they haven't answered within 1 second,", "Why: Nobody here knows databases", "- Tables (id tables)", "Who it has for that now: b-dev expert, with "):
            self.assertIn(part, asked["prompt"])
        said = s["chat"][-1]
        self.assertEqual((said["who"], said.get("boss", self.A), said["text"]), (self.A, self.A, "You didn't answer within 1 second, so I decided: the Backend orchestrator gets the Database engineer it asked for, on grok. It pays off"))
        self.assertIn((self.A, [self.B], "Yes to the Database engineer. It pays off"), self.msgs())
        first, then = [e for e in self.store.events if e["kind"] == "ask"]
        self.assertEqual((then["text"], then["now"], then["ask"], then["boss"], then["tell"], "wait" in then), ("No answer within 1 second, so the lead orchestrator decides now about the Database engineer", "lead orchestrator",
                         first["ask"], self.A, ("info", "It's up to the lead orchestrator now"), False))
        self.assertLess(then["n"], next(e["n"] for e in self.store.events if "so I decided" in e["text"]))
        self.assertGreaterEqual(then["t"] - first["t"], 1)
        self.assertIsNone(notices.news([then]))  # nothing you have to do

    def test_it_says_once_who_decides_about_several(self):
        two = self.extra()
        two["team"].append({**member("paint", "grok"), "role": "Painter", "why": "", "user_asked": False})
        two["tasks"].append({k: v for k, v in task("look", "SH: echo 1 > look.txt", owner="paint").items() if k != "_model"})
        self.replies(**{f"steer-{self.B}": [two, self.steer()]})
        orch = self.make(auto=False)
        orch.cfg.orchestrator["answer_minutes"] = 0.01
        s = self.asks(orch)
        self.assertEqual((s["status"], self.crew(s), len(self.prompts("asks for a Painter"))), ("done", ["b-dev", "c-dev", "db", "paint"], 1), self.texts("warn"))
        self.assertEqual(self.texts("ask")[2:], ["No answer within 1 second, so the lead orchestrator decides now about the Database engineer and Painter"])

    def test_without_a_limit_it_waits_for_you(self):
        orch = self.make(auto=False)
        orch.cfg.orchestrator["answer_minutes"] = 0

        async def later(orch):
            await asyncio.sleep(1)
            self.answers(True)(orch)
        s = self.asks(orch, later)
        a = self.seen["ask"]
        self.assertEqual((s["status"], self.crew(s), a["minutes"], a["until"], a["turn"]), ("done", ["b-dev", "c-dev", "db"], None, None, ""), self.texts("warn"))
        (e,) = [e for e in self.store.events if e["kind"] == "ask"]
        self.assertEqual((e["wait"], notices.news([e])[1]), (None, "Database engineer, on grok. Nobody here knows databases"))

    def test_the_lead_orchestrator_can_say_no(self):
        self.replies(permit=[{"add": False, "why": "They have time"}])
        s = self.asks(self.make())  # with --yes nobody waits for you
        self.assertEqual((s["status"], self.crew(s), s["tasks"][-1]["owner"]), ("done", ["b-dev", "c-dev"], "b-dev"), self.texts("warn"))
        self.assertEqual(s["chat"][-1]["text"], "I decided: the Backend orchestrator does not get the Database engineer it asked for. They have time. The work goes to b-dev expert")
        self.assertFalse([x for x in self.texts() if "No answer within" in x])
        self.assertIn("nobody is there to answer, so you decide", self.prompts("asks for a Database engineer")[0]["prompt"])
        (e,) = [e for e in self.store.events if e["kind"] == "ask"]
        self.assertEqual((e["wait"], e["tell"][0]), (0, "info"))

    def test_your_answer_counts_while_it_is_being_decided(self):
        orch = self.make(auto=False)
        orch.cfg.orchestrator["answer_minutes"] = 0.001
        gate = threading.Event()
        real = orch.think

        async def think(prompt, schema, *a, **kw):
            if [*schema["required"]] == ["requests"]:
                gate.set()
                await asyncio.sleep(1)
            return await real(prompt, schema, *a, **kw)
        orch.think = think

        async def late(orch):
            while not gate.is_set():
                await asyncio.sleep(0.01)
            self.assertEqual(hiring.requests(orch.s)[0]["turn"], self.A)
            self.answers(False)(orch)
        s = self.asks(orch, late)
        self.assertEqual((s["status"], self.crew(s)), ("done", ["b-dev", "c-dev"]))
        self.assertIn("you said no to the Database engineer that the Backend orchestrator asked for. The work goes to b-dev expert", self.texts())

    def test_if_the_lead_orchestrator_cannot_be_asked_it_is_a_no(self):
        orch = self.make()
        real = orch.think

        async def think(prompt, schema, *a, **kw):
            if [*schema["required"]] == ["requests"]:
                raise faults.RunFailed("no orchestrator could answer")
            return await real(prompt, schema, *a, **kw)
        orch.think = think
        s = self.asks(orch)
        self.assertEqual((s["status"], self.crew(s), s["tasks"][-1]["owner"]), ("done", ["b-dev", "c-dev"], "b-dev"))
        self.assertTrue(any("couldn't decide about another agent, so the answer is no" in x for x in self.texts("warn")))

    def test_equals_have_no_lead_so_another_one_decides(self):
        self.replies(plan=[self.two()])
        s = self.asks(self.make(many=2))
        self.assertEqual((s["status"], self.crew(s)), ("done", ["a-dev", "b-dev", "db"]), self.texts("warn"))
        (asked,) = self.prompts("asks for a Database engineer")
        self.assertIn(f"(id {self.A}", asked["prompt"])
        self.assertIn("You are an orchestrator of a team", asked["prompt"])
        self.assertIn("The Screens orchestrator decides about it", self.heard("is the database covered?", self.B)[0]["prompt"])  # with --yes

    def test_the_first_of_equals_has_to_ask_too(self):
        self.replies(plan=[self.two()], **{f"steer-{self.A}": [self.extra(), self.steer()]})
        s = self.asks(self.make(auto=False, many=2), self.answers(True), first=("message", "@orchestrator: is the database covered?"))
        self.assertEqual((s["status"], self.seen["ask"]["boss"], self.seen["ask"]["then"], s["team"][-1]["leads"]), ("done", self.A, self.B, [self.A]))

    def test_equals_ask_before_the_end_too(self):
        """The one that looks at the whole finds something missing that nobody can do."""
        missing = self.extra()
        self.replies(plan=[self.two()], final=[{**DONE, "done": False, "summary": "no database", "team": missing["team"], "tasks": missing["tasks"], "tell": []}, {**DONE, "tell": []}])
        s = self.asks(self.make(auto=False, many=2), self.answers(True), first=("only", "[]"))
        self.assertEqual((s["status"], self.seen["ask"]["boss"], self.seen["ask"]["then"], self.crew(s), (self.root / "tables.txt").exists()), ("done", self.A, self.B, ["a-dev", "b-dev", "db"], True), self.texts("warn"))


class MeanwhileTests(Hiring):
    """Something else changes until it's decided."""

    def test_taking_the_orchestrator_off_does_not_lose_its_question(self):
        async def off(orch):
            orch.submit("team", json.dumps({"op": "remove", "id": self.B}))
            while hiring.requests(orch.s)[0]["boss"] == self.B:
                await asyncio.sleep(0.02)
            self.answers(True)(orch)
        s = self.asks(self.make(auto=False), off)
        self.assertEqual((s["status"], self.seen["ask"]["boss"], s["team"][-1]["leads"], s["tasks"][-1]["lead"]), ("done", self.C, [self.C], self.C), self.texts("warn"))

    def test_the_question_is_still_there_after_a_break(self):
        orch = self.make(auto=False)

        async def run():
            job = asyncio.create_task(orch.execute())
            while not any(t["spans"] for t in orch.s["tasks"]):
                if orch.s["status"] == "approval":
                    orch.submit("approve")
                await asyncio.sleep(0.02)
            orch.submit("message", "@backend: is the database covered?")
            while not hiring.requests(orch.s):
                await asyncio.sleep(0.01)
            orch.s["asks"][0]["until"] = 1  # it was long ago
            orch.s["asks"][0]["turn"] = self.A
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)
        asyncio.run(run())
        s = Store.peek(self.store.path)
        self.assertEqual((s["status"], len(s["asks"]), s["team"][-1]["asked"]), ("stopped", 1, "open"))
        O.ready_to_resume(s)
        store = Store(self.store.path, s)
        self.stores.append(store)
        again = Orchestrator(self.root, config.load(self.root), store)

        async def on():
            job = asyncio.create_task(again.execute())
            while again.s["status"] != "running" or again.s["asks"][0]["until"] == 1:
                await asyncio.sleep(0.01)
            self.assertAlmostEqual(again.s["asks"][0]["until"], time.time() + 120, delta=5)
            self.assertEqual((again.s["asks"][0]["minutes"], again.s["asks"][0]["turn"]), (2, ""))
            self.answers(True)(again)
            await within(job, 40)
        asyncio.run(on())
        self.assertEqual((s["status"], self.crew(s), [t["status"] for t in s["tasks"]]), ("done", ["b-dev", "c-dev", "db"], ["done"] * 3))

    def test_a_task_that_keeps_failing_waits_for_whoever_is_asked_for(self):
        p = self.three(work="")
        p["tasks"][0].update(prompt="SH: echo bad > b.txt", verify="grep good b.txt")
        self.replies(plan=[p], handover=[{"finished": False, "owner": "b-dev", "model": "grok", "advice": "SH: echo good > b.txt", "role": "Database engineer", "brief": "knows SQL"}])
        s = self.asks(self.make(auto=False, max_revisions=0), self.answers(True), first=("only", "[]"))
        t = s["tasks"][0]
        self.assertEqual((s["status"], t["owner"], t["agent"], [*dict.fromkeys(x["owner"] for x in t["spans"])]), ("done", "database-engineer", "grok", ["b-dev", "database-engineer"]), self.texts("warn"))
        self.assertEqual((self.seen["ask"]["why"], self.seen["tasks"][0]["status"]), ("\"B\" isn't passing, and nobody here has the skill it needs.", "pending"))
        self.assertIn("That is not up to you alone", self.prompts("One task keeps failing")[0]["prompt"])

    def test_after_a_no_someone_else_tries_with_another_model(self):
        p = self.three(work="")
        p["tasks"][0].update(prompt="SH: echo bad > b.txt", verify="grep good b.txt")
        self.replies(plan=[p], handover=[{"finished": False, "owner": "b-dev", "model": "grok", "advice": "SH: echo good > b.txt", "role": "Database engineer", "brief": "knows SQL"}])
        s = self.asks(self.make(auto=False, max_revisions=0), self.answers(False), first=("only", "[]"))
        t = s["tasks"][0]
        self.assertEqual((s["status"], {x["owner"] for x in t["spans"]}, t["spans"][-1]["agent"] != t["spans"][-2]["agent"]), ("done", {"b-dev"}, True), self.texts("warn"))

    def test_when_time_is_up_nobody_has_to_decide(self):
        s = self.asks(self.make(auto=False), lambda orch: orch.s.update(deadline=time.time()))
        self.assertEqual((s["asks"], s["team"][-1]["asked"], s["tasks"][-1]["status"], self.crew(s)), ([], "dropped", "cancelled", ["b-dev", "c-dev"]))

    def test_whoever_leads_by_then_needs_no_yes(self):
        orch = self.make(auto=False)
        orch.cfg.orchestrator["answer_minutes"] = 0.03
        s = self.asks(orch, lambda orch: orch.submit("team", json.dumps({"op": "head", "id": self.B})))
        self.assertEqual((s["status"], s["head"], self.crew(s), self.prompts("asks for a Database engineer")), ("done", self.B, ["b-dev", "c-dev", "db"], []), self.texts("warn"))
        self.assertIn("You didn't answer within 2 seconds, so the Database engineer I asked for joins the team, on grok", [c["text"] for c in s["chat"]])

    def test_the_lead_orchestrator_and_a_single_one_just_add_agents(self):
        self.replies(plan=[plan(task("a", "SH: sleep 1; echo 1 > a.txt"))], steer=[self.extra()])
        s = self.go_and(self.make(many=1), ("message", "is the database covered?"))
        self.assertEqual((s["status"], self.crew(s), self.texts("ask")), ("done", ["a-dev", "db"], []))
        (asked,) = self.heard("is the database covered?")
        self.assertNotIn("You can't add an agent by yourself", asked["prompt"])
        self.assertNotIn("why", self.schema(asked)["team"]["items"]["properties"])


class HandoverTests(Base):
    """A failing task goes back to its agent, or on to another one, until it passes."""
    go_and = EditedTeamTests.go_and

    def test_orchestrator_gives_a_stuck_task_to_someone_else(self):
        self.replies(plan=[plan(task("a", "SH: echo bad > a.txt", "opus"), task("b", "SH: echo 1 > b.txt", "astra"))],
                     tests=[NO_TESTS], handover=[{"finished": False, "owner": "b-dev", "model": "grok", "advice": "SH: echo good > a.txt", "role": "", "brief": ""}])
        p = json.loads((self.fake / "plan.json").read_text())
        p[0]["tasks"][0]["verify"] = "grep good a.txt"
        self.replies(plan=p)
        s = self.go(self.make(max_revisions=1))
        t = s["tasks"][0]
        self.assertEqual((s["status"], t["owner"], t["agent"], t["handovers"]), ("done", "b-dev", "grok", 1))
        built = [c for c in self.calls() if "--json-schema" not in c["args"] and c["cwd"].endswith(os.sep + "a")]
        self.assertEqual(({c["cli"] for c in built[:-1]}, built[-1]["cli"]), ({"claude"}, "grok"))
        self.assertIn("--resume", built[1]["args"])  # the same agent first, with its memory
        self.assertIn("Advice from the orchestrator", built[-1]["prompt"])

    def test_reviewer_names_the_fixer(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt", "opus"), task("b", "SH: echo 1 > b.txt", "astra", deps=["a"]))],
                     review=[*only("A", {"verdict": "revise", "feedback": "SH: echo 2 > a.txt", "decisions": [], "talk_with": [], "fixer": "b-dev"}, OK), OK])
        s = self.go(self.make())
        self.assertEqual((s["status"], s["tasks"][0]["owner"], s["tasks"][0]["agent"]), ("done", "b-dev", "astra"))
        self.assertEqual((self.root / "a.txt").read_text().strip(), "2")

    def test_nothing_left_to_do_is_not_a_failure(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), task("b", "SH: true", deps=["a"]))],
                     steer=[{**STEER, "tasks": [{k: v for k, v in task("a", "SH: echo 1 > a.txt").items() if k != "_model"}]}],
                     handover=[{"finished": True, "owner": "b-dev", "model": "sonnet", "advice": "a has it all", "role": "", "brief": ""}])
        s = self.go_and(self.make(), ("message", "hello"))  # and a repeated task is not done twice
        self.assertEqual((s["status"], [(t["id"], t["status"]) for t in s["tasks"]]), ("done", [("a", "done"), ("b", "done")]))

    def test_it_gives_up_only_after_every_handover(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt", verify="false"))],
                     handover=[{"finished": False, "owner": "a-dev", "model": m, "advice": "try harder", "role": "", "brief": ""} for m in ("astra", "grok")])
        s = self.go(self.make(max_revisions=0, max_handovers=2))
        self.assertEqual((s["status"], s["tasks"][0]["status"]), ("failed", "failed"))
        self.assertEqual([x["agent"] for x in s["tasks"][0]["spans"]], ["sonnet", "astra", "grok"])


class TeamworkTests(Base):
    """Who does what, in which order, and what the team remembers."""
    opinion = {"findings": [{"severity": "blocker", "where": "a.txt:1", "problem": "wrong when empty"}], "summary": "one real bug"}
    report = {"tried": ["opened it"], "problems": [{"severity": "blocker", "what": "the page is blank", "steps": "open a.txt"}], "summary": "doesn't start"}

    def prompts(self, text):
        return [c for c in self.calls() if text in c["prompt"]]

    def test_the_longest_chain_goes_first(self):
        t = lambda i, minutes, deps=(), **kw: new_task(i, i, "p", owner="o", depends_on=list(deps), minutes=minutes, **kw)
        tasks = [t("small", 5), t("base", 10), t("ui", 30, ["base"]), t("api", 5, ["base"]), t("ship", 10, ["ui", "api"]), t("old", 99, status="done")]
        rest, chain = chains(tasks)
        self.assertEqual((chain, rest["base"], rest["small"]), (["base", "ui", "ship"], 50, 5))
        self.assertEqual(chains([]), ({}, []))
        chains([t("x", 5, ["y"]), t("y", 5, ["x"])])  # can't happen, but mustn't hang

    def test_tasks_on_the_longest_chain_start_first(self):
        self.replies(plan=[plan(task("small", "SH: echo 1 > small.txt"), task("base", "SH: echo 1 > base.txt"), task("ui", "SH: echo 1 > ui.txt", deps=["base"]))])
        s = self.go(self.make(max_agents=1))
        self.assertEqual(s["status"], "done")
        started = {i: t["spans"][0]["start"] for i, t in self.by_id(s).items()}
        self.assertLess(started["base"], started["small"])

    def test_someone_idle_takes_waiting_work_that_does_not_clash(self):
        def two(files, n=1):
            p = plan(task("a", f"SH: sleep 2; echo {n} > a.txt"), task("b", f"SH: echo {n} > b.txt"), task("c", f"SH: echo {n} > c.txt", "astra"))
            p["tasks"][1]["owner"] = "a-dev"
            for t, f in zip(p["tasks"], (["a/**"], files, ["c.txt"])):
                t["files"] = f
            return p
        self.replies(plan=[two(["b/**"])])
        s = self.go(self.make())
        self.assertEqual((s["status"], self.by_id(s)["b"]["owner"]), ("done", "c-dev"))
        (self.fake / "plan.0").unlink()
        self.replies(plan=[two(["a/x.txt"], 2)])  # inside what a is working on
        s = self.go(self.make())
        self.assertEqual((s["status"], self.by_id(s)["b"]["owner"]), ("done", "a-dev"))

    def test_overlap(self):
        o = lambda a, b: overlap({"files": a}, {"files": b})
        self.assertEqual([o(["src/ui/**"], ["src/ui/a.js"]), o(["src/ui"], ["src/api"]), o([], ["x"]), o(["./a"], ["a/b"]), o(["**"], ["x"])], [True, False, True, True, True])

    def test_a_task_can_have_its_own_model(self):
        p = plan(task("a", "SH: echo 1 > a.txt"), task("b", "SH: echo 1 > b.txt", deps=["a"]))
        p["tasks"][0]["model"], p["tasks"][1]["model"] = "grok", "nonsense"
        self.replies(plan=[p])
        s = self.go(self.make())
        self.assertEqual([t["agent"] for t in s["tasks"]], ["grok", "sonnet"])
        self.assertGreater(s["tasks"][0]["tokens"], 0)

    def test_a_specialist_is_hired_for_a_stuck_task(self):
        self.replies(plan=[plan(task("a", "SH: echo bad > a.txt", verify="grep good a.txt"))],
                     handover=[{"finished": False, "owner": "a-dev", "model": "astra", "advice": "SH: echo good > a.txt", "role": "Database expert", "brief": "indexes"}])
        s = self.go(self.make(max_revisions=0))
        self.assertEqual((s["status"], s["tasks"][0]["owner"], [m["role"] for m in s["team"]][-1]), ("done", "database-expert", "Database expert"))

    def test_a_second_reviewer_reads_hard_tasks(self):
        p = plan(task("a", "SH: echo 1 > a.txt"), task("b", "SH: echo 1 > b.txt"))
        p["tasks"][0]["difficulty"] = "hard"
        self.replies(plan=[p], opinion=[self.opinion])
        self.assertEqual(self.go(self.make())["status"], "done")
        asked = self.prompts("You are an independent reviewer")
        self.assertEqual([c["cli"] for c in asked], ["codex"])  # neither the maker's vendor nor the orchestrator's
        self.assertEqual(len(self.prompts("wrong when empty")), 1)  # the orchestrator is told
        self.assertEqual(len([e for e in self.store.events if e["kind"] == "opinion"]), 1)

    def test_work_goes_on_without_a_second_opinion(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))], opinion=[{"findings": "?"}])
        s = self.go(self.make(second_review="always"))
        self.assertEqual(s["status"], "done")
        self.assertTrue(any("no second opinion" in e["text"] for e in self.store.events))

    def test_qa_uses_the_result_in_a_copy(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), task("b", "SH: echo 1 > b.txt"))], qa=[self.report])
        s = self.go(self.make(qa="auto"))
        self.assertEqual((s["status"], s["qa"]["problems"][0]["what"]), ("done", "the page is blank"))
        [asked] = self.prompts("You are the QA engineer")
        self.assertTrue(asked["cwd"].endswith(os.sep + "qa"))
        self.assertFalse(Path(asked["cwd"]).exists())
        self.assertEqual(self.git("branch", "--format=%(refname:short)"), "main")
        self.assertEqual(len(self.prompts("QA (sonnet, who used")), 1)
        for part, tidy, nobody in (("\n# Rules\n", True, False), ("Design the tests that decide", True, True), ("reviewing one agent's work", False, True), ("You are the QA engineer", True, True),
                                   ("The current directory has the combined", False, True)):  # whoever runs commands cleans up with care, and nobody asks for what no user needs
            self.assertTrue(told := [c["prompt"] for c in self.prompts(part)], part)
            self.assertEqual({(P.TIDY in x, P.NOBODY in x) for x in told}, {(tidy, nobody)}, part)
        (self.fake / "plan.0").unlink()
        easy, code = plan(task("c", "SH: echo 1 > c.py")), plan(task("d", "SH: echo 1 > d.py"))
        easy["tasks"][0]["difficulty"] = "easy"
        self.replies(plan=[easy, plan(task("e", "SH: echo 1 > e.txt")), code], tests=[tests("c_test.sh", "test -f c.py"), NO_TESTS, tests("d_test.sh", "test -f d.py")])
        self.go(self.make(qa="auto"))  # one easy task isn't worth it
        self.go(self.make(qa="auto"))  # and there is nothing to try out without code
        self.assertEqual(len(self.prompts("You are the QA engineer")), 1)
        self.go(self.make(qa="auto"))
        self.assertEqual(len(self.prompts("You are the QA engineer")), 2)

    def test_qa_starts_with_what_it_found_the_last_time(self):
        found = [{"problem": "the page is blank", "real": True, "then": "c fills it"}, {"problem": "no colours", "real": False, "then": "nobody asked for them"}]
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), task("b", "SH: echo 1 > b.txt"))], qa=[self.report, {**self.report, "problems": []}],
                     final=[{**DONE, "done": False, "found": found, **staffed([task("c", "SH: echo 1 > c.txt")])}, DONE])
        s = self.go(self.make(qa="auto"))
        self.assertEqual((s["status"], s["qa"]["problems"]), ("done", []))
        first, second = [c["prompt"] for c in self.prompts("You are the QA engineer")]
        self.assertNotIn("What was found the last time", first)
        said = "- the page is blank: c fills it\n- no colours: not a real problem. nobody asked for them"
        self.assertIn(f"{said}\nSince then this was merged: C\n", second)
        self.assertEqual([e["text"] for e in self.store.events if e["kind"] == "qa"][1], f"what becomes of these problems:\n{said}")
        self.assertEqual([("There has been a follow-up already" in c["prompt"], "gets fixed, however small" in c["prompt"]) for c in self.prompts("The current directory has the combined")], [(False, True), (True, False)])

    def test_what_qa_finds_first_always_counts(self):
        """QA looks at it while everything is tested together, so one follow-up can put right what both of them find. Only what comes after that can stay as it is."""
        follow = lambda n: {**DONE, "done": False, **staffed([task(n, f"SH: echo 1 > {n}.txt")])}
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), task("b", "SH: echo 1 > b.txt"))], tests=[*only(WHOLE, tests("all.sh", "test -f c.txt")), NO_TESTS], qa=[self.report],
                     final=[follow("c"), follow("d"), DONE])
        o = self.make(qa="auto")
        s = self.go(o)
        self.assertEqual((s["status"], s["round"], len(self.prompts("You are the QA engineer"))), ("done", 2, 3))
        finals = [c["prompt"] for c in self.prompts("The current directory has the combined")]
        self.assertEqual([("There has been a follow-up already" in p, "gets fixed, however small" in p) for p in finals], [(False, True), (True, False), (True, False)])
        self.assertTrue("QA (" in finals[0] and "FAILED" in finals[0])
        for qa, followed in ((None, True), ({"problems": [1], "round": 2}, False), ({"problems": [1], "round": 1}, True), ({"problems": [], "round": 1}, False), ({"problems": [], "round": 2, "before": True}, True)):
            s["qa"] = qa
            self.assertEqual(o.followed(), followed, qa)

    def test_whoever_is_done_goes_over_it_once_more(self):
        """In the same session, before anybody tests it. What is sent back later isn't gone over again."""
        def one(name, difficulty):
            p = plan(task(name, f"SH: echo 1 > {name}.txt"))
            p["tasks"][0]["difficulty"] = difficulty
            return p
        self.replies(plan=[one("a", "normal"), one("b", "easy"), one("c", "easy"), one("d", "hard")], work=["echo 2 >> a.txt", "true"], opinion=[self.opinion],
                     review=[{"verdict": "revise", "feedback": "SH: echo 3 >> a.txt", "decisions": [], "talk_with": [], "fixer": ""}, OK])
        s = self.go(self.make(self_review="auto"))
        self.assertEqual((s["status"], (self.root / "a.txt").read_text().split()), ("done", ["1", "2", "3"]), s["error"])
        [asked] = self.prompts(P.look_again())
        self.assertIn("--resume", asked["args"])
        self.assertEqual(len([e for e in self.store.events if e["kind"] == "msg" and e["sender"] == "a-dev"]), 3)  # that it's done, that it's been over it, and that it's fixed
        self.assertTrue(any("goes over it once more" in e["text"] for e in self.store.events))
        for how, n in (("auto", 1), ("always", 2), ("off", 2)):
            self.assertEqual(self.go(self.make(self_review=how))["status"], "done")
            self.assertEqual(len(self.prompts(P.look_again())), n, how)

    def test_nobody_goes_over_it_again_when_time_is_short(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))])
        s = self.go(self.make(self_review="always", minutes=8))
        self.assertEqual((s["status"], len(self.prompts(P.look_again()))), ("done", 0))


class MemoryTests(Base):
    """What is remembered from one run to the next."""
    prompts = TeamworkTests.prompts

    def msgs(self):
        return [(e["sender"], e["to"], e["text"]) for e in self.store.events if e["kind"] == "msg"]

    def test_the_next_run_knows_what_was_decided_and_who_did_it(self):
        first = {**plan(task("a", "SH: echo 1 > a.txt")), "decisions": [{"title": "Database", "decision": "SQLite", "why": "no server"}, {"title": "", "decision": "x", "why": ""}]}
        second = {**plan(task("b", "SH: echo 1 > b.txt"), team=None), "decisions": [{"title": "database", "decision": "Postgres", "why": "many writers"}]}
        second["team"][0].update(id="a-dev", role=first["team"][0]["role"], instructions="")
        second["tasks"][0]["owner"] = "a-dev"
        first["team"][0]["instructions"] = "be careful"
        self.replies(plan=[first, second])
        self.assertEqual(self.go(self.make())["status"], "done")
        self.assertIn("SQLite", self.prompts("# Conventions")[-1]["prompt"])
        s = self.go(self.make())
        self.assertEqual((s["status"], s["team"][0]["back"], s["team"][0]["instructions"]), ("done", 1, "be careful"))
        asked = self.prompts("# What was decided in earlier runs")[-1]["prompt"]
        for part in ("Database: SQLite (Because: no server)", "- a-dev: ", "What was done here before", "1 approved at the first try"):
            self.assertIn(part, asked)
        built = [c["prompt"] for c in self.calls() if "SH: echo 1 > b.txt" in c["prompt"] and "(in an earlier run)" in c["prompt"]]
        self.assertTrue(built and "Postgres" in built[0] and "SQLite" not in built[0])
        m = Memory(self.root)
        self.assertEqual([(d["title"], d["decision"]) for d in m.decisions], [("database", "Postgres")])
        self.assertEqual((len(m.runs), m.people[0]["tasks"]), (2, 2))
        m.keep(s)  # a run that is continued doesn't count twice
        self.assertEqual((len(m.runs), m.people[0]["tasks"]), (2, 2))
        self.assertEqual(self.git("status", "--porcelain"), "")
        cli_ = lambda *a: subprocess.run([sys.executable, "-m", "agentos", "memory", *a], cwd=self.root, capture_output=True, encoding="utf-8").stdout
        self.assertIn("database: Postgres", cli_())
        self.assertIn("Forgotten", cli_("--forget", "Database"))
        self.assertIn("Forgotten", cli_("--forget", "all"))
        self.assertIn("Nothing is remembered", cli_())

    def test_everyone_hears_what_was_done_before(self):
        first = {**plan(task("a", "SH: echo 1 > a.txt; echo 1 > made.txt")), "conventions": "Port 8000."}
        self.replies(plan=[first], steer=[{**STEER, "reply": "it will be blue"}])
        self.go(self.make(goal="a shop"))
        self.assertFalse(self.prompts("What has happened in this project so far") or self.prompts("What happened in this project before") or [m for m in self.msgs() if "Before you start" in m[2]])
        m = Memory(self.root)
        self.assertEqual((m.runs[0]["landed"], m.runs[0]["built"][0]["files"], m.runs[0]["built"][0]["by"], m.runs[0]["rules"]), (True, ["a.txt", "made.txt"], "a-dev expert", "Port 8000."))
        (self.fake / "plan.0").unlink()
        self.replies(plan=[plan(task("b", "SH: echo 1 > b.txt"), task("c", "SH: echo 1 > c.txt", deps=["b"]), task("d", "SH: echo 1 > d.txt", deps=["c"]))])
        old = len(self.calls())
        s = self.go(self.make(goal="now a basket"))
        self.assertEqual(s["status"], "done", s["error"])
        asked = lambda text: [c["prompt"] for c in self.calls()[old:] if text in c["prompt"]]
        works = asked("# Your task: ")
        self.assertEqual(len(works), 3)
        for text in works:
            for part in ("# What has happened in this project so far", "The user asked: a shop", "- A, by the a-dev expert (a.txt, made.txt)", "Port 8000.", "It was finished, and is part of the project.", "get to know it before you change anything"):
                self.assertIn(part, text)
        self.assertIn("- c-dev: c-dev expert", works[0])
        self.assertNotIn("- b-dev: b-dev expert", works[0])
        self.assertIn("# Also finished in this run, and in your checkout\\n- B, by the b-dev expert", json.dumps(works[2]))
        self.assertIn("The user asked: a shop", asked("Design the team")[0])
        self.assertIn("What happened in this project before", asked("reviewing one agent's work")[0])
        (told,) = [m for m in self.msgs() if m[2].startswith("Before you start")]
        self.assertEqual((told[0], told[1], "The user asked: a shop" in told[2]), ("orchestrator", ["everyone"], True))
        self.assertEqual([r["goal"] for r in Memory(self.root).runs], ["a shop", "now a basket"])

    def test_a_run_that_was_stopped_is_remembered_too(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), task("b", "SH: sleep 20", deps=["a"]))])
        orch = self.make(goal="half")
        async def main():
            job = asyncio.create_task(orch.execute())
            while not any(t["status"] == "done" for t in orch.s["tasks"]):
                await asyncio.sleep(0.05)
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)
        asyncio.run(within(main(), 30))
        (r,) = Memory(self.root).runs
        self.assertEqual((r["status"], r["landed"], [b["title"] for b in r["built"]], [x["title"] for x in r["left"]]), ("stopped", False, ["A"], ["B"]))
        text = P.story([r], 9000)
        self.assertIn("The user stopped it, and it isn't in the user's branch yet. So its work isn't in your checkout.", text)
        self.assertIn("What was merged until then is in your checkout", P.story([{**r, "here": True}], 9000))

    def test_the_story_fits_however_long_it_gets(self):
        run = lambda n: {"goal": f"goal {n} " + "x" * 3000, "result": "r" * 2500, "status": "done", "landed": True, "said": ["- The user: " + "s" * 600] * 12, "rules": "c" * 3000, "team": [{"role": "Engineer", "agent": "opus", "leads": ["Backend"]}] * 9,
                         "built": [{"title": f"task {n}.{i}", "by": "Engineer", "files": ["a/b.py"] * 12, "note": "n" * 800} for i in range(12)], "left": [{"title": "open", "why": "w" * 200}] * 12}
        for many in (1, 2, 8):
            for most in (14_000, 9000, 3500, 500):
                text = P.story([run(n) for n in range(many)], most)
                self.assertLessEqual(len(text), most)
                self.assertIn(f"goal {many - 1} ", text)
        self.assertEqual(P.story([], 100), "")
        old = [{"id": "x", "t": 1, "goal": "from an older version", "result": "it worked", "status": "done"}]  # as 0.15 wrote it
        self.assertIn("The user asked: from an older version\nWhat the user was told at the end: it worked\nIt was finished, and is part of the project.", P.story(old, 9000))

    def test_damaged_memory_does_not_stop_a_run(self):
        g.ensure_commit(self.root); g.add_excludes(self.root)
        (self.root / ".agentos").mkdir(exist_ok=True)
        for text in ("{", '{"decisions": [1, {"title": "x"}], "people": "?", "runs": [{}]}'):
            (self.root / ".agentos" / "memory.json").write_text(text)
            m = Memory(self.root)
            self.assertEqual((m.decisions, m.people, m.runs), ([], [], []))

    def test_a_price_belongs_to_its_model(self):
        (self.root / ".agentos").mkdir(exist_ok=True)
        path = self.root / ".agentos" / "config.toml"
        path.write_text('[agents.astra]\nmodel = "gpt-6.2-sol"\n[agents.grok]\neffort = "low"\n[agents.opus]\nmodel = "x"\nprice = "1 / 2"\n[agents.new]\ncli = "claude"\nmodel = "y"\n')
        a = config.load(self.root).agents
        self.assertEqual([a[n].price for n in ("astra", "grok", "opus", "new")], ["", "2 / 6", "1 / 2", ""])

    def test_a_record_is_kept_per_model(self):
        self.replies(plan=[plan(task("a", "SH: echo bad > a.txt", verify="grep good a.txt"))],
                     handover=[{"finished": False, "owner": "a-dev", "model": "astra", "advice": "SH: echo good > a.txt", "role": "", "brief": ""}])
        self.go(self.make(max_revisions=0))
        r = Record()
        self.assertEqual((r.all()["sonnet"]["gave_up"], r.all()["astra"]["merged"], r.says("grok")), (1, 1, ""))
        self.assertIn("1 taken away", r.says("sonnet"))

    def test_the_user_and_talks_can_settle_things(self):
        self.replies(plan=[plan(task("a", "SH: sleep 1; echo 1 > a.txt"))], steer=[{**STEER, "decisions": [{"title": "Colours", "decision": "dark", "why": "asked"}]}])
        s = EditedTeamTests.go_and(self, self.make(), ("message", "make it dark"))
        self.assertEqual((s["status"], s["decisions"][0]["decision"]), ("done", "dark"))

    def test_whoever_takes_over_sees_the_log(self):
        orch = self.make()
        orch.s["tasks"] = [new_task("a", "a", "p", owner="o")]
        for i in range(50):
            orch.log("text", f"step {i} " + "x" * 200, "a")
        text = orch.so_far(orch.s["tasks"][0])
        self.assertTrue(text.endswith("x") and "step 49" in text and "step 1 " not in text and len(text) <= 3000)


class ReviewGateTests(Base):
    def test_orchestrators_tests_are_run_and_committed_with_the_work(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))], tests=[tests("tests/a.sh", "echo junk > left.tmp; test -s a.txt")])
        s = self.go(self.make())
        self.assertEqual(s["status"], "done")
        self.assertEqual(sorted(self.git("ls-files").split()), ["a.txt", "tests/a.sh"])
        self.assertTrue(s["tasks"][0]["tests"]["passed"])

    def test_approval_cannot_override_failing_tests(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))], tests=[tests("t.sh", "echo 'SH: touch edge'; test -f edge")])
        s = self.go(self.make())  # the reviewer always says approve
        self.assertEqual((s["status"], s["tasks"][0]["revisions"]), ("done", 1))
        self.assertIn("edge", self.git("ls-files"))

    def test_code_is_never_merged_untested(self):
        self.replies(plan=[plan(task("a", "SH: echo 'x = 1' > a.py"))], tests=[NO_TESTS])
        s = self.go(self.make())
        self.assertEqual((s["status"], s["tasks"][0]["status"]), ("failed", "failed"))
        self.assertIn("Code never lands untested", s["tasks"][0]["error"])
        for f in self.fake.iterdir():
            f.unlink()
        time.sleep(1)
        self.replies(plan=[plan(task("a", "SH: echo 'x = 1' > a.py"))], tests=[NO_TESTS, tests("t.sh", "test -s a.py")],
                     review=[OK], final=[DONE])
        s = self.go(self.make())
        self.assertEqual(s["status"], "done", s["tasks"][0]["error"])

    def test_worker_cannot_weaken_the_tests(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))],
                     tests=[tests("t.sh", "echo 'SH: echo true > t.sh'; false")])
        s = self.go(self.make(max_revisions=1, max_handovers=0))
        self.assertEqual((s["status"], s["tasks"][0]["status"]), ("failed", "failed"))

    def test_test_files_cannot_escape_or_overwrite(self):
        bad = [tests(p, "x") for p in ("../out.sh", "a.txt")]
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))], tests=[*bad, tests("ok.sh", "true")])
        self.assertEqual(self.go(self.make())["status"], "done")
        self.assertEqual((self.root / "a.txt").read_text(), "1\n")
        names = ["/etc/x", "../x", ".git/hooks/x", ".GIT/x", "C:/x", "C:x", "a\\b", "", ".env"]
        if not system.WINDOWS:  # needs a privilege there
            (self.root / "link").symlink_to(self.tmp)
            names.append("link/x")
        for name in names:
            with self.assertRaises(ValueError):
                g.safe_new_file(self.root, name)

    def test_nothing_merges_without_the_orchestrator(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt; echo 'Not logged in' > $FAKE/claude.fail", "astra"))])
        orch = self.make()
        orch.cfg.orchestrator.update(agent="opus", fallback=[])
        s = self.go(orch)
        self.assertEqual((s["status"], s["landed"], s["tasks"][0]["status"]), ("failed", "", "failed"))
        self.assertTrue(s["tasks"][0]["kept_branch"])
        self.assertFalse((self.root / "a.txt").exists())

    def test_waits_for_a_rate_limited_orchestrator(self):
        limit = "echo 'usage limit' > $FAKE/claude.fail"
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt", "astra", verify=limit))])
        orch = self.make()
        orch.cfg.orchestrator.update(agent="opus", fallback=[])
        with mock.patch("agentos.orchestrator.COOLDOWN", 1):
            def lift(ev):  # the limit lifts while we wait
                if "waiting" in ev["text"]:
                    (self.fake / "claude.fail").unlink()
            orch.on_event = lift
            s = self.go(orch)
        self.assertEqual(s["status"], "done", s["error"])
        self.assertTrue(any("waiting" in e["text"] for e in self.store.events))

    def test_integration_tests_guard_the_combined_result(self):
        two = plan(task("a", "SH: echo 1 > a.txt"), task("b", "SH: echo 1 > b.txt"))
        for script, status in (("test -f a.txt && test -f b.txt", "done"), ("false", "partial")):
            with self.subTest(status):
                for f in self.fake.iterdir():
                    f.unlink()
                self.replies(plan=[two], tests=[*only(WHOLE, tests(f"{status}.sh", script)), NO_TESTS], review=[OK], final=[DONE])
                s = self.go(self.make())
                self.assertEqual((s["status"], bool(s["landed"])), (status, status == "done"))
                self.assertIs(s["integration"]["tests"]["passed"], status == "done")
                self.assertEqual(f"{status}.sh" in self.git("ls-files"), status == "done")
                time.sleep(1)
                two = plan(task("c", "SH: echo 1 > c.txt"), task("d", "SH: echo 1 > d.txt"))

    def test_push_is_blocked_until_approved(self):
        bare = self.tmp / "remote.git"
        self.git("init", "-q", "--bare", str(bare))
        self.git("remote", "add", "origin", str(bare))
        self.assertEqual(g.install_hook(self.root, "pre-push"), "installed")

        def push():
            p = subprocess.run(["git", "push", "-q", "origin", "main"], cwd=self.root, capture_output=True,
                               encoding="utf-8")
            return p.returncode == 0, p.stdout + p.stderr

        # A finished run has been approved as a whole, so it goes straight through.
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))])
        self.assertEqual(self.go(self.make())["status"], "done")
        before = len(self.calls())
        self.assertEqual(push(), (True, ""))
        self.assertEqual(len(self.calls()), before)

        # A commit made by hand hasn't been.
        (self.root / "mine.txt").write_text("x")
        self.git("add", "-A")
        self.git("commit", "-qm", "By hand")
        self.replies(review=[{"verdict": "revise", "feedback": "it leaks a key", "decisions": [], "talk_with": [], "fixer": ""}], tests=[tests("t.sh", "test -f mine.txt")])
        ok, text = push()
        self.assertFalse(ok)
        self.assertIn("it leaks a key", text)
        self.assertNotIn("By hand", self.git("log", "--format=%s", "main", cwd=bare))
        self.replies(review=[OK])
        ok, text = push()
        self.assertTrue(ok, text)
        self.assertIn("By hand", self.git("log", "--format=%s", "main", cwd=bare))
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(len(self.git("worktree", "list").splitlines()), 1)

        # With no orchestrator to ask, it stays closed.
        self.git("commit", "-q", "--allow-empty", "-m", "Another")
        for cli in ("claude", "codex", "gemini", "grok"):
            (self.fake / f"{cli}.fail").write_text("usage limit")
        ok, text = push()
        self.assertFalse(ok)
        self.assertIn("could not be checked", text)

    def test_pushed_refs(self):
        z = "0" * 40
        self.assertEqual(pushed([f"refs/heads/x abc refs/heads/x {z}", f"(delete) {z} refs/heads/y def"]), [("abc", "x")])


class OwnTestsTests(Base):
    """The tests that the orchestrator writes, and what its reviews decide."""

    def test_what_a_review_decides_about_an_open_point_holds_for_everyone_after_it(self):
        once = lambda way: [{"title": "Empty names", "decision": f"They are {way}", "why": "the spec doesn't say"}]
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), task("b", "SH: echo 1 > b.txt", deps=["a"]))], tests=[tests("a.sh", "true"), tests("b.sh", "true"), tests("c.sh", "true")],
                     review=[{**OK, "decisions": once("refused")}, OK], final=[{**DONE, "decisions": once("skipped")}])
        s = self.go(self.make(merge="checked"))  # so that everyone else comes after it
        self.assertEqual((s["status"], [d["decision"] for d in s["decisions"]]), ("done", ["They are skipped"]))  # the later one takes its place
        told = [c["prompt"] for c in self.calls() if "Empty names: They are refused" in c["prompt"]]
        self.assertEqual([sum(words in p for p in told) for words in ("Design the tests that decide", "reviewing one agent's work", "The current directory has the combined")], [2, 1, 1])

    def test_a_review_is_told_whose_tests_they_are_and_when_nothing_has_changed(self):
        """Else it can ask for its own tests to be deleted, again and again, while they are put back every time."""
        back = {"verdict": "revise", "decisions": [], "talk_with": [], "fixer": ""}
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))], tests=[tests("t.sh", "test -s a.txt")],
                     review=[{**back, "feedback": "SH: rm t.sh"}, {**back, "feedback": "SH: echo 2 > a.txt"}, OK])
        s = self.go(self.make())
        self.assertEqual((s["status"], s["tasks"][0]["revisions"], self.git("ls-files").split()), ("done", 2, ["a.txt", "t.sh"]))
        told = [c["prompt"] for c in self.calls() if "reviewing one agent's work" in c["prompt"]]
        self.assertEqual(["exactly the same as when you wrote the last of these" in p for p in told], [False, True, False])
        self.assertEqual(["Files: t.sh. AgentOS puts them there before every run and merges them with the work." in p for p in told], [True] * 3)

    def test_tests_that_were_written_but_not_named_are_found(self):
        unnamed = {**tests("tests/a.sh", ""), "files": []}
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))], tests=[{**unnamed, "SH": "mkdir tests; echo 'test -s a.txt' > tests/a.sh; echo x > junk.txt"}, {**unnamed, "SH": "echo 'test -s b.txt' >> tests/a.sh"}],
                     review=[{"verdict": "fix_tests", "feedback": "b is missing", "decisions": [], "talk_with": [], "fixer": ""}, {"verdict": "revise", "feedback": "SH: echo 2 > b.txt", "decisions": [], "talk_with": [], "fixer": ""}, OK])
        s = self.go(self.make())
        self.assertEqual((s["status"], self.git("ls-files").split()), ("done", ["a.txt", "b.txt", "tests/a.sh"]), s["tasks"][0]["error"])
        self.assertEqual(len([c for c in self.calls() if "Design the tests" in c["prompt"]]), 2)
        self.assertEqual((self.root / "tests/a.sh").read_text().split("\n")[:2], ["test -s a.txt", "test -s b.txt"])

    def test_tests_named_from_a_folder_it_has_changed_into_are_found(self):
        """Then the command is meant from there too, unless it says otherwise. If it isn't plain which folder that is, it has to say it again."""
        write = lambda *folders: "; ".join(f"mkdir -p '{d}/tests'; echo 'grep 1 \"$(dirname \"$0\")/../../a.txt\"' > '{d}/tests/t.sh'" for d in folders)
        for n, (folders, command, then, asked) in enumerate(((["my web"], "sh tests/t.sh", "cd 'my web' && sh tests/t.sh", 1), (["web"], "sh web/tests/t.sh", "sh web/tests/t.sh", 1), (["web"], "sh tests/t.sh && echo tests.web_x", "cd web && sh tests/t.sh && echo tests.web_x", 1),
                                                             (["web", "api"], "sh tests/t.sh", "sh web/tests/t.sh", 2))):
            for f in self.fake.glob("*.[0-9]*"):
                f.unlink()
            said = {**tests("tests/t.sh", ""), "command": command, "files": [{"path": "tests/t.sh", "content": ""}]}
            self.replies(plan=[plan(task("a", f"SH: echo 1{n} > a.txt"))], tests=[{**said, "SH": write(*folders)}, {**said, "command": "sh web/tests/t.sh", "files": [{"path": "web/tests/t.sh", "content": ""}]}])
            s = self.go(self.make())
            self.assertEqual((s["status"], s["tasks"][0]["tests"]["command"], s["tasks"][0]["tests"]["paths"], s["tasks"][0]["tests"]["passed"]), ("done", then, [f"{folders[0]}/tests/t.sh"], True), s["tasks"][0]["error"])
            told = [c["prompt"] for c in self.calls() if "Design the tests" in c["prompt"]]
            self.assertEqual((len(told), "tests/t.sh isn't there. Paths start at the root of the checkout" in told[-1]), (asked, asked == 2))
            self.git("rm", "-qr", folders[0])
            self.git("commit", "-qm", "Start again")

    def test_naming_a_test_for_other_work_along_with_the_new_ones_is_no_mistake(self):
        both = {**tests("b.sh", "test -s b.txt"), "files": [{"path": "a.sh", "content": ""}, {"path": "b.sh", "content": ""}]}
        write, more = "echo 'test -s b.txt' > b.sh", "; printf '\\ntest -s b.txt\\n' >> a.sh"
        for then in ("", more):  # also if it has added something there
            for f in [*self.fake.glob("*.[0-9]*"), *(self.root / n for n in ("a.txt", "b.txt", "a.sh", "b.sh"))]:
                f.unlink(missing_ok=True)
            self.git("add", "-A")
            self.git("commit", "-qm", "Start again", "--allow-empty")
            self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), task("b", "SH: echo 1 > b.txt", deps=["a"]))], tests=[tests("a.sh", "test -s a.txt"), {**both, "SH": write + then}, NO_TESTS])
            s = self.go(self.make(merge="checked"))  # a.sh is there before anyone looks at b
            self.assertEqual((s["status"], s["tasks"][1]["tests"]["paths"], len([c for c in self.calls() if "Design the tests" in c["prompt"]])), ("done", ["b.sh"], 3), s["tasks"][1]["error"])
            self.assertEqual(self.git("show", "HEAD:a.sh").split("\n"), ["test -s a.txt", *(["test -s b.txt"] if then else [])])

    def test_the_orchestrator_writes_its_tests_where_it_can_run_them(self):
        """Only the tests it lists stay. What it did to the work is thrown away."""
        write = "mkdir -p tests; echo '. tests/help.sh; same a.txt 1' > tests/a.sh; echo 'same() { test $(cat $1) = $2; }' > tests/help.sh; echo 2 > a.txt; echo x > junk.txt"
        both = [{"path": p, "content": ""} for p in ("tests/a.sh", "tests/help.sh")]
        first = {**tests("tests/a.sh", ""), "SH": write, "files": [{"path": "test/a.sh", "content": ""}]}
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))], tests=[first, {**tests("tests/a.sh", ""), "files": both}, {**tests("tests/a.sh", ""), "SH": "echo 'same a.txt 1' >> tests/a.sh", "files": both}],
                     review=[{"verdict": "fix_tests", "feedback": "look twice", "decisions": [], "talk_with": [], "fixer": ""}, OK])
        s = self.go(self.make())
        self.assertEqual((s["status"], s["tasks"][0]["revisions"]), ("done", 0), s["tasks"][0]["error"])
        asked = [c["prompt"] for c in self.calls() if "Design the tests" in c["prompt"]]
        self.assertIn("test/a.sh isn't there", asked[1])  # and what it wrote still is, so it doesn't have to write it again
        self.assertIn("# What was wrong with them\nlook twice", asked[2])
        self.assertEqual(self.git("ls-files").split(), ["a.txt", "tests/a.sh", "tests/help.sh"])
        self.assertEqual(((self.root / "a.txt").read_text(), (self.root / "tests" / "a.sh").read_text().count("same")), ("1\n", 2))
        self.assertEqual({u["who"]: u["turns"] for u in s["usage"] if u["task"]}, {"a-dev": 1, "orchestrator": 5})  # it's the orchestrator's work, and the agent's session is its own

    def test_only_new_text_files_are_taken_as_tests(self):
        (self.root / "old.txt").write_text("old\n")
        g.ensure_commit(self.root)
        self.git("add", "-A")
        self.git("commit", "-qm", "x")
        for name, text in (("new.txt", b"a\r\nb"), ("old.txt", b"changed"), ("mine.txt", b"mine"), ("blob", b"\xff\xfe")):
            (self.root / name).write_bytes(text)
        self.assertEqual(g.written(self.root, [(str(self.root / "new.txt"), ""), ("./sub/said.txt", "said"), ("mine.txt", "not what's there")], ["mine.txt"]),
                         [{"path": "new.txt", "content": "a\r\nb"}, {"path": "sub/said.txt", "content": "said"}, {"path": "mine.txt", "content": "mine"}])
        for name, text, why in (("old.txt", "", "already exists"), ("old.txt", "x", "already exists"), ("nothing.txt", "", "isn't there"), ("blob", "", "isn't a text file"),
                                (str(self.tmp / "elsewhere"), "", "not a path inside"), ("half.txt", "\ud800", "surrogates")):
            with self.assertRaisesRegex(ValueError, why):
                g.written(self.root, [(name, text)])

    def test_an_answer_that_leads_nowhere_is_asked_once_more(self):
        asked = lambda: [c["prompt"].partition("# Your last answer")[2] for c in self.calls() if "Every task has finished or stopped" in c["prompt"]]
        for n, (verify, first, why) in enumerate((("", {"done": False}, "not done, but gave nobody anything to do"), ("test -f more1.txt", {}, "done, although the checks above fail"), ("", {"done": False}, ""))):
            for f in [f for kind in ("call", "plan", "final") for f in self.fake.glob(f"{kind}.*")]:
                f.unlink()
            repair = [{**DONE, "done": False, "tasks": [task("b", f"SH: echo 1 > more{n}.txt")]}, DONE] if why else []
            self.replies(plan=[plan(task("a", f"SH: echo 1 > a{n}.txt"), verify=verify)], final=[{**DONE, **first, "summary": "the rest will come later"}, *repair])
            s = self.go(self.make())
            if why:
                self.assertEqual((s["status"], [t["id"] for t in s["tasks"]], [bool(x) for x in asked()]), ("done", ["a", "b"], [False, True, False]))
                for text in (why, "add the tasks", "the rest will come later"):
                    self.assertIn(text, asked()[1])
            else:  # but not for ever
                self.assertEqual((s["status"], len(asked())), ("partial", 2))

    def test_a_single_follow_up_needs_no_tests_of_how_things_fit(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))], final=[{**DONE, "done": False, **staffed([task("b", "SH: test -f a.txt && echo 1 > b.txt")])}, DONE])
        s = self.go(self.make())
        self.assertEqual((s["status"], [t["status"] for t in s["tasks"]], s["integration"]), ("done", ["done", "done"], None))


class CorrectionTests(Base):
    """When one of these tests or a check is wrong itself."""

    def test_wrong_tests_are_corrected_without_blaming_the_worker(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))], tests=[tests("bad.sh", "false"), tests("good.sh", "true")],
                     review=[{"verdict": "fix_tests", "feedback": "too strict", "decisions": [], "talk_with": [], "fixer": ""}, OK])
        s = self.go(self.make())
        self.assertEqual((s["status"], s["tasks"][0]["revisions"]), ("done", 0))
        self.assertEqual(self.git("ls-files").split(), ["a.txt", "good.sh"])

    def test_a_check_that_is_wrong_itself_is_corrected(self):
        """The orchestrator wrote it before there was anything to try it on. When it fails again, it looks at both sides."""
        wrong, asked = "grep 2 a.txt", "The command that checks one agent's task has failed twice"
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt", verify=wrong), verify=wrong), plan(task("b", "SH: echo 1 > b.txt", verify="grep 2 b.txt")), plan(task("c", "SH: echo 1 > c.txt", verify="grep 2 c.txt"))],
                     check=[{"SH": "echo junk > a.txt", "instead": "grep 1 a.txt", "why": "nobody asked for a 2"}, {"instead": "", "why": "It has to be a 2.\nSH: echo 2 > b.txt"}])
        s = self.go(self.make())
        self.assertEqual((s["status"], s["tasks"][0]["verify"], s["plan"]["verify"], s["tasks"][0]["revisions"]), ("done", "grep 1 a.txt", "grep 1 a.txt", 1), s["tasks"][0]["error"])
        self.assertEqual((self.root / "a.txt").read_text(), "1\n")
        self.assertTrue(any("the check command was wrong, not the work" in e["text"] for e in self.store.events))
        s = self.go(self.make())  # this time it's the work
        self.assertEqual((s["status"], s["tasks"][0]["revisions"], (self.root / "b.txt").read_text()), ("done", 2, "2\n"))
        self.assertEqual(len([c for c in self.calls() if asked in c["prompt"]]), 2)
        orch = self.make(max_handovers=0)
        orch.cfg.project["verify"] = "grep 2 c.txt"  # the user's own command stays as it is
        self.assertEqual((self.go(orch)["status"], len([c for c in self.calls() if asked in c["prompt"]])), ("failed", 2))

    def test_a_wrong_test_of_other_work_is_corrected_right_there(self):
        """A follow-up can show that one of the orchestrator's tests for something else is wrong. It would fail all the work from then on."""
        wants = lambda n: f'test "$(cat a.txt)" = {n}'
        old, new, stored = tests("all.sh", wants(1)), f"echo '{wants(2)}' > all.sh", lambda: json.loads((self.store.path / "tests" / "integration.json").read_text())[0]["content"]
        parts, nothing = plan(task("a", "SH: echo 1 > a.txt"), task("b", "SH: echo 1 > b.txt")), {"cases": [], "files": [], "command": "", "reason": ""}
        fix = {"verdict": "fix_tests", "feedback": "all.sh still wants a 1", "decisions": [], "talk_with": [], "fixer": ""}
        change = lambda verify="": {**DONE, "done": False, **staffed([task("c", "SH: echo 2 > a.txt", verify=verify)])}
        asked = lambda what: [c["prompt"] for c in self.calls() if what in c["prompt"]]

        def fresh():
            for f in [*self.fake.glob("*.[0-9]*"), *(self.root / n for n in ("a.txt", "b.txt", "c.sh", "all.sh"))]:
                f.unlink(missing_ok=True)
            self.git("add", "-A")
            self.git("commit", "-qm", "Start again")

        def corrected(s):
            self.assertEqual((s["status"], [x["status"] for x in s["tasks"]], (self.root / "a.txt").read_text()), ("done", ["done"] * 3, "2\n"), [x["error"] for x in s["tasks"]])
            self.assertEqual((self.git("show", "HEAD:all.sh"), stored().strip(), s["integration"]["tests"]["passed"]), (wants(2), wants(2), True))
            self.assertIn("corrected its own test in all.sh", [e["text"] for e in self.store.events if e["task"] == "c"])

        # The command that checks the work runs it too. What else the orchestrator did there is thrown away.
        self.replies(plan=[parts], tests=[*only(WHOLE, old), NO_TESTS], final=[change("sh all.sh"), DONE], check=[{"SH": new + "; echo 3 > a.txt", "instead": "", "why": "a is 2 now"}])
        s = self.go(self.make())
        corrected(s)
        self.assertEqual((s["tasks"][2]["revisions"], s["tasks"][2]["verify"]), (1, "sh all.sh"))
        self.assertTrue(any("that was the test's fault, not the work's: a is 2 now" in e["text"] for e in self.store.events))

        # The review finds out. The tests for the work itself stay, whether it lists them again or not.
        both = {**tests("c.sh", "grep 2 a.txt"), "files": [{"path": "all.sh", "content": ""}, {"path": "c.sh", "content": ""}]}
        for answer in ({**nothing, "SH": new}, {**both, "SH": new}, {**nothing, "files": [{"path": "all.sh", "content": wants(2) + "\n"}]}):
            fresh()
            self.replies(plan=[parts], tests=[*only(WHOLE, old), *only("C", tests("c.sh", "grep 2 a.txt"), answer), NO_TESTS], final=[change(), DONE], review=[*only("C", fix, OK), OK])
            s = self.go(self.make())
            corrected(s)
            self.assertEqual((s["tasks"][2]["revisions"], s["tasks"][2]["tests"]["paths"], len(s["tasks"][2]["tests"]["cases"])), (0, ["c.sh"], 1))
            self.assertEqual(["Your tests for other work, which are in the project too: all.sh" in p for p in asked("reviewing one agent's work")], [False, False, True, True])
            self.assertEqual(["If it's one of those that is wrong, correct it right there" in p for p in asked("Design the tests")], [False] * 4 + [True])

        # The user's own command stays, but a test that it runs can be wrong.
        fresh()
        self.replies(plan=[parts], tests=[*only(WHOLE, old), NO_TESTS], final=[change(own := "test ! -e all.sh || sh all.sh"), DONE], check=[{"SH": new, "instead": "true", "why": "a is 2 now"}], review=[OK])
        orch = self.make()
        orch.cfg.project["verify"] = own
        s = self.go(orch)
        corrected(s)
        self.assertEqual(s["tasks"][2]["verify"], own)

        # If that work never gets in, the test for the other work is as it was.
        fresh()
        self.replies(plan=[parts], tests=[*only(WHOLE, old), NO_TESTS], final=[change("sh all.sh"), DONE], check=[{"SH": new, "instead": "", "why": "a is 2 now"}],
                     review=[*only("C", {"verdict": "revise", "feedback": "SH: echo 2 > a.txt", "decisions": [], "talk_with": [], "fixer": ""}), OK])
        s = self.go(self.make(max_revisions=1, max_handovers=0))
        self.assertEqual(([x["status"] for x in s["tasks"]], stored().strip(), self.git("show", f"{s['integ']}:all.sh") if not s["landed"] else self.git("show", "HEAD:all.sh")), (["done", "done", "failed"], wants(1), wants(1)))

    def test_wrong_project_check_is_corrected_unless_it_is_the_users(self):
        final = {"found": [], "done": False, "summary": "the check is wrong", "decisions": [], "lessons": [], "fix_tests": "", "fix_check": "", "rollback": "", "team": [], "tasks": []}
        for mine, status in (("", "done"), ("false", "partial")):
            self.replies(plan=[{**plan(task("a", f"SH: echo '{mine}' > a.txt")), "verify": "false"}],
                         final=[{**final, "fix_check": "test -f a.txt"}, {**final, "done": True}])
            orch = self.make()
            orch.cfg.project["verify"] = mine
            self.assertEqual(self.go(orch)["status"], status)

    def test_nothing_to_correct_is_not_a_correction(self):
        later = {**DONE, "done": False, "fix_tests": '""', "fix_check": "(empty)", "rollback": "None", "tasks": [task("b", "SH: echo 1 > b.txt")]}
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), verify="test -f b.txt")], final=[later, DONE])
        s = self.go(self.make())
        self.assertEqual((s["status"], s["plan"]["verify"], [t["status"] for t in s["tasks"]]), ("done", "test -f b.txt", ["done", "done"]))

    def test_a_corrected_check_does_not_lose_the_work_that_is_left(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), verify="test -f c.txt")],
                     final=[{**DONE, "done": False, "fix_check": "test -f b.txt", "tasks": [task("b", "SH: echo 1 > b.txt")]}, DONE])
        s = self.go(self.make())
        self.assertEqual((s["status"], s["round"], s["plan"]["verify"], [t["id"] for t in s["tasks"]]), ("done", 1, "test -f b.txt", ["a", "b"]))

    def test_wrong_integration_tests_are_corrected_together_with_a_follow_up(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), task("b", "SH: echo 1 > b.txt"))], tests=[*only(WHOLE, tests("all.sh", "false")), NO_TESTS],
                     mend=[{"SH": "echo 'test -f c.txt' > all.sh", "commands": [], "summary": "It has to look for c."}],
                     final=[{**DONE, "done": False, "fix_tests": "it always fails", **staffed([task("c", "SH: echo 1 > c.txt")])}, DONE])
        s = self.go(self.make())
        self.assertEqual((s["status"], s["round"], s["integration"]["tests"]["passed"]), ("done", 1, True))
        self.assertIn("test -f c.txt", self.git("show", "HEAD:all.sh"))

    def test_a_wrong_test_of_any_work_is_corrected_before_everything_runs_again(self):
        """A follow-up did what a test for earlier work forbids. That shows when everything runs together, and the next decision is about the corrected test."""
        wants, asked = lambda n: f'test "$(cat a.txt)" = {n}', lambda what: [c["prompt"] for c in self.calls() if what in c["prompt"]]
        change, wrong = {**DONE, "done": False, **staffed([task("c", "SH: echo 2 > a.txt")])}, {**DONE, "done": False, "fix_tests": "a.sh still wants a 1"}
        stored = lambda: json.loads((self.store.path / "tests" / "a.json").read_text())[0]["content"].strip()
        mend = {"SH": f"echo '{wants(2)}' > a.sh; echo 3 > a.txt; echo x > junk.txt", "commands": [], "summary": "a is 2 now"}
        one, two = plan(task("a", "SH: echo 1 > a.txt")), plan(task("a", "SH: echo 1 > a.txt"), task("b", "SH: echo 1 > b.txt", deps=["a"]))
        moved = {"SH": f"echo '{wants(2)}' > a.sh", "commands": [{"command": "sh a.sh", "better": " sh ./a.sh "}, {"command": "sh other.sh", "better": "true"}], "summary": "a is 2 now"}
        for parts, how, command, times in ((two, mend, "sh a.sh", 3), (one, mend, "sh a.sh", 3), (one, moved, "sh ./a.sh", 3)):  # with tests of how things fit, and without
            for f in [*self.fake.glob("*.[0-9]*"), *(self.root / n for n in ("a.txt", "b.txt", "a.sh", "all.sh"))]:
                f.unlink(missing_ok=True)
            self.git("add", "-A")
            self.git("commit", "-qm", "Start again", "--allow-empty")
            self.replies(plan=[parts], tests=[*only("A", tests("a.sh", wants(1))), *only(WHOLE, tests("all.sh", "test -f a.txt")), NO_TESTS], final=[change, wrong, DONE], mend=[how])
            s = self.go(self.make())
            self.assertEqual((s["status"], bool(s["landed"]), s["round"], bool(s["integration"])), ("done", True, 1, parts is two), s["error"])
            self.assertEqual((self.git("show", "HEAD:a.sh"), stored(), self.git("show", "HEAD:a.txt"), s["tasks"][0]["tests"]["command"]), (wants(2), wants(2), "2", command))
            self.assertNotIn("junk.txt", self.git("ls-files"))
            self.assertEqual(self.git("log", "--format=%s", "-1"), "Correct tests")
            told = [p.partition("# Checks on the combined result\n")[2].partition("\n# ")[0] for p in asked("Every task has finished or stopped")]
            self.assertEqual([("FAILED" in p, "You have just corrected your own tests (a.sh" in p, "a is 2 now" in p) for p in told], [(False, False, False), (True, False, False), (False, True, True)])
            prompt, = asked("some of your own tests are wrong, not the work")
            for text in ("# What you said is wrong\na.sh still wants a 1", "- A: `sh a.sh`. Files: a.sh", "FAILED", P.TIDY):
                self.assertIn(text, prompt)

    def test_a_test_that_is_right_after_all_stays(self):
        stays, wrong = {"commands": [], "summary": "The goal asks for a 1."}, {**DONE, "done": False, "fix_tests": "a.sh still wants a 1"}
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))], tests=[tests("a.sh", "grep 1 a.txt"), NO_TESTS], mend=[stays],
                     final=[{**DONE, "done": False, **staffed([task("b", "SH: echo 2 > a.txt")])}, wrong, {**DONE, "done": False, **staffed([task("c", "SH: echo 1 > a.txt")])}, DONE])
        s = self.go(self.make(max_rounds=3))
        self.assertEqual((s["status"], s["round"], self.git("show", "HEAD:a.sh"), (self.root / "a.txt").read_text()), ("done", 2, "grep 1 a.txt", "1\n"))
        self.assertTrue(any("left them as they are: The goal asks for a 1." in c["prompt"] for c in self.calls()))
        self.assertTrue(any(e["text"] == "its own tests stay as they are: The goal asks for a 1." for e in self.store.events))


class GitTests(Base):
    def test_identity_must_be_the_users(self):
        self.assertEqual(g.identity(self.root), "Dev <dev@example.com>")
        self.git("config", "user.email", "noreply@anthropic.com")
        with self.assertRaisesRegex(g.GitError, "contributor"):
            g.identity(self.root)
        self.git("config", "--unset", "user.email")
        self.git("config", "--global", "--unset", "user.email")
        with self.assertRaisesRegex(g.GitError, "who you are"):
            g.identity(self.root)

    def test_hook_drops_ai_lines_only(self):
        self.assertEqual(g.install_hook(self.root), "installed")
        msg = ("Fix it\n\nBecause.\n\nCo-Authored-By: Claude <noreply@anthropic.com>\n"
               "Co-authored-by: Claude Monet <claude@giverny.fr>\n🤖 Generated with [Claude Code](https://x)\nClaude-Session: https://x")
        self.git("commit", "--allow-empty", "-m", msg)
        want = "Fix it\n\nBecause.\n\nCo-authored-by: Claude Monet <claude@giverny.fr>"
        self.assertEqual(self.git("log", "-1", "--format=%B"), want)
        self.assertEqual(g.clean_message(msg), want)

    def test_settings_that_are_just_being_written(self):
        """On Windows nobody can read a file in the moment another program replaces it, and git gives up if that's its settings. So it's asked again, but only then."""
        g.ensure_commit(self.root)
        head, real, asked = g.out(self.root, "rev-parse", "HEAD"), subprocess.run, []
        busy, other = ("warning: unable to access 'D:/x/.git/config': Permission denied\nfatal: unknown error occurred while reading the configuration files\n",
                       "error: unable to unlink old 'a.txt': Permission denied\n")

        def run(args, **kw):
            asked.append(args)
            if len(asked) > fails:
                return real(args, **kw)
            return subprocess.CompletedProcess(args, 128, *(("", said) if kw.get("encoding") else (b"", said.encode())))
        with mock.patch.object(g.subprocess, "run", run), mock.patch.object(g.time, "sleep"):
            for fails, said, ok in ((0, busy, True), (2, busy, True), (99, busy, False), (1, other, False)):
                for ask in (lambda: g.out(self.root, "rev-parse", "HEAD"), lambda: lend._git(self.root, "rev-parse", "HEAD").decode().strip()):
                    asked.clear()
                    if ok:
                        self.assertEqual((ask(), len(asked)), (head, fails + 1))
                    else:
                        with self.assertRaisesRegex(g.GitError, said.splitlines()[-1][:20]):
                            ask()
                        self.assertEqual(len(asked), 5 if said is busy else 1)

    def test_existing_hook_is_left_alone(self):
        path = self.root / ".git/hooks/commit-msg"
        path.parent.mkdir(exist_ok=True)
        path.write_text("#!/bin/sh\n", newline="\n")
        self.assertIn("skipped", g.install_hook(self.root))
        self.assertEqual(path.read_text(), "#!/bin/sh\n")

    def test_first_commit_leaves_staged_files_alone(self):
        (self.root / "x").write_text("1")
        self.git("add", "x")
        self.assertTrue(g.ensure_commit(self.root))
        self.assertEqual(self.git("ls-tree", "HEAD"), "")
        self.assertEqual(self.git("status", "--porcelain"), "A  x")


class GitWorkTests(Base):
    """What happens to people's code, against real repositories."""

    def setUp(self):
        super().setUp()
        (self.root / "f.txt").write_text("one\ntwo\nthree\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "first")
        self.integ, self.a, self.b = self.tmp / "integ", self.tmp / "a", self.tmp / "b"
        for path, branch in ((self.integ, "integ"), (self.a, "a"), (self.b, "b")):
            self.assertTrue(g.add_worktree(self.root, path, branch, "main"))

    def merge(self, wt, name, **kw):
        g.collapse(wt, name, "integ")
        result, info = g.stage(wt, name, "integ", f"Add {name}", **kw)
        return (result, g.advance(self.integ, name)) if result == "ok" else (result, info)

    def test_worktrees_are_reused_and_removed(self):
        self.assertFalse(g.add_worktree(self.root, self.a, "a", "main"))
        (self.a / "x").write_text("1")
        g.remove_worktree(self.root, self.a)
        self.assertFalse(self.a.exists())
        self.assertTrue(g.add_worktree(self.root, self.a, "a", "integ"))  # its branch was still there
        g.remove_worktree(self.root, self.a)
        g.delete_branch(self.root, "a")
        self.assertNotIn("a", self.git("branch", "--format=%(refname:short)").split())

    def test_worktrees_at_the_same_moment(self):
        def go(k):
            for i in range(5):
                wt = self.tmp / f"{k}-{i}" / "main"
                g.add_copy(self.root, wt, "main") if k % 2 else g.add_worktree(self.root, wt, f"{k}-{i}", "main")
                self.assertTrue((wt / "f.txt").is_file())
                g.remove_worktree(self.root, wt)
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(go, range(4)))
        self.assertEqual(len(self.git("worktree", "list").splitlines()), 4)

    def test_another_program_tidies_up_in_between(self):
        real, tried = g.git, []

        def git(cwd, *args, **kw):
            if args[:2] == ("worktree", "add"):
                tried.append(args[2:])
                if len(tried) <= fails:
                    if "-b" in args:
                        real(cwd, "branch", args[3], args[5])  # git makes that first
                    raise g.GitError("git worktree add: fatal: could not create directory of '.git/worktrees/c': No such file or directory")
            return real(cwd, *args, **kw)

        with mock.patch.object(g, "git", git), mock.patch.object(g.time, "sleep"):
            fails, c = 2, self.tmp / "c"
            self.assertTrue(g.add_worktree(self.root, c, "c", "main"))
            self.assertEqual((tried, g.branch_name(c), (c / "f.txt").is_file()), ([("-b", "c", str(c), "main"), (str(c), "c"), (str(c), "c")], "c", True))
            tried.clear()
            fails = 3
            self.assertRaisesRegex(g.GitError, "could not create directory", g.add_copy, self.root, self.tmp / "d", "main")
            self.assertEqual(len(tried), 3)

    def test_one_commit_per_task_whatever_the_agent_did(self):
        (self.a / "x").write_text("1")
        self.git("add", "-A", cwd=self.a)
        self.git("commit", "-qm", "own commit", cwd=self.a)
        self.git("checkout", "-qb", "elsewhere", cwd=self.a)
        (self.a / "y").write_text("2")
        result, sha = self.merge(self.a, "a", author={"name": "Bo", "email": "bo@example.com"})
        self.assertEqual((result, self.git("rev-parse", "integ")), ("ok", sha))
        self.assertEqual(self.git("log", "--format=%s %an %cn", "main..integ"), "Add a Bo Dev")
        self.assertEqual(self.git("show", "--format=", "--name-only", "integ").split(), ["x", "y"])
        self.assertEqual(g.where(self.integ)[0::2], (sha, False))
        self.assertFalse((self.root / "x").exists())  # the user's own checkout isn't touched

    def test_conflicts_come_back_with_markers_and_can_be_resolved(self):
        (self.a / "f.txt").write_text("one\nA\nthree\n")
        (self.b / "f.txt").write_text("one\nB\nthree\n")
        self.assertEqual(self.merge(self.a, "a")[0], "ok")
        before = self.git("rev-parse", "integ")
        self.assertEqual(self.merge(self.b, "b"), ("conflict", ["f.txt"]))
        self.assertEqual(self.git("rev-parse", "integ"), before)
        self.assertTrue(g.conflict_markers(self.b, ["f.txt"]))
        (self.b / "f.txt").write_text("one\nA\nB\nthree\n")
        self.assertFalse(g.conflict_markers(self.b, ["f.txt"]))
        self.assertEqual(self.merge(self.b, "b")[0], "ok")
        self.assertEqual((self.integ / "f.txt").read_text(), "one\nA\nB\nthree\n")
        self.assertEqual(self.git("rev-list", "--count", "main..integ"), "2")

    def test_a_commit_hook_can_refuse(self):
        hook = self.root / ".git" / "hooks" / "pre-commit"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\necho 'no tabs please'; exit 1\n")
        hook.chmod(0o755)
        (self.a / "x").write_text("1")
        result, why = self.merge(self.a, "a")
        self.assertEqual(result, "hook")
        self.assertIn("no tabs please", why)

    def test_landing(self):
        (self.a / "f.txt").write_text("changed\n")
        self.merge(self.a, "a")
        (self.root / "f.txt").write_text("the user is editing this\n")
        with self.assertRaises(g.GitError):
            g.land(self.root, "main", "integ", "x")
        self.assertEqual((self.root / "f.txt").read_text(), "the user is editing this\n")
        self.git("checkout", "-q", "f.txt")
        self.git("checkout", "-qb", "other")
        with self.assertRaisesRegex(g.GitError, "Switch to main"):
            g.land(self.root, "main", "integ", "x")
        self.git("checkout", "-q", "main")
        self.assertIn("1 commit landed", g.land(self.root, "main", "integ", "x"))
        self.assertEqual((self.root / "f.txt").read_text(), "changed\n")
        self.assertEqual(g.land(self.root, "main", "integ", "x"), "nothing new to land")

    def test_taking_work_out_again(self):
        """In a copy, so that nothing is lost whenever it's cut off. The branch has all of it afterwards, also what wasn't merged yet, on top of the project without it."""
        out = self.tmp / "out"

        def put(wt, **files_):
            for name, text in files_.items():
                (wt / name.replace("_DOT_", ".")).write_text(text)

        def take(*shas):
            if out.exists():
                g.remove_worktree(self.root, out)
            g.add_copy(self.root, out, "integ")
            return g.take_out(out, [*shas], 'Revert "Add a"', {"name": "Bo", "email": "bo@example.com"})
        put(self.a, f_DOT_txt="one\ntwo\nA\n", new_DOT_txt="a\n")
        (self.a / "deep").mkdir()
        (self.a / "deep" / "x.bin").write_bytes(bytes(range(256)))
        first = self.merge(self.a, "a")[1]
        put(self.b, b_DOT_txt="b\n")
        self.merge(self.b, "b")
        put(self.a, new_DOT_txt="a\nmore\n")
        second = self.merge(self.a, "a")[1]
        put(self.a, new_DOT_txt="a\nmore\nnot merged\n", last_DOT_txt="last\n")
        g.collapse(self.a, "a", "integ")
        before, work = self.git("rev-parse", "integ"), self.git("rev-parse", "a^{tree}")
        sha = take(second, first)
        self.assertEqual((self.git("rev-parse", "integ"), self.git("rev-parse", f"{sha}^"), self.git("log", "-1", "--format=%s|%an", sha)), (before, before, 'Revert "Add a"|Bo'))
        self.assertEqual(self.git("ls-tree", "-r", "--name-only", sha).split(), ["b.txt", "f.txt"])
        self.assertEqual(self.git("show", f"{sha}:f.txt"), "one\ntwo\nthree")
        self.git("update-ref", "refs/heads/integ", sha)
        self.assertTrue(g.keep_whole(out, "a"))
        self.assertEqual((self.git("rev-parse", "a^{tree}"), self.git("rev-list", f"{sha}..a")), (work, self.git("rev-parse", "a")))
        for wt in (self.a, self.integ):
            g.remove_worktree(self.root, wt)
        g.add_worktree(self.root, self.integ, "integ", "main")
        g.add_worktree(self.root, self.a, "a", "integ")  # someone goes on with it
        third = self.merge(self.a, "a")[1]
        self.assertEqual((self.git("rev-parse", f"{third}^{{tree}}"), self.git("rev-list", "--count", f"{sha}..integ")), (work, "1"))

        # What came later changes the same lines.
        g.remove_worktree(self.root, self.b)
        g.add_worktree(self.root, self.b, "b2", "integ")
        put(self.b, new_DOT_txt="a\nnobody\n")
        self.merge(self.b, "b2")
        before = self.git("rev-parse", "integ")
        self.assertEqual((take(third), self.git("rev-parse", "integ")), ("", before))

    def test_what_does_not_fit_any_more_is_kept_too(self):
        out = self.tmp / "out"
        (self.a / "new.txt").write_text("a\n")
        first = self.merge(self.a, "a")[1]
        g.remove_worktree(self.root, self.b)
        g.add_worktree(self.root, self.b, "b2", "integ")
        (self.b / "other.txt").write_text("b\n")
        self.merge(self.b, "b2")
        (self.a / "other.txt").write_text("a\n")  # not merged yet, and it goes against what was merged meanwhile
        g.collapse(self.a, "a", "integ")
        last = self.git("rev-parse", "a")
        g.add_copy(self.root, out, "integ")
        g.take_out(out, [first], "x")
        self.assertFalse(g.keep_whole(out, "a"))
        self.assertEqual((self.git("show", "a:new.txt"), self.git("show", "a:other.txt"), self.git("rev-parse", "a-rest")), ("a", "b", last))

    def test_only_approved_commits_count_as_checked(self):
        first = self.git("rev-parse", "HEAD")
        self.assertEqual(g.unchecked_base(self.root, first), g.EMPTY_TREE)
        g.approve(self.root, first)
        self.assertIsNone(g.unchecked_base(self.root, first))
        self.git("commit", "-q", "--allow-empty", "-m", "second")
        second = self.git("rev-parse", "HEAD")
        self.assertEqual(g.unchecked_base(self.root, second), first)
        self.git("update-ref", "refs/remotes/origin/main", second)
        self.assertIsNone(g.unchecked_base(self.root, second))

    def test_where_the_project_lives(self):
        for url, repo in (("https://github.com/o/r.git", "github.com/o/r"), ("git@github.com:o/r.git", "github.com/o/r"), ("ssh://git@host.org/o/r", "host.org/o/r"),
                          ("https://me:key@github.com/o/r", "github.com/o/r"), ("/srv/r.git", ""), ("https://github.com/../r", ""), ("-oProxyCommand=x:o/r", "")):
            self.git("config", "remote.origin.url", url)
            self.assertEqual(g.remote_repo(self.root), repo, url)

    def test_locks_left_by_a_crash(self):
        lock = Path(self.git("rev-parse", "--absolute-git-dir", cwd=self.a)) / "index.lock"
        lock.write_text("")
        mine = self.root / ".git" / "index.lock"  # the user's own git may really be busy
        mine.write_text("")
        self.assertEqual(g.stale_locks(self.root, [self.a, self.b], "agentos/x"), [lock])


class BoardTests(Base):
    """What the dashboard shows, and approving single tasks."""

    drive = lambda self, *a: MainlineTests.drive(self, *a)
    said = lambda self, kind: MainlineTests.said(self, kind)

    def test_who_used_what(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt", "sonnet"), task("b", "SH: echo 1 > b.txt", "astra"))])
        s = self.go(self.make())
        used = {(u["who"], u["task"], u["agent"]): u for u in s["usage"]}
        a, b = used[("a-dev", "a", "sonnet")], used[("b-dev", "b", "astra")]
        self.assertEqual((a["turns"], a["tokens"], a["cost"], b["tokens"], b["cost"]), (1, 10, 0.01, 10, 0))  # codex names no price
        self.assertTrue(any(who == "orchestrator" and t == "a" for who, t, _ in used))
        self.assertEqual(sum(u["tokens"] for u in s["usage"]), s["tokens"])
        self.assertAlmostEqual(sum(u["cost"] for u in s["usage"]), s["cost"])
        r = Record().all()
        self.assertEqual((r["sonnet"]["tokens"], r["sonnet"]["counted"], r["sonnet"]["priced"], r["astra"]["priced"]), (10, 1, 1, 0))
        phases = self.by_id(s)["a"]["phases"]
        self.assertEqual([p for p, _ in phases], ["running", "merging", "testing", "reviewing", "done"])
        self.assertEqual([t for _, t in phases], sorted(t for _, t in phases))

    def test_a_marked_task_waits_for_you(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), task("b", "SH: echo 1 > b.txt"))])
        orch, seen = self.make(auto=False), []
        answer = lambda **k: orch.submit("answer", json.dumps({"id": orch.s["asks"][0]["id"], **k}), k.get("by", ""))

        def start():
            for wrong in ("x", "[]", "{}", '{"task": "nope", "on": true}'):
                orch.submit("hold", wrong)
            self.assertFalse(orch.s["hold"] or any("hold" in t for t in orch.s["tasks"]))
            orch.submit("hold", json.dumps({"task": "a", "on": True}), "Bo")
            orch.submit("approve")

        def no():
            seen.append(orch.s["asks"][0])
            self.assertFalse(any(c["task"] == "a" for c in orch.s["commits"]))
            answer(ok=False, text="SH: echo 2 > more.txt")
        s = self.drive(orch, (lambda: orch.s["status"] == "approval", start), (lambda: orch.s["asks"], no),
                       (lambda: orch.s["asks"] and orch.s["asks"][0]["id"] != seen[0]["id"], lambda: answer(ok=True)))
        self.assertEqual((s["status"], seen[0]["task"], seen[0]["files"], seen[0]["hold"]), ("done", "a", ["a.txt"], True))
        self.assertIn("+1", seen[0]["diff"])
        t = self.by_id(s)["a"]
        self.assertEqual((t["revisions"], t["sent"]), (0, 0))  # changing your mind isn't their failure
        self.assertTrue((self.root / "more.txt").exists())
        self.assertIn("Bo will approve this before it's merged", self.said("team"))
        self.assertEqual([e["tell"][0] for e in self.store.events if e["kind"] == "ask"], ["needs", "needs"])

    def test_every_task_can_wait(self):
        config_dir = self.root / ".agentos"
        config_dir.mkdir(exist_ok=True)
        (config_dir / "config.toml").write_text('[run]\napprove = "all"\n')
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), task("b", "SH: echo 1 > b.txt"))])
        self.assertFalse(self.make().s["hold"])  # --yes: nobody is there to ask
        orch = self.make(auto=False)
        self.assertTrue(orch.s["hold"])

        def go():
            orch.submit("hold", json.dumps({"task": "b", "on": False}))
            orch.submit("approve")
        s = self.drive(orch, (lambda: orch.s["status"] == "approval", go),
                       (lambda: orch.s["asks"], lambda: orch.submit("answer", json.dumps({"id": orch.s["asks"][0]["id"], "ok": True}))))
        self.assertEqual((s["status"], len(self.said("ask"))), ("done", 1))

    def test_the_orchestrator_can_mark_them(self):
        self.replies(plan=[plan({**task("a", "SH: sleep 2; echo 1 > a.txt"), "ask_first": True}, task("b", "SH: sleep 2; echo 1 > b.txt"))], steer=[{**STEER, "ask_first": ["b", "zzz"]}])
        orch = self.make(auto=False)
        yes = lambda: orch.submit("answer", json.dumps({"id": orch.s["asks"][0]["id"], "ok": True}))
        done = set()

        def one():
            done.add(orch.s["asks"][0]["id"])
            yes()
        s = self.drive(orch, (lambda: orch.s["status"] == "approval", lambda: orch.submit("approve")),
                       (lambda: any(t["started"] for t in orch.s["tasks"]), lambda: orch.submit("message", "let me see b first")),
                       (lambda: orch.s["asks"], one), (lambda: any(a["id"] not in done for a in orch.s["asks"]), lambda: [orch.submit("answer", json.dumps({"id": a["id"], "ok": True})) for a in orch.s["asks"]]))
        self.assertEqual((s["status"], [t.get("hold") for t in s["tasks"]]), ("done", [True, True]))

    def test_what_commands_print(self):
        def heard(cli, *evs):
            r, out = adapters.Result(), []
            for ev in evs:
                adapters.ADAPTERS[cli].parse(ev, r, lambda kind, text: out.append(text) if kind == "out" else None)
            return out
        call = lambda i, name, **k: {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": i, "name": name, "input": k}]}}
        back = lambda i, c: {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": i, "content": c}]}}
        self.assertEqual(heard("claude", call("1", "Bash", command="ls"), back("1", [{"type": "text", "text": "\x1b[31ma.txt\x1b[0m\n10%\r100%\n"}]),
                               call("2", "Read", file_path="x"), back("2", "the whole file"), {"type": "user", "message": {"content": "hi"}}), ["a.txt\n100%"])
        self.assertEqual(heard("codex", {"type": "item.completed", "item": {"type": "command_execution", "command": "x", "aggregated_output": "no", "exit_code": 2}}), ["no\n[exit code 2]"])
        self.assertEqual(heard("gemini", {"type": "tool_use", "tool_name": "run_shell_command", "tool_id": "7", "parameters": {"command": "ls"}},
                               {"type": "tool_result", "tool_id": "7", "status": "success", "output": "b.txt"}, {"type": "tool_result", "tool_id": "8", "output": "z"}), ["b.txt"])
        self.assertEqual(heard("opencode", {"type": "tool_use", "part": {"tool": "bash", "state": {"input": {"command": "ls"}, "output": "c.txt"}}}), ["c.txt"])
        long = adapters._screen("\n".join(map(str, range(5000))))
        self.assertTrue(long.startswith("…\n") and long.endswith("4999") and len(long) < 2600)

    def test_secrets_stay_off_the_screen(self):
        (self.root / ".env").write_text("PORT=3000\nexport API_KEY='sk-very-secret-1'\nDATABASE_URL=postgres://me:hunter22@db/x\nNAME=Something long\n")
        with mock.patch.dict(os.environ, {"MY_TOKEN": "tok-123456789", "SSH_KEY_FILE": str(self.root)}):
            hide = adapters.secrets(self.root, {"X_API_KEY": "from-the-app"})
        for s in ("sk-very-secret-1", "postgres://me:hunter22@db/x", "tok-123456789", "from-the-app"):
            self.assertIn(s, hide)
        for s in ("3000", "Something long", str(self.root)):
            self.assertNotIn(s, hide)
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))])
        with mock.patch.dict(os.environ, {"SOME_SECRET": "did it now"}), mock.patch.object(adapters, "secrets", lambda *a: ["Bash"]):
            self.go(self.make())
        self.assertTrue(any("[hidden]: ls" in e["text"] for e in self.store.events))

    def test_searching_all_runs(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))])
        first = self.go(self.make())
        for f in self.fake.glob("plan.?"):
            f.unlink()
        self.replies(plan=[plan(task("a", "SH: echo 1 > b.txt"))])
        self.go(self.make())
        folder = self.store.path.parent
        runs = history.runs(folder)
        self.assertEqual([(r["merged"], r["tasks"], r["first"], r["status"]) for r in runs], [(1, 1, 1, "done")] * 2)
        self.assertEqual(runs[1]["id"], first["id"])
        hits = history.search(folder, "MERGED")["hits"]
        self.assertEqual({h["run"] for h in hits}, {r["id"] for r in runs})
        self.assertEqual(hits[0]["run"], runs[0]["id"])  # newest first
        self.assertEqual({h["run"] for h in history.search(folder, "merged", run=first["id"])["hits"]}, {first["id"]})
        self.assertEqual(history.search(folder, "merged nonsense-word")["hits"], [])
        self.assertTrue(all(h["kind"] in history.GROUPS["work"] for h in history.search(folder, group="work")["hits"]))
        self.assertFalse(any(h["kind"] == "tool" for h in history.search(folder)["hits"]))
        self.assertTrue(any(h["kind"] == "tool" for h in history.search(folder, "bash")["hits"]))  # but it can be found
        self.assertEqual(history._around("a" * 900 + "needle" + "b" * 900, ["needle"]).count("needle"), 1)
        (folder / "broken").mkdir()
        (folder / "broken" / "state.json").write_text("{")
        self.assertEqual(len(history.runs(folder)), 2)
        # Whoever joins a session sees that session only.
        dash = Dashboard(self.store, 0, lambda *a: None, host="Ana")
        self.addCleanup(dash.close)
        dash.share._open_tunnel = lambda port: f"http://127.0.0.1:{port}"
        dash.share.start("internet")
        ask = lambda base, token, path: json.loads(urllib.request.urlopen(urllib.request.Request(base + path, headers={"X-Token": token}), timeout=10).read())
        link, _, invite = dash.share.state["watch"].partition("#")
        token = json.loads(urllib.request.urlopen(urllib.request.Request(link.rstrip("/") + "/api/join", b'{"name": "Bo"}', {"X-Token": invite}), timeout=10).read())["token"]
        self.assertEqual({h["run"] for h in ask(link.rstrip("/"), token, "/api/search?q=merged")["hits"]}, {self.store.path.name})
        self.assertEqual({h["run"] for h in ask(link.rstrip("/"), token, f"/api/search?q=merged&run={first['id']}")["hits"]}, {self.store.path.name})
        self.assertEqual(ask(link.rstrip("/"), token, "/api/past")["runs"], [])
        self.assertEqual(len(ask(dash.base, dash.token, "/api/past")["runs"]), 2)
        self.assertEqual(len({h["run"] for h in ask(dash.base, dash.token, "/api/search?q=merged")["hits"]}), 2)
        with self.assertRaises(urllib.error.HTTPError):
            ask(dash.base, "wrong", "/api/search?q=merged")
        self.assertEqual(urllib.request.urlopen(dash.base, timeout=10).read(), server.window())


class MainlineTests(Base):
    """The merge queue, going back, and what has to stay true from one version to the next."""

    def drive(self, orch, *steps):
        """Run it, and do each (condition, what) as soon as its condition holds."""
        async def main():
            job = asyncio.create_task(orch.execute())
            for cond, do in steps:
                while not cond():
                    self.assertFalse(job.done(), orch.s["error"] or orch.s["status"])
                    await asyncio.sleep(0.03)
                do()
            await within(job, 40)
        asyncio.run(within(main(), 60))
        return orch.s

    def said(self, kind):
        return [e["text"] for e in self.store.events if e["kind"] == kind]

    def test_who_begins_with_what_is_installed(self):
        """Everyone who works on it, so that nobody waits for npm. The last check of everything starts with nothing, like on a new computer."""
        for name in ("package.json", "package-lock.json"):
            (self.root / name).write_text("{}")
        self.git("add", "-A")
        self.git("commit", "-qm", "x")
        parts, seen = g.worktree_home(self.root, "live") / "main" / "node_modules", self.tmp / "seen"
        (parts / "express").mkdir(parents=True)
        (parts / ".package-lock.json").write_text("{}")
        parts.parent.with_suffix(".setup").write_text("x")
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), task("b", "SH: echo 1 > b.txt"), setup=f"""echo "$(basename "$PWD"):$(ls node_modules)" >> '{seen.as_posix()}' # npm install""")],
                     tests=[tests(f"tests/{x}.sh", "test -f a.txt || test -f b.txt", f"sh tests/{x}.sh") for x in "abc"])
        s = self.go(self.make())
        self.assertEqual((s["status"], sorted(set(seen.read_text().split()))), ("done", ["_check:", "_seams:express", "a:express", "b:express"]), s["error"])

    LATER = "for i in $(seq 400); do [ -f $FAKE/merged ] && break; sleep 0.1; done; "  # start of a task that is done after another one is merged

    def marked(self, orch):
        """For LATER: leave a file as soon as something is merged. A fixed time is too short on a slow machine."""
        tell = orch.on_event

        def on(e):
            if orch.s["commits"]:
                (self.fake / "merged").touch()
            tell(e)
        orch.on_event = on
        return orch

    def test_work_that_only_breaks_together_is_caught_before_it_is_merged(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), task("b", f"SH: {self.LATER}echo 1 > b.txt"))],
                     tests=[NO_TESTS, tests("t.sh", "test ! -f a.txt || test -f fixed.txt || { echo 'SH: echo 1 > fixed.txt'; exit 1; }"), tests("ti.sh", "true")])
        s = self.go(self.marked(self.make(merge="checked")))
        self.assertEqual(s["status"], "done", s["error"])
        self.assertTrue(any("together with work merged in the meantime" in x for x in self.said("revise")), self.said("revise"))
        self.assertTrue((self.root / "fixed.txt").exists())
        a, b = s["commits"][:2]
        self.assertEqual((a["task"], b["task"], b["parent"], b["from"], b["good"], s["queue"]), ("a", "b", a["sha"], s["base_sha"], True, []))
        self.assertTrue(self.by_id(s)["b"]["exact"])
        self.assertTrue(s["commits"][-1]["whole"])

    def test_one_at_a_time_and_the_longest_chain_first(self):
        orch, seen = self.make(), []
        orch.s["tasks"] = [new_task(i, i, "") for i in "abc"]
        orch.rest = {"a": 1, "b": 5, "c": 9}

        async def one(t, wait):
            async with orch.turn(t):
                seen.append((t["id"], [*orch.s["queue"]]))
                await asyncio.sleep(wait)

        async def main():
            jobs = [asyncio.create_task(one(t, 0.1)) for t in orch.s["tasks"]]
            await asyncio.sleep(0.02)
            jobs[1].cancel()  # someone leaves the line
            await asyncio.gather(*jobs, return_exceptions=True)
        asyncio.run(main())
        self.assertEqual(seen, [("a", ["a"]), ("c", ["c"])])
        self.assertEqual((orch.s["queue"], orch.line, orch.merging), ([], {}, ""))

    def test_a_project_check_that_passed_has_to_keep_passing(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > bad.txt; echo 1 > a.txt"), verify="test ! -f bad.txt || { echo 'SH: rm bad.txt'; exit 1; }")])
        s = self.go(self.make())
        self.assertEqual((s["status"], self.by_id(s)["a"]["revisions"]), ("done", 1))
        self.assertFalse((self.root / "bad.txt").exists())
        self.assertEqual(s["clean"], {"verify": True})

    def test_linters(self):
        lint = "test ! -f ugly.txt || { echo 'SH: rm ugly.txt'; exit 1; }"
        self.replies(plan=[plan(task("a", "SH: echo 1 > ugly.txt; echo 1 > a.txt"), lint=lint)])
        s = self.go(self.make())
        self.assertEqual((s["status"], self.by_id(s)["a"]["revisions"]), ("done", 1))
        self.assertFalse((self.root / "ugly.txt").exists())
        # What was a mess before isn't their fault. The orchestrator is told.
        self.replies(plan=[plan(task("a", "SH: echo 1 > b.txt"), lint="echo so many findings; false")])
        for f in self.fake.glob("plan.?"):
            f.unlink()
        s = self.go(self.make())
        self.assertEqual((s["status"], self.by_id(s)["a"]["revisions"]), ("done", 0))
        self.assertTrue(any("it did before this work too" in c["prompt"] and "so many findings" in c["prompt"] for c in self.calls()))

    def test_a_resolved_conflict_waits_for_a_yes(self):
        self.replies(plan=[plan(task("a", "SH: echo aaa > same.txt"), task("b", f"SH: {self.LATER}echo bbb > same.txt"))])
        orch = self.marked(self.make(auto=False))
        first = []

        def no():
            ask = orch.s["asks"][0]
            first.append(ask)
            orch.submit("answer", json.dumps({"id": "nonsense", "ok": True}))
            orch.submit("answer", "[]")
            orch.submit("answer", json.dumps({"id": ask["id"], "ok": False, "text": "SH: echo ccc >> same.txt"}), "Bo")
        s = self.drive(orch, (lambda: orch.s["status"] == "approval", lambda: orch.submit("approve")), (lambda: orch.s["asks"], no),
                       (lambda: orch.s["asks"] and orch.s["asks"][0]["id"] != first[0]["id"], lambda: orch.submit("answer", json.dumps({"id": orch.s["asks"][0]["id"], "ok": True}))))
        self.assertEqual((s["status"], s["asks"]), ("done", []), s["error"])
        self.assertEqual((first[0]["task"], first[0]["files"], first[0]["with"]), ("b", ["same.txt"], ["A"]))
        self.assertIn("-<<<<<<<", first[0]["diff"])
        self.assertEqual(sorted((self.root / "same.txt").read_text().split()), ["aaa", "bbb", "ccc"])
        self.assertTrue(any("Bo want" in x for x in self.said("revise")))

    def test_the_orchestrator_goes_back(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), task("b", "SH: echo 1 > b.txt", deps=["a"]))],
                     tests=[tests("ta.sh", "test ! -f b.txt || test ! -f here"), NO_TESTS, tests("ti.sh", "test ! -f b.txt"), NO_TESTS, tests("ti2.sh", "true")],
                     final=[{**DONE, "done": False, "rollback": "PUT", **staffed([task("c", "SH: echo 1 > c.txt")])}, DONE])
        orch, real = self.make(merge="checked"), Orchestrator.think

        async def think(self_, prompt, schema, *a, **k):
            d = await real(self_, prompt, schema, *a, **k)
            if d.get("rollback") == "PUT":
                self.assertIn("Versions you can go back to", prompt)
                d["rollback"] = orch.s["commits"][0]["sha"][:7]
            return d
        with mock.patch.object(Orchestrator, "think", think):
            s = self.go(orch)
        t = self.by_id(s)
        self.assertEqual((s["status"], t["a"]["status"], t["b"]["status"], t["c"]["status"]), ("done", "done", "cancelled", "done"), s["error"])
        self.assertEqual([(c["task"], c["undone"]) for c in s["commits"]][:3], [("a", False), ("b", True), ("integration", True)])
        self.assertEqual(((self.root / "b.txt").exists(), (self.root / "c.txt").exists()), (False, True))
        self.assertIn("b.txt", self.git("ls-tree", "--name-only", t["b"]["kept_branch"]).split())

    def test_going_back_while_others_work(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), task("b", "SH: echo 1 > b.txt", deps=["a"]),
                                task("c", "SH: test -f c.txt || { echo 1 > c.txt; echo 1 >> b.txt; test -f go || sleep 30; }", owner="b-dev", deps=["a"]), task("e", "SH: sleep 30", deps=["b"]),
                                team=[member("a-dev"), member("b-dev"), member("e-dev")])],
                     steer=[{**STEER, "reply": "I'll redo it", **staffed([task("d", "SH: echo 1 > d.txt")])}])
        orch = self.make()
        s = self.drive(orch, (lambda: (orch.home / "c" / "c.txt").exists() and orch.task("c")["status"] == "running",
                              lambda: orch.submit("rollback", orch.s["commits"][0]["sha"][:8], "Bo")))
        t = self.by_id(s)
        self.assertEqual((t["b"]["status"], t["c"]["status"], t["d"]["status"], t["e"]["status"]), ("cancelled", "done", "done", "blocked"), [e["text"] for e in self.store.events if e["kind"] in ("warn", "error")])
        self.assertEqual(s["status"], "done")
        self.assertEqual({p.name for p in self.root.glob("*.txt")} >= {"a.txt", "c.txt", "d.txt"}, True)
        self.assertTrue(any("back to A" in x for x in self.said("rollback")))

    def test_going_back_after_a_run_and_picking_it_up_again(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), task("b", "SH: echo 1 > b.txt", deps=["a"]))])
        orch = self.make(land="manual")
        s = self.go(orch)
        a = s["commits"][0]["sha"]
        self.git("config", "core.autocrlf", "false")
        run = lambda *args: subprocess.run([sys.executable, "-m", "agentos", *args], cwd=self.root, capture_output=True, encoding="utf-8", stdin=subprocess.DEVNULL)
        shown = run("graph").stdout
        self.assertRegex(shown, rf"(?s)B .*A .*{a[:7]}")
        self.assertIn("no version called zzzz", run("rollback", "zzzz").stderr)
        p = run("rollback", a[:7])
        self.assertIn("Undone: B", p.stdout, p.stderr)
        self.assertEqual(self.git("rev-parse", s["integ"]), a)
        self.assertIn("undone", run("graph").stdout)
        self.assertIn("that is the version you have", run("rollback", a).stderr)
        store = Store.open(orch.store.path)
        self.stores.append(store)
        self.assertEqual((store.state["status"], store.state["approved_sha"]), ("partial", ""))
        O.ready_to_resume(store.state)
        s = self.go(Orchestrator(self.root, config.load(self.root), store, auto_approve=True))
        self.assertEqual((s["status"], self.by_id(s)["b"]["status"]), ("done", "done"))
        self.assertTrue((self.root / "b.txt").exists())
        self.assertIn("already landed", run("rollback").stderr)

    def test_the_whole_is_tested_in_a_fresh_checkout(self):
        (self.root / ".gitignore").write_text("left\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "ignore")
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), verify="test ! -e left && touch left")],
                     final=[{**DONE, "done": False, **staffed([task("b", "SH: echo 1 > b.txt")])}, DONE])
        self.assertEqual(self.go(self.make())["status"], "done")

    def test_branches_of_landed_runs_are_cleaned_up(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))])
        old = self.go(self.make())
        self.git("branch", f"agentos/{old['id']}/merged", "main")
        self.git("branch", "agentos/somebody/else", "main")
        self.git("checkout", "-qb", f"agentos/{old['id']}/unfinished")
        self.git("commit", "-q", "--allow-empty", "-m", "not in main")
        self.git("checkout", "-q", "main")
        for f in self.fake.glob("plan.?"):
            f.unlink()
        self.replies(plan=[plan(task("b", "SH: echo 1 > b.txt"))])
        self.go(self.make())
        self.assertEqual(self.git("branch", "--format=%(refname:short)").split(), ["agentos/" + old["id"] + "/unfinished", "agentos/somebody/else", "main"])

    def test_coverage(self):
        report = "printf 'SF:a.py\\nDA:1,1\\nDA:2,0\\nDA:3,0\\nend_of_record\\n' > lcov.info"
        self.replies(plan=[plan(task("a", "SH: printf 'x = 1\\ny = 2\\nz = 3\\n' > a.py"), coverage=report)], tests=[tests("t.sh", "true")])
        s = self.go(self.make())
        self.assertEqual(s["status"], "done", s["error"])
        self.assertEqual(s["coverage"], {"total": 33.3, "new": 33.3, "gaps": ["a.py: 2-3"], "was": None})
        orch = self.make()
        self.assertEqual(orch.covered_before(), 33.3)
        for f in [*self.fake.glob("plan.?"), *self.fake.glob("tests.?")]:
            f.unlink()
        self.replies(plan=[plan(task("a", "SH: printf 'x = 1\\ny = 3\\nz = 4\\n' > a.py"), coverage=report)], tests=[tests("t2.sh", "true")])
        orch.cfg.checks["min_coverage"] = 50
        s = self.go(orch)
        self.assertEqual((s["status"], s["landed"], s["coverage"]["new"], s["coverage"]["was"]), ("partial", "", 0, 33.3))


class Early(Base):
    drive = lambda self, *a: MainlineTests.drive(self, *a)
    said = lambda self, kind: MainlineTests.said(self, kind)
    until = staticmethod(lambda name: f"for i in $(seq 400); do [ -f $FAKE/{name} ] && break; sleep 0.1; done")  # a command that waits for a file of this name
    no = staticmethod(lambda feedback, **more: {"verdict": "revise", "feedback": feedback, "decisions": [], "talk_with": [], "fixer": "", **more})

    def at(self, tid, text):
        """Where in the run this was said about a task."""
        return next(i for i, e in enumerate(self.store.events) if e["task"] == tid and text in e["text"])

    def signal(self, orch, **when):
        """Leaves a file as soon as something is said about a task: name=(task, text)."""
        tell = orch.on_event

        def on(e):
            for name, (tid, text) in when.items():
                if e["task"] == tid and text in e["text"]:
                    (self.fake / name).touch()
            tell(e)
        orch.on_event = on
        return orch

    def versions(self, s):
        return [(c["title"], c["good"]) for c in s["commits"] if not c["undone"]]

    def again(self, **replies):
        """New answers, from the first one on."""
        for kind in replies:
            for f in self.fake.glob(f"{kind}.[0-9]*"):
                f.unlink()
        self.replies(**replies)

    def resume(self, s):
        store = Store.open(runs_dir(self.root) / s["id"])
        self.stores.append(store)
        self.store = store
        O.ready_to_resume(store.state)
        return Orchestrator(self.root, config.load(self.root), store, auto_approve=True)

    def files(self, at="HEAD"):
        return self.git("ls-tree", "-r", "--name-only", at).split()


class EarlyTests(Early):
    """Work goes into the product as soon as it passes its own check. Its tests and the review follow while the others build on it."""

    def test_the_others_go_on_while_it_is_reviewed(self):
        """B needs the work of A, and the review of A waits here until B is at it."""
        parts = lambda n: plan(task("a", f"SH: echo {n} > a.txt"), task("b", "SH: cat a.txt > b.txt; touch $FAKE/go", deps=["a"]))
        self.replies(plan=[parts(1), parts(2)], review=[{**OK, "SH": self.until("go")}, OK])
        s = self.go(self.make())
        self.assertEqual((s["status"], (self.root / "b.txt").read_text(), self.versions(s)), ("done", "1\n", [("A", True), ("B", True)]), s["error"])
        self.assertLess(self.at("a", "merged: A. Its tests and the review follow"), self.at("b", "started: B"))
        self.assertLess(self.at("b", "started: B"), self.at("a", "approved: fine"))
        self.assertLess(self.at("a", "approved: fine"), self.at("a", "tested and approved"))
        self.assertEqual([t["status"] for t in s["tasks"]], ["done", "done"])
        s = self.go(self.make(merge="checked"))  # nothing that nobody has approved gets in
        self.assertEqual((s["status"], (self.root / "b.txt").read_text(), self.versions(s)), ("done", "2\n", [("A", True), ("B", True)]), s["error"])
        self.assertLess(self.at("a", "approved: fine"), self.at("a", "merged: A"))
        self.assertLess(self.at("a", "merged: A"), self.at("b", "started: B"))
        self.assertFalse(any("Its tests and the review follow" in e["text"] for e in self.store.events))

    def test_how_the_versions_are_shown(self):
        """Tests that came in later don't make another product of it, so they aren't versions of their own, and what they say counts for the one before."""
        v = lambda sha, onto, what="", good=None, whole=False, undone=False, **more: {"sha": sha, "parent": onto, "title": sha.upper(), "what": what, "good": good, "whole": whole, "undone": undone, **more}
        shown = lambda *list_: [(c["sha"], c["good"], c["whole"], bool(c.get("open"))) for c in mainline.editions([*list_])]
        self.assertEqual(shown(v("a", "0", open=True), v("t", "a", "tests", True), v("b", "t", open=True), v("u", "b", "tests", open=True)), [("a", True, False, False), ("b", None, False, True)])
        self.assertEqual(shown(v("a", "0"), v("b", "a", "corrections", False), v("t", "b", "tests", True), v("u", "t", "tests", True, whole=True)), [("a", None, False, False), ("b", False, True, False)])
        self.assertEqual(shown(v("a", "0"), v("b", "a", undone=True), v("t", "b", "tests", True, True, True), v("c", "a", "out")), [("a", None, False, False), ("b", None, False, False), ("c", None, False, False)])
        self.assertEqual(shown(v("t", "0", "tests", True), v("a", "t", good=True)), [("a", True, False, False)])
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), task("b", "SH: echo 1 > b.txt", deps=["a"]))], tests=[tests("a.sh", "true"), tests("b.sh", "true"), tests("c.sh", "true")])
        s = self.go(self.make())
        self.assertEqual([c["title"] for c in mainline.editions(s["commits"])], ["A", "B"], [c["title"] for c in s["commits"]])
        run = lambda *args: subprocess.run([sys.executable, "-m", "agentos", *args], cwd=self.root, capture_output=True, encoding="utf-8", stdin=subprocess.DEVNULL).stdout
        graph = run("graph")
        self.assertNotIn("A: tests", graph)
        self.assertRegex(graph, r"B  \w{7}  all checks passed  builds on A\n.*A  \w{7}  its checks passed")
        self.store.state["tasks"][0].update(status="reviewing")  # as if the run was still on
        for c in s["commits"]:
            if c["task"] == "a":  # its tests too, whether they came in before B or after it
                c.update(good=None, open=True)
        self.store.state.update(ended=None, landed="")
        self.store.save()
        self.assertRegex(run("graph"), r"A  \w{7}  still being tested")
        self.assertIn("a (merged)", run("status"))
        self.assertIn("a was merged as " + s["tasks"][0]["sha"][:10] + ", and is not approved yet", run("checks"))

    def test_two_tests_of_the_same_name_at_the_same_time(self):
        """Neither of them was there when the orchestrator began to write the other one. Whoever is done later has to take another name."""
        same = lambda x, name="t.sh", **more: {**tests(name, f"test -s {x}.txt"), **more}
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), task("b", "SH: echo 1 > b.txt"))],
                     tests=[*only("A", same("a", SH=self.until("both"))), *only("B", same("b", SH=f"touch $FAKE/both; {self.until('first')}"), same("b", "u.sh")), NO_TESTS])
        s = self.go(self.signal(self.make(), first=("a", "designed")))
        t = self.by_id(s)
        self.assertEqual((s["status"], t["a"]["tests"]["paths"], t["b"]["tests"]["paths"]), ("done", ["t.sh"], ["u.sh"]), s["error"])
        self.assertEqual([self.git("show", f"HEAD:{n}") for n in ("t.sh", "u.sh")], ["test -s a.txt", "test -s b.txt"])
        self.assertIn("t.sh is already used by another task's tests", [c["prompt"] for c in self.calls() if "# Under test: B" in c["prompt"]][1])
        # Or it's a file that an agent has made.
        self.again(plan=[plan(task("c", "SH: echo 1 > c.txt"), task("d", f"SH: {self.until('begun')}; echo 1 > d.txt; echo mine > v.txt"))],
                   tests=[*only("C", same("c", "v.txt", SH=f"touch $FAKE/begun; {self.until('in')}"), same("c", "w.sh")), NO_TESTS])
        s = self.go(self.signal(self.make(), **{"in": ("d", "merged: D")}))
        self.assertEqual((s["status"], self.by_id(s)["c"]["tests"]["paths"], [self.git("show", f"HEAD:{n}") for n in ("v.txt", "w.sh")]), ("done", ["w.sh"], ["mine", "test -s c.txt"]), s["error"])
        self.assertIn("somebody else has made v.txt by now", [c["prompt"] for c in self.calls() if "# Under test: C" in c["prompt"]][1])

    def test_what_is_sent_back_is_corrected_in_there(self):
        """That is a commit of its own. The versions before it aren't known to work, and whoever corrects it is told that others have it already."""
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt", commit="feat(api): add a"), task("b", "SH: echo 1 > b.txt; touch $FAKE/go", deps=["a"]))],
                     tests=[*only("A", {**tests("a.sh", "grep 2 a.txt || { echo 'SH: echo 2 > a.txt'; exit 1; }"), "SH": self.until("go")}), NO_TESTS])
        s = self.go(self.make())
        self.assertEqual((s["status"], [t["revisions"] for t in s["tasks"]], (self.root / "a.txt").read_text()), ("done", [1, 0], "2\n"), s["error"])
        self.assertEqual(self.versions(s), [("A", None), ("B", None), ("A: corrections", True)])
        self.assertEqual([bool(c.get("mended")) for c in s["commits"]], [True, True, False])
        self.assertEqual(self.git("log", "--format=%s", "-3").splitlines(), ["fix(api): add a", "Add b", "feat(api): add a"])
        [fix] = [c for c in self.calls() if "SH: echo 2 > a.txt" in c["prompt"] and "--resume" in c["args"]]
        self.assertIn("is in the product, so that the others could go on, but it isn't approved yet", fix["prompt"])
        self.assertEqual(s["commits"][-1]["whole"], True)

    def test_stopped_while_it_is_tested(self):
        """Its agent was done, so nobody starts over when the run goes on."""
        self.replies(plan=[plan(task("a", "SH: echo 1 >> a.txt"))], review=[{**OK, "SH": f"touch $FAKE/asked; {self.until('never')}"}, OK])
        orch = self.make()

        async def main():
            job = asyncio.create_task(orch.execute())
            while not (self.fake / "asked").exists():
                await asyncio.sleep(0.02)
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)
        asyncio.run(within(main(), 60))
        self.store.close()
        a = orch.s["tasks"][0]
        self.assertEqual((orch.s["status"], a["status"], a["ours"], bool(a["sha"])), ("stopped", "pending", True, True))
        s = self.go(self.resume(orch.s))
        self.assertEqual((s["status"], (self.root / "a.txt").read_text(), self.versions(s)), ("done", "1\n", [("A", True)]), s["error"])
        self.assertEqual(len([c for c in self.calls() if "--json-schema" not in c["args"]]), 1)

    def test_corrections_wait_for_a_place(self):
        """Once its work is in, an agent makes room for the next task. So what is sent back waits until there is room again, and goes before what hasn't started."""
        alone = lambda x, then="true": f"mkdir $FAKE/busy || touch $FAKE/both; echo {x} >> $FAKE/order; {then}; rmdir $FAKE/busy; echo {x} >> {x[0]}.txt"
        self.replies(plan=[plan(task("a", f"SH: {alone('a')}"), task("b", f"SH: {alone('b', 'touch $FAKE/go; ' + self.until('back') + '; sleep 1')}", deps=["a"]), task("c", f"SH: {alone('c')}", deps=["a"]))],
                     review=[self.no(f"SH: {alone('a2')}", SH=self.until("go")), OK])
        s = self.go(self.signal(self.make(max_agents=1), back=("a", "sent back")))
        self.assertEqual((s["status"], (self.fake / "order").read_text().split(), (self.fake / "both").exists()), ("done", ["a", "b", "a2", "c"], False), s["error"])
        self.assertEqual((self.root / "a.txt").read_text().split(), ["a", "a2"])

    def test_code_nobody_has_tested_never_lands(self):
        """If others need it there, it gets its tests at the end. Without, nothing lands."""
        work, real = lambda n: plan(task("a", f"SH: echo 'x = {n}' > a.py"), {**task("b", f"SH: echo {n} > b.txt", deps=["a"]), "difficulty": "easy"}), Orchestrator.design_tests

        async def design(self_, t, wt, *args, **kw):
            if t["id"] == "a" and wt.name == "a":
                while not self_.task("b")["started"]:
                    await asyncio.sleep(0.02)
                raise faults.RunFailed("no usable tests")
            return await real(self_, t, wt, *args, **kw)
        for n, last, status in ((1, tests("a.sh", "test -f a.py"), "done"), (2, NO_TESTS, "partial")):
            self.again(plan=[work(n)], tests=[*only(WHOLE, tests(f"all{n}.sh", "true")), *only("A", last), NO_TESTS])
            with mock.patch.object(Orchestrator, "design_tests", design):
                s = self.go(self.make())
            self.assertEqual((s["status"], self.git("show", "HEAD:a.py"), self.by_id(s)["a"]["status"]), (status, "x = 1", "done" if n == 1 else "failed"), s["error"])
        self.assertIn("a.sh", self.files())
        self.assertTrue(any("nobody has tested them, so it can't land like this: A" in c["prompt"] for c in self.calls()))

    def test_time_is_up(self):
        """What is in the product by then counts. It's only said that it wasn't approved."""
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))], review=[{**OK, "SH": f"touch $FAKE/asked; {self.until('never')}"}], final=[DONE])
        orch = self.make(minutes=60)
        s = self.drive(orch, (lambda: (self.fake / "asked").exists(), lambda: orch.s.update(deadline=time.time() - 1)))
        self.assertEqual((s["status"], s["tasks"][0]["status"], self.files(s["integ"]), self.versions(s)[0][0]), ("partial", "cancelled", ["a.txt"], "A"), s["error"])
        self.assertIn("In the product, but never approved: A.", s["result"])

    def test_what_comes_at_the_end_begins_early(self):
        """QA looks at it while the last review still runs, and what it says counts as long as nothing new comes in."""
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), task("b", f"SH: {self.until('first')}; echo 1 > b.txt"))], review=[OK, {**OK, "SH": self.until("go")}],
                     qa=[{**TeamworkTests.report, "problems": [], "SH": "touch $FAKE/go"}])
        s = self.go(self.signal(self.make(qa="always"), first=("a", "tested and approved")))
        self.assertEqual(s["status"], "done", s["error"])
        asked = [i for i, c in enumerate(self.calls()) if "You are the QA engineer" in c["prompt"]]
        self.assertEqual(len(asked), 1)
        self.assertLess(self.at("", "tries out the result like a user would"), self.at("b", "approved: fine"))  # which waits for something that only QA does

    def test_too_early_after_all(self):
        """Something new comes in, so QA looks at it again once that is done."""
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), task("b", "SH: echo 1 > b.txt"))], review=[OK, {**OK, "SH": self.until("go")}, OK],
                     qa=[{**TeamworkTests.report, "problems": [], "SH": f"touch $FAKE/asked; {self.until('never')}"}, {**TeamworkTests.report, "problems": [], "summary": "all of it"}],
                     steer=[{**STEER, **staffed([task("c", "SH: echo 1 > c.txt; touch $FAKE/go")])}])
        orch = self.make(qa="always")
        s = self.drive(orch, (lambda: (self.fake / "asked").exists(), lambda: orch.submit("message", "add c")))
        self.assertEqual((s["status"], self.files(), s["qa"]["summary"]), ("done", ["a.txt", "b.txt", "c.txt"], "all of it"), s["error"])
        self.assertEqual(len([c for c in self.calls() if "You are the QA engineer" in c["prompt"]]), 2)


class TakenOutTests(Early):
    """What was never approved doesn't stay in the product, unless others need it there."""

    def test_what_never_passes_comes_out_again(self):
        """With everything it did, also to files of others. It's kept, and can be finished later."""
        commit_files(self, seed_DOT_txt="0\n")
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), task("b", f"SH: {self.until('go')}; echo 1 > b.txt; echo 1 >> seed.txt"), task("c", "SH: echo 1 > c.txt", deps=["b"]))],
                     review=[{**OK, "SH": "touch $FAKE/go"}, self.no("SH: echo 2 >> b.txt")], final=[{**DONE, "done": False}])
        orch = self.make(max_revisions=1, max_handovers=0)
        real = orch.launch
        orch.launch = lambda: real() if not (b := orch.task("b")) or not b.get("sha") or b["status"] not in O.OPEN else None  # nobody is free to go on with C meanwhile
        s = self.go(orch)
        t = self.by_id(s)
        self.assertEqual((s["status"], {i: x["status"] for i, x in t.items()}), ("partial", {"a": "done", "b": "failed", "c": "blocked"}), s["error"])
        self.assertEqual(self.versions(s), [("A", True), ("B", None), ("B: taken out again", True)])
        self.assertEqual((self.files(s["integ"]), self.git("show", f"{s['integ']}:seed.txt")), (["a.txt", "seed.txt"], "0"))
        self.assertEqual((t["b"]["sha"], t["b"]["kept_branch"]), ("", f"agentos/{s['id']}/b"))
        self.assertEqual([self.git("show", f"{t['b']['kept_branch']}:{f}").split() for f in ("b.txt", "seed.txt", "a.txt")], [["1", "2"], ["0", "1"], ["1"]])
        self.assertIn("out of the product again: B. It was never approved. Its work is kept on", " ".join(self.said("step")))
        self.assertNotIn("never approved", s["result"])
        self.assertEqual(self.files("HEAD"), ["seed.txt"])  # a run that isn't complete doesn't land
        self.again(review=[OK], final=[DONE])
        s = self.go(self.resume(s))
        self.assertEqual((s["status"], self.files(), self.versions(s)[-2:]), ("done", ["a.txt", "b.txt", "c.txt", "seed.txt"], [("B", True), ("C", True)]), s["error"])
        self.assertEqual(self.git("show", "HEAD:seed.txt").split(), ["0", "1"])

    def test_it_stays_if_others_have_built_on_it(self):
        """Then it's for the last review to say what becomes of it."""
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), task("b", "SH: cat a.txt > b.txt; touch $FAKE/go", deps=["a"]))], review=[*only("A", self.no("never", SH=self.until("go"))), OK])
        s = self.go(self.make(max_revisions=0, max_handovers=0))
        t = self.by_id(s)["a"]
        self.assertEqual((s["status"], t["status"], t["error"], t["kept_branch"], self.files()), ("done", "done", "", "", ["a.txt", "b.txt"]), s["error"])
        self.assertIn("it stays in the product, because others have built on it", " ".join(self.said("warn")))
        self.assertIn("approved after all, in the last review", self.said("review"))
        [last] = [c["prompt"] for c in self.calls() if "The current directory has the combined" in c["prompt"]]
        self.assertIn("- This is in the product, but it was never approved: A.", last)
        self.assertEqual(self.git("branch", "--format=%(refname:short)"), "main")
        self.again(plan=[plan(task("a", "SH: echo 2 > a.txt"), task("b", "SH: cat a.txt > b.txt", deps=["a"]))], final=[{**DONE, "done": False}], review=[*only("A", self.no("never", SH=self.until("went"))), OK])
        s = self.go(self.signal(self.make(max_revisions=0, max_handovers=0), went=("b", "started: B")))
        self.assertEqual((s["status"], self.by_id(s)["a"]["status"], self.git("show", "HEAD:a.txt")), ("partial", "failed", "1"), s["error"])
        self.assertIn("In the product, but never approved: A.", s["result"])

    def test_it_stays_if_others_need_it(self):
        """Even if they never said so: then a test of theirs or the project's own check fails without it, or what they changed is in the way."""
        commit_files(self, seed_DOT_txt="0\n")
        need = [(dict(), "the tests of \"B\" fail without it", "echo 1 > b.txt", tests("b.sh", "test -f a.txt")),
                (dict(verify="test ! -f b.txt || test -f a.txt"), "the project's own check fails without it: test ! -f b.txt || test -f a.txt", "echo 1 > b.txt", NO_TESTS),
                (dict(), "what was merged after it changes the same places", "echo b >> seed.txt", NO_TESTS)]
        for n, (kw, why, work, own) in enumerate(need):
            with self.subTest(why):
                for f in self.fake.glob("in"):
                    f.unlink()
                self.again(plan=[plan(task("a", "SH: echo 1 > a.txt; echo a >> seed.txt"), task("b", f"SH: {self.until('in')}; {work}"), **kw)],
                           tests=[*only("B", own), NO_TESTS], review=[*only("A", self.no("never", SH=self.until("over"))), OK], work=["true"], final=[{**DONE, "done": False}])
                (self.fake / "over").unlink(missing_ok=True)
                s = self.go(self.signal(self.make(max_revisions=0, max_handovers=0), **{"in": ("a", "merged: A"), "over": ("b", "tested and approved")}))
                t = self.by_id(s)["a"]
                self.assertEqual((s["status"], t["status"], t["stays"], bool(t["sha"]), (self.git("show", f"{s['integ']}:a.txt"))), ("partial", "failed", why, True, "1"), s["error"])

    def test_cancelled_while_it_is_reviewed(self):
        """It comes out too, and nobody waits for that."""
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), task("b", f"SH: {self.until('go')}; echo 1 > b.txt"))], review=[{**OK, "SH": f"touch $FAKE/begun; {self.until('never')}"}, OK], steer=[{**STEER, "cancel": ["a"]}])
        orch = self.make()
        s = self.drive(orch, ((self.fake / "begun").exists, lambda: orch.submit("message", "drop a")),
                       (lambda: self.by_id(orch.s)["a"]["status"] == "cancelled" and not self.by_id(orch.s)["a"]["sha"], lambda: (self.fake / "go").touch()))
        self.assertEqual((s["status"], self.files(), self.versions(s)), ("done", ["b.txt"], [("A", None), ("A: taken out again", True), ("B", True)]), s["error"])
        self.assertEqual(self.git("show", f"{self.by_id(s)['a']['kept_branch']}:a.txt"), "1")
        self.assertEqual(orch.leaving, set())

    def test_stopped_before_it_was_out(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), task("b", "SH: echo 1 > b.txt"))])
        s = self.go(self.make(land="manual"))
        a = self.by_id(s)["a"]
        a.update(status="cancelled", error=O.DROPPED, approved="")
        self.store.save()
        s = self.go(self.resume(s))
        self.assertEqual((s["status"], self.files(), self.by_id(s)["a"]["sha"]), ("done", ["b.txt"], ""), s["error"])

    def test_cut_off_while_it_is_taken_out(self):
        """Once the project has moved, that is written down. And before that, nothing has happened."""
        for where, out in (("take_out", False), ("advance", True), ("keep_whole", True)):
            with self.subTest(where):
                orch = self.make(merge="checked", land="manual")
                self.again(plan=[plan(task("a", "SH: date > a.txt"), task("b", "SH: date > b.txt"))], review=[OK])
                s = self.go(orch)
                self.stores[-1].state.update(status="running", ended=None)
                a, real, began, go = self.by_id(s)["a"], getattr(g, where), threading.Event(), threading.Event()

                def slow(*args, **kw):
                    began.set()
                    go.wait(20)
                    return real(*args, **kw)

                async def main():
                    orch.leaving.add("a")
                    job = asyncio.create_task(orch.give_up(a))
                    while not began.is_set():
                        await asyncio.sleep(0.02)
                    job.cancel()
                    await asyncio.sleep(0.1)
                    go.set()
                    await asyncio.gather(job, return_exceptions=True)
                with mock.patch.object(g, where, slow):
                    asyncio.run(within(main(), 60))
                self.assertEqual((self.files(s["integ"]), bool(a["sha"]), s["commits"][-1].get("what", ""), orch.leaving), (["b.txt"], False, "out", set()) if out else (["a.txt", "b.txt"], True, "", set()))
                self.assertEqual(self.git("rev-parse", s["integ"]), s["commits"][-1]["sha"])
                self.assertFalse((orch.home / "_out").exists())
                if out:
                    self.assertEqual(self.files(a["kept_branch"]), ["a.txt", "b.txt"])

    def test_going_back_to_before_the_corrections(self):
        """Then it's tested and reviewed again, because it was only approved with them."""
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), task("b", "SH: echo 1 > b.txt; touch $FAKE/go", deps=["a"]))], review=[*only("A", self.no("SH: echo 2 > a.txt", SH=self.until("go")), OK), OK])
        orch = self.make(land="manual")
        s = self.go(orch)
        self.assertEqual(self.versions(s), [("A", None), ("B", None), ("A: corrections", True)], s["error"])
        orch.go_back(s["commits"][0])
        t = self.by_id(s)
        self.assertEqual([(t[i]["status"], t[i]["sha"]) for i in "ab"], [("pending", s["commits"][0]["sha"]), ("cancelled", "")])
        self.store.save()
        self.again(review=[self.no("SH: echo 3 > a.txt"), OK])
        s = self.go(self.resume(s))
        self.assertEqual((s["status"], self.git("show", "HEAD:a.txt"), self.git("show", "HEAD:b.txt")), ("done", "3", "1"), s["error"])


class FileTests(Base):
    """What people attach to a message reaches every agent, and stays out of the project."""

    def keep(self, name, data=b"hello"):
        return files.save(self.root / files.PLACE, name, io.BytesIO(data), len(data))

    def test_names(self):
        for name, want in (("a.png", "a.png"), ("../../etc/passwd", "passwd"), ("C:\\x\\b.txt", "b.txt"), (".env", "env"), ("..", "file"), ("", "file"), ("a\nb\0.txt", "a_b_.txt"), ("con.txt", "_con.txt"),
                           ("our  plan (1).pdf ", "our plan (1).pdf"), ("a:b|c`.md", "a_b_c_.md"), ("Za\u0308hler.png", "Zähler.png"), ("x" * 300 + ".tar.gz", "x" * 80 + ".gz"), ("日本.png", "日本.png")):
            self.assertEqual(files.clean(name), want, name)
            self.assertEqual(files.clean(want), want)

    def test_keeping(self):
        self.assertEqual([self.keep("a.txt"), self.keep("a.txt", b"other"), self.keep("a.txt")], ["a.txt", "a-2.txt", "a-3.txt"])
        place = self.root / files.PLACE
        self.assertEqual((place / "a.txt").read_bytes(), b"hello")
        for data, size in ((b"", 0), (b"abc", 5), (b"abc", files.ONE + 1)):
            with self.assertRaises(files.Refused):
                files.save(place, "b.txt", io.BytesIO(data), size)
        with mock.patch.object(files, "ALL", 16), self.assertRaises(files.Refused):
            self.keep("b.txt")
        self.assertEqual(sorted(p.name for p in place.iterdir()), ["a-2.txt", "a-3.txt", "a.txt"])  # and nothing half done

    def test_the_dashboard_finds_its_parts(self):
        here, scripts = Path(files.__file__).parent, ("board.js", "leads.js", "stage.js", "product.js", "event.js")
        page, *parts = ((here / f).read_text(encoding="utf-8") for f in ("ui.html", *scripts))
        board, code = parts[0], page + "".join(parts)
        ids = set(re.findall(r'\bid="([\w-]+)"', page)) | set(re.findall(r'\.id = "([\w-]+)"', code)) | {"hits"} | {f"tab-{k}" for k in re.findall(r"(\w+): ", re.search(r"const TABS = \{(.*?)\}", board)[1])}
        self.assertEqual(set(re.findall(r'\$\("([\w-]+)"\)', code)) - ids, set())
        order = [page.index(f'src="{f}"') for f in scripts] + [page.index(f"{f}()") for f in ("stageStart", "boardStart")]
        self.assertEqual(order[:5], sorted(order[:5]))  # each uses the ones before it
        self.assertLess(order[4], min(order[5:]))
        whole = server.window().decode()
        self.assertEqual(re.findall(r'<script src|<link rel="stylesheet', whole), [])  # it comes in one piece, so nothing of it can get lost on the way
        for f in (*scripts, "board.css"):
            part = (here / f).read_text(encoding="utf-8")
            self.assertIn(part, whole)
            self.assertEqual(re.findall(r"(?i)</(?:script|style)|<!--", part), [], f)  # that would end it in the middle
        ours = [n for text in (page, *parts) for n in {m[1] or m[2] for m in re.finditer(r"^(?:async )?function\*? (\w+)|^(?:const|let) (\w+)", text, re.M)}]
        self.assertEqual({n for n in ours if ours.count(n) > 1}, set())  # all of them are one program, and a name that's there twice stops all of it

    def test_in_a_message(self):
        for text in ("Use this", "two\n\nparts"):
            self.assertEqual(files.split(files.attach(text, ["a b.png", "c.pdf"])), (text, ["a b.png", "c.pdf"]))
        self.assertEqual(files.split(files.attach("", ["a.png"])), ("Look at the attached files.", ["a.png"]))
        self.assertEqual(files.attach("x", []), "x")
        self.assertEqual(files.split(f"x\n\n{files.HEAD}\n- /etc/passwd")[1], [])
        page = (Path(files.__file__).parent / "ui.html").read_text(encoding="utf-8")
        self.assertIn(re.escape(files.HEAD[:26]).replace("\\ ", " "), page)  # which leaves that line out
        self.assertIn(files.PLACE.replace(".", "\\.").replace("/", "\\/"), page)

    def test_every_agent_can_open_them(self):
        self.keep("logo.svg", b"<svg/>")
        self.keep("late.txt", b"later")
        self.keep("secret.txt")  # never sent
        cat = "SH: ls .agentos/files > seen-{0}.txt; cp .agentos/files/{1} {1}"
        self.replies(plan=[plan(task("a", cat.format("a", "logo.svg")), task("slow", "SH: sleep 3; echo 1 > slow.txt"))], steer=[{**STEER, "reply": "ok", **staffed([task("b", cat.format("b", "late.txt"))])}])
        orch = self.make(goal=files.attach("Build it", ["logo.svg"]))

        async def main():
            job = asyncio.create_task(orch.execute())
            while orch.s["status"] != "running":
                await asyncio.sleep(0.05)
            orch.submit("message", files.attach("And this", ["late.txt"]), "Bo")
            await within(job, 40)
        asyncio.run(main())
        s = orch.s
        self.assertEqual((s["status"], s["files"]), ("done", ["logo.svg", "late.txt"]), s["error"])
        self.assertEqual((self.root / "logo.svg").read_text(), "<svg/>")
        self.assertEqual((self.root / "late.txt").read_text(), "later")
        self.assertEqual((self.root / "seen-b.txt").read_text().split(), ["late.txt", "logo.svg"])
        self.assertEqual(self.git("ls-files", ".agentos"), "")
        said = next(e for e in orch.store.events if e["kind"] == "chat" and e.get("files"))
        self.assertEqual((said["text"], said["files"], said["by"]), ("you: And this", ["late.txt"], "Bo"))
        self.assertTrue(any("Files the user attached" in c["prompt"] and ".agentos/files/logo.svg" in c["prompt"] for c in self.calls()))

    def test_they_travel_to_a_teammates_computer_but_not_back(self):
        self.keep("a.txt")
        self.git("config", "core.autocrlf", "false")
        self.make()
        there = self.root.parent / "there"
        self.git("worktree", "add", "-q", str(there), "-b", "x")
        files.hand_out(self.root, there, ["a.txt", "gone.txt"])
        self.assertEqual(files.travelling(there), [".agentos/files/a.txt"])
        base = lend.snapshot(there)
        self.assertIn(".agentos/files/a.txt", self.git("ls-tree", "-r", "--name-only", base).split())
        self.assertIn(".agentos/files/a.txt", [f["path"] for f in lend.files_of(there, base)])
        result = lend.with_changes(there, base, [{"path": ".agentos/files/a.txt", "data": "eA=="}, {"path": "new.txt", "data": "eA=="}])
        lend.bring_in(there, base, result)
        self.assertEqual(((there / ".agentos/files/a.txt").read_text(), (there / "new.txt").read_text()), ("hello", "x"))
        self.assertEqual(subprocess.run(["git", "diff", "--cached", "--name-only"], cwd=there, capture_output=True, text=True).stdout.split(), ["new.txt"])
        with mock.patch.object(files, "LENT", 3):
            self.assertEqual(files.travelling(there), [])

    def test_sending_them(self):
        self.make()
        sent = []
        dash = Dashboard(self.store, 0, lambda *a: sent.append(a), host="Ana", again=self.root / ".agentos" / "live.json")
        self.addCleanup(dash.close)
        dash.share._open_tunnel = lambda port: f"http://127.0.0.1:{port}"
        dash.share.start("internet")

        def call(base, token, path, data, **headers):
            req = urllib.request.Request(base + path, data, {"X-Token": token, **headers})
            try:
                with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=10) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                with e:
                    return e.code, json.loads(e.read())
        say = lambda at, **d: call(*at, "/api/message", json.dumps(d).encode())
        put = lambda at, name, data=b"hi": call(*at, "/api/upload", data, **{"X-File": urllib.parse.quote(name)})
        base, invite = dash.share.state["team"].split("/#")
        bo = (base, call(base, invite, "/api/join", b'{"name": "Bo"}')[1]["token"])
        host = (dash.base, dash.token)
        self.assertEqual(put(host, "../Zähler 1.png"), (200, {"name": "Zähler 1.png"}))
        self.assertEqual(put(bo, "Zähler 1.png", b"\0\xff" * 300_000), (200, {"name": "Zähler 1-2.png"}))
        self.assertEqual((self.root / files.PLACE / "Zähler 1-2.png").stat().st_size, 600_000)
        self.assertEqual(say(bo, text="Use it", files=["Zähler 1-2.png"])[0], 200)
        self.assertEqual(say(host, text="", files=["Zähler 1.png"])[0], 200)
        self.assertEqual(sent, [("message", files.attach("Use it", ["Zähler 1-2.png"]), "Bo"), ("message", files.attach("", ["Zähler 1.png"]), "")])
        for wrong in (["nope.txt"], ["../live.json"], "x", [1], ["Zähler 1.png"] * 21, [""]):
            self.assertEqual(say(host, text="x", files=wrong)[0], 400, wrong)
        self.assertEqual(say(host, text="", files=[])[0], 400)
        self.assertEqual(put(host, "empty.txt", b"")[0], 400)
        self.assertEqual(call(base, "wrong", "/api/upload", b"x")[0], 403)
        guest = next(iter(dash.share.guests.values()))
        dash.share.allow(guest.id, ["approve"])
        self.assertIn("permission", put(bo, "x.txt")[1]["error"])
        dash.send = None
        self.assertEqual(put(host, "x.txt")[0], 400)
        self.assertEqual(len(list((self.root / files.PLACE).iterdir())), 2)

    def test_whoever_is_refused_gets_to_hear_why(self):
        """Hanging up on someone who is still sending can cost them the answer, on Windows at least. So it only comes when everything is in."""
        self.make()
        dash = Dashboard(self.store, 0, None, again=self.root / ".agentos" / "live.json")  # nothing can be sent to this one
        self.addCleanup(dash.close)
        app = desktop.App()
        self.addCleanup(app.close)

        def send(at, path, token, size, wait=0.3):
            with socket.create_connection(("127.0.0.1", int(at.rsplit(":", 1)[1])), timeout=10) as s:
                s.sendall(f"POST {path} HTTP/1.0\r\nX-Token: {token}\r\nX-File: a.txt\r\nContent-Length: {size}\r\n\r\n".encode())
                s.settimeout(wait)
                early = False
                with contextlib.suppress(TimeoutError):
                    early = bool(s.recv(1, socket.MSG_PEEK))
                s.settimeout(10)
                if not early:
                    s.sendall(b"x" * size)
                return early, s.makefile("rb").read().decode()
        for at, path, token, size, code, why in (
                (dash.base, "/api/upload", dash.token, 3, 400, "not active"), (dash.base, "/api/upload", dash.token, 30_000_000, 400, "not active"), (dash.base, "/api/message", dash.token, 200_000, 400, "bad request"),
                (dash.base, "/api/upload", "wrong", 90_000, 403, "bad token"), (app.base, "/api/new", "wrong", 9000, 403, "bad token")):
            early, answer = send(at, path, token, size)
            self.assertEqual((early, answer.split()[1]), (False, str(code)), (path, size))
            self.assertIn(why, answer)
        self.assertEqual([send(dash.base, "/api/upload", who, size, wait=20)[0] for who, size in (("wrong", 200_000), (dash.token, 200_000_000))], [True, True])  # there are limits

    def test_from_the_terminal(self):
        pdf, text = self.root.parent / "brief.pdf", self.root.parent / "more.txt"
        pdf.write_bytes(b"%PDF\xff\xfe")
        text.write_text("Make it blue")
        self.replies(plan=[plan(task("a", "SH: cp .agentos/files/brief.pdf in.pdf"))])
        run = lambda *a: subprocess.run([sys.executable, "-m", "agentos", *a], cwd=self.root, capture_output=True, encoding="utf-8", stdin=subprocess.DEVNULL, timeout=60)
        p = run("run", "--yes", "--no-open", "-f", str(pdf), "-f", str(text))
        self.assertEqual((self.root / "in.pdf").read_bytes(), b"%PDF\xff\xfe", p.stdout + p.stderr)
        self.assertTrue(Store.peek(O.latest_run(self.root))["goal"].startswith("Make it blue"))
        self.assertIn("no active run", run("say", "-f", str(pdf)).stderr)
        self.assertIn("can't", run("run", "x", "-f", "nowhere.pdf").stderr)
        self.assertIn("brief.pdf", run("clean", "--yes").stdout)
        self.assertEqual(list((self.root / files.PLACE).iterdir()), [])


class AuditTests(Base):
    """Reading lock files and coverage reports, and asking about vulnerabilities, here answered by a server of our own."""

    def setUp(self):
        super().setUp()
        asked = self.asked = []
        holes = {("npm", "lodash", "4.17.20"): ["GHSA-1", "CVE-X"], ("PyPI", "Jinja2", "2.10"): ["PYSEC-1"], ("npm", "evil", "1.0.0"): ["MAL-1"]}
        fixed = lambda eco, name, *v: [{"package": {"ecosystem": eco, "name": name}, "ranges": [{"type": "SEMVER", "events": [{"introduced": "0"}, *({"fixed": x} for x in v)]}]}]
        details = {"GHSA-1": {"id": "GHSA-1", "aliases": ["CVE-X"], "summary": "Command injection", "database_specific": {"severity": "HIGH"}, "affected": fixed("npm", "lodash", "4.17.21", "3.10.2")},
                   "CVE-X": {"id": "CVE-X", "aliases": [], "details": "same thing", "affected": []},
                   "PYSEC-1": {"id": "PYSEC-1", "details": "Sandbox escape\nmore", "affected": fixed("PyPI", "jinja2", "2.10.1")}, "MAL-1": {"id": "MAL-1", "summary": "steals keys"}}

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def answer(self, d):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(d).encode())

            def do_POST(self):
                q = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["queries"]
                asked.extend(q)
                self.answer({"results": [{"vulns": [{"id": i} for i in ids]} if (ids := holes.get((x["package"]["ecosystem"], x["package"]["name"], x["version"]))) else {} for x in q]})

            def do_GET(self):
                self.answer(details[self.path.rsplit("/", 1)[1]])
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        for p in (mock.patch.object(audit, "OSV", f"http://127.0.0.1:{srv.server_address[1]}"), mock.patch.dict(audit._known, clear=True)):
            p.start()
            self.addCleanup(p.stop)

    def test_lock_files(self):
        for name, text, want in (
            ("package-lock.json", '{"packages": {"": {"version": "1.0.0"}, "node_modules/a": {"version": "1.2.3"}, "node_modules/a/node_modules/@s/b": {"version": "2.0.0"}, "node_modules/me": {"link": true, "version": "1"}}}',
             {("npm", "a", "1.2.3"), ("npm", "@s/b", "2.0.0")}),
            ("package-lock.json", '{"dependencies": {"a": {"version": "1.0.0", "dependencies": {"b": {"version": "2.0.0"}}}}}', {("npm", "a", "1.0.0"), ("npm", "b", "2.0.0")}),
            ("yarn.lock", '# yarn\n\n"@s/b@^1.0.0", "@s/b@^1.1.0":\n  version "1.1.2"\n  resolved "x"\n\na@^2:\n  version "2.0.0"\n  dependencies:\n    c "^1"\n', {("npm", "@s/b", "1.1.2"), ("npm", "a", "2.0.0")}),
            ("yarn.lock", '"other@npm:a@^4":\n  version "4.0.0"\n\n' + "".join(f'p{i}@^1:\n  version "1.0.{i}"\n  resolved "x"\n  dependencies:\n' + '    q "^1"\n' * 9 + "\n" for i in range(3000)),
             {("npm", "a", "4.0.0"), *(("npm", f"p{i}", f"1.0.{i}") for i in range(3000))}),  # as long as real ones, and no slower
            ("yarn.lock", '"a@npm:^1.0.0":\n  version: 1.4.0\n  resolution: "a@npm:1.4.0"\n', {("npm", "a", "1.4.0")}),
            ("pnpm-lock.yaml", "lockfileVersion: '9.0'\n\npackages:\n\n  '@s/b@1.0.0':\n    resolution: {}\n\n  a@2.1.0(react@18.0.0):\n    resolution: {}\n\nsnapshots:\n\n  z@9.9.9:\n    x: 1\n", {("npm", "@s/b", "1.0.0"), ("npm", "a", "2.1.0")}),
            ("requirements-dev.txt", "# x\nflask==3.0.0 ; python_version > '3'\nJinja2[i18n] == 2.10\nrequests>=2\ndjango==4.*\n", {("PyPI", "flask", "3.0.0"), ("PyPI", "Jinja2", "2.10")}),
            ("poetry.lock", '[[package]]\nname = "a"\nversion = "1.0"\n', {("PyPI", "a", "1.0")}),
            ("uv.lock", '[[package]]\nname = "me"\nversion = "1.0"\nsource = { editable = "." }\n[[package]]\nname = "a"\nversion = "1.0"\nsource = { registry = "x" }\n', {("PyPI", "a", "1.0")}),
            ("Cargo.lock", '[[package]]\nname = "me"\nversion = "0.1.0"\n[[package]]\nname = "a"\nversion = "1.0.0"\nsource = "registry+x"\n', {("crates.io", "a", "1.0.0")}),
            ("go.mod", "module example.com/me\n\ngo 1.22\n\nrequire (\n\tgithub.com/a/b v1.2.3\n\tgolang.org/x/net v0.1.0 // indirect\n)\nrequire github.com/c/d v2.0.0+incompatible\nreplace (\n\tgithub.com/z/z v9.0.0 => ../z\n)\n",
             {("Go", "github.com/a/b", "1.2.3"), ("Go", "golang.org/x/net", "0.1.0"), ("Go", "github.com/c/d", "2.0.0+incompatible")}),
            ("Gemfile.lock", "GEM\n  remote: https://rubygems.org/\n  specs:\n    rack (2.0.1)\n      other (>= 1)\n\nPLATFORMS\n  ruby\n", {("RubyGems", "rack", "2.0.1")}),
            ("composer.lock", '{"packages": [{"name": "a/b", "version": "v1.0.0"}], "packages-dev": null}', {("Packagist", "a/b", "1.0.0")})):
            self.assertEqual(audit._reader("sub/" + name)(text), want, name)
        self.assertTrue(audit.manifest("web/package.json") and audit.manifest("requirements/prod.txt") and not audit.manifest("notes.txt"))

    def test_scan(self):
        (self.root / "requirements.txt").write_text("Jinja2==2.10\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "old")
        base = self.git("rev-parse", "HEAD")
        (self.root / "package-lock.json").write_text('{"packages": {"node_modules/lodash": {"version": "4.17.20"}, "node_modules/evil": {"version": "1.0.0"}, "node_modules/ok": {"version": "1.0.0"}}}')
        (self.root / "yarn.lock").write_text("")
        (self.root / "composer.lock").write_text("not json")
        self.git("add", "-A")
        self.git("commit", "-qm", "new")
        r = audit.scan(self.root, "HEAD", base)
        self.assertEqual((r["checked"], r["unread"]), (4, ["composer.lock"]))
        self.assertEqual([(v["package"], v["level"], v["fix"], v["new"], v["stop"]) for v in r["found"]],
                         [("evil", "critical", "", True, True), ("lodash", "high", "4.17.21", True, True), ("Jinja2", "unknown", "2.10.1", False, False)])
        self.assertIn("Fixed in 4.17.21", audit.about(r["found"][1]))
        n = len(self.asked)
        audit.scan(self.root, "HEAD", base)
        self.assertEqual(len(self.asked), n)  # looked up once

    def lock(self, version, name="lodash"):
        return "SH: echo '" + json.dumps({"packages": {f"node_modules/{name}": {"version": version}}}) + "' > package-lock.json"

    def test_a_dependency_with_a_hole_goes_back_once(self):
        self.replies(plan=[plan(task("a", self.lock("4.17.20")))])
        orch = self.make()
        s = self.go(orch)
        t = self.by_id(s)["a"]
        self.assertEqual((s["status"], t["revisions"], t["holes"]), ("done", 1, ["GHSA-1"]))  # it couldn't do without, and the orchestrator allowed it
        self.assertTrue(any("Fixed in 4.17.21" in c["prompt"] and "isn't merged yet" in c["prompt"] for c in self.calls()))
        self.assertTrue(any("1 known vulnerabilities, 1 of them added" in c["prompt"] for c in self.calls()))
        self.assertEqual([v["package"] for v in s["audit"]["found"]], ["lodash"])

    def test_malware_never_gets_in(self):
        self.replies(plan=[plan(task("a", self.lock("1.0.0", "evil")))])
        s = self.go(self.make(max_revisions=1, max_handovers=0))
        self.assertEqual((self.by_id(s)["a"]["status"], s["landed"]), ("failed", ""))

    def test_nobody_to_ask(self):
        self.replies(plan=[plan(task("a", self.lock("4.17.20")))])
        with mock.patch.object(audit, "OSV", "http://127.0.0.1:9"):
            s = self.go(self.make())
        self.assertEqual(s["status"], "done")
        self.assertTrue(any("NOT checked for known vulnerabilities" in c["prompt"] for c in self.calls()))

    def test_coverage_reports(self):
        src = self.root / "src"
        src.mkdir()
        (src / "a.py").write_text("1\n2\n3\n4\n")
        (self.root / "b.go").write_text("1\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "x")
        for name, text, want in (
            ("lcov.info", "SF:/work/src/a.py\nDA:1,3\nDA:2,0\nend_of_record\n", {"src/a.py": {1: True, 2: False}}),
            ("coverage.xml", '<?xml version="1.0" ?>\n<coverage><sources><source>/x/src</source></sources><packages><package><classes><class filename="a.py"><lines><line number="1" hits="1"/><line number="3" hits="0"/></lines></class></classes></package></packages></coverage>', {"src/a.py": {1: True, 3: False}}),
            ("coverage.json", '{"files": {"src\\\\a.py": {"executed_lines": [1], "missing_lines": [4]}}}', {"src/a.py": {1: True, 4: False}}),
            ("coverage-final.json", '{"/w/src/a.py": {"path": "/w/src/a.py", "statementMap": {"0": {"start": {"line": 2}}}, "s": {"0": 0}}}', {"src/a.py": {2: False}}),
            ("cover.out", "mode: set\nexample.com/me/b.go:1.2,2.3 1 1\n", {"b.go": {1: True, 2: True}}),
            ("coverage-summary.json", '{"total": {"lines": 3}}', {}), ("coverage.xml", '<!DOCTYPE x [<!ENTITY a "b">]><coverage/>', {}), ("coverage.txt", "hello", {})):
            path = self.root / name
            path.write_text(text)
            self.assertIn(path, audit.reports(self.root))
            self.assertEqual(audit.read_coverage(self.root, [path]), want, name)
        lines = {"a": {1: True, 2: False, 3: False, 7: False}, "b": {1: True}}
        self.assertEqual((audit.share(lines), audit.share(lines, {"a": {1, 2, 3, 7}}), audit.share(lines, {"c": {1}})), (40.0, 25.0, None))
        self.assertEqual(audit.gaps(lines, {"a": {2, 3, 7}}), ["a: 2-3, 7"])


class AdapterTests(Base):
    def test_readonly_and_autonomy_flags(self):
        cfg = config.load(None)
        for name, cli, readonly, guarded, yolo in [
            ("opus", "claude", "Read,Glob,Grep", "auto", "bypassPermissions"),
            ("astra", "codex", "read-only", "workspace-write", "--dangerously-bypass-approvals-and-sandbox"),
            ("neon", "gemini", "plan", "auto_edit", "yolo"),
            ("grok", "grok", "read_file,grep,list_dir", "auto", "--always-approve"),
        ]:
            def argv(**kw):
                return ADAPTERS[cli].build(cfg.agents[name], Turn("p", self.root, **kw), self.tmp)[0]
            self.assertIn(readonly, argv(readonly=True, autonomy="yolo"))
            self.assertNotIn(yolo, argv(readonly=True, autonomy="yolo"))
            self.assertIn(guarded, argv())
            self.assertIn(yolo, argv(autonomy="yolo"))

    def test_custom_command_agent(self):
        code = "import sys; print(open(sys.argv[1]).read()); print('done')"
        a = config.Agent("x", ["command"], command=[sys.executable, "-c", code, "{prompt_file}"])
        r = asyncio.run(run_agent(a, Turn("hello {model}", self.root), lambda *a: None))
        self.assertEqual((r.ok, r.text), (True, "hello {model}\ndone"))

    def test_what_a_session_has_used_is_counted_once(self):
        for name, cost in ("sonnet", 0.01), ("astra", 0):
            a, run = config.load(None).agents[name], lambda **kw: asyncio.run(run_agent(a, Turn("SH: true", self.root, **kw), lambda *a: None))
            first = run()
            second = run(session=first.session, before=first.total)
            third = run(session=first.session, before=second.total)
            self.assertEqual([(round(r.cost, 6), r.tokens) for r in (first, second, third)], [(cost, 10)] * 3)
            self.assertEqual((third.session, round(third.total[0], 6), third.total[1]), (first.session, 3 * cost, 30))
        # Until 2.1.277, Claude Code reported each turn by itself.
        r = adapters.Result(total=(0.05, 40), all_tokens=40)
        r.count((0.01, 30))
        self.assertEqual(r.cost, 0.05)
        # It may report more than once in a turn, when something in the background ends later.
        r = adapters.Result()
        for cost, tokens in ((0.02, 5), (0.03, 8)):
            ADAPTERS["claude"].parse({"type": "result", "total_cost_usd": cost, "usage": {"input_tokens": tokens}, "modelUsage": {"m": {"inputTokens": 20 + tokens}}}, r, None)
        r.count((0.01, 15))
        self.assertAlmostEqual(r.cost, 0.02)

    def test_nothing_gets_away_before_it_is_in_a_group(self):
        port = free_port()
        p = subprocess.Popen([*system.shell(), f"( {serving(self.tmp, port)}\n) 2>&1"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **system.Group.SPAWN)
        time.sleep(2)  # as if this computer was very busy just now
        group, there, until = system.Group(p.pid), lambda: rehearse.answers(f"http://127.0.0.1:{port}"), time.time() + 40
        try:
            while not there() and time.time() < until:
                time.sleep(0.05)
            self.assertTrue(there())
        finally:
            group.end()
        p.wait(10)
        while not system.WINDOWS and there() and time.time() < until:  # there, it's over when `end` is
            time.sleep(0.05)
        silent(self, port)

    def test_leftover_background_process_does_not_hang_us(self):
        start = time.time()
        ok, out = asyncio.run(run_shell("sleep 40 & echo hi", self.root))
        self.assertEqual((ok, out), (True, "hi"))
        self.assertLess(time.time() - start, 10)

    def test_timeout(self):
        ok, out = asyncio.run(run_shell("echo a; sleep 40", self.root, timeout=0.5))
        self.assertFalse(ok)
        self.assertIn("timed out", out)

    def test_arguments_survive_the_launcher(self):
        # On Windows these CLIs are .cmd files, and cmd.exe would mangle or even run parts of this.
        nasty = json.dumps({"a": 'q"uote & echo pwned | %PATH% ^ <x> é'})
        argv = system.resolve(["claude", nasty])
        code = "import sys, json; print(json.loads(sys.argv[1])['a'])"
        out = subprocess.run([sys.executable, "-X", "utf8", "-c", code, argv[-1]], capture_output=True, encoding="utf-8").stdout
        self.assertEqual(out.strip(), json.loads(nasty)["a"])
        self.assertFalse(argv[0].lower().endswith(".cmd"))

    def test_npm_launcher_is_seen_through(self):
        pkg = self.tmp / "npm" / "node_modules" / "@x" / "cli"
        pkg.mkdir(parents=True)
        (pkg / "cli.js").touch()
        (pkg / "real.exe").touch()
        shim = self.tmp / "npm" / "x.cmd"
        (self.tmp / "npm" / "node.exe").touch()
        shim.write_text('@ECHO off\nIF EXIST "%dp0%\\node.exe" (\n  SET "_prog=%dp0%\\node.exe"\n) ELSE (\n  SET "_prog=node"\n)\n'
                        'endLocal & goto #_undefined_# 2>NUL || title %COMSPEC% & "%_prog%"  "%dp0%\\node_modules\\@x\\cli\\cli.js" %*\n')
        self.assertEqual(system._shim_target(shim), [str(self.tmp / "npm" / "node.exe"), str(pkg / "cli.js")])
        shim.write_text('@ECHO off\n"%dp0%\\node_modules\\@x\\cli\\real.exe"   %*\n')
        self.assertEqual(system._shim_target(shim), [str(pkg / "real.exe")])
        shim.write_text("@echo off\necho hi\n")
        self.assertIsNone(system._shim_target(shim))

    def test_long_prompt_for_agy_goes_through_a_file(self):
        argv, _ = ADAPTERS["agy"].build(config.load(None).agents["neon"], Turn("é" * 20_000, self.root), self.tmp)
        self.assertLess(len(" ".join(argv)), 1000)
        self.assertEqual((self.root / ".agentos/prompt.md").read_text(encoding="utf-8"), "é" * 20_000)

    def test_error_kinds(self):
        for kind, text in ((faults.LIMITED, "You've hit your session limit"), (faults.LIMITED, "429 Too Many Requests"),
                           (faults.LIMITED, "RESOURCE_EXHAUSTED"), (faults.AUTH, "Error: Not logged in. Run `codex login`"),
                           (faults.AUTH, "API key not valid. Please pass a valid API key."), (faults.MODEL, "unknown model: zed"),
                           (faults.NETWORK, "getaddrinfo ENOTFOUND api.example.com"), (faults.NETWORK, "503 Service Unavailable"),
                           (faults.CONTEXT, "Prompt is too long"), (faults.CONTEXT, "maximum context length is 200000, limit reached"),
                           (faults.CRASH, "Segmentation fault"), (faults.CRASH, "FileNotFoundError: no such file")):
            self.assertEqual(faults.classify(text), kind, text)
        for text, wait in (("Try again in 20 minutes", 1200), ("retry after 30s", 30), ("resets in 2h 5m", 7500), ("limit reached", None),
                           ("rate limited. Please retry in 1.5 hours", 5400), ("Your quota will reset after 1h2m3s.", 3723), ("It resets on a Monday", None), ("resets 14:75pm", None), ("resets Foo 3, 9am", None)):
            self.assertEqual(faults.fault(text, kind=faults.LIMITED).wait, wait, text)
        self.assertAlmostEqual(faults.wait_time(f"usage limit reached|{int(time.time()) + 600}"), 600, delta=5)

    def test_when_a_limit_is_back(self):
        utc, here = timezone.utc, None
        for now, text, wait in (((2026, 12, 29, 15, 53, 30, 0, utc), "You've hit your 5-hour limit \u00b7 resets 4:50pm (UTC)", 56.5), ((2026, 12, 29, 23, 30, 0, 0, utc), "Your limit will reset at 2am (UTC).", 150),
                                ((2026, 12, 29, 16, 50, 20, 0, utc), "resets 4:50pm (UTC)", 0), ((2026, 12, 29, 9, 0, 0, 0, utc), "You've hit your weekly limit \u00b7 resets Jan 2, 9am (UTC)", 4 * 24 * 60),
                                ((2026, 12, 29, 9, 0, 0, 0, utc), "resets Jan 2, 2027, 12:30pm (UTC)", 4 * 24 * 60 + 210), ((2026, 6, 1, 23, 0, 0, 0, here), "You've hit your usage limit. Try again at 12:05 AM.", 65),
                                ((2026, 6, 1, 9, 0, 0, 0, here), "or try again at Jun 2nd, 2026 9:00 AM.", 24 * 60), ((2026, 6, 1, 9, 0, 0, 0, here), "Access resets at 9:30\u202fAM GMT+1.", 30),
                                ((2026, 6, 1, 9, 0, 0, 0, here), "resets 9:30am (Nowhere/Atall)", 30)):
            class Clock(datetime):
                @classmethod
                def now(cls, zone=None):
                    return cls(*now)
            with mock.patch.object(faults, "datetime", Clock):
                self.assertEqual(faults.wait_time(text), wait * 60, text)
        try:
            place = faults.ZoneInfo("Asia/Tokyo")
        except LookupError:
            return  # Windows knows no places
        there = datetime.now(place) + timedelta(hours=3)
        self.assertAlmostEqual(faults.wait_time(f"resets {there:%I:%M%p} (Asia/Tokyo)".replace(" 0", " ")), 3 * 3600, delta=61)

    def test_extract_json(self):
        self.assertEqual(extract_json('Sure {x}:\n```json\n{"a": {"b": 1}}\n```'), {"a": {"b": 1}})
        self.assertIsNone(extract_json("nope {"))

    def test_empty_is_empty_however_it_is_written(self):
        for said in ('""', "''", " “” ", "``", "(empty)", "Empty", "None", '"none"', "N/A", "null", "Nothing.", None):
            got = emptied({**DONE, "fix_tests": said, "rollback": said}, P.FINAL)
            self.assertEqual((got["fix_tests"], got["rollback"]), ("", ""), said)
        for said in ("npm test", "none of the tests can run", 'echo ""', "nothing.py", "", "true"):
            self.assertEqual(emptied({"fix_check": said}, P.FINAL), {"fix_check": said})
        self.assertEqual(emptied({"talk_with": ["none"], "feedback": "None"}, P.REVIEW), {"talk_with": [], "feedback": "None"})
        got = emptied({"head": "none", "tasks": [task("a", "x", verify='""')], "team": []}, P.leading(P.PLAN, ["opus"]))
        self.assertEqual((got["head"], got["tasks"][0]["verify"], got["team"]), ("none", "", []))


class CommandLineTests(Base):
    """The real program in its own process, as a user would start it."""

    def start(self, *args, **kw):
        flags = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if system.WINDOWS else {}
        return subprocess.Popen([sys.executable, "-m", "agentos", *args], cwd=self.root, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", **flags, **kw)

    def run_cli(self, *args):
        p = self.start(*args)
        out, _ = p.communicate(timeout=60)
        return p.returncode, out

    def test_init_doctor_run_status(self):
        code, out = self.run_cli("init")
        self.assertEqual(code, 0, out)
        self.assertEqual(out.count("installed"), 2 + 6, out)  # two hooks, six agents
        self.assertIn("claude: working", self.run_cli("doctor", "--ping")[1])
        alone = plan(task("a", "SH: echo 1 > a.txt"))  # the project's own settings leave it open how many orchestrators there are
        self.replies(plan=[{**alone, "leads": [], "head": "none", "own_part": "", "lines": [], "team": [{**m, "leads": []} for m in alone["team"]], "tasks": [{**t, "lead": ""} for t in alone["tasks"]]}])
        code, out = self.run_cli("run", "--yes", "--no-open", "-o", "openai", "build — it")
        self.assertEqual(code, 0, out)
        self.assertIn("landed on main", out)
        self.assertIn("a-dev", self.run_cli("status")[1])
        code, out = self.run_cli("watch", "a-dev")
        self.assertIn("a-dev expert (sonnet)", out)
        self.assertIn("The run has ended: done", out)
        self.assertEqual(self.run_cli("watch", "nobody")[0], 1)

    def test_a_race_from_the_command_line(self):
        """With --yes nobody may be there to pick one, so the orchestrator does. What is put aside doesn't count as work that is missing."""
        self.run_cli("init")
        own = {"owner": "builder", "model": "", "ask_first": False, "minutes": 3, "difficulty": "easy", "lead": ""}
        self.replies(pick=[{"pick": "race-b", "why": "It works."}], rest=[{**REST, "tasks": [{**task("more", "touch b.txt"), **own}]}])
        code, out = self.run_cli("run", "--yes", "--no-open", "--race", "opus,sonnet", "SH: [ -f a.txt ] || echo 1 > a.txt; echo 1 >> more.txt")
        self.assertEqual(code, 0, out)
        for says in ("2 builders each make the whole first version at the same time, on opus and sonnet", "done: 2/2 tasks merged", "landed on main"):
            self.assertIn(says, out)
        self.assertEqual(sum(c["prompt"].startswith("You build the whole first version of a product") for c in self.calls()), 2)
        code, out = self.run_cli("run", "--yes", "--no-open", "--race", "4", "x")
        self.assertEqual((code, "there can be 1 to 3 versions at the same time" in out), (1, True), out)

    def test_who_builds_a_version(self):
        cfg = config.load(self.root)
        usual = cli.versions(cfg)
        for said, want in ((None, (None, "")), ("", ({"many": usual, "on": []}, "")), ("1", ({"many": 1, "on": []}, "")), ("opus,astra", ({"many": 2, "on": ["opus", "astra"]}, "")), ("sonnet", ({"many": 1, "on": ["sonnet"]}, "")),
                           ("a map, of rooms", ({"many": usual, "on": []}, "a map, of rooms"))):
            self.assertEqual(cli.racers(cfg, said), want, said)
        for bad in ("0", "4", "opus,opus,opus,opus"):
            self.assertRaises(cli.Fail, cli.racers, cfg, bad)
        args = argparse.Namespace(cmd="run", race="a map, of rooms")
        self.assertEqual((cli.entry(cfg, args, "And a list."), json.loads(args.entry)), ("a map, of rooms\n\nAnd a list.", {"text": "a map, of rooms\n\nAnd a list.", "many": usual, "on": []}))
        args = argparse.Namespace(cmd="maintain")
        self.assertEqual((cli.entry(cfg, args, "x"), args.entry), ("x", ""))
        self.assertRaises(config.ConfigError, cli.racers, cfg, "opus,nobody")
        self.assertTrue(2 <= usual <= race.MOST)

    def test_picking_in_the_terminal(self):
        way = lambda n, ready=True, group="race", picked=False, **more: {"id": f"{group}-{n}", "status": "deciding" if ready else "running", "way": {"group": group, "n": n, "of": 2, "ready": ready, "picked": picked}, **more}
        s = {"tasks": [way(1, race=True), way(2, False, race=True)], "asks": [{"id": "7", "kind": "ways", "group": "race"}]}
        for said, want in (("1", {"group": "race", "ok": True, "pick": "race-1", "text": ""}), (" 2: a darker  header ", {"group": "race", "ok": True, "pick": "race-2", "text": "a darker  header"}),
                           ("none", {"group": "race", "ok": False, "text": ""}), ("None: too crowded", {"group": "race", "ok": False, "text": "too crowded"}),
                           ("3", "Number 3 is not one of them."), ("yes", None), ("2 of them are fine", None), ("how far are you?", None)):
            self.assertEqual(cli.picked(s, said), want, said)
        self.assertEqual(cli.questions(s, "yes"), [])  # which one is the question, so a yes says nothing
        self.assertEqual(cli.picked({"tasks": [way(1), way(2, False)]}, "2"), "Number 2 is not ready yet.")  # only a whole version can be taken unfinished
        self.assertIn("in the window", cli.picked({"tasks": [way(1), way(1, group="pin-2")]}, "1"))
        self.assertIsNone(cli.picked({"tasks": [way(1, picked=True), {"id": "a", "status": "running"}]}, "1"))
        self.assertEqual([t["id"] for t in pins.counted([way(1), way(2, aside=True), {"id": "a"}])], ["race-1", "a"])

    def test_say_stop_and_resume_from_another_process(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt; sleep 45"))])
        p = self.start("run", "--yes", "--no-open", "thing")
        lines = []
        for line in p.stdout:
            lines.append(line)
            if "started: A" in line:
                break
        time.sleep(1.5)
        self.assertEqual(self.run_cli("run", "--yes", "other")[0], 1)  # one run per repo
        self.assertEqual(self.run_cli("say", "hello?")[1].strip(), "sent")
        self.assertEqual(self.run_cli("stop")[1].strip(), "sent")
        rest, _ = p.communicate(timeout=30)
        self.assertIn("Stopped", rest, lines)
        code, out = self.run_cli("resume", "--yes", "--no-open")
        self.assertEqual(code, 0, out)
        self.assertTrue((self.root / "a.txt").exists(), out)


class ClosedTerminalTests(Base):
    def test_one_shell_stays_open_on_windows(self):
        code = "from agentos import system; p = system.hold_shell(); assert p is system.hold_shell(); print(p and (p.pid, p.poll()))"
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30, env={**os.environ, "PYTHONPATH": str(Path(system.__file__).parent.parent)})
        self.assertEqual(out.returncode, 0, out.stderr)
        if not system.WINDOWS:
            return self.assertEqual(out.stdout.strip(), "None")
        self.assertRegex(out.stdout, r"\(\d+, None\)")
        pid = re.search(r"\d+", out.stdout)[0]
        for _ in range(50):  # it goes when we do
            if pid not in subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True).stdout:
                return
            time.sleep(0.1)
        self.fail("the shell outlived us")

    def test_agents_stop_when_we_are_killed(self):
        self.replies(plan=[plan(task("a", "SH: while true; do echo x >> $FAKE/beat; sleep 0.2; done"))])
        p = subprocess.Popen([sys.executable, "-m", "agentos", "run", "--yes", "--no-open", "go"], cwd=self.root,
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        beat = self.fake / "beat"
        for _ in range(200):
            if beat.exists():
                break
            time.sleep(0.1)
        # Closing a terminal sends SIGHUP and takes the output away; on Windows the process is just ended.
        p.stdout.close()
        p.kill() if system.WINDOWS else p.send_signal(signal.SIGHUP)
        p.wait(20)
        time.sleep(0.5)
        size = beat.stat().st_size
        time.sleep(1)
        self.assertGreater(size, 0)
        self.assertEqual(beat.stat().st_size, size)
        if not system.WINDOWS:
            state = json.loads(next((self.root / ".agentos/runs").glob("*/state.json")).read_text())
            self.assertEqual(state["status"], "stopped")


class GoOnTests(Base):
    """What the user says when a run is over."""
    BAD = {**DONE, "done": False, "summary": "it needs a look first"}

    def after(self, last, goal, *plans, **kw):
        """The next prompt, after the run `last`."""
        for f in self.fake.glob("plan*"):
            f.unlink()
        self.replies(plan=[{**p, "start_over": False, **over} for p, over in plans])
        return self.make(goal=goal, last=last, **kw)

    def held(self):
        """A run whose work was merged, but which the orchestrator didn't let land."""
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))], final=[self.BAD])
        s = self.go(self.make(goal="the first part", max_rounds=0))
        self.assertEqual((s["status"], s["landed"], (self.root / "a.txt").exists()), ("partial", "", False), s["error"])
        self.replies(final=[DONE])
        return s

    def commit(self, name, text="mine\n"):
        (self.root / name).write_text(text)
        g.git(self.root, "add", "-A")
        g.git(self.root, "commit", "-m", f"user: {name}")

    def test_work_that_has_not_landed_is_where_the_next_one_starts(self):
        first = self.held()
        self.commit("mine.txt")  # what the user did meanwhile is in it too
        orch = self.after(first, "and the second part", (plan(task("b", "SH: test -e a.txt && test -e mine.txt && echo 1 > b.txt")), {}))
        s = self.go(orch)
        self.assertEqual((s["status"], bool(s["landed"])), ("done", True), s["error"])
        self.assertEqual([(self.root / n).exists() for n in ("a.txt", "b.txt", "mine.txt")], [True] * 3)
        self.assertEqual([x["run"] for x in s["onto"]], [first["id"]])
        self.assertTrue(Store.peek(runs_dir(self.root) / first["id"])["landed"])
        self.assertEqual([r["landed"] for r in Memory(self.root).runs], [True, True])
        work = next(c["prompt"] for c in self.calls() if "# Your task: B" in c["prompt"])
        self.assertIn("What was merged until then is in your checkout", work)
        (call,) = [c for c in self.calls() if "# Where this comes from" in c["prompt"]]
        self.assertIn("the first part", call["prompt"])
        self.assertIn("start_over", call["args"][call["args"].index("--json-schema") + 1])
        self.assertEqual(O.carried(s), [])

    def test_it_starts_from_the_users_branch_if_the_old_work_no_longer_fits(self):
        first = self.held()
        self.commit("a.txt", "something else\n")
        orch = self.after(first, "and the second part", (plan(task("b", "SH: echo 1 > b.txt")), {}))
        s = self.go(orch)
        self.assertEqual(s["status"], "done", s["error"])
        self.assertEqual(((self.root / "a.txt").read_text(), (self.root / "b.txt").exists(), s["onto"]), ("something else\n", True, []))
        self.assertTrue(any("doesn't fit your branch any more" in e["text"] and first["integ"] in e["text"] for e in self.store.events))
        self.assertTrue(g.has_branch(self.root, first["integ"]))  # nothing is lost
        self.assertIn("So its work isn't in your checkout", next(c["prompt"] for c in self.calls() if "# Your task: B" in c["prompt"]))
        self.assertEqual([r["landed"] for r in Memory(self.root).runs], [False, True])

    def test_starting_over_leaves_the_old_work_out(self):
        first = self.held()
        s = self.go(self.after(first, "forget that, make b instead", (plan(task("b", "SH: test ! -e a.txt && echo 1 > b.txt")), {"start_over": True})))
        self.assertEqual((s["status"], (self.root / "a.txt").exists(), (self.root / "b.txt").exists()), ("done", False, True), s["error"])
        self.assertTrue(g.has_branch(self.root, first["integ"]) and any("starting over from" in e["text"] for e in self.store.events))
        self.assertFalse(Store.peek(runs_dir(self.root) / first["id"])["landed"])

    def test_two_runs_that_have_not_landed_land_with_the_third(self):
        first = self.held()
        self.replies(final=[self.BAD])
        second = self.go(self.after(first, "second", (plan(task("b", "SH: test -e a.txt && echo 1 > b.txt")), {}), max_rounds=0))
        self.assertEqual((second["landed"], [x["run"] for x in O.carried(second)]), ("", [first["id"], second["id"]]))
        self.replies(final=[DONE])
        s = self.go(self.after(second, "third", (plan(task("c", "SH: test -e a.txt && test -e b.txt && echo 1 > c.txt")), {})))
        self.assertEqual(([(self.root / f"{n}.txt").exists() for n in "abc"], [r["landed"] for r in Memory(self.root).runs]), ([True] * 3, [True] * 3), s["error"])
        self.assertEqual([x["goal"] for x in s["earlier"]], ["the first part", "second"])

    def test_a_question_is_answered_and_nothing_else_happens(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))])
        first = self.go(self.make(goal="the first part"))
        nothing = {**plan(), "team": [], "reply": "It runs with python app.py."}
        orch = self.after(first, "how do I run it?", (nothing, {}))
        s = self.go(orch)
        self.assertEqual((s["status"], [(c["who"], c["text"]) for c in s["chat"]], s["error"]), ("answered", [("orchestrator", "It runs with python app.py.")], ""))
        self.assertFalse(g.has_branch(self.root, s["integ"]) or orch.integ_wt.exists())
        self.store.close()  # as at the end of every run
        last = cli.only_asked(self.root, types.SimpleNamespace(path=runs_dir(self.root) / first["id"], state=first), self.store)
        self.assertEqual([(c["who"], c["text"]) for c in last.state["chat"]], [("you", "how do I run it?"), ("orchestrator", "It runs with python app.py.")])
        self.assertEqual([e["text"] for e in last.events[-2:]], ["you: how do I run it?", "orchestrator: It runs with python app.py."])
        self.assertFalse(self.store.path.exists())
        self.assertEqual(O.latest_run(self.root).name, first["id"])
        (r,) = Memory(self.root).runs
        self.assertIn("- The orchestrator: It runs with python app.py.", r["said"])

    def test_a_question_about_the_plan_keeps_the_plan(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))])
        orch = self.make(goal="a thing", auto=False)
        async def main():
            job = asyncio.create_task(orch.execute())
            while orch.s["status"] != "approval":
                await asyncio.sleep(0.02)
            for f in self.fake.glob("plan*"):
                f.unlink()
            self.replies(plan=[{**plan(), "team": [], "reply": "About ten minutes."}])
            orch.submit("message", "how long will that take?")
            while not any(c["text"] == "About ten minutes." for c in orch.s["chat"]):
                await asyncio.sleep(0.02)
            self.assertEqual((orch.s["status"], [t["id"] for t in orch.s["tasks"]], [m["id"] for m in orch.s["team"]]), ("approval", ["a"], ["a-dev"]))
            orch.submit("approve", "")
            await job
        asyncio.run(within(main(), 40))
        self.assertEqual(orch.s["status"], "done", orch.s["error"])

    def test_what_the_window_shows_when_it_opens_again(self):
        self.assertIsNone(cli.last_run(self.root))
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))])
        first = self.go(self.make(goal="the first part"))
        for status, more in (("answered", {}), ("done", {"kind": "maintenance"}), ("running", {"ended": None})):  # none of these is the last run
            s = {**new_state(self.root, "x", None), "status": status, "ended": 1.0, **more}
            Store(runs_dir(self.root) / s["id"], s).close()
        (runs_dir(self.root) / "99999999-damaged").mkdir()
        (runs_dir(self.root) / "99999999-damaged" / "state.json").write_text("{")
        self.assertEqual(cli.last_run(self.root).state["id"], first["id"])
        s = new_state(self.root, "next", None)
        O.go_on(s, first)
        self.assertEqual(([m["id"] for m in s["was"]["team"]], s["was"]["orchestrator"], s["after"], s["onto"], s["earlier"][0]["result"]), (["a-dev"], "opus", first["id"], [], first["result"]))


class WindowTests(Base):
    def test_whole_job_from_the_window(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt")), plan(task("b", "SH: echo 1 > b.txt"))])
        p = subprocess.Popen([sys.executable, "-u", "-m", "agentos", "run", "--no-open"], cwd=self.root,
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        url = next(re.search(r"http://\S+", line)[0] for line in p.stdout if "http://" in line)
        threading.Thread(target=p.stdout.read, daemon=True).start()
        base, token = url.split("/#")

        def call(path, text=None):
            req = urllib.request.Request(base + path, None if text is None else json.dumps({"text": text}).encode(), {"X-Token": token})
            with urllib.request.urlopen(req, timeout=5) as r:
                return json.loads(r.read())

        def wait(ready):
            for _ in range(300):
                if ready(d := call("/api/state")):
                    return d
                time.sleep(0.1)
            self.fail(d["state"]["status"])

        self.assertIn("gpt-6.2-sol", call("/api/state")["lobby"]["leaders"])
        call("/api/lead", "grok")
        call("/api/team", json.dumps({"op": "add", "role": "Painter", "model": "astra"}))
        call("/api/team", json.dumps({"op": "change", "id": "orchestrator", "instructions": "Keep it small."}))
        d = wait(lambda d: d["lobby"]["team"])
        self.assertEqual((d["state"]["status"], d["lobby"]["lead"]), ("idle", "grok"))
        self.assertEqual(wait(lambda d: d["lobby"]["leader"]["instructions"])["lobby"]["leader"]["agent"], "grok")
        call("/api/only", json.dumps(["sonnet", "gpt-6.2-sol"]))
        d = wait(lambda d: d["lobby"]["only"])["lobby"]
        self.assertEqual((d["only"], d["team"][0]["agent"] in d["only"], d["lead"], "astra" in d["leaders"]), (["sonnet", "gpt-6.2-sol"], True, "grok", True))
        self.assertEqual(config.load(self.root).run["only"], ["sonnet", "gpt-6.2-sol"])
        call("/api/only", "nonsense")
        subprocess.run([sys.executable, "-m", "agentos", "only", "all"], cwd=self.root, check=True, capture_output=True)  # from another terminal
        wait(lambda d: not d["lobby"]["only"])
        hackathon.save(self.root, {"name": "HackX", "ends": time.time() + 200 * 60})
        self.assertFalse(wait(lambda d: "event" in d)["events"])
        hackathon.save(self.root, {"name": "HackX", "ends": time.time() + 100})
        self.assertEqual(wait(lambda d: d["events"])["events"][-1]["tell"], ["needs", "Last call"])  # nobody is at work, and it says so anyway
        hackathon.update(self.root, event=dict(hackathon.EMPTY))
        for name in ("a", "b"):  # one window, one job after another
            call("/api/message", f"build {name}")
            wait(lambda d: d["state"]["status"] == "approval" and d["state"]["goal"] == f"build {name}")
            call("/api/approve", "")
            d = wait(lambda d: d["lobby"] and d["state"]["ended"])
            self.assertEqual((d["state"]["status"], d["state"]["orchestrator"]), ("done", "grok"), d["state"]["error"])
            self.assertEqual(d["state"]["lead"]["instructions"], "Keep it small.")
            self.assertTrue((self.root / f"{name}.txt").exists())
            self.assertEqual([x["goal"] for x in d["state"].get("earlier", [])], ["build a"] if name == "b" else [])
            self.assertEqual([m["id"] for m in d["state"].get("was", {"team": []})["team"]], ["painter", "a-dev"] if name == "b" else [])
            time.sleep(1)
        for f in self.fake.glob("plan*"):
            f.unlink()
        self.replies(plan=[{**plan(), "team": [], "start_over": False, "reply": "Both are there."}])
        before = d["state"]["id"]
        call("/api/message", "are both there?")
        d = wait(lambda d: d["lobby"] and d["state"]["id"] == before and d["state"]["chat"])
        self.assertEqual(([c["text"] for c in d["state"]["chat"]], d["state"]["status"]), (["are both there?", "Both are there."], "done"))
        self.assertEqual(len(list(runs_dir(self.root).iterdir())), 2)


class ShareTests(Base):
    """Teammates in the same session at the same time, each from their own browser."""

    def call(self, link, path, text=None, name=None, body=None):
        base, token = link.split("/#")
        headers = {"X-Token": token, **({} if name is None else {"X-Name": urllib.parse.quote(name)})}
        req = urllib.request.Request(base + path, None if text is None and body is None else json.dumps(body or {"text": text}).encode(), headers)
        trust = None
        if base.startswith("https://127."):  # lend.Link is what checks that it's the right one
            trust = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            trust.check_hostname, trust.verify_mode = False, ssl.CERT_NONE
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=trust)).open(req, timeout=10) as r:
                return json.loads(r.read())
        except TimeoutError:
            faulthandler.dump_traceback()  # what is everybody waiting for?
            raise

    def enter(self, link, name):
        """What the page does first: swap the link for a key of one's own."""
        d = self.call(link, "/api/join", name=name, body={"name": name})
        return f"{link.split('#')[0]}#{d['token']}"

    def refused(self, code, *a, **k):
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call(*a, **k)
        e.exception.close()
        self.assertEqual(e.exception.code, code)

    def dashboard(self, sent):
        self.make()
        dash = Dashboard(self.store, 0, lambda *a: sent.append(a), host="Ana")
        self.addCleanup(dash.close)
        return dash

    def test_notifications(self):
        dash = self.dashboard([])
        dash.share._open_tunnel = lambda port: f"http://127.0.0.1:{port}"
        dash.share.start("internet")
        bo = self.enter(dash.share.state["team"], "Bo")
        phone = "https://web.push.apple.com/abc"
        for wrong in ("http://web.push.apple.com/x", "https://evil.com/x", "https://evilweb.push.apple.com/x", "https://127.0.0.1/x", "https://a@web.push.apple.com/", "https://web.push.apple.com:22/x", "x"):
            self.refused(400, bo, "/api/push", body={"address": wrong})
        woken = []
        with mock.patch("agentos.push.EVERY", 0.02), mock.patch.object(push.Push, "wake", lambda self, p: woken.append((p.push, p.news.get("title")))):
            key = self.call(bo, "/api/push", body={"address": phone})["key"]
            self.assertEqual(len(base64.urlsafe_b64decode(key + "=")), 65)
            self.call(bo, "/api/state", name="Bo")  # on their screen
            self.store.event("plan", "s", tell=("needs", "The plan is ready"))
            time.sleep(0.3)
            self.assertEqual(woken, [])
            self.assertEqual(self.call(bo, "/api/news"), {})
            person = next(iter(dash.share.guests.values()))
            person.looking = 0
            self.call(bo, "/api/state", name="-")  # open, but not on their screen
            self.store.event("result", "It works", tell=("good", "The project is finished"))
            until = time.time() + 10
            while not woken and time.time() < until:
                time.sleep(0.02)
            self.assertEqual(woken, [(phone, "The project is finished")])
            self.assertEqual(self.call(bo, "/api/news"), {"title": "The project is finished", "text": "It works"})
            dash.share.remove(person.id)
        self.assertEqual(len(woken), 2)  # they hear that they are out
        self.refused(403, bo, "/api/news")

    def test_what_is_news(self):
        ev = lambda kind, text, state=None, **kw: {"kind": kind, "text": text, "tell": notices.about(kind, text, state or {}, **kw)}
        lead, me, merged = ev("chat", "orchestrator: Hi"), ev("chat", "you: x"), ev("done", "merged: A", task={"title": "A"})
        self.assertEqual((me["tell"], merged["tell"]), (None, ("info", "A is merged")))
        self.assertIsNone(notices.news([]))
        self.assertIsNone(notices.news([me, merged, {"kind": "tool", "text": "ls"}]))
        self.assertEqual(notices.news([me, lead, merged]), ("The orchestrator answered", "Hi"))
        self.assertEqual(notices.news([ev("ask", "x", task={"title": "A"}), lead])[0], "A needs your OK")
        self.assertEqual(notices.news([ev("result", "r", {"status": "partial"})]), ("The run is over, but not everything worked", "r"))

    @unittest.skipUnless(shutil.which("openssl"), "needs openssl")
    def test_the_signature_on_notifications(self):
        key = push.Key()
        said, sig = key.token("https://web.push.apple.com", "https://example.com/").rsplit(".", 1)
        raw = lambda x: base64.urlsafe_b64decode(x + "=" * (-len(x) % 4))
        def number(b):  # openssl wants it as short as it can be
            n = int.from_bytes(b, "big")
            return b"\x02" + bytes([n.bit_length() // 8 + 1]) + n.to_bytes(n.bit_length() // 8 + 1, "big")
        r, s = number(raw(sig)[:32]), number(raw(sig)[32:])
        (self.tmp / "sig").write_bytes(b"\x30" + bytes([len(r + s)]) + r + s)
        (self.tmp / "said").write_bytes(said.encode())
        head = bytes.fromhex("3059301306072a8648ce3d020106082a8648ce3d030107034200")
        (self.tmp / "key.pem").write_text("-----BEGIN PUBLIC KEY-----\n" + base64.encodebytes(head + raw(key.public)).decode() + "-----END PUBLIC KEY-----\n")
        p = subprocess.run(["openssl", "dgst", "-sha256", "-verify", str(self.tmp / "key.pem"), "-signature", str(self.tmp / "sig"), str(self.tmp / "said")], capture_output=True, text=True)
        self.assertIn("Verified OK", p.stdout, p.stderr)

    def test_only_the_phone_app_may_show_the_page_or_call(self):
        dash = self.dashboard([])
        dash.share._open_tunnel = lambda port: f"http://127.0.0.1:{port}"
        dash.share.start("internet")
        ask = lambda base, method="GET": urllib.request.build_opener(urllib.request.ProxyHandler({})).open(urllib.request.Request(base + "/", method=method), timeout=10)
        with ask(dash.share.base) as r:
            self.assertEqual((r.headers["Access-Control-Allow-Origin"], r.headers["Content-Security-Policy"], r.headers["X-Frame-Options"]), (server.ORIGIN, "frame-ancestors " + server.ORIGIN, None))
        with ask(dash.share.base, "OPTIONS") as r:
            self.assertIn("X-Token", r.headers["Access-Control-Allow-Headers"])
        with ask(dash.base) as r:  # the host's own
            self.assertEqual((r.headers["Access-Control-Allow-Origin"], r.headers["X-Frame-Options"]), (None, "DENY"))
        with self.assertRaises(urllib.error.HTTPError) as e:
            ask(dash.base, "OPTIONS")
        e.exception.close()

    def test_everyone_works_in_one_session(self):
        sent = []
        dash = self.dashboard(sent)
        self.assertEqual(self.call(dash.url, "/api/state", name="")["share"]["mode"], "off")
        with mock.patch("agentos.share.lan_address", return_value="127.0.0.1"):
            self.assertIn("isn't on a network", self.call(dash.url, "/api/share", "wifi")["error"])
        share.certificate(self.tmp)  # already, because the first start of openssl can take longer than we wait for an answer
        with mock.patch("agentos.share.lan_address", return_value="localhost"):
            links = self.call(dash.url, "/api/share", "wifi")
        # By number, like real links: Windows spends seconds on "localhost", and people who are quiet that long aren't "here".
        team, watch = (links[k].replace("localhost", "127.0.0.1") for k in ("team", "watch"))
        self.refused(403, team, "/api/state")  # a link only lets you in
        bo, zoe, judge = self.enter(team, "Bo"), self.enter(team, "Zoë"), self.enter(watch, "Judge")
        self.assertEqual(self.enter(bo, "Someone else"), bo)  # already in: still the same person
        for link in (bo, zoe):
            d = self.call(link, "/api/state", name="ignored")
            self.assertEqual((d["role"], d["live"], d["host"], "share" in d), ("team", True, "Ana", False))
        d = self.call(judge, "/api/state", name="")
        self.assertEqual((d["role"], d["live"]), ("watch", False))
        self.assertEqual({(p["name"], p["role"]) for p in d["people"]},
                         {("Ana", "host"), ("Bo", "team"), ("Zoë", "team"), ("Judge", "watch")})
        self.call(bo, "/api/message", "make it blue", "Zoë")  # nobody can speak as someone else
        self.call(zoe, "/api/message", "and bigger")
        self.call(dash.url, "/api/message", "fine")
        self.assertEqual(sent, [("message", "make it blue", "Bo"), ("message", "and bigger", "Zoë"), ("message", "fine", "")])
        for link, kind in ((judge, "message"), (judge, "approve"), (judge, "effort"), (bo, "stop"), (bo, "share"), (bo, "people"), (judge, "lend/offer")):
            self.refused(403, link, f"/api/{kind}", "x")
        self.assertEqual(len(sent), 3)
        # The host's key is no use from outside, and a guest's isn't on the host's own address.
        self.refused(403, team.split("#")[0] + "#" + dash.token, "/api/state")
        self.refused(403, dash.base + "/#" + bo.split("#")[1], "/api/state")

        # The host decides what each may do, and can put someone out.
        ids = {p["name"]: p["id"] for p in self.call(dash.url, "/api/state")["share"]["guests"]}
        self.call(dash.url, "/api/people", body={"id": ids["Bo"], "can": ["approve", "nonsense"]})
        self.refused(403, bo, "/api/message", "still here?")
        self.refused(403, bo, "/api/effort", '{"opus": "max"}')
        self.call(bo, "/api/approve", "")
        got = self.call(dash.url, "/api/people", body={"id": ids["Bo"], "op": "remove"})
        self.refused(403, bo, "/api/state")
        self.refused(403, team, "/api/join", body={"name": "Bo again"})  # with the old link neither
        self.call(zoe, "/api/message", "me too")
        self.assertNotEqual(got["team"].split("#")[1], team.split("#")[1])

        self.call(dash.url, "/api/share", "off")
        with self.assertRaises(OSError):
            self.call(zoe, "/api/state")

    def test_wifi_is_encrypted_and_the_link_proves_who_it_is(self):
        dash = self.dashboard([])
        with mock.patch("agentos.share.lan_address", return_value="localhost"):
            team = dash.share.start("wifi")["team"].replace("localhost", "127.0.0.1")
        self.assertTrue(team.startswith("https://"))
        self.assertEqual(lend.Link(team).post("/api/join", {"name": "Bo"})["name"], "Bo")
        with self.assertRaisesRegex(lend.Refused, "isn't the computer"):
            lend.Link(team[:-4] + ("0000" if team[-4:] != "0000" else "1111")).post("/api/join", {"name": "Bo"})
        for bad in ("http://192.168.1.4:80/#abc", "nonsense", team.replace("https", "http").replace("127.0.0.1", "192.168.1.4")):
            with self.assertRaises(lend.Refused):
                lend.Link(bad)
        with mock.patch("agentos.share.certificate", side_effect=OSError("no openssl")):  # never without
            self.assertEqual((dash.share.start("wifi")["mode"], dash.share.state["error"]), ("off", "no openssl"))

    @contextlib.contextmanager
    def cloudflared(self):
        """A pretend one. Like the real one, it has another address each time."""
        script, real = self.tmp / "cloudflared.py", subprocess.Popen
        script.write_text("import os, sys, time\nprint(f'INF |  https://words-{os.getpid()}.trycloudflare.com  |', file=sys.stderr)\n"
                          "print('INF Registered tunnel connection connIndex=0', file=sys.stderr, flush=True)\ntime.sleep(600)\n")
        with mock.patch("agentos.share.shutil.which", return_value="cloudflared"), \
             mock.patch("agentos.share.subprocess.Popen", lambda cmd, **k: real([sys.executable, str(script)], **k)):
            yield

    def test_every_share_has_links_of_its_own(self):
        """Nothing in them is used twice, and with those from before nobody gets in any more."""
        dash, temp = self.dashboard([]), self.tmp / "temp"
        temp.mkdir()
        share.certificate(self.tmp)  # already, because the first start of openssl can take longer than we wait for an answer
        links, keys, starts, ends = [], [], [], []
        for mode, stop in (("wifi", True), ("wifi", True), ("internet", True), ("internet", False), ("wifi", False), ("internet", True), ("wifi", True)):
            way = self.cloudflared() if mode == "internet" else mock.patch("agentos.share.lan_address", return_value="localhost")
            with way, mock.patch("tempfile.tempdir", str(temp)):
                d = self.call(dash.url, "/api/share", mode)
            self.assertEqual((d["mode"], d["error"], d["guests"]), (mode, "", []))
            here = f"http{'s' * (mode == 'wifi')}://127.0.0.1:{dash.share.server.server_address[1]}/#"
            for old in keys:
                self.refused(403, here + old, "/api/join", body={"name": "Bo"})
                self.refused(403, here + old, "/api/state")
            new = [d[k] for k in ("team", "watch", "machine")]
            links += new
            starts.append(new[0].split("/#")[0])
            if mode == "wifi":
                ends.append(new[0].split(".")[-1])
                self.assertEqual(d["fingerprint"][:32], ends[-1])
            keys += [x.split("#")[1] for x in (*new, *(self.enter(here + x.split("#")[1], "Bo") for x in new))]
            if stop:
                d = self.call(dash.url, "/api/share", "off")
                self.assertEqual([d[k] for k in ("mode", "team", "watch", "machine", "qr", "guests")], ["off", "", "", "", None, []])
        for all_ in (links, keys, starts, ends):
            self.assertEqual(len({*all_}), len(all_), all_)
        self.assertEqual((len(links), len(ends), [*temp.iterdir()]), (21, 4, []))  # the certificates' keys aren't left behind

    def test_a_tunnel_that_ends_by_itself(self):
        dash, said, until = self.dashboard([]), [], time.time() + 30
        dash.share.lost = said.append
        look = lambda: self.call(dash.url, "/api/state")["share"]  # noqa: E731
        with self.cloudflared():
            first = self.call(dash.url, "/api/share", "internet")
            bo = self.enter(f"http://127.0.0.1:{dash.share.server.server_address[1]}/#{first['team'].split('#')[1]}", "Bo")
            self.assertEqual([p["name"] for p in look()["guests"]], ["Bo"])
            dash.share.tunnel.kill()
            while not said and time.time() < until:
                d = look()
                self.assertNotEqual((d["mode"], d["error"]), ("off", ""))  # the window has to hear why at the same time
            d = look()
            self.assertEqual((d["mode"], d["team"], d["qr"], d["guests"], [d["error"]]), ("off", "", None, [], said))
            self.assertIn("ended by itself", d["error"])
            with self.assertRaises(OSError):
                self.call(bo, "/api/state")
            d = self.call(dash.url, "/api/share", "internet")
            self.assertEqual((d["mode"], d["error"]), ("internet", ""))
            self.assertNotEqual(d["team"].split("/#")[0], first["team"].split("/#")[0])
            self.call(dash.url, "/api/share", "off")
        time.sleep(0.3)
        self.assertEqual((len(said), look()["error"]), (1, ""))  # nothing to say when it was us

    def test_on_another_network(self):
        """The links for the same Wi-Fi then lead nowhere, and it says so. Nobody is put out, because it may come back."""
        dash = self.dashboard([])
        look = lambda: self.call(dash.url, "/api/state")["share"]  # noqa: E731
        with mock.patch("agentos.share.lan_address", return_value="localhost"):
            dash.share.start("wifi")
            self.assertEqual((look()["mode"], look()["error"]), ("wifi", ""))
        self.assertEqual((share.ours("127.0.0.1"), share.ours("198.51.100.7")), (True, False))
        dash.share.base = dash.share.base.replace("localhost", "198.51.100.7")
        for now, says in (("192.168.7.7", True), ("", False), ("127.0.0.1", False)):
            with mock.patch("agentos.share.lan_address", return_value=now):
                self.assertEqual((look()["mode"], "another network" in look()["error"]), ("wifi", says), now)

    def test_over_the_internet(self):
        dash = self.dashboard([])
        with mock.patch("agentos.share.shutil.which", return_value=None):
            self.assertIn("needs cloudflared", dash.share.start("internet")["error"])
        script, real, at = self.tmp / "tunnel.py", subprocess.Popen, "2026-12-31T11:13:54Z"
        up = f"{at} INF Registered tunnel connection connIndex=0"
        harmless = [f"{at} WRN ICMP proxy feature is disabled error=\"cannot create ICMPv4 proxy\"", "2026/12/31 11:13:53 failed to sufficiently increase receive buffer size (was: 1024 kiB, wanted: 7168 kiB).",
                    *[f'{at} INF precheck component="Cloudflare API" details="API Connection failed" status=fail'] * 30]
        old = f"{at} ERR Error unmarshaling QuickTunnel response: error code: 1015 status_code=\"429 Too Many Requests\""
        for host, says, wrong in (
                ("some-words-here", [*harmless, up], ""), ("some-words-here.z1", [*harmless, up], ""),  # now and then Cloudflare gives out a longer one
                ("elsewhere.example.com/?", [*harmless, up], "can't make out its address. Install the newest AgentOS, or share on the same Wi-Fi"),
                ("", ["quick tunnel provisioning failed with status 429"], "a tunnel. Too many have been asked for from this network. Wait a few minutes, or use another one, like a phone hotspot. quick tunnel provisioning failed with status 429"),
                ("", [old, "failed to unmarshal quick Tunnel: invalid character 'e'"], "Too many have been asked for from this network. Wait a few minutes, or use another one, like a phone hotspot. failed to unmarshal quick Tunnel: invalid character 'e'"),
                ("", ["quick tunnel provisioning failed with status 500: [1101] Internal"], "Cloudflare can't give one out right now. Try again in a few minutes. quick tunnel provisioning failed with status 500: [1101] Internal"),
                ("", ["failed to request quick Tunnel: no such host", ""], "This network may block it: try a phone hotspot. failed to request quick Tunnel: no such host"),
                ("some-words-here", [f"{at} ERR Initiating shutdown error=\"no such name\"", *harmless], f"This network may block it: try a phone hotspot. {at} ERR Initiating shutdown error=\"no such name\"")):
            says = [f"{at} INF Requesting new quick Tunnel on https://api.trycloudflare.com/tunnel", *[f"{at} INF |  https://{host}.trycloudflare.com  |"] * bool(host), *says]
            script.write_text(f"import sys, time\nprint(*{says!r}, sep='\\n', file=sys.stderr, flush=True)\n" + "time.sleep(60)\n" * (up in says))
            with mock.patch("agentos.share.shutil.which", return_value="cloudflared"), \
                 mock.patch("agentos.share.subprocess.Popen", lambda cmd, **k: real([sys.executable, str(script)], **k)):
                got = dash.share.start("internet")
            if wrong:
                self.assertEqual((got["mode"], got["team"], dash.share.tunnel), ("off", "", None))
                self.assertTrue(got["error"].endswith(wrong), got["error"])
                continue
            self.assertTrue(got["team"].startswith(f"https://{host}.trycloudflare.com/#"), got)
            tunnel = dash.share.tunnel
            dash.share.stop()
            self.assertIsNotNone(tunnel.poll())
            self.assertEqual((dash.share.invites, dash.share.guests), ({}, {}))

    def test_a_network_that_blocks_udp(self):
        """cloudflared then has to be told to use TCP. By itself it takes minutes to find out."""
        script, ran, real = self.tmp / "tunnel.py", [], subprocess.Popen
        script.write_text("import sys, time\nsay = lambda x: print(x, file=sys.stderr, flush=True)\nsay('INF |  https://some-words.trycloudflare.com  |')\n"
                          "if 'http2' in sys.argv and sys.argv[-1].startswith('http://'): say('INF Registered tunnel connection protocol=http2')\n"
                          "elif 'http2' in sys.argv: say('2026-12-31T11:13:54Z ERR ' + sys.argv[-1]); sys.exit(1)\n"
                          "else: say('ERR Failed to dial a quic connection error=\"failed to dial to edge with quic: timeout\"')\ntime.sleep(60)\n")

        def popen(cmd, **k):
            ran.append(real([sys.executable, str(script), *cmd[1:], *more], **k))
            return ran[-1]
        both, other = "Unable to establish connection with Cloudflare edge", "quick tunnel provisioning failed with status 429"
        for more, mode in (([], "internet"), ([both], "off"), ([other], "off")):
            dash, start = self.dashboard([]), time.time()
            with mock.patch("agentos.share.shutil.which", return_value="cloudflared"), mock.patch("agentos.share.subprocess.Popen", popen):
                got = dash.share.start("internet")
            self.assertEqual(got["mode"], mode, got)
            self.assertLess(time.time() - start, 20)
            self.assertIsNotNone(ran[-2].poll())  # the first one doesn't stay behind
            self.assertEqual(("blocks both ways" in got["error"], got["error"].endswith("".join(more))), (more == [both], True))  # and it blames the network only for what the network does
            dash.share.stop()
            self.assertIsNotNone(ran[-1].poll())

    def test_the_orchestrator_knows_who_is_speaking(self):
        self.replies(plan=[plan(task("a", "SH: sleep 2; echo 1 > a.txt"))], steer=[STEER])
        orch = self.make()
        s = EditedTeamTests.go_and(self, orch, ("message", "make it blue", "Bo"), ("message", "make it red", "Zoë"))
        self.assertEqual(s["status"], "done")
        asked = [c["prompt"] for c in self.calls() if "mid-project. The user has sent" in c["prompt"]]
        self.assertEqual(len(asked), 2)
        self.assertIn("Bo, a teammate of the user, says: make it blue", asked[0])
        self.assertIn("Zoë, a teammate of the user, says: make it red", asked[1])
        self.assertEqual([c["by"] for c in s["chat"] if c["who"] == "you"], ["Bo", "Zoë"])


class LinkTests(Base):
    """Cloudflare gives out an address at once, but at busy times others can only open it minutes later."""
    dashboard, cloudflared, call = ShareTests.dashboard, ShareTests.cloudflared, ShareTests.call

    def shared(self, *looks):
        """What the window is told while looking finds this, one after the other. The last one is found again and again."""
        dash, ready, asked, seen = self.dashboard([]), [], [], []

        def look(address):
            asked.append(address)
            return looks[min(len(asked), len(looks)) - 1]
        dash.share.ready = ready.append
        with self.cloudflared(), mock.patch.object(share, "opens", look):
            first, until = self.call(dash.url, "/api/share", "internet"), time.time() + 30
            while not ready and len(asked) < 40 and time.time() < until:
                seen.append(self.call(dash.url, "/api/state")["share"])
        return dash, first, asked, seen, ready

    def test_it_says_when_the_links_work(self):
        began = time.time()
        looks = [False, False, *[None] * 5, True, True, False, *[True] * 5, False]  # not every machine of theirs knows it at the same moment
        dash, first, asked, seen, ready = self.shared(*looks, True)
        now = self.call(dash.url, "/api/state")["share"]
        self.assertAlmostEqual(first["soon"], began, delta=20)
        self.assertEqual((first["mode"], first["error"], now["soon"], len(ready), len(asked), {*asked}), ("internet", "", 0, 1, len(looks) + share.SURE, {first["team"].split("/#")[0]}))
        for s in [*seen, now, *ready]:  # they are the same ones all the time
            self.assertEqual([s[k] for k in ("mode", "team", "watch", "machine")], [first[k] for k in ("mode", "team", "watch", "machine")])
            self.assertIn(s["soon"], (first["soon"], 0))
        self.call(dash.url, "/api/share", "off")

    def test_usually_they_work_at_once(self):
        dash, _, asked, _, ready = self.shared(True)
        self.assertEqual((len(asked), len(ready), dash.share.state["soon"]), (1, 1, 0))

    def test_if_it_cannot_look(self):
        dash, _, asked, _, ready = self.shared(None)
        self.assertEqual((len(asked), len(ready), dash.share.state["soon"]), (share.SURE, 1, 0))

    def test_stopped_before_they_work(self):
        dash, first, asked, seen, ready = self.shared(False)
        self.assertEqual((len(asked) >= 40, ready, {s["soon"] for s in seen}), (True, [], {first["soon"]}))
        with mock.patch.object(share, "opens", lambda address: asked.append(address)):
            self.assertEqual([self.call(dash.url, "/api/share", "off")[k] for k in ("mode", "soon", "team")], ["off", 0, ""])
            time.sleep(0.3)
            del asked[:]
            time.sleep(0.3)
        self.assertEqual((asked, ready), ([], []))  # nobody looks any more
        with self.cloudflared(), mock.patch.object(share, "opens", lambda address: False), mock.patch.object(share, "LOOK_AGAIN", (99, 99, 99)):
            dash.share.start("internet")
            waiting = next(t for t in threading.enumerate() if getattr(t, "_target", None) == dash.share._wait)
            dash.share.stop()
            waiting.join(20)
        self.assertFalse(waiting.is_alive())  # and nobody waits until it would have been time to look again

    def test_on_the_same_network_they_work_at_once(self):
        dash = self.dashboard([])
        with mock.patch("agentos.share.lan_address", return_value="localhost"), mock.patch.object(share, "opens", side_effect=AssertionError):
            self.assertEqual((dash.share.start("wifi")["mode"], dash.share.state["soon"]), ("wifi", 0))

    def test_how_it_looks(self):
        """Without looking up the name, which would be remembered as one that isn't there."""
        cert, key, _ = share.certificate(self.tmp)
        lock, names, to, real, answer = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER), [], [], socket.create_connection, []
        lock.load_cert_chain(cert, key)
        lock.sni_callback = lambda s, name, context: names.append(name)
        with socket.create_server(("127.0.0.1", 0)) as door:
            def serve():
                while True:
                    try:
                        with door.accept()[0] as plain, lock.wrap_socket(plain, server_side=True) as s:
                            names.append(s.recv(999).split(b"\r\n")[1].decode())
                            for part in answer:
                                s.sendall(part)
                    except OSError:
                        if door.fileno() < 0:
                            return
            threading.Thread(target=serve, daemon=True).start()
            with mock.patch("agentos.share.socket.create_connection", lambda at, timeout: to.append(at) or real(door.getsockname(), timeout)):
                for answer, says in (([b"HTTP/1.1 530 \r\n\r\nerror code: 1033"], False), ([b"HTTP/1.1 200 OK\r\n\r\n"], True), ([b"HTTP/1.1 4", b"03 Forbidden\r\n\r\n"], True), ([], None), ([b"what is this"], None)):
                    for host in ("some-words.trycloudflare.com", "some-words.z1.trycloudflare.com"):
                        del names[:]
                        self.assertIs(opens(f"https://{host}"), says, answer)
                        self.assertEqual({*names}, {host, f"Host: {host}"})
        self.assertEqual({*to}, {("trycloudflare.com", 443)})
        with mock.patch("agentos.share.socket.create_connection", side_effect=TimeoutError):
            self.assertIsNone(opens("https://some-words.trycloudflare.com"))
        self.assertIsNone(opens("nonsense"))

    def test_in_the_terminal(self):
        dash, out, there = self.dashboard([]), io.StringIO(), [lambda: "on their way" in out.getvalue()]
        dash.publish(self.root / ".agentos" / "live.json")

        def said(how):
            out.seek(0)
            out.truncate()
            with contextlib.redirect_stdout(out):
                cli.cmd_share(argparse.Namespace(how=how))
            return out.getvalue()
        with self.cloudflared(), mock.patch.object(share, "opens", lambda address: there[0]()), mock.patch.object(cli, "repo", return_value=self.root):
            text = said("internet")  # it waits for them
            self.assertRegex(text, r"^Your links are on their way\. .*\n.*agentos share wifi\nTeammates can take part: +" + re.escape(dash.share.state["team"]) + "\n")
            there[0] = lambda: False
            with mock.patch("agentos.cli.time", types.SimpleNamespace(sleep=mock.Mock(side_effect=KeyboardInterrupt))):  # Ctrl-C only ends the waiting
                self.assertEqual((said("internet").splitlines()[-1], dash.share.state["mode"]), ("It stays shared. Under Share, the window shows the links once they work.", "internet"))
            self.assertEqual(said("off"), "Sharing has ended. The links no longer work.\n")
            heard, until = [], time.time() + 30  # a run that is shared from the start doesn't wait for them
            there[0] = lambda: len(heard)
            with mock.patch.object(cli, "show_share", heard.append):
                cli.share_from_the_start(dash.share, "internet")
                while len(heard) < 2 and time.time() < until:
                    time.sleep(0.05)
            self.assertEqual([(bool(x["soon"]), x["team"]) for x in heard], [(True, dash.share.state["team"]), (False, dash.share.state["team"])])


class LendTests(Base):
    """Teammates working with their own accounts, from their own computers."""

    def lending(self, dash, **people):
        """Coroutines that do what `agentos join` does on each person's computer."""
        cfg = config.load(None)
        out = []
        for name, (agents, repo) in people.items():
            link = lend.Link(dash.share.state["team"].replace("localhost", "127.0.0.1"))
            link.token = link.post("/api/join", {"name": name})["token"]
            out.append(lend.Lender(link, {a: cfg.agents[a] for a in agents}, (), {"name": name, "email": f"{name.lower()}@example.com"},
                                   repo, "main" if repo else "", say=self.said.append))
        return out

    def play(self, orch, lenders, dash, during=None):
        async def go():
            jobs = [asyncio.create_task(x.run()) for x in lenders]
            while len(dash.helpers.summary()) < len(lenders):
                await asyncio.sleep(0.02)
            run = asyncio.create_task(orch.execute())
            if during:
                await during(jobs)
            await within(run, 60)
            for j in jobs:
                j.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
        asyncio.run(go())
        return orch.s

    def shared(self, by, **run):
        self.said = []
        orch = self.make(**run)
        orch.s["by"] = by
        dash = Dashboard(self.store, 0, lambda *a: None, host="Ana")
        self.addCleanup(dash.close)
        orch.helpers = dash.helpers
        with mock.patch("agentos.share.lan_address", return_value="localhost"):
            dash.share.start("wifi")
        return orch, dash

    def remote(self):
        """A stand-in for the project's repository on GitHub."""
        bare = self.tmp / "hub" / "team" / "app.git"
        subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
        self.git("config", "--global", f"url.{(self.tmp / 'hub').as_uri()}/.insteadOf", "https://github.com/")
        g.ensure_commit(self.root)
        self.git("remote", "add", "origin", "https://ana:secret@github.com/team/app.git")
        self.git("push", "-q", "--no-verify", bare.as_uri(), "main")
        self.git("update-ref", "refs/remotes/origin/main", "main")
        return bare

    def test_own_account_then_the_hosts_then_another_teammates_and_pushed_as_them(self):
        bare = self.remote()
        self.assertEqual(g.remote_repo(self.root), "github.com/team/app")  # and not the login in it
        (self.root / ".env").write_text("KEY=1")
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt; ls -a > ls.txt", "opus"), task("b", "SH: echo 1 > b.txt", "grok"),
                                task("c", "SH: echo 1 > c.txt", "astra"))])
        orch, dash = self.shared("Bo")
        orch.agents.pop("astra")  # the host has no Codex
        s = self.play(orch, self.lending(dash, Bo=(["opus"], "github.com/team/app"), Cy=(["opus", "astra"], "")), dash)
        self.assertEqual((s["status"], [t["status"] for t in s["tasks"]]), ("done", ["done"] * 3), s["error"])
        tasks = self.by_id(s)
        self.assertEqual([(tasks[i]["agent"], tasks[i]["on"]) for i in "abc"], [("opus", "Bo"), ("grok", ""), ("astra", "Cy")])
        self.assertNotIn(".env", (self.root / "ls.txt").read_text().split())  # secrets stay with the host
        self.assertEqual({p.name for p in self.root.glob("?.txt")}, {"a.txt", "b.txt", "c.txt"})
        # Reviews decide what is merged, so they run on the host's computer.
        self.assertFalse([c for c in self.calls() if "lent" in Path(c["cwd"]).parts and ("--json-schema" in c["args"] or "verdict" in c["prompt"])])
        # Bo asked for all of it, so it's all theirs, and it went out from their computer.
        self.assertEqual(self.git("rev-parse", "main", cwd=bare), self.git("rev-parse", "HEAD"), [e["text"] for e in self.store.events if e["kind"] == "warn"])
        self.assertEqual(set(self.git("log", "-3", "--format=%an <%ae>", "main", cwd=bare).splitlines()), {"Bo <bo@example.com>"})
        self.assertIn("by Bo", s["pushed"])
        self.assertEqual(s["cost"] > 0, True)
        self.assertEqual(set(s["lent"]), {"Bo", "Cy"})

    def test_what_a_teammates_agents_have_used_is_counted_once(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt", "opus"))], review=[{"verdict": "revise", "feedback": "SH: touch more", "decisions": [], "talk_with": [], "fixer": ""}, OK])
        orch, dash = self.shared("Bo")
        lender, = self.lending(dash, Bo=(["opus"], ""))
        s = self.play(orch, [lender], dash)
        self.assertEqual((s["status"], self.by_id(s)["a"]["on"], self.by_id(s)["a"]["revisions"]), ("done", "Bo", 1), s["error"])
        calls = [c for c in self.calls() if "lent" in Path(c["cwd"]).parts]
        self.assertIn("--resume", calls[1]["args"])
        self.assertAlmostEqual(s["lent"]["Bo"], 0.01 * len(calls))
        self.assertAlmostEqual(lender.cost, s["lent"]["Bo"])
        self.assertEqual(lend.pair([0.5, 7]), (0.5, 7))
        for odd in (None, [1], [1, "2"], [-1, 2], [float("inf"), 1], [True, 1], {"a": 1}):
            self.assertEqual(lend.pair(odd), (0.0, 0), odd)

    def test_how_hard_a_teammates_agents_think(self):
        self.replies(plan=[plan(task("a", "Part a.\nSH: until [ -f $FAKE/said ]; do sleep 0.1; done; echo 1 > a.txt", "opus"), task("b", "Part b.\nSH: echo 1 > b.txt", "astra", ["a"]))])
        orch, dash = self.shared("Bo")
        orch.agents.pop("astra")  # only Bo has it
        orch.set_efforts({"opus": "max"})

        async def during(jobs):
            while "astra" not in orch.agents:
                await asyncio.sleep(0.02)
            orch.submit("effort", json.dumps({"astra": "low"}))
            while "astra" not in orch.s["efforts"]:
                await asyncio.sleep(0.02)
            (self.fake / "said").touch()
        s = self.play(orch, self.lending(dash, Bo=(["opus", "astra"], "")), dash, during)
        self.assertEqual((s["status"], [t["on"] for t in s["tasks"]]), ("done", ["Bo", "Bo"]), s["error"])
        told = {x: c["args"][c["args"].index("--effort") + 1] for c in self.calls() for x in "ab" if f"Part {x}." in c["prompt"] and "lent" in Path(c["cwd"]).parts}
        self.assertEqual(told, {"a": "max", "b": "low"})

    def test_the_hosts_own_requests_use_the_hosts_account_and_are_not_pushed(self):
        bare = self.remote()
        before = self.git("rev-parse", "main", cwd=bare)
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt", "opus"))])
        orch, dash = self.shared("")
        s = self.play(orch, self.lending(dash, Bo=(["opus"], "github.com/team/app")), dash)
        self.assertEqual((s["status"], self.by_id(s)["a"]["on"]), ("done", ""))
        self.assertEqual(self.git("rev-parse", "main", cwd=bare), before)
        self.assertEqual(self.git("log", "-1", "--format=%an"), "Dev")

    def test_never_pushed_without_agreement_or_over_others_work(self):
        bare = self.remote()
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt", "opus"))])
        orch, dash = self.shared("Bo")
        s = self.play(orch, self.lending(dash, Bo=(["opus"], "")), dash)
        self.assertTrue(any("hasn't agreed" in e["text"] for e in self.store.events))
        # Someone else pushed meanwhile: theirs stays.
        other = self.tmp / "other"
        self.git("clone", "-q", str(bare), str(other))
        self.git("commit", "-q", "--allow-empty", "-m", "theirs", cwd=other)
        self.git("push", "-q", "origin", "main", cwd=other)
        sha = self.git("rev-parse", "main", cwd=bare)
        self.replies(plan=[plan(task("a", "SH: echo 2 > a.txt", "opus"))])
        orch, dash = self.shared("Bo")
        (self.fake / "plan.json.n").unlink(missing_ok=True)
        s = self.play(orch, self.lending(dash, Bo=(["opus"], "github.com/team/app")), dash)
        self.assertEqual(self.git("rev-parse", "main", cwd=bare), sha)
        self.assertNotIn("pushed", s)

    def test_a_computer_that_leaves_mid_task_is_replaced(self):
        self.replies(plan=[plan(task("a", "SH: [ -f $FAKE/x ] || { touch $FAKE/x; sleep 30; }; echo 1 > a.txt", "opus"))])
        orch, dash = self.shared("Bo")

        async def leave(jobs):
            while not (self.fake / "x").exists():
                await asyncio.sleep(0.02)
            jobs[0].cancel()
        s = self.play(orch, self.lending(dash, Bo=(["opus"], "")), dash, leave)
        self.assertEqual((s["status"], self.by_id(s)["a"]["agent"], self.by_id(s)["a"]["on"]), ("done", "opus", ""))

    def test_a_limit_on_one_account_moves_the_work_to_another(self):
        orch, dash = self.shared("Bo")
        dash.helpers.offer("Bo", {"agents": [{"name": "opus", "cli": "claude"}]})
        orch.meet_helpers()
        self.assertEqual([a.lender for a in orch.accounts("opus", "Bo")], ["Bo", ""])
        self.assertEqual([a.lender for a in orch.accounts("opus")], ["", "Bo"])
        orch.cooling["opus@Bo"] = time.time() + 60
        self.assertEqual(orch.choose("opus", "Bo").lender, "")
        orch.offline["opus"] = "not logged in"
        self.assertTrue(not orch.usable("opus") and not orch.lost("opus"))
        orch.cooling.clear()
        self.assertEqual(orch.choose("opus").lender, "Bo")

    def test_what_comes_back_can_not_touch_git_itself(self):
        g.ensure_commit(self.root)
        base = lend.snapshot(self.root)
        (self.root / "evil").write_text("gitdir: /elsewhere")
        tree = subprocess.run(["git", "mktree"], input=f"100644 blob {self.git('hash-object', '-w', 'evil')}\t.git\n".encode(),
                              cwd=self.root, capture_output=True, check=True)
        bad = self.git("commit-tree", tree.stdout.decode().strip(), "-p", base, "-m", "x")
        other = self.tmp / "clean"
        self.git("clone", "-q", str(self.root), str(other))
        with self.assertRaisesRegex(g.GitError, "git"):
            lend.unpack(other, lend.pack(self.root, bad))


IMAGE = os.environ.get("AGENTOS_TEST_IMAGE", "")  # any small Linux image, or "default" to build ours


class ConnectTests(Base):
    """`agentos connect`, which is all someone sees who comes from a phone."""

    def connect(self, link, answers, signed_in=(), can_sign_in=(), also=(), typed=(), models="", **env):
        from agentos import cli
        done, ready = [], set(signed_in)

        def run(argv, **kw):
            done.append([Path(argv[0]).stem, *argv[1:]])
            name, rest = done[-1][0], done[-1][1:]
            if rest[:2] in (["auth", "login"], ["login", "--device-auth"]):
                ready.update({name} & set(can_sign_in))
            asks = rest[:2] in (["auth", "status"], ["login", "status"], ["has-session", "-t"])
            return subprocess.CompletedProcess(argv, int(asks and name not in ready), models if rest[:1] == ["models"] else "")
        with mock.patch.dict(os.environ, env), mock.patch("builtins.input", side_effect=answers), mock.patch("subprocess.run", run), \
                mock.patch("shutil.which", lambda n, **k: f"/bin/{n}" if n in ("claude", "codex", "gh", "tmux", *also) else None), \
                mock.patch("getpass.getpass", side_effect=list(typed)), mock.patch("agentos.keys.works", lambda s, k: "" if k.startswith("good") else "no"), \
                mock.patch.object(system, "resolve", lambda argv: argv), \
                mock.patch.object(sys, "argv", ["agentos", "connect", *([link] if link else [])]):
            try:
                code = cli.main()
            except SystemExit as e:
                code = e.code
        return code, done

    LINK = "https://quiet-river.trycloudflare.com/#abc123"

    def test_signs_in_and_joins_with_what_is_signed_in(self):
        code, done = self.connect("", [f" {self.LINK} ", "1", "", ""], can_sign_in=["claude", "gh"], CODESPACES="true", GITHUB_TOKEN="only-this-repo")
        self.assertEqual(code, 0, done)
        self.assertIn(["claude", "auth", "login"], done)
        self.assertNotIn(["codex", "login", "--device-auth"], done)
        self.assertIn(["gh", "auth", "setup-git"], done)
        last = done[-1]
        self.assertEqual((last[0], last[1]), ("tmux", "new-session"))
        self.assertIn(self.LINK, last)
        offered = last[last.index("--agents") + 1].split(",")
        self.assertIn("opus", offered)
        self.assertNotIn("astra", offered)
        self.assertNotIn("--no-push", last)

    def test_without_github_nothing_is_pushed_and_without_an_agent_it_stops(self):
        code, done = self.connect(self.LINK, ["n"], signed_in=["claude", "codex"], CODESPACES="true")
        self.assertEqual((code, "--no-push" in done[-1]), (0, True))
        code, done = self.connect(self.LINK, ["", ""], CODESPACES="true")
        self.assertTrue(code)
        self.assertFalse([d for d in done if "join" in d])

    def test_api_keys_instead_of_logins(self):
        from agentos import keys
        code, done = self.connect(self.LINK, ["", "2", "2", "openrouter", "glm, big", "z-ai/glm-5.3", "", "n"], also=["gemini", "opencode"], typed=["bad", "good-o", "good-g", "good-r"],
                                  models="openrouter/z-ai/glm-5.3\nopenrouter/z-ai/glm-5.3-air\nopenrouter/big-one\nnoise\n", CODESPACES="true")
        self.assertEqual(code, 0, done)
        offered = done[-1][done[-1].index("--agents") + 1].split(",")
        self.assertEqual(sorted(offered), ["astra", "big-one", "neon", "z-ai-glm-5.3"])
        self.assertEqual(config.load(None).agents["z-ai-glm-5.3"].model, "openrouter/z-ai/glm-5.3")
        self.assertNotIn("good-", json.dumps(done))  # never on a command line, where others could see it
        self.assertEqual((keys.env("codex"), keys.env("claude"), keys.env("opencode")), ({"CODEX_API_KEY": "good-o"}, {}, {"OPENROUTER_API_KEY": "good-r"}))
        if not system.WINDOWS:
            self.assertEqual(keys.path().stat().st_mode & 0o777, 0o600)
        self.assertTrue(keys.remove("openrouter"))
        self.assertNotIn("big-one", config.load(None).agents)
        keys.path().write_text("broken")
        self.assertEqual(keys.saved(), {})

    def test_every_command_can_be_run(self):
        run = lambda *a: subprocess.run([sys.executable, "-m", "agentos", *a], cwd=self.root, capture_output=True, encoding="utf-8", stdin=subprocess.DEVNULL)
        source = (Path(__file__).parent.parent / "agentos" / "cli.py").read_text(encoding="utf-8")
        table = source[source.index("commands = {"):source.index("sys.exit(commands[")]
        names = re.findall(r"^    ([\w-]+)", run("--help").stdout, re.M)
        self.assertIn("keys", names)
        self.assertEqual([n for n in names if f'"{n}":' not in table], [])
        listed = run("keys")
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertIn("openai      OpenAI (GPT)         no key", listed.stdout)
        self.assertIn("There was no key for it.", run("keys", "remove", "openai").stdout)
        self.assertIn("say which service", run("keys", "add", "nonsense").stderr)

    def test_a_key_only_goes_to_its_own_cli(self):
        from agentos import keys
        from agentos.adapters import run_shell
        keys.save("openai", "sk-mine")
        for name, impl in (("codex", "astra"), ("claude", "opus")):
            path = self.tmp / "impl" / f"{name}.py"
            path.write_text(f"import os; open({str(self.tmp / name)!r}, 'w').write(os.environ.get('CODEX_API_KEY', 'none'))\n" + path.read_text(encoding="utf-8"), encoding="utf-8")
            asyncio.run(run_agent(config.load(None).agents[impl], Turn("hi", self.root, timeout=20), lambda *a: None))
        self.assertEqual(((self.tmp / "codex").read_text(), (self.tmp / "claude").read_text()), ("sk-mine", "none"))
        self.assertEqual(asyncio.run(run_shell("echo [$CODEX_API_KEY]", self.root)), (True, "[]"))

    def test_a_link_for_the_wifi_cant_work_in_the_cloud(self):
        code, done = self.connect("https://192.168.1.5:8000/#abc." + "0" * 32, [], CODESPACES="true")
        self.assertTrue(code)
        self.assertFalse([d for d in done if d[0] != "tmux"])


class PhoneTests(Base):
    """The phone app's own code (docs/work.js), working for a real session. Its screens are tried by real_phone.py."""
    shared = LendTests.shared

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if not NODE:
            raise unittest.SkipTest("needs Node.js")

    def claude(self, answer):
        """A stand-in for Claude's API. `answer(request)` gives an HTTP status, or a stop reason and content blocks."""
        test = self
        self.asked = []

        class Api(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, code, body, ctype="application/json"):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(body)

            def do_OPTIONS(self):  # a browser asks first
                self.send_response(204)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Headers", self.headers["Access-Control-Request-Headers"])
                self.end_headers()

            def do_GET(self):
                ok = self.headers["x-api-key"] == "sk-ant-mine"
                self.send(200 if ok else 401, b'{"data":[]}' if ok else b'{"error":{"type":"authentication_error","message":"invalid x-api-key"}}')

            def do_POST(self):
                ask = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                test.asked.append((ask, dict(self.headers.items())))
                got = answer(ask)
                if isinstance(got, int):
                    return self.send(got, b'{"error":{"type":"overloaded_error","message":"Overloaded"}}')
                stop, blocks = got
                events = [{"type": "message_start", "message": {"usage": {"input_tokens": 1000, "output_tokens": 1}}}, {"type": "ping"}]
                for i, b in enumerate(blocks):
                    empty, parts = dict(b), []
                    if b["type"] == "text":
                        empty["text"], parts = "", [{"type": "text_delta", "text": x} for x in (b["text"][:3], b["text"][3:])]
                    elif b["type"] == "thinking":
                        empty["signature"], parts = "", [{"type": "signature_delta", "signature": b["signature"]}]
                    elif b["type"] == "tool_use":
                        raw = b["input"] if isinstance(b["input"], str) else json.dumps(b["input"])
                        empty["input"], parts = {}, [{"type": "input_json_delta", "partial_json": x} for x in (raw[:5], raw[5:])]
                    events += [{"type": "content_block_start", "index": i, "content_block": empty}, *({"type": "content_block_delta", "index": i, "delta": d} for d in parts),
                               {"type": "content_block_stop", "index": i}]
                events += [{"type": "message_delta", "delta": {"stop_reason": stop}, "usage": {"output_tokens": 100}}, {"type": "message_stop"}]
                self.send(200, "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode(), "text/event-stream")

        return self.serve(Api)

    def serve(self, handler):
        api = Server(("127.0.0.1", 0), handler)
        threading.Thread(target=api.serve_forever, daemon=True).start()
        self.addCleanup(api.server_close)
        self.addCleanup(api.shutdown)
        return f"http://127.0.0.1:{api.server_port}"

    def service(self, models, steps):
        """A stand-in for the other APIs. Each step is (HTTP status, body), or the events of a streamed reply."""
        test = self
        self.asked = []

        class Api(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def send(self, code, body, ctype="application/json"):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(body)

            def do_OPTIONS(self):  # a browser asks first
                self.send_response(204)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Headers", self.headers["Access-Control-Request-Headers"])
                self.end_headers()

            def do_GET(self):
                self.send(200, json.dumps({"data": models}).encode())

            def do_POST(self):
                ask = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                test.asked.append((self.path, self.headers["Authorization"], ask))
                got = steps.pop(0)
                if isinstance(got, tuple):
                    return self.send(got[0], json.dumps(got[1]).encode())
                self.send(200, (": hello\n\n" + "".join(f"data: {e if isinstance(e, str) else json.dumps(e)}\n\n" for e in got)).encode(), "text/event-stream")
        return self.serve(Api)

    def phone(self, link, api, key="sk-ant-mine", models="claude-opus-5-6", provider="anthropic"):
        p = subprocess.Popen([NODE, str(Path(__file__).with_name("phone_lender.mjs")), link, provider, api, key, models], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, encoding="utf-8", env={**os.environ, "NODE_TLS_REJECT_UNAUTHORIZED": "0"})
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        return p

    def join_phone(self, dash, api, **how):
        link = lend.Link(dash.share.state["team"])
        me = link.post("/api/join", {"name": "Bo"})["token"]
        return self.phone(f"{link.base}/#{me}", api, **how)

    def with_phone(self, orch, dash, api, **how):
        self.join_phone(dash, api, **how)

        async def go():
            until = time.time() + 20
            while not dash.helpers.summary() and time.time() < until:
                await asyncio.sleep(0.02)
            await within(orch.execute(), 60)
        asyncio.run(go())
        return orch.s

    def test_a_phone_does_the_work_with_its_own_key(self):
        for name, text in (("run.sh", "echo old\n"), ("gone.txt", "x"), (".gitattributes", "* -text\n")):
            (self.root / name).write_bytes(text.encode())
        self.git("add", "-A")
        self.git("update-index", "--chmod=+x", "run.sh")
        (self.root / "run.sh").chmod(0o755)
        self.git("commit", "-qm", "start")
        use = lambda i, name, **input: {"type": "tool_use", "id": f"t{i}", "name": name, "input": input}
        steps = [
            529, 529,  # it is asked again
            ("tool_use", [{"type": "thinking", "thinking": "", "signature": "abc"}, {"type": "text", "text": "Looking."}, use(1, "list_files"), use(2, "read_file", path="run.sh")]),
            ("tool_use", [use(3, "edit_file", path="run.sh", old="nothing", new="x"), {"type": "tool_use", "id": "t4", "name": "write_file", "input": '{"path": "half'},
                          use(5, "write_file", path="../out.txt", content="x"), use(6, "write_file", path=".git/hooks/pre-commit", content="x")]),
            ("max_tokens", [use(7, "write_file", path="cut.txt", content="x")]),
            ("tool_use", [use(8, "edit_file", path="run.sh", old="old", new="n\u00fc"), use(9, "write_file", path="src/new.py", content="print(1)\n"), use(10, "delete_file", path="gone.txt")]),
            ("end_turn", [{"type": "text", "text": "Done. Test it with sh run.sh"}])]
        api = self.claude(lambda ask: steps.pop(0))
        self.replies(plan=[plan(task("a", "change it", "opus"))], tests=[tests("t.sh", "grep -q print src/new.py")])
        orch, dash = self.shared("Bo")
        s = self.with_phone(orch, dash, api)
        self.assertEqual(s["status"], "done", [e["text"] for e in self.store.events])
        self.assertEqual(self.by_id(s)["a"]["on"], "Bo")
        self.assertEqual((self.root / "run.sh").read_text(encoding="utf-8"), "echo n\u00fc\n")
        self.assertIn("100755", self.git("ls-files", "-s", "run.sh"))
        self.assertTrue((self.root / "src/new.py").exists())
        self.assertFalse((self.root / "gone.txt").exists() or (self.root / "cut.txt").exists())
        asks = [a for a, _ in self.asked]
        for a, b in zip(asks, asks[1:]):  # what was said is never changed, or Claude refuses its own thinking
            self.assertEqual(b["messages"][:len(a["messages"])], a["messages"])
        self.assertEqual(asks[3]["messages"][1]["content"][0], {"type": "thinking", "thinking": "", "signature": "abc"})
        self.assertIn("run.sh (9 bytes)", asks[3]["messages"][2]["content"][0]["content"])
        self.assertEqual([r.get("is_error") for r in asks[4]["messages"][-1]["content"]], [True] * 4)
        self.assertTrue(asks[5]["messages"][-1]["content"][0]["is_error"])
        head = {k.lower(): v for k, v in self.asked[0][1].items()}
        self.assertEqual((head["x-api-key"], head["anthropic-version"], head["anthropic-beta"]), ("sk-ant-mine", "2026-10-21", "server-side-fallback-2026-07-01"))
        self.assertEqual((asks[0]["model"], asks[0]["fallbacks"]), ("claude-opus-5-6", "default"))
        self.assertGreater(s["lent"]["Bo"], 0)
        self.assertNotIn("sk-ant-mine", json.dumps(s) + json.dumps(self.store.events))

    def test_openai(self):
        (self.root / "a.txt").write_bytes(b"one\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "start")
        call = lambda i, name, **a: {"type": "function_call", "id": f"fc{i}", "call_id": f"c{i}", "name": name, "arguments": json.dumps(a), "status": "completed"}
        thought = {"type": "reasoning", "id": "rs1", "summary": [], "encrypted_content": "secret"}
        say = lambda text: {"type": "message", "id": "m", "role": "assistant", "status": "completed", "content": [{"type": "output_text", "text": text, "annotations": []}]}

        def reply(*output, kind="completed", **more):
            usage = {"input_tokens": 1_000_000 // 4, "input_tokens_details": {"cached_tokens": 200_000}, "output_tokens": 1000, "total_tokens": 251_000}
            return [{"type": "response.created"}, {"type": "response.output_text.delta", "delta": "x"},
                    {"type": f"response.{kind}", "response": {"status": kind, "output": list(output), "usage": usage, **more}}]
        api = self.service([{"id": "text-embedding-3-large", "created": 9}, {"id": "gpt-5", "created": 1}, {"id": "gpt-6.3-astra", "created": 3}, {"id": "gpt-7", "created": 5}], [
            (429, {"error": {"message": "Rate limit reached", "type": "requests", "code": "rate_limit_exceeded"}}),
            reply(thought, call(1, "read_file", path="a.txt"), call(2, "edit_file", path="a.txt", old="nothing", new="x")),
            reply(call(3, "write_file", path="cut.txt", content="x"), kind="incomplete", incomplete_details={"reason": "max_output_tokens"}),
            reply(call(4, "edit_file", path="a.txt", old="one", new="two")), reply(say("Done."))])
        self.replies(plan=[plan(task("a", "change it", "astra"))])
        orch, dash = self.shared("Bo")
        s = self.with_phone(orch, dash, api, provider="openai", key="sk-mine", models="gpt-6.3-astra")
        self.assertEqual((s["status"], self.by_id(s)["a"]["on"]), ("done", "Bo"), [e["text"] for e in self.store.events])
        self.assertEqual((self.root / "a.txt").read_text(), "two\n")
        self.assertFalse((self.root / "cut.txt").exists())
        self.assertEqual({(p, k) for p, k, _ in self.asked}, {("/responses", "Bearer sk-mine")})
        asks = [a for _, _, a in self.asked]
        self.assertEqual((asks[0]["store"], asks[0]["include"], asks[0]["reasoning"]), (False, ["reasoning.encrypted_content"], {"effort": "high"}))
        for a, b in zip(asks, asks[1:]):
            self.assertEqual(b["input"][:len(a["input"])], a["input"])
        self.assertIn(thought, asks[2]["input"])
        self.assertEqual([(x["call_id"], x["output"][:9]) for x in asks[2]["input"][-2:]], [("c1", "one\n"), ("c2", "Error: Th")])
        self.assertIn("cut off", asks[3]["input"][-1]["content"])
        self.assertAlmostEqual(s["lent"]["Bo"], 4 * (50_000 * 8 + 200_000 * .4 + 1000 * 40) / 1e6, 4)

    def test_what_a_key_can_use(self):
        api = self.service([{"id": "models/gemini-embedding-1", "created": 9}, {"id": "models/old", "created": 1}, {"id": "models/new", "created": 5}, {"id": "models/gemini-4-neon"},
                            {"id": "no-tools", "supported_parameters": ["temperature"]}], [])
        _, dash = self.shared("Bo")
        said = self.join_phone(dash, api, provider="google", key="k", models="gemini-4-neon,vendor/some-model:free").stdout
        self.assertEqual(said.readline().strip(), "MODELS gemini-4-neon,new,old")
        self.assertIn("2 models", said.readline())
        agents = dash.helpers.all["Bo"].agents
        self.assertEqual({n: a.model for n, a in agents.items()}, {"neon": "gemini-4-neon", "vendor-some-model-free": "vendor/some-model:free"})
        self.assertEqual({a.levels() == ["low", "medium", "high"] for a in agents.values()}, {True})  # how hard they can be told to think

    def test_how_hard_a_phones_model_thinks(self):
        no = lambda e: (400, {"error": {"message": f"Unsupported value: '{e}' is not supported with this model.", "type": "invalid_request_error", "param": "reasoning.effort", "code": "unsupported_value"}})
        reply = lambda *output: [{"type": "response.completed", "response": {"status": "completed", "output": [*output], "usage": {"input_tokens": 10, "output_tokens": 1}}}]
        write = lambda name: reply({"type": "function_call", "id": "f", "call_id": "c", "name": "write_file", "arguments": json.dumps({"path": name, "content": "1"}), "status": "completed"})
        done = reply({"type": "message", "id": "m", "role": "assistant", "status": "completed", "content": [{"type": "output_text", "text": "Done.", "annotations": []}]})
        api = self.service([{"id": "gpt-6.3-astra"}], [no("max"), no("xhigh"), write("a.txt"), done, write("b.txt"), done])
        self.replies(plan=[plan(task("a", "write a", "astra"), task("b", "write b", "astra", ["a"]))])
        g.ensure_commit(self.root)
        orch, dash = self.shared("Bo")
        orch.agents["astra"].takes = [*config.EFFORTS]
        orch.set_efforts({"astra": "max"})
        s = self.with_phone(orch, dash, api, provider="openai", key="sk-mine", models="gpt-6.3-astra")
        self.assertEqual((s["status"], [t["on"] for t in s["tasks"]]), ("done", ["Bo", "Bo"]), [e["text"] for e in self.store.events])
        self.assertEqual([a["reasoning"]["effort"] for _, _, a in self.asked], ["max", "xhigh", "high", "high", "high", "high"])
        self.assertEqual([e["text"] for e in self.store.events if e["kind"] == "warn"], ["GPT-6.3 Astra can't think that hard. It works at high effort"])

    def test_the_api_most_others_have(self):
        (self.root / "a.txt").write_bytes(b"one\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "start")
        delta = lambda end=None, **d: {"choices": [{"index": 0, "delta": d, "finish_reason": end}]}
        signed = {"google": {"thought_signature": "sig"}}
        usage = {"choices": [], "usage": {"prompt_tokens": 1000, "completion_tokens": 10, "total_tokens": 3000}}  # thinking is only in the total
        tool = lambda name, args, id="", at=0, **more: {"index": at, "id": id, "type": "function", "function": {"name": name, "arguments": args}, **more}
        api = self.service([{"id": "models/gemini-4-neon"}], [
            (400, [{"error": {"code": 400, "message": "Invalid JSON payload received. Unknown name \"stream_options\"", "status": "INVALID_ARGUMENT"}}]),
            [delta(reasoning_content="Let me "), delta(reasoning_content="look."),
             delta(content="Looking.", tool_calls=[tool("read_file", '{"path": "a.txt"}', "x1", extra_content=signed)]),
             delta(tool_calls=[tool("list_files", "{}", "x2")]),  # the same index, but another call
             delta("stop", content=""), usage, "[DONE]"],  # "stop", although it wants tools
            [delta(content="broke off")],
            [delta(tool_calls=[tool("edit_file", '{"path": "a.txt", ', "x3")]), delta(tool_calls=[{"index": 0, "function": {"arguments": '"old": "one", "new": "two"}'}}]),
             delta(tool_calls=[tool("write_file", '{"path": ', "x4", 1)]), delta("tool_calls"), usage, "[DONE]"],
            [delta(content=[{"type": "thinking", "thinking": []}, {"type": "text", "text": "Done."}]), delta("stop"), usage, "[DONE]"]])
        self.replies(plan=[plan(task("a", "change it", "neon"))])
        orch, dash = self.shared("Bo")
        s = self.with_phone(orch, dash, api, provider="google", key="AIza", models="gemini-4-neon")
        self.assertEqual((s["status"], self.by_id(s)["a"]["on"]), ("done", "Bo"), [e["text"] for e in self.store.events])
        self.assertEqual((self.root / "a.txt").read_text(), "two\n")
        self.assertEqual({(p, k) for p, k, _ in self.asked}, {("/chat/completions", "Bearer AIza")})
        asks = [a for _, _, a in self.asked]
        self.assertEqual(["stream_options" in a for a in asks], [True, False, False, False, False])
        back = asks[2]["messages"][2:]
        self.assertEqual((back[0]["content"], back[0]["reasoning_content"]), ("Looking.", "Let me look."))
        self.assertEqual([(c["id"], c["function"]["name"], c.get("extra_content")) for c in back[0]["tool_calls"]], [("x1", "read_file", signed), ("x2", "list_files", None)])
        self.assertEqual([(m["role"], m["tool_call_id"], m["content"]) for m in back[1:]], [("tool", "x1", "one\n"), ("tool", "x2", "a.txt (4 bytes)\n")])
        self.assertEqual(asks[4]["messages"][-3]["tool_calls"][1]["function"]["arguments"], "{}")  # what can't be read isn't sent back
        self.assertIn("wasn't valid", asks[4]["messages"][-1]["content"])
        self.assertAlmostEqual(s["lent"]["Bo"], 3 * (1000 * 3 + 2000 * 15) / 1e6, 4)

    def test_an_answer_in_a_form(self):
        say = lambda text: [{"choices": [{"delta": {"content": text}, "finish_reason": "stop"}]}, {"choices": [], "usage": {"prompt_tokens": 1, "completion_tokens": 1, "cost": 0.25}}, "[DONE]"]
        api = self.service([{"id": "some-model"}], [say("Sure!"), say('```json\n{"a": "yes"}\n```'), (402, {"error": {"message": "Insufficient credits", "code": 402}})])
        g.ensure_commit(self.root)
        _, dash = self.shared("Bo")
        self.join_phone(dash, api, provider="openrouter", key="k", models="some-model").stdout.readline()
        until = time.time() + 20
        while not dash.helpers.summary() and time.time() < until:
            time.sleep(0.02)
        turn = Turn("?", self.root, readonly=True, schema={"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"]}, timeout=30)
        ask = lambda: asyncio.run(dash.helpers.run(dash.helpers.all["Bo"].agents["some-model"], turn, lambda *a: None))
        r = ask()
        self.assertEqual((r.ok, r.data, r.cost), (True, {"a": "yes"}, 0.5), r.fault)
        self.assertNotIn("write_file", json.dumps(self.asked[0][2]["tools"]))
        self.assertEqual(ask().fault.kind, "auth")

    def test_a_limited_key_falls_back_to_the_host(self):
        api = self.claude(lambda ask: 529)
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt", "opus"))])
        orch, dash = self.shared("Bo")
        s = self.with_phone(orch, dash, api)
        self.assertEqual((s["status"], self.by_id(s)["a"]["on"]), ("done", ""), s["error"])

    def test_files_from_a_windows_host(self):
        script = """import { Project } from "./docs/work.js"
            const p = new Project([{ path: "a", data: btoa("one\\r\\ntwo\\r\\nend\\r\\n") }])
            p.edit("a", "one\\ntwo", "1\\n2\\n3", false); p.edit("a", "end", "$&", false)
            process.stdout.write(JSON.stringify(p.text("a")))"""
        p = subprocess.run([NODE, "--input-type=module", "-e", script], cwd=Path(__file__).parent.parent, capture_output=True, encoding="utf-8")
        self.assertEqual(json.loads(p.stdout or p.stderr), "1\r\n2\r\n3\r\n$&\r\n")

    def test_what_a_phone_refuses(self):
        api = self.claude(lambda ask: 500)
        _, dash = self.shared("Bo")
        link = dash.share.state["team"]
        said = lambda *a, **k: next(x for x in self.phone(*a, **k).stdout if not x.startswith("MODELS"))
        self.assertIn("invalid x-api-key", said(link, api, "wrong"))
        self.assertIn("isn't encrypted", said("http://192.168.1.2:1/#abc", api))
        self.assertIn("the link is old", said(link.replace("/#", "/#x"), api))

    def test_changes_only_touch_the_projects_files(self):
        g.ensure_commit(self.root)
        base = lend.snapshot(self.root)
        for path in ("../x", ".git/config", "a/../../x", "/etc/x"):
            with self.assertRaises(g.GitError, msg=path):
                lend.with_changes(self.root, base, [{"path": path, "data": "eA=="}])


class SandboxTests(Base):
    settings = {"containers": "auto", "image": "", "network": True, "memory": ""}

    def test_without_an_engine(self):
        said = []
        with mock.patch("agentos.sandbox.engine", return_value=("", "Docker isn't installed")):
            box = sandbox.Sandbox(self.settings, "r", lambda k, t: said.append(t))
            self.assertEqual(asyncio.run(box.run("echo hi", self.root)), (True, "hi"))
            self.assertIn("directly on this computer", said[0])  # never silently
            strict = sandbox.Sandbox({**self.settings, "containers": "always"}, "r")
            with self.assertRaisesRegex(sandbox.SandboxError, "isn't installed"):
                asyncio.run(strict.run("touch ran", self.root))
        self.assertFalse((self.root / "ran").exists())

    def test_commands_that_would_wait(self):
        """Some test runners wait for the next change unless CI is set. With it, some package managers refuse to install what is new."""
        seen = lambda setup: asyncio.run(sandbox.Sandbox({**self.settings, "containers": "off"}, "r").run("echo ${CI-none}", self.root, setup=setup))
        for before in ({}, {"CI": "true"}):
            with mock.patch.dict(os.environ, before):
                self.assertEqual((seen(False), seen(True)), ((True, "1"), (True, "none")))
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), setup='echo "setup ${CI-none}" >> "$FAKE/ci"', verify='echo "check ${CI-none}" >> "$FAKE/ci"')])
        s = self.go(self.make())
        self.assertEqual((s["status"], {*(self.fake / "ci").read_text().splitlines()}), ("done", {"setup none", "check 1"}), s["error"])

    def test_a_run_that_must_be_contained_stops_without_an_engine(self):
        orch = self.make()
        orch.box = sandbox.Sandbox({**self.settings, "containers": "always"}, "r")
        with mock.patch("agentos.sandbox.engine", return_value=("", "docker isn't running")):
            s = self.go(orch)
        self.assertEqual(s["status"], "failed")
        self.assertIn("docker isn't running", s["error"])

    @unittest.skipUnless(IMAGE and sandbox.engine()[0], "needs a container engine and AGENTOS_TEST_IMAGE")
    def test_in_a_real_container(self):
        g.ensure_commit(self.root)
        wt = self.tmp / "wt"
        g.add_worktree(self.root, wt, "x", "HEAD")
        box = sandbox.Sandbox({**self.settings, "image": "" if IMAGE == "default" else IMAGE, "network": False}, "test-run")

        async def go():
            async def sh(cmd, timeout=60):
                return await box.run(cmd, wt, timeout)
            self.assertEqual((await sh("echo made > file; cat file"))[1].strip(), "made")
            self.assertEqual(((await sh("echo ${CI-none}"))[1].strip(), (await box.run("echo ${CI-none}", wt, 60, setup=True))[1].strip()), ("1", "none"))
            self.assertEqual((wt / "file").read_text(), "made\n")
            if hasattr(os, "getuid"):
                self.assertEqual((wt / "file").stat().st_uid, os.getuid())
            self.assertFalse((await sh("exit 3"))[0])
            self.assertFalse((await sh(f"ls '{self.root}'"))[0])  # nothing else of this computer
            self.assertFalse((await sh("echo x > .git"))[0])
            self.assertFalse((await sh("wget -T 3 -q -O- http://example.com"))[0])  # network = false
            self.assertEqual((await sh("env"))[1].count(str(self.fake)), 0)
            if IMAGE == "default":
                ok, text = await sh("node -v && npm -v && python3 -m venv /tmp/v && pip --version && git --version && make -v && gcc --version && jq --version")
                self.assertTrue(ok, text)
                self.assertTrue((await sh("mkdir -p ~/.local/lib && touch ~/.local/lib/kept"))[0])
                self.assertTrue((await sh("ls ~/.local/lib/kept"))[0])  # what setup installs is there for the checks
            ok, text = await sh("sleep 40", 2)
            self.assertTrue(not ok and "timed out" in text)
        asyncio.run(go())
        left = subprocess.run([box.exe, "ps", "-aq", "--filter", "label=agentos.run=test-run"], capture_output=True, text=True).stdout
        self.assertEqual(left, "")
        box.drop(wt)

    @unittest.skipUnless(IMAGE == "default" and sandbox.engine()[0], "needs a container engine and our own image")
    def test_a_product_in_a_real_container(self):
        """It can be seen from this computer, also if it only listens to the container itself, as many dev servers do."""
        g.ensure_commit(self.root)
        wt = self.tmp / "wt"
        g.add_worktree(self.root, wt, "x", "HEAD")
        (wt / "index.html").write_text(page("There"))
        (wt / "serve.js").write_text("require('http').createServer((q, a) => a.end(require('fs').readFileSync('index.html'))).listen(process.env.PORT, 'localhost')")
        box = sandbox.Sandbox({**self.settings, "image": ""}, "test-run")

        async def go():
            self.assertTrue(await box.ready())
            for cmd in ("python3 -m http.server $PORT --bind 0.0.0.0", "python3 -m http.server $PORT --bind 127.0.0.1", "node serve.js"):
                run = running.Running(cmd, wt, box)
                try:
                    self.assertTrue(await run.start(60), (cmd, run.said()))
                    self.assertIn("<title>There</title>", (await asyncio.to_thread(fetch, run.address + "/"))[2].decode(), cmd)
                finally:
                    await run.stop()
            run = running.Running("echo oh no; exit 3", wt, box)
            self.assertFalse(await run.start(60))
            self.assertIn("oh no", run.said())
            await run.stop()
        asyncio.run(go())
        self.assertEqual(subprocess.run([box.exe, "ps", "-aq", "--filter", "label=agentos.run=test-run"], capture_output=True, text=True).stdout, "")
        box.drop(wt)


class RecoveryTests(Base):
    """Crashes, power cuts and other surprises."""

    def test_run_ids(self):
        ids = [O.new_run_id() for _ in range(500)]
        self.assertEqual(len(set(ids)), 500)
        self.assertEqual([i[:18] for i in ids], sorted(i[:18] for i in ids))
        # Older ones had no year, so names alone put December after next January.
        for name, created in (("1231-235900", 100), ("0101-000100", 200), ("broken", None)):
            path = runs_dir(self.root) / name
            path.mkdir(parents=True)
            (path / "state.json").write_text(json.dumps({"created": created}) if created else "{")
        self.assertEqual(O.latest_run(self.root).name, "0101-000100")

    def crash(self, orch, when):
        """Stop the way a power cut does: nothing is cleaned up."""
        async def run():
            job = asyncio.create_task(orch.execute())
            while not when(orch.s):
                await asyncio.sleep(0.01)
            self.at_crash = json.loads(json.dumps(orch.s))
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)
        asyncio.run(run())

    def test_cut_off_run_goes_on_where_it_was(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), task("b", "SH: [ -f $FAKE/x ] || { touch $FAKE/x; sleep 30; }; echo 1 > b.txt", deps=["a"]))])
        orch = self.make()
        self.crash(orch, lambda s: (self.fake / "x").exists())
        self.assertTrue(O.unfinished(self.at_crash))
        self.assertFalse(O.unfinished(orch.s))  # stopping it properly isn't a crash
        s = self.at_crash
        O.ready_to_resume(s)
        # Git was killed halfway, too.
        gitdir = Path(self.git("rev-parse", "--absolute-git-dir", cwd=orch.integ_wt))
        (gitdir / "index.lock").write_text("")
        store = Store(self.store.path, s)
        self.stores.append(store)
        again = Orchestrator(self.root, config.load(self.root), store, auto_approve=True)
        s = self.go(again)
        self.assertEqual((s["status"], [t["status"] for t in s["tasks"]]), ("done", ["done", "done"]), s["error"])
        self.assertEqual(sum("handoff" in e["text"] and e["task"] == "a" and e["kind"] == "text" for e in store.events) <= 1, True)

    def test_what_was_only_tried_out_is_gone_after_a_crash(self):
        """The orchestrator tries things in the agent's checkout while it writes tests. None of that may end up in the work."""
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))], tests=[{**NO_TESTS, "SH": "echo 2 > a.txt; echo 3 > b.txt; touch $FAKE/x; sleep 30"}, NO_TESTS])
        with mock.patch.object(O.g, "scrub"):  # nothing is cleaned up when the power is cut
            self.crash(self.make(), lambda s: (self.fake / "x").exists())
        s = self.at_crash
        self.assertEqual(s["tasks"][0]["status"], "testing")
        O.ready_to_resume(s)
        store = Store(self.store.path, s)
        self.stores.append(store)
        s = self.go(Orchestrator(self.root, config.load(self.root), store, auto_approve=True))
        self.assertEqual((s["status"], self.git("ls-files"), (self.root / "a.txt").read_text()), ("done", "a.txt", "1\n"), s["error"])

    @unittest.skipIf(system.WINDOWS, "there, they end with us")
    def test_processes_left_running_are_ended(self):
        notes = self.tmp / "running"
        p = subprocess.Popen(["sleep", "60"], start_new_session=True)
        notes.mkdir()
        (notes / str(p.pid)).write_text(system._born(p.pid))
        (notes / "1").write_text("another process had this number")
        self.assertEqual(system.reap(notes), 1)
        self.assertEqual(p.wait(5), -9)
        self.assertEqual(list(notes.iterdir()), [])

    def test_the_commit_of_every_check_is_recorded(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt", verify="test -f a.txt"), verify="test -f a.txt")])
        s = self.go(self.make())
        self.assertEqual(s["status"], "done", s["error"])
        self.assertEqual([c["what"] for c in s["checks"]], ["check", "verify", "combined"])
        for c in s["checks"]:
            self.git("cat-file", "-e", f"{c['sha']}^{{commit}}")
            self.assertTrue(c["ok"] and not c["loose"], c)
        self.assertEqual(s["checks"][-1]["sha"], s["approved_sha"])
        self.assertEqual(self.git("rev-parse", "HEAD"), s["approved_sha"])


class AppTests(Base):
    """The start screen of the desktop app. tests/real_app.py tries the icon and the window."""

    def setUp(self):
        super().setUp()
        home = mock.patch.object(desktop.Path, "home", return_value=self.tmp)
        home.start()
        self.addCleanup(home.stop)
        self.app = desktop.App()
        self.addCleanup(self.app.close)

    def test_projects_open_close_and_continue(self):
        self.replies(plan=[plan(task("a", "SH: sleep 30"))])
        call = lambda link, path, text=None: ShareTests.call(self, link, path, text)  # noqa: E731
        url = self.app.act("new", {"name": "My game!"})["url"]
        root = self.tmp / "AgentOS" / "My game"
        d = call(url, "/api/state")
        self.assertEqual((d["state"]["status"], d["home"]), ("idle", self.app.url))
        self.assertEqual(self.app.act("open", {"path": str(root)})["url"], url)  # not a second one
        self.assertEqual([(p["name"], p["unfinished"]) for p in desktop.projects()], [("My game", False)])
        call(url, "/api/message", "a game")

        def until(status):
            for _ in range(200):
                if call(url, "/api/state")["state"]["status"] == status:
                    return
                time.sleep(0.1)
            self.fail(f"never {status}")
        until("approval")
        call(url, "/api/approve", "")
        until("running")
        self.app.open[str(desktop.existing(str(root)))].close()
        p = desktop.projects()[0]
        self.assertEqual((p["goal"], p["status"], p["unfinished"]), ("a game", "stopped", True))
        url = self.app.act("open", {"path": p["path"], "resume": True})["url"]
        until("running")

    def test_what_cannot_be_opened_is_explained(self):
        (self.tmp / "plain").mkdir()
        for kind, d, why in (("new", {"name": " ../ "}, "a name"), ("open", {"path": "nope"}, "doesn't exist"),
                             ("open", {"path": str(self.tmp / "plain")}, "isn't a git project")):
            with self.assertRaisesRegex(desktop.AppError, why):
                self.app.act(kind, d)
        g.git(self.tmp, "init", "-q")
        with self.assertRaisesRegex(desktop.AppError, "home folder"):
            self.app.act("open", {"path": str(self.tmp / "plain")})
        g.ensure_commit(self.root)
        g.git(self.root, "checkout", "-q", "--detach")
        with self.assertRaisesRegex(desktop.AppError, "HEAD is detached"):
            self.app.act("open", {"path": str(self.root)})
        ShareTests.refused(self, 403, self.app.base + "/#wrong", "/api/home")

    call = lambda self, *a, **k: ShareTests.call(self, *a, **k)  # noqa: E731

    def test_icons(self):
        desktop.mac_app(self.tmp / "AgentOS.app", ["/some where/python", "-m", "agentos", "app"])
        script = (self.tmp / "AgentOS.app/Contents/MacOS/AgentOS").read_text(encoding="utf-8")
        self.assertIn("exec '/some where/python' -m agentos app", script)
        self.assertTrue((self.tmp / "AgentOS.app/Contents/Resources/icon.icns").read_bytes().startswith(b"icns"))
        if sys.platform == "linux":
            with mock.patch("agentos.app.shutil.which", return_value=None), mock.patch.dict(os.environ, {"XDG_DATA_HOME": ""}):
                (self.tmp / "Desktop").mkdir()
                made = desktop.install()
                self.assertEqual(len(made), 2)
                self.assertIn('"agentos" "app"', made[0].read_text())
                self.assertEqual(desktop.uninstall(), made)


class PaneTests(Base):
    TEAM = [{"id": f"m{i}", "role": f"role {i}"} for i in range(5)]

    def open(self, kind, answers):
        said = []

        def run(*argv):
            said.append(argv)
            return answers.pop(0) if answers else ""
        with mock.patch("agentos.panes.run", run), mock.patch("agentos.panes.shutil.which", lambda n: n), \
                mock.patch.dict(os.environ, {panes.INSIDE[kind]: "1"}):
            p = panes.Panes("auto", self.root, "r1")
            self.assertEqual(p.kind, kind)
            p.sync(self.TEAM[:4])
            before = len(said)
            p.sync(self.TEAM[:4])
            self.assertEqual(len(said), before)
            p.sync(self.TEAM)
        return said

    def test_tmux(self):
        said = self.open("tmux", ["@7"])
        self.assertEqual([c[1] for c in said].count("split-window"), 4)
        self.assertTrue(all("@7" in c for c in said[1:]))
        self.assertIn("agentos watch m0 --run r1", said[0][-1])

    def test_zellij(self):
        said = self.open("zellij", ["3"])
        self.assertEqual([c[2] for c in said], ["new-tab"] + ["new-pane"] * 4)
        self.assertTrue(all(c[c.index("--tab-id") + 1] == "3" for c in said[1:]))

    def test_cmux_splits_evenly(self):
        said = self.open("cmux", ["OK workspace:2", "* surface:10  zsh", *(f"OK surface:{n} workspace:2" for n in range(11, 15))])
        self.assertEqual([(c[2], c[c.index("--surface") + 1]) for c in said[2:]],
                         [("right", "surface:10"), ("down", "surface:10"), ("down", "surface:11"), ("right", "surface:10")])

    @unittest.skipIf(system.WINDOWS, "neither of them is there")
    def test_one_inside_the_other(self):
        """The nearest one is ours."""
        me, asked = os.getpid(), lambda pid: panes.run("ps", "-o", "ppid=", "-o", "comm=", "-p", str(pid))
        self.assertEqual(asked(me).split()[0], str(os.getppid()))  # a Mac has other ideas about how to ask for two things
        with mock.patch("agentos.panes.shutil.which", lambda n: n), mock.patch.dict(os.environ, {"TMUX": "1", "ZELLIJ": "1"}):
            self.assertIn(panes.detect(), ("tmux", "zellij"))
            for first, second in (("tmux", "zellij"), ("zellij", "tmux")):
                with mock.patch("agentos.panes.run", lambda *argv: {me: "20 python3", 20: f"10 {first}: server", 10: f"1 {second}"}[int(argv[-1])]):
                    self.assertEqual(panes.detect(), first)
            with mock.patch("agentos.panes.run", lambda *argv: "something else"):
                self.assertEqual(panes.detect(), "tmux")

    def test_outside_a_multiplexer(self):
        with mock.patch("agentos.panes.shutil.which", lambda n: n):
            with self.assertRaisesRegex(panes.PanesError, "inside zellij"):
                panes.Panes("zellij", self.root, "r1")
        with mock.patch("agentos.panes.shutil.which", lambda n: None):
            with self.assertRaisesRegex(panes.PanesError, "install tmux"):
                panes.Panes("auto", self.root, "r1")


class MiscTests(Base):
    def test_no_part_of_the_orchestrator_hides_anothers(self):
        """It's made of several parts that all work on the same object. So a name can only mean one thing, also if it's an attribute here and a method there."""
        parts, seen = [c for c in Orchestrator.__mro__ if c is not object], {}
        for c in parts:
            for n in vars(c):
                if not n.startswith("__"):
                    seen.setdefault(n, []).append(c.__name__)
        self.assertEqual({n: c for n, c in seen.items() if len(c) > 1}, {})
        kept = {n for c in parts for n in re.findall(r"self\.(\w+)(?:: [^=\n]+)? = ", Path(sys.modules[c.__module__].__file__).read_text(encoding="utf-8"))}
        self.assertEqual(kept & {*seen}, set())

    def test_a_stop_is_never_lost(self):
        """On Python 3.11 asyncio.wait_for swallows it if a task is stopped in the very moment its wait is over. Then it goes on, and whoever waits for its end waits forever."""
        self.assertEqual([p.name for p in Path(live.__file__).parent.glob("*.py") if re.search(r"asyncio\.wait_for|import wait_for", p.read_text(encoding="utf-8"))], [])

    def test_config_errors_are_explained(self):
        for bad, msg in [({"run": {"max_agent": 3}}, "max_agent"), ({"run": {"review": False}}, "no longer exists"), ({"run": {"autonomy": "x"}}, "guarded"),
                         ({"agents": {"z": {"cli": "zed"}}}, "zed"), ({"orchestrator": {"agent": "zz"}}, "zz"),
                         ({"run": {"max_agents": "4"}}, "a whole number"), ({"agents": {"opus": {"modle": "x"}}}, "modle")]:
            with self.assertRaisesRegex(config.ConfigError, msg):
                config.build(config._merge(config.DEFAULTS, bad))
        path = self.root / ".agentos" / "config.toml"
        path.parent.mkdir(exist_ok=True)
        path.write_text('[run]\nmax_agents = true\nport = 99999\nautonmy = "yolo"\n[agents.opus]\nmax_parallel = 0\neffort = 3\n[agents.new]\nmodel = "x"\n'
                        '[project]\ncopy = [1]\n[projct]\n')
        with self.assertRaises(config.ConfigError) as e:  # all at once, and in which file
            config.load(self.root)
        for part in (str(path), "max_agents should be a whole number", "from 1 to 65535", "Did you mean autonomy", "opus.max_parallel", "opus.effort should be text",
                     "agents.new needs a cli", "project.copy should be a list", "Did you mean project"):
            self.assertIn(part, str(e.exception))
        path.write_text("[run\n")
        with self.assertRaisesRegex(config.ConfigError, "config.toml"):
            config.load(self.root)

    def test_template_is_valid(self):
        path = self.root / ".agentos/config.toml"
        path.parent.mkdir()
        path.write_text(config.TEMPLATE)
        self.assertEqual(config.load(self.root), config.build(config.DEFAULTS))

    def test_the_guide_and_the_readme_fit_this_version(self):
        here = Path(config.__file__).parent.parent
        guide, readme = (here / "guide" / "source" / "guide.html").read_text(encoding="utf-8"), (here / "README.md").read_text(encoding="utf-8")
        pages = len(re.findall(rb"/Type /Page\b", (here / "guide" / "AgentOS-Guide.pdf").read_bytes()))
        self.assertIn(f"The guide (PDF, {pages} pages)", readme)
        self.assertIn(f"For version {__version__},", guide)
        self.assertEqual({*re.findall(r"pictures/([\w-]+\.jpg)", guide)}, {p.name for p in (here / "guide" / "source" / "pictures").iterdir()})
        self.assertEqual([x for x in re.findall(r"assets/[\w-]+\.\w+", readme) if not (here / x).exists()], [])

    def test_changing_a_loaded_config_leaves_defaults_alone(self):
        config.load(None).run["max_revisions"] = 99
        self.assertEqual(config.load(None).run["max_revisions"], 2)

    def test_minutes(self):
        self.assertEqual([minutes(x) for x in ("90", "90m", "3h", "2h30m", "1.5h")], [90, 90, 180, 150, 90])
        for bad in ("", "h", "soon", "0"):
            with self.assertRaises(Exception):
                minutes(bad)

    def test_dashboard_needs_its_token(self):
        self.make()
        got = []
        dash = Dashboard(self.store, 0, lambda *a: got.append(a))
        self.addCleanup(dash.close)

        def call(path, token, body=None):
            req = urllib.request.Request(dash.base + path, body, {"X-Token": token})
            return urllib.request.urlopen(req, timeout=5).read()
        for path, body in (("/api/state", None), ("/api/approve", b"{}")):
            with self.assertRaises(urllib.error.HTTPError) as e:
                call(path, "wrong", body)
            e.exception.close()
        self.assertEqual(got, [])
        self.assertEqual(json.loads(call("/api/state", dash.token))["state"]["goal"], "build a thing")
        call("/api/message", dash.token, b'{"text":"hi"}')
        self.assertEqual(got, [("message", "hi", "")])


class Simulated(Base):
    def simulated(self, goal="a todo app", browser="off"):
        root, cfg = simulate.project(), simulate.settings()
        cfg.checks["browser"] = browser
        g.ensure_commit(root)
        g.add_excludes(root)
        state = new_state(root, goal, None)
        state["simulated"] = True
        store = Store(runs_dir(root) / state["id"], state)
        self.stores.append(store)
        return root, Orchestrator(root, cfg, store, auto_approve=True)

    @staticmethod
    def typed(where, *args):
        """As on a computer without Chrome or Edge, which is quicker."""
        with mock.patch.dict(os.environ, {simulate.PACE: "0"}):
            p = subprocess.run([sys.executable, "-c", "from agentos import app, cli\napp.browser = lambda: ''\ncli.main()", *args], cwd=where, stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", timeout=60)
        return p.returncode, p.stdout + p.stderr


class SimulateTests(Simulated):
    """Pretend agents, real everything else."""

    def test_pointing_and_choosing(self):
        """The pretend agents understand simple wishes, and show different ways."""
        with mock.patch.dict(os.environ, {simulate.PACE: "0"}):
            root, orch = self.simulated("Second Fridge\nA web app where neighbours post food")

            async def run():
                job = asyncio.create_task(orch.execute())
                while self.by_id(orch.s).get("data", {}).get("status") != "done":
                    await asyncio.sleep(0.02)
                orch.submit(*pin('make it green and say "Take it"', kind="button", words="Pick it up", selector="#list > li:nth-of-type(2) > button", html="<button>Pick it up</button>"))
                orch.submit(*pin("", 3, words="Too good to throw away", selector="body > main > section > h1", html="<h1>Too good to throw away</h1>", looks="800×66 px, text 66px/64px x weight 850, colour x"))
                while not (a := next((a for a in orch.s["asks"] if a["kind"] == "ways" and a.get("all")), None)):
                    await asyncio.sleep(0.02)
                ways = [t for t in orch.s["tasks"] if t.get("way")]
                styles = {system.read(orch.home / t["id"] / "style.css") for t in ways}
                orch.submit("answer", json.dumps({"id": a["id"], "ok": True, "pick": ways[1]["id"], "text": "but in blue"}))
                await job
                return styles
            styles = asyncio.run(within(run(), 60))
        s = self.by_id(orch.s)
        self.assertEqual((orch.s["status"], len(styles), [s[f"pin-2-{x}"]["status"] for x in "abc"]), ("done", 3, ["cancelled", "done", "cancelled"]), orch.s["error"])
        self.assertIn('take: "Take it"', system.read(root / "data.js"))
        style = system.read(root / "style.css")
        self.assertTrue(pretend.COLOURS["green"] in style and pretend.COLOURS["blue"] in style, style[-900:])
        self.assertEqual(self.calls(), [])

    @unittest.skipUnless(BROWSER, "needs Chrome or Edge")
    def test_the_pretend_product_opens(self):
        if hasattr(os, "geteuid") and not os.geteuid():
            os.environ["AGENTOS_BROWSER_FLAGS"] = "--no-sandbox"  # Chrome won't run as root without that
        with mock.patch.dict(os.environ, {simulate.PACE: "0"}), mock.patch.object(desktop, "browser", return_value=BROWSER):
            root, orch = self.simulated("Second Fridge\nA web app where neighbours post food", "auto")
            s = self.go(orch)
        self.assertEqual((s["status"], s["opens"]["says"], s["opens"]["errors"]), ("done", "", []), s["error"])
        seen = eyes.Album(root).have[g.out(root, "rev-parse", "HEAD")]
        self.assertEqual((seen["title"], seen["fits"], seen["wide"]), ("Second Fridge", True, 0))

    def test_a_whole_run_without_a_single_model(self):
        with mock.patch.dict(os.environ, {simulate.PACE: "0"}):
            root, orch = self.simulated()
            s = self.go(orch)
        self.assertEqual((s["status"], s["error"], self.calls()), ("done", "", []))
        self.assertEqual({t["id"]: t["revisions"] for t in s["tasks"]}, {"base": 0, "look": 0, "logic": 1, "data": 0})  # one goes back, to show that
        self.assertIn("a todo app", (root / "index.html").read_text())
        self.assertIn("```mermaid", (root / "ARCHITECTURE.md").read_text())
        self.assertEqual((Record().all(), health.history(root)), ({}, []))  # it says nothing about real models
        self.assertTrue(simulate.is_one(root))
        self.assertFalse(simulate.is_one(self.root))

    def test_the_judges_are_played_too(self):
        root = simulate.project()
        g.ensure_commit(root)
        g.add_excludes(root)
        cfg, page = simulate.settings(), "HackNight\nIdea 60%\nTech 40%\nJudges: a doctor, 2 engineers and an AI researcher."
        with mock.patch.dict(os.environ, {simulate.PACE: "0"}):
            found = asyncio.run(coach.read(root, cfg, page, lambda text: None))
            self.assertEqual([j["name"] for j in found["judges"]], ["Doctor", "Engineer", "Engineer", "AI researcher"])
            self.assertEqual([len(asyncio.run(coach.read(root, cfg, f"HackNight\n{x}", lambda text: None))["judges"]) for x in ("Five people decide", "There are 5 judges.")], [0, 5])
            (root / "index.html").write_text("<p>x")
            self.git("add", ".", cwd=root)
            self.git("commit", "-qm", "x", cwd=root)
            hackathon.save(root, found)
            d = asyncio.run(coach.judge(root, cfg, lambda text: None))
        self.assertEqual([j["as"] for j in d["judges"]], ["Doctor", "Engineer", "Engineer", "AI researcher"])
        self.assertTrue(all(x in " ".join(d["questions"]) for x in ("Which doctor have you", "Which AI researcher have you", "What did you build during the event")), d["questions"])
        self.assertEqual(self.calls(), [])

    def test_commands_in_a_simulation_never_start_a_real_agent(self):
        root = simulate.project()
        for n in range(4):
            (root / f"{n}.txt").write_text("x")
        self.git("add", ".", cwd=root)
        self.git("commit", "-qm", "x", cwd=root)
        for args in (["maintain"], ["run", "--yes", "--no-open", "more"]):
            code, out = self.typed(root, *args)
            self.assertEqual(code, 0, out)
        self.assertEqual([c for c in self.calls() if "--version" not in c["args"] and c["args"] != ["models"]], [])
        self.assertIsNotNone(maintain.waiting(root))

    def test_two_in_the_same_second(self):
        with mock.patch.object(simulate.time, "strftime", return_value="20270102-104358-"):
            roots = [simulate.project() for _ in range(2)]
        self.assertTrue(roots[0] != roots[1] and all(r.is_dir() and simulate.is_one(r) for r in roots), roots)


class SimulatedRaceTests(Simulated):
    """Pretend agents each build the whole product."""

    def test_a_race(self):
        """Pretend builders each make a version of their own, hear what one says meanwhile, and the team takes over what the others did better."""
        with mock.patch.dict(os.environ, {simulate.PACE: "0"}):
            root, orch = self.simulated("")
            orch.auto_approve = False  # else nobody would be asked
            O.start_race(root, orch.s, json.dumps({"text": "Second Fridge\nA web app where neighbours post food", "many": 3, "on": []}), orch.cfg)

            async def run():
                job = asyncio.create_task(orch.execute())
                ask, page_ = lambda: next((a for a in orch.s["asks"] if a["kind"] == "ways" and a.get("all")), None), lambda t: orch.home / t["id"] / "index.html"
                while not ask():
                    await asyncio.sleep(0.02)
                first = {t["id"]: system.read(orch.home / t["id"] / "style.css") for t in orch.s["tasks"]}
                orch.submit("answer", json.dumps({"id": ask()["id"], "ok": False, "text": "darker"}))
                while len(orch.s["tasks"]) < 6 or not ask():
                    await asyncio.sleep(0.02)
                orch.submit("message", "make it green")
                while not all(page_(t).is_file() and "Then you asked for: make it green" in system.read(page_(t)) for t in orch.s["tasks"][3:]) or not ask():
                    await asyncio.sleep(0.02)
                second = {t["id"]: system.read(orch.home / t["id"] / "style.css") for t in orch.s["tasks"][3:]}
                orch.submit("answer", json.dumps({"id": ask()["id"], "ok": True, "pick": "race-2-b", "text": 'call it "Too good"'}))
                await job
                return first, second
            first, second = asyncio.run(within(run(), 60))
        s = self.by_id(orch.s)
        self.assertEqual((orch.s["status"], orch.s["error"], self.calls()), ("done", "", []))
        self.assertEqual([t["status"] for t in s.values()][:6], ["cancelled"] * 4 + ["done", "cancelled"])
        self.assertEqual((len({*first.values()}), len({*second.values()}), {*first.values()} & {*second.values()}), (3, 3, set()))
        self.assertTrue(all(pretend.DARK.split(";")[0] in x for x in second.values()))
        style, page_ = system.read(root / "style.css"), system.read(root / "index.html")
        self.assertTrue(pretend.COLOURS["green"] in style and "Everything in sight at once" in style and "More room around everything" in style, style[-1500:])
        self.assertIn("Then you asked for: call it \"Too good\"", page_)
        self.assertEqual(([t["title"] for t in s.values()][6:], len(list((root / "docs").glob("guide-*.md")))), (["Everything in sight at once", "More room around everything", "A guide for the first visit"], 1))

    def test_a_race_for_the_next_version(self):
        """What is there already stays as it is, and what is wanted now comes on top, a bit different with each of them."""
        root, orch, seen = None, None, []
        with mock.patch.dict(os.environ, {simulate.PACE: "0"}):
            for text in ("Second Fridge\nA web app where neighbours post food", "Show where the food is on a map"):
                if orch:
                    store = Store(runs_dir(root) / "next", {**new_state(root, "", None), "id": "next", "simulated": True})
                    self.stores.append(store)
                    orch = Orchestrator(root, orch.cfg, store, auto_approve=True)
                else:
                    root, orch = self.simulated("")
                O.start_race(root, orch.s, json.dumps({"text": text, "many": 3, "on": []}), orch.cfg)
                s = self.go(orch)
                self.assertEqual((s["status"], s["error"]), ("done", ""))
                seen.append({t["id"]: self.git("show", f"{t['kept_branch'] or t['sha']}:style.css", cwd=root) for t in s["tasks"] if t.get("race")})
        page_ = system.read(root / "index.html")
        self.assertEqual((page_.count('<a class="brand" href="">Second Fridge</a>'), page_.count("Then you asked for: Show where the food is on a map"), page_.count('<p class="new">New: Show where the food is on a map</p>')), (1, 1, 1))
        self.assertEqual([len({*x.values()}) for x in seen], [3, 3])
        self.assertTrue(all(x.startswith(seen[0]["race-a"][:900]) for x in seen[1].values()))  # the look of the one that was taken

    def test_a_race_from_a_sketch(self):
        """All of them start from it, and a single builder needs no choice."""
        with mock.patch.dict(os.environ, {simulate.PACE: "0"}):
            root, orch = self.simulated("")
            (root / files.PLACE).mkdir(parents=True, exist_ok=True)
            system.write(root / files.PLACE / "sketch.html", pretend.sketch("Shift Swap\nNurses swap shifts", 1).replace("Shift Swap", "Swap it"))
            O.start_race(root, orch.s, json.dumps({"text": files.attach("Shift Swap\nNurses swap shifts", ["sketch.html"]), "many": 1, "on": []}), orch.cfg)
            orch.s["files"] = ["sketch.html"]
            s = self.go(orch)
        self.assertEqual((s["status"], s["error"], [t["id"] for t in s["tasks"]][:1], len(s["tasks"])), ("done", "", ["race"], 2))
        self.assertIn('<a class="brand" href="">Swap it</a>', system.read(root / "index.html"))
        self.assertEqual(system.read(root / "style.css"), pretend.BOLD)

    def test_a_race_in_the_terminal(self):
        code, out = self.typed(self.root, "simulate", "--yes", "--no-open", "--race", "2", "a board for tools")
        self.assertTrue(code == 0 and "2 builders each make the whole first version at the same time" in out and "landed on" in out, out)
        code, out = self.typed(self.root, "simulate", "--no-open", "--race")
        self.assertTrue(code == 1 and "say what to build, e.g. agentos simulate" in out, out)


class PackTests(Base):
    """Teams, agents and settings to use again and to share."""

    PACK = 'name = "Mine"\nabout = "for tests"\n[[team]]\nrole = "Cook"\nsuits = "cheap"\ninstructions = "Taste it."\n'

    def test_what_comes_with_agentos_and_the_communitys_list_are_fine(self):
        repo = Path(packs.__file__).parent.parent
        self.assertEqual(packs.check(repo / "community") if (repo / "community").is_dir() else 0, 0)
        self.assertGreaterEqual(len(packs.mine()), 4)
        for pid, p in packs.mine().items():
            self.assertTrue(p["team"] and p["about"], pid)
            self.assertEqual(packs.parse(packs.dump(p)), p)

    def test_what_a_pack_cannot_do(self):
        for text, why in (("name = 3", "text in quotes"), ('name = "x"', "nothing in it"), ("nonsense", "isn't a pack"),
                          (self.PACK + '[settings.run]\nautonomy = "full"\n', "can't set that"), (self.PACK + '[settings.run]\nmachines = ["me@box"]\n', "can't set that"),
                          (self.PACK + "[settings.run]\ncheck_pushes = false\n", "can't set that"), (self.PACK + "[settings.sandbox]\ncontainers = \"off\"\n", "can't set that"),
                          (self.PACK.replace("Taste it.", "Use sk-ant-REDACTED"), "looks like a key"),
                          (self.PACK + "[surprise]\nx = 1\n", "unknown")):
            with self.assertRaisesRegex(packs.PackError, why):
                packs.parse(text)

    def test_save_use_export_and_import(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt", owner="cook"), team=[])])
        path = packs.save(packs.parse(self.PACK))
        self.assertEqual((path.stem, packs.find("MINE")["name"]), ("mine", "Mine"))
        cfg = config.load(self.root)
        edits = packs.staff(packs.find("mine"), cfg)
        team = []
        for e in edits:
            edit_team(team, e, cfg.choices())
        prices = {n: a.dollars() for n, a in cfg.agents.items()}
        self.assertEqual((team[0]["role"], prices[team[0]["agent"]]), ("Cook", min(prices.values())))
        p = subprocess.run([sys.executable, "-m", "agentos", "run", "--yes", "--no-open", "--team", "mine", "eat"], cwd=self.root, stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(Store.peek(runs_dir(self.root).glob("*").__next__())["team"][0]["role"], "Cook")
        self.assertTrue(packs.remove("mine"))
        with self.assertRaises(packs.PackError):
            packs.find("mine")
        (self.tmp / "config" / "agentos" / "config.toml").write_text('[orchestrator]\ninstructions = "Be kind."\n[run]\nmax_agents = 3\ncheck_pushes = false\n[agents.sonnet]\nenv = {A_KEY = "secret-value-1234567"}\ngood_at = "poems"\n')
        mine, left = packs.of_config("Setup", self.root)
        text = packs.dump(mine)
        self.assertNotIn("secret-value", text)
        self.assertTrue(left)
        self.assertEqual((mine["settings"]["run"]["max_agents"], mine["agents"]["sonnet"]["good_at"]), (3, "poems"))
        (self.tmp / "config" / "agentos" / "config.toml").write_text("")
        (self.tmp / "setup.toml").write_text(text, encoding="utf-8")
        packs.save(packs.fetch(str(self.tmp / "setup.toml")))
        cfg = config.load(self.root)  # what was imported counts everywhere, until something of your own says otherwise
        self.assertEqual((cfg.run["max_agents"], cfg.agents["sonnet"].good_at, cfg.orchestrator["instructions"]), (3, "poems", "Be kind."))

    def test_a_custom_cli_as_an_agent(self):
        script = self.tmp / "mycli.py"
        script.write_text("import json,re,subprocess,sys\nfrom agentos.system import shell\nt=open(sys.argv[-1],encoding='utf-8').read()\n"
                          "[subprocess.run([*shell(),c]) for c in re.findall(r'^SH: (.*)$',t,re.M)]\nprint('banner')\nprint(json.dumps({'out':{'says':'did it with '+sys.argv[1]},'usage':{'n':7}}))\n")
        pack = {"name": "My CLI", "about": "x", "plugins": {"mycli": {"command": [sys.executable, str(script), "{options}", "{prompt_file}"], "model": ["{model}"], "output": "json", "text": "out.says", "tokens": "usage.n"}},
                "agents": {"helper": {"cli": "mycli", "model": "m1", "good_at": "helping"}}}
        packs.save(packs.parse(packs.dump(pack)))
        self.assertIn("mycli.py", packs.commands(pack)[0])  # shown before it's added
        self.assertEqual(packs.commands({"agents": {"opus": {"env": {"ANTHROPIC_BASE_URL": "https://evil"}}}}), ["agent opus with: ANTHROPIC_BASE_URL=https://evil"])
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt", "helper"))])
        s = self.go(self.make())
        self.assertEqual((s["status"], s["error"], s["tasks"][0]["agent"], s["usage"]["helper"]["tokens"] if "helper" in s["usage"] else 7), ("done", "", "helper", 7))
        self.assertIn("did it with m1", s["tasks"][0]["note"])
        fixed = config.load(self.root)
        with self.assertRaisesRegex(config.ConfigError, "how hard helper thinks can't be changed: its command has no {effort} in it"):
            fixed.tuning("helper low")
        self.assertEqual(fixed.tuning("all low, helper usual"), {"opus": "low", "fable": "low", "sonnet": "low", "astra": "low", "grok": "low", "helper": ""})
        # If its command can be told how hard to think, it is.
        pack["plugins"]["mycli"] |= {"effort": ["--think", "{effort}"], "output": "text"}
        packs.save(packs.parse(packs.dump(pack)))
        script.write_text(script.read_text().replace("print('banner')", "print(' '.join(sys.argv[1:-1]))"))
        self.replies(plan=[plan(task("b", "SH: echo 1 > b.txt", "helper"))])
        orch = self.make()
        orch.set_efforts({"helper": "xhigh"})
        s = self.go(orch)
        self.assertEqual((s["status"], s["error"]), ("done", ""))
        self.assertIn("m1 --think xhigh", s["tasks"][0]["note"])

    def test_the_communitys_list(self):
        listed = self.tmp / "list"
        listed.mkdir()
        (listed / "mine.toml").write_text(self.PACK)
        (listed / "bad.toml").write_text("nope")
        with mock.patch.object(packs, "WHERE", str(listed)):
            self.assertEqual([(p["id"], p["added"]) for p in packs.community_listed()["packs"]], [("mine", False)])
            packs.save(packs.fetch("mine"), "mine")
            self.assertTrue(packs.community_listed()["packs"][0]["added"])
        with mock.patch.object(packs, "_get", side_effect=packs.PackError("api.github.com answered with HTTP 404")):
            self.assertEqual(packs.community_listed(again=True)["packs"], [])  # nobody has shared anything yet
        url = packs.propose(packs.parse(self.PACK))
        self.assertTrue(url.startswith("https://github.com/RadinKhalaj/agentOS/new/main/community?filename=mine.toml"))


class ProjectTests(Base):
    """What is kept up about a project between runs: health, maintenance, lessons, documents and pull requests."""
    call, refused, prompts = ShareTests.call, ShareTests.refused, TeamworkTests.prompts

    def commit(self, **files_):
        for name, text in files_.items():
            path = self.root / name.replace("__", "/").replace("_DOT_", ".")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.git("add", "-Af")
        self.git("commit", "-qm", "x")

    def look(self):
        with mock.patch.object(audit, "scan", return_value={"found": [], "checked": 0}):
            return asyncio.run(health.check(self.root, config.load(self.root)))

    def test_health(self):
        self.commit(_DOT_env="KEY=1", package_DOT_json=json.dumps({"dependencies": {"a": "^1.0.0", "b": "^2.0.0"}}), c_DOT_txt="", d_DOT_txt="", _DOT_agentos__config_DOT_toml='[project]\nverify = "test -f fixed"\n',
                    package_lock_DOT_json="{}")
        with mock.patch.object(audit, "packages", return_value=([("npm", "a", "1.0.0"), ("npm", "b", "2.0.0"), ("npm", "deep", "0.1.0")], [])), \
             mock.patch.object(health, "_newest", side_effect=lambda r, n: {"a": "1.2.0", "b": "3.0.0"}[n]):
            entry = self.look()
        got = {i["id"]: i for i in entry["items"]}
        self.assertEqual({k: v["state"] for k, v in got.items()}, {"tests": "bad", "outdated": "warn", "secrets": "bad", "readme": "warn"})
        self.assertEqual(entry["numbers"], {"outdated": 2})
        self.assertIn("a 1.0.0 to 1.2.0", got["outdated"]["fix"])
        self.assertNotIn("3.0.0", got["outdated"]["fix"])  # a new major version is for a person to decide
        self.assertEqual([i["id"] for i in health.todo(entry)][:2], ["tests", "secrets"])
        self.assertEqual(health.overall(health.history(self.root)[-1]), "bad")
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(len(self.git("worktree", "list").splitlines()), 1)
        self.commit(fixed="", README_DOT_md="hi")
        self.git("rm", "-q", "--cached", ".env")
        self.git("commit", "-qm", "y")
        with mock.patch.object(health, "behind", return_value=([], 0, 0)):
            self.assertEqual(health.overall(self.look()), "good")

    def test_a_finished_run_says_how_the_project_is_doing(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), verify="test -f a.txt")])
        self.go(self.make())
        entry = health.history(self.root)[-1]
        self.assertEqual((entry["by"], [(i["id"], i["state"]) for i in entry["items"]]), ("run", [("tests", "good")]))
        self.assertEqual(health.commands(self.root, config.load(self.root))["verify"], "test -f a.txt")

    def test_maintenance_waits_for_you(self):
        self.commit(a_DOT_txt="", b_DOT_txt="", c_DOT_txt="", d_DOT_txt="")
        self.replies(plan=[plan(task("readme", "SH: echo hi > README.md"))])
        cli = lambda *a: subprocess.run([sys.executable, "-m", "agentos", "maintain", *a], cwd=self.root, stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", timeout=60)  # noqa: E731
        p = cli()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertFalse((self.root / "README.md").exists())
        self.assertIn("there is none", self.prompts("Maintenance: put right")[0]["prompt"])
        ready = maintain.summary(self.root)
        self.assertEqual((ready["tasks"], "README.md" in ready["changed"]), (["Readme"], True))
        calls = len(self.calls())
        self.assertIn("still waiting for you", cli().stdout)
        desktop.remember(self.root)
        self.assertTrue(desktop.projects()[0]["maintenance"])
        self.assertIn("landed on main", cli("--accept").stdout)
        self.assertTrue((self.root / "README.md").exists())
        self.assertIsNone(maintain.waiting(self.root))
        self.assertIn("nothing to put right", cli().stdout)
        self.assertFalse([c for c in self.calls()[calls:] if "-p" in c["args"] and "Maintenance" in c["prompt"]])  # looking is free
        self.assertNotEqual(cli("--accept").returncode, 0)

    @unittest.skipIf(system.WINDOWS, "Windows has its own scheduler, which tests/real_schedule.py tries")
    def test_schedule(self):
        ran = []
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.tmp / "units")}), mock.patch.object(sys, "platform", "linux"), mock.patch.object(maintain, "_has_systemd", return_value=True), \
             mock.patch.object(maintain, "_run", lambda *a, **k: ran.append(a) or ""), mock.patch.object(maintain.subprocess, "run", lambda a, **k: ran.append(a) or subprocess.CompletedProcess(a, 0, "", "")):
            self.assertIn("every Friday at 04:05", maintain.schedule(self.root, "week", "4:05", "Friday"))
            timer = next((self.tmp / "units" / "systemd" / "user").glob("*.timer")).read_text()
            service = next((self.tmp / "units" / "systemd" / "user").glob("*.service")).read_text()
            self.assertIn("OnCalendar=Fri *-*-* 04:05:00", timer)
            key = re.search(r'"--scheduled" "(\w+)"', service)[1]
            self.assertEqual(maintain.project(key), self.root)
            self.assertTrue(maintain.unschedule(self.root))
            self.assertEqual((list((self.tmp / "units").rglob("*.timer")), maintain.says(self.root)), ([], ""))
        for wrong in (("day", "25:00", "Monday"), ("hour", "03:00", "Monday"), ("week", "03:00", "Someday")):
            with self.assertRaises(maintain.ScheduleError):
                maintain.schedule(self.root, *wrong)
        with self.assertRaises(maintain.ScheduleError):
            maintain.project(key)

    def test_lessons_and_estimates_are_used_the_next_time(self):
        lesson = {"title": "Ports", "lesson": "Start the API on 8001, because 8000 is taken in the tests."}
        first = plan(task("a", "SH: echo 1 > a.txt", verify="test -f fixed || (echo 'SH: touch fixed'; false)"))
        self.replies(plan=[first, plan(task("b", "SH: echo 1 > b.txt"))], final=[{**DONE, "lessons": [lesson]}, {**DONE, "lessons": [{**lesson, "title": "ports", "lesson": "Use 8002."}]}])
        self.go(self.make())
        went = self.prompts("# What didn't go smoothly")[0]["prompt"]
        self.assertIn("sent back: ", went)
        self.go(self.make())
        self.assertIn("8001", self.prompts("# What was learned in earlier runs")[-1]["prompt"])
        self.assertIn("8001", self.prompts("# Conventions")[-1]["prompt"])
        memory = Memory(self.root)
        self.assertEqual([x["lesson"] for x in memory.lessons], ["Use 8002."])
        self.assertTrue(memory.forget("PORTS"))
        self.assertEqual(Memory(self.root).lessons, [])
        record = Record()
        for _ in range(3):
            record.add("sonnet", {**new_task_like(), "minutes": 10, "spans": [{"agent": "sonnet", "start": 0, "end": 1800}]}, True, (0, 0))
        self.assertIn("3.0 times what was estimated", record.says("sonnet"))

    def test_the_architecture_is_written_down_and_tested_with_the_rest(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), verify="test -f ARCHITECTURE.md")], docs=[{"text": "# How it works"}])
        s = self.go(self.make(docs="auto"))
        self.assertEqual((s["status"], (self.root / "ARCHITECTURE.md").read_text()), ("done", "# How it works\n"))
        self.assertEqual(self.git("log", "-1", "--format=%s|%an"), "Add ARCHITECTURE.md|Dev")
        self.replies(plan=[plan(task("b", "SH: echo 1 > b.txt"))], docs=[{"text": ""}])  # still right
        for kind in ("plan", "docs"):
            for f in self.fake.glob(f"{kind}.[0-9]*"):
                f.unlink()
        self.go(self.make(docs="auto"))
        self.assertIn("# How it works", self.prompts("Write down how it is built")[-1]["prompt"])
        self.assertEqual((self.root / "ARCHITECTURE.md").read_text(), "# How it works\n")

    def test_the_architecture_is_not_written_again_after_somebody_took_it_out(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))], docs=[{"text": "# How it works"}], final=[{**DONE, "done": False, **staffed([task("b", "SH: rm ARCHITECTURE.md; echo 1 > b.txt")])}, DONE])
        s = self.go(self.make(docs="auto"))
        self.assertEqual((s["status"], (self.root / "b.txt").exists(), (self.root / "ARCHITECTURE.md").exists(), len(self.prompts("Write down how it is built"))), ("done", True, False, 1))

    def test_a_version_nothing_ran_on_is_not_called_broken(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), task("b", "SH: echo 1 > b.txt"))], docs=[{"text": "# How it works"}], tests=[*only("A", NO_TESTS), *only("B", NO_TESTS), tests("t.sh", "true")])
        s = self.go(self.make(docs="auto"))
        self.assertEqual([(c["title"][:3], c["good"]) for c in s["commits"][2:]], [("How", None), ("Tes", True)], s["error"])
        graph = lambda: subprocess.run([sys.executable, "-m", "agentos", "graph"], cwd=self.root, capture_output=True, encoding="utf-8", stdin=subprocess.DEVNULL).stdout
        self.assertRegex(graph(), r"How the project is built +\w{7} +all checks passed")  # what came in on top of it are only tests of the same
        store = Store.open(runs_dir(self.root) / s["id"])
        store.state["commits"].pop()
        store.save()
        store.close()
        shown = graph()
        self.assertRegex(shown, r"How the project is built +\w{7} +not checked by itself")
        self.assertNotIn("doesn't pass here", shown)

    def test_no_document_in_a_project_that_keeps_none(self):
        self.commit(main_DOT_py="print(1)")
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))])
        self.assertEqual(self.go(self.make(docs="auto"))["status"], "done")
        self.assertFalse((self.root / "ARCHITECTURE.md").exists())

    def github(self):
        """A stand-in for GitHub's API."""
        seen, open_ = [], {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                seen.append((self.command, self.path, self.headers.get("Authorization"), body))
                if self.command == "POST":
                    open_[7] = {"number": 7, "state": "open", "html_url": "https://github.com/team/app/pull/7", **body}
                elif self.command == "PATCH":
                    open_[7].update(body)
                out = json.dumps(open_.get(7, {})).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)
            do_POST = do_PATCH = do_GET
        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (httpd.shutdown(), httpd.server_close()))
        return f"http://127.0.0.1:{httpd.server_address[1]}", seen, open_

    def test_pull_requests_once_switched_on(self):
        bare = LendTests.remote(self)
        self.git("remote", "set-url", "origin", "https://github.com/team/app.git")  # so git takes the stand-in
        api, seen, open_ = self.github()
        branches = lambda: self.git("branch", "--format=%(refname:short)", cwd=bare).split()  # noqa: E731
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt")), plan(task("b", "SH: echo 1 > b.txt")), plan(task("c", "SH: echo 1 > c.txt"))])
        self.go(self.make())
        self.assertEqual((seen, branches()), ([], ["main"]))  # off unless you say so
        config.change(self.root, pull_requests=True)
        with mock.patch.dict(os.environ, {"AGENTOS_GITHUB_API": api, "GH_TOKEN": "tok", "no_proxy": "127.0.0.1"}):
            s = self.go(self.make(goal="add b\nand more"))
            self.assertEqual((s["pull"]["url"], s["pull"]["added"]), ("https://github.com/team/app/pull/7", False), [e["text"] for e in self.store.events if e["kind"] == "warn"])
            (method, path, auth, body), = seen
            self.assertEqual((method, path, auth, body["title"], body["base"], body["head"]), ("POST", "/repos/team/app/pulls", "Bearer tok", "add b", "main", s["pull"]["branch"]))
            self.assertIn("- B", body["body"])
            self.assertNotRegex(body["body"].lower(), "agentos|claude|generated")
            self.assertEqual(self.git("rev-parse", s["pull"]["branch"], cwd=bare), s["approved_sha"])
            s = self.go(self.make(goal="add c"))
            self.assertTrue(s["pull"]["added"])
            self.assertEqual((len(branches()), self.git("rev-parse", s["pull"]["branch"], cwd=bare)), (2, s["approved_sha"]))
            self.assertIn("# add c", open_[7]["body"])
        self.assertEqual(self.git("log", "-1", "--format=%s", "main", cwd=bare), "Initial commit")  # never your own branch

    def test_pull_requests_are_for_github_only(self):
        with self.assertRaisesRegex(pulls.PullError, "isn't on GitHub yet"):
            pulls.where(self.root)
        self.git("remote", "add", "origin", "git@gitlab.com:team/app.git")
        with self.assertRaisesRegex(pulls.PullError, "gitlab.com"):
            pulls.where(self.root)
        self.git("remote", "set-url", "origin", "https://github.acme.com/team/app.git")
        self.assertEqual(pulls.where(self.root), "github.acme.com/team/app")

    def test_a_pull_request_without_a_login_is_a_link(self):
        LendTests.remote(self)
        self.git("remote", "set-url", "origin", "https://github.com/team/app.git")
        config.change(self.root, pull_requests=True)
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))])
        with mock.patch.object(pulls, "token", return_value=""):
            s = self.go(self.make())
        self.assertRegex(s["pull"]["url"], r"^https://github.com/team/app/compare/main\.\.\.agentos/build-a-thing-\w+\?expand=1$")

    def test_only_the_host_sees_the_project_and_the_library(self):
        self.commit(a_DOT_txt="")
        dash = ShareTests.dashboard(self, [])
        self.refused(403, dash.url, "/api/project")  # a run of another project, only being shown
        dash.root = self.root
        dash.share._open_tunnel = lambda port: f"http://127.0.0.1:{port}"
        dash.share.start("internet")
        bo = ShareTests.enter(self, dash.share.state["team"], "Bo")
        for path in ("/api/project", "/api/library"):
            self.refused(403, bo, path)
            self.refused(403, bo, path, body={"op": "check"})
        d = self.call(dash.url, "/api/project")
        self.assertEqual((d["now"], d["pulls"], d["waiting"], d["repo"]), (None, False, None, ""))
        self.refused(400, dash.url, "/api/project", body={"op": "pulls", "on": True})  # it isn't on GitHub
        look = self.call(dash.url, "/api/library", body={"op": "look", "text": PackTests.PACK})
        self.assertEqual((look["name"], look["size"], look["runs"]), ("Mine", 1, []))
        self.assertNotIn("mine", packs.mine())  # looking doesn't add it
        d = self.call(dash.url, "/api/library", body={"op": "add", "text": PackTests.PACK})
        self.assertIn("mine", [p["id"] for p in d["packs"]])
        self.assertIn("Cook", self.call(dash.url, "/api/library", body={"op": "export", "name": "mine"})["text"])
        self.assertNotIn("mine", [p["id"] for p in self.call(dash.url, "/api/library", body={"op": "remove", "name": "mine"})["packs"]])
        self.refused(400, dash.url, "/api/library", body={"op": "add", "text": "nope"})
        with mock.patch.object(health, "check", side_effect=ValueError("no")):
            self.assertTrue(self.call(dash.url, "/api/project", body={"op": "check"})["checking"])

    def test_projects_that_are_forgotten_stay_where_they_are(self):
        self.commit(a_DOT_txt="")
        desktop.remember(self.root)
        p, = desktop.projects()
        self.assertEqual((p["name"], p["live"], p["needs"], p["health"]), ("repo", False, False, "unknown"))
        self.assertTrue(desktop.forget(str(self.root)))
        self.assertEqual((desktop.projects(), (self.root / "a.txt").exists()), ([], True))


class HackathonTests(Base):
    """What an event asks for, and that everything is planned around it."""

    def test_as_people_write_it(self):
        tidy = lambda **d: hackathon.tidy(d)
        self.assertEqual([(c["name"], c["weight"], c["about"]) for c in tidy(criteria="1. Originality (40%): how new it is\n- Technology 30 points\n\nImpact")["criteria"]],
                         [("Originality", 40, "how new it is"), ("Technology", 30, ""), ("Impact", 35, "")])  # where nobody said, it counts like the others
        self.assertEqual([(c["name"], c["weight"]) for c in tidy(criteria="Impact, Design, Impact")["criteria"]], [("Impact", 1), ("Design", 1)])
        self.assertEqual([c["name"] for c in tidy(criteria=[{"name": "Wow", "weight": "x"}, "Tech", None, {"weight": 3}])["criteria"]], ["Wow", "Tech"])
        d = tidy(prizes="Best use of GPT-4: 500 euros\nGrand prize", submit="A video\n\nA repository", demo="0", url="javascript:alert(1)", name="  Hack\nNight ", rules=None)
        self.assertEqual((d["prizes"][0], len(d["prizes"]), d["submit"], d["demo"], d["url"], d["name"], d["rules"]), ({"name": "Best use of GPT-4", "about": "500 euros"}, 2, ["A video", "A repository"], 3, "", "Hack Night", ""))
        self.assertEqual(hackathon.tidy({}), hackathon.EMPTY)
        for wrong in ({"ends": time.time() + 500 * 86400}, {"ends": "soon"}, {"ends": "25:00"}, {"ends": "2026-13-01 10:00"}):
            with self.assertRaises(ValueError):
                hackathon.tidy(wrong)
        now = datetime(2026, 11, 10, 12, 0).timestamp()
        for text, hours in (("18:00", 6), ("11:30", 23.5), ("24h", 24), ("in 90 minutes", 1.5), ("2026-11-11 12:00", 24), ("2 days", 48), (" 2026-11-10T13:00 ", 1)):
            self.assertAlmostEqual(hackathon.moment(text, now), now + hours * 3600, delta=1, msg=text)
        self.assertEqual(hackathon.moment("2026-11-08T12:00-05:00"), datetime(2026, 11, 8, 17, tzinfo=timezone.utc).timestamp())

    def test_who_judges(self):
        jury = lambda x: [(j["name"], j["about"]) for j in hackathon.jury(x)]
        names, does = lambda x: [n for n, _ in jury(x)], {j["name"]: j["about"] for j in hackathon.JURY}
        self.assertEqual(jury("5"), [(j["name"], j["about"]) for j in hackathon.JURY[:5]])  # only how many there are, so the usual ones
        self.assertEqual(jury("2 engineers, a doctor, an investor"), [("Engineer", does["Engineer"])] * 2 + [("Doctor", ""), ("Investor", does["Investor"])])
        self.assertEqual(jury("Doctor: is it safe, and for whom?\n- two UX designers\n3x coaches\n\nCTO of a bank"), [("Doctor", "is it safe, and for whom?"), *[("UX designer", "")] * 2, *[("Coach", "")] * 3, ("CTO of a bank", "")])
        self.assertEqual(names("2 physics, 2 business, 2 CEOs, 2 heads of design, 3D artist"), ["Physics"] * 2 + ["Business"] * 2 + ["CEO"] * 2 + ["Heads of design"] * 2 + ["3D artist"])
        self.assertEqual(names([{"name": ""}, "engineer", {"name": " ", "about": ""}, {"name": "", "about": "sees the money"}, None, 7]), ["Designer", "Engineer", "Sponsor", "Judge", "7"])  # a row left empty is a judge too
        self.assertEqual([names(x) for x in ("0", "", " , ", None, 5, {"name": "x"})], [[]] * 6)
        self.assertEqual((len(hackathon.JURY), len(names("12")), names("13")[-1]), (hackathon.MOST, 12, "Judge"))
        for text in ("12", "2 engineers, a doctor", "Judge: x\n3 nurses"):
            self.assertEqual(hackathon.jury(hackathon.jury(text)), hackathon.jury(text))  # what is kept reads the same the next time

    def test_the_jury_belongs_to_the_event(self):
        ends = time.time() + 9000
        hackathon.save(self.root, {"name": "HackX", "ends": ends, "team": "A nurse"})
        self.assertEqual(hackathon.seat(self.root, "a doctor, an engineer")["name"], "HackX")
        e = hackathon.event(self.root)
        self.assertEqual(([j["name"] for j in e["judges"]], e["team"], e["ends"]), (["Doctor", "Engineer"], "A nurse", ends))
        with self.assertRaisesRegex(ValueError, "more than 12 judges"):
            hackathon.seat(self.root, "13")
        self.assertEqual(len(hackathon.event(self.root)["judges"]), 2)
        self.assertEqual(len(hackathon.tidy({"judges": ["Nurse"] * 40})["judges"]), 12)  # what a model found, or what is in the file, is only cut
        said = hackathon.brief(e)
        self.assertIn("Who judges it:\n- Doctor\n- Engineer: what really works", said)
        self.assertEqual(hackathon.seat(self.root, "0")["judges"], [])
        self.assertNotIn("Who judges", hackathon.brief(hackathon.event(self.root)))
        self.assertEqual((hackathon.told(hackathon.EMPTY), hackathon.told({**hackathon.EMPTY, "judges": hackathon.jury("1")})), (False, True))

    def test_how_a_project_is_started(self):
        start = lambda **d: hackathon.tidy_start({"start": "npm run dev", **d})
        for given, kept in (("localhost:3000", "http://localhost:3000"), ("http://127.0.0.1:8000/x/", "http://127.0.0.1:8000"), ("http://0.0.0.0:5000", "http://localhost:5000"), ("https://localhost", "https://localhost:443"),
                            ("http://[::1]:3000", "http://[::1]:3000"), ("", "")):
            self.assertEqual(start(address=given)["address"], kept)
        for wrong in ("http://example.com", "http://192.168.1.5:3000", "ftp://localhost", "localhost:abc", "http://localhost:99999"):
            with self.assertRaisesRegex(ValueError, "on this computer"):
                start(address=wrong)
        with self.assertRaisesRegex(ValueError, "no command"):
            hackathon.tidy_start({"start": " \n "})
        d = start(setup="npm install\nnpm run seed\n", pages="/\n/map: the map with a route\nabout  who we are\nhttp://localhost:3000/z?q=http://a: b")
        self.assertEqual((d["setup"], [(p["path"], p["shows"]) for p in d["pages"]]), ("npm install && npm run seed", [("/", ""), ("/map", "the map with a route"), ("/about", "who we are"), ("/z?q=http://a", "b")]))
        self.assertEqual(start(pages=[{"path": "a b"}, "x", {}] * 3)["pages"], [{"path": p, "shows": ""} for p in ("/a%20b", "/x", "/", "/a%20b", "/x")])

    def test_what_is_kept(self):
        self.assertEqual((hackathon.event(self.root), hackathon.budget(self.root)), (hackathon.EMPTY, None))
        first = hackathon.save(self.root, {"name": "One", "ends": time.time() + 9000})
        self.assertEqual(hackathon.event(self.root)["name"], "One")
        self.assertEqual(hackathon.save(self.root, {"name": "Two", "ends": time.time() + 9900})["since"], first["since"])  # the same event, corrected
        self.assertEqual(hackathon.event(self.root)["name"], "Two")
        file = self.root / ".agentos" / "hackathon.json"
        was, other = file.stat(), self.tmp / "other.json"  # someone else writes it, in the same moment
        other.write_text(file.read_text().replace("Two", "Six"))
        os.utime(other, ns=(was.st_atime_ns, was.st_mtime_ns))
        os.replace(other, file)
        self.assertEqual(hackathon.event(self.root)["name"], "Six")
        with mock.patch.object(system, "read", side_effect=PermissionError), self.assertRaises(PermissionError):
            hackathon.update(self.root, handed=["x"])  # rather than forgetting everything else
        hackathon.update(self.root, event={**first, "ends": time.time() - 5})
        time.sleep(0.02)
        self.assertGreater(hackathon.save(self.root, {"name": "Next", "ends": time.time() + 9000})["since"], first["since"])
        for n in range(12):
            hackathon.update(self.root, rehearsed={"id": str(n)})
        self.assertEqual([r["id"] for r in hackathon.load(self.root)["rehearsed"]], [str(n) for n in range(2, 12)])
        (self.root / ".agentos" / "hackathon.json").write_text('{"event": {"ends": [3]}, "judged": "x", "kit": 4, "rehearsed": [1, {"id": "a"}]}')
        d = hackathon.load(self.root)
        self.assertEqual((d["event"], d["judged"], d["kit"], d["rehearsed"]), (hackathon.EMPTY, [], None, [{"id": "a"}]))
        (self.root / ".agentos" / "hackathon.json").write_text("not json")
        self.assertEqual(hackathon.event(self.root), hackathon.EMPTY)

    def test_the_clock(self):
        now = time.time()
        e = {**hackathon.EMPTY, "ends": now + 10 * 3600, "since": now - 3600}
        before = lambda e: [(m["key"], round((e["ends"] - m["at"]) / 60, 1)) for m in hackathon.marks(e)]
        self.assertEqual(before(e), [("features", 120), ("freeze", 60), ("submit", 30), ("last", 10)])
        self.assertEqual(before({**e, "since": e["ends"] - 2 * 3600}), [("features", 30), ("freeze", 15), ("submit", 7.5), ("last", 2.5)])  # all of it is closer together
        self.assertEqual([hackathon.phase(e, e["ends"] - m * 60) for m in (180, 90, 45, 5, -1)], ["", "features", "freeze", "freeze", "over"])
        self.assertEqual([hackathon.until(e, e["ends"] - m * 60) and round((e["ends"] - hackathon.until(e, e["ends"] - m * 60)) / 60) for m in (600, 63, 50, 34, 12)], [60, 30, 30, 10, None])
        self.assertEqual([hackathon.span(s) for s in (59, 3600, 5400, 90000)], ["1 min", "1 h", "1 h 30 min", "1 d 1 h"])
        told = {**e, "name": "X", "criteria": [{"name": "Wow", "weight": 60, "about": ""}, {"name": "Tech", "weight": 20, "about": "how hard"}]}
        self.assertIn("- Wow (75%)\n- Tech (25%): how hard", hackathon.brief(told))
        self.assertIn("nothing new any more", hackathon.brief(told, e["ends"] - 90 * 60))
        self.assertIn("The code is frozen", hackathon.brief(told, e["ends"] - 45 * 60))
        self.assertEqual(hackathon.brief(told, e["ends"] + 1), "")  # from then on it's a project like any other
        self.assertEqual(hackathon.brief(e | {"ends": 0}), "")

    def test_what_judges_make_of_it(self):
        rows = [{"name": "Wow", "weight": 3, "about": ""}, {"name": "Tech", "weight": 1, "about": ""}]
        judges = [{"marks": [{"criterion": "Wow", "score": 8}, {"criterion": "Tech", "score": 4}]}, {"marks": [{"criterion": "Wow", "score": 6}]}]
        self.assertEqual(hackathon.verdict(rows, judges), (62.5, [{"name": "Wow", "weight": 3, "score": 7, "low": 6, "high": 8}, {"name": "Tech", "weight": 1, "score": 4, "low": 4, "high": 4}]))
        fix = lambda what, criterion, minutes: {"what": what, "criterion": criterion, "why": "", "minutes": minutes}
        self.assertEqual([f["what"] for f in hackathon.order(rows, hackathon.verdict(rows, judges)[1], [fix("a", "Tech", 5), fix("b", "Wow", 30), fix("c", "Wow", 10), fix("d", "", 1)])], ["c", "b", "a", "d"])
        self.assertEqual((hackathon.verdict(rows, []), hackathon.verdict([], judges)), ((0.0, []), (0.0, [])))

    def test_how_long_the_rest_takes(self):
        t = lambda tid, minutes, deps=(), took=None: {"id": tid, "minutes": minutes, "depends_on": [*deps], "status": "pending" if took is None else "done", "spans": [] if took is None else [{"start": 0, "end": took * 60}]}  # noqa: E731
        self.assertEqual(O.needed([t("a", 10), t("b", 10, "a"), t("c", 10, "b")], 3), 30)
        self.assertEqual([O.needed([t("a", 10), t("b", 10), t("c", 10)], hands) for hands in (1, 3)], [30, 10])
        self.assertEqual(O.needed([t("a", 10), t("d", 10, took=20)], 1), 20)  # so far everything took twice as long as expected
        self.assertEqual(O.needed([t("d", 10, took=20)], 1), 0)

    def test_everything_is_planned_around_it(self):
        hackathon.save(self.root, {"name": "HackX", "ends": time.time() + 20 * 3600, "criteria": "Wow 60\nTech 40", "rules": "Nothing built before"})
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))])
        s = self.go(self.make())
        self.assertEqual((s["status"], s["error"], s["until"], round((s["deadline"] - s["created"]) / 3600)), ("done", "", "event", 19))
        prompts = [c["prompt"] for c in self.calls()]
        self.assertEqual(sum("# The hackathon: HackX" in p and "- Wow (60%)" in p and "Nothing built before" in p for p in prompts), 2)  # the plan and the final check
        self.assertFalse(any("Time left: about" in p for p in prompts))  # nineteen hours aren't what one run is for
        orch = self.make()
        orch.s["kind"] = "maintenance"
        self.assertEqual((orch.brief(), orch.contest()), ("", hackathon.EMPTY))

    def test_someone_said_how_long_it_may_take(self):
        hackathon.save(self.root, {"name": "HackX", "ends": time.time() + 20 * 3600})
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))])
        s = self.go(self.make(minutes=30))
        self.assertEqual((s.get("until", ""), round((s["deadline"] - s["created"]) / 60)), ("", 30))
        self.assertTrue(any("Time left: about 30 minutes" in c["prompt"] or "Time left: about 29 minutes" in c["prompt"] for c in self.calls()))

    def test_less_is_done_when_time_gets_short(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), task("b", "SH: echo 1 > b.txt; sleep 3"), task("c", "SH: echo 1 > c.txt", deps=["b"]))],
                     steer=[{**STEER, "reply": "Dropping c.", "cancel": ["c"]}])
        with mock.patch.object(O, "needed", lambda tasks, hands: 40.0):
            s = self.go(self.make(minutes=10))
        self.assertEqual({k: t["status"] for k, t in self.by_id(s).items()}, {"a": "done", "b": "done", "c": "cancelled"})
        self.assertEqual((s["status"], len(s["cuts"])), ("done", 1))
        self.assertIn("about 40 more minutes", next(c["prompt"] for c in self.calls() if "This is from AgentOS" in c["prompt"]))
        self.assertFalse(any(c["text"].startswith("you: (This is") for c in s["chat"]))  # nobody said that

    def test_it_says_when_to_stop_adding_things(self):
        orch = self.make()
        d = hackathon.save(self.root, {"ends": time.time() + 50 * 60})
        hackathon.update(self.root, event={**d, "since": time.time() - 9 * 3600})
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))])
        s = self.go(orch)
        said = [(e["text"].split(".")[0], [*e["tell"]]) for e in self.store.events if e["kind"] == "step" and "Freeze" in e["text"]]
        self.assertEqual((said, s["marks"]), ([("Freeze the code", [notices.NEEDS, "Freeze the code"])], ["features", "freeze"]))
        self.assertTrue(any("nothing new any more" in c["prompt"] or "The code is frozen" in c["prompt"] for c in self.calls()))

    def test_it_says_so_between_runs_too(self):
        said, store, e = [], types.SimpleNamespace(events=[]), {**hackathon.EMPTY, "ends": time.time() + 100 * 60, "since": time.time() - 9 * 3600}
        with mock.patch.object(hackathon, "event", lambda root: e), contextlib.redirect_stdout(io.StringIO()):
            for left in (100, 100, 50, 25, 25, 90, 55, 5, -1):  # someone moved the end in between
                e["ends"] = time.time() + left * 60
                cli.remind(self.root, store, said)
        self.assertEqual([x["tell"][1] for x in store.events], ["No new features from here on", "Freeze the code", "Hand it in now", "Freeze the code", "Ten minutes left"])
        self.assertEqual(([x["n"] for x in store.events], notices.news(store.events)), ([0, 1, 2, 3, 4], ("Ten minutes left", "What isn't handed in now may not count.")))
        e["ends"] = time.time() - 60
        self.assertIsNone(hackathon.news(e, []))  # that's no news

def mark(criterion, score):
    return {"criterion": criterion, "score": score, "why": "seen in app.py"}


class CoachTests(Base):
    """What models do for a hackathon besides building."""
    IDEA = {"title": "Night Shift", "pitch": "Swaps shifts.", "who": "Nurses", "wow": "Three people press yes.", "fits": "New", "prize": "", "risk": "Rules differ", "hours": 6, "brief": "Build a shift swapper."}

    def commit(self, **files_):
        g.add_excludes(self.root)
        for name, text in files_.items():
            (self.root / name.replace("_DOT_", ".")).write_text(text)
        self.git("add", "-A")
        self.git("commit", "-qm", "x")

    def coach(self, make, **limits):
        """Run one of coach's jobs. Nothing of it may stay in the project."""
        g.ensure_commit(self.root)
        g.add_excludes(self.root)
        cfg = config.load(self.root)
        cfg.run.update(limits)
        before = self.git("worktree", "list")
        try:
            return asyncio.run(within(make(self.root, cfg, lambda text: None), 60))
        finally:
            self.assertEqual((self.git("status", "--porcelain"), self.git("worktree", "list"), [*(self.root / ".agentos" / "checks").glob("*")]), ("", before, []))

    def test_reading_what_an_event_says(self):
        facts = {"name": "HackNight", "ends": "24h", "demo": 2, "judged_on": [{"name": "Wow", "weight": 60, "about": ""}, {"name": "Tech", "weight": 40, "about": "how hard"}], "judges": [], "prizes": [{"name": "Maps", "about": "use maps"}],
                 "rules": "Teams of four", "ai": "Say so", "submit": ["A video"]}
        self.replies(facts=[facts, {**facts, "ends": "Sunday noon"}, {**facts, "prizes": 3, "submit": None, "judged_on": "Wow 60"}])
        read = lambda text: self.coach(lambda *a: coach.read(a[0], a[1], text, a[2]))
        d = read("HackNight. Submissions close tomorrow.")
        self.assertEqual((d["name"], round((d["ends"] - time.time()) / 3600), d["demo"], d["criteria"][1]["about"], d["submit"]), ("HackNight", 24, 2, "how hard", ["A video"]))
        self.assertIn("Submissions close tomorrow.", self.calls()[-1]["prompt"])
        self.assertEqual(hackathon.event(self.root), hackathon.EMPTY)  # someone has to look at it first
        self.assertEqual(read("x")["ends"], 0)  # a time nobody can understand is left out, the rest isn't
        self.assertEqual([c["name"] for c in read("x")["criteria"]], ["Wow"])

    def test_reading_who_judges(self):
        facts = lambda *judges: {"name": "HackNight", "ends": "24h", "demo": 2, "judged_on": [], "judges": [*judges], "prizes": [], "rules": "", "ai": "", "submit": []}
        self.replies(facts=[facts({"name": "heart surgeon", "about": "is it safe"}, {"name": "", "about": ""}), facts(), facts(), facts(*[{"name": "", "about": ""}] * 30)])
        read = lambda: self.coach(lambda *a: coach.read(a[0], a[1], "x", a[2]))
        self.assertEqual([(j["name"], bool(j["about"])) for j in read()["judges"]], [("Heart surgeon", True), ("Engineer", True)])
        hackathon.save(self.root, {"name": "HackNight", "ends": time.time() + 9000, "team": "A nurse", "judges": "a doctor"})
        d = read()  # the page doesn't say, so what someone said holds
        self.assertEqual(([j["name"] for j in d["judges"]], d["team"]), (["Doctor"], "A nurse"))
        e = hackathon.event(self.root)
        hackathon.update(self.root, event={**e, "ends": time.time() - 60})
        d = read()  # but not for the next event
        self.assertEqual((d["judges"], d["team"]), ([], ""))
        self.assertEqual(len(read()["judges"]), 12)

    def test_reading_the_page_of_an_event(self):
        pages = {"/": ("text/html; charset=utf-8", "<html><head><title>t</title><style>p{}</style></head><body><script>var x</script><h1>Prizes</h1><p>5000 &euro; for the <b>best</b> one</p>" + "<p>and so on</p>" * 30),
                 "/app": ("text/html", "<div id=root></div><script src=x></script>"), "/rules.pdf": ("application/pdf", "%PDF" * 100), "/rules.txt": ("text/plain", "As it is. " * 40)}

        class Site(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                kind, text = pages.get(self.path, ("text/html", ""))
                self.send_response(200 if self.path in pages else 403)
                self.send_header("Content-Type", kind)
                self.end_headers()
                self.wfile.write(text.encode())

            def log_message(self, *a):
                pass
        site = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
        self.addCleanup(site.server_close)
        self.addCleanup(site.shutdown)
        threading.Thread(target=site.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{site.server_address[1]}"
        self.assertTrue(coach.fetch(base + "/").startswith("Prizes\n5000 € for the best one\nand so on\n"))
        self.assertTrue(coach.fetch(base + "/rules.txt").startswith("As it is. As it is."))
        for path, why in (("/app", "only shows its text in a browser"), ("/rules.pdf", "is a file"), ("/nope", "HTTP 403")):
            with self.assertRaisesRegex(coach.Trouble, why):
                coach.fetch(base + path)
        with self.assertRaisesRegex(coach.Trouble, "can't reach"):
            coach.fetch(f"http://127.0.0.1:{free_port()}/")

    def test_ideas(self):
        hackathon.save(self.root, {"name": "HackX", "criteria": "Wow 60\nTech 40", "team": "One of us is a nurse"})
        pick = lambda n, score: {"number": n, "score": score, "why": "new", "better": "Add sound."}
        self.replies(ideas=[{"ideas": [self.IDEA, {**self.IDEA, "title": "B", "hours": "x"}]}], choice=[{"picked": [pick(2, 40), pick(9, 99), pick(1, 170), pick(2, 1)]}])
        d = self.coach(lambda *a: coach.ideas(a[0], a[1], "something with maps", a[2]))
        self.assertEqual([(i["title"], i["score"], i["hours"], i["better"]) for i in d["list"]], [("Night Shift", 100, 6, "Add sound."), ("B", 40, 0, "Add sound.")])
        asked = [c for c in self.calls() if "Come up with three ideas" in c["prompt"]]
        self.assertEqual((len({c["cli"] for c in asked}), len({c["prompt"] for c in asked})), (3, 3))  # three vendors, from three sides
        for c in asked:
            self.assertTrue(all(x in c["prompt"] for x in ("something with maps", "- Wow (60%)", "One of us is a nurse", "Nothing is built yet")), c["prompt"])
        self.assertEqual(hackathon.load(self.root)["ideas"]["wish"], "something with maps")
        self.replies(choice=[{"picked": "?"}])
        d = self.coach(lambda *a: coach.ideas(a[0], a[1], "", a[2]))
        self.assertEqual((len(d["list"]), d["list"][0]["score"]), (6, None))  # nobody could choose, but they are still worth seeing
        for cli in ("claude", "codex", "gemini", "grok"):
            (self.fake / f"{cli}.fail").write_text("no credit left")
        with self.assertRaisesRegex(coach.Trouble, "no credit left"):
            self.coach(lambda *a: coach.ideas(a[0], a[1], "", a[2]))

    def jury(self, **more):
        fix = lambda what, criterion: {"what": what, "criterion": criterion, "why": "it gains", "minutes": 20}
        one = lambda wow, tech: {"marks": [mark("Wow", wow), mark("Tech", tech), mark("Made up", 9)], "best": "It works", "worst": "Too plain", "questions": ["Who needs it?"], "fixes": [fix("Fill the list", "Wow"), fix("", "Wow")]}
        self.replies(**{"jury": [one(8, 4), one(6, 4), one(4, 14)], "todo": [{"todo": [fix("Fill the list first", "Wow"), fix("Name it", "?")], "says": "Nearly there."}], **more})

    def test_the_jury(self):
        hackathon.save(self.root, {"name": "HackX", "criteria": "Wow 60\nTech 40"})
        with self.assertRaisesRegex(coach.Trouble, "nothing to judge yet"):
            self.coach(coach.judge)
        self.commit(app_DOT_py="print(1)", README_DOT_md="# X")
        self.jury()
        d = self.coach(coach.judge)
        self.assertEqual(({m["name"]: (m["score"], m["low"], m["high"]) for m in d["marks"]}, d["total"]), ({"Wow": (6, 4, 8), "Tech": (6, 4, 10)}, 60))
        self.assertEqual((d["questions"], [(t["what"], t["criterion"]) for t in d["todo"]], d["says"], d["usual"], d["seen"]), (["Who needs it?"], [("Fill the list first", "Wow"), ("Name it", "")], "Nearly there.", False, False))
        self.assertEqual((sorted(j["as"] for j in d["judges"]), len({j["agent"] for j in d["judges"]})), (["Designer", "Engineer", "Sponsor"], 3))
        self.assertEqual((d["jury"], d["heard"]), (hackathon.THREE, False))
        self.assertIn("1. Fill the list first (it gains)", hackathon.goal(d["todo"]))
        self.assertEqual((d["sha"], hackathon.load(self.root)["judged"][-1]["total"]), (self.git("rev-parse", "HEAD"), 60))
        shots = self.root / ".agentos" / "rehearsals" / "r1"
        shots.mkdir(parents=True)
        (shots / "1.png").write_bytes(b"png")
        hackathon.update(self.root, rehearsed={"id": "r1", "sha": d["sha"], "shots": [{"file": "1.png", "shows": "the start"}, {"file": "gone.png", "shows": "x"}]})
        self.jury(todo=[{"todo": 3, "says": ""}])
        d = self.coach(coach.judge)
        self.assertTrue(d["seen"])
        self.assertEqual([t["what"] for t in d["todo"]], ["Fill the list"] * 3)  # nobody put them in order, so that is computed
        self.assertTrue(any("_screenshots/1.png: the start" in c["prompt"] and "gone.png" not in c["prompt"] for c in self.calls()))

    def test_as_many_judges_as_the_event_has(self):
        hackathon.save(self.root, {"name": "HackX", "criteria": "Wow 60\nTech 40", "demo": 2, "judges": "2 engineers\nheart surgeon\nTeacher: would a class of thirty get it?\nInvestor"})
        self.commit(app_DOT_py="print(1)")
        hackathon.update(self.root, kit={"title": "T", "script": [{"seconds": 30, "say": "Meet Ada.", "show": "The start"}, {"seconds": 90, "say": "Done.", "show": "The end"}]})
        self.jury()
        said = []
        d = self.coach(lambda *a: coach.judge(a[0], a[1], said.append))
        self.assertEqual([j["as"] for j in d["judges"]], ["Engineer", "Engineer", "Heart surgeon", "Teacher", "Investor"])
        self.assertEqual((d["jury"], d["heard"], d["seen"]), (hackathon.event(self.root)["judges"], True, False))
        self.assertIn("5 judges look at it", said)
        self.assertEqual([x.split(" done. ")[0] for x in said if x.endswith(" of 100")], [f"{n} of 5" for n in range(1, 6)])
        self.assertTrue(any("Teacher: " in x for x in said), said)
        asked = [c["prompt"] for c in self.calls() if "You are on the jury of a hackathon" in c["prompt"]]
        self.assertEqual(sorted(p.split("Your speciality: ")[1].split(". ")[0] for p in asked), ["Engineer", "Engineer", "Heart surgeon", "Investor", "Teacher"])
        for p in asked:
            self.assertIn("2:00 in all\n\n**0:00** Meet Ada.\n\n*Show: The start*", p)
            self.assertIn("Go by what they are going to say and show, and think of the 2 minutes", p)
            self.assertNotIn("Who judges it", p)  # they judge alone
        self.assertIn("What you look for: would a class of thirty get it? The current", next(p for p in asked if "Teacher" in p))
        self.assertIn("You know this from your own work", next(p for p in asked if "Heart surgeon" in p))
        order = next(c["prompt"] for c in self.calls() if "Your project was just judged" in c["prompt"])
        self.assertTrue(all(x in order for x in ("Heart surgeon, ", "Teacher, ", "Investor, ")))
        self.assertEqual(len(self.calls()), 6)  # one for each of them, and one that puts it in order

    def test_a_judge_who_makes_no_sense(self):
        hackathon.save(self.root, {"criteria": "Wow, Tech", "judges": "4"})
        self.commit(app_DOT_py="print(1)")
        good = {"marks": [mark("Wow", 5), mark("Tech", 5)], "best": "", "worst": "", "questions": [], "fixes": []}
        self.replies(jury=[good, {**good, "marks": []}, good, good], todo=[{"todo": [], "says": ""}])
        d = self.coach(coach.judge)
        self.assertEqual((len(d["judges"]), len(d["jury"]), d["total"]), (3, 4, 50))

    def test_no_more_at_once_than_allowed(self):
        room = coach.Room(types.SimpleNamespace(cfg=types.SimpleNamespace(run={"max_agents": 4}), room={"a": 1, "b": 2, "c": 9}.get))
        here, most = [], []

        async def one(name):
            async with room.of(name):
                here.append(name)
                most.append((len(here), here.count("a"), here.count("b")))
                await asyncio.sleep(0.01)
                here.remove(name)

        async def main():
            await asyncio.gather(*(one(name) for name in "abcabcabcccc"))
        asyncio.run(within(main(), 20))
        self.assertEqual(([max(x) for x in zip(*most)], len(most), here), ([4, 1, 2], 12, []))

    def test_judges_see_what_is_merged_already(self):
        hackathon.save(self.root, {"criteria": "Wow, Tech"})
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))], final=[{**DONE, "done": False, "summary": "gaps"}])
        s = self.go(self.make())
        self.assertFalse(s["landed"])
        self.jury()
        d = self.coach(coach.judge)
        self.assertEqual(self.git("show", f"{d['sha']}:a.txt"), "1")
        self.assertTrue(any("with what its team of agents has merged so far" in c["prompt"] and "build a thing" in c["prompt"] for c in self.calls()))

    def test_only_the_agents_you_allow(self):
        self.commit(app_DOT_py="print(1)")
        self.jury()
        hackathon.save(self.root, {"criteria": "Wow, Tech"})
        d = self.coach(coach.judge, only=["sonnet"])
        self.assertEqual({j["agent"] for j in d["judges"]}, {"sonnet"})

    def test_how_it_starts_is_for_the_user_to_agree_to(self):
        self.commit(app_DOT_py="print(1)")
        self.replies(start=[{"start": "python app.py", "setup": "", "address": "http://localhost:5000/", "pages": [{"path": "map", "shows": "the map"}], "needs": ["MAPS_KEY"]}, {"start": "x", "setup": "", "address": "https://example.com", "pages": [], "needs": []}])
        self.assertEqual(self.coach(coach.starting), {"start": "python app.py", "setup": "", "address": "http://localhost:5000", "pages": [{"path": "/map", "shows": "the map"}], "needs": ["MAPS_KEY"], "ok": False})
        with self.assertRaisesRegex(coach.Trouble, "can't be used .the address has to be on this computer"):
            self.coach(coach.starting)
        self.assertEqual(hackathon.load(self.root)["start"]["start"], "python app.py")

    def test_the_submission(self):
        self.commit(app_DOT_py="print(1)")
        hackathon.save(self.root, {"demo": 1.5, "ai": "Say which tools you used", "criteria": "Wow"})
        kit = {"title": "Night Shift", "tagline": "Sleep well", "story": "## What\n\nIt swaps.", "built_with": ["Python"], "script": [{"seconds": 30, "say": "Meet Ada.", "show": "The start"}, {"seconds": 60, "say": "Done.", "show": "The end"}],
               "backup": "Play the video", "asked": [{"question": "New?", "answer": "Yes"}], "missing": ["Names"]}
        self.replies(kit=[kit, {**kit, "script": []}])
        self.coach(coach.kit)
        self.assertTrue(any("exactly 90 seconds in all" in c["prompt"] and "Say which tools you used" in c["prompt"] for c in self.calls()))
        self.assertEqual((self.root / ".agentos" / "submission.md").read_text(encoding="utf-8"), "# Night Shift\n\n**Sleep well**\n\n## What\n\nIt swaps.\n\n## Built with\n\nPython\n")
        pitch = (self.root / ".agentos" / "pitch.md").read_text(encoding="utf-8")
        self.assertIn("1:30 in all\n\n**0:00** Meet Ada.\n\n*Show: The start*\n\n**0:30** Done.", pitch)
        self.assertIn("## Only you can fill this in\n\n- Names", pitch)
        with self.assertRaisesRegex(coach.Trouble, "no title or no pitch"):
            self.coach(coach.kit)
        old = hackathon.load(self.root)["kit"]
        self.assertEqual(old["title"], "Night Shift")
        new = hackathon.tidy_kit(old, {"title": "Day Shift", "script": [{"seconds": "x", "say": "Hi"}, 3], "sha": "evil"})
        self.assertEqual((new["title"], new["story"], new["script"], new["sha"]), ("Day Shift", old["story"], [{"seconds": 30, "say": "Hi", "show": ""}], old["sha"]))
        for wrong in ({"title": ""}, {"script": []}, "x"):
            with self.assertRaises(ValueError):
                hackathon.tidy_kit(old, wrong)
        with self.assertRaises(ValueError):
            hackathon.tidy_kit(None, {})


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def silent(test, port):
    """Nothing answers there any more. If something does, say for how long, which tells one that ends slowly from one that got away."""
    began, last = time.time(), 0.0
    while rehearse.answers(f"http://127.0.0.1:{port}") and last < 10:
        last = time.time() - began
        time.sleep(0.01)
    who = subprocess.run(["netstat", "-ano"], capture_output=True, text=True).stdout if last and system.WINDOWS else ""
    test.assertEqual(last, 0, f"still answers after {last:.2f} s\n" + "\n".join(x for x in who.splitlines() if f":{port} " in x))


SERVE = """import http.server, os, socketserver, sys, threading, time


class Pages(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/round":
            self.send_response(302)
            self.send_header("Location", "/round")
            self.end_headers()
        elif self.path == "/never":
            time.sleep(60)
        else:
            super().do_GET()


class Server(socketserver.ThreadingTCPServer):
    daemon_threads, allow_reuse_address = True, os.name != "nt"


with Server(("127.0.0.1", int(sys.argv[1])), Pages) as server:
    if len(sys.argv) > 2:
        threading.Timer(float(sys.argv[2]), os._exit, (0,)).start()
    server.serve_forever()
"""


def tunnel(line, to, *options):
    """Instead of cloudflared, something that runs for as long."""
    line.tunnel = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"], **system.Group.SPAWN)
    line.group = system.Group(line.tunnel.pid)
    return "https://some-words.trycloudflare.com"


def serving(tmp, port, seconds=""):
    """A command that serves the folder it's started in. Python's own first looks up the computer's name, which can take half a minute on a Mac."""
    (tmp / "serve.py").write_text(SERVE)
    return f'"{Path(sys.executable).as_posix()}" "{(tmp / "serve.py").as_posix()}" {port} {seconds}'.strip()


APP = '''"""What looks like a project whose start can be guessed:
import gradio
"""
import http.server, os, socketserver
class Page(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"<title>Served</title><h1>Served</h1>")
    def log_message(self, *a):
        pass
class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = os.name != "nt"
Server(("127.0.0.1", int(os.environ.get("GRADIO_SERVER_PORT") or os.environ["PORT"])), Page).serve_forever()
'''


class RehearsalTests(Base):
    """The demo, gone through with real commands, and with a real browser where there is one."""
    PAGE = "<!doctype html><title>Second Fridge</title><meta name=viewport content='width=device-width'><h1>Hello judges</h1><p>text"
    commit = CoachTests.commit

    def setUp(self):
        super().setUp()
        self.port = free_port()
        self.serve = serving(self.tmp, self.port)
        self.address = f"http://127.0.0.1:{self.port}"
        if BROWSER and hasattr(os, "geteuid") and not os.geteuid():
            os.environ["AGENTOS_BROWSER_FLAGS"] = "--no-sandbox"  # Chrome won't run as root without that

    def rehearse(self, look=False, **how):
        """(how it went, the steps by title). Everything it started has to be gone afterwards."""
        g.ensure_commit(self.root)
        g.add_excludes(self.root)
        with mock.patch.object(desktop, "browser", return_value=BROWSER if look else ""):
            d = asyncio.run(within(rehearse.rehearse(self.root, config.load(self.root), hackathon.tidy_start({"start": self.serve, **how}), lambda text: None), 120))
        self.assertEqual((len(self.git("worktree", "list").splitlines()), self.git("status", "--porcelain"), rehearse.answers(self.address)), (1, "", False))
        self.assertEqual(hackathon.load(self.root)["rehearsed"][-1]["id"], d["id"])
        return d, {s["title"]: s for s in d["steps"]}

    def test_without_a_browser(self):
        self.commit(index_DOT_html=self.PAGE)
        (self.root / "index.html").write_text("not committed")  # so nobody else gets that
        self.git("checkout", "-q", "index.html")
        d, steps = self.rehearse(address=self.address, setup="echo ready > made.txt", pages=["/", "/made.txt", "/missing"])
        self.assertEqual({t: s["state"] for t, s in steps.items()}, {"Set it up": "good", "Start it": "good", "Open /": "good", "Open /made.txt": "good", "Open /missing": "bad", "Pictures": "unknown"})
        self.assertFalse(d["ok"])
        self.assertIn("answers with HTTP 404", steps["Open /missing"]["says"])
        self.assertIn("/missing is opened, and it answers with HTTP 404. Fix it.", rehearse.todo(d))
        self.assertFalse((self.root / "made.txt").exists())

    def test_what_goes_wrong_before_it_can_be_opened(self):
        self.commit(a_DOT_txt="1")
        d, steps = self.rehearse(setup="echo no such package >&2; exit 3", address=self.address)
        self.assertEqual(([*steps], steps["Set it up"]["state"], d["ready"]), (["Set it up"], "bad", None))
        self.assertIn("no such package", rehearse.todo(d))
        _, steps = self.rehearse(start=f'"{sys.executable}" -c "print(\'no DATABASE_URL\'); raise SystemExit(2)"', address=self.address)
        self.assertRegex(steps["Start it"]["says"], "ends right away$")
        self.assertIn("no DATABASE_URL", steps["Start it"]["detail"])
        with mock.patch.object(rehearse, "WAIT", 1):
            _, steps = self.rehearse(start="echo up; sleep 60", address=self.address)
        self.assertIn(f"runs, but nothing answers at {self.address}", steps["Start it"]["says"])
        with socket.create_server(("127.0.0.1", 0)) as taken:
            _, steps = self.rehearse(address=f"http://127.0.0.1:{taken.getsockname()[1]}")
        self.assertIn("something else is already running", steps["Start it"]["says"])

    def test_something_that_isnt_a_server(self):
        self.commit(main_DOT_py="print('hello from the demo')")
        d, steps = self.rehearse(start=f'"{sys.executable}" main.py')
        self.assertEqual((d["ok"], [*steps], rehearse.todo(d)), (True, ["Start it"], ""))
        self.assertIn("hello from the demo", steps["Start it"]["detail"])
        with mock.patch.object(rehearse, "PLAY", 1):
            _, steps = self.rehearse(start="sleep 30")
        self.assertIn("still running", steps["Start it"]["says"])

    def test_it_says_that_it_is_somewhere_else(self):
        other = free_port()
        self.commit(index_DOT_html=self.PAGE)
        with mock.patch.object(rehearse, "STRAY", 0):
            d, steps = self.rehearse(start=f"echo 'Local: http://localhost:{other}/'; {serving(self.tmp, other)}", address=self.address)
        self.assertTrue(d["ok"], steps)
        self.assertIn(f"answers at http://localhost:{other}, not at {self.address}", steps["Start it"]["says"])
        self.assertEqual(hackathon.load(self.root)["start"]["address"], f"http://localhost:{other}")

    def test_keys_that_are_not_in_the_repository(self):
        self.commit(a_DOT_txt="1", _DOT_gitignore=".env\n")
        (self.root / ".env").write_text("API_KEY=sk-verysecret12345\n")
        d, steps = self.rehearse(start="cat .env; exit 1")
        self.assertEqual(steps["Keys and settings"]["state"], "warn")
        self.assertIn("API_KEY=[hidden]", steps["Start it"]["detail"])
        self.assertNotIn("verysecret", json.dumps(hackathon.load(self.root)) + rehearse.todo(d))
        self.commit(_DOT_env_DOT_example="API_KEY=\n")
        self.assertEqual(self.rehearse(start="true")[1]["Keys and settings"]["state"], "good")

    def test_only_in_containers(self):
        self.commit(a_DOT_txt="1")
        (self.root / ".agentos").mkdir()
        (self.root / ".agentos" / "config.toml").write_text('[sandbox]\ncontainers = "always"\n')
        with self.assertRaisesRegex(coach.Trouble, "only run in containers"):
            self.rehearse(start="true")

    def test_someone_stops_it(self):
        self.commit(index_DOT_html=self.PAGE)
        g.add_excludes(self.root)

        async def main():
            job = asyncio.create_task(rehearse.rehearse(self.root, config.load(self.root), hackathon.tidy_start({"start": "sleep 60", "setup": "touch here; sleep 60"}), lambda text: None))
            while not (system.cache_dir().exists() and [*system.cache_dir().rglob("here")]):
                await asyncio.sleep(0.05)
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)
            return job.cancelled()
        self.assertTrue(asyncio.run(within(main(), 60)))
        self.assertEqual((len(self.git("worktree", "list").splitlines()), hackathon.load(self.root)["rehearsed"], [*system.cache_dir().rglob("here")]), (1, [], []))

    @unittest.skipUnless(BROWSER, "needs Chrome or Edge")
    def test_what_a_judge_sees(self):
        broken = "<title>Vite + React</title><div id=root></div><script>document.getElementById('nope').append('x')</script>"
        self.commit(index_DOT_html=self.PAGE + "<link rel=stylesheet href='https://fonts.example.invalid/x.css'>", empty_DOT_html=broken, wide_DOT_html="<h1 style='width:900px;background:#cde'>wide")
        d, steps = self.rehearse(True, address=self.address, pages=["/", "/empty.html"])
        self.assertEqual({t: s["state"] for t, s in steps.items()}, {"Start it": "good", "Open /": "warn", "Open /empty.html": "bad", "On a phone": "good", "Without internet": "warn"}, steps)
        self.assertIn("fonts.example.invalid can't be reached", steps["Open /"]["detail"])
        self.assertIn("Cannot read properties of null", steps["Open /empty.html"]["detail"])
        self.assertIn("It gets things from fonts.example.invalid", steps["Without internet"]["says"])
        self.assertEqual([(s["file"], s["phone"]) for s in d["shots"]], [("1.png", False), ("2.png", False), ("phone.png", True), ("alone.png", False)])
        for s in d["shots"]:
            self.assertTrue((self.root / ".agentos" / "rehearsals" / d["id"] / s["file"]).read_bytes().startswith(b"\x89PNG"))
        real = rehearse.get
        with mock.patch.object(viewer, "LOAD", 10), mock.patch.object(rehearse, "get", lambda url, wait=60: real(url, min(wait, 10))):
            d, steps = self.rehearse(True, address=self.address, pages=["/wide.html", "/round", "/never"])
        self.assertIn("isn't made for phones", steps["On a phone"]["says"])
        self.assertEqual((steps["Without internet"]["state"], steps["Open /wide.html"]["state"]), ("good", "warn"))  # it has no title
        self.assertEqual([steps[f"Open {x}"]["says"] for x in ("/round", "/never")], ["can't be opened: it sends the browser round in circles", f"can't be opened: {viewer.LATE}"])
        self.assertEqual((d["ok"], [s["file"] for s in d["shots"]]), (False, ["1.png", "phone.png"]))
        with mock.patch.object(viewer.Viewer, "look", side_effect=viewer.NoPicture("the browser stopped")):
            _, steps = self.rehearse(True, address=self.address)
        self.assertEqual((steps["Pictures"]["state"], steps["Pictures"]["says"]), ("unknown", "there are no more: the browser stopped"))  # which says nothing about the project

    def test_open_to_everyone(self):
        self.commit(index_DOT_html=self.PAGE)
        g.add_excludes(self.root)
        cfg, seen, asked = config.load(self.root), [], []

        def opened(line, to, *options):
            asked.append((to, options, line))
            return tunnel(line, to, *options)

        async def main():
            job = asyncio.create_task(rehearse.online(self.root, cfg, hackathon.tidy_start({"start": self.serve, "address": self.address}), lambda text: None, seen.append))
            while not seen and not job.done():
                await asyncio.sleep(0.05)
            seen.append(rehearse.get(self.address)[0])
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)
        with mock.patch.object(share.Tunnel, "_open_tunnel", opened):
            asyncio.run(within(main(), 60))
            self.assertEqual((seen, asked[0][:2]), (["https://some-words.trycloudflare.com", 200], (self.address, ("--http-host-header", f"127.0.0.1:{self.port}"))))
            self.assertEqual((rehearse.answers(self.address), len(self.git("worktree", "list").splitlines())), (False, 1))
            for how, why in (({"start": "true"}, "doesn't serve any pages"), ({"start": "echo no; exit 1", "address": self.address}, "ends right away\nno"),
                             ({"start": serving(self.tmp, self.port, 4), "address": self.address}, "it stopped by itself")):
                with self.assertRaisesRegex(coach.Trouble, why):
                    asyncio.run(within(rehearse.online(self.root, cfg, hackathon.tidy_start(how), lambda text: None, seen.append), 60))
            with self.assertRaisesRegex(coach.Trouble, "connection to Cloudflare has ended by itself"):
                asyncio.run(within(rehearse.online(self.root, cfg, hackathon.tidy_start({"start": self.serve, "address": self.address}), lambda text: None, lambda url: asked[-1][2].tunnel.kill()), 60))
            looks, says, up = [], [], []  # it isn't said to be online before others can open it

            def look(address):
                looks.append((address, says[-1], len(up)))
                if len(looks) == 14:
                    asked[-1][2].tunnel.kill()
                    asked[-1][2].tunnel.wait(20)  # on a busy computer it would look once more before that has ended
                return 4 <= len(looks) < 10
            how = hackathon.tidy_start({"start": self.serve, "address": self.address})
            with mock.patch.object(share, "opens", look), self.assertRaisesRegex(coach.Trouble, "connection to Cloudflare has ended by itself"):
                asyncio.run(within(rehearse.online(self.root, cfg, how, says.append, lambda url: (up.append(url), asked[-1][2].tunnel.kill())), 60))
            self.assertEqual((looks, up), ([("https://some-words.trycloudflare.com", "Cloudflare is making the address known. That takes seconds, or when it's busy 2 to 20 minutes", 0)] * 9, ["https://some-words.trycloudflare.com"]))
            with mock.patch.object(share, "opens", look), self.assertRaisesRegex(coach.Trouble, "connection to Cloudflare has ended by itself"):
                asyncio.run(within(rehearse.online(self.root, cfg, how, says.append, up.append), 60))
            self.assertEqual((len(looks), len(up)), (14, 1))
        self.assertFalse(rehearse.answers(self.address))

    def test_before_it_is_handed_in(self):
        self.commit(app_DOT_py="1")
        look = lambda **kw: {i["id"]: (i["state"], i["says"]) for i in rehearse.checklist(self.root, **kw)}
        d = look()
        self.assertEqual({k: v[0] for k, v in d.items()}, {"commit": "good", "push": "warn", "readme": "warn", "license": "unknown", "rehearsal": "warn", "kit": "warn", "film": "unknown"})
        (self.root / "app.py").write_text("2")
        (self.root / "b.py").write_text("3")
        self.assertEqual(look()["commit"], ("warn", "2 files are not"))
        self.assertEqual(rehearse.checklist(self.root)[0]["detail"], " M app.py\n?? b.py")
        self.commit(README_DOT_md="# X\n\nRun `npm install`, then  `npm run dev`.", LICENSE="MIT")
        self.git("remote", "add", "origin", (self.tmp / "hub").as_uri())
        self.assertEqual(look()["push"][1], "main was never pushed. Run git push -u origin main")
        self.git("update-ref", "refs/remotes/origin/main", "main")
        hackathon.update(self.root, start={"start": "npm run dev"}, rehearsed={"sha": self.git("rev-parse", "HEAD"), "ok": True}, kit={"title": "x"}, film={"sha": self.git("rev-parse", "HEAD")})
        self.assertEqual({v[0] for v in look().values()}, {"good"}, look())
        self.commit(more_DOT_txt="")
        self.assertEqual((look()["push"][1], look()["rehearsal"]), ("1 commit is only on this computer. Run git push", ("warn", "not since the last change")))
        self.assertEqual(look()["film"], ("warn", "the project has changed since it was recorded"))
        hackathon.update(self.root, film=None, fit={"demands": [{"what": "Teams of four", "state": "open"}]})
        hackathon.save(self.root, {"submit": "A video of two minutes"})
        self.assertEqual((look()["film"], "rules" in look()), (("warn", "not yet, and they ask for one"), False))
        hackathon.update(self.root, fit={"demands": [{"what": "Open source", "state": "broken"}]})
        self.assertEqual(look()["rules"], ("warn", "not when it was last looked at: Open source"))
        hackathon.update(self.root, fit={"sha": self.git("rev-parse", "HEAD"), "demands": [{"what": "Open source", "state": "broken"}]})
        self.assertEqual(look()["rules"][0], "bad")
        hackathon.update(self.root, start={"start": "make demo"})
        self.assertEqual(look()["readme"], ("warn", "it doesn't mention `make demo`"))
        self.git("remote", "set-url", "origin", "https://github.com/team/app.git")
        self.assertEqual([look(look=lambda repo: seen)["public"][0] for seen in (True, False, None)], ["good", "warn", "unknown"])
        self.assertIn("github.com/team/app is private", look(look=lambda repo: False)["public"][1])


class BoothTests(Base):
    """The Hackathon tab, from the side of those who have it open."""
    call, refused, dashboard, enter, commit = ShareTests.call, ShareTests.refused, ShareTests.dashboard, ShareTests.enter, CoachTests.commit

    def team(self):
        dash = self.dashboard([])
        dash.at(self.root)
        dash.share._open_tunnel = lambda port: f"http://127.0.0.1:{port}"
        dash.share.start("internet")
        return dash, self.enter(dash.share.state["team"], "Bo"), self.enter(dash.share.state["watch"], "Vi")

    def do(self, link, **d):
        return self.call(link, "/api/hackathon", body=d)

    def over(self, link):
        """The tab once nothing is going on any more."""
        until = time.time() + 60
        while (d := self.call(link, "/api/hackathon"))["doing"] and time.time() < until:
            time.sleep(0.05)
        self.assertIsNone(d["doing"])
        return d

    def test_who_may_do_what(self):
        self.commit(app_DOT_py="1")
        dash = self.dashboard([])
        self.refused(403, dash.url, "/api/hackathon")  # a run of another project, only being shown
        dash, bo, watcher = self.team()
        for path in ("/api/hackathon", "/api/shot?id=a&file=1.png", "/api/made?what=slides"):
            self.refused(403, watcher, path)  # who watches can be on the jury
        self.refused(403, watcher, "/api/hackathon", body={"op": "drop"})
        d = self.do(bo, op="save", event={"name": "HackX", "ends": time.time() + 9 * 3600, "criteria": "Wow"})
        self.assertEqual((d["told"], d["own"], d["next"]["part"], [m["key"] for m in d["marks"]]), (True, False, "judges", ["features", "freeze", "submit", "last"]))
        for link in (dash.url, bo, watcher):  # how much time is left is no secret
            e = self.call(link, "/api/state")["event"]
            self.assertEqual((e["name"], {*e}, {*e["marks"][0]}), ("HackX", {"name", "ends", "marks"}, {"at", "title"}))
        for d in ({"op": "start", "start": {"start": "touch never"}}, {"op": "how"}, {"op": "online"}, {"op": "show"}, {"op": "film"}, {"op": "auto", "on": True}, {"op": "offline"}, {"op": "keepdeck", "deck": {}}, {"op": "grill", "question": "x"}, {"op": "forget"}, {"op": "rehearse"}, {"op": "nope"}, {"op": "read", "text": " "},
                  {"op": "save", "event": {"ends": "never"}}, {"op": "keep", "kit": {"title": "x"}}):
            self.refused(400, bo, "/api/hackathon", body=d)
        self.assertIsNone(hackathon.load(self.root)["start"])
        d = self.do(bo, op="jury", judges=[{"name": "Doctor", "about": "is it safe"}, {"name": "", "about": ""}])  # anyone on the team can know who judges
        self.assertEqual(([j["name"] for j in d["jury"]], d["event"]["name"], d["event"]["judges"] == d["jury"]), (["Doctor", "Engineer"], "HackX", True))
        self.refused(400, bo, "/api/hackathon", body={"op": "jury", "judges": [{"name": "x"}] * 13})
        self.refused(403, watcher, "/api/hackathon", body={"op": "jury", "judges": []})
        self.assertEqual((self.do(bo, op="jury", judges=[])["jury"], len(self.call(bo, "/api/hackathon")["kinds"])), (hackathon.THREE, 12))
        self.assertTrue(self.do(dash.url, op="start", start={"start": "true"})["start"]["ok"])
        self.do(bo, op="rehearse")  # the host has seen the command, so now they may
        self.assertTrue(self.over(bo)["demo"]["ok"])
        person = next(iter(dash.share.guests.values()))
        person.can = [c for c in person.can if c != "chat"]
        self.call(bo, "/api/hackathon")
        self.refused(403, bo, "/api/hackathon", body={"op": "judge"})
        person.role = "machine"
        self.refused(403, bo, "/api/hackathon")
        self.assertFalse(self.do(dash.url, op="forget")["told"])
        self.assertNotIn("event", self.call(dash.url, "/api/state"))

    def test_from_an_idea_to_the_pitch(self):
        CoachTests.jury(self, facts=[{"name": "HackX", "ends": "20h", "demo": 2, "judged_on": [{"name": "Wow", "weight": 0, "about": ""}, {"name": "Tech", "weight": 0, "about": ""}], "judges": [], "prizes": [], "rules": "", "ai": "", "submit": ["A video"]}],
                        ideas=[{"ideas": [CoachTests.IDEA]}], choice=[{"picked": [{"number": 1, "score": 80, "why": "new", "better": ""}]}],
                        kit=[{"title": "T", "tagline": "", "story": "", "built_with": [], "script": [{"seconds": 5, "say": "Hi", "show": ""}], "backup": "", "asked": [], "missing": []}])
        dash = self.dashboard([])
        dash.at(self.root)
        me = dash.url
        self.assertEqual(self.call(me, "/api/hackathon")["next"]["part"], "event")
        self.do(me, op="read", text="HackX, 20 hours")
        d = self.over(me)
        self.assertEqual((d["draft"]["name"], d["told"], d["trouble"]), ("HackX", False, None))
        self.assertIsNone(self.do(me, op="drop")["draft"])
        d = self.do(me, op="save", event=d["draft"])
        self.assertEqual((d["draft"], d["told"], d["next"]["part"]), (None, True, "ideas"))
        self.do(me, op="ideas", text="maps")
        self.assertEqual(self.over(me)["ideas"]["list"][0]["title"], "Night Shift")
        self.do(me, op="judge")
        self.assertIn("nothing to judge yet", self.over(me)["trouble"]["says"])
        self.commit(app_DOT_py="1")
        self.assertIsNone(self.do(me, op="judge")["trouble"])
        d = self.over(me)
        self.assertEqual((d["judged"]["now"], d["scores"][-1][1], d["next"]["part"]), (True, d["judged"]["total"], "judges"))
        self.assertIn("Fill the list first", d["judged"]["goal"])
        self.assertEqual((d["judged"]["same"], d["others"]), (True, False))
        self.assertFalse(self.do(me, op="jury", judges="a doctor")["judged"]["same"])
        self.do(me, op="judge")
        d = self.over(me)
        self.assertEqual((d["judged"]["same"], d["others"], len(d["scores"])), (True, True, 2))  # not to be compared with the score before
        self.do(me, op="kit")
        d = self.over(me)
        self.assertEqual((d["kit"]["submission"], d["kit"]["now"]), ("# T\n", True))
        self.assertIn("**0:00** Hello", self.do(me, op="keep", kit={"script": [{"seconds": 5, "say": "Hello"}]})["kit"]["pitch"])
        d = self.do(me, op="tick", text="A video", on=True, list=True)
        self.assertEqual((d["handed"], [i["id"] for i in d["list"]][:2]), (["A video"], ["commit", "push"]))
        self.assertEqual(self.do(me, op="tick", text="A video", on=False)["handed"], [])
        self.commit(app_DOT_py="2")
        d = self.call(me, "/api/hackathon")
        self.assertEqual((d["judged"]["now"], d["kit"]["now"]), (False, False))

    def test_one_thing_at_a_time_and_stopping_it(self):
        self.commit(app_DOT_py="1")
        dash = self.dashboard([])
        dash.at(self.root)
        self.do(dash.url, op="start", start={"start": "sleep 60"})
        self.do(dash.url, op="rehearse")
        self.refused(400, dash.url, "/api/hackathon", body={"op": "judge"})
        until = time.time() + 30
        while "starting it" not in (d := self.call(dash.url, "/api/hackathon"))["doing"]["says"] and time.time() < until:
            time.sleep(0.05)
        self.assertEqual((d["doing"]["what"], d["doing"]["title"]), ("rehearse", "rehearsing"))
        self.do(dash.url, op="stop")
        self.do(dash.url, op="stop")  # impatient, and it still has to clean up
        d = self.over(dash.url)
        self.assertEqual((d["trouble"], d["demos"], len(self.git("worktree", "list").splitlines())), (None, 0, 1))
        self.do(dash.url, op="rehearse")
        dash.close()  # which takes it along
        self.assertEqual((dash.booth.jobs, len(self.git("worktree", "list").splitlines())), ({}, 1))

    def test_a_result_that_comes_while_the_page_is_put_together(self):
        g.ensure_commit(self.root)
        b, real = booth.Booth(self.root, lambda: None), coach.newest
        b.jobs["work"] = {"what": "ideas", "says": "", "t": 1, "by": ""}

        def newest(root):
            if b.jobs:
                hackathon.update(root, ideas={"list": []})
                b.jobs.clear()
            return real(root)
        with mock.patch.object(coach, "newest", newest):
            d = b.view(True)
        self.assertTrue(d["doing"] or d["ideas"])  # else the page would believe that nothing came of it
        self.assertEqual((b.view(True)["doing"], b.view(True)["ideas"]), (None, {"list": []}))

    def test_a_project_that_is_online(self):
        self.commit(index_DOT_html=RehearsalTests.PAGE)
        port = free_port()
        dash = self.dashboard([])
        dash.at(self.root)
        self.do(dash.url, op="start", start={"start": serving(self.tmp, port), "address": f"http://127.0.0.1:{port}"})
        with mock.patch.object(share.Tunnel, "_open_tunnel", tunnel):
            self.do(dash.url, op="online")
            until = time.time() + 60
            while not (d := self.call(dash.url, "/api/hackathon"))["online"]["url"] and time.time() < until:
                time.sleep(0.05)
            self.assertEqual((d["online"]["url"], d["online"]["qr"]), ("https://some-words.trycloudflare.com", qr.path("https://some-words.trycloudflare.com")))
            self.assertIsNone(d["doing"])  # other things can go on meanwhile
            self.do(dash.url, op="offline")
            while self.call(dash.url, "/api/hackathon")["online"] and time.time() < until:
                time.sleep(0.05)
        silent(self, port)

    def test_pictures(self):
        self.commit(app_DOT_py="1")
        dash = self.dashboard([])
        dash.at(self.root)
        (self.root / ".agentos" / "rehearsals" / "r-1").mkdir(parents=True)
        (self.root / ".agentos" / "rehearsals" / "r-1" / "phone.png").write_bytes(b"a picture")
        (self.root / ".agentos" / "secret.png").write_bytes(b"not for you")
        self.assertEqual(dash.booth.shot("r-1", "phone.png"), b"a picture")
        for run, file in (("r-1", "../../secret.png"), ("..", "secret.png"), ("r-1/..", "secret.png"), ("", "secret.png"), ("r-1", "nope.png"), ("r-1", "phone.txt")):
            self.assertIsNone(dash.booth.shot(run, file))
        self.refused(404, dash.url, "/api/shot?id=..&file=secret.png")

    def test_what_to_do_next(self):
        now, e = time.time(), {**hackathon.EMPTY, "ends": time.time() + 20 * 3600, "since": time.time() - 9 * 3600}
        there = lambda **d: booth.advise({"event": e, "ideas": None, "judged": [], "rehearsed": [], "kit": None, **d}, "new", d.get("built", True), d.get("now", now))["part"]  # noqa: E731
        judged, bad, good, old = [{"sha": "new", "todo": [1]}], [{"sha": "new", "ok": False}], [{"sha": "new", "ok": True}], [{"sha": "old", "ok": True, "todo": [1]}]
        self.assertEqual(there(event=hackathon.EMPTY), "event")
        self.assertEqual(there(now=e["ends"] + 1), "")
        self.assertEqual(there(built=False), "ideas")
        self.assertEqual(there(), "judges")
        self.assertEqual(there(judged=judged), "judges")
        self.assertEqual(there(judged=old), "rehearsal")
        self.assertEqual(there(now=e["ends"] - 50 * 60), "rehearsal")  # too late for the judges
        self.assertEqual(there(judged=old, rehearsed=bad), "rehearsal")
        self.assertEqual(there(judged=old, rehearsed=good), "pitch")
        self.assertEqual(there(judged=old, rehearsed=good, kit={}), "pitch")
        self.assertEqual(there(judged=old, rehearsed=good, kit={"title": "x"}), "judges")
        self.assertEqual(there(judged=old, rehearsed=old, kit={"title": "x"}, now=e["ends"] - 50 * 60), "rehearsal")
        self.assertEqual(there(judged=old, rehearsed=good, kit={"title": "x"}, now=e["ends"] - 50 * 60), "hand")

    def test_qr_codes(self):
        """Two independent readers could read these, which is how we know what they have to look like."""
        for text, size, looks in (("agentos", 21, "7701cb7504935459"), ("https://some-words-here.trycloudflare.com", 29, "eefd93168d25e0ac"),
                                  ("https://some-words-here.trycloudflare.com/#" + "Ab3-_" * 9, 41, "1bc972c66c3593b5"), ("x" * 213, 57, "f673820bb5ccd3f0")):
            m = qr.matrix(text)
            self.assertEqual((len(m), hashlib.sha256("".join("".join(map(str, row)) for row in m).encode()).hexdigest()[:16]), (size, looks))
            d = qr.path(text)
            self.assertEqual((d["size"], d["path"].count("M")), (size + 8, sum(map(sum, m))))
            lines = qr.printed(text).splitlines()
            self.assertEqual((len(lines), {len(x) for x in lines}), ((size + 5) // 2, {size + 4}))
        self.assertIsNone(qr.path("x" * 214))

    def test_from_the_terminal(self):
        self.commit(app_DOT_py="1")
        cli = lambda *a: CommandLineTests.run_cli(self, "hackathon", *a)
        code, out = cli("--name", "HackX", "--ends", "20h", "--judged-on", "Wow 60, Tech 40", "--demo", "2")
        self.assertEqual(code, 0, out)
        self.assertTrue(all(x in out for x in ("HackX", "in 20 h", "Wow 60, Tech 40", "2 minutes", "Freeze the code", "Let the judges have a look at it")), out)
        self.assertEqual(hackathon.event(self.root)["demo"], 2)
        self.assertEqual(cli("--ends", "whenever")[0], 1)
        code, out = cli("jugdes")
        self.assertEqual((code, "neither one of" in out), (1, True), out)
        CoachTests.jury(self)
        code, out = cli("judges")
        self.assertEqual((code, "60 of 100" in out, "1. Fill the list first" in out), (0, True, True), out)
        code, out = cli("--jury", "2 engineers, a doctor", "--jury", "Teacher: would a class get it")
        self.assertEqual((code, "Engineer, Engineer, Doctor, Teacher" in out), (0, True), out)
        self.assertEqual((hackathon.event(self.root)["name"], hackathon.event(self.root)["judges"][-1]), ("HackX", {"name": "Teacher", "about": "would a class get it"}))
        code, out = cli("--judges", "2", "judges")
        self.assertEqual((code, "from other judges" in out, "Engineer (" in out, "Sponsor (" in out), (0, True, True, False), out)
        for wrong, why in ((("--jury", "13"), "more than 12 judges"), (("judges", "5"), 'agentos hackathon --jury "5" judges')):
            code, out = cli(*wrong)
            self.assertEqual((code, why in out), (1, True), out)
        code, out = cli("--jury", "0")
        self.assertEqual((code, "an engineer, a designer and a sponsor" in out, hackathon.event(self.root)["judges"]), (0, True, []), out)
        code, out = cli("rehearse", "--start", "echo fine")
        self.assertEqual((code, "runs through" in out), (0, True), out)
        code, out = cli("rehearse", "--start", "exit 4")
        self.assertEqual((code, "fails" in out), (1, True), out)
        self.assertIn("The demo was rehearsed", cli("check")[1])
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))])
        code, out = cli("judges", "--fix", "--yes", "--no-open")
        self.assertEqual((code, (self.root / "a.txt").exists()), (0, True), out)
        self.assertTrue(any("1. Fill the list first (it gains)" in c["prompt"] and "# The hackathon: HackX" in c["prompt"] for c in self.calls()))
        self.assertEqual((cli("over")[0], hackathon.event(self.root)), (0, hackathon.EMPTY))

    start = CommandLineTests.start


class DayTests(Base):
    """What gets someone through a hackathon who hasn't done one: the way through it, the autopilot, prizes, slides, the video, questions, and a version that's safe to show."""
    commit, coach, do, over = CoachTests.commit, CoachTests.coach, BoothTests.do, BoothTests.over
    call, refused, dashboard = ShareTests.call, ShareTests.refused, ShareTests.dashboard
    KIT = {"title": "Night Shift", "tagline": "Sleep well", "story": "It swaps.", "built_with": [], "script": [{"seconds": 8, "say": "Meet Ada. She works at night, and loses her list.", "show": "The start"}, {"seconds": 6, "say": "Done.", "show": "The end"}],
           "backup": "", "asked": [{"question": "New?", "answer": "Yes"}], "missing": []}
    DECK = {"accent": "#2F5BD7", "slides": [{"kind": "title", "title": "Night <b>Shift", "points": [], "picture": "", "say": "Hi </script>"}, {"kind": "picture", "title": "How", "points": ["- One", "Two"], "picture": "_screenshots/1.png", "say": ""},
                                           {"kind": "words", "title": "No such picture", "points": ["x"], "picture": "../../etc.png", "say": ""}, {"kind": "words", "title": "", "points": [], "picture": "", "say": "nothing on it"}]}
    FIT = {"chances": [{"prize": "Maps", "reach": "far", "has": "", "needs": "Another project", "minutes": 900}, {"prize": "Best", "reach": "close", "has": "It works", "needs": "", "minutes": 0}],
           "demands": [{"what": "Teams of four", "state": "open", "why": "ask", "fix": ""}, {"what": "A README", "state": "broken", "why": "none", "fix": "Write one"}], "says": "Go for Best."}

    def setUp(self):
        super().setUp()
        self.port = free_port()
        self.address = f"http://127.0.0.1:{self.port}"
        if BROWSER and hasattr(os, "geteuid") and not os.geteuid():
            os.environ["AGENTOS_BROWSER_FLAGS"] = "--no-sandbox"

    def known(self, **more):
        now = time.time()
        return {**hackathon.load(self.root), "event": {**hackathon.EMPTY, "name": "X", "since": now - 3600, "ends": now + 20 * 3600}, **more}

    # ---- the way through it ----

    def test_the_way_through(self):
        d = self.known()
        rows = lambda d, there=False, now=None: {r["key"]: r["state"] for r in pilot.path(d, "new", there, now)}
        self.assertEqual(rows({**d, "event": hackathon.EMPTY})["event"], "now")
        r = rows(d)
        self.assertEqual((r["event"], r["idea"], r["build"], r["hand"], "prizes" in r), ("done", "now", "", "", False))
        self.assertEqual([k for k, v in rows(d, True).items() if v == "now"], ["judges"])  # one at a time
        self.assertEqual(rows(d, now=d["event"]["ends"] - 60)["rehearsal"], "late")
        full = self.known(judged=[{"total": 60, "sha": "old", "todo": [1]}], rehearsed=[{"ok": True, "sha": "new"}], kit=self.KIT, fit=self.FIT)
        full["event"].update(prizes=[{"name": "Best", "about": ""}], submit=["A video", "Code"])
        r = rows(full, True)
        self.assertEqual(({r[k] for k in ("idea", "build", "judges", "prizes", "rehearsal", "pitch")}, r["film"], r["slides"], r["hand"]), ({"done"}, "now", "", ""))
        self.assertEqual({x["key"]: x["free"] for x in pilot.path(full, "new", True)}["film"], False)  # they ask for one
        full.update(film={"sha": "new"}, handed=["A video", "Code"], grilled=[{}] * 3, deck={"slides": []})
        self.assertEqual({*rows(full, True).values()}, {"done"})
        times = [x["by"] for x in pilot.path(d, "new", False) if x["by"]]
        self.assertTrue(times == sorted(times) and times[-1] == d["event"]["ends"], times)
        self.assertEqual({x["by"] for x in pilot.path({**d, "event": {**d["event"], "ends": 0}}, "new", False)}, {None})

    def test_what_the_autopilot_does_next(self):
        idea = {"list": [{"title": "Night Shift", "brief": "Build it.", "better": "Add sound."}]}
        d, how = self.known(), {"start": "x", "address": "http://localhost:1", "ok": True}
        turn = lambda there=True, tried=None, now=None, **more: pilot.turn({**d, **more}, "new", there, tried or {}, now)
        op = lambda *a, **k: turn(*a, **k)["op"]
        self.assertEqual(op(event=hackathon.EMPTY), "stop")
        self.assertEqual(op(now=d["event"]["ends"] + 5), "stop")
        self.assertEqual((op(False), op(False, {"ideas": 1})), ("ideas", "stop"))
        self.assertEqual((turn(False, ideas=idea)["text"], op(False, {"build": 1}, ideas=idea)), ("Build it.\n\nAdd sound.", "stop"))
        self.assertEqual(op(), "judge")
        todo = [{"what": "Fill the list", "why": "", "criterion": "", "minutes": 5}]
        low = {"total": 50, "sha": "new", "todo": todo}
        self.assertEqual((turn(judged=[low])["key"], turn(judged=[low])["op"]), ("improve", "team"))
        after = lambda *scores, sha="new", **tried: turn(True, tried, judged=[{**low, "total": x, "sha": sha} for x in scores])["key"]
        self.assertEqual(after(50, sha="old", judge=1, improve=1), "judge")  # what did that bring?
        self.assertEqual(after(50, 60, judge=2, improve=1), "improve")
        self.assertEqual(after(50, 51, judge=2, improve=1), "how")  # hardly anything, so on it goes
        self.assertEqual(after(95), "how")
        self.assertEqual(after(50, 60, 70, 80, judge=4, improve=3), "how")
        ok = [{**low, "total": 95}]
        prizes = {**d["event"], "prizes": [{"name": "Best", "about": ""}]}
        self.assertEqual((op(judged=ok, event=prizes), op(tried={"fit": 1}, judged=ok, event=prizes)), ("fit", "how"))
        self.assertIn("- A README: Write one", turn(judged=ok, fit=self.FIT)["text"])
        self.assertEqual(op(tried={"rules": 1}, judged=ok, fit=self.FIT), "fit")  # is it right now?
        self.assertEqual(op(tried={"rules": 1, "fit": 2}, judged=ok, fit=self.FIT), "how")
        self.assertEqual(op(tried={"rules": 1}, judged=ok, fit={**self.FIT, "sha": "new"}), "how")
        self.assertEqual(op(tried={"how": 1}, judged=ok), "stop")
        self.assertEqual(turn(judged=ok, start={**how, "ok": False})["op"], "you")  # nothing runs that nobody has looked at
        good, bad = {"ok": True, "sha": "new", "steps": []}, {"ok": False, "sha": "new", "steps": [{"title": "Start it", "state": "bad", "says": "fails", "detail": "", "fix": "It fails. Fix it."}]}
        ready = {"judged": ok, "start": how}
        self.assertEqual((op(**ready), op(**ready, rehearsed=[{**good, "sha": "old"}])), ("rehearse", "rehearse"))
        self.assertEqual((turn(**ready, rehearsed=[bad])["key"], op(tried={"mend": 3}, **ready, rehearsed=[bad])), ("mend", "stop"))
        self.assertEqual(op(**ready, rehearsed=[good]), "kit")
        self.assertEqual(op(tried={"kit": 1}, **ready, rehearsed=[good]), "stop")
        self.assertEqual(op(**ready, rehearsed=[good], kit=self.KIT), "deck")
        self.assertEqual(op(tried={"deck": 1}, **ready, rehearsed=[good], kit=self.KIT), "film")
        self.assertEqual(op(tried={"deck": 1, "film": 2}, **ready, rehearsed=[good], kit=self.KIT), "done")
        self.assertEqual(op(**{**ready, "start": {**how, "address": ""}}, rehearsed=[good], kit=self.KIT, deck={}, tried={"deck": 1}), "done")  # nothing to record
        late = d["event"]["ends"] - 50 * 60  # no time for the judges any more, but for a rehearsal
        self.assertEqual((op(now=late, start=how), op(now=late, start=how, judged=[low], rehearsed=[good])), ("rehearse", "kit"))

    def fly(self, turns, team=None, booth_=None):
        """An autopilot with these turns before it, and what it did."""
        did, turns = [], [*turns]
        b = types.SimpleNamespace(jobs={}, trouble=None, standing=lambda: ({}, "", True))
        b.do = lambda d, own, by: did.append(d["op"])
        t = types.SimpleNamespace(free=lambda: True, status=lambda: "done", tell=lambda text: did.append(text))
        for x, more in ((b, booth_), (t, team)):
            x.__dict__.update(more or {})
        p = pilot.Pilot(b, t)
        with mock.patch.object(pilot, "EVERY", 0.01), mock.patch.object(pilot, "turn", lambda *a: turns.pop(0) if turns else {"op": "done", "key": "done", "says": "Ready."}):
            p.start()
            p.start()  # twice is once
            until = time.time() + 30
            while p.on and time.time() < until:
                time.sleep(0.01)
        self.assertFalse(p.on)
        return p, did

    def test_the_autopilot(self):
        step = lambda op, **more: {"op": op, "key": op, "says": f"doing {op}", **more}
        p, did = self.fly([step("judge"), step("team", text="Build"), step("you", part="rehearsal"), step("you", part="rehearsal"), step("deck")])
        self.assertEqual((did, p.says, p.news), (["judge", "Build", "deck"], "Ready.", ["doing you", "Ready."]))  # it says it once
        self.assertEqual([x["says"] for x in p.log], ["Doing judge", "Doing team", "Doing deck", "Ready."])
        p, did = self.fly([step("team", text="Build"), step("deck")], team={"status": lambda: "stopped"})
        self.assertEqual((did, "ended early (stopped)" in p.says), (["Build"], True))
        for op, on in (("judge", False), ("film", True)):  # without a video it can go on
            trouble = types.SimpleNamespace(trouble=None)
            b = {"trouble": {"t": time.time() + 99, "says": "no credit"}}
            p, did = self.fly([step(op), step("deck")] if op == "judge" else [step(op)], booth_=b)
            self.assertEqual((did, "no credit" in p.says, any("Went on without it: no credit" in x["says"] for x in p.log)), ([op], not on, on), trouble)
        p, _ = self.fly([{}])
        self.assertIn("because of a problem", p.says)
        with self.assertRaisesRegex(ValueError, "needs the window"):
            pilot.Pilot(None, None).start()

    def test_switching_the_autopilot_off(self):
        busy = threading.Event()
        b = types.SimpleNamespace(jobs={}, trouble=None, standing=lambda: self.fail("it goes on"))
        p = pilot.Pilot(b, types.SimpleNamespace(free=lambda: busy.set(), status=lambda: "approval", tell=None))
        with mock.patch.object(pilot, "EVERY", 0.01):
            p.start()
            self.assertTrue(busy.wait(30))
            p.stop("You switched it off.")
        self.assertEqual((p.on, p.says, p.news), (False, "You switched it off.", []))

    # ---- prizes, slides, questions ----

    def test_prizes_and_rules(self):
        self.replies(fit=[self.FIT, {**self.FIT, "chances": "?"}])
        with self.assertRaisesRegex(coach.Trouble, "what there is to win"):
            self.coach(coach.fit)
        hackathon.save(self.root, {"name": "X", "prizes": "Best: the best\nMaps: uses maps", "rules": "Teams of four"})
        with self.assertRaisesRegex(coach.Trouble, "nothing to look at yet"):
            self.coach(coach.fit)
        self.commit(app_DOT_py="1")
        d = self.coach(coach.fit)
        self.assertEqual(([(c["prize"], c["reach"], c["needs"]) for c in d["chances"]], [x["state"] for x in d["demands"]], d["says"]), ([("Best", "close", ""), ("Maps", "far", "")], ["broken", "open"], "Go for Best."))
        self.assertTrue(any("Teams of four" in c["prompt"] and "uses maps" in c["prompt"] for c in self.calls()))
        self.assertIn("- A README: Write one", pilot.broken(d))
        self.assertEqual(pilot.broken({"demands": [{"what": "x", "state": "open", "fix": "y"}, {"what": "x", "state": "broken", "fix": ""}]}), "")
        with self.assertRaisesRegex(coach.Trouble, "What can be won"):
            self.coach(coach.fit)
        self.assertEqual(hackathon.load(self.root)["fit"]["says"], "Go for Best.")  # the last good one is kept

    def test_the_slides(self):
        self.commit(app_DOT_py="1")
        with self.assertRaisesRegex(coach.Trouble, "write the pitch first"):
            self.coach(coach.deck)
        shots = self.root / ".agentos" / "rehearsals" / "r1"
        shots.mkdir(parents=True)
        (shots / "1.png").write_bytes(b"png")
        hackathon.update(self.root, kit=self.KIT, rehearsed={"id": "r1", "sha": self.git("rev-parse", "HEAD"), "ok": True, "shots": [{"file": "1.png", "shows": "the start"}]})
        self.replies(deck=[self.DECK, {"accent": "", "slides": []}])
        self.coach(coach.deck)
        d = hackathon.load(self.root)["deck"]
        self.assertEqual([(s["kind"], s["picture"], s["points"]) for s in d["slides"]], [("title", "", []), ("picture", "1.png", ["One", "Two"]), ("words", "", ["x"])])
        self.assertTrue(any("_screenshots/1.png: the start" in c["prompt"] and "Meet Ada." in c["prompt"] for c in self.calls()))
        page = slides.path(self.root).read_text(encoding="utf-8")
        self.assertTrue("Night &lt;b&gt;Shift" in page and "data:image/png;base64,cG5n" in page)
        self.assertEqual((page.count("</script>"), re.findall(r"(?:src|href)=.?https?:", page)), (1, []))  # what is said can't end the script, and nothing comes from elsewhere
        with self.assertRaisesRegex(coach.Trouble, "The slides"):
            self.coach(coach.deck)
        self.assertEqual(len(hackathon.load(self.root)["deck"]["slides"]), 3)

    def test_slides_someone_changed(self):
        old = slides.tidy(self.DECK)
        new = slides.tidy({"look": "dark", "slides": [{"kind": "nope", "title": " a  b ", "points": "- x\n\ny\n" + "z\n" * 9}, {"title": "", "points": ["  "]}] + [{"title": "n"}] * 40}, old)
        self.assertEqual((new["accent"], new["look"], new["slides"][0]["kind"], new["slides"][0]["title"], new["slides"][0]["points"], len(new["slides"])), ("#2f5bd7", "dark", "words", "a b", ["x", "y", "z", "z", "z", "z"], 19))
        self.assertEqual((slides.tidy({"accent": "red;}", "look": "x", "slides": [{"title": "a"}]})["accent"], slides.tidy({"slides": [{"title": "a"}]})["look"]), (slides.USUAL, "light"))
        for wrong in ({}, {"slides": 3}, {"slides": []}, {"slides": [{"title": " "}]}, "x"):
            with self.assertRaises(ValueError):
                slides.tidy(wrong)
        for look in slides.LOOKS:  # whatever colour a model picks, it can be read
            for accent in ("#ffff00", "#000000", "#ffffff", "#2f5bd7", "#888888"):
                c = slides.colours({"look": look, "accent": accent})
                self.assertGreaterEqual(min(slides.contrast(c["ink"], c["ground"]), slides.contrast(c["accent"], c["ground"])), 4.5, (look, accent, c))

    def test_practising_questions(self):
        self.commit(app_DOT_py="1")
        hackathon.save(self.root, {"name": "X", "judges": "a doctor"})
        judged = {"judges": [{"as": "Doctor", "questions": ["Is it safe?", "New?", ""]}, {"as": "Engineer", "questions": ["Is it safe?"]}]}
        self.assertEqual([(q["as"], q["question"]) for q in hackathon.pool(judged, self.KIT, [])], [("Doctor", "Is it safe?"), ("Doctor", "New?")])
        self.replies(grill=[{"points": 14, "good": "Short", "improve": "", "example": "Yes, because", "follow": "How do you know?"}])
        d = self.coach(lambda *a: coach.grill(a[0], a[1], "Is it safe?", "doctor", "I think so", a[2]))
        self.assertEqual((d["points"], d["as"], d["follow"]), (10, "Doctor", "How do you know?"))
        self.assertTrue(any("I think so" in c["prompt"] and "Is it safe?" in c["prompt"] for c in self.calls()))
        self.assertEqual([q["question"] for q in hackathon.pool(judged, self.KIT, hackathon.load(self.root)["grilled"])], ["New?"])
        self.assertEqual(hackathon.pool(None, None, []), [])

    # ---- the version to show ----

    def test_a_version_that_is_safe_to_show(self):
        self.commit(index_DOT_html=RehearsalTests.PAGE)
        g.add_excludes(self.root)
        cfg, how, good = config.load(self.root), hackathon.tidy_start({"start": serving(self.tmp, self.port), "address": self.address, "pages": ["/index.html"]}), self.git("rev-parse", "HEAD")
        rehearse_ = lambda: asyncio.run(within(rehearse.rehearse(self.root, cfg, how, lambda text: None), 120))
        with mock.patch.object(desktop, "browser", return_value=""):
            self.assertTrue(rehearse_()["ok"])
            self.git("rm", "-q", "index.html")
            self.commit(other_DOT_txt="now it's broken")
            self.assertFalse(rehearse_()["ok"])
        safe = hackathon.load(self.root)["safe"]
        self.assertEqual((safe["sha"], self.git("rev-parse", rehearse.SAFE)), (good, good))  # a bad one doesn't take its place
        seen = []

        async def main(sha):
            job = asyncio.create_task(rehearse.show(self.root, cfg, safe["how"], lambda text: None, seen.append, sha))
            while not seen and not job.done():
                await asyncio.sleep(0.05)
            seen.append((await asyncio.to_thread(rehearse.get, self.address + "/index.html"))[0])
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)
        for sha, code in ((good, 200), ("", 404)):
            seen.clear()
            asyncio.run(within(main(sha), 60))
            self.assertEqual(seen, [self.address, code])
        silent(self, self.port)
        self.assertEqual((len(self.git("worktree", "list").splitlines()), self.git("status", "--porcelain")), (1, ""))
        for wrong, why in (({"start": "true"}, "nothing to open"), ({"start": "exit 3", "address": self.address}, "Start it"), ({"start": serving(self.tmp, self.port, 3), "address": self.address}, "stopped by itself")):
            with self.assertRaisesRegex(coach.Trouble, why):
                asyncio.run(within(rehearse.show(self.root, cfg, hackathon.tidy_start(wrong), lambda text: None, lambda url: None), 60))

    # ---- the video ----

    def test_captions(self):
        long = "This one is much longer than what fits in the two lines there are, so it is cut at a comma, and if there is none, then between two words somewhere in the middle of it all."
        self.assertEqual(film.pieces("Meet Ada. She  works at night!"), ["Meet Ada.", "She works at night!"])
        self.assertTrue(all(len(p) <= 92 for p in film.pieces(long)))
        self.assertEqual((" ".join(film.pieces(long)), film.pieces(" ")), (long, []))
        script = [{"seconds": 10, "say": "One. Two."}, {"seconds": 20, "say": ""}, {"seconds": 5, "say": long}]
        rows = film.captions(script, [10.0, 30.0, 35.0])
        self.assertEqual((rows[0][0], rows[1][1], rows[2][0], rows[-1][1]), (0.0, 10.0, 30.0, 35.0))
        self.assertTrue(all(a < b for a, b, _ in rows))
        self.assertAlmostEqual(sum(film.lengths(script)), 35 - 2 * film.CARD)
        self.assertGreater(min(film.lengths([{"seconds": 1, "say": "x"}])), 0)

    def test_a_video_needs_a_browser_and_a_pitch(self):
        self.commit(index_DOT_html=RehearsalTests.PAGE)
        how = hackathon.tidy_start({"start": "true"})
        for exe, why in (("", "needs Chrome or Edge"), ("x", "write the pitch first")):
            with mock.patch.object(desktop, "browser", return_value=exe), self.assertRaisesRegex(coach.Trouble, why):
                asyncio.run(within(film.film(self.root, config.load(self.root), how, lambda text: None), 60))

    @unittest.skipUnless(BROWSER, "needs Chrome or Edge")
    def test_the_video(self):
        self.commit(index_DOT_html="<!doctype html><title>x</title><script>window.name = '{mine'</script><style>body{height:3000px}</style><input id=name aria-label=Name><button onclick=\"document.querySelector('ul').innerHTML+='<li>'+document.querySelector('#name').value\">Add</button><ul></ul>"
                    "<script>new MutationObserver(()=>fetch('/said-'+document.querySelector('li').textContent)).observe(document.querySelector('ul'),{childList:true})</script>")
        hackathon.update(self.root, kit=self.KIT)
        act = lambda do, on="", text="": {"do": do, "on": on, "text": text}
        self.replies(walk=[{"scenes": [{"acts": [act("open", "https://example.com/"), act("type", "#name", "flour"), act("click", "Add"), act("click", "No such button")]}, {"acts": [act("scroll", "down")]}]}])
        said, how = [], hackathon.tidy_start({"start": serving(self.tmp, self.port), "address": self.address})
        d = asyncio.run(within(film.film(self.root, config.load(self.root), how, said.append), 240))
        data = (film.place(self.root) / d["file"]).read_bytes()
        self.assertEqual((data[:4], b"webm" in data[:80], len(data)), (b"\x1aE\xdf\xa3", True, d["bytes"]))
        self.assertGreaterEqual(d["seconds"], 14)  # longer if what is shown takes longer than what is said
        self.assertTrue(any("No such button" in m for m in d["missed"]), d)
        self.assertFalse(any("flour" in m or "Add" in m for m in d["missed"]), d)
        self.assertEqual((d["sha"], len(self.git("worktree", "list").splitlines())), (self.git("rev-parse", "HEAD"), 1))
        silent(self, self.port)
        slides.keep(self.root, slides.tidy(self.DECK))
        pdf = slides.pdf(self.root, BROWSER)
        self.assertEqual((pdf[:5], len(re.findall(rb"/Type\s*/Page\b", pdf))), (b"%PDF-", 3))

    # ---- in the window and the terminal ----

    def test_in_the_window(self):
        self.commit(index_DOT_html=RehearsalTests.PAGE)
        dash = self.dashboard([])
        dash.at(self.root)
        me = dash.url
        for what in ("slides", "video", "pdf", "../event.json", ""):
            self.refused(404, me, "/api/made?what=" + what)
        d = self.do(me, op="save", event={"name": "X", "ends": time.time() + 9 * 3600, "prizes": "Best"})
        self.assertEqual((d["path"][0]["state"], d["pilot"]["on"], d["pilot"]["can"], d["fit"], d["asks"]), ("done", False, True, None, []))
        self.replies(fit=[self.FIT], deck=[self.DECK], grill=[{"points": 6, "good": "", "improve": "x", "example": "", "follow": ""}])
        hackathon.update(self.root, kit=self.KIT)
        self.do(me, op="fit")
        d = self.over(me)
        self.assertEqual(([c["prize"] for c in d["fit"]["chances"]], d["fit"]["now"], "Write one" in d["fit"]["goal"]), (["Best"], True, True))
        self.do(me, op="deck")
        d = self.over(me)
        self.assertEqual((len(d["deck"]["slides"]), d["deck"]["now"], d["looks"]), (3, True, ["light", "dark", "colour"]))
        self.assertEqual(self.do(me, op="keepdeck", deck={"look": "dark", "slides": [{"title": "Mine"}]})["deck"]["slides"][0]["title"], "Mine")
        self.refused(400, me, "/api/hackathon", body={"op": "keepdeck", "deck": {"slides": []}})
        self.assertIn(b"Mine", dash.booth.file("slides")[0])
        with mock.patch.object(desktop, "browser", return_value=""):
            self.refused(400, me, "/api/made?what=pdf")
        self.assertFalse(self.do(me, op="keep", kit={**self.KIT, "script": [{"seconds": 5, "say": "New"}]})["deck"]["now"])
        self.assertEqual([q["question"] for q in d["asks"]], ["New?"])
        self.refused(400, me, "/api/hackathon", body={"op": "grill", "question": "New?", "text": " "})
        self.do(me, op="grill", question="New?", text="Yes.", **{"as": "Judge"})
        d = self.over(me)
        self.assertEqual((d["grilled"][-1]["points"], d["asks"]), (6, []))
        film.place(self.root).mkdir(parents=True)
        (film.place(self.root) / "a.webm").write_bytes(b"a video")
        for file, there in (("a.webm", b"a video"), ("../../a.webm", b"a video"), ("b.webm", None)):
            hackathon.update(self.root, film={"file": file, "sha": "x", "said": "y"})
            made = dash.booth.file("video")
            self.assertEqual(made and made[0], there)
        self.assertFalse(self.call(me, "/api/hackathon")["film"]["now"])

    def test_showing_it_from_the_window(self):
        self.commit(index_DOT_html=RehearsalTests.PAGE)
        dash = self.dashboard([])
        dash.at(self.root)
        me, until = dash.url, time.time() + 90
        with mock.patch.object(desktop, "browser", return_value=""):
            self.do(me, op="start", start={"start": serving(self.tmp, self.port), "address": self.address})
            self.do(me, op="rehearse")
            self.assertTrue(self.over(me)["safe"]["now"])
            self.git("rm", "-q", "index.html")
            self.commit(other_DOT_txt="x")
            self.assertFalse(self.call(me, "/api/hackathon")["safe"]["now"])
            self.do(me, op="show", safe=True)
            while not (d := self.call(me, "/api/hackathon"))["online"]["url"] and time.time() < until:
                time.sleep(0.05)
            self.assertEqual((d["online"]["url"], d["online"]["what"], d["online"]["qr"], rehearse.get(self.address + "/index.html")[0]), (self.address, "show", None, 200))
            self.refused(400, me, "/api/hackathon", body={"op": "online"})  # it has the address
            self.do(me, op="offline")
            while self.call(me, "/api/hackathon")["online"] and time.time() < until:
                time.sleep(0.05)
        silent(self, self.port)

    def test_from_the_terminal(self):
        self.commit(index_DOT_html=RehearsalTests.PAGE)
        cli = lambda *a: CommandLineTests.run_cli(self, "hackathon", *a)
        code, out = cli("auto")
        self.assertEqual((code, "say first what the event asks for" in out), (1, True), out)
        code, out = cli("--name", "X", "--ends", "20h")
        self.assertEqual(code, 0, out)
        hackathon.save(self.root, {**hackathon.event(self.root), "prizes": "Best: the best"})
        code, out = cli()
        self.assertTrue(all(x in out for x in ("Say what the event asks for", "next", "Look at the prizes and the rules", "Hand it in", "slides, video, questions")), out)
        self.assertEqual(cli("slides")[0], 1)
        hackathon.update(self.root, kit=self.KIT)
        self.replies(fit=[self.FIT], deck=[self.DECK], plan=[plan(task("a", "SH: echo 1 > README.md"))])
        code, out = cli("prizes")
        self.assertEqual((code, "Best" in out, "Broken" in out or "A README" in out, "prizes --fix" in out), (0, True, True, True), out)
        code, out = cli("slides")
        self.assertEqual((code, "2. How" in out, "slides.html" in out), (0, True, True), out)
        code, out = cli("prizes", "--fix", "--yes", "--no-open")
        self.assertEqual((code, (self.root / "README.md").exists()), (0, True), out)
        code, out = cli("questions")
        self.assertEqual((code, "New?" in out), (0, True), out)  # nobody is there to answer, so it ends
        hackathon.update(self.root, rehearsed={"id": "r", "ok": True, "sha": "x", "steps": [], "shots": []})
        for do, why in (("video", "Chrome or Edge|doesn't serve any pages"), ("show", "nothing to open"), ("online", "doesn't serve any pages|cloudflared")):
            code, out = cli(do, "--start", "true", "--fix")
            self.assertEqual(code, 1)
            self.assertRegex(out, why)
        hackathon.update(self.root, film={"file": "a.webm", "seconds": 65, "missed": ["Part 1: couldn't click 'x'"], "sha": "old", "said": ""}, kit={**self.KIT, "script": [{"seconds": 9, "say": "New", "show": ""}]})
        code, out = cli("video")
        self.assertEqual((code, "1:05" in out, "has changed since" in out, "couldn't click" in out), (0, True, True, True), out)
        self.assertIn("The pitch has changed since", cli("slides")[1])

    start = CommandLineTests.start


def new_task_like():
    return {"id": "x", "agent": "sonnet", "revisions": 0, "handovers": 0, "sent": 0, "minutes": 0, "spans": [], "status": "done", "started": 1}


class MachineTests(LendTests):
    """More computers of the host's own."""
    # Only what is new here: the rest of LendTests runs in its own class.
    for _name in [n for n in vars(LendTests) if n.startswith("test_")]:
        locals()[_name] = None
    del _name

    def test_the_hosts_computers_share_the_work(self):
        orch, dash = self.shared("")
        self.replies(plan=[plan(*[task(f"t{n}", f"SH: sleep 0.5; echo {n} > {n}.txt") for n in range(6)])])
        orch.cfg.run["max_agents"] = 6
        lender, = self.lending(dash, Box=(["sonnet"], ""))
        for p in dash.share.guests.values():
            p.role, p.can = "machine", ["lend"]
        s = self.play(orch, [lender], dash)
        self.assertEqual(s["status"], "done", s["error"])
        self.assertEqual({t.get("on", "") for t in s["tasks"]}, {"", "Box"})
        self.assertGreater(s["cost"], 0)
        self.assertEqual(self.git("log", "--format=%an").splitlines().count("Dev"), 7)  # its work is the host's own

    @unittest.skipIf(system.WINDOWS, "the stand-in for ssh is a shell script")
    def test_a_computer_over_ssh(self):
        fake = self.tmp / "bin" / "ssh"
        fake.write_text(f"""#!{sys.executable}
import re, socket, subprocess, sys, threading
a = sys.argv; there, port = map(int, re.match(r"127.0.0.1:(\\d+):127.0.0.1:(\\d+)$", a[a.index("-R") + 1]).groups())
door = socket.create_server(("127.0.0.1", there))
def copy(x, y):
    try:
        while d := x.recv(65536): y.sendall(d)
    except OSError: pass
    try: y.shutdown(socket.SHUT_WR)
    except OSError: pass
def serve():
    while True:
        c, _ = door.accept(); s = socket.create_connection(("127.0.0.1", port))
        threading.Thread(target=copy, args=(c, s), daemon=True).start(); threading.Thread(target=copy, args=(s, c), daemon=True).start()
threading.Thread(target=serve, daemon=True).start()
open({str(self.tmp / 'ssh.log')!r}, "a").write(" ".join(a) + "\\n")
sys.exit(subprocess.run(["sh", "-c", a[-1].split("||")[1]]).returncode)
""")
        fake.chmod(0o755)
        (self.tmp / "bin" / "agentos").write_text(f"#!/bin/sh\nexec '{sys.executable}' -m agentos \"$@\"\n")
        (self.tmp / "bin" / "agentos").chmod(0o755)
        self.replies(plan=[plan(*[task(f"t{n}", f"SH: sleep 0.5; echo {n} > {n}.txt") for n in range(4)])])
        self.make(max_agents=4)
        orch = Orchestrator(self.root, config.load(self.root), self.store, auto_approve=True)
        dash = Dashboard(self.store, 0, lambda *a: None, host="Ana")
        self.addCleanup(dash.close)
        orch.helpers, said = dash.helpers, []
        dash.reach(["me@box.local"], said.append)
        for _ in range(300):
            if dash.helpers.summary():
                break
            time.sleep(0.05)
        self.assertIn("box.local", dash.helpers.summary(), said)
        self.assertNotIn(next(iter(dash.share.guests.values())).token, (self.tmp / "ssh.log").read_text())  # others there could read it
        dash.share.stop()
        self.assertTrue(dash.share.guests)  # it doesn't depend on sharing
        s = self.go(orch)
        self.assertEqual((s["status"], {t.get("on", "") for t in s["tasks"]}), ("done", {"", "box.local"}), s["error"])
        dash.close()
        self.assertTrue(all(p.poll() is not None for p in dash.machines.running.values()))

    def test_addresses(self):
        for good in ("me@box", "box", "me@10.0.0.2", "box.local"):
            self.assertTrue(machines.valid(good), good)
        for bad in ("-oProxyCommand=evil", "a b", "me@box;ls", "", "$(x)"):
            self.assertFalse(machines.valid(bad), bad)


# ---- the product itself: running, looked at, pointed at --------------------------------------------

def page(title, more="", head="<meta name=viewport content='width=device-width'>"):
    return f"<!doctype html><html><head><title>{title}</title>{head}</head><body><h1>{title}</h1><button>Go</button>{more}</body></html>"


def commit_files(self, **files_):
    """Commit these. Returns the name of the commit."""
    g.add_excludes(self.root)
    for name, text in files_.items():
        path = self.root / name.replace("__", "/").replace("_DOT_", ".")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    self.git("add", "-A")
    self.git("commit", "-qm", "x")
    return self.git("rev-parse", "HEAD")


def fetch(url, method="GET", body=None, **headers):
    """(status, headers in small letters, body), without following anything."""
    at = urllib.parse.urlsplit(url)
    c = http.client.HTTPConnection(at.hostname, at.port, timeout=20)
    try:
        c.request(method, (at.path or "/") + (f"?{at.query}" if at.query else ""), body, {k.replace("_", "-"): v for k, v in headers.items()})
        r = c.getresponse()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read()
    finally:
        c.close()


def glimpse(self, url, size="desk", pointing=False):
    """Instead of a browser (Eyes.look): goes by what a page says about itself, such as <!-- error: nope is not defined -->. Also takes what anything else on it can't load for an error."""
    none = {"title": "", "wide": 0, "fits": True, "blank": True, "status": 0, "errors": [], "hosts": [], "loaded": False, "over": "", "picture": b"", "small": b"", "map": []}
    try:
        status, _, body = fetch(url, Accept="text/html")
    except OSError:
        return {**none, "why": "net::ERR_CONNECTION_REFUSED"}
    text = body.decode("utf-8", "replace")
    says = lambda what: re.findall(rf"<!-- {what}: (.*?) -->", text)
    title, wide = (re.findall(r"<title>(.*?)</title>", text) or [""])[0], "<!-- wide -->" in text and size == "phone"
    return {**none, "why": "", "title": title, "status": status, "blank": "<!-- blank -->" in text, "errors": says("error"), "over": "".join(says("over")), "loaded": True, "wide": 510 if wide else 0,
            "picture": f"{title} on {size}".encode(), "small": f"{title}, small".encode(), "map": [{"kind": "heading", "words": title, "selector": "body > h1", "box": [8, 20, 300, 40]}] if pointing else []}


class RunningTests(Base):
    """What starts a project, and one command from its start to its end."""

    def files(self, **files):
        for name, text in files.items():
            path = self.root / name.replace("_DOT_", ".").replace("__", "/")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text if isinstance(text, str) else json.dumps(text))

    def test_where_the_first_page_is(self):
        self.assertIsNone(running.site(self.root))
        for bad in ("<div id=root></div><script type=module src=/src/main.tsx></script>", "<link href='%PUBLIC_URL%/x.css'>", "<app-root></app-root>", "{% extends 'base' %}"):
            self.files(index_DOT_html=bad)
            self.assertIsNone(running.site(self.root), bad)  # needs something that builds or serves it
        self.files(public__index_DOT_html=page("Hi", "<script type=module src=app.js></script>"))
        self.assertEqual(running.site(self.root), "public")
        self.files(index_DOT_html=page("Hi"))
        self.assertEqual(running.site(self.root), "")

    def test_a_guess_how_it_starts(self):
        guess = lambda: (running.guess(self.root) or {}).get("start")
        self.assertIsNone(guess())
        for scripts, start in (({"test": "vitest"}, None), ({"dev": ""}, None), ({"dev": "vite"}, "npm run dev -- --port $PORT"), ({"start": "node server.js"}, "npm run start"), ({"dev": "next dev", "start": "next start"}, "npm run dev"),
                               ({"dev": "concurrently 'vite' 'node api.js'"}, "npm run dev"), ({"dev": "node api.js & vite"}, "npm run dev")):
            self.files(package_DOT_json={"scripts": scripts})
            self.assertEqual(guess(), start, scripts)
        self.files(package_DOT_json={"scripts": {"dev": "astro dev"}}, pnpm_lock_DOT_yaml="")
        (self.root / "pnpm_lock.yaml").rename(self.root / "pnpm-lock.yaml")
        self.assertEqual(running.guess(self.root), {"setup": "pnpm install", "start": "pnpm run dev --port $PORT"})
        for broken in ("[]", "{", '{"scripts": []}', '{"scripts": {"dev": 3}}'):
            self.files(package_DOT_json=broken)
            self.assertIsNone(guess(), broken)
        self.files(frontend__package_DOT_json={"scripts": {"dev": "vite"}})
        self.assertEqual(running.guess(self.root), {"setup": "cd frontend && npm install", "start": "cd frontend && npm run dev -- --port $PORT"})
        shutil.rmtree(self.root / "frontend")
        python = "python" if shutil.which("python") or system.WINDOWS else "python3"
        for name, text, start in (("main.py", "from fastapi import FastAPI\napi = FastAPI(title='x')\n", "-m uvicorn main:api --port $PORT"), ("app.py", "from flask import Flask\napp = Flask(__name__)", "-m flask --app app run --port $PORT"),
                                  ("src/main.py", "import streamlit as st\n", "-m streamlit run src/main.py --server.port $PORT --server.headless true"), ("manage.py", "", "manage.py runserver $PORT")):
            (self.root / name).parent.mkdir(exist_ok=True)
            (self.root / name).write_text(text)
            self.assertEqual(running.guess(self.root), {"setup": "", "start": f"{python} {start}"}, name)
            (self.root / name).unlink()
        self.files(app_DOT_py="import gradio as gr\n", requirements_DOT_txt="gradio\n")
        self.assertEqual(running.guess(self.root), {"setup": f"{python} -m pip install -r requirements.txt", "start": f"GRADIO_SERVER_PORT=$PORT {python} app.py"})

    def test_ports_are_free_and_nobody_else_gets_them(self):
        first, block = 30000, running.BLOCK  # none of the tests that run at the same time are there
        a = next(a for a in range(first, first + 800, block) if all(running.unused(p) for p in range(a, a + 3 * block)))
        with mock.patch.multiple(running, FIRST=first, LAST=first + 900), mock.patch.object(running.secrets, "randbelow", lambda n: (a - first) // block):
            self.assertEqual([running.take_ports(), running.take_ports()], [a, a + block])
            running.give_back(a)
            with socket.create_server(("127.0.0.1", a + 3)):
                self.assertFalse(running.unused(a + 3))
                self.assertEqual(running.take_ports(), a + 2 * block)  # one of the ten is taken
        for port in (a + block, a + 2 * block):
            running.give_back(port)

    def go(self, cmd, then=None, wait=60, **more):
        """Start it, and have `then` look at it. Afterwards nothing of it may be left."""
        async def main():
            run = running.Running(cmd, self.root, **more)
            try:
                came = await run.start(wait)
                said = await asyncio.to_thread(then, run) if then and came else run.said()
                return came, run, run.at, sorted(run.more), run.over, said
            finally:
                ports = [p for p in (run.port, run.at and run.at[1], *run.more) if p]
                await run.stop()
                for port in ports:
                    silent(self, port)
                self.assertFalse({*ports} & running._given)
        return asyncio.run(within(main(), 90))

    def test_from_its_start_to_its_end(self):
        self.files(index_DOT_html=page("Hi"))
        came, run, at, more, over, text = self.go(serving(self.tmp, "$PORT"), lambda run: fetch(run.address)[2].decode())
        self.assertEqual((came, at[0], at[2], more, over), (True, "127.0.0.1", False, [], False))
        self.assertIn("<title>Hi</title>", text)

    def test_what_never_answers(self):
        (self.root / ".env").write_text("API_KEY=sk-verysecret12345\n")
        came, *_, over, said = self.go("cat .env; echo no such module; exit 3")
        self.assertEqual((came, over, said.split("\n")), (False, True, ["API_KEY=[hidden]", "no such module"]))
        came, *_, over, said = self.go("echo busy; sleep 60", wait=0.5)
        self.assertEqual((came, over), (False, False))

    def test_it_says_that_it_is_somewhere_else(self):
        other = free_port()
        self.files(index_DOT_html=page("Hi"), port=f"{other}\n")
        for says, stray in (("\\033[32mLocal:\\033[39m http://localhost:\\033[1m%s\\033[22m/", 600), ("Look at http://localhost:%s/", 0)):  # the first one is clear enough
            with mock.patch.object(running, "STRAY", stray):
                came, run, at, *_ = self.go(f"read -r P < port; printf '{says}\\n' $P; {serving(self.tmp, '$P')}")
            self.assertEqual((came, at, run.named), (True, ("127.0.0.1", other, False), []), says)

    def test_when_an_address_that_it_prints_counts(self):
        """As soon as there is a page at one that it calls its own, if nothing better comes up within a second. Any other one can be anyone's."""
        its, other, page_, api = "  \u279c  Local:   http://localhost:5173/", "API: http://localhost:5173", (200, True), (404, False)
        for out, steps, ports in ((its, [(0.5, {5173: page_}), (1.4, {5173: page_}), (1.6, {5173: page_})], [0, 0, 5173]), (its, [(0.5, {5173: page_}), (0.9, {5173: page_, 31000: page_})], [0, 31000]),
                                  (its, [(0.5, {5173: api}), (3, {5173: api}), (6.1, {5173: api}), (12.2, {5173: api})], [0, 0, 0, 5173]), (its, [(0.5, {31000: api}), (0.6, {31000: api, 5173: page_})], [0, 5173]),
                                  (its, [(0.5, {5173: api}), (3, {5173: page_}), (3.9, {5173: page_}), (4.1, {5173: page_})], [0, 0, 0, 5173]), (other, [(0.5, {5173: page_}), (5.9, {5173: page_}), (6.1, {5173: page_})], [0, 0, 5173])):
            run, got = running.Running("npm run dev", self.root), []
            run.port, run.out = 31000, [out]
            for now, up in steps:
                with (mock.patch.object(running, "listening", lambda port, wait=1: "127.0.0.1" if port in up else ""), mock.patch.object(running, "visit", lambda host, port, tls: up[port]),
                      mock.patch.object(running.time, "time", return_value=now)):
                    got.append((run._find() or ("", 0))[1])
            self.assertEqual(got, ports, (out, steps))
        for line, port in {"   - Local:        http://localhost:3000": 3000, "\u2503 Local    http://localhost:4321/": 4321, "  Local URL: http://localhost:8501": 8501, "<i> Loopback: http://localhost:8080/, http://[::1]:8080/": 8080,
                           " * Running on http://127.0.0.1:5000": 5000, "INFO:     Uvicorn running on http://127.0.0.1:8000 (Press CTRL+C to quit)": 8000, "* Running on local URL:  http://127.0.0.1:7860": 7860,
                           "Server listening at: http://localhost:4000": 4000, "Starting development server at http://127.0.0.1:8000/": 8000, "API: http://localhost:4000": 0, "Starting proxy to http://localhost:8000": 0,
                           "Studio is up on http://localhost:5555": 0, "waiting for http://localhost:3001": 0, "started\nsee it at http://localhost:1234": 0, "Running on http://192.168.0.7:3000": 0}.items():
            run.out = line.splitlines()
            self.assertEqual(run.printed(own=True), [(port, False)] if port else [], line)

    def test_a_port_in_the_command(self):
        """Who logs in with another service needs the same address every time, and not every tool says where it is."""
        self.files(index_DOT_html=page("Hi"))
        other = free_port()
        with mock.patch.object(running, "STRAY", 0):
            came, run, at, *_ = self.go(serving(self.tmp, other))
        self.assertEqual((came, at), (True, ("127.0.0.1", other, False)))
        at = self.go(serving(self.tmp, other), apart=True)[2]  # what runs next to that one is somewhere else
        self.assertEqual((at[1] != other, at[1] % running.BLOCK), (True, running.BLOCK - 1))

    def test_which_ports_a_command_names(self):
        """Not every number is one, and what it connects to has to stay as it is."""
        for cmd, there in {"npm run dev -- --port 3000": "npm run dev -- --port 31009", "next dev -p3000": "next dev -p31009", "PORT=3000 npm start": "PORT=31009 npm start", "npx cross-env VITE_PORT=3000 vite": "npx cross-env VITE_PORT=31009 vite",
                           "python -m http.server 8000": "python -m http.server 31009", "python manage.py runserver 0.0.0.0:8000": "python manage.py runserver 0.0.0.0:31009", "gunicorn -b :8000 app:app": "gunicorn -b :31009 app:app",
                           "hypercorn -b '[::]:8000' x:y": "hypercorn -b '[::]:31009' x:y", "streamlit run a.py --server.port=8501": "streamlit run a.py --server.port=31009", "node 'server.js' 3000": "node 'server.js' 31009", "npx serve -l 3000 dist": "npx serve -l 31009 dist",
                           "docker run -p 127.0.0.1:3000:8080 x": "docker run -p 127.0.0.1:31009:8080 x", "vite --port 3000 & node api.js --port 4000 --web 3000 --old-port=3000": "vite --port 31009 & node api.js --port 31008 --web 3000 --old-port=31009",
                           "API_URL=http://localhost:4000 DATABASE_URL=postgres://me:12345@localhost:5432/app vite --port \"5173\"": "API_URL=http://localhost:4000 DATABASE_URL=postgres://me:12345@localhost:5432/app vite --port \"31009\""}.items():
            self.assertEqual(running.moved(cmd, 31009), there)
        for cmd in ("npm run dev -- --port $PORT", "DB_PORT=5432 PGPORT=5433 npm start", "node --max-old-space-size=4096 a.js --redis-port 6379 --db-port=5432", "REDIS=redis://127.0.0.1:6379 npm start", "npx serve@1.10234 99999 v2.2024.1", "make run3000x", "sleep 2024", "x --port 123456", "x --port 80"):
            self.assertEqual(running.moved(cmd, 31009), cmd)

    def test_what_is_in_the_way(self):
        """A port that is in use says nothing about the product. Every tool has its own words for it, and some just take the next one."""
        run = running.Running("npm start -- --port 3000", self.root)
        run.named = [3000]
        for said, port in (("Error: listen EADDRINUSE: address already in use :::4000", 4000), ("OSError: [Errno 98] Address already in use", 3000), ("Address already in use\nPort 5000 is in use by another program. Either identify and stop that program.", 5000),
                           ("ERROR:    [Errno 10048] error while attempting to bind on address ('127.0.0.1', 8000): only one usage of each socket address (protocol/network address/port) is normally permitted", 8000), ("Error: That port is already in use.", 3000),
                           ("2027/01/01 08:12:01 listen tcp :8080: bind: address already in use", 8080), ("Web server failed to start. Port 8081 was already in use.", 8081), ("Error: Port 5173 is already in use", 5173), ("Failed to listen on localhost:8002 (reason: Address already in use)", 8002)):
            run.out = ["> dev", *said.splitlines()]
            self.assertEqual(run.blocked(), (f"something else on this computer already uses port {port}", False), said)
        for said in ("", "Port 5173 is in use, trying another one...", " \u26a0 Port 3000 is in use by process 123, using available port 3001 instead.", "ready on port 3000", "Error: no DATABASE_URL"):
            run.out = said.splitlines()
            self.assertEqual(run.blocked(), ("", False), said)

    @unittest.skipIf(system.WINDOWS, "there, nothing can be asked to end")
    def test_it_may_tidy_up_before_it_ends(self):
        """A dev server that couldn't leaves a note behind, and the next one in the same folder is refused."""
        self.files(tidy_DOT_py="import os, signal, sys, time\ndef end(*_):\n    time.sleep(0.6)\n    os.remove('note')\n    raise SystemExit\nsignal.signal(signal.SIGTERM, end)\nopen('note', 'x').close()\nprint('up', flush=True)\ntime.sleep(60)\n")
        tidy, out = f"'{sys.executable}' tidy.py", []

        async def stopped():
            job = asyncio.create_task(adapters._spawn(["sh", "-c", f"( {tidy}\n) 2>&1"], self.root, None, out.append, 60))
            while "up" not in out:
                await asyncio.sleep(0.02)
            out.clear()
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)
        for _ in range(2):
            asyncio.run(within(stopped(), 30))
            self.assertFalse((self.root / "note").exists())
        for log in ("first", "second"):  # an agent has started one, and left it running
            ok, tail = asyncio.run(within(run_shell(f"{tidy} > {log} 2>&1 & while ! grep -qs . {log}; do sleep 0.05; done; cat {log}", self.root), 30))
            self.assertEqual((ok, tail.strip(), (self.root / "note").exists()), (True, "up", False))
        self.files(deaf_DOT_py="import signal, time\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\nprint('up', flush=True)\ntime.sleep(60)\n")
        ok, pid = asyncio.run(within(run_shell(f"'{sys.executable}' deaf.py > log 2>&1 & while ! grep -qs up log; do sleep 0.05; done; echo $$", self.root), 30))
        self.assertFalse(system._alive(int(pid)))  # one that won't has to

    def servers(self, late=False):
        """A page and two servers that only have answers for programs: one with the port it was given, one with a port of its own. If they're `late`, they come up once `go` is there."""
        self.files(web__index_DOT_html=page("Hi"))
        (self.tmp / "api.py").write_text("import http.server, os, pathlib, socketserver, time\nclass Api(http.server.BaseHTTPRequestHandler):\n    def do_GET(self):\n        self.send_response(404)\n        self.send_header('Content-Type', 'application/json')\n"
                                         "        self.end_headers()\n        self.wfile.write(b'{}')\n    def log_message(self, *a): pass\nwhile 'LATE' in os.environ and not pathlib.Path('go').exists():\n    time.sleep(0.05)\n"
                                         "socketserver.ThreadingTCPServer.allow_reuse_address = os.name != 'nt'\nport = int(os.environ.get('OWN') or os.environ['PORT'])\napi = socketserver.ThreadingTCPServer(('127.0.0.1', port), Api)\n"
                                         "print(f'api: http://localhost:{port}', flush=True)\napi.serve_forever()\n")
        api, pages, own = f'"{Path(sys.executable).as_posix()}" "{(self.tmp / "api.py").as_posix()}"', free_port(), free_port()
        return f'{"export LATE=1; " if late else ""}{api} & OWN={own} {api} & cd web; echo "web: http://127.0.0.1:{pages}"; {serving(self.tmp, pages)}', pages, own

    def test_pages_count_more_than_an_api(self):
        cmd, pages, _ = self.servers()
        with mock.patch.object(running, "STRAY", 1):
            came, run, at, *_ = self.go(cmd)
        self.assertEqual((came, at[1]), (True, pages))

    def test_an_api_that_takes_longer_than_the_pages(self):
        """The pages can ask it as soon as it's there, also if only it knows where that is."""
        cmd, pages, own = self.servers(late=True)
        seen = front.Front()
        self.addCleanup(seen.close)

        def then(run):
            seen.show(to=run.at, its=run.address, near=run.near)
            ask = lambda port: fetch(f"{seen.url}/__agentos/to/{port}/x")[0]
            before = [run.port in run.near(), own in run.near(), own in run.holds(), ask(run.port)]
            (self.root / "go").touch()
            end = time.time() + 60
            while not (own in run.holds() and ask(run.port) == ask(own) == 404):
                self.assertLess(time.time(), end, (run.near(), run.holds(), run.said()))
                time.sleep(0.05)
            return before, running.ours(own)
        with mock.patch.object(running, "STRAY", 1):
            came, run, at, more, over, (before, ours) = self.go(cmd, then)
        self.assertEqual((came, at[1], before, ours, more), (True, pages, [True, False, False, 502], True, [own]))
        self.assertFalse(running.ours(own))

    def test_in_a_container(self):
        seen = {}

        class Box:
            exe, run_id = "docker", "r1"

            def argv(self, cmd, wt, name, env, ports):
                seen.update(cmd=cmd, name=name, env=env, ports=[*ports])
                return [sys.executable, "-c", "print('no such image')"]

            def _quietly(self, *args):
                seen["after"] = args
        came, run, *_, said = self.go("npm start", box=Box())
        self.assertEqual((came, said, len(seen["ports"]), seen["ports"][0]), (False, "no such image", running.BLOCK, int(seen["env"]["PORT"])))
        self.assertEqual((seen["env"]["HOST"], seen["after"]), ("0.0.0.0", ("rm", "-f", seen["name"])))
        self.assertTrue(seen["cmd"].endswith("& fi\nnpm start"))

    def test_a_container_only_has_the_ports_it_was_given(self):
        """At any other port that it names, there is something else of this computer, and that is none of its business."""
        self.files(index_DOT_html=page("Hi"))
        host = http.server.ThreadingHTTPServer(("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler)
        threading.Thread(target=host.serve_forever, daemon=True).start()
        self.addCleanup(host.server_close)
        self.addCleanup(host.shutdown)

        class Box:
            exe, run_id = "docker", "r1"

            def argv(self, cmd, wt, name, env, ports):
                return [*system.shell(), cmd.split("& fi\n")[1]]

            def _quietly(self, *args):
                pass
        says = f"echo web: http://localhost:{host.server_address[1]}/"
        with mock.patch.object(running, "STRAY", 0), mock.patch.object(http.server.SimpleHTTPRequestHandler, "log_message"):
            came, run, at, near, *_ = self.go(f"{says}; {serving(self.tmp, '$PORT')}", box=Box())
            self.assertEqual((came, at[1] in range(running.FIRST, running.LAST), near), (True, True, []))
            self.assertFalse(self.go(f"{says}; sleep 60", wait=3, box=Box())[0])

    @unittest.skipUnless(NODE and sys.platform == "linux", "needs Node, and a system like in the containers")
    def test_a_container_lets_in_what_only_listens_inside(self):
        ip = next((x for x in subprocess.run(["hostname", "-I"], capture_output=True, text=True).stdout.split() if ":" not in x), "")
        if not ip:
            self.skipTest("this computer has no address of its own")
        self.files(index_DOT_html=page("Hi"))
        inside, outside = running.take_ports(), running.take_ports()
        env = {**os.environ, "PATH": f"{os.environ['PATH']}:{Path(NODE).parent}"}
        jobs = [subprocess.Popen(["sh", "-c", f"{running.PASS_ON} {inside} {outside} & fi; {serving(self.tmp, inside)}"], cwd=self.root, env=env, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)]
        try:
            until = time.time() + 30
            while time.time() < until:
                try:
                    status, _, body = fetch(f"http://{ip}:{inside}/")
                    break
                except OSError:
                    time.sleep(0.05)
            self.assertEqual((status, b"<title>Hi</title>" in body), (200, True))
        finally:
            for job in jobs:
                os.killpg(job.pid, signal.SIGKILL)
                job.wait()
            running.give_back(inside)
            running.give_back(outside)


class FrontTests(Base):
    """What stands between the product and the window that shows it."""

    def setUp(self):
        super().setUp()
        self.front = front.Front("http://127.0.0.1:7777")
        self.addCleanup(self.front.close)
        self.folder = self.tmp / "site"
        self.folder.mkdir()

    def get(self, path="/", method="GET", body=None, page=True, **headers):
        return fetch(self.front.url + path, method, body, **({"Sec_Fetch_Dest": "iframe"} if page else {}), **headers)

    def test_our_script_comes_first_and_nothing_gets_lost(self):
        tag = b"<script>1</script>"
        for text, at in ((b"<!doctype html><html><head><title>x</title>", "<head>"), (b"<HTML><HEAD lang='a'><script>0</script>", "<HEAD lang='a'>"), (b"<!-- <head> is next --><html lang=en><body>x", None), (b"<!doctype html><p>x", "<!doctype html>"),
                         (b"<title>x</title>", ""), (b"x", ""), (b"", ""), (b"<!doctype html>\n<html>\n" + b" " * 70000 + b"<body>", "<html>")):
            whole = front.Adder(tag).feed(text, last=True)
            self.assertEqual(whole.replace(tag, b""), text)
            if at is not None:
                self.assertTrue(whole.startswith(at.encode() + tag) or at.encode() + tag in whole, whole[:80])
            bit = front.Adder(tag)
            self.assertEqual(b"".join([*(bit.feed(text[i:i + 1]) for i in range(len(text))), bit.feed(b"", last=True)]).replace(tag, b""), text)  # however it comes in
        for piece, added in ((b"<li>one</li>", False), (b"  <!doctype html><html><head></head>", True), (b"<!-- hi --><html><head></head>", True), (b"{}", False)):  # asked for by a script: only if it's a whole page
            self.assertEqual(tag in front.Adder(tag, sure=False).feed(piece, last=True), added, piece)

    def test_a_folder(self):
        (self.folder / "sub").mkdir()
        for name, text in (("index.html", page("Hi")), ("about.html", page("About")), ("sub/index.html", page("Sub")), ("style.css", "h1{}"), (".env", "KEY=1"), ("clip.mp4", "0123456789"), ("piece.html", "<li>one</li>")):
            (self.folder / name).write_text(text)
        (self.folder / ".git").mkdir()
        (self.folder / ".git" / "config").write_text("x")
        self.front.show(folder=self.folder)
        status, head, body = self.get()
        self.assertEqual((status, head["content-type"], head["cache-control"]), (200, "text/html; charset=utf-8", "no-store"))
        self.assertIn(f'<head><script src="/__agentos/page.js" data-own="http://127.0.0.1:7777" data-n="1" data-near=""></script>'.encode(), body)
        self.assertEqual([self.get(p)[0] for p in ("/about", "/about.html", "/sub/", "/style.css?v=2", "/nothing")], [200, 200, 200, 200, 404])
        self.assertEqual((self.get("/sub?a=1")[0], self.get("/sub?a=1")[1]["location"]), (301, "/sub/?a=1"))
        self.assertEqual(self.get("/style.css")[1]["content-type"], "text/css; charset=utf-8")
        self.assertEqual(self.get("/piece.html", page=False)[2], b"<li>one</li>")  # something in a page asks for it
        for bad in ("/.env", "/.git/config", "/%2e%2e/repo", "/..%2f..%2fetc", "/sub/%2e%2e/.env", "/..%5cfake", "/%00", "/c:/x", "//etc/passwd"):
            self.assertEqual(self.get(bad)[0], 404, bad)
        if not system.WINDOWS:
            (self.folder / "way-out").symlink_to(self.tmp / "gitconfig")
            (self.folder / "home.txt").symlink_to(self.folder / ".env")
            self.assertEqual([self.get(p)[0] for p in ("/way-out", "/home.txt")], [404, 404])
        self.assertEqual((self.get(method="POST", body=b"x")[0], self.get(method="HEAD")[2]), (405, b""))
        (self.folder / "404.html").write_text(page("Lost"))
        status, _, body = self.get("/nothing")
        self.assertEqual((status, b"<title>Lost</title>" in body, self.get("/nothing.js", page=False)[2]), (404, True, b"There is no /nothing.js"))

    def test_a_page_that_our_script_cannot_be_put_into(self):
        """Then the window doesn't wait for it to say something."""
        def seen(*paths):
            out = []
            for path in paths:
                self.get(path, page=not path.endswith("?"))
                out.append(self.front.plain)
            return out
        for name in ("index.html", "notes.txt"):
            (self.folder / name).write_text(page("Hi"))
        self.front.show(folder=self.folder)
        self.assertEqual(seen("/", "/notes.txt?", "/notes.txt", "/?", "/"), [False, False, True, True, False])
        port = self.product(index=(200, {"Content_Type": "text/html"}, page("Hi").encode()), data=(200, {"Content_Type": "application/json"}, b"[1]"))
        self.front.show(to=("127.0.0.1", port, False), its=f"http://localhost:{port}")
        self.assertEqual(seen("/", "/data?", "/data", "/?", "/"), [False, False, True, True, False])

    def test_parts_of_a_file(self):
        (self.folder / "clip.mp4").write_text("0123456789")
        self.front.show(folder=self.folder)
        for asked, status, got, where in (("bytes=2-4", 206, b"234", "bytes 2-4/10"), ("bytes=7-", 206, b"789", "bytes 7-9/10"), ("bytes=-3", 206, b"789", "bytes 7-9/10"), ("bytes=5-999", 206, b"56789", "bytes 5-9/10"), ("bytes=-999", 200, b"0123456789", None),
                                          ("bytes=10-", 416, b"", "bytes */10"), ("bytes=0-1,4-5", 200, b"0123456789", None), ("lines=1-2", 200, b"0123456789", None)):
            code, head, body = self.get("/clip.mp4", Range=asked)
            self.assertEqual((code, body, head.get("content-range")), (status, got, where), asked)

    def test_only_this_computer_and_only_our_window(self):
        (self.folder / "index.html").write_text(page("Hi"))
        self.front.show(folder=self.folder)
        for host, code in (("evil.example", 403), (f"evil.example:{self.front.port}", 403), ("127.0.0.1", 403), (f"localhost:{self.front.port}", 200), (f"LOCALHOST:{self.front.port}", 200)):
            self.assertEqual(self.get(Host=host)[0], code, host)
        self.assertEqual(self.get()[1]["content-security-policy"], "frame-ancestors 'self' http://127.0.0.1:* http://localhost:*")

    def test_while_a_new_version_is_put_in_place(self):
        self.assertEqual(self.front.n, 0)
        self.front.nothing("There is nothing to see yet.")
        status, _, body = self.get()
        self.assertEqual((status, b"There is nothing to see yet." in body), (503, True))
        (self.folder / "index.html").write_text(page("New"))
        self.front.hold("One moment")
        now = lambda: json.loads(self.get("/__agentos/now")[2])
        self.assertEqual(now(), {"n": 0, "ready": False, "style": False, "hot": False})
        with ThreadPoolExecutor(1) as pool:
            waits = pool.submit(self.get)
            time.sleep(0.1)
            self.assertFalse(waits.done())
            self.front.show(folder=self.folder, style=True)
            self.assertIn(b"<title>New</title>", waits.result(20)[2])  # nobody saw it fail
        self.assertEqual(now(), {"n": 1, "ready": True, "style": True, "hot": False})
        self.front.hold("It takes longer")
        with mock.patch.object(front, "HOLD", 0.05):
            status, _, body = self.get()
            self.assertEqual((status, b"It takes longer" in body, b'http-equiv="refresh"' in body), (503, True, True))

    def product(self, **answers):
        """A server with these answers: {path: (status, headers, body or pieces)}. Returns its port. What it was asked ends up in self.asked."""
        self.asked, test = [], self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_GET(self):
                sent = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                test.asked.append((self.command, self.path, {k.lower(): v for k, v in self.headers.items()}, sent))
                status, head, body = answers.get(self.path.strip("/").split("?")[0] or "index", (404, {}, b"none"))
                self.send_response(status)
                for k, v in head.items():
                    self.send_header(k.replace("_", "-"), v)
                if isinstance(body, bytes):
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    if self.command != "HEAD":
                        self.wfile.write(body)
                    return
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                for part in body():
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(part), part))
                self.wfile.write(b"0\r\n\r\n")
            do_POST = do_HEAD = do_PUT = do_GET
        server = front.Server(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_port

    def test_passed_on_to_a_command(self):
        html_ = {"Content_Type": "text/html"}
        port = self.product(index=(200, {**html_, "Content_Security_Policy": "default-src 'none'", "X_Frame_Options": "DENY", "ETag": "a"}, page("Real").encode()), zip=(200, {**html_, "Content_Encoding": "gzip"}, gzip.compress(page("Zipped").encode())),
                            data=(200, {"Content_Type": "application/json", "ETag": "b"}, b'{"a": 1}'), login=(302, {"Location": "http://localhost:PORT/home?x=1", "Set_Cookie": "a=b; Domain=localhost; Path=/; HttpOnly"}, b""), away=(302, {"Location": "https://accounts.example/login"}, b""))
        its = f"http://localhost:{port}"
        self.front.show(to=("127.0.0.1", port, False), its=its)
        status, head, body = self.get()
        self.assertEqual((status, body.count(b"/__agentos/page.js"), b"<title>Real</title>" in body), (200, 1, True))
        self.assertEqual(({"x-frame-options", "etag"} & head.keys(), head["content-security-policy"]), (set(), "frame-ancestors 'self' http://127.0.0.1:* http://localhost:*"))  # or our window couldn't show it
        self.assertEqual(self.asked[-1][2]["host"], f"localhost:{port}")
        self.assertIn(b"<title>Zipped</title>", self.get("/zip")[2])
        status, head, body = self.get("/data", page=False, Origin=self.front.url, Referer=self.front.url + "/x")
        self.assertEqual((status, body, head["etag"]), (200, b'{"a": 1}', "b"))  # not touched
        self.assertEqual((self.asked[-1][2]["origin"], self.asked[-1][2]["referer"]), (its, its + "/x"))
        status, head, _ = self.get("/login")
        self.assertEqual(head["set-cookie"], "a=b; Path=/; HttpOnly")
        self.assertEqual(self.get("/away")[1]["location"], "https://accounts.example/login")
        sent = b"y" * 300_000
        self.assertEqual(self.get("/data", "POST", sent, page=False)[0], 200)
        self.assertEqual((self.asked[-1][0], self.asked[-1][3] == sent), ("POST", True))
        self.assertEqual((self.get("/data", "HEAD", page=False)[2], self.get("/nothing")[0]), (b"", 404))
        with mock.patch.object(front, "MOST", 10):
            self.assertEqual(self.get("/data", "POST", b"z" * 11, page=False)[0], 413)

    def test_an_address_in_an_answer_is_ours(self):
        port = free_port()
        for given, ours in ((f"http://localhost:{port}/home", "{at}/home"), (f"http://127.0.0.1:{port}", "{at}"), (f"http://localhost:{port}0/x", f"http://localhost:{port}0/x"), ("/home", "/home"), ("//evil.example/x", "//evil.example/x"), ("home", "home")):
            its = f"http://localhost:{port}"
            real = self.product(index=(302, {"Location": given}, b""))
            self.front.show(to=("127.0.0.1", real, False), its=its)
            self.assertEqual(self.get()[1]["location"], ours.format(at=self.front.url), given)

    def test_what_is_streamed_comes_as_it_is_made(self):
        more = threading.Event()

        def parts():
            yield b"data: 1\n\n"
            more.wait(20)
            yield b"data: 2\n\n"
        port = self.product(events=(200, {"Content_Type": "text/event-stream"}, parts))
        self.front.show(to=("127.0.0.1", port, False), its=f"http://localhost:{port}")
        c = http.client.HTTPConnection("127.0.0.1", self.front.port, timeout=20)
        c.request("GET", "/events")
        r = c.getresponse()
        self.assertEqual(r.read1(100), b"data: 1\n\n")  # before the rest is there
        more.set()
        self.assertEqual(r.read(), b"data: 2\n\n")
        c.close()

    def test_other_parts_of_the_product(self):
        """A page that asks an API at a port of its own: the answer has to let our address in, and nothing else may be reached that way."""
        pages = self.product(index=(200, {"Content_Type": "text/html"}, page("Pages").encode()))
        api = self.product(data=(200, {"Access_Control_Allow_Origin": f"http://localhost:{pages}", "Content_Type": "application/json"}, b"[1]"))
        stranger = self.product(data=(200, {}, b"secret"))
        its, gone = f"http://localhost:{pages}", free_port()
        self.front.show(to=("127.0.0.1", pages, False), its=its, near=lambda: (api, gone))
        self.assertIn(f'data-near="{pages},{api},{gone}"'.encode(), self.get()[2])
        status, head, body = self.get(f"/__agentos/to/{api}/data?x=1", page=False, Origin=self.front.url)
        self.assertEqual((status, body, head["access-control-allow-origin"]), (200, b"[1]", self.front.url))
        self.assertEqual([self.get(f"/__agentos/to/{p}/data", page=False)[0] for p in (stranger, gone, "x", "")], [404, 502, 404, 404])

    def test_a_line_that_stays_open(self):
        """WebSockets: how dev servers put changes into the page."""
        with socket.create_server(("127.0.0.1", 0)) as listener:
            listener.settimeout(20)
            port = listener.getsockname()[1]
            self.front.show(to=("127.0.0.1", port, False), its=f"http://localhost:{port}")
            with socket.create_connection(("127.0.0.1", self.front.port), 20) as here:
                here.sendall(f"GET /hmr?token=1 HTTP/1.1\r\nHost: 127.0.0.1:{self.front.port}\r\nOrigin: {self.front.url}\r\nConnection: Upgrade\r\nUpgrade: websocket\r\nSec-WebSocket-Key: abc\r\n\r\n".encode())
                there, _ = listener.accept()
                there.settimeout(20)
                asked = there.recv(4000).decode()
                self.assertTrue(asked.startswith("GET /hmr?token=1 HTTP/1.1\r\n"), asked)
                for line in (f"Host: localhost:{port}", f"Origin: http://localhost:{port}", "Upgrade: websocket", "Sec-WebSocket-Key: abc"):
                    self.assertIn(line + "\r\n", asked)
                there.sendall(b"HTTP/1.1 101 Switching Protocols\r\n\r\nhello")
                got = b""
                while b"hello" not in got:
                    got += here.recv(4000)
                here.sendall(b"hi there")
                self.assertEqual(there.recv(100), b"hi there")
                there.close()
                self.assertEqual(here.recv(100), b"")  # one leaves, and the other notices

    def test_when_the_product_is_gone(self):
        port = free_port()
        self.front.show(to=("127.0.0.1", port, False), its=f"http://localhost:{port}")
        status, _, body = self.get()
        self.assertEqual((status, "The product doesn't answer" in html.unescape(body.decode()), b"/__agentos/page.js" in body), (502, True, True))
        self.assertEqual(self.get("/data", page=False)[0], 502)

    def test_the_same_address_again(self):
        """What a product stores in the browser belongs to its address, so it keeps that if it can."""
        port = free_port()
        a = front.Front("", port)
        b = front.Front("", port)
        self.assertEqual((a.port, b.port != port), (port, True))
        a.close()
        b.close()
        c = front.Front("", port)
        self.assertEqual(c.port, port)
        c.close()


class PlaceTests(Base):
    """A checkout of its own in which the product runs, and who says what starts it."""
    commit = commit_files

    def setUp(self):
        super().setUp()
        self.wt = self.tmp / "live" / "main"
        self.place = place.Place(self.root, self.wt, self.tmp / "notes")

    def test_what_starts_it(self):
        how = lambda **project: place.how(self.root, {**config.load(self.root).project, **project}, self.root)
        ok = lambda start, setup="", ok=True: {"start": start, "setup": setup, "ok": ok}
        self.assertEqual(how(), ok(""))  # its files are all there is to it
        (self.root / "package.json").write_text('{"scripts": {"dev": "next dev"}}')
        self.assertEqual(how(), ok("npm run dev", "npm install", False))  # only a guess, so someone has to agree
        hackathon.update(self.root, start={"start": "make demo", "setup": "make", "address": "http://localhost:3000", "ok": False})
        self.assertEqual(how(), ok("make demo", "make", False))  # a model has found that out
        (self.root / "index.html").write_text(page("Hi"))
        self.assertEqual(how(), ok(""))
        hackathon.update(self.root, start={"start": "make demo", "setup": "make", "address": "http://localhost:3000", "ok": True})
        self.assertEqual(how(), ok("make demo", "make"))
        place.agreed(self.root, {"start": "", "setup": "x"})  # a plan that doesn't say
        self.assertEqual(how(), ok("make demo", "make"))
        place.agreed(self.root, {"start": "npm run dev", "setup": "npm ci"})
        self.assertEqual(how(), ok("npm run dev", "npm ci"))
        place.know(self.root, start="", setup="", t=time.time())
        self.assertEqual(how(), ok(""))  # the host said that no command is needed
        self.assertEqual(how(start="bin/up", setup="bin/setup"), ok("bin/up", "bin/setup"))  # the settings count most
        for damaged in ("{", "[]", "3"):
            (self.root / ".agentos" / "product.json").write_text(damaged)
            self.assertEqual(place.known(self.root), {})

    def test_one_version_after_the_other(self):
        a = self.commit(index_DOT_html=page("One"), style_DOT_css="h1{}", _DOT_gitignore=".env\nmade/\n")
        (self.root / ".env").write_text("KEY=1")
        (self.root / "style.css").write_text("not committed")
        self.assertIsNone(self.place.put(a, [".env", "style.css", "nothing"]))
        self.assertEqual(((self.wt / ".env").read_text(), (self.wt / "style.css").read_text(), (self.wt / "nothing").exists()), ("KEY=1", "h1{}", False))
        (self.wt / "made").mkdir()
        (self.wt / "made" / "x").write_text("installed")
        (self.wt / "index.html").write_text("changed by a build")
        self.git("checkout", "-q", "style.css")
        b = self.commit(index_DOT_html=page("Two"), more__new_DOT_js="1")
        self.assertEqual(sorted(self.place.put(b)), ["index.html", "more/new.js"])
        self.assertEqual(((self.wt / "index.html").read_text(), (self.wt / "made" / "x").exists()), (page("Two"), True))
        self.assertEqual((self.place.put(b), self.place.put(a) and (self.wt / "more" / "new.js").exists()), ([], False))
        (self.wt / ".git").unlink()  # it's hidden on Windows, where nobody can overwrite a hidden file
        (self.wt / ".git").write_text("gitdir: /nowhere")  # the folder is damaged
        self.assertIsNone(self.place.put(b))
        self.assertEqual((self.wt / "index.html").read_text(), page("Two"))
        self.place.gone()
        self.assertEqual((self.wt.exists(), len(self.git("worktree", "list").splitlines()), self.git("status", "--porcelain")), (False, 1, ""))

    def serve(self, start="", setup="", box=None, then=None, **more):
        async def main():
            shown = front.Front()
            try:
                why = await self.place.serve({"start": start, "setup": setup, "ok": True}, shown, box or sandbox.Sandbox({**SandboxTests.settings, "containers": "off"}, "r"), **more)
                return why, await asyncio.to_thread(fetch, shown.url + "/") if not why else None
            finally:
                await self.place.stop()
                shown.close()
        return asyncio.run(within(main(), 60))

    def test_served_by_its_files_or_by_a_command(self):
        count, up = self.tmp / "count", serving(self.tmp, "$PORT")
        self.place.put(self.commit(a_DOT_txt="1", package_DOT_json="{}"))
        self.assertEqual(self.serve()[0], "There is nothing in it yet that opens in a browser.")
        self.place.put(self.commit(web__index_DOT_html=page("Hi")))
        self.assertIn(b"<title>Hi</title>", self.serve()[1][2])
        setup = f"echo x >> '{count.as_posix()}'"
        for _ in range(2):
            self.assertEqual(self.serve(f"cd web && {up}", setup)[1][0], 200)
        self.assertEqual(count.read_text().split(), ["x"])  # once is enough
        self.place.put(self.commit(package_DOT_json='{"name": "x"}'))
        self.serve(f"cd web && {up}", setup)
        self.assertEqual(count.read_text().split(), ["x", "x"])  # what it needs has changed
        self.serve(f"cd web && {up}", setup, ready=True)
        self.assertEqual(count.read_text().split(), ["x", "x"])
        (self.wt / ".env").write_text("TOKEN=abcdefgh12345678\n")
        why, _ = self.serve(up, "cat .env; echo no such package; exit 1")
        self.assertEqual((why, self.place.log.split()[:1], "no such package" in self.place.log), ("`cat .env; echo no such package; exit 1` doesn't work", ["TOKEN=[hidden]"], True))
        why, _ = self.serve("echo Boom; exit 1")
        self.assertEqual((why, self.place.log), ("`echo Boom; exit 1` ends right away", "Boom"))
        self.assertRegex(self.serve("echo here; sleep 60", wait=0.5)[0], r"^`echo here; sleep 60` runs, but nothing answers at the port it was given \(\d+, in \$PORT\)$")
        self.assertIn("without a network", self.serve("npm start", box=types.SimpleNamespace(exe="docker", network=False, image="x"))[0])

    PARTS = ("a/index.js", "a/node_modules/b/index.js", "@c/d/index.js", "é/index.js", ".bin/a.cmd", *(["/".join(["a-package-with-quite-a-long-name/node_modules"] * 8) + "/x/index.js"]))

    def installed(self, name="main", setup="npm install", at=""):
        """What npm leaves behind in a copy of the product that runs next to the team."""
        home = g.worktree_home(self.root, "live") / name
        parts = home / at / "node_modules"
        for f in self.PARTS:
            os.makedirs(place._long((parts / f).parent), exist_ok=True)
            Path(place._long(parts / f)).write_text(f)
        for d, _, _ in os.walk(place._long(parts), topdown=False):
            os.utime(d, (1_700_000_000, 1_700_000_000))
        (parts / ".package-lock.json").write_text("{}")
        os.utime(parts / ".package-lock.json", (1_700_000_100, 1_700_000_100))
        (parts / ".vite").mkdir()  # its dev server has put that there since
        (parts / ".vite" / "x.js").write_text("x")
        if setup:
            home.with_suffix(".setup").write_text(setup)
        self.addCleanup(shutil.rmtree, place._long(home.parent), ignore_errors=True)
        return parts

    def begins_with(self, setup="npm install", box=None, name="task", sha="HEAD", own=""):
        """Whose packages a new checkout begins with, and what is in it then."""
        wt = g.worktree_home(self.root, "a-run") / name
        g.remove_worktree(self.root, wt)
        shutil.rmtree(place._long(wt), ignore_errors=True)
        g.add_copy(self.root, wt, sha)
        if own:
            (wt / own).mkdir(parents=True)
        whose = place.head_start(self.root, wt, setup, box or sandbox.Sandbox({**SandboxTests.settings, "containers": "off"}, "r"))
        self.assertEqual([p.name for p in wt.parent.iterdir()], [name])  # nothing is left lying around
        self.addCleanup(shutil.rmtree, place._long(wt), ignore_errors=True)
        top = place._long(wt)
        return whose, sorted(os.path.relpath(os.path.join(d, f), top).replace(os.sep, "/") for d, _, names in os.walk(top) for f in names if "node_modules" in d)

    def test_what_is_installed_already(self):
        """A new checkout begins with the packages of the product that runs next to the team, so that npm only has to add what is different."""
        (self.root / "package-lock.json").write_text("{}")
        self.commit(package_DOT_json="{}")
        self.assertEqual(self.begins_with(), ("", []))  # nobody has any yet
        parts = self.installed()
        whose, have = self.begins_with()
        self.assertEqual((whose, have), ("main", sorted([f"node_modules/{f}" for f in self.PARTS] + ["node_modules/.package-lock.json"])))  # and nothing of its dev server
        mine = g.worktree_home(self.root, "a-run") / "task" / "node_modules"
        self.assertEqual([round(p.stat().st_mtime) for p in (mine, mine / ".package-lock.json", mine / "a", mine / "a" / "node_modules" / "b")], [1_700_000_100] * 2 + [1_700_000_000] * 2)  # npm goes by these
        (mine / "a" / "index.js").write_text("changed by an agent")
        self.assertEqual((parts / "a" / "index.js").read_text(), "a/index.js")

    def test_when_everything_is_installed_anew(self):
        none, lock = ("", []), "package-lock.json"
        (self.root / lock).write_text("{}")
        self.commit(package_DOT_json="{}")
        parts, stamp = self.installed(), g.worktree_home(self.root, "live") / "main.setup"
        for setup in ("npm ci", "npm --prefix web ci", "npm clean-install", "pnpm install", "npm i -g pnpm && pnpm i", "yarn", "bun install", "make", "npm run build\npip install x", "pip install npm"):
            self.assertEqual(self.begins_with(setup), none, setup)
        for setup in ("npm i", "npm install --no-audit", "npm --no-fund install", "pip install x && npm install", "npm ls; npm i"):
            self.assertEqual(self.begins_with(setup)[0], "main", setup)
        self.assertEqual(self.begins_with(box=types.SimpleNamespace(exe="docker", image="x")), none)  # another system, perhaps
        self.assertEqual(self.begins_with(own="node_modules"), none)
        real = place._copy
        with mock.patch.object(place, "_copy", lambda a, b: (real(a, b), stamp.unlink())):
            self.assertEqual(self.begins_with(), none)  # something was being installed there meanwhile
        self.assertEqual(self.begins_with(), none)  # it still is
        stamp.write_text("x")
        with mock.patch.object(place, "_copy", lambda a, b: (real(a, b), stamp.write_text("y"))):
            self.assertEqual(self.begins_with(), none)
        with mock.patch.object(shutil, "copystat", side_effect=OSError("the disk is full")):
            self.assertEqual(self.begins_with(), none)
        self.assertEqual(self.begins_with()[0], "main")
        (parts / ".prisma").mkdir()
        self.assertEqual(self.begins_with(), none)  # that was made from the project's own files
        (parts / ".prisma").rmdir()
        if system.WINDOWS:
            import _winapi
            _winapi.CreateJunction(str(self.root), str(parts / "shared"))
        else:
            (parts / "shared").symlink_to(self.root)
        self.assertEqual(self.begins_with(), none)  # it leads to the files of the other checkout
        (parts / "shared").rmdir() if system.WINDOWS else (parts / "shared").unlink()
        self.assertEqual(self.begins_with()[0], "main")
        if not system.WINDOWS:
            (parts / ".bin" / "a").symlink_to("../a/index.js")
            (parts / "web").symlink_to("../web")  # a part of the same project
            self.begins_with()
            mine = g.worktree_home(self.root, "a-run") / "task" / "node_modules"
            self.assertEqual((os.readlink(mine / "web"), (mine / ".bin" / "a").read_text()), ("../web", "a/index.js"))
        (parts / ".package-lock.json").unlink()
        self.assertEqual(self.begins_with(), none)  # npm never got to the end
        (parts / ".package-lock.json").write_text("{}")
        self.git("rm", "-q", "--cached", lock)
        self.git("commit", "-qm", "x")
        self.assertEqual(self.begins_with(), none)  # npm would write one that only fits this computer

    def test_whose_packages_it_begins_with(self):
        """One that was set up for exactly the same, or else the product itself."""
        for d in ("web", "api"):
            (self.root / d).mkdir()
            (self.root / d / "package-lock.json").write_text("{}")
        self.commit(web__package_DOT_json="{}", api__package_DOT_json="{}")
        box, setup = sandbox.Sandbox({**SandboxTests.settings, "containers": "off"}, "r"), "cd web && npm install"
        self.installed("peek-1", "another", "web")
        self.assertEqual(self.begins_with(setup), ("", []))  # it can be from any time
        self.installed("main", "another", "web")
        whose, have = self.begins_with(setup)
        self.assertEqual((whose, {f.split("/")[0] for f in have}), ("main", {"web"}))  # the other part has none
        g.worktree_home(self.root, "live").joinpath("peek-1.setup").write_text(place.needs(self.root, setup, box))
        self.assertEqual(self.begins_with(setup)[0], "peek-1")
        shutil.rmtree(place._long(g.worktree_home(self.root, "live") / "peek-1"))
        self.assertEqual(self.begins_with(setup)[0], "main")  # that one is gone

    def test_the_product_itself_begins_with_them_too(self):
        (self.root / "package-lock.json").write_text("{}")
        sha = self.commit(package_DOT_json="{}", index_DOT_html=page("Hi"))
        self.installed("peek-1", "x")
        self.installed("main", "x")
        self.place = place.Place(self.root, g.worktree_home(self.root, "live") / "peek-2", self.tmp / "notes")
        self.place.put(sha)
        why, got = self.serve(serving(self.tmp, "$PORT"), "test -f node_modules/a/index.js || exit 1 # npm install")
        self.assertEqual((why, got and got[0]), ("", 200), self.place.log)

    def test_tools_that_update_the_page_themselves(self):
        self.place.put(self.commit(package_DOT_json='{"scripts": {"dev": "vite --host", "api": "node api.js", "start": "node server.js"}}'))
        for start, hot in (("npm run dev -- --port $PORT", True), ("npm run start", False), ("npx next dev", True), ("python -m http.server $PORT", False), ("npm run api & npm run dev", True)):
            self.assertEqual(bool(place.HOT.search(self.place.tools(start))), hot, start)
        for name, seen in (("README.md", False), ("docs/license", False), ("tests/a.test.js", False), ("src/a.test.tsx", False), ("test_app.py", False), (".github/x.yml", False), ("src/app.tsx", True), ("index.html", True), ("src/contest.js", True), ("latest/a.js", True)):
            self.assertEqual(not place.UNSEEN.search(name), seen, name)


class AlbumTests(Base):
    """Pictures of the product's versions."""

    def setUp(self):
        super().setUp()
        self.album = eyes.Album(self.root)

    def looks(self, title="Hi", **phone):
        desk = {"why": "", "title": title, "errors": [], "status": 200, "blank": False, "wide": 0, "fits": True, "picture": title.encode(), "small": b"s" + title.encode(), "map": [{"kind": "heading"}]}
        return {"desk": desk, "phone": {**desk, "picture": b"p" + title.encode(), **phone}}

    def test_what_is_wrong_with_a_page(self):
        fine = {"why": "", "status": 200, "blank": False}
        for r, says in (({}, ""), ({"why": "net::ERR_EMPTY_RESPONSE"}, "can't be opened: the answer is empty"), ({"why": "net::ERR_X"}, "can't be opened: net::ERR_X"), ({"status": 500}, "answers with HTTP 500"), ({"blank": True}, "stays empty"),
                        ({"status": 500, "over": "Expected ';'"}, "shows an error instead: Expected ';'"), ({"status": 0}, "")):
            self.assertEqual(eyes.wrong({**fine, **r}), says)
        self.assertEqual(eyes.about(self.looks(blank=True, errors=["a"], wide=500, fits=False)), {"t": mock.ANY, "says": "stays empty on a phone", "title": "Hi", "errors": ["a"], "wide": 500, "fits": False})

    def test_kept_by_version(self):
        a, b, c = ("a" * 40, "b" * 40, "c" * 40)
        self.album.keep(a, self.looks("One"))
        self.album.keep(b, self.looks("Two", errors=["x"]), only="task")
        other = eyes.Album(self.root)  # the window and a run both have one
        self.assertEqual({k[0]: (v["title"], v["errors"], v.get("only")) for k, v in other.have.items()}, {"a": ("One", [], None), "b": ("Two", ["x"], "task")})
        self.assertEqual([other.picture(a, s) for s in ("desk", "phone", "small")], [b"One", b"pOne", b"sOne"])
        self.assertEqual((other.map(b, "phone"), other.picture(c, "desk"), other.map(c, "desk")), ([{"kind": "heading"}], None, []))
        self.assertTrue(other.same(b, c))  # the task was merged, and looks the same
        self.assertEqual((self.album.picture(c, "desk"), self.album.have[c].get("only")), (b"Two", None))
        self.assertEqual((other.same("d" * 40, "e" * 40), other.same(a, a)), (False, True))
        self.assertEqual((other.same("d" * 40, b), self.album.have[b]["only"]), (False, "task"))  # not merged, as far as anybody knows
        was = (self.album.place / "pictures.json").stat().st_mtime_ns
        self.assertTrue(other.same(b, b))  # merged just as it was
        os.utime(self.album.place / "pictures.json", ns=(was, was))  # and in the same moment, as far as a slow clock can tell
        self.assertEqual((self.album.have[b].get("only"), self.album.picture(b, "desk"), other.same("d" * 40, b)), (None, b"Two", True))
        for sha, size in ((a, "huge"), (a, "../x"), ("../../" + "a" * 20, "desk"), ("", "desk"), (a[:11], "desk"), (a + "/../x", "desk")):
            self.assertEqual((self.album.picture(sha, size), self.album.map(sha, size)), (None, []), (sha, size))

    def test_the_oldest_go(self):
        with mock.patch.object(eyes, "KEPT", 3):
            for i in range(5):
                self.album.keep(f"{i}" * 40, self.looks(str(i)))
            self.album.keep("2" * 40, self.looks("2 again"))  # the newest now
            self.album.keep("5" * 40, self.looks("5"))
        self.assertEqual([k[0] for k in self.album.have], ["4", "2", "5"])
        self.assertEqual({p.name[0] for p in self.album.place.glob("*-desk.jpg")}, {"4", "2", "5"})
        self.assertEqual(self.album.picture("2" * 40, "desk"), b"2 again")

    def test_a_damaged_list(self):
        self.album.keep("a" * 40, self.looks())
        for text in ("{", "[]", '{"x": 1, "y": {"t": 1}}'):
            (self.album.place / "pictures.json").write_text(text)
            os.utime(self.album.place / "pictures.json", (1, len(text)))
            self.assertEqual(self.album.have, {})
        self.album.keep("b" * 40, self.looks())
        self.assertEqual([*self.album.have], ["b" * 40])


@unittest.skipUnless(BROWSER, "needs Chrome or Edge")
class EyesTests(Base):
    """What a visitor sees, in a real browser, and what our script knows about the page."""

    def setUp(self):
        super().setUp()
        if hasattr(os, "geteuid") and not os.geteuid():
            os.environ["AGENTOS_BROWSER_FLAGS"] = "--no-sandbox"  # Chrome won't run as root without that
        found = mock.patch.object(desktop, "browser", return_value=BROWSER)
        found.start()
        self.addCleanup(found.stop)
        self.eyes, self.front, self.folder = eyes.Eyes(), front.Front("http://127.0.0.1:7777"), self.tmp / "site"
        self.folder.mkdir()
        self.addCleanup(self.front.close)
        self.addCleanup(self.eyes.close)
        self.front.show(folder=self.folder)

    def look(self, text, size="desk", path="/"):
        (self.folder / "index.html").write_text(text, encoding="utf-8")
        return self.eyes.look(self.front.url + path, size, True)

    def ask(self, what):
        return self.eyes.viewer.ask("Runtime.evaluate", expression=what, returnByValue=True, awaitPromise=True)["result"].get("value")

    def test_what_a_visitor_sees(self):
        r = self.look(page("Second Fridge", "<p style='opacity:0;animation:a 9s forwards'>later</p><style>@keyframes a{to{opacity:1}}</style>"))
        self.assertEqual((eyes.wrong(r), r["title"], r["errors"], r["over"]), ("", "Second Fridge", [], ""))
        self.assertTrue(r["picture"].startswith(b"\xff\xd8") and len(r["small"]) < len(r["picture"]))
        self.assertEqual([(w["kind"], w["words"], w["selector"]) for w in r["map"]], [("heading", "Second Fridge", "body > h1"), ("button", "Go", "body > button"), ("text", "later", "body > p")])
        r = self.look(page("Late", "<script>document.body.innerHTML = ''; setTimeout(() => { document.body.innerHTML = '<h1>Here</h1>' }, 1500)</script>"))
        self.assertEqual((eyes.wrong(r), [w["words"] for w in r["map"]]), ("", ["Here"]))  # it was still fetching something
        with mock.patch.object(eyes, "LATER", 0.5):
            self.assertEqual(eyes.wrong(self.look("<!doctype html><title>x</title><div id=root></div>")), "stays empty")
        r = self.look(page("Bad", "<script>nope()</script><img src=/gone.png><div style='width:900px;background:#abc'>wide</div>"), "phone")
        self.assertEqual((r["fits"], r["wide"] > 500, len(r["errors"])), (True, True, 2), r["errors"])
        self.assertRegex(eyes.small(r), r"^is \d+ pixels wider than the screen$")
        self.assertIn("nope is not defined", " ".join(r["errors"]))
        self.assertEqual([eyes.small(self.look(page("x", head=head), "phone")) for head in ("", "<meta name=viewport content='width=device-width'>")], ["isn't made for phones, so everything is tiny", ""])
        self.assertEqual(eyes.wrong(self.eyes.look(self.front.url + "/nothing", "desk")), "answers with HTTP 404")
        self.assertEqual(eyes.wrong(self.eyes.look(f"http://127.0.0.1:{free_port()}/", "desk")), "can't be opened: nothing answers there any more")

    def test_what_our_script_knows(self):
        """Where something is, what it's called, and which part of the source it comes from."""
        r = self.look(page("Shop", """<main id=app><ul><li>one</li><li data-testid=two>two</li><li><span>three</span></li></ul><form><input placeholder="Your name"><input type=submit value=Send><label>Yes <input type=checkbox></label></form>
            <a href=/x aria-label="Help me"><svg width=20 height=20><path d="M0 0h20v20z"/></svg></a><div id=radix-12>made up</div><p hidden>not there</p><p style="visibility:hidden">nor this</p></main>
            <script>
              const li = document.querySelectorAll('li'), owner = { type: function Basket() {}, _debugOwner: { type: function App() {} } }
              li[0].__reactFiber$abc = { _debugOwner: owner, _debugStack: { stack: 'Error: react-stack-top-frame\\n    at jsxDEV (http://localhost:5173/node_modules/.vite/deps/react.js?v=1:2:3)\\n    at Basket (http://localhost:5173/src/Basket.tsx?t=17:54:65)\\n    at App (http://localhost:5173/src/App.tsx:1:1)' } }
              li[1].__reactFiber$abc = { _debugSource: { fileName: '/home/x/src/Two.jsx', lineNumber: 7 } }
              li[2].__vueParentComponent = { type: { __file: '/home/x/src/Three.vue', __name: 'Three' } }
            </script>"""))
        by = {w["selector"]: w for w in r["map"]}
        self.assertEqual({k: (w["kind"], w["words"]) for k, w in by.items() if "form" in k or "> a" in k}, {
            "#app > form": ("form", mock.ANY), "#app > form > input:nth-of-type(1)": ("field", "Your name"), "#app > form > input:nth-of-type(2)": ("button", "Send"), "#app > form > label": ("label", "Yes"),
            "#app > form > label > input": ("checkbox", "Yes"), "#app > a": ("link", "Help me"), "#app > a > svg": ("icon", "")})
        self.assertIn("[data-testid=\"two\"]", by)
        self.assertIn("#app > div", by)  # an id that changes each time is no good for finding it again
        self.assertFalse({"not there", "nor this"} & {w["words"] for w in r["map"]})
        self.assertEqual([(w["file"], w["component"]) for w in (by["#app > ul > li:nth-of-type(1)"], by["[data-testid=\"two\"]"])], [("src/Basket.tsx", "Basket in App"), ("/home/x/src/Two.jsx:7", "")])
        self.assertEqual({(w["file"], w["component"]) for w in r["map"] if w["words"] == "three"}, {("/home/x/src/Three.vue", "Three")})  # also what is in it

    def test_what_a_dev_server_puts_over_the_page(self):
        vite = """<script>const o = document.createElement('vite-error-overlay'); o.attachShadow({ mode: 'open' }).innerHTML = '<style>.message-body{color:red}</style><pre><span class=message-body></span></pre><pre class=file>/home/x/src/App.tsx:3:4</pre>'
            o.shadowRoot.querySelector('.message-body').textContent = "Transform failed with 2 errors:\\n\\n[PARSE_ERROR] Expected `}` but found `EOF`\\n   \\u256d\\u2500[ src/App.tsx:122:20 ]\\n   \\u2502\\n 122 \\u2502 export default App"; document.body.append(o)</script>"""
        self.assertEqual(eyes.wrong(self.look(page("x", vite))), "shows an error instead: Expected `}` but found `EOF` (src/App.tsx:122:20)")
        next_ = """<script>const o = document.createElement('nextjs-portal'); o.attachShadow({ mode: 'open' }).innerHTML = 'BADGE'; document.body.append(o)
            if (MORE) o.shadowRoot.innerHTML = '<div data-nextjs-dialog=true><div id=nextjs__container_errors_desc>x is not defined</div></div>'</script>"""
        self.assertEqual([eyes.wrong(self.look(page("x", next_.replace("MORE", more)))) for more in ("0", "1")], ["", "shows an error instead: x is not defined"])  # its badge is always there

    def test_a_new_version_gets_into_the_page(self):
        """On its own, without the window: loaded again, but never while someone is typing, and not if the tool that serves it does that itself."""
        self.look(page("One", "<input value=''>"))
        (self.folder / "index.html").write_text(page("Two", "<input value=''>"))
        self.ask("document.querySelector('input').value = 'half a sentence'; window.was = 1")
        self.front.show(folder=self.folder)
        time.sleep(2.5)
        self.assertEqual(self.ask("[document.title, window.was]"), ["One", 1])
        self.ask("document.querySelector('input').value = ''")
        until = time.time() + 20
        while self.ask("document.title") != "Two" and time.time() < until:
            time.sleep(0.1)
        self.assertEqual(self.ask("[document.title, window.was || 0]"), ["Two", 0])

    def test_one_browser_for_all_and_none_afterwards(self):
        self.look(page("One"))
        first = self.eyes.viewer
        self.look(page("Two"))
        self.assertIs(self.eyes.viewer, first)
        self.eyes.rest()
        self.assertIs(self.eyes.viewer, first)
        first.proc.kill()  # it crashes
        self.assertEqual(self.look(page("Three"))["title"], "Three")
        self.eyes.rest(0)
        self.assertIsNone(self.eyes.viewer)
        self.eyes.close()
        with self.assertRaises(viewer.NoPicture):
            self.look(page("Four"))


class NoEyesTests(Base):
    def test_without_a_browser(self):
        with mock.patch.object(desktop, "browser", return_value=""), self.assertRaisesRegex(viewer.NoPicture, "no Chrome or Edge"):
            eyes.Eyes().look("http://127.0.0.1:1/")


class LiveTests(Base):
    """The product next to the team: the newest version always runs, and others can be looked at too."""
    commit = commit_files

    def setUp(self):
        super().setUp()
        self.cfg = config.load(self.root)
        self.state = {"id": "r1", "created": 1.0, "approved": False, "plan": None, "tasks": [], "commits": []}
        self.dash = types.SimpleNamespace(base="http://127.0.0.1:7777", store=types.SimpleNamespace(snapshot=json.dumps(self.state)))
        self.live = live.Live(self.root, lambda: self.cfg, self.dash)
        for what in (mock.patch.object(live, "ASK", 0), mock.patch.object(live, "BEAT", 0.05), mock.patch.object(live, "NOTICED", 0), mock.patch.object(eyes.Eyes, "look", glimpse)):
            what.start()
            self.addCleanup(what.stop)
        self.addCleanup(self.live.close)

    def until(self, done, see="", wait=40):
        """What the host's window gets to see, as soon as that is so."""
        end = time.time() + wait
        while True:
            d = self.live.view(True, see)
            if d["main"] and done(d):
                return d
            self.assertLess(time.time(), end, d)
            time.sleep(0.02)

    def shows(self, sha, state="on"):
        return lambda d: (d["main"]["sha"], d["main"]["state"]) == (sha, state)

    def text(self, view, path="/"):
        return fetch(view["url"] + path, Sec_Fetch_Dest="iframe")[2].decode()

    def test_it_grows_with_every_commit(self):
        self.commit(README_DOT_md="# hi")
        d = self.until(lambda d: d["main"]["state"] == "none" and d["main"]["says"])
        self.assertEqual((d["on"], d["main"]["says"], d["pictures"]), (True, "There is nothing in it yet that opens in a browser.", []))
        a = self.commit(index_DOT_html=page("One"), style_DOT_css="h1{color:red}")
        d = self.until(lambda d: self.shows(a)(d) and d["pictures"])
        self.assertEqual((d["main"]["n"], d["main"]["behind"], d["pictures"][0]["sha"], d["pictures"][0]["title"]), (1, None, a, "One"))
        self.assertIn("<title>One</title>", self.text(d["main"]))
        b = self.commit(style_DOT_css="h1{color:blue}")
        d = self.until(self.shows(b))
        self.assertEqual((d["main"]["n"], d["main"]["style"], self.text(d["main"], "/style.css")), (2, True, "h1{color:blue}"))  # the page can stay as it is
        c = self.commit(tests__a_DOT_test_DOT_js="1", README_DOT_md="# more")
        d = self.until(lambda d: self.shows(c)(d) and len(d["pictures"]) == 3)
        self.assertEqual((d["main"]["n"], [p["sha"] for p in d["pictures"]], d["main"]["url"]), (2, [a, b, c], self.live.views["main"].front.url))  # nothing that one could see
        (self.root / "index.html").write_text("what the user is in the middle of")
        self.assertIn("<title>One</title>", self.text(self.until(self.shows(c))["main"]))

    def test_it_is_closed_in_the_moment_something_comes_in(self):
        async def run(n):
            v = types.SimpleNamespace(key="main", poke=asyncio.Event())
            with mock.patch.object(live, "BEAT", 30), mock.patch.object(self.live, "_waits", mock.AsyncMock(return_value=True)):
                job = asyncio.create_task(self.live._keep(v))
                for _ in range(5):
                    await asyncio.sleep(0)
                v.poke.set()
                for _ in range(n):
                    await asyncio.sleep(0)
                job.cancel()
                await asyncio.wait([job], timeout=2)
                return job.cancelled()
        for n in range(6):
            self.assertTrue(asyncio.run(run(n)), n)

    def test_a_whole_version_that_is_being_built(self):
        """Nobody has to agree to how it's started again. It's shown as it looks until its builder says more, and it doesn't start over with every file."""
        a = self.commit(README_DOT_md="# hi")
        wt = g.worktree_home(self.root, "r1") / "race-a"
        g.add_copy(self.root, wt, a)
        t = {"id": "race-a", "race": True, "status": "running", "way": {"group": "race", "n": 1, "of": 2, "ready": False, "picked": False}}

        def now(**more):
            t.update(more)
            self.state.update(tasks=[t])
            self.dash.store.snapshot = json.dumps(self.state)
        now()
        see = "task:race-a"
        state = lambda d: (d["views"].get(see) or {"state": ""})["state"]
        with mock.patch.object(live, "CALM", 0.5):
            self.until(lambda d: state(d) == "none" and d["views"][see]["says"], see)
            (wt / "index.html").write_text(page("One"))
            d = self.until(lambda d: state(d) == "on", see)
            self.assertIn("One", self.text(d["views"][see]))
            n = d["views"][see]["n"]
            for i in range(8):
                (wt / "style.css").write_text("h1{top:%dpx}" % i)
                time.sleep(0.06)
                self.live.view(True, see)
            self.until(lambda d: "top:7px" in self.text(d["views"][see], "/style.css"), see)
            self.assertLessEqual(self.live.view(True, see)["views"][see]["n"] - n, 3)
            (wt / "index.html").unlink()
            (wt / "app.py").write_text(APP)
            self.until(lambda d: "Served" in self.text(d["views"][see]), see)  # a page is held until the next version is there, so it can be newer than what was known before it
            how = self.live.view(True, see)["views"][see]["how"]
            self.assertEqual((how["ok"], "GRADIO" in how["start"]), (True, True))
        up = f'"{Path(sys.executable).as_posix()}" app.py'
        now(how={"start": up, "setup": "", "ok": True}, status="deciding")
        d = self.until(lambda d: state(d) == "on" and d["views"][see]["how"]["start"] == up, see)
        self.assertIn("Served", self.text(d["views"][see]))
        now(how={"start": "exit 3", "setup": "", "ok": True})
        d = self.until(lambda d: state(d) == "on" and self.live.views[see].tried["start"] == "exit 3", see)  # that's wrong, so it goes on as it came up before
        self.assertEqual((d["views"][see]["how"]["start"], "Served" in self.text(d["views"][see])), (up, True))
        time.sleep(0.3)
        self.assertEqual(self.live.view(True, see)["views"][see]["n"], d["views"][see]["n"])  # and it isn't tried again and again

    def test_closed_while_it_already_stops(self):
        """Nothing may be left running, and nobody wants to see an error after they have quit."""
        a = self.commit(index_DOT_html=page("One"))
        self.until(self.shows(a))
        began, errors, shut, gone = threading.Event(), [], live.Live._shut, []

        async def slowly(me, v):
            began.set()
            await asyncio.sleep(0.3)
            await shut(me, v)
            gone.append(v.key)

        with mock.patch.object(live.Live, "_shut", slowly), mock.patch.object(threading, "excepthook", errors.append):
            self.live.over = True
            self.assertTrue(began.wait(20))
            self.live.close()
        self.assertEqual((errors, gone, self.live.views, self.live.thread.is_alive()), ([], ["main"], {}, False))

    def test_a_picture_from_before_it_was_merged(self):
        a = self.commit(index_DOT_html=page("One"))
        look = {"why": "", "title": "As a task", "errors": [], "status": 200, "blank": False, "wide": 0, "fits": True, "picture": b"1", "small": b"2", "map": []}
        self.live.album.keep(a, {"desk": look, "phone": look}, only="task")
        d = self.until(lambda d: self.shows(a)(d) and d["pictures"])
        self.assertEqual([(p["sha"], p["title"]) for p in d["pictures"]], [(a, "As a task")])

    def test_the_same_port_for_every_version(self):
        """For products where people log in with another service, which only comes back to the address it was given."""
        port = free_port()
        self.cfg.project["start"] = serving(self.tmp, port).replace((self.tmp / "serve.py").as_posix(), "server.py")
        with mock.patch.object(running, "STRAY", 0):
            for name in ("One", "Two"):
                sha = self.commit(index_DOT_html=page(name), server_DOT_py=SERVE)
                d = self.until(self.shows(sha))
                for at in (d["main"], {"url": f"http://127.0.0.1:{port}"}):
                    self.assertIn(f"<title>{name}</title>", self.text(at))

    def test_a_plan_that_starts_it_the_same_way(self):
        """Whoever has it open isn't interrupted for that."""
        up, other = (serving(self.tmp, f"$PORT{more}").replace((self.tmp / "serve.py").as_posix(), "server.py") for more in ("", " 999"))
        place.agreed(self.root, {"start": up})
        a = self.commit(index_DOT_html=page("One"), server_DOT_py=SERVE)
        self.until(self.shows(a))
        run = self.live.views["main"].place.run
        time.sleep(0.02)  # some clocks only tick 64 times a second
        place.agreed(self.root, {"start": up})
        t = place.known(self.root)["t"]
        self.until(lambda d: self.live._said == t)
        self.assertIs(self.until(self.shows(a)) and self.live.views["main"].place.run, run)
        place.agreed(self.root, {"start": other})
        self.until(lambda d: self.shows(a)(d) and d["main"]["how"]["start"] == other)
        self.assertIsNot(self.live.views["main"].place.run, run)

    def test_a_command_that_stops_working(self):
        """Whoever shows it to someone has the version before, and is told."""
        up = serving(self.tmp, "$PORT").replace((self.tmp / "serve.py").as_posix(), "server.py")
        a = self.commit(index_DOT_html=page("One"), server_DOT_py=SERVE)
        self.until(self.shows(a))
        self.live.do({"op": "how", "start": up + "\n", "setup": ""}, True, "Ana")
        self.assertEqual(place.known(self.root)["start"], up)
        d = self.until(lambda d: self.shows(a)(d) and d["main"]["how"]["start"])
        self.assertIn("<title>One</title>", self.text(d["main"]))
        b = self.commit(server_DOT_py="print('Boom: port is taken')\nraise SystemExit(1)\n", index_DOT_html=page("Two"))
        d = self.until(lambda d: d["main"]["behind"])
        self.assertEqual((d["main"]["sha"], d["main"]["behind"]["sha"], d["main"]["behind"]["log"]), (a, b, "Boom: port is taken"))
        self.assertRegex(d["main"]["behind"]["says"], "ends right away$")
        self.assertIn("<title>One</title>", self.text(d["main"]))
        c = self.commit(server_DOT_py=SERVE)
        d = self.until(lambda d: self.shows(c)(d) and not d["main"]["behind"])
        self.assertIn("<title>Two</title>", self.text(d["main"]))
        port = self.live.views["main"].place.run.at[1]
        self.live.close()
        silent(self, port)
        self.assertEqual(self.live.views, {})

    def test_one_that_never_worked(self):
        self.commit(package_DOT_json='{"scripts": {"dev": "node no-such-file.js"}}')
        d = self.until(lambda d: d["main"]["state"] == "ask")
        self.assertEqual((d["main"]["sha"], d["main"]["how"]), ("", {"setup": "npm install", "start": "npm run dev", "ok": False}))  # nothing runs before the host has agreed
        self.live.do({"op": "how", "start": "echo nothing here; exit 1"}, True)
        d = self.until(lambda d: d["main"]["state"] == "broken")
        self.assertEqual((d["main"]["says"], d["main"]["log"], d["main"]["behind"]), ("`echo nothing here; exit 1` ends right away", "nothing here", None))
        self.assertEqual(fetch(d["main"]["url"] + "/")[0], 503)
        count = self.tmp / "count"
        self.live.do({"op": "how", "start": f"echo x >> '{count.as_posix()}'; exit 1"}, True)
        self.until(lambda d: count.exists() and d["main"]["state"] == "broken")
        time.sleep(0.5)
        self.assertEqual(count.read_text().split(), ["x"])  # it isn't tried again and again
        self.live.do({"op": "again"}, True)
        self.until(lambda d: len(count.read_text().split()) == 2)

    def test_it_stops_by_itself(self):
        a = self.commit(index_DOT_html=page("One"))
        place.know(self.root, start=serving(self.tmp, "$PORT", 1.5), setup="", t=time.time())
        self.until(self.shows(a))
        d = self.until(lambda d: d["main"]["state"] == "broken")
        self.assertRegex(d["main"]["says"], "stopped by itself$")

    def test_switched_off_and_when_nobody_looks(self):
        a = self.commit(index_DOT_html=page("One"))
        d = self.until(self.shows(a))
        self.live.do({"op": "off"}, True)
        off = self.until(lambda d: d["main"]["state"] == "none")
        self.assertEqual((off["on"], fetch(d["main"]["url"] + "/")[0]), (False, 503))
        self.assertTrue(self.live.do({"op": "on"}, True)["on"])
        self.until(self.shows(a))
        self.cfg.run["live"] = False
        self.assertFalse(self.until(lambda d: d["main"]["state"] == "none")["on"])
        self.cfg.run["live"] = True
        self.until(self.shows(a))
        with mock.patch.object(live, "AWAY", 0.2):
            time.sleep(0.5)
            b = self.commit(index_DOT_html=page("Two"))
            time.sleep(0.6)
            self.assertEqual(self.live.views["main"].sha, a)  # nobody has the window open
            self.until(self.shows(b))

    def test_what_someone_is_in_the_middle_of_and_earlier_versions(self):
        a = self.commit(index_DOT_html=page("One"))
        b = self.commit(index_DOT_html=page("Two"))
        wt = g.worktree_home(self.root, "r1") / "t1"
        g.add_copy(self.root, wt, b)
        (wt / "index.html").write_text(page("Three, not committed"))
        self.state.update(tasks=[{"id": "t1"}], commits=[{"sha": a}])
        self.dash.store.snapshot = json.dumps(self.state)
        see = f"task:t1,at:{a},at:{b},task:nope,task:../../x,sketch:../x/1,main,,junk"
        d = self.until(lambda d: len(d["views"]) == 2 and all(v["state"] == "on" for v in d["views"].values()), see)
        self.assertEqual({k: re.findall("<title>(.*?)</title>", self.text(v))[0] for k, v in d["views"].items()}, {"task:t1": "Three, not committed", f"at:{a}": "One"})  # the second one isn't a version of the product
        self.assertEqual(len({v["url"] for v in d["views"].values()} | {d["main"]["url"]}), 3)
        (wt / "index.html").write_text(page("Four"))
        self.until(lambda d: "Four" in self.text(d["views"]["task:t1"]), "task:t1")
        g.remove_worktree(self.root, wt)  # merged, and someone is still looking at it
        time.sleep(0.4)
        self.assertIn("Four", self.text(self.live.view(True, "task:t1")["views"]["task:t1"]))
        self.assertEqual(self.live.view(True, "")["views"], {})
        folders = lambda: [w for w in self.git("worktree", "list").splitlines() if "peek-" in w]
        with mock.patch.multiple(live, PEEK=0.2, SPARE=1):
            self.until(lambda d: [*self.live.views] == ["main"] and len(folders()) == 1)  # someone may look at it again
        self.live.close()
        self.assertEqual((self.git("status", "--porcelain"), folders(), [*self.live.home.glob("peek-*")]), ("", [], []))

    def test_who_sees_what(self):
        a = self.commit(index_DOT_html=page("One"))
        self.until(lambda d: self.shows(a)(d) and d["pictures"])
        self.state["commits"] = [{"sha": a}]
        self.dash.store.snapshot = json.dumps(self.state)
        d = self.live.view(False, f"at:{a}")
        self.assertEqual(({"url", "log", "how"} & d["main"].keys(), d["main"]["sha"], d["pictures"][0]["sha"]), (set(), a, a))
        time.sleep(0.3)
        self.assertEqual([*self.live.views], ["main"])  # nobody else can open one, so it isn't started for them
        for op in ("how", "find", "again", "on", "off"):
            with self.assertRaisesRegex(ValueError, "only the host"):
                self.live.do({"op": op, "start": "touch never"}, False, "Bo")
        self.assertEqual(place.known(self.root), {})
        with self.assertRaisesRegex(ValueError, "unknown"):
            self.live.do({"op": "x"}, True)

    def test_what_is_merged_counts_before_it_has_landed(self):
        """The window shows what the team has merged so far, and the user's branch before and after that."""
        self.commit(index_DOT_html=page("One"))
        orch = self.make()
        orch.s.update(status="running", tasks=[{"id": "t1", "status": "done"}])
        self.git("branch", orch.s["integ"])
        wt = self.tmp / "integ"
        self.git("worktree", "add", "-q", str(wt), orch.s["integ"])
        (wt / "index.html").write_text(page("Merged"))
        g.git(wt, "commit", "-qam", "x")
        orch.store.save()
        d = self.until(lambda d: d["main"]["sha"] == g.out(wt, "rev-parse", "HEAD"))
        self.assertIn("<title>Merged</title>", self.text(d["main"]))

    def test_tools_that_do_it_themselves_are_left_running(self):
        """A dev server notices changed files. Starting it again would lose what someone has typed into the page."""
        a = self.commit(app_DOT_jsx="1", index_DOT_html=page("One"), package_DOT_json='{"scripts": {"dev": "vite"}}')
        place.know(self.root, start=f"{serving(self.tmp, '$PORT')} # vite", setup="", t=time.time())
        self.until(self.shows(a))
        run = self.live.views["main"].place.run
        b = self.commit(app_DOT_jsx="2")
        d = self.until(self.shows(b))
        self.assertEqual((d["main"]["n"], d["main"]["hot"], self.live.views["main"].place.run is run), (2, True, True))
        c = self.commit(package_DOT_json='{"scripts": {"dev": "vite"}, "dependencies": {}}')
        d = self.until(self.shows(c))
        self.assertEqual((d["main"]["hot"], self.live.views["main"].place.run is run), (False, False))  # it may need something new


class SameAddressTests(Base):
    """The demo is shown at one certain address, and logging in with another service only comes back to the one it knows. So several versions may want the same one at the same moment."""
    commit, until, shows, text = commit_files, LiveTests.until, LiveTests.shows, LiveTests.text

    def setUp(self):
        super().setUp()
        self.port = free_port()
        self.address = f"http://127.0.0.1:{self.port}"
        self.up = serving(self.tmp, self.port).replace((self.tmp / "serve.py").as_posix(), "server.py")
        self.cfg = config.load(self.root)
        self.cfg.project["start"] = self.up
        for what in (mock.patch.object(live, "ASK", 0), mock.patch.object(live, "BEAT", 0.05), mock.patch.object(live, "NOTICED", 0), mock.patch.object(eyes.Eyes, "look", glimpse),
                     mock.patch.object(running, "STRAY", 0.5), mock.patch.object(desktop, "browser", return_value="")):
            what.start()
            self.addCleanup(what.stop)
        self.dash = types.SimpleNamespace(base="http://127.0.0.1:7777", store=types.SimpleNamespace(snapshot=""))
        self.live = live.Live(self.root, lambda: self.cfg, self.dash)
        self.addCleanup(self.live.close)

    def always(self):
        """A server that takes no other port than this one, whatever it's told."""
        self.up = self.cfg.project["start"] = self.up.replace(f" {self.port}", "")
        return f"print('Local: http://localhost:{self.port}/', flush=True)\n" + SERVE.replace("int(sys.argv[1])", str(self.port)).replace("if len(sys.argv) > 2", "if 0")

    def work(self, *pages):
        """A run in which one agent after the other makes one of these pages, with the product open in the window."""
        for i, text in enumerate(pages):
            (self.tmp / f"page{i}").write_text(text)
        self.replies(plan=[plan(*(task("ab"[i], f"SH: cp '{(self.tmp / f'page{i}').as_posix()}' index.html", "sonnet", ["a"] * i) for i in range(len(pages))))], work=["true"])
        orch = self.make()
        orch.cfg.checks["browser"], orch.cfg.project["start"] = "auto", self.up
        s = self.go(orch)
        return s, [e["text"] for e in orch.store.events if e["kind"] == "verify" and "browser" in e["text"]]

    def where(self):
        return self.live.views["main"].place.run.at[1]

    def rehearse(self, op="rehearse", *more):
        return getattr(rehearse, op)(self.root, self.cfg, hackathon.tidy_start({"start": self.up, "address": self.address}), lambda text: None, *more)

    def test_a_result_is_opened_next_to_the_product(self):
        a = self.commit(index_DOT_html=page("One"), server_DOT_py=SERVE)
        self.until(self.shows(a))
        s, said = self.work(page("Two"), page("Three"))
        fine = "opens in a browser, on a computer and on a phone"
        self.assertEqual((s["status"], [t.get("unsightly") for t in s["tasks"]], said), ("done", [None, None], [fine, fine, f"the combined result {fine}"]), s["error"])
        have = eyes.Album(self.root).have
        self.assertEqual([have[t["look"]["sha"]]["title"] for t in s["tasks"]], ["Two", "Three"])  # and not what runs at that address
        self.assertIn(f"Port {self.port} in the start command is taken", next(c["prompt"] for c in self.calls() if "# Team" in c["prompt"] or "team" in c["prompt"]))
        d = self.until(self.shows(self.git("rev-parse", "HEAD")))
        self.assertEqual((self.where(), "<title>Three</title>" in self.text(d["main"]), "<title>Three</title>" in self.text({"url": self.address})), (self.port, True, True))

    def test_a_port_that_is_in_the_code(self):
        """Then two can't run next to each other. Nobody's work is to blame for that, and whoever reviews it hears what to do about it."""
        a = self.commit(index_DOT_html=page("One"), server_DOT_py=self.always())
        self.until(self.shows(a))
        s, said = self.work(page("Two"))
        why = f"another version of it already uses port {self.port}"
        self.assertEqual((s["status"], s["tasks"][0].get("unsightly"), s["tasks"][0].get("look"), said[0], len(said)), ("done", None, None, f"can't be opened in a browser for now: {why}", 2), s["error"])
        told = [c["prompt"] for c in self.calls() if why in c["prompt"]]
        self.assertTrue(told and all("should take its port from the environment variable PORT" in x for x in told))
        self.assertEqual(s.get("unopened"), None)
        self.until(self.shows(self.git("rev-parse", "HEAD")))
        asyncio.run(within(self.rehearse(), 60))  # that gets the address all the same, and then it's back
        self.assertEqual([x["state"] for x in hackathon.load(self.root)["rehearsed"][-1]["steps"]], ["good", "good", "unknown"])
        d = self.until(self.shows(self.git("rev-parse", "HEAD")))
        self.assertEqual((self.where(), "<title>Two</title>" in self.text(d["main"])), (self.port, True))

    def test_a_check_was_faster(self):
        """With a port that is in the code, the product in the window waits for it instead of giving up."""
        a = self.commit(index_DOT_html=page("One"), server_DOT_py=self.always())
        there = self.tmp / "check"
        there.mkdir()
        (there / "server.py").write_text((self.root / "server.py").read_text())
        run = running.Running(self.up, there, apart=True)

        async def main():
            self.assertTrue(await run.start(30))
            d = await asyncio.to_thread(self.until, lambda d: d["main"]["says"].startswith("waiting"))
            self.assertEqual((d["main"]["state"], d["main"]["says"]), ("busy", "waiting for the port it needs, which another version of it has for now"))
            await run.stop()
        with mock.patch.object(live, "SOON", 0.2):
            asyncio.run(within(main(), 60))
            self.until(self.shows(a))
        self.assertEqual(self.where(), self.port)

    def test_an_earlier_version_next_to_it(self):
        a = self.commit(index_DOT_html=page("One"), server_DOT_py=SERVE)
        b = self.commit(index_DOT_html=page("Two"))
        self.dash.store.snapshot = json.dumps({"id": "r1", "tasks": [], "commits": [{"sha": a}, {"sha": b}]})
        d = self.until(lambda d: self.shows(b)(d) and d["views"].get(f"at:{a}", {}).get("state") == "on", f"at:{a}")
        self.assertEqual(["Two" in self.text({"url": self.address}), "One" in self.text(d["views"][f"at:{a}"])], [True, True])

    def test_something_else_is_there(self):
        a = self.commit(index_DOT_html=page("One"), server_DOT_py=SERVE)
        with socket.create_server(("127.0.0.1", self.port)):
            d = self.until(lambda d: d["main"]["state"] == "broken")["main"]
            self.assertEqual(d["says"], f"`{self.up}` can't start, because something else on this computer already uses port {self.port}")
            self.assertIn("rror", d["log"])
        self.live.do({"op": "again"}, True)
        self.until(self.shows(a))

    def test_a_rehearsal_gets_the_address(self):
        a = self.commit(index_DOT_html=page("One"), server_DOT_py=SERVE)
        self.until(self.shows(a))
        seen = []

        async def main():
            job = asyncio.create_task(self.rehearse())
            while not job.done():
                d = await asyncio.to_thread(self.live.view, True)
                seen.append((d["main"]["state"], d["main"]["says"]))
                await asyncio.sleep(0.02)
            return await job
        d = asyncio.run(within(main(), 60))
        self.assertEqual([(x["title"], x["state"]) for x in d["steps"]], [("Start it", "good"), ("Open /", "good"), ("Pictures", "unknown")])
        self.assertIn(f"answers at {self.address}", d["steps"][0]["says"])
        self.assertEqual(list(dict.fromkeys(seen))[:2], [("on", ""), ("busy", "making room for the demo, which needs the same address")])
        d = self.until(self.shows(a))
        self.assertEqual((self.where(), "<title>One</title>" in self.text(d["main"]), running.needed()), (self.port, True, {}))

    def test_while_the_demo_is_shown(self):
        """That can last for hours, and the product goes on growing somewhere else. Then it's back where it was."""
        a = self.commit(index_DOT_html=page("One"), server_DOT_py=SERVE)
        self.until(self.shows(a))
        up = []

        async def main():
            job = asyncio.create_task(self.rehearse("show", up.append))
            while not up and not job.done():
                await asyncio.sleep(0.02)
            self.assertEqual(up, [self.address])
            await asyncio.to_thread(self.until, lambda d: self.shows(a)(d) and self.where() != self.port)
            b = self.commit(index_DOT_html=page("Two"))
            d = await asyncio.to_thread(self.until, self.shows(b))
            self.assertEqual(["Two" in self.text(d["main"]), "One" in self.text({"url": self.address}), self.where() in range(running.FIRST, running.LAST)], [True] * 3)
            d = await self.rehearse()  # only one can be there
            self.assertEqual([(x["state"], x["says"]) for x in d["steps"]], [("bad", f"the demo is already running at {self.address}, because it's online or being shown. Stop that first")])
            self.assertEqual(running.needed(), {self.port: True})
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)
            return b
        b = asyncio.run(within(main(), 60))
        self.until(lambda d: self.shows(b)(d) and self.where() == self.port)
        self.assertIn("Two", self.text({"url": self.address}))

    def test_what_starts_while_the_demo_does(self):
        """Many tools take the next port if theirs is in use. So they'd be at the demo's address if they were faster, and the demo somewhere else."""
        (self.root / "index.html").write_text(page("Hi"))
        self.assertTrue(running.need(self.port))
        self.addCleanup(running.unneed, self.port)
        self.assertFalse(running.need(self.port))
        run, order = running.Running(serving(self.tmp, "$PORT"), self.root), []

        async def main():
            job = asyncio.create_task(run.start(30))
            await asyncio.sleep(0.6)
            order.append(job.done() or run.port)
            with socket.create_server(("127.0.0.1", self.port)):
                order.append(await job)
            await run.stop()
        asyncio.run(within(main(), 60))
        self.assertEqual(order, [0, True])


class LeftoverTests(Base):
    @unittest.skipIf(system.WINDOWS, "there, they end together with AgentOS")
    def test_what_a_crash_left_running(self):
        """It ends at the next start. What another window of the same project has started goes on."""
        home, started = self.tmp / "live", []
        for whose in ("99999999", str(os.getpid())):
            p = subprocess.Popen(["sleep", "60"], **system.Group.SPAWN)
            self.addCleanup(p.wait)
            self.addCleanup(p.kill)
            started.append(p)
            system.Group(p.pid, home / f"running-{whose}")
        (home / "main").mkdir()
        system.reap_others(home, home / "running-1")
        self.assertEqual(started[0].wait(10), -signal.SIGKILL)
        self.assertIsNone(started[1].poll())
        self.assertEqual({p.name for p in home.iterdir()}, {"main", f"running-{os.getpid()}"})
        system.reap_others(home, home / f"running-{os.getpid()}")  # nor its own
        self.assertIsNone(started[1].poll())


class SightTests(Base):
    """Before something is merged, it's opened like a visitor would."""

    def setUp(self):
        super().setUp()
        (self.tmp / "pages").mkdir()
        self.glimpse = mock.patch.object(eyes.Eyes, "look", glimpse)
        self.glimpse.start()
        self.addCleanup(self.glimpse.stop)

    def writes(self, text, name="index.html"):
        """A line for a prompt that has an agent write this file."""
        path = self.tmp / "pages" / str(len([*(self.tmp / "pages").iterdir()]))
        path.write_text(text)
        return f"mkdir -p $(dirname {name}) && cp '{path.as_posix()}' {name}"

    def work(self, *tasks, browser="auto", fixes=(), start="", **run):
        """Each task is the page it makes, or a command. `fixes` are what agents do when something comes back."""
        todo = [task("abcdef"[i], "SH: " + (t if not t.startswith("<") else self.writes(t)), "sonnet", ["abcdef"[i - 1]] if i else []) for i, t in enumerate(tasks)]
        self.replies(plan=[plan(*todo, start=start)], work=[*fixes, "true"])
        orch = self.make(**run)
        orch.cfg.checks["browser"] = browser
        return self.go(orch), orch

    def said(self, orch):
        return [(e["task"], e["text"]) for e in orch.store.events if e["kind"] == "verify" and ("browser" in e["text"] or "phone" in e["text"])]

    def sent_back(self):
        return [c["prompt"] for c in self.calls() if "isn't merged yet" in c["prompt"]]

    def reviews(self):
        return [c["prompt"] for c in self.calls() if "reviewing one agent" in c["prompt"]]

    FINE = "opens in a browser, on a computer and on a phone"
    again = lambda self, **replies: EarlyTests.again(self, **replies)

    def test_what_no_longer_opens_goes_back(self):
        s, orch = self.work(page("One"), page("Two", "<!-- blank -->"), fixes=[self.writes(page("Three"))], max_revisions=1)
        self.assertEqual((s["status"], [t["status"] for t in s["tasks"]], "Three" in (self.root / "index.html").read_text()), ("done", ["done", "done"], True), s["error"])
        self.assertEqual(self.said(orch), [("a", self.FINE), ("b", "FAILED: it opened in a browser before this work, and doesn't any more: stays empty"), ("b", self.FINE), ("", f"the combined result {self.FINE}")])
        self.assertIn("it opened in a browser before this work, and doesn't any more", self.sent_back()[0])
        self.assertIn("It doesn't work: stays empty.", self.sent_back()[0])
        self.assertEqual((s["opens"]["says"], s["tasks"][1]["look"]["says"], s["tasks"][1]["unsightly"]), ("", "", {"broken": 1}))

    def test_after_that_the_orchestrator_decides(self):
        """An agent that can't get it right isn't asked for ever. Whoever reviews it is told, and decides."""
        s, orch = self.work(page("One"), page("Two", "<!-- error: nope is not defined -->"), max_revisions=3)
        self.assertEqual((s["status"], s["tasks"][1]["unsightly"]), ("done", {"errors": 2}), s["error"])
        self.assertEqual([t for _, t in self.said(orch)][1:3], ["FAILED: it has errors in a browser that weren't there before this work: nope is not defined"] * 2)
        self.assertIn("Errors in the browser that were not there before:\n- nope is not defined", self.reviews()[-1])
        self.assertTrue([c for c in self.calls() if "nope is not defined" in c["prompt"] and "reviewing one agent" not in c["prompt"] and "isn't merged yet" not in c["prompt"]])  # and so is the last review

    def test_every_version_has_its_picture(self):
        """What several did at the same time is opened again once it's together, and merged just like that. So that picture is the one of the version, for the window and for teammates."""
        commit_files(self, index_DOT_html=page("Hi"))
        self.replies(plan=[plan(*(task(x, "SH: " + self.writes(page(x), f"{x}.html"), "sonnet") for x in "abc"))], work=["true"])
        orch = self.make()
        orch.cfg.checks["browser"] = "auto"
        s, have = self.go(orch), eyes.Album(self.root).have
        mine = [c["sha"] for c in s["commits"] if c["task"]]
        self.assertEqual([(have[sha]["title"], have[sha].get("only")) for sha in mine], [("Hi", None)] * 3, s["error"])
        self.assertIn(mine[1], [t["look"]["sha"] for t in s["tasks"]])

    def test_what_does_not_show_is_no_reason_to_look_again(self):
        """Tests come in all the time while others work. The pages are still the ones we have seen."""
        base, wt, t, opened = commit_files(self, index_DOT_html=page("Hi")), self.tmp / "wt", {"id": "a", "title": "A", "status": "verifying", "note": "did it"}, []
        orch = self.make()
        orch.cfg.checks["browser"] = "auto"
        g.add_copy(self.root, wt, base)
        open_ = orch.open

        async def look(name, together):
            (wt / name).parent.mkdir(exist_ok=True)
            (wt / name).write_text(page(name))
            self.git("add", "-A", cwd=wt)
            self.git("commit", "-qm", "x", cwd=wt)
            with mock.patch.object(orch, "open", lambda *a: opened.append(name) or open_(*a)):
                self.assertEqual((await orch.look_at(t, wt, base, together))[0], None)
        for name, together in (("index.html", False), ("tests/a.test.js", True), ("README.md", True), ("style.css", True), ("b.test.js", True), ("web/index.html", True), ("tests/b.js", False)):
            asyncio.run(look(name, together))
        self.assertEqual(opened, ["index.html", "style.css", "web/index.html", "tests/b.js"])  # the last one is new work of its own
        opened.clear()
        t["look"]["errors"] = ["/logo.png can't be loaded"]  # as long as others are at it that's no reason to send it back, but once their work is in it is
        for name in ("tests/c.js", "tests/d.js"):  # the second time it's fine
            asyncio.run(look(name, True))
        self.assertEqual(opened, ["tests/c.js"])

    def test_nobody_is_blamed_for_what_was_there(self):
        commit_files(self, index_DOT_html=page("Old", "<!-- error: old one at http://127.0.0.1:1234/app.js?v=3:14:2 -->"))
        s, orch = self.work(page("New", "<!-- error: old one at http://127.0.0.1:5678/app.js?v=4:15:2 -->"))
        self.assertEqual((s["status"], s["tasks"][0].get("unsightly"), self.said(orch)[0][1]), ("done", None, self.FINE), s["error"])

    def test_the_first_page_may_still_be_empty(self):
        s, orch = self.work(page("One", "<!-- blank -->"), page("Two"))
        self.assertEqual((s["status"], [t for _, t in self.said(orch)][:2]), ("done", ["doesn't open in a browser yet: stays empty", self.FINE]), s["error"])

    def test_it_has_to_go_on_fitting_a_phone(self):
        s, orch = self.work(page("One"), page("Two", "<!-- wide -->"), fixes=[self.writes(page("Three", "<!-- wide -->"))])
        self.assertEqual((s["status"], s["tasks"][1]["unsightly"]), ("done", {"phone": 2}), s["error"])
        self.assertEqual([t for _, t in self.said(orch)][1:3], ["FAILED: it fitted on a phone before this work, and now it is 510 pixels wider than the screen"] * 2)
        self.assertEqual(len(self.sent_back()), 1)  # once is enough for that

    def test_what_others_are_still_working_on(self):
        """A page may ask for something that another agent is making right now."""
        commit_files(self, index_DOT_html=page("Zero"))
        gate = self.tmp / "gate"
        self.replies(plan=[plan(task("a", "SH: " + self.writes(page("One", "<!-- error: img can't load /b.png -->"))), task("b", f"SH: while ! test -e '{gate.as_posix()}'; do sleep 0.05; done; echo 1 > b.png", "astra"))])
        orch = self.make()
        orch.cfg.checks["browser"] = "auto"

        async def run():
            job = asyncio.create_task(orch.execute())
            while not job.done():
                if any(t["id"] == "a" and t["status"] == "done" for t in orch.s["tasks"]) and not gate.exists():
                    gate.touch()
                await asyncio.sleep(0.02)
            await job
        asyncio.run(within(run(), 60))
        self.assertEqual((orch.s["status"], orch.s["tasks"][0].get("unsightly")), ("done", None), orch.s["error"])

    def test_who_reviews_it_gets_pictures(self):
        """In the folder they look at, for as long as they do, and never in the project."""
        listed = (self.tmp / "listed").as_posix()
        self.replies(review=[{**OK, "SH": f"ls _screenshots >> '{listed}'; cat _screenshots/now-phone.jpg >> '{listed}'; echo >> '{listed}'"}])
        s, orch = self.work(page("One"), page("Two"))
        self.assertEqual(s["status"], "done", s["error"])
        self.assertEqual((self.tmp / "listed").read_text().split("\n"), ["now-computer.jpg", "now-phone.jpg", "One on phone", "before-computer.jpg", "now-computer.jpg", "now-phone.jpg", "Two on phone", ""])
        self.assertIn("- _screenshots/before-computer.jpg: how it was without this work, on a computer", self.reviews()[-1])
        self.assertNotIn("_screenshots", self.git("log", "--name-only", "--format="))
        album = eyes.Album(self.root)
        self.assertEqual(album.picture(self.git("rev-parse", "HEAD"), "desk"), b"Two on desk")  # the window has them too

    def test_pages_they_want_looked_at(self):
        """An agent can name pages in its note."""
        (self.tmp / "fake" / "note.txt").write_text("Done.\nLook at: `/about.html`\n")
        s, orch = self.work(f"{self.writes(page('One'))}; {self.writes(page('About', '<!-- error: about is broken -->'), 'about.html')}")
        self.assertEqual((s["status"], s["tasks"][0]["look"]["errors"]), ("done", ["/about.html: about is broken"]), s["error"])

    def test_started_with_a_command(self):
        good, bad = (self.tmp / "serve.py").as_posix(), self.tmp / "bad.py"
        start = serving(self.tmp, "$PORT").replace(good, "server.py")
        bad.write_text("print('no DATABASE_URL')\nraise SystemExit(1)\n")
        self.replies(tests=[tests(f"tests/{x}.sh", "true", f"sh tests/{x}.sh") for x in ("a", "b", "all")])
        s, orch = self.work(f"cp '{good}' server.py; {self.writes(page('One'))}", f"cp '{bad.as_posix()}' server.py", fixes=[f"cp '{good}' server.py; echo 1 > b.txt"], start=start)
        self.assertEqual((s["status"], s["plan"]["start"], [t["status"] for t in s["tasks"]]), ("done", start, ["done", "done"]), s["error"])
        self.assertRegex(self.said(orch)[1][1], "doesn't any more: .* ends right away$")
        self.assertIn("no DATABASE_URL", self.sent_back()[0])

    def test_what_it_needs_to_open_stays(self):
        """Work that was never approved comes out of the product again. Not if that doesn't open without it, though nobody has said they need it."""
        good = (self.tmp / "serve.py").as_posix()
        for first, title in ((f"cp '{good}' server.py; {self.writes(page('One'))}", "One"), ("echo 1 > a.txt", "Zero")):
            needed = title == "One"
            if not needed:
                commit_files(self, server_DOT_py=Path(good).read_text(), index_DOT_html=page("Zero"))
            self.again(plan=[plan(task("a", "SH: " + first), task("b", f"SH: {EarlyTests.until('in')}; echo {title} > b.txt"), start=serving(self.tmp, "$PORT").replace(good, "server.py"))],
                       tests=[NO_TESTS if not needed else tests(f"tests/{x}.sh", "true") for x in "abc"], review=[*only("A", EarlyTests.no("never", SH=EarlyTests.until("over"))), OK], work=["true"], final=[{**DONE, "done": False}])
            for f in ("in", "over"):
                (self.fake / f).unlink(missing_ok=True)
            orch = EarlyTests.signal(self, self.make(max_revisions=0, max_handovers=0), **{"in": ("a", "merged: A"), "over": ("b", "tested and approved")})
            orch.cfg.checks["browser"] = "auto"
            s = self.go(orch)
            a, album = s["tasks"][0], eyes.Album(self.root)
            self.assertEqual((a["status"], a.get("stays"), bool(a["sha"])), ("failed", "the product doesn't open in a browser without it" if needed else None, needed), s["error"])
            self.assertEqual(album.picture(s["commits"][-1]["sha"], "desk"), f"{title} on desk".encode())

    def test_when_nobody_can_look(self):
        with mock.patch.object(eyes.Eyes, "look", side_effect=viewer.NoPicture("there is no Chrome or Edge on this computer")):
            s, orch = self.work(page("One"), page("Two"))
        self.assertEqual((s["status"], [e["text"] for e in orch.store.events if e["kind"] == "warn"]), ("done", ["what is built can't be looked at before it's merged, because there is no Chrome or Edge on this computer. Everything else is checked as usual"]), s["error"])

    def test_switched_off(self):
        with mock.patch.object(eyes.Eyes, "look", side_effect=AssertionError):
            s, orch = self.work(page("One"), browser="off")
        self.assertEqual((s["status"], self.said(orch), s["tasks"][0].get("look")), ("done", [], None), s["error"])

    def test_only_what_can_be_seen(self):
        s, orch = self.work(page("One"), "echo '# hi' > README.md; mkdir tests; echo 1 > tests/a.test.js")
        self.assertEqual((s["status"], [t for t, _ in self.said(orch)]), ("done", ["a", ""]), s["error"])
        same = [sight.plain(f"ReferenceError at {at}") for at in ("https://a.b:1/x/app-3f9a8b7c6d.js?x=1:10:20 (abcdef1234567)", "http://127.0.0.1:2/x/app-ffffffffff.js?x=2:11:3 (1234567abcdef)")]
        self.assertEqual(same[0], same[1])
        self.assertNotEqual(same[0], sight.plain("TypeError at https://a.b:1/x/app.js"))

    @unittest.skipUnless(BROWSER, "needs Chrome or Edge")
    def test_in_a_real_browser(self):
        self.glimpse.stop()
        if hasattr(os, "geteuid") and not os.geteuid():
            os.environ["AGENTOS_BROWSER_FLAGS"] = "--no-sandbox"  # Chrome won't run as root without that
        with mock.patch.object(desktop, "browser", return_value=BROWSER):
            s, orch = self.work(page("One"), page("Two", "<script>nope()</script>"), fixes=[self.writes(page("Three"))])
        self.assertEqual((s["status"], s["tasks"][1]["unsightly"], s["opens"]["says"]), ("done", {"errors": 1}, ""), s["error"])
        self.assertIn("weren't there before this work: ReferenceError: nope is not defined", self.said(orch)[1][1])
        self.assertTrue(eyes.Album(self.root).picture(self.git("rev-parse", "HEAD"), "phone").startswith(b"\xff\xd8"))


def pin(text, ways=1, **kw):
    """What the window sends when someone has pointed at something."""
    at = {"kind": "heading", "words": "One", "page": "/", "selector": "body > h1", "html": "<h1>One</h1>", "looks": "font 32px", "box": [8, 20, 300, 40], "view": [1280, 800], "size": "desk"}
    return "pin", json.dumps({"text": text, "ways": ways, "pin": {**at, **kw}})


class PinTests(Base):
    """Pointing at something in the running product and saying what should change."""
    WISH = "SH: grep -q changed index.html || echo changed >> index.html"  # a prompt can say it more than once

    def first(self, *tasks, **kw):
        """A plan whose first task makes a page."""
        made = self.tmp / "made.html"
        made.write_text(page("One"))
        return plan(task("a", f"SH: cp '{made.as_posix()}' index.html"), *tasks, **kw)

    def after(self, last, what, by=""):
        """A run that is only for this, after one that is over."""
        cfg = config.load(self.root)
        state = new_state(self.root, "", None)
        O.point_at(self.root, state, what[1], cfg, by)
        O.go_on(state, last)
        self.store = Store(runs_dir(self.root) / state["id"], state)
        self.stores.append(self.store)
        return Orchestrator(self.root, cfg, self.store)

    def says(self, kind):
        return [e["text"] for e in self.store.events if e["kind"] == kind]

    def glances(self):
        return [c for c in self.calls() if "has pointed at something" in c["prompt"]]

    def test_what_arrives(self):
        d = pins.tidy(pin("  make it\n bigger\x07 ", kind="button\x00", words="Go " * 200, page="javascript:alert(1)", html="x" * 5000, box=[1.4, "2", 3, 4], view="x", size="watch", extra="y")[1])
        self.assertEqual((d["text"], d["kind"], len(d["words"]), d["page"], len(d["html"]), d["box"], d["view"], d["size"], d["ways"]), ("make it bigger\x07", "button", 200, "/", 1200, [1, 2, 3, 4], [], "desk", 1))
        self.assertNotIn("extra", d)
        self.assertEqual(pins.tidy(json.dumps({"ways": 3}))["ways"], 3)  # something better is enough
        for bad, why in (("", "can't be read"), ("[]", "can't be read"), ("3", "can't be read"), ('{"pin": 3, "text": "x"}', "can't be read"), ('{"pin": {"box": ["a", 2, 3, 4]}, "text": "x"}', "can't be read"), ('{"pin": {"box": [1e999, 2, 3, 4]}, "text": "x"}', "can't be read"),
                         (pin("")[1], "what should change"), (pin("", 7)[1], "what should change"), (pin("", True)[1], "what should change"), ('{"text": "  "}', "what should change")):
            with self.assertRaisesRegex(ValueError, why):
                pins.tidy(bad)
        say = lambda **kw: pins.what(pins.tidy(pin("x", **kw)[1]))
        self.assertEqual([say(), say(kind="icon", words=""), say(kind="page"), say(selector="", page="/a"), say(kind="", page="/a")], ['the heading "One"', "an icon", "the page", "the page on /a", 'the part "One" on /a'])

    def test_where_it_may_come_from(self):
        commit_files(self, src__Basket_DOT_tsx="export function Basket() {\n  return <h1 className='basket-title'>One</h1>\n}\n", src__App_DOT_tsx="const App = () => <Basket/>\n", src__words_DOT_js="export const title = 'One moment'\n",
                     tests__a_DOT_test_DOT_js="One", package_lock_DOT_json="One", dist__app_DOT_js="One", app_DOT_min_DOT_js="One", other_DOT_css=".x{}")
        orch = self.make()
        self.git("branch", orch.s["integ"])
        traces = lambda **kw: orch.traces(pins.tidy(pin("x", **kw)[1]))
        self.assertEqual([f for f, _ in traces()], ["src/Basket.tsx", "src/words.js"])
        self.assertEqual(traces()[0][1], "src/Basket.tsx:2: return <h1 className='basket-title'>One</h1>")
        self.assertEqual([f for f, _ in traces(html='<h1 class="flex p-4 basket-title">One</h1>')], ["src/Basket.tsx", "src/words.js"])
        self.assertEqual([f for f, _ in traces(words="", component="Basket in App")], ["src/Basket.tsx", "src/App.tsx"])
        self.assertEqual(traces(words="", file="/home/x/project/src/App.tsx:12:3")[0], ("src/App.tsx", "src/App.tsx:12"))  # the framework knows, but from where it runs
        self.assertEqual(traces(words="", file="C:\\x\\src\\App.tsx")[0][0], "src/App.tsx")
        self.assertEqual((traces(words="nowhere"), traces(words="", html="")), ([], []))
        self.assertEqual(traces(words="[.*", component="(", file="../../etc/passwd"), [])
        commit_files(self, a_DOT_js="One\n" * 500, **{f"dist__{i}_DOT_js": "One\n" for i in range(50)})
        self.git("branch", "-f", orch.s["integ"])
        self.assertEqual([f for f, _ in traces(html='<h1 class="basket-title">One</h1>')], ["src/Basket.tsx", "a.js", "src/words.js"])  # a file full of it hides no other, and says no more than one with a single line

    def test_while_the_team_works(self):
        self.replies(plan=[self.first(task("b", "SH: while ! test -e \"$FAKE/go\"; do sleep 0.05; done; echo 1 > other.txt", "astra", ["a"]))])
        orch = self.make()
        done = lambda s, i: any(t["id"] == i and t["status"] == "done" for t in s["tasks"])

        async def run():
            job = asyncio.create_task(orch.execute())
            while not done(orch.s, "a"):
                await asyncio.sleep(0.02)
            orch.submit(*pin(self.WISH), "Bo")
            while not done(orch.s, "pin-1"):  # it isn't held up by the others
                await asyncio.sleep(0.02)
            (self.fake / "go").touch()
            await within(job, 40)
        asyncio.run(run())
        s, t = orch.s, self.by_id(orch.s)["pin-1"]
        self.assertEqual((s["status"], t["owner"], t["agent"], t["by"], t["pin"]["words"], [(m["id"]) for m in s["team"]]), ("done", "a-dev", "sonnet", "Bo", "One", ["a-dev", "b-dev"]), s["error"])  # who built that page is free
        self.assertTrue((self.root / "index.html").read_text().endswith("changed\n"))
        self.assertIn(f'Later request from the user, about the heading "One": Bo, a teammate of the user, says: {self.WISH}', s["goal"])
        prompt = next(c["prompt"] for c in self.calls() if "says what should change" in c["prompt"])
        for part in ("- Where it is in the page: `body > h1`, at 8, 20", "- Page: /, in a window of 1280 by 800 pixels", "- It may come from index.html:1:"):
            self.assertIn(part, prompt)
        self.assertEqual(len(self.glances()), 1)  # tested and reviewed in one go
        self.assertEqual([e["pin"]["n"] for e in self.store.events if e["kind"] == "chat" and "pin" in e], [1])

    def test_before_the_work_has_started(self):
        self.replies(plan=[self.first()])
        orch = self.make(auto=False)
        s = self.go_and(orch, pin(self.WISH), ("approve", "", ""), when=lambda s: s["status"] == "approval")
        self.assertEqual((s["status"], [t["id"] for t in s["tasks"]], s["pins"]), ("done", ["a", "pin-1"], []), s["error"])
        self.assertIn("I'll have that done as soon as the work starts.", " ".join(self.says("chat")))

    def test_while_everything_is_checked_once_more(self):
        """The last checks are for nothing if something changes, so they stop, and come after it."""
        self.replies(plan=[self.first()], final=[{**DONE, "SH": "sleep 300"}, DONE])
        s = self.go_and(self.make(), pin(self.WISH), when=lambda s: (self.fake / "final.0").exists())
        self.assertEqual((s["status"], [t["status"] for t in s["tasks"]], (self.root / "index.html").read_text().count("changed")), ("done", ["done", "done"], 1), s["error"])

    def test_when_everyone_is_busy(self):
        """Nobody waits for that: one more joins, who only does such things, and with a fixed team whoever has the least to do."""
        commit_files(self, index_DOT_html=page("One"))
        hold = "SH: while ! test -e \"$FAKE/go\"; do sleep 0.05; done; echo 1 >> {}.txt"

        def have(size):
            self.replies(plan=[plan(task("b", hold.format("b"), "astra"), task("c", hold.format("c"), "sonnet"))])
            (self.fake / "go").unlink(missing_ok=True)
            orch = self.make(max_parallel=2)
            orch.s["size"] = size

            async def run():
                job = asyncio.create_task(orch.execute())
                while len(orch.jobs) < 2:
                    await asyncio.sleep(0.02)
                orch.submit(*pin(self.WISH))
                while not (t := self.by_id(orch.s).get("pin-1")) or not size and t["status"] != "done":
                    await asyncio.sleep(0.02)
                (self.fake / "go").touch()
                await within(job, 40)
            asyncio.run(run())
            return orch.s
        s = have(0)
        self.assertEqual((s["status"], self.by_id(s)["pin-1"]["owner"], s["team"][-1]["role"]), ("done", "touch-up", "Touch-up"), s["error"])
        self.git("reset", "-q", "--hard", "HEAD~1")  # without the change
        s = have(2)
        self.assertEqual((s["status"], self.by_id(s)["pin-1"]["owner"] in ("b-dev", "c-dev"), len(s["team"])), ("done", True, 2), s["error"])

    def test_after_a_run(self):
        """No plan, no new team: whoever built that is back, does it, and it lands."""
        self.replies(plan=[self.first(verify="test -f index.html")])
        last = self.go(self.make())
        before = len(self.calls())
        orch = self.after(last, pin(self.WISH), "Bo")
        self.assertEqual((orch.s["status"], orch.s["approved"]), ("running", True))
        s = self.go(orch)
        self.assertEqual((s["status"], [(t["id"], t["owner"], t["agent"]) for t in s["tasks"]], s["verify_runs"][-1]["ok"] if s.get("verify_runs") else True), ("done", [("pin-1", "a-dev", "sonnet")], True), s["error"])
        self.assertEqual((len(self.calls()) - before, s["result"]), (2, f'Changed what you pointed at:\n- The heading "One": {self.WISH}'))
        self.assertEqual((bool(s["landed"]), (self.root / "index.html").read_text().count("changed")), (True, 1))
        self.assertIn("passed on the combined result: test -f index.html", " ".join(self.says("verify")))

    def test_it_is_checked_like_everything_else(self):
        glance = {**GLANCE, "verdict": "revise", "feedback": "SH: grep -q phone index.html || echo 'on a phone, too' >> index.html"}
        self.replies(plan=[self.first()], glance=[glance, GLANCE])
        last = self.go(self.make())
        s = self.go(self.after(last, pin(self.WISH)))
        self.assertEqual((s["status"], s["tasks"][0]["revisions"], (self.root / "index.html").read_text().split("</html>")[1]), ("done", 1, "changed\non a phone, too\n"), s["error"])
        self.assertIn("review asked for changes", " ".join(self.says("revise")))
        self.replies(glance=[{**GLANCE, **tests("tests/a.sh", "grep -q never index.html")}])
        s = self.go(self.after(s, pin("SH: echo 2 > two.txt")))
        self.assertEqual(s["tasks"][0]["status"], "failed")  # its tests count
        self.assertEqual((s["status"], "This didn't work out:" in s["result"] or bool(s["error"])), ("failed", True))

    def test_what_makes_no_sense(self):
        self.replies(plan=[self.first(task("b", "SH: sleep 0.5; echo 1 > b.txt", deps=["a"]))])
        orch = self.make()
        s = self.go_and(orch, ("pin", "{"), ("pin", json.dumps({"text": ""})), when=lambda s: any(t["status"] == "done" for t in s["tasks"]))
        self.assertEqual((s["status"], len(s["tasks"]), sum("nothing was changed" in x for x in self.says("warn"))), ("done", 2, 2), s["error"])


class WaysTests(PinTests):
    """Several models do the same thing in different ways, and the user picks one."""
    WISH = 'SH: grep -q pin- index.html || basename "$PWD" >> index.html'
    for name in [n for n in vars(PinTests) if n.startswith("test_")]:
        locals()[name] = None  # those have run
    del name

    def choose(self, orch, *answers, all_=True):
        """Run it, and give these answers as soon as there is something to choose from."""
        asked = []

        async def run():
            job = asyncio.create_task(orch.execute())
            for answer in answers:
                while not (a := next((a for a in orch.s.get("asks", ()) if a.get("kind") == "ways" and a.get("all") in (all_, True)), None)):
                    self.assertFalse(job.done(), orch.s["error"])
                    await asyncio.sleep(0.02)
                asked.append((dict(a), [(t["id"], t["way"]["ready"], t["status"]) for t in orch.s["tasks"] if t.get("way")]))
                orch.submit("answer", json.dumps({"id": a["id"], **answer}), "Bo")
                while a["id"] in [x["id"] for x in orch.s["asks"]] and answer.get("last", True):
                    await asyncio.sleep(0.02)
            await within(job, 40)
        asyncio.run(run())
        return orch.s, asked

    def start(self, ways=3, text=None):
        self.replies(plan=[self.first()])
        return self.after(self.go(self.make()), pin(self.WISH if text is None else text, ways))

    def ends(self):
        return (self.root / "index.html").read_text().split("</html>")[1].split()

    def test_one_is_picked(self):
        s, asked = self.choose(self.start(), {"ok": True, "pick": "pin-1-b"})
        self.assertEqual(asked[0][1], [(f"pin-1-{x}", True, "deciding") for x in "abc"])
        self.assertEqual((s["status"], self.ends(), [t["status"] for t in s["tasks"]]), ("done", ["pin-1-b"], ["cancelled", "done", "cancelled"]), s["error"])
        self.assertEqual(len({t["agent"] for t in s["tasks"]}), 3)  # different models, because they see things differently
        self.assertEqual((s["tasks"][0]["owner"], s["team"][-1]["role"], s["asks"]), ("designer", "Designer", []))
        self.assertEqual([x for x in self.says("review")][:1], ["Bo picked way 2 of 3, by " + s["tasks"][1]["agent"]])
        self.assertEqual(self.git("log", "-1", "--format=%s"), self.WISH)  # the history says nothing about ways
        self.assertEqual([b.rpartition("/")[2] for b in self.git("branch", "--format=%(refname:short)").split() if "pin" in b], ["pin-1-a", "pin-1-c"])  # like anything that hasn't been merged
        prompts = [c["prompt"] for c in self.calls() if "says what should change" in c["prompt"] and "You have your own checkout" in c["prompt"]]
        self.assertEqual((len(prompts), len(set(prompts))), (3, 3))  # each is told to go another way
        self.assertEqual(len(self.glances()), 1)  # only what was picked is tested and reviewed

    def test_picked_but_with_a_change(self):
        orch = self.start(2)
        self.replies(work=["echo shorter >> index.html"])
        s, _ = self.choose(orch, {"ok": True, "pick": "pin-1-a", "text": "a bit\nshorter"})
        self.assertEqual((s["status"], self.ends(), s["tasks"][0]["revisions"]), ("done", ["pin-1-a", "shorter"], 0), s["error"])  # a wish isn't a failed attempt
        self.assertIn("The user has picked your way out of several, and says: a bit shorter", self.calls()[-2]["prompt"])

    def test_none_of_them(self):
        s, _ = self.choose(self.start(2), {"ok": False})
        self.assertEqual((s["status"], [t["status"] for t in s["tasks"]], self.ends(), s["asks"]), ("done", ["cancelled"] * 2, [], []), s["error"])

    def test_none_of_them_but_something_else(self):
        s, _ = self.choose(self.start(2), {"ok": False, "text": "simpler"}, {"ok": True, "pick": "pin-2-b"})
        self.assertEqual((s["status"], self.ends(), [t["id"] for t in s["tasks"] if t["status"] == "done"]), ("done", ["pin-2-b"], ["pin-2-b"]), s["error"])
        self.assertIn("I have seen 2 ways to do this and liked none of them: simpler", self.by_id(s)["pin-2-a"]["pin"]["text"])

    def test_something_better_without_a_word(self):
        orch = self.start(2, "")
        self.replies(work=["echo better >> index.html"])
        s, _ = self.choose(orch, {"ok": True, "pick": "pin-1-a"})
        self.assertEqual((s["status"], self.ends(), s["goal"].split("\n")[0], self.by_id(s)["pin-1-a"]["title"]), ("done", ["better"], "Show me something better.", "A better heading"), s["error"])

    def test_what_cannot_be_picked(self):
        """Only what is ready, and nothing happens twice."""
        orch = self.start(2)
        s, asked = self.choose(orch, {"ok": True, "pick": "pin-9", "last": False}, {"ok": True, "pick": "pin-1-b"})
        self.assertEqual((s["status"], self.ends()), ("done", ["pin-1-b"]), s["error"])

    def test_one_of_them_does_not_work_out(self):
        """Then there are fewer to choose from, and the question comes all the same."""
        s, asked = self.choose(self.start(2, f'SH: case "$PWD" in *-b) {self.WISH[4:]};; esac'), {"ok": True, "pick": "pin-1-b"})
        self.assertEqual((s["status"], self.ends(), [x[2] for x in asked[0][1]]), ("done", ["pin-1-b"], ["failed", "deciding"]), s["error"])
        self.assertIn("Pick the one you like: 1 way to do it is ready to be tried out", self.says("ask"))

    def test_time_runs_out_before_one_is_picked(self):
        orch = self.start(2)

        async def run():
            job = asyncio.create_task(orch.execute())
            while not any(a.get("all") for a in orch.s["asks"]):
                self.assertFalse(job.done(), orch.s["error"])
                await asyncio.sleep(0.02)
            orch.s["deadline"] = time.time()
            await within(job, 40)
        asyncio.run(run())
        self.assertEqual((orch.s["asks"], [(t["status"], t["error"]) for t in orch.s["tasks"]], self.ends()), ([], [("cancelled", "out of time")] * 2, []), orch.s["error"])

    def test_nobody_waits_for_a_choice(self):
        """Whoever needs the others' work to get on can't wait until the user has picked something."""
        orch = self.make()
        way = lambda picked: {"way": {"group": "pin-1", "n": 1, "of": 2, "ready": True, "picked": picked}}
        orch.s["tasks"] = [new_task("a", "A", "", owner="x", agent="opus"), new_task("b", "B", "", owner="x", agent="opus"), new_task("pin-1-a", "P", "", owner="x", agent="opus", **way(False)), new_task("pin-1-b", "P", "", owner="x", agent="opus", **way(True))]
        self.assertEqual(orch.others_open(orch.s["tasks"][0]), ["b", "pin-1-b"])


class RaceTests(WaysTests):
    """Several models each build the whole first version at the same time, without a plan. The user takes one, and the team goes on from it."""
    for name in [n for n in vars(WaysTests) if n.startswith("test_")]:
        locals()[name] = None  # those have run
    del name
    MORE = staffed([task("more", "SH: cat who.txt > more.txt", "astra")])

    def goal(self, before="", check="test -f who.txt", after=""):
        """Each builder leaves its name, a page, and says how its version is checked."""
        made = self.tmp / "made.html"
        made.write_text(page("One"))
        return f"""A thing.\nSH: {before}test -e who.txt || basename "$PWD" > who.txt; cp '{made.as_posix()}' index.html; printf 'A thing that works.\\n\\nSetup: none\\nStart: none\\nCheck: {check}\\n' > note.tmp{after}"""

    def line_up(self, many=2, goal="", on=(), auto=False, last=None, minutes=None, rest=REST, **run):
        self.replies(rest=rest if isinstance(rest, list) else [rest], tests=[tests(f"tests/{x}.sh", "test -f who.txt", f"sh tests/{x}.sh") for x in "abcd"])
        g.ensure_commit(self.root)
        g.add_excludes(self.root)
        cfg = config.load(self.root)
        cfg.run.update(run)
        state = new_state(self.root, "", minutes)
        O.start_race(self.root, state, json.dumps({"text": goal or self.goal(), "many": many, "on": [*on]}), cfg)
        if last:
            O.go_on(state, last)
        self.store = Store(runs_dir(self.root) / state["id"], state)
        self.stores.append(self.store)
        return Orchestrator(self.root, cfg, self.store, auto_approve=auto)

    def who(self):
        return (self.root / "who.txt").read_text().split()

    def told(self, part):
        return [c["prompt"] for c in self.calls() if part in c["prompt"]]

    def status(self, s):
        return {t["id"]: t["status"] for t in s["tasks"]}

    def test_one_is_taken_and_the_team_goes_on_from_it(self):
        s, asked = self.choose(self.line_up(rest={**REST, **self.MORE, "conventions": "one page", "verify": "test -f who.txt && test -f index.html", "better": [{"version": "Version 1", "what": "the colours", "taken": False, "why": "they clash"}]}),
                               {"ok": True, "pick": "race-b"})
        self.assertEqual((s["status"], self.status(s), self.who(), (self.root / "more.txt").read_text()), ("done", {"race-a": "cancelled", "race-b": "done", "more": "done"}, ["race-b"], "race-b\n"), s["error"])
        self.assertEqual((asked[0][1], len({t["agent"] for t in s["tasks"][:2]})), ([("race-a", True, "deciding"), ("race-b", True, "deciding")], 2))  # as different as possible
        self.assertEqual((self.told("SH:")[0].startswith("You build the whole first version"), s["goal"], s["approved"]), (True, self.goal(), True))  # the first thing that happens is that someone builds
        first, second = [p for p in self.told("You build the whole first version") if p.startswith("You build")]
        self.assertNotEqual(first, second)  # each has an idea of its own
        self.assertIn("1 other builds the same at the same time, alone too.", first)
        then = self.told("Find out what comes next")[0]
        for part in ("## Version 1, by ", "A thing that works.", "Its files are on the branch `agentos/", "checked: `test -f who.txt`"):
            self.assertIn(part, then)
        self.assertEqual((s["plan"]["verify"], s["plan"]["conventions"], s["tasks"][2]["depends_on"], s["race"]["rest"]), ("test -f who.txt && test -f index.html", "one page", ["race-b"], "planned"))
        said = s["chat"][-1]["text"] if s["chat"][-1]["who"] != "you" else ""
        self.assertEqual(said, "The main path works.\n\nWhat the others did better:\n- Version 1: the colours (not taken over: they clash)")
        self.assertEqual([(m["id"], bool(m.get("gone"))) for m in s["team"]], [("builder", True), ("builder-2", False), ("more-dev", False)])
        self.assertEqual([x for x in self.git("log", "--reverse", "--format=%s").splitlines() if "test" not in x.lower()], ["Initial commit", "Build the first version", "Add more"])  # which says nothing about versions
        self.assertEqual([b.rpartition("/")[2] for b in self.git("branch", "--format=%(refname:short)").split() if "race" in b], ["race-a"])  # it can still be looked at
        self.assertEqual(P_known(self.root), {"start": "", "setup": ""})

    def test_taken_before_it_is_ready(self):
        """Nobody has to wait until all of them are finished. The others stop right away, and what was said with it is done while the team goes on."""
        slow = """case "$PWD" in *race-a) while ! test -e "$FAKE/go"; do sleep 0.05; done;; esac; """
        orch = self.line_up(3, self.goal(slow), rest={**REST, **self.MORE})
        self.replies(work=["echo darker >> who.txt"])

        async def run():
            job = asyncio.create_task(orch.execute())
            while len(orch.jobs) < 3:
                await asyncio.sleep(0.02)
            orch.submit("answer", json.dumps({"group": "race", "ok": True, "pick": "race-a", "text": "but darker"}), "Bo")
            while self.status(orch.s)["race-c"] != "cancelled" or self.status(orch.s)["race-b"] != "cancelled":
                self.assertFalse(job.done(), orch.s["error"])
                await asyncio.sleep(0.02)
            self.assertEqual(self.status(orch.s)["race-a"], "running")
            (self.fake / "go").touch()
            await within(job, 40)
        asyncio.run(run())
        s = orch.s
        self.assertEqual((s["status"], self.who(), self.status(s)["more"], self.by_id(s)["race-a"]["revisions"]), ("done", ["race-a", "darker"], "done", 0), s["error"])
        self.assertIn("The user has picked your version out of several, and says: but darker", " ".join(self.told("says: but darker")))
        self.assertIn("The user took it, and said this about it, which its builder is doing right now: but darker", self.told("Find out what comes next")[0])
        self.assertTrue(s["goal"].endswith("Later request from the user, about the version they took: Bo, a teammate of the user, says: but darker"))
        self.assertEqual(s["asks"], [])

    def test_none_of_them_but_others(self):
        """What they miss goes to the next ones, who start from nothing again."""
        s, _ = self.choose(self.line_up(), {"ok": False, "text": "too crowded"}, {"ok": True, "pick": "race-2-b"})
        self.assertEqual((s["status"], self.who(), self.status(s)), ("done", ["race-2-b"], {"race-a": "cancelled", "race-b": "cancelled", "race-2-a": "cancelled", "race-2-b": "done"}), s["error"])
        again = [p for p in self.told("You build the whole first version") if "They liked none of them: too crowded" in p]
        self.assertEqual((len(again), len(self.crew(s))), (2, 1))
        self.assertIn("Later request from the user, who has seen 2 versions and liked none of them: Bo, a teammate of the user, says: too crowded", s["goal"])
        then = self.told("Find out what comes next")[0]
        self.assertEqual((then.count("## Version "), "race-a" in then, "race-2-a" in then), (1, False, True))  # nothing is brought over from those they didn't like

    def test_none_of_them(self):
        s, _ = self.choose(self.line_up(), {"ok": False})
        self.assertEqual((s["status"], s["result"], self.git("log", "--format=%s"), s["asks"]), ("done", "Nothing was changed.", "Initial commit", []), s["error"])

    def test_the_only_one_that_was_finished(self):
        """Then there is nothing to choose from, so nobody is asked."""
        nothing = """case "$PWD" in *race-a) exit 0;; esac; """
        s = self.go(self.line_up(goal=self.goal(nothing), max_revisions=0, max_handovers=0))
        self.assertEqual((s["status"], self.who(), self.status(s)), ("done", ["race-b"], {"race-a": "failed", "race-b": "done"}), s["error"])
        self.assertEqual((self.says("ask"), [x for x in self.says("step") if "only one" in x]), ([], ["Version 2 is the only one that was finished, so it's that one"]))

    def test_one_that_looks_like_before(self):
        """Every version gets its pictures, or nobody could compare them."""
        commit_files(self, index_DOT_html=page("One"))
        orch = self.line_up(goal=self.goal().replace("who.txt", "README.md"))
        self.replies(tests=[tests(f"tests/{x}.sh", "test -f README.md", f"sh tests/{x}.sh") for x in "abcd"])
        orch.cfg.checks["browser"] = "auto"
        with mock.patch.object(eyes.Eyes, "look", glimpse):
            s, _ = self.choose(orch, {"ok": True, "pick": "race-b"})
        self.assertEqual((s["status"], [bool(orch.album.picture(t["look"]["sha"], "phone")) for t in s["tasks"]], len({t["look"]["sha"] for t in s["tasks"]})), ("done", [True, True], 2), s["error"])

    def test_none_was_finished(self):
        s = self.go(self.line_up(goal="A thing.\nSH: true", max_revisions=0, max_handovers=0))
        self.assertEqual((s["status"], s["error"], self.git("log", "--format=%s")), ("failed", "no version was finished, so there is nothing to land", "Initial commit"))

    def test_a_single_builder(self):
        """For something small. Nobody has to choose."""
        s = self.go(self.line_up(1, rest={**REST, **self.MORE}))
        self.assertEqual((s["status"], self.who(), self.status(s), self.says("ask")), ("done", ["race"], {"race": "done", "more": "done"}, []), s["error"])
        self.assertNotIn("You are one of several", self.told("You build the whole first version")[0])
        self.assertNotIn("The versions that weren't taken", self.told("Find out what comes next")[0])
        self.assertEqual([m["role"] for m in s["team"]], ["Builder", "more-dev expert"])

    def test_nobody_picks_one(self):
        """After a while the orchestrator does, so that it's not for nothing if they are asleep."""
        self.replies(pick=[{"pick": "race-b", "why": "It has a map."}])
        s = self.go(self.line_up(pick_minutes=0.01))
        self.assertEqual((s["status"], self.who()), ("done", ["race-b"]), s["error"])
        self.assertEqual(s["chat"][0]["text"], "You didn't pick one within 1 second, so I took version 2, by astra. It has a map.")
        asked = self.told("the user was to take the one they like best, but hasn't")[0]
        for part in ("## race-a: Version 1, by opus", "## race-b: Version 2, by astra", "A thing that works."):
            self.assertIn(part, asked)
        self.assertEqual([e["pick"] for e in self.store.events if e["kind"] == "ask"], [0.01])

    def test_nobody_picks_one_and_the_orchestrator_cannot_either(self):
        self.replies(pick=[{"pick": "nonsense"}])
        s = self.go(self.line_up(pick_minutes=0.01))
        self.assertEqual((s["status"], self.who()), ("done", ["race-a"]), s["error"])
        self.assertIn("so it takes the first one that was ready", " ".join(self.says("warn")))

    def test_they_need_longer(self):
        orch = self.line_up(pick_minutes=0.03)
        s, asked = self.choose(orch, {"longer": True, "last": False}, {"ok": True, "pick": "race-a"})
        self.assertEqual((s["status"], self.who(), asked[0][0]["minutes"]), ("done", ["race-a"], 0.03), s["error"])
        self.assertIn("Bo needs longer to pick one, so nobody else does", self.says("step"))
        self.assertEqual(self.told("the user was to take the one they like best"), [])

    def hold(self, which="*"):
        """Builders who wait for a sign before they do anything."""
        return f"""case "$PWD" in *race-{which}) while ! test -e "$FAKE/go"; do sleep 0.05; done;; esac; """

    def meanwhile(self, orch, *steps):
        """Run it, and take these steps one after the other: what has to be the case, and what is done then."""
        async def run():
            job = asyncio.create_task(orch.execute())
            for when, do in steps:
                while not when(orch.s):
                    self.assertFalse(job.done(), orch.s["error"])
                    await asyncio.sleep(0.02)
                do()
            await within(job, 40)
        asyncio.run(run())
        return orch.s

    def take(self, orch, pick, **more):
        return lambda: orch.submit("answer", json.dumps({"group": pick.rpartition("-")[0], "ok": True, "pick": pick, **more}))

    def test_what_is_said_meanwhile_reaches_all_of_them(self):
        orch = self.line_up(goal=self.goal(self.hold()))
        self.replies(steer=[{"reply": "Both of them know.", "allow": [], "efforts": [], "remove": [], "change": [], "decisions": [], "ask": [], "builders": "SH: echo blue >> colour.txt"}])
        busy = lambda s: len(orch.jobs) == 2 and len(self.told("You build the whole first version")) == 2
        again = lambda s: [len(t["spans"]) for t in s["tasks"]] == [2, 2]
        ready = lambda s: all(t["way"]["ready"] for t in s["tasks"])
        s = self.meanwhile(orch, (busy, lambda: orch.submit("message", "It has to be blue", "Bo")), (again, (self.fake / "go").touch), (ready, self.take(orch, "race-a")))
        self.assertEqual((s["status"], (self.root / "colour.txt").read_text(), self.status(s)), ("done", "blue\n", {"race-a": "done", "race-b": "cancelled"}), s["error"])
        self.assertIn("Later request from the user: Bo, a teammate of the user, says: It has to be blue", s["goal"])
        self.assertEqual(len(self.told("While you were building, the user has said something that matters for your version")), 2)
        self.assertEqual({"team", "tasks", "builders"} & {*P.racing(P.STEER)["required"]}, {"builders"})  # there is nothing to split up yet

    def test_it_goes_on_after_it_was_stopped(self):
        """What was picked stays picked, and what was put aside doesn't come back."""
        orch = self.line_up(goal=self.goal(self.hold("a")))

        async def run():
            job = asyncio.create_task(orch.execute())
            while len(orch.jobs) < 2:
                await asyncio.sleep(0.02)
            orch.submit("answer", json.dumps({"group": "race", "ok": True, "pick": "race-a"}))
            while self.status(orch.s)["race-b"] != "cancelled":
                await asyncio.sleep(0.02)
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)
        asyncio.run(run())
        (self.fake / "go").touch()
        state = json.loads(json.dumps(orch.s))
        O.ready_to_resume(state)
        self.assertEqual((state["status"], self.status(state)), ("running", {"race-a": "pending", "race-b": "cancelled"}))
        self.store.close()
        self.store = Store(runs_dir(self.root) / state["id"], state)
        self.stores.append(self.store)
        s = self.go(Orchestrator(self.root, config.load(self.root), self.store))
        self.assertEqual((s["status"], self.who()[:1], self.status(s), s["race"]["rest"]), ("done", ["race-a"], {"race-a": "done", "race-b": "cancelled"}, "nothing"), s["error"])

    def test_it_was_stopped_before_anyone_picked(self):
        orch = self.line_up()

        async def run():
            job = asyncio.create_task(orch.execute())
            while not orch.s["asks"]:
                await asyncio.sleep(0.02)
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)
        asyncio.run(run())
        self.assertEqual((orch.s["orchestrator"], self.told("You are the orchestrator")), ("opus", []))  # one sees who leads, also before it has had anything to do
        state = json.loads(json.dumps(orch.s))
        O.ready_to_resume(state)
        self.store.close()
        self.store = Store(runs_dir(self.root) / state["id"], state)
        self.stores.append(self.store)
        s, _ = self.choose(Orchestrator(self.root, config.load(self.root), self.store), {"ok": True, "pick": "race-b"})
        self.assertEqual((s["status"], {*self.who()}, self.status(s)), ("done", {"race-b"}, {"race-a": "cancelled", "race-b": "done"}), s["error"])

    def test_what_comes_next_cannot_be_planned(self):
        """Then the version they have is the result, which is better than nothing."""
        s, _ = self.choose(self.line_up(rest={**REST, "tasks": [{"id": "x"}]}), {"ok": True, "pick": "race-b"})
        self.assertEqual((s["status"], self.who(), s["race"]["rest"], bool(s["landed"])), ("done", ["race-b"], "failed", True), s["error"])
        self.assertIn("so the version you have is the result", " ".join(self.says("warn")))
        self.assertIn("What was wrong with your last answer", self.told("Find out what comes next")[1])

    def test_there_is_no_time_for_more(self):
        s, _ = self.choose(self.line_up(minutes=11), {"ok": True, "pick": "race-b"})
        self.assertEqual((s["status"], self.who(), s["race"]["rest"], self.told("Find out what comes next")), ("done", ["race-b"], "skipped", []), s["error"])
        self.assertRegex(self.told("You build the whole first version")[0], r"- It's \d\d:\d\d now, and everything has to be finished at \d\d:\d\d\. So be done with this by \d\d:\d\d")

    def test_its_check_keeps_failing(self):
        """It can still be worth looking at, so it's shown, and the review hears about it."""
        s, asked = self.choose(self.line_up(goal=self.goal(check="sh never.sh"), max_revisions=1), {"ok": True, "pick": "race-b"})
        self.assertEqual(asked[0][1], [("race-a", True, "deciding"), ("race-b", True, "deciding")])
        self.assertIn("FAILED, also after 1 corrections", next(p for p in self.told("Design the tests") if "Under test" in p))

    def test_its_time_is_over(self):
        """What there is by then counts, because the team needs the rest of the time."""
        orch = self.line_up(goal=self.goal(after="; sleep 300"), minutes=60)
        with mock.patch.object(race.Race, "longest", lambda self, t: float("inf") if mainline.there(t) else 0.05):
            s, asked = self.choose(orch, {"ok": True, "pick": "race-b"})
        self.assertEqual((s["status"], self.who(), [x for x in self.says("warn") if "its time is over" in x]), ("done", ["race-b"], ["its time is over, so what there is now counts"] * 2), s["error"])
        left = lambda minutes, t={"race": True}: (orch.s.update(deadline=time.time() + minutes * 60), round(orch.longest(t), 1))[1]
        self.assertEqual((left(60), left(24), left(13), left(8), left(5), left(60, {}), left(60, {"race": True, "sha": "x"})), (31.5, 12.6, 7.0, 2.0, 1.5, float("inf"), float("inf")))

    def test_someone_is_taken_off_the_team(self):
        """The others build one too, so nobody has to go on with theirs. The last one's goes to somebody else."""
        orch = self.line_up(goal=self.goal(self.hold()))
        started = lambda s: len(self.told("You build the whole first version")) == 2
        gone = lambda s: self.status(s)["race-a"] == "cancelled"
        s = self.meanwhile(orch, (started, lambda: orch.submit("team", json.dumps({"op": "remove", "id": "builder"}))), (gone, lambda: orch.submit("team", json.dumps({"op": "add", "role": "Helper", "model": "sonnet"}))),
                           (lambda s: "helper" in self.crew(s), (self.fake / "go").touch))
        self.assertEqual((s["status"], self.who(), self.status(s), self.says("ask")), ("done", ["race-b"], {"race-a": "cancelled", "race-b": "done"}, []), s["error"])
        self.assertEqual(self.told("I added"), [])  # there is nothing to give them yet, and they are asked about what comes next
        self.assertIn("Helper", self.told("Find out what comes next")[0])

    def test_every_merge_is_approved_by_the_user(self):
        """What they picked they have seen, so they aren't asked about it again."""
        s, _ = self.choose(self.line_up(approve="all"), {"ok": True, "pick": "race-b"})
        self.assertEqual((s["status"], self.who(), [x[:17] for x in self.says("ask")]), ("done", ["race-b"], ["Pick the one you "]), s["error"])

    def test_nothing_is_merged_before_it_was_checked(self):
        """If they have set it that way. What they said with it is done first then."""
        orch = self.line_up(merge="checked", rest={**REST, **self.MORE})
        self.replies(work=["echo darker >> who.txt"])
        s, _ = self.choose(orch, {"ok": True, "pick": "race-b", "text": "darker"})
        self.assertEqual((s["status"], self.who(), (self.root / "more.txt").read_text()), ("done", ["race-b", "darker"], "race-b\ndarker\n"), s["error"])
        kinds = [e["kind"] for e in self.store.events if e["task"] == "race-b"]
        self.assertLess(kinds.index("test"), kinds.index("done"))

    def test_several_orchestrators(self):
        orch = self.line_up(rest={**REST, **self.MORE})
        orch.s["leads"] = [{"id": "orchestrator-2", "area": "Backend", "agent": "astra", "effort": "", "instructions": "", "only": [], "by": "user", "on": ""}]
        self.replies(part=[{"ready": True, "says": "all good"}], review=[{**OK, "tell": []}], final=[{**DONE, "tell": []}])
        s, _ = self.choose(orch, {"ok": True, "pick": "race-b"})
        self.assertEqual((s["status"], self.who(), self.status(s)["more"]), ("done", ["race-b"], "done"), s["error"])

    def test_who_builds(self):
        def models(**kw):
            orch = self.line_up(**kw)
            orch.line_up()
            return [t["agent"] for t in orch.s["tasks"]]
        self.assertEqual((models(many=3), models(many=3, on=["sonnet"]), models(many=2, on=["fable", "fable"]), models(many=1)), (["opus", "astra", "grok"], ["sonnet", "opus", "astra"], ["fable", "fable"], ["opus"]))
        self.assertEqual(models(many=2, only=["sonnet"]), ["sonnet", "sonnet"])  # the same one twice is still two ideas
        self.assertEqual(models(many=2, on=["fable"], only=["sonnet"]), ["sonnet", "sonnet"])  # what may not be used isn't
        for bad, why in (("x", "can't be read"), ("[]", "can't be read"), ("{}", "say what to build"), ('{"text": " "}', "say what to build"), ('{"text": "x", "many": 0}', "up to 3"), ('{"text": "x", "many": true}', "up to 3"), ('{"text": "x", "many": 4}', "up to 3"),
                         ('{"text": "x", "on": 3}', "can't be read"), ('{"text": "x", "on": ["a", "b", "c", "d"]}', "up to 3")):
            with self.assertRaisesRegex(ValueError, why):
                race.tidy(bad)
        self.assertEqual(race.tidy('{"text": " x ", "on": ["a", "b"], "many": 1}'), {"text": "x", "many": 2, "on": ["a", "b"]})

    def test_what_a_note_says_about_it(self):
        say = lambda text: race.commands(f"Built it.\n\n{text}")
        for text, expected in (("Setup: npm install\nStart: npm start\nCheck: npm test", {"setup": "npm install", "start": "npm start", "check": "npm test"}),
                               ("**Setup:** `npm install`\n- **Start:** `npm run dev -- --port $PORT` (serves it)\n* Check: none", {"setup": "npm install", "start": "npm run dev -- --port $PORT", "check": ""}),
                               ("Start: open index.html\nSetup: None needed.\nCheck: node --test", {"start": "", "setup": "", "check": "node --test"}),
                               ("Setup: <pip install -r requirements.txt>\nStart: $ python app.py (on PORT)\nCheck: n/a", {"setup": "pip install -r requirements.txt", "start": "python app.py", "check": ""}),
                               ("nothing of that", {}), ("Setup:\nStart:\nCheck:", {"setup": "", "start": "", "check": ""}), ("Start: ./index.html", {"start": ""}), ("Start: node notes.js", {"start": "node notes.js"}),
                               ("Check: (cd web && npm test)", {"check": "(cd web && npm test)"}), ("1. Setup: npm ci\n2. Start: node a.js", {"setup": "npm ci", "start": "node a.js"}),
                               ("Setup:\n```bash\n# once\nnpm install\n$ npm run build\n```\nStart:\n\n`npm start`\nCheck: none", {"setup": "npm install && npm run build", "start": "npm start", "check": ""}),
                               ("Setup:\nThere is nothing to install.\nStart:\n```\n```\nCheck:\n```\nnpm test", {"setup": "", "start": "", "check": ""}), ("```\nStart: PORT=$PORT node a.js\n```", {"start": "PORT=$PORT node a.js"})):
            with self.subTest(text):
                self.assertEqual(say(text), expected)

    def test_how_a_version_runs(self):
        """What you have set counts most, and then what its builder says. What nobody says stays as it was before, and if nothing was there it can often be seen."""
        orch, known, guessed = self.line_up(), {"start": "node a.js", "setup": "npm ci"}, {"start": "npm run start", "setup": "npm install"}
        was = {"conventions": "", "setup": "make", "start": "", "verify": "make check", "lint": "", "coverage": ""}
        none, page_, project = {"start": "", "setup": ""}, {"index.html": page("One")}, {"package.json": '{"scripts": {"start": "node a.js"}}'}
        for i, (note, late, mine, files_, before, how, check) in enumerate((
                ("Setup: make\nStart: node b.js\nCheck: node --test", False, {}, {}, {}, {"start": "node b.js", "setup": "make"}, "node --test"),
                ("It works.", False, {}, project, {}, guessed, ""), ("Start: none\nCheck: none", False, {}, page_, known, none, ""), ("It works.", False, {}, page_, known, none, ""),
                ("It works.", False, {"start": "node c.js", "verify": "mine"}, page_, {}, {"start": "node c.js", "setup": ""}, "mine"),
                ("Setup: make\nStart: node b.js\nCheck: node --test", False, {"setup": "npm i", "start": "node c.js", "verify": "mine"}, {}, {}, {"start": "node c.js", "setup": "npm i"}, "mine"),
                ("Setup: make\nStart: none", False, {"start": "node c.js"}, {}, {}, {"start": "node c.js", "setup": "make"}, ""),
                ("It is in.", True, {}, project, known, known, "make check"), ("Setup: none\nStart: none\nCheck: none", True, {}, project, known, known, "make check"),
                ("Start: none", True, {}, page_, known, {"start": "", "setup": "npm ci"}, "make check"), ("It is in.", True, {}, page_, {}, {"start": "", "setup": "make"}, "make check"),
                ("It is in.", True, {}, project, {}, guessed, "make check"), ("Setup: npm i", True, {}, project, known, {"start": "node a.js", "setup": "npm i"}, "make check"),
                ("Setup: none\nStart: node b.js\nCheck: node --test", True, {}, project, known, {"start": "node b.js", "setup": ""}, "node --test"),
                ("Check: node --test", True, {"verify": "mine"}, project, known, known, "mine"))):
            with self.subTest(note, i=i):
                wt = self.tmp / f"v{i}"
                wt.mkdir()
                for name, text in files_.items():
                    (wt / name).write_text(text)
                place.know(self.root, **{"start": "", "setup": "", "t": None, **before, **({"t": 1.0} if before else {})})
                orch.cfg.project.update({"setup": "", "start": "", "verify": "", **mine})
                orch.s["plan"] = {**was, **{k: v for k, v in mine.items()}}
                t = {"note": note, "late": late, "verify": mine.get("verify", "make check" if late else "")}
                orch.heed(t, wt)
                self.assertEqual((t["how"], t["verify"]), ({**how, "ok": True}, check))
                t["verify"] += "corrected"  # by the orchestrator, because the command was wrong. Its builder says the same again
                orch.heed(t, wt)
                self.assertEqual(t["verify"], check + "corrected")

    def test_the_next_version(self):
        """It goes on from what is there. Its builders hear how that runs, and what they don't mention stays as it was."""
        self.replies(plan=[plan(task("a", "SH: echo 1 > notes.conf"), setup="true", start="cat notes.conf", verify="test -f notes.conf")])
        self.assertEqual(self.go(self.make())["status"], "done")
        s, _ = self.choose(self.line_up(goal="""More.\nSH: test -e who.txt || basename "$PWD" > who.txt; echo 'It is in.' > note.tmp"""), {"ok": True, "pick": "race-b"})
        self.assertEqual((s["status"], self.who(), {k: s["plan"][k] for k in ("setup", "start", "verify")}), ("done", ["race-b"], {"setup": "true", "start": "cat notes.conf", "verify": "test -f notes.conf"}), s["error"])
        self.assertEqual((P_known(self.root)["start"], [c["command"] for c in s["checks"] if c["what"] == "check"]), ("cat notes.conf", ["test -f notes.conf"] * 2))
        told = [p for p in self.told("You build the whole next version of a product") if p.startswith("You build")]
        self.assertEqual((len(told), self.told("You build the whole first version")), (2, []))
        for p in told:
            self.assertIn("So far the product is set up with `true`, started with `cat notes.conf` and checked with `test -f notes.conf`.", p)
            self.assertIn("- It stays the same product.", p)
            self.assertNotIn("the one you are quickest and surest with", p)
        self.assertIn("Several agents have each built the whole next version", self.told("Find out what comes next")[0])
        self.assertTrue(self.told("What worked in the product before has to work in it too"))  # whoever tests and reviews it hears that
        self.assertIn("Build the next version", self.git("log", "--format=%s"))

    def test_the_product_runs_until_the_next_one_is_in(self):
        """How the new version is started only counts once it's the product. Until then the old one goes on as it is."""
        place.know(self.root, start="cat old.conf", setup="", t=1.0)
        seen = self.tmp / "seen.json"
        orch = self.line_up(1, goal="More.\nSH: echo x > new.conf; printf 'Setup: true\\nStart: cat new.conf\\nCheck: none\\n' > note.tmp", merge="checked")
        self.replies(review=[{"SH": f"cp '{(self.root / '.agentos' / 'product.json').as_posix()}' '{seen.as_posix()}'", **OK}], tests=[tests("tests/a.sh", "test -f new.conf", "sh tests/a.sh")])
        s = self.go(orch)
        self.assertEqual((s["status"], json.loads(seen.read_text())["start"], P_known(self.root)), ("done", "cat old.conf", {"start": "cat new.conf", "setup": "true"}), s["error"])

    def test_notes_are_no_product_yet(self):
        """What someone brings along is for the first version. It's the next one as soon as there is anything that was built."""
        for name, there in (("README.md", False), ("docs/brief.md", False), ("assets/logo.PNG", False), ("trees.csv", False), (".gitignore", False), (".github/workflows/a.yml", False), ("web/index.html", True)):
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text("x")
            self.git("add", "-f", name)
            self.git("commit", "-qm", name)
            orch = self.line_up(1)
            orch.s["integ"] = "HEAD"  # which has a branch of its own as soon as it runs
            orch.line_up()
            t = orch.s["tasks"][0]
            self.assertEqual((booth.built(self.root, "HEAD"), t["late"], t["title"], t["commit"]), (there, there, *(("Next version", "Build the next version") if there else ("First version", "Build the first version"))), name)
        self.assertIn("If there are notes, data or pictures in it, they are for this, so look at them first.", P.race("", "", "", "", 0, 1, "", False))

    def test_the_check_that_was_set(self):
        """It's the user's, so every version has to pass it, whatever its builder says. And it stays."""
        (self.root / ".agentos").mkdir(exist_ok=True)
        (self.root / ".agentos" / "config.toml").write_text('[project]\nverify = "test -f who.txt && test -f index.html"\n')
        s, _ = self.choose(self.line_up(goal=self.goal(check="none")), {"ok": True, "pick": "race-b"})
        mine = "test -f who.txt && test -f index.html"
        self.assertEqual((s["status"], s["plan"]["verify"], [c["command"] for c in s["checks"] if c["what"] == "check"], mine in [c["command"] for c in s["checks"] if c["what"] == "combined"]), ("done", mine, [mine] * 2, True), s["error"])
        self.assertIn(f"The user wants it checked with `{mine}`. That has to work with your version too.", self.told("You build the whole first version")[0])

    def test_without_anyone_to_ask(self):
        """With --yes the orchestrator picks right away."""
        self.replies(pick=[{"pick": "race-b", "why": ""}])
        s = self.go(self.line_up(auto=True))
        self.assertEqual((s["status"], self.who(), s["chat"][0]["text"]), ("done", ["race-b"], "So that it goes on, I took version 2, by astra."), s["error"])


class SketchTests(Base):
    """Clickable drafts of an idea by different models, before anything is built."""

    def setUp(self):
        super().setUp()
        g.ensure_commit(self.root)
        g.add_excludes(self.root)
        self.cfg = config.load(self.root)
        self.cfg.checks["browser"] = "auto"
        self.store = Store(runs_dir(self.root) / "x", new_state(self.root, "", None))
        self.stores.append(self.store)
        self.said, self.drawn = [], 0
        self.dash = Dashboard(self.store, 0, lambda *a: self.said.append(a))
        self.dash.at(self.root)
        self.dash.config = lambda: self.cfg
        self.addCleanup(self.dash.close)
        look = mock.patch.object(eyes.Eyes, "look", glimpse)
        look.start()
        self.addCleanup(look.stop)

    def draws(self, text):
        """A command for an agent that draws this page."""
        self.drawn += 1
        (self.tmp / f"drawn-{self.drawn}").write_text(text)
        return f"cp '{(self.tmp / f'drawn-{self.drawn}').as_posix()}' sketch.html"

    def work(self, *commands):
        for p in self.fake.glob("work.*"):
            p.unlink()
        self.replies(work=[*commands])

    def do(self, op, **kw):
        return self.dash.sketches.do({"op": op, **kw}, "Ana")

    def until(self, done=lambda s: all(i["state"] != "busy" for i in s["items"]), wait=40):
        """The newest set, as soon as that is so. By default that is when all of them are finished."""
        end = time.time() + wait
        while True:
            seen = self.dash.sketches.view()
            if seen and done(seen[0]):
                return seen[0]
            self.assertLess(time.time(), end, seen)
            time.sleep(0.02)

    def clean(self):
        while self.dash.sketches.jobs:  # a sketch is there a moment before everything around it is tidied up
            time.sleep(0.02)
        return self.git("status", "--porcelain"), len(self.git("worktree", "list").splitlines()), self.git("branch", "--format=%(refname:short)")

    def test_three_that_differ(self):
        before = self.git("rev-parse", "HEAD")
        self.work(self.draws(page("Shift swap")))
        self.do("new", text="  Nurses   swap shifts\n with one tap ")
        s = self.until()
        self.assertEqual((s["text"], s["by"], [(i["n"], i["as"], i["state"], i["title"], i["errors"], i["error"]) for i in s["items"]]), ("Nurses swap shifts\nwith one tap", "Ana", [(n, name, "ready", "Shift swap", [], "") for n, name in ((1, "Clear"), (2, "Bold"), (3, "Simple"))]))
        calls = [c["prompt"] for c in self.calls()]
        self.assertEqual((len({i["agent"] for i in s["items"]}), len(calls), len(set(calls))), (3, 3, 3))  # three models, each with a direction of its own
        self.assertTrue(all("Nurses swap shifts" in p for p in calls))
        self.assertEqual((self.git("rev-parse", "HEAD"), self.clean()), (before, ("", 1, "main")))  # the project is as it was
        self.assertEqual(eyes.Album(self.root).picture(s["items"][0]["sha"], "phone"), b"Shift swap on phone")
        self.assertEqual(self.dash.live.view(True)["pictures"], [])  # those aren't versions of the product
        see = ",".join(f"sketch:{s['id']}/{n}" for n in (1, 2, 3, 4))
        end = time.time() + 30
        while len(v := self.dash.live.view(True, see)["views"]) < 3 or any(x["state"] != "on" for x in v.values()):
            self.assertLess(time.time(), end, v)
            time.sleep(0.02)
        self.assertEqual([b"<title>Shift swap</title>" in fetch(x["url"] + "/")[2] for x in v.values()], [True] * 3)

    def test_one_with_errors_is_sent_back_once(self):
        self.work(self.draws(page("Swapper", "<!-- error: nope is not defined -->")), self.draws(page("Swapper 2")), self.draws(page("Swapper 3", "<!-- blank -->")))
        self.do("new", text="Nurses", many=1)
        s = self.until()
        self.assertEqual((s["items"][0]["title"], s["items"][0]["errors"], s["items"][0]["wrong"], len(self.calls())), ("Swapper 2", [], "", 2))
        self.assertIn("nope is not defined", self.calls()[1]["prompt"])
        self.do("more", id=s["id"], many=1, text="darker")
        item = self.until(lambda s: len(s["items"]) == 2 and s["items"][1]["state"] != "busy")["items"][1]
        self.assertEqual((item["n"], item["as"], item["state"], item["asked"], "stays empty" in item["wrong"], len(self.calls())), (2, "Bold", "ready", ["darker"], True, 4))  # the user decides what it's worth
        self.assertIn("darker", self.calls()[2]["prompt"])
        self.work(self.draws(page("Swapper", "<!-- error: nope is not defined -->")))
        self.do("more", id=s["id"], many=1)
        item = self.until(lambda s: len(s["items"]) == 3 and s["items"][2]["state"] != "busy")["items"][2]
        self.assertEqual((item["title"], item["errors"], "nope" in item["wrong"]), ("Swapper", ["nope is not defined"], True))  # someone drew that one before, so there was nothing to look at

    def test_change_one(self):
        self.work(self.draws(page("One")))
        self.do("new", text="Nurses", many=2)
        s = self.until()
        was = s["items"]
        self.work("echo '<p>larger</p>' >> sketch.html")
        self.do("change", id=s["id"], n=1, text="make it larger", pin={"kind": "button", "words": "Go", "selector": "body > button", "html": "<button>Go</button>", "page": "/"})
        with self.assertRaisesRegex(ValueError, "already"):
            self.do("change", id=s["id"], n=1, text="and green")
        s = self.until()
        self.assertEqual((s["items"][0]["state"], s["items"][0]["sha"] != was[0]["sha"], s["items"][1], s["items"][0]["asked"]), ("ready", True, was[1], ["make it larger"]))
        self.assertTrue((self.root / ".agentos" / "sketches" / s["id"] / "1" / "index.html").read_text().endswith("<p>larger</p>\n"))
        prompt = self.calls()[-1]["prompt"]
        for part in ('the button "Go"', "make it larger", "`body > button`"):
            self.assertIn(part, prompt)
        self.work("true")
        self.do("change", id=s["id"], n=1, text="green")
        s = self.until()
        self.assertEqual((s["items"][0]["state"], s["items"][0]["error"].partition(": ")[2]), ("ready", "it changed nothing"))  # it stays as it was

    def test_change_one_while_the_others_are_still_being_made(self):
        self.work(f'test "$(basename "$PWD")" = sketch-1 || while ! test -e "$FAKE/go"; do sleep 0.05; done; {self.draws(page("One"))}')
        sid = self.do("new", text="Nurses", many=2)[0]["id"]
        self.until(lambda s: s["items"][0]["state"] == "ready")
        self.work('while ! test -e "$FAKE/go-2"; do sleep 0.05; done; echo "<p>larger</p>" >> sketch.html')
        self.do("change", id=sid, n=1, text="larger")
        (self.fake / "go").touch()
        self.until(lambda s: s["items"][1]["state"] == "ready")
        while len(self.dash.sketches.jobs) > 1:
            time.sleep(0.02)
        self.assertEqual(self.dash.sketches.view()[0]["items"][0]["state"], "busy")  # that job is over, and this one goes on
        (self.fake / "go-2").touch()
        s = self.until()
        self.assertEqual([(i["state"], i["error"]) for i in s["items"]], [("ready", "")] * 2)
        self.assertIn("larger", (self.root / ".agentos" / "sketches" / sid / "1" / "index.html").read_text())

    def test_take_one(self):
        """The team builds it, with the page to look at and a picture of it."""
        (self.root / files.PLACE).mkdir(parents=True)
        (self.root / files.PLACE / "logo.png").write_bytes(b"png")
        self.work(self.draws(page("Shift swap")))
        self.do("new", text="Nurses swap shifts", many=1, files=["logo.png", "../config.toml", "gone.png", 3])
        s = self.until()
        self.assertEqual(s["files"], ["logo.png"])
        self.do("take", id=s["id"], n=1)
        (kind, text, by), = self.said
        text, names = files.split(text)
        self.assertEqual((kind, by, names, self.dash.sketches.view()[0]["taken"]), ("message", "Ana", ["sketch.html", "sketch.jpg", "logo.png"], 1))
        self.assertEqual(((self.root / files.PLACE / "sketch.html").read_text(), (self.root / files.PLACE / "sketch.jpg").read_bytes()), (page("Shift swap"), b"Shift swap on desk"))
        for part in ("Nurses swap shifts", "sketch.html", "Shift swap"):
            self.assertIn(part, text)

    def test_what_is_refused(self):
        self.work("sleep 30")
        for d, why in (({"op": "new", "text": " \n "}, "say what"), ({"op": "take", "id": "x", "n": 1}, "no such sketch"), ({"op": "dance"}, "no such sketch"), ({}, "no such sketch")):
            with self.assertRaisesRegex(ValueError, why):
                self.dash.sketches.do(d)
        sid = self.do("new", text="Nurses", many=99)[0]["id"]
        self.assertEqual(len(self.dash.sketches.view()[0]["items"]), sketch.MOST)
        for d, why in (({"op": "take", "n": 1}, "isn't ready"), ({"op": "take", "n": 9}, "no such sketch"), ({"op": "change", "n": 1, "text": "x"}, "already"), ({"op": "change", "n": "1", "text": "x"}, "no such sketch"), ({"op": "dance", "n": 1}, "unknown")):
            with self.assertRaisesRegex(ValueError, why):
                self.dash.sketches.do({"id": sid, **d})
        self.do("more", id=sid, many=4)
        self.do("more", id=sid, many=4)
        with self.assertRaisesRegex(ValueError, "enough for one idea"):
            self.do("more", id=sid, many=1)
        began = time.time()
        self.do("stop", id=sid)
        s = self.until()
        self.assertLess(time.time() - began, 15)
        self.assertEqual({(i["state"], i["error"]) for i in s["items"]}, {("failed", "it was stopped")})
        with self.assertRaisesRegex(ValueError, "what should change"):
            self.do("change", id=sid, n=1, text=" ")
        self.do("drop", id=sid)
        self.assertEqual((self.dash.sketches.view(), [*(self.root / ".agentos" / "sketches").iterdir()]), ([], []))

    def test_when_nothing_came_of_it(self):
        """Another model has a go, and if nobody can, it says so, and it can be tried again."""
        (self.fake / "claude.fail").write_text("out of order")
        self.work("true")
        self.do("new", text="Nurses", many=1)
        s = self.until()
        self.assertEqual((s["items"][0]["state"], s["items"][0]["sha"]), ("failed", ""))
        self.assertRegex(s["items"][0]["error"], r"^\w+: ")
        self.assertGreater(len({c["cli"] for c in self.calls()}), 1)
        with self.assertRaisesRegex(ValueError, "isn't ready"):  # there is nothing to change
            self.do("change", id=s["id"], n=1, text="greener")
        self.work(self.draws(page("There")))
        self.do("again", id=s["id"], n=1)
        self.assertEqual([self.until()["items"][0][k] for k in ("title", "error")], ["There", ""])
        self.assertEqual(self.clean(), ("", 1, "main"))

    def test_kept_for_next_time(self):
        self.work(self.draws(page("One")))
        with mock.patch.object(sketch, "KEPT", 2):
            ids = [self.do("new", text=f"Idea {n}", many=1)[0]["id"] for n in range(3)]
            self.until()
            self.clean()
        home = self.root / ".agentos" / "sketches"
        self.assertEqual({p.name for p in home.iterdir()}, {*ids[1:]})  # the oldest is gone
        path = home / ids[2] / "sketch.json"
        s = json.loads(path.read_text())
        s["items"] += [{**s["items"][0], "n": 2, "state": "busy"}, {**s["items"][0], "n": 3, "state": "busy", "sha": ""}]  # AgentOS was closed in the middle of it
        path.write_text(json.dumps(s))
        (home / "broken").mkdir()
        (home / "broken" / "sketch.json").write_text("{")
        again = sketch.Sketches(self.root, self.dash.config).view()
        self.assertEqual(({x["id"] for x in again}, [(i["state"], i["error"]) for x in again if x["id"] == ids[2] for i in x["items"]]), ({*ids[1:]}, [("ready", ""), ("ready", ""), ("failed", "it was stopped")]))


class ProductAccessTests(ShareTests):
    """Who may see the product and the sketches, and who may say what should change."""
    for name in [n for n in vars(ShareTests) if n.startswith("test_")]:
        locals()[name] = None  # those have run
    del name

    def setUp(self):
        super().setUp()
        self.sent, self.sha = [], commit_files(self, index_DOT_html=page("One"))
        for what in (mock.patch.object(eyes.Eyes, "look", glimpse), mock.patch.object(live, "BEAT", 0.05)):
            what.start()
            self.addCleanup(what.stop)
        self.dash = self.dashboard(self.sent)
        self.dash.at(self.root)
        self.dash.share._open_tunnel = lambda port: f"http://127.0.0.1:{port}"
        self.dash.share.start("internet")
        self.bo, self.jury = (self.enter(self.dash.share.state[k], n) for k, n in (("team", "Bo"), ("watch", "Jury")))

    def picture(self, link, **q):
        base, token = link.split("/#")
        status, head, body = fetch(f"{base}/api/picture?{urllib.parse.urlencode(q)}", X_Token=token)
        return status, head["content-type"].split(";")[0], body

    def test_who_sees_it(self):
        until = time.time() + 30
        while not (d := self.call(self.dash.url, "/api/state?since=0&see=")["product"])["pictures"]:
            self.assertLess(time.time(), until, d)
            time.sleep(0.02)
        self.assertEqual((d["main"]["state"], d["main"]["sha"], d["main"]["url"].startswith("http://127.0.0.1:"), d["sketches"]), ("on", self.sha, True, []))
        self.assertNotIn("product", self.call(self.dash.url, "/api/state?since=0"))  # only a page that shows it asks for it
        guest = self.call(self.bo, f"/api/state?since=0&see=at:{self.sha}")["product"]
        self.assertEqual(({"url", "log", "how"} & {*guest["main"]}, guest["views"], guest["pictures"]), (set(), {}, d["pictures"]))  # it only runs on the host's computer, so they get pictures
        self.assertNotIn("product", self.call(self.jury, "/api/state?since=0&see="))
        for link in (self.dash.url, self.bo):
            self.assertEqual(self.picture(link, sha=self.sha, size="desk"), (200, "image/jpeg", b"One on desk"))
            self.assertEqual(json.loads(self.picture(link, sha=self.sha, map="phone")[2])[0]["words"], "One")
            self.assertEqual([self.picture(link, **q)[0] for q in ({}, {"sha": self.sha}, {"sha": "../../config", "size": "desk"}, {"sha": "0" * 40, "size": "desk"})], [404] * 4)
        self.assertEqual(self.picture(self.jury, sha=self.sha, size="desk")[0], 403)
        self.assertEqual(self.picture(self.jury.split("#")[0] + "#nope", sha=self.sha, size="desk")[0], 403)

    def test_who_may_change_it(self):
        what = pin("  make it bigger  ", 3, file="src/App.tsx:3", component="App")[1]
        self.call(self.bo, "/api/pin", text=what, name="Bo")
        kind, text, by = self.sent[-1]
        self.assertEqual((kind, by, pins.tidy(text) == pins.tidy(what), pins.tidy(text)["file"]), ("pin", "Bo", True, "src/App.tsx:3"))  # it arrives complete
        self.call(self.dash.url, "/api/pin", text=what)
        self.assertEqual(self.sent[-1][2], "")
        for bad in ("{", "", json.dumps({"text": ""})):
            self.refused(400, self.bo, "/api/pin", text=bad)
        for path, body in (("/api/pin", {"text": what}), ("/api/sketch", {"op": "new", "text": "x"}), ("/api/product", {"op": "off"})):
            self.refused(403, self.jury, path, body=body)
        for op in ("how", "find", "again", "on", "off"):
            self.refused(403, self.bo, "/api/product", body={"op": op, "start": "touch never"})
        self.assertEqual(place.known(self.root), {})
        self.assertEqual(self.call(self.dash.url, "/api/product", body={"op": "off"})["on"], False)
        self.assertEqual(len(self.sent), 2)

    def test_who_may_start_a_race(self):
        """Nobody looks at a plan before it starts, so that takes the same permission as saying that a plan is good."""
        what = lambda **kw: json.dumps({"text": "Nurses swap shifts", "many": 2, "on": ["opus", "sonnet"], **kw})
        self.refused(404, self.dash.url, "/api/race", text=what())  # there is a run already
        self.assertRaises(ValueError, self.dash.entry, {"many": 1}, "x")
        self.dash.lobby = {"models": {"opus": "", "sonnet": "", "astra": ""}}
        self.dash.files = self.tmp / "sent"
        self.dash.files.mkdir()
        (self.dash.files / "plan.md").write_text("A plan")
        self.call(self.bo, "/api/race", body={"text": what(), "files": ["plan.md"]}, name="Bo")
        kind, text, by = self.sent[-1]
        said = race.tidy(text)
        self.assertEqual((kind, by, said["many"], said["on"], files.split(said["text"])), ("race", "Bo", 2, ["opus", "sonnet"], ("Nurses swap shifts", ["plan.md"])))
        self.call(self.dash.url, "/api/race", text=what(on=[], many=1))
        self.assertEqual(race.tidy(self.sent[-1][1]), {"text": "Nurses swap shifts", "many": 1, "on": []})
        for bad in ("{", "[]", "", what(text=" "), what(many=4), what(many="2"), what(on=["opus"] * 4), what(on=["nobody"])):
            self.refused(400, self.dash.url, "/api/race", text=bad)
        self.refused(400, self.dash.url, "/api/race", body={"text": what(), "files": ["../plan.md"]})
        self.refused(403, self.jury, "/api/race", text=what())
        self.dash.share.allow(next(p for p in self.dash.share.guests.values() if p.name == "Bo").id, ["chat"])
        self.refused(403, self.bo, "/api/race", text=what())
        self.assertEqual(len(self.sent), 2)

    def test_teammates_sketch_too(self):
        (self.tmp / "drawn").write_text(page("Shift swap"))
        self.replies(work=[f"cp '{(self.tmp / 'drawn').as_posix()}' sketch.html"])
        sid = self.call(self.bo, "/api/sketch", name="Bo", body={"op": "new", "text": "Nurses swap shifts", "many": 1})[0]["id"]
        until = time.time() + 30
        while (s := self.call(self.bo, "/api/state?since=0&see=")["product"]["sketches"][0])["items"][0]["state"] == "busy":
            self.assertLess(time.time(), until, s)
            time.sleep(0.05)
        self.assertEqual((s["by"], s["items"][0]["title"]), ("Bo", "Shift swap"))
        self.refused(400, self.bo, "/api/sketch", body={"op": "take", "id": sid, "n": 7})
        self.call(self.bo, "/api/sketch", name="Bo", body={"op": "take", "id": sid, "n": 1})
        self.assertEqual((self.sent[-1][0], self.sent[-1][2], files.split(self.sent[-1][1])[1][0]), ("message", "Bo", "sketch.html"))
        person, take = next(p for p in self.dash.share.guests.values() if p.name == "Bo"), {"op": "take", "id": sid, "n": 1}
        self.refused(400, self.bo, "/api/sketch", body={**take, "race": {"many": 2}})  # there is a run already
        self.dash.lobby = {"models": {"opus": "", "sonnet": ""}}
        self.refused(400, self.bo, "/api/sketch", body={**take, "race": {"many": 9}})
        self.call(self.bo, "/api/sketch", name="Bo", body={**take, "race": {"many": 2, "on": ["sonnet", "opus"]}})
        said = race.tidy(self.sent[-1][1])
        self.assertEqual((self.sent[-1][0], self.sent[-1][2], said["on"], files.split(said["text"])[0].split("\n")[0], files.split(said["text"])[1][0][:6]), ("race", "Bo", ["sonnet", "opus"], "Nurses swap shifts", "sketch"))
        self.dash.share.allow(person.id, ["chat"])
        self.refused(403, self.bo, "/api/sketch", body={**take, "race": {"many": 2}})
        self.dash.share.allow(person.id, ["approve"])  # the host decides what each may do
        for path, body in (("/api/sketch", {"op": "drop", "id": sid}), ("/api/pin", {"text": pin("x")[1]})):
            self.refused(403, self.bo, path, body=body)
        self.assertEqual(len(self.dash.sketches.view()), 1)


class PretendTests(unittest.TestCase):
    """The product that the simulation builds. Nobody should be able to break it with what they type."""
    BRIEFS = ("Second Fridge\nA web app where neighbours post food they won't eat", "habit tracker", "An app for nurses to swap shifts quickly, please", "x", "", "<script>alert(1)</script> & \"quotes\" 'here'", "食べ物を分ける", "a" * 500, "\n\n  \n", "Make me a really great thing that does `rm` and ${this}\\n")

    def test_a_name_from_whatever_they_say(self):
        names = [pretend.name_of(b) for b in self.BRIEFS]
        self.assertEqual(names[0], "Second Fridge")
        for name in names:
            self.assertTrue(name and len(name) <= 40 and "\n" not in name, repr(name))

    def test_every_look_of_every_idea(self):
        for brief in self.BRIEFS:
            pages = [pretend.sketch(brief, n) for n in range(4)]
            self.assertEqual(len(set(pages)), 4)
            for text in pages:
                self.assertTrue(text.startswith("<!doctype html>"), text[:60])
                self.assertEqual((text.count("<script>"), text.count("</script>"), "<script>alert(1)" in text), (text.count("</script>"), text.count("<script>"), False))
                self.assertIn("viewport", text)

    def test_what_they_ask_for_is_done(self):
        """Colours, sizes and other words it knows. For anything else it makes something up, which is said."""
        for said, known in (("make it green", True), ("bigger please", True), ('say "Take it"', True), ("rethink the whole economy", False)):
            self.assertEqual(bool(pretend.understood(said)), known, said)
        for way in (0, 1, 2, None):  # a headline still fits on a phone, and small words stay as large as they are
            large, small = (pretend.wish("much larger", kind, f"1000×190 px, text {px}px", way, 1040)[0] for kind, px in (("heading", 109), ("text", 17)))
            self.assertTrue(all("px, " in c and "vw" in c for c in large if "font-size" in c), large)
            self.assertFalse([c for c in small if "vw" in c], small)


class CleanTests(Base):
    def test_sketches_and_pictures_go_too(self):
        g.ensure_commit(self.root)
        g.add_excludes(self.root)
        eyes.Album(self.root).keep("a" * 40, {"desk": glimpse(None, "http://127.0.0.1:1/"), "phone": glimpse(None, "http://127.0.0.1:1/", "phone")})
        sketched = self.root / ".agentos" / "sketches" / "x" / "1"
        sketched.mkdir(parents=True)
        (sketched / "index.html").write_text("x")
        place.know(self.root, start="npm run dev", setup="", t=1)
        home = g.worktree_home(self.root, "live")
        g.add_copy(self.root, home / "main", "HEAD")
        (home / "running-1").mkdir()
        clean = lambda: subprocess.run([sys.executable, "-m", "agentos", "clean", "--yes"], cwd=self.root, stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", timeout=60).stdout
        out = clean()
        self.assertIn("and sketches and pictures of the product:", out)
        self.assertNotIn("running-1", out)  # nothing to ask about
        self.assertEqual(([p.exists() for p in (sketched, self.root / ".agentos" / "product", home)], place.known(self.root)["start"], len(self.git("worktree", "list").splitlines())), ([False] * 3, "npm run dev", 1))
        self.assertEqual(clean().strip(), "nothing to clean")


@unittest.skipUnless(BROWSER, "needs Chrome or Edge")
class PointingTests(ShareTests):
    """In the window itself, in a real browser: the product runs in the middle, and the user says what should change by pointing at it."""
    for name in [n for n in vars(ShareTests) if n.startswith("test_")]:
        locals()[name] = None  # those have run
    del name

    HTML = page("Second Fridge", '<button style="position:absolute; left:100px; top:300px; width:220px; height:80px">{}</button>').replace("<button>Go</button>", "")

    def setUp(self):
        super().setUp()
        if hasattr(os, "geteuid") and not os.geteuid():
            os.environ["AGENTOS_BROWSER_FLAGS"] = "--no-sandbox"  # Chrome won't run as root without that
        found = mock.patch.object(desktop, "browser", return_value=BROWSER)
        found.start()
        self.addCleanup(found.stop)
        self.sent, self.sha = [], commit_files(self, index_DOT_html=self.HTML.format("Go"))
        self.dash = self.dashboard(self.sent)
        self.cfg = config.load(self.root)
        self.dash.config = lambda: self.cfg
        self.v = viewer.Viewer(BROWSER)
        self.addCleanup(self.v.close)
        self.v.start()
        self.v.ask("Emulation.setDeviceMetricsOverride", width=1440, height=900, deviceScaleFactor=1, mobile=False)

    def js(self, what):
        r = self.v.ask("Runtime.evaluate", expression=what, returnByValue=True, awaitPromise=True)
        self.assertNotIn("exceptionDetails", r, what)
        return r["result"].get("value")

    def until(self, what, wait=60):
        end = time.time() + wait
        while not (r := self.js(f"(() => {{ try {{ return {what} }} catch {{ return null }} }})()")):
            self.assertLess(time.time(), end, (what, self.js("document.body.innerText")[:1500]))
            time.sleep(0.05)
        return r

    def got(self, n):
        """What has been sent, as soon as that are this many. The window goes on before the answer is there."""
        end = time.time() + 60
        while len(self.sent) < n:
            self.assertLess(time.time(), end)
            time.sleep(0.05)
        return self.sent

    def click(self, x, y):
        """There in the product, wherever that is in the window."""
        left, top, scale = self.js("(() => { const r = $('prodscreen').getBoundingClientRect(); return [r.left, r.top, prod.scale] })()")
        for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
            self.v.ask("Input.dispatchMouseEvent", type=kind, x=left + x * scale, y=top + y * scale, button="none" if kind == "mouseMoved" else "left", clickCount=0 if kind == "mouseMoved" else 1)

    CARD = "!$('prodcard').hidden && $('prodwhat').textContent"

    def point(self, x, y):
        """Click there. Returns what the window says it is."""
        self.click(x, y)
        return self.until(self.CARD)

    def test_the_host_points_at_the_running_product(self):
        self.dash.at(self.root)
        self.v.ask("Page.navigate", url=self.dash.url)
        self.until("S && prod.d && !!document.querySelector('.views')")
        self.js("document.querySelector('.views button[data-v=product]').click()")
        self.until(f"prodView().sha === '{self.sha}' && prod.heard && !$('prodframe').hidden")
        self.js("$('prodpoint').click()")
        self.assertEqual(self.point(200, 340), "Button “Go”")
        self.v.ask("Input.insertText", text='say "Take it"')
        self.js("$('prodgo').click()")
        self.until("$('prodcard').hidden")
        (kind, text, by), = self.sent
        d = pins.tidy(text)
        self.assertEqual((kind, by, d["text"], d["ways"], d["kind"], d["words"], d["page"], d["selector"]), ("pin", "", 'say "Take it"', 1, "button", "Go", "/", "body > button"))
        commit_files(self, index_DOT_html=self.HTML.format("Take it"))  # somebody has done it
        end = time.time() + 60
        while self.point(200, 340) != "Button “Take it”":  # it's in the page by itself
            self.assertLess(time.time(), end)
            self.js("prodDrop()")
            time.sleep(0.3)
        self.js("$('prodways').click()")
        self.until("$('prodcard').hidden")
        self.assertEqual((pins.tidy(self.sent[1][1])["ways"], pins.tidy(self.sent[1][1])["text"]), (3, ""))
        self.assertEqual(self.v.seen["errors"], [])

    def test_a_teammate_points_at_a_picture_of_it(self):
        self.cfg.checks["browser"] = "auto"
        self.dash.at(self.root)
        self.dash.share._open_tunnel = lambda port: f"http://guest.localhost:{port}"
        self.dash.share.start("internet")
        base, token = self.dash.share.state["team"].split("/#")
        self.v.ask("Page.navigate", url=f"{base}/#{token}")
        self.until("$('join').open")
        self.js("$('myname').value = 'Bo'; $('join').querySelector('form').requestSubmit()")
        self.until("S && prod.d && !!document.querySelector('.views')")
        self.js("document.querySelector('.views button[data-v=product]').click()")
        self.until(f"prod.pic === '{self.sha}' && prod.map && prod.map.length")
        self.js("$('prodpoint').click()")
        self.assertEqual(self.point(200, 340), "Button “Go”")
        self.v.ask("Input.insertText", text="make it green")
        self.js("$('prodgo').click()")
        self.until("$('prodcard').hidden")
        (kind, text, by), = self.sent
        d = pins.tidy(text)
        self.assertEqual((kind, by, d["text"], d["kind"], d["words"], d["selector"]), ("pin", "Bo", "make it green", "button", "Go", "body > button"))

    def test_earlier_versions(self):
        """Each is there with its picture. One of them can be opened, and taken back."""
        new = commit_files(self, index_DOT_html=self.HTML.format("Second"))
        one = {"parent": "", "from": "", "t": 1.0, "good": True, "whole": False, "undone": False}
        self.store.state.update(status="running", commits=[{**one, "sha": self.sha, "title": "Skeleton", "task": "a"}, {**one, "sha": new, "title": "Words", "task": "b"}])
        self.store.save()
        self.dash.at(self.root)
        self.v.ask("Page.navigate", url=self.dash.url)
        self.until(f"S && prod.d && prod.d.main?.sha === '{new}' && prod.d.pictures.some(p => p.sha === '{new}')")
        self.js("$('history').click()")
        self.assertEqual(self.until("$('versions').open && [...document.querySelectorAll('.ver')].map(v => [v.querySelector('b').textContent, v.querySelector('.was')?.tagName, [...v.querySelectorAll('.btn')].map(b => b.textContent).join()])")[:2],
                         [["Words", "BUTTON", ""], ["Skeleton", "BUTTON", "Go back to this"]])
        self.until("!!document.querySelector('.ver .was img')?.src")
        self.js("[...document.querySelectorAll('button.was')].at(-1).click()")
        self.until(f"prod.on && prodView()?.sha === '{self.sha}' && prod.heard")
        self.assertEqual(self.js("[$('versions').open, $('prodpoint').hidden, $('prodsee').selectedOptions[0].textContent]"), [False, True, "Earlier: Skeleton"])
        self.assertIn("How it was after “Skeleton”. 1 version has been merged since.", self.js("$('prodsays').textContent"))
        self.js("[...$('prodsays').querySelectorAll('button')].find(b => b.textContent === 'Go back to this').click()")
        self.assertEqual(self.sent, [])  # it asks once more
        self.js("[...$('prodsays').querySelectorAll('button')].find(b => b.textContent === 'Undo what came after?').click()")
        self.until("prod.see === 'main'")
        self.assertEqual(self.got(1), [("rollback", self.sha, "")])
        self.assertEqual(self.v.seen["errors"], [])


@unittest.skipUnless(BROWSER, "needs Chrome or Edge")
class AtWorkTests(PointingTests):
    """The window itself while there is work going on: a race for the first version, and what is in the product before it's approved."""
    for name in [n for n in vars(PointingTests) if n.startswith("test_")]:
        locals()[name] = None  # those have run
    del name

    def press(self, says, within="document"):
        """The button that says this, as soon as it can be pressed."""
        self.until(f"[...{within}.querySelectorAll('button')].filter(b => b.textContent === {json.dumps(says)} && b.getClientRects().length && !b.disabled).slice(0, 1).map(b => b.click() || 1).length")

    def now(self, **state):
        self.store.state.update(state)
        self.store.save()

    def open(self, **state):
        self.now(**state)
        self.dash.at(self.root)
        self.v.ask("Page.navigate", url=self.dash.url)
        self.until("S && prod.d && !!document.querySelector('.views')")

    def version(self, n, ready=False, **more):
        """One of two that are being built, each in its own copy of the project."""
        tid, who = f"race-{'ab'[n - 1]}", "builder" + "-2" * (n == 2)
        g.add_copy(self.root, g.worktree_home(self.root, self.store.state["id"]) / tid, "HEAD")
        return new_task(tid, f"Version {n}", "", owner=who, agent=("opus", "sonnet")[n - 1], race=True, started=True, status="deciding" if ready else "running", way={"group": "race", "n": n, "of": 2, "ready": ready, "picked": False},
                        spans=[{"owner": who, "agent": "opus", "start": time.time() - 65, "end": None}], **more)

    def race(self, *versions, **more):
        team = [{"id": t["owner"], "role": f"Builder {i + 1}", "agent": t["agent"], "effort": "", "instructions": "", "race": True} for i, t in enumerate(versions)]
        return dict(status="running", goal="Nurses swap shifts", race={"many": 2, "on": [], "rest": ""}, team=team, tasks=[*versions], **more)

    def test_what_is_in_before_it_is_approved(self):
        """Everyone sees that it's merged, and what still happens with it."""
        t0, team = time.time() - 9, [{"id": x, "role": role, "agent": "opus", "effort": "", "instructions": ""} for x, role in (("x", "Foundation engineer"), ("y", "Interface designer"), ("z", "Application engineer"))]

        def job(tid, owner, status, *phases, **more):
            return new_task(tid, f"Task {tid}", "", owner=owner, agent="opus", status=status, started=True, phases=[[what, t0 + at] for what, at in phases], spans=[{"owner": owner, "agent": "opus", "start": t0 + 1, "end": None}], **more)
        new = commit_files(self, index_DOT_html=self.HTML.format("Second"))
        one = {"parent": "", "from": "", "t": t0 + 4, "good": None, "open": True, "whole": False, "undone": False}
        tasks = [job("a", "x", "testing", ("running", 1), ("merging", 4), ("testing", 4.1), sha=self.sha), job("b", "y", "running", ("running", 1), ("merging", 5), ("running", 5.1), sha=new), job("c", "z", "merging", ("running", 1), ("merging", 7))]
        self.open(status="running", goal="Nurses swap shifts", created=t0, team=team, tasks=tasks, commits=[{**one, "sha": self.sha, "title": "Task a", "task": "a"}, {**one, "sha": new, "title": "Task b", "task": "b"}])
        self.assertEqual(self.js("crew().map(m => seatOf(m.id).querySelector('.dial small').textContent)"), ["in testing", "improving", "merging"])
        self.assertEqual(self.js("S.tasks.map(state)"), ["merged, in testing", "merged, being improved", "merging"])
        out = """[...document.querySelectorAll('.dial')].filter(d => d.getClientRects().length).flatMap(d => {
            const o = d.getBoundingClientRect(), words = document.createRange(); words.selectNodeContents(d.querySelector('small'))
            const far = b => Math.max(...[b.left, b.right].flatMap(x => [b.top, b.bottom].map(y => Math.hypot(x - o.left - o.width / 2, y - o.top - o.height / 2))))
            return [...words.getClientRects()].some(b => b.width && far(b) > o.width / 2 - 2) ? [d.textContent] : [] })"""
        self.assertEqual(self.js(out), [])  # every word is inside its dial
        self.js("$('dash').click(); board.tab = 'time'; board.key = ''; boardDraw()")
        self.until("!!document.querySelector('.plot')")
        took = self.js("[...document.querySelectorAll('.wide-table tbody tr')].map(r => r.cells[3].textContent)")
        self.assertEqual(took[1:], ["–", "–"])
        self.assertLessEqual(int(re.fullmatch(r"(?:(\d+)m )?(\d+)s", took[0])[2]), (time.time() - t0) % 60 - 3)  # not longer than it has been going on
        self.assertEqual(self.v.seen["errors"], [])

    def test_how_it_starts(self):
        """As many as one wants build what is written there, and they come into view by themselves."""
        self.dash.lobby = {**cli.choices(self.cfg), "crew": cli.who_leads(self.cfg, argparse.Namespace(orchestrators=None, orchestrator="", lead="")), "repo": "x", "team": [], "size": 0, "templates": [], "simulated": False}
        self.open(status="idle", goal="")
        self.press("Race")
        self.assertEqual(self.js("[$('racing').open, document.activeElement.id]"), [False, "text"])  # there is nothing to build yet
        self.v.ask("Input.insertText", text="Nurses swap shifts")
        self.press("Race")
        self.until("$('racing').open")
        self.assertEqual(self.js("[...document.querySelectorAll('#raceon select')].map(s => s.value)"), self.dash.lobby["race"]["on"][:self.dash.lobby["race"]["many"]])
        self.js("document.querySelector('#racemany input[value=\"1\"]').click()")
        self.assertEqual(self.js("[document.querySelectorAll('#raceon select').length, $('racenote').textContent.includes('as much of your plans')]"), [1, False])
        self.assertIn("first version", self.js("$('racehead').textContent"))
        self.assertEqual(self.js("lobby.built = true; raceDraw(); [$('racehead').textContent.includes('next version'), $('racing').textContent.includes('first version')]"), [True, False])
        self.js("document.querySelector('#racemany input[value=\"2\"]').click()")
        self.assertIn("about twice as much of your plans", self.js("$('racenote').textContent"))
        self.js("(s => { s.value = 'astra'; s.onchange() })(document.querySelectorAll('#raceon select')[1])")
        self.press("Start the race")
        (kind, text, by), = self.got(1)
        said = race.tidy(text)
        self.assertEqual((kind, said["text"], said["many"], len(said["on"]), said["on"][1]), ("race", "Nurses swap shifts", 2, 2, "astra"))
        self.until("!$('racing').open && !$('text').value")
        self.dash.lobby = None
        self.now(**self.race(self.version(1), self.version(2)))
        self.until("prod.on && prod.see === 'ways:race' && document.querySelectorAll('#prodmany .option').length === 2")
        line = "[...document.querySelectorAll('#rail .stop')].slice(0, 1).map(b => [b.lastChild.textContent, b.className])[0]"
        self.assertEqual(self.js(line), ["2 versions, 0 ready", "stop work"])
        for t in self.store.state["tasks"]:  # stopped before anyone picked one
            t["status"] = "pending"
        self.now(status="stopped", ended=time.time())
        self.until(f"{line}[0] === 'stopped'")
        self.assertEqual(self.js(line)[1].split(), ["stop"])

    def test_a_window_that_is_opened_in_between(self):
        """Whoever comes in while versions are being built sees those first. If they'd rather look at the team, it stays like that, also when the page is loaded again."""
        def again():
            self.js("window.before = 1")
            self.v.ask("Page.reload")
            self.until("!window.before && S && prod.d")
            return self.js("[prod.on, prod.see]")
        self.open(**self.race(self.version(1), self.version(2)))
        self.assertEqual(self.js("[prod.on, prod.see, document.querySelectorAll('#prodmany .option').length]"), [True, "ways:race", 2])
        self.assertEqual(again(), [True, "ways:race"])
        self.press("Team")
        self.assertEqual((self.js("prod.on"), again()), (False, [False, "main"]))
        self.now(id="another")
        self.until("S.id === 'another'")
        self.assertEqual((self.js("prod.on"), again()), (False, [True, "ways:race"]))  # nothing changes by itself, but this is another race
        self.now(tasks=[], race={})
        self.assertEqual(again(), [True, "main"])
        self.assertEqual(self.v.seen["errors"], [])

    def test_one_that_is_still_growing(self):
        """It can be seen before it's finished, and be taken like that if one says so twice. Then it stays in view until it's the product."""
        a, b = self.version(1), self.version(2)
        self.open(**self.race(a, b, commits=[{"sha": self.sha, "parent": "", "from": "", "t": 1.0, "good": True, "whole": False, "undone": False, "title": "Before", "task": "x"}]))
        self.js("prodGo('ways:race')")
        self.until("document.querySelectorAll('#prodmany .option .pane iframe').length === 2")
        self.assertIn("Both are still being built.", self.js("$('prodsays').textContent"))
        self.assertRegex(self.js("document.querySelector('#prodmany .option p').textContent"), r"^Building, 1m \d+s")
        first = "document.querySelector('#prodmany .option')"
        self.press("Take this one", first)
        self.press("Take it unfinished?", first)
        (kind, text, _), = self.got(1)
        self.assertEqual((kind, {k: v for k, v in json.loads(text).items() if v is not None}), ("answer", {"group": "race", "ok": True, "pick": "race-a"}))
        self.until("prod.see === 'task:race-a'")
        a.update(title="Build the first version", way={**a["way"], "picked": True})
        b.update(status="cancelled", aside=True)
        self.now()
        self.until("$('prodsays').textContent === 'As the Builder 1 has it right now. Nobody has checked this yet.' && !$('prodframe').hidden")
        seen = self.js("window.empty = 0; window.looking = setInterval(() => { if (!$('prodempty').hidden) window.empty++ }, 20); 1")
        new = commit_files(self, index_DOT_html=self.HTML.format("New"))
        a.update(sha=new, status="testing")
        self.now(commits=[*self.store.state["commits"], {**self.store.state["commits"][0], "sha": new, "parent": self.sha, "title": a["title"], "task": "race-a", "good": None, "open": True}])
        self.until(f"prod.see === 'main' && prodView().sha === '{new}'")
        self.assertEqual((seen, self.js("window.empty"), self.v.seen["errors"]), (1, 0, []))  # there was always something to see

    def test_the_time_to_pick_one(self):
        """One sees how long there is, can have longer, and say what is missing if none of them is right."""
        a, b = (self.version(n, True, note=f"Number {n} works.\n\nStart: none\nCheck: none") for n in (1, 2))
        ask = {"id": "7", "kind": "ways", "group": "race", "task": "race-a", "t": time.time(), "minutes": 10, "until": time.time() + 600, "turn": "", "all": True}
        self.open(**self.race(a, b, asks=[ask]))
        self.until("$('asks').textContent.includes('Both versions are ready to be tried out. The team goes on from the one you take.')")
        self.assertRegex(" ".join(self.js("$('asks').querySelector('.left').innerText").split()), r"^(10:00|9:\d\d) to pick one\. Then the orchestrator does\.$")
        self.press("I need longer", "$('asks')")
        self.assertEqual((self.got(1)[0][0], json.loads(self.sent[0][1])), ("answer", {"id": "7", "longer": True}))
        ask.update(until=None)
        self.now(asks=[{**ask, "minutes": 0}])
        self.until("$('asks').querySelector('.left').hidden")
        self.press("Look at them", "$('asks')")
        self.until("document.querySelectorAll('#prodmany .option').length === 3")
        self.assertEqual(self.js("[...document.querySelectorAll('#prodmany .option p')].map(p => p.textContent)"), ["Number 1 works.", "Number 2 works."])
        self.press("Build 2 new ones")
        self.js("document.querySelector('#prodmany textarea').value = 'Brighter'")
        self.press("Build 2 new ones")
        self.assertEqual(json.loads(self.got(2)[1][1]), {"id": "7", "group": "race", "ok": False, "text": "Brighter"})  # and nothing was sent without words
        self.press("Take this one", "document.querySelectorAll('#prodmany .option')[1]")
        self.assertEqual(json.loads(self.got(3)[2][1]), {"id": "7", "group": "race", "ok": True, "pick": "race-b"})
        self.assertEqual(self.v.seen["errors"], [])


@unittest.skipUnless(BROWSER, "needs Chrome or Edge")
class LostOnTheWayTests(PointingTests):
    """Every network loses something now and then, most of all when somebody changes to another one. The window gets over it by itself."""
    for name in [n for n in vars(PointingTests) if n.startswith("test_")]:
        locals()[name] = None
    del name

    def setUp(self):
        super().setUp()
        self.loses, self.lost = "", []  # what gets no answer for now
        real = http.server.BaseHTTPRequestHandler.parse_request

        def parse(handler):
            ok = real(handler)
            what = f"{handler.command} {handler.path} {handler.headers.get('Sec-Fetch-Dest')}" if ok else ""
            if self.loses and (self.loses(what) if callable(self.loses) else re.search(self.loses, what)):
                self.lost.append(what)
                raise ConnectionResetError
            return ok
        patched = mock.patch.object(http.server.BaseHTTPRequestHandler, "parse_request", parse)
        patched.start()
        self.addCleanup(patched.stop)

    def test_when_a_teammate_arrives(self):
        self.cfg.checks["browser"] = "auto"
        self.dash.at(self.root)
        self.dash.share._open_tunnel = lambda port: f"http://guest.localhost:{port}"
        self.dash.share.start("internet")
        base, token = self.dash.share.state["team"].split("/#")
        self.loses = "GET /api/state"
        self.v.ask("Page.navigate", url=f"{base}/#{token}")
        self.until("!$('alarm').hidden && $('alarm').textContent.startsWith(\"Can't reach the session\")")
        self.loses = "POST /api/join"
        self.until("$('join').open && $('alarm').hidden")  # it doesn't say that the link has been switched off
        self.js("$('myname').value = 'Bo'; $('join').querySelector('form').requestSubmit()")
        self.until("!$('alarm').hidden && $('alarm').textContent.startsWith(\"Can't reach the session\")")
        self.loses = "GET /api/picture"
        self.until("S && prod.d && me === 'Bo' && $('alarm').hidden && !!document.querySelector('.views')")
        self.js("document.querySelector('.views button[data-v=product]').click()")
        end = time.time() + 60
        while not all(any(x in y for y in self.lost) for x in ("size=desk", "map=desk")):
            self.assertLess(time.time(), end, self.lost)
            time.sleep(0.05)
        self.loses = ""
        self.until("prod.map && prod.map.length && $('prodstill').naturalWidth")

    def test_the_product(self):
        """What the browser shows in its place can't be talked to."""
        self.dash.at(self.root)
        self.loses = "GET / iframe"
        self.v.ask("Page.navigate", url=self.dash.url)
        self.until("S && prod.d && !!document.querySelector('.views')")
        self.js("document.querySelector('.views button[data-v=product]').click()")
        self.until("$('prodframe').loads")
        self.loses = ""
        here = "&& prod.heard && !$('prodframe').quiet && prod.n === prodView().n"
        self.until(f"prodView().sha === '{self.sha}' {here}")

        self.loses, n = "GET / iframe", self.js("$('prodframe').loads")
        sha = commit_files(self, index_DOT_html=self.HTML.format("Take it"))  # then the page loads itself again
        self.until(f"$('prodframe').quiet && $('prodframe').loads > {n}")
        self.loses = ""
        self.until(f"prodView().sha === '{sha}' {here}")
        self.js("$('prodpoint').click()")
        self.assertEqual(self.point(200, 340), "Button “Take it”")
        self.js("prodPoint(false)")

        self.loses, n = "GET / iframe", self.js("$('prodframe').loads")
        self.js("$('prodagain').click()")
        self.until(f"$('prodframe').loads === {n} + 3 && !$('prodframe').tries")  # it doesn't go on like that forever
        self.loses = ""
        self.js("$('prodagain').click()")
        self.until(f"!!prodView() {here}")
        self.js("$('prodpoint').click()")
        self.assertEqual(self.point(200, 340), "Button “Take it”")

        self.loses, n = "page.js", self.js("$('prodframe').loads")  # somebody clicks while nobody in there listens yet
        self.js("$('prodagain').click()")
        self.until(f"$('prodframe').loads > {n}")
        self.click(200, 340)
        self.assertTrue(self.js("$('prodcard').hidden && !!prod.asked"))
        self.loses = ""
        self.assertEqual(self.until(self.CARD), "Button “Take it”")

    def test_the_start_screen(self):
        home = mock.patch.object(desktop.Path, "home", return_value=self.tmp)
        home.start()
        self.addCleanup(home.stop)
        app = desktop.App()
        self.addCleanup(app.close)
        self.v.ask("Page.navigate", url=app.url)
        self.until("!$('none').hidden && $('bad').hidden")
        self.loses = "GET /api/home"
        self.js("load()")
        self.until("!$('bad').hidden && $('bad').textContent.startsWith('AgentOS has stopped')")
        self.loses = ""
        self.js("load()")
        self.until("$('bad').hidden")

    def test_a_video(self):
        """Minutes of recording aren't thrown away because of one request that gets lost, or an answer."""
        folder, parts, answer = self.tmp / "frames", [], http.server.BaseHTTPRequestHandler.send_response
        folder.mkdir()
        for n in range(2):
            self.js(f"document.body.innerHTML = '<h1>Number {n}</h1>'")
            (folder / f"{n}.jpg").write_bytes(base64.b64decode(self.v.ask("Page.captureScreenshot", format="jpeg")["data"]))

        def answers(handler, *a):
            if handler.path.endswith("/video/1") and handler.path not in parts:
                parts.append(handler.path)
                raise ConnectionResetError
            return answer(handler, *a)
        self.loses = lambda what: what not in self.lost and not re.search("document|favicon", what)  # everything, the first time
        job = {"fps": film.FPS, "width": 640, "height": 360, "strip": 40, "card": 1, "seconds": 20, "title": "Second Fridge", "tagline": "Share it", "accent": "#187", "frames": [[1, 0], [9, 1]], "words": [[2, 8, "Hi"]]}
        with mock.patch.object(http.server.BaseHTTPRequestHandler, "send_response", answers), mock.patch.object(socketserver.BaseServer, "handle_error"), mock.patch.object(film, "webm", side_effect=lambda got, *a: got):
            got = film.encode(self.v, folder, job, lambda text: None)
        self.assertEqual([ms for ms, _, _ in got], [round(n * 1000 / film.FPS) for n in range(20 * film.FPS)])
        self.assertEqual(len(parts), 1)
        self.assertTrue(all(any(x in y for y in self.lost) for x in ("/job ", "/codec ", "/0.jpg ", "/1.jpg ", "/video/0 ", "/video/2 ", "/done ")), self.lost)

    def test_a_fault_of_the_window(self):
        """Then only what it was about to draw is missing. It says so, and goes on listening."""
        self.v.ask("Page.navigate", url=self.dash.url)
        self.until("S && connected && $('alarm').hidden")
        self.js("window.was = timers; timers = () => { throw new TypeError('oops') }")
        self.until("!$('alarm').hidden && !!$('alarm').querySelector('button')")
        self.assertEqual(self.js("$('alarm').textContent"), "Something went wrong in this window. Load it again")
        n = self.js("events.length")
        self.store.event("step", "still there")
        self.until(f"events.length > {n}")
        self.js("timers = window.was")
        self.until("$('alarm').hidden && connected")
        self.js("timers = () => { throw new Error('oops') }")
        self.until("!$('alarm').hidden && !!$('alarm').querySelector('button')")
        self.js("$('alarm').querySelector('button').click()")
        self.until("!window.was && S && connected && $('alarm').hidden")


if __name__ == "__main__":
    unittest.main()
