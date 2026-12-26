import asyncio
import json
import os
import subprocess
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from agentos import config
from agentos import gitops as g
from agentos.adapters import ADAPTERS, LIMITED, OFFLINE, Turn, extract_json, run_agent, run_shell
from agentos.cli import minutes
from agentos.orchestrator import Orchestrator, Store, new_state, runs_dir
from agentos.server import Dashboard

FAKE_CLI = Path(__file__).with_name("fake_cli.py")
OK = {"verdict": "approve", "feedback": "fine"}
DONE = {"done": True, "summary": "built it", "tasks": []}


def task(tid, prompt, agent="sonnet", deps=(), verify="", commit=None):
    return {"id": tid, "title": tid.title(), "agent": agent, "prompt": prompt, "depends_on": list(deps),
            "files": [], "verify": verify, "commit": commit or f"Add {tid}"}


def plan(*tasks, verify="", setup=""):
    return {"summary": "s", "conventions": "c", "setup": setup, "verify": verify, "tasks": list(tasks)}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.fake, self.root, bin_ = self.tmp / "fake", self.tmp / "repo", self.tmp / "bin"
        for d in (self.fake, self.root, bin_):
            d.mkdir()
        for cli in ("claude", "codex", "gemini"):
            (bin_ / cli).symlink_to(FAKE_CLI)
        env = {"PATH": f"{bin_}:/usr/local/bin:/usr/bin:/bin", "FAKE": str(self.fake), "HOME": str(self.tmp),
               "XDG_CACHE_HOME": str(self.tmp / "cache"), "XDG_CONFIG_HOME": str(self.tmp / "config"),
               "GIT_CONFIG_GLOBAL": str(self.tmp / "gitconfig"), "GIT_CONFIG_NOSYSTEM": "1"}
        patch = mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.git("config", "--global", "user.name", "Dev")
        self.git("config", "--global", "user.email", "dev@example.com")
        self.git("config", "--global", "init.defaultBranch", "main")
        self.git("init", "-q")
        self.replies(review=[OK], final=[DONE], steer=[{"reply": "ok", "cancel": [], "tasks": []}])

    def git(self, *a, cwd=None):
        return subprocess.run(["git", *a], cwd=cwd or self.root, check=True, capture_output=True, text=True).stdout.strip()

    def replies(self, **kinds):
        for kind, value in kinds.items():
            (self.fake / f"{kind}.json").write_text(json.dumps(value))

    def calls(self):
        return [json.loads(x) for x in (self.fake / "calls.jsonl").read_text().splitlines()]

    def make(self, auto=True, minutes=None, **run):
        g.ensure_commit(self.root)
        g.add_excludes(self.root)
        cfg = config.load(self.root)
        cfg.run.update(run)
        state = new_state(self.root, "build a thing", minutes)
        self.store = Store(runs_dir(self.root) / state["id"], state)
        return Orchestrator(self.root, cfg, self.store, auto_approve=auto)

    def go(self, orch):
        async def main():
            await asyncio.wait_for(orch.execute(), 60)
        asyncio.run(main())
        return orch.s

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
                     review=[{"verdict": "revise", "feedback": "SH: touch reviewed"}, OK])
        s = self.go(self.make())
        self.assertEqual(s["status"], "done")
        self.assertEqual(self.by_id(s)["a"]["revisions"], 2)
        self.assertEqual(sorted(self.git("ls-files").split()), ["a.txt", "fixed", "reviewed"])
        self.assertEqual(sum("--resume" in c["args"] for c in self.calls()), 2)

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
                     final=[{"done": False, "summary": "gaps", "tasks": []}])
        s = self.go(self.make(max_revisions=0))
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
                     final=[{"done": False, "summary": "", "tasks": [task("a", "SH: echo 2 > b.txt", deps=["a"])]}, DONE])
        s = self.go(self.make())
        self.assertEqual((s["status"], s["round"], [t["id"] for t in s["tasks"]]), ("done", 1, ["a", "a-2"]))
        self.assertTrue((self.root / "b.txt").exists())

    def test_deadline_stops_open_tasks(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"), task("slow", "SH: echo 1 > s.txt; sleep 50"))])
        start = time.time()
        s = self.go(self.make(minutes=5 / 60))
        self.assertLess(time.time() - start, 20)
        t = self.by_id(s)
        self.assertEqual((s["status"], t["a"]["status"], t["slow"]["status"]), ("partial", "done", "cancelled"))
        self.assertTrue(t["slow"]["kept_branch"])

    def test_steering_adds_and_cancels(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt; sleep 30"))],
                     steer=[{"reply": "switching", "cancel": ["a"], "tasks": [task("b", "SH: echo 1 > b.txt")]}])
        orch = self.make()

        async def main():
            job = asyncio.create_task(orch.execute())
            while not orch.jobs:
                await asyncio.sleep(0.05)
            await asyncio.sleep(0.5)
            orch.submit("message", "do b instead")
            await asyncio.wait_for(job, 25)
        asyncio.run(main())
        t = self.by_id(orch.s)
        self.assertEqual((t["a"]["status"], t["b"]["status"], orch.s["status"]), ("cancelled", "done", "done"))
        self.assertEqual([c["who"] for c in orch.s["chat"]], ["you", "orchestrator"])

    def test_cancelling_during_a_merge_records_the_merge(self):
        self.replies(plan=[plan(task("a", "SH: echo 1 > a.txt"))])
        orch, real = self.make(), g.integrate

        def slow(*a):
            time.sleep(1)
            return real(*a)

        async def main():
            job = asyncio.create_task(orch.execute())
            while not orch.s["tasks"] or orch.s["tasks"][0]["status"] != "merging":
                await asyncio.sleep(0.02)
            await asyncio.sleep(0.2)
            await orch.cancel(orch.s["tasks"][0], "changed my mind")
            await asyncio.wait_for(job, 20)
        with mock.patch.object(g, "integrate", slow):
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
        asyncio.run(asyncio.wait_for(main(), 30))
        self.assertEqual((orch.s["status"], orch.s["tasks"][0]["status"]), ("stopped", "pending"))
        orch.store.save()
        store = Store.open(orch.store.path)
        store.state["status"] = "running"
        s = self.go(Orchestrator(self.root, orch.cfg, store))
        self.assertEqual(s["status"], "done")
        self.assertIn("--resume", self.calls()[-3]["args"])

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

    def test_existing_hook_is_left_alone(self):
        path = self.root / ".git/hooks/commit-msg"
        path.parent.mkdir(exist_ok=True)
        path.write_text("#!/bin/sh\n")
        self.assertIn("skipped", g.install_hook(self.root))
        self.assertEqual(path.read_text(), "#!/bin/sh\n")

    def test_first_commit_leaves_staged_files_alone(self):
        (self.root / "x").write_text("1")
        self.git("add", "x")
        self.assertTrue(g.ensure_commit(self.root))
        self.assertEqual(self.git("ls-tree", "HEAD"), "")
        self.assertEqual(self.git("status", "--porcelain"), "A  x")


class AdapterTests(Base):
    def test_readonly_and_autonomy_flags(self):
        cfg = config.load(None)
        for name, cli, readonly, guarded, yolo in [
            ("opus", "claude", "Read,Glob,Grep", "auto", "bypassPermissions"),
            ("astra", "codex", "read-only", "workspace-write", "--dangerously-bypass-approvals-and-sandbox"),
            ("neon", "gemini", "plan", "auto_edit", "yolo"),
        ]:
            def argv(**kw):
                return ADAPTERS[cli].build(cfg.agents[name], Turn("p", self.root, **kw), self.tmp)[0]
            self.assertIn(readonly, argv(readonly=True, autonomy="yolo"))
            self.assertNotIn(yolo, argv(readonly=True, autonomy="yolo"))
            self.assertIn(guarded, argv())
            self.assertIn(yolo, argv(autonomy="yolo"))

    def test_custom_command_agent(self):
        a = config.Agent("x", ["command"], command=["sh", "-c", 'cat "$1"; echo; echo done', "sh", "{prompt_file}"])
        r = asyncio.run(run_agent(a, Turn("hello {model}", self.root), lambda *a: None))
        self.assertEqual((r.ok, r.text), (True, "hello {model}\ndone"))

    def test_leftover_background_process_does_not_hang_us(self):
        start = time.time()
        ok, out = asyncio.run(run_shell("sleep 40 & echo hi", self.root))
        self.assertEqual((ok, out), (True, "hi"))
        self.assertLess(time.time() - start, 10)

    def test_timeout(self):
        ok, out = asyncio.run(run_shell("echo a; sleep 40", self.root, timeout=0.5))
        self.assertFalse(ok)
        self.assertIn("timed out", out)

    def test_error_kinds(self):
        for text in ("You've hit your session limit", "429 Too Many Requests", "RESOURCE_EXHAUSTED"):
            self.assertTrue(LIMITED.search(text), text)
        for text in ("Error: Not logged in. Run `codex login`", "API key not valid. Please pass a valid API key."):
            self.assertTrue(OFFLINE.search(text) and not LIMITED.search(text), text)

    def test_extract_json(self):
        self.assertEqual(extract_json('Sure {x}:\n```json\n{"a": {"b": 1}}\n```'), {"a": {"b": 1}})
        self.assertIsNone(extract_json("nope {"))


class MiscTests(Base):
    def test_config_errors_are_explained(self):
        for bad, msg in [({"run": {"max_paralel": 3}}, "max_paralel"), ({"run": {"autonomy": "x"}}, "guarded"),
                         ({"agents": {"z": {"cli": "zed"}}}, "zed"), ({"orchestrator": {"agent": "zz"}}, "zz"),
                         ({"run": {"max_parallel": "4"}}, "should be int"), ({"agents": {"opus": {"modle": "x"}}}, "modle")]:
            with self.assertRaisesRegex(config.ConfigError, msg):
                config.build(config._merge(config.DEFAULTS, bad))

    def test_template_is_valid(self):
        path = self.root / ".agentos/config.toml"
        path.parent.mkdir()
        path.write_text(config.TEMPLATE)
        self.assertEqual(config.load(self.root), config.build(config.DEFAULTS))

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
        self.assertEqual(got, [("message", "hi")])


if __name__ == "__main__":
    unittest.main()
