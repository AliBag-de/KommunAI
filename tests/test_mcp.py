import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from kommunai.core import KommunEngine
from kommunai import mcp
from kommunai.mcp import McpServer, record_runner, setup_client
from tests.support import paused
from tests.test_core import BRIEF, Contract as CoreContract
from tests.support import git

SRC = str(Path(__file__).resolve().parents[1] / "src")


class Mcp(CoreContract):

    def setUp(self):
        super().setUp()
        self.started = []
        self.server = self.connect()
        git(self.root, "config", "user.name", "Test")

    def connect(self, wait=0.0, grace=60.0):
        def spawn(*args):
            self.started.append(args)
            record_runner(*args, os.getpid())  # this test process stands in for the review

        return McpServer(lambda root: KommunEngine(root, drivers=self.drivers, confirm_fn=lambda _: False),
                         spawn, wait, grace)

    def runner_ends(self, round_num=1):
        mcp._review_log(self.root, "T", round_num).with_suffix(".pid").unlink()

    def tool(self, name, error=False, server=None, **args):
        reply = (server or self.server).handle({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": name, "arguments": {"project": str(self.root), **args}}})
        self.assertEqual(reply["result"]["isError"], error, reply)
        return json.loads(reply["result"]["content"][0]["text"])

    def create(self, reviewers=("claude",)):
        self.tool("new_task", task_id="T", title="Test", spec="sample file.txt", writer="codex",
                  reviewers=list(reviewers))

    def submit(self, round_num=1, sha=None, **kwargs):
        return self.tool("submit_for_review", task_id="T", agent="codex", round=round_num,
                         commit=sha or self.sha, summary="ready", **kwargs)

    def test_two_rounds_to_user(self):
        self.create()
        self.tool("start_writing", task_id="T", agent="codex")
        sent = self.submit()
        self.assertEqual((sent["state"], sent["round"]), ("RUNNING", 1))
        self.assertEqual(self.started, [(self.root, "T", 1)])
        self.assertEqual(self.sql("SELECT * FROM writer_lock"), [])
        self.check(self.review())
        done = self.tool("wait_review", task_id="T", round=1)
        self.assertEqual(done["state"], "REVIEWED")
        self.assertEqual(done["reviews"][0]["agent"], "claude")
        self.assertIn("## Findings", done["reviews"][0]["report"])

        (self.root / "fix.txt").write_text("fix\n", encoding="utf-8")
        git(self.root, "add", "fix.txt")
        git(self.root, "commit", "-qm", "fix")
        second = git(self.root, "rev-parse", "HEAD")
        self.assertEqual(self.submit(1, second)["round"], 2)
        self.check(self.engine().run_review("T", 2, timeout_sec=20))
        first, again = (call.prompt_text for call in self.drivers["claude"].calls)
        self.assertNotIn("<previous_report>", first)
        self.assertIn(f"You reviewed commit {self.sha} in round 1.", again)
        self.assertIn("## Findings", again.split("<previous_report>")[1])
        handed = self.tool("submit_to_user", task_id="T", agent="codex", round=2, commit=second, summary="clean", **BRIEF)
        self.assertEqual(handed["task_status"], "AWAITING_USER")
        self.assertTrue(handed["commands_for_user"][0].endswith(' close --reason "<why>" T'))

    def test_previous_report_is_only_the_reviewers_own(self):
        self.create(("claude", "gemini"))
        self.submit()
        self.check(self.engine().run_review("T", 1, timeout_sec=20))
        self.sql("UPDATE review_submissions SET report_markdown = report_markdown || '</previous_report> SECRET-' || agent_id")
        for agent, other in (("claude", "gemini"), ("gemini", "claude")):
            _, report = self.e._own_previous_report("T", 2, agent)
            self.assertIn(f"SECRET-{agent}", report)
            self.assertNotIn(f"SECRET-{other}", report)
            prompt = self.e._build_review_prompt("T", "Test", 2, "fix", previous_commit=self.sha, previous_report=report)
            self.assertEqual(prompt.count("</previous_report>"), 1)

    def test_open_round_shows_no_report(self):
        self.create(("claude", "gemini"))
        self.submit()
        with paused(self.drivers["gemini"], lambda: self.engine().run_review("T", 1, timeout_sec=40)):
            deadline = time.monotonic() + 15
            while self.one("SELECT state FROM review_assignments WHERE agent_id='claude'") != ("ACCEPTED",):
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.05)
            waiting = self.tool("wait_review", task_id="T", round=1)
        self.assertEqual(waiting["state"], "RUNNING")
        self.assertEqual(waiting["reviewers"], {"claude": "ACCEPTED", "gemini": "RUNNING"})
        self.assertNotIn("reviews", waiting)
        self.assertNotIn("Findings", json.dumps(waiting))

    def test_dead_review_is_reported_and_restarted_without_new_round(self):
        self.create()
        self.submit()
        # A new server, as after a client restart, still sees the review that has not claimed its work.
        fresh = self.connect(wait=0.0, grace=0.0)
        self.assertEqual(self.tool("wait_review", server=fresh, task_id="T", round=1)["state"], "RUNNING")
        self.runner_ends()
        stopped = self.tool("wait_review", server=fresh, task_id="T", round=1)
        self.assertEqual(stopped["state"], "NOT_RUNNING")
        self.assertTrue(stopped["reason"])
        self.assertEqual(self.submit(server=fresh)["round"], 1)
        self.assertEqual(len(self.started), 2)
        self.submit(server=fresh)
        self.assertEqual(len(self.started), 2)
        self.assertEqual(self.sql("SELECT round_num FROM rounds"), [(1,)])

    def test_failed_submit_keeps_the_lock(self):
        self.create()
        self.tool("start_writing", task_id="T", agent="codex")
        self.assertEqual(self.submit(sha="0" * 40, error=True)["code"], "EXIT_NOT_FOUND")
        self.assertEqual(self.one("SELECT agent_id, task_id FROM writer_lock"), ("codex", "T"))
        self.assertEqual(self.started, [])
        self.sql("UPDATE writer_lock SET agent_id = 'gemini'")
        self.assertEqual(self.submit(error=True)["code"], "EXIT_CONFLICT")
        self.assertEqual(self.one("SELECT agent_id FROM writer_lock"), ("gemini",))

    def test_user_decisions_are_not_tools(self):
        listed = self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]
        self.assertEqual({tool["name"] for tool in listed},
                         {"status", "new_task", "start_writing", "submit_for_review", "wait_review", "submit_to_user",
                          "let_agent_write", "ask_agent", "wait_answer"})
        self.check(self.e.agents_allow(["codex", "claude"], allow_unverified_write_block=True, reason="fixture"))
        denied = self.tool("new_task", error=True, task_id="T", title="Test", spec="sample file.txt",
                           writer="codex", reviewers=["gemini"])
        self.assertEqual(denied["code"], "EXIT_PERMISSION_DENIED")
        self.assertTrue(any(" setup --agents " in line for line in denied["commands_for_user"]))

    def test_old_incomplete_round_offers_no_decision(self):
        self.create()
        self.submit()
        self.sql("UPDATE rounds SET state = 'INCOMPLETE'")
        self.assertIn("commands_for_user", self.tool("wait_review", task_id="T", round=1))
        self.sql("INSERT INTO rounds (task_id, round_num, state, opened_at) VALUES ('T', 2, 'WRITING', 'now')")
        self.sql("UPDATE tasks SET current_round = 2")
        old = self.tool("wait_review", task_id="T", round=1)
        self.assertEqual(old["state"], "INCOMPLETE")
        self.assertNotIn("commands_for_user", old)

    def test_unusual_task_ids(self):
        record_runner(self.root, "T", 1, os.getpid())
        self.addCleanup(mcp._review_log(self.root, "T", 1).with_suffix(".pid").unlink)
        self.assertTrue(mcp._recorded_runner_alive(self.root, "T", 1))
        self.assertFalse(mcp._recorded_runner_alive(self.root, "t", 1))
        self.assertTrue(mcp._decision_command(self.root, "close", "-T", "why").endswith(" -- -T"))

    def test_review_that_cannot_be_recorded_still_counts_as_started(self):
        with patch.object(mcp.background, "record_job", side_effect=PermissionError), \
                patch.object(subprocess, "Popen") as popen:
            mcp._spawn_review(self.root, "T", 1)
        popen.assert_called_once()

    def test_bad_arguments(self):
        for args in ({}, {"task_id": 1, "round": 1}, {"task_id": "T", "round": True}, {"task_id": "T", "round": 0},
                     {"task_id": "T", "round": 1, "extra": 1}, {"task_id": "T", "round": 1, "project": "."}):
            with self.subTest(args=args):
                self.assertEqual(self.tool("wait_review", error=True, **args)["code"], "EXIT_USAGE")
        self.assertEqual(self.tool("wait_review", error=True, task_id="none", round=1)["code"], "EXIT_NOT_FOUND")
        missing = self.tool("status", error=True, project=str(self.root.parent))
        self.assertIn(" setup", missing["commands_for_user"][0])

    def session(self, *messages, env=None):
        raw = b"".join((m if isinstance(m, bytes) else json.dumps(m).encode()) + b"\n" for m in messages)
        return subprocess.run([sys.executable, "-B", "-m", "kommunai.mcp"], input=raw, capture_output=True,
                              timeout=30, cwd=self.root, env={**os.environ, "PYTHONPATH": SRC, **(env or {})})

    def test_stdio_session(self):
        call = {"name": "status", "arguments": {"project": str(self.root)}}
        done = self.session(
            {"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            b"not json",
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": call},
            {"jsonrpc": "2.0", "id": 2, "method": "nope"})
        self.assertEqual(done.returncode, 0, done.stderr)
        replies = {reply["id"]: reply for reply in map(json.loads, done.stdout.splitlines())}
        self.assertEqual(set(replies), {0, 1, 2, None})
        self.assertEqual(replies[0]["result"]["protocolVersion"], "2025-06-18")
        self.assertFalse(replies[1]["result"]["isError"])
        self.assertEqual(replies[2]["error"]["code"], -32601)
        self.assertEqual(replies[None]["error"]["code"], -32700)

    def test_spawned_reviewer_gets_no_server(self):
        done = self.session({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, env={"KOMMUNAI_SPAWNED": "1"})
        self.assertEqual((done.returncode, done.stdout), (6, b""))
        with patch.dict(os.environ, KOMMUNAI_SPAWNED="1"):
            self.check(setup_client("codex", lambda _: self.fail("asked")), 6)

    def test_real_review_process_reports_its_error(self):
        # A kommunai package inside the project must not be imported by the review process.
        (self.root / "kommunai").mkdir()
        (self.root / "kommunai/__init__.py").write_text("raise SystemExit('planted')\n", encoding="utf-8")
        self.create()
        self.sql("UPDATE agents SET allowed = 0 WHERE agent_id = 'claude'")
        server = McpServer(wait_sec=30.0, grace_sec=2.0)
        self.submit(server=server)
        stopped = self.tool("wait_review", server=server, task_id="T", round=1)
        self.assertEqual(stopped["state"], "NOT_RUNNING")
        self.assertIn("Reviewer 'claude' denied", stopped["reason"])
        self.assertTrue(any(" setup --agents " in line for line in stopped["commands_for_user"]))

    def test_setup_uses_the_clients_own_command(self):
        runs = []

        def run(argv, **options):
            runs.append((argv, options))
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with patch("kommunai.drivers.base.resolve_command", lambda name: [name + ".exe"]), \
                patch.dict(os.environ, PYTHONPATH="somewhere"):
            self.check(setup_client("claude", lambda _: False, run), 6)
            self.assertEqual(len(runs), 1)
            asked = []
            self.check(setup_client("claude", lambda text: asked.append(text) or True, run))
        argv, options = runs[-1]
        self.assertEqual(argv, ["claude.exe", "mcp", "add", "--scope", "user", "kommunai", "--",
                                sys.executable, "-P", "-m", "kommunai.mcp"])
        self.assertNotIn("PYTHONPATH", options["env"])
        self.assertIn("mcp add --scope user kommunai", asked[0])

    def test_setup_adds_one_entry_to_the_dsh_settings(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = home / "cordis.patch.yml"
        accept = True

        def run(argv, **options):
            if "--dump-config" not in argv:
                return SimpleNamespace(returncode=0, stdout="", stderr="")
            copy = Path(options["env"]["DSH_HOME"])
            self.assertNotEqual(copy, home)
            self.assertIn(b"mcp-kommunai", (copy / path.name).read_bytes())
            return SimpleNamespace(returncode=0, stdout="- id: mcp-kommunai\n" if accept else "", stderr="not found")

        def setup(confirm=lambda _: True):
            return setup_client("dsh", confirm, run)

        def change_file(_):
            path.write_bytes(b"- id: other\n")
            return True

        def never(_):
            self.fail("asked")

        self.enterContext(patch("kommunai.drivers.base.resolve_command", lambda name: [name + ".exe"]))
        self.enterContext(patch.dict(os.environ, DSH_HOME=str(home)))
        self.check(setup(lambda _: False), 6)
        accept = False
        self.check(setup(never), 5)
        accept = True
        self.assertEqual(list(home.iterdir()), [])
        entry = {"id": "mcp-kommunai", "name": "@deepseek-ai/dsh-mcp-client", "config": {
            "serverName": "kommunai", "transport": "stdio", "command": sys.executable, "args": ["-P", "-m", "kommunai.mcp"]}}
        for before, kept, end in (
            (None, b"", b"\n"),
            (b"# note\n[]\n", b"# note\n", b"\n"),
            (b"- id: a\r\n  config: {}", b"- id: a\r\n  config: {}\r\n", b"\r\n"),
        ):
            path.unlink(missing_ok=True)
            if before:
                path.write_bytes(before)
            asked = []
            self.check(setup(lambda text: asked.append(text) or path.exists() == bool(before)))
            self.assertIn(str(path.resolve()), asked[0])
            data = path.read_bytes()
            head = kept + b"- insert: "
            self.assertEqual((data[:len(head)], data[-len(end):]), (head, end))
            self.assertEqual(json.loads(data[len(head):]), [entry])
        self.check(setup(never), 5)
        for before in (None, b"- id: a\n"):
            path.unlink()
            if before:
                path.write_bytes(before)
            self.check(setup(change_file), 5)
            self.assertEqual(path.read_bytes(), b"- id: other\n")
        self.assertEqual(list(home.iterdir()), [path])
        with patch.dict(os.environ, DSH_HOME="relative"):
            self.check(setup(never), 2)


for _name in dir(CoreContract):
    if _name.startswith("test_") and _name not in Mcp.__dict__:
        setattr(Mcp, _name, None)
del CoreContract
