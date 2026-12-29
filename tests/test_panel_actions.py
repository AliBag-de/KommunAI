import http.client
import json
import os
import socket
import subprocess
import threading
import time
from pathlib import Path
from unittest.mock import patch

from kommunai import _win32, background, panel
from kommunai.core import KommunEngine
from kommunai.panel_actions import PanelActions, check_log, review_log
from tests.support import git
from tests.test_core import Contract as CoreContract


class PanelActionTest(CoreContract):

    def setUp(self):
        super().setUp()
        self.dialogs = []
        self.jobs = []
        self.answer = lambda: True
        self.actions = PanelActions(
            self.root, self.ask,
            lambda root, **options: KommunEngine(root, drivers=self.drivers, **options),
            lambda *job: self.jobs.append(job),
        )
        self.server = panel.PanelHTTPServer(("127.0.0.1", 0), self.db, panel.load_html_template(), self.actions)
        self.port = self.server.server_port
        thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def ask(self, title, text):
        self.dialogs.append(text)
        return self.answer()

    def post(self, body, status=200, path="/api/action", **changes):
        headers = {"Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/json", "X-KommunAI": "1"}
        headers.update({key.replace("_", "-"): value for key, value in changes.items()})
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request("POST", path, raw, {key: value for key, value in headers.items() if value is not None})
            reply = conn.getresponse()
            data = json.loads(reply.read())
            self.assertEqual(reply.status, status, data)
            return data
        finally:
            conn.close()

    def act(self, action, code="EXIT_OK", **fields):
        reply = self.post({"action": action, "lang": "tr", **fields})
        self.assertEqual((reply["code"], reply["ok"]), (code, code == "EXIT_OK"), reply)
        return reply

    def state(self):
        return panel.read_panel_state(self.db)

    def awaiting_user(self):
        self.new()
        self.check(self.handoff())
        self.check(self.review())
        self.check(self.engine().pass_turn("T", "codex", "user", 1, self.sha, "ready", brief={"done": "Bitti", "look_at": "Ekrana bak", "not_tested": "Telefon"}))

    def test_close_and_reopen(self):
        self.awaiting_user()
        decision, = self.state()["pending_decisions"]
        self.assertEqual((decision["can_close"], decision["can_reopen"]), (True, True))
        self.act("reopen", task_id="T", round=1, reason="Daha iyi")
        self.assertIn("Gerekçe: Daha iyi", self.dialogs[-1])
        self.assertEqual(self.one("SELECT status, current_round FROM tasks"), ("OPEN", 2))
        self.act("close", "CHANGED", task_id="T", round=1, reason="ok")
        self.assertEqual(len(self.dialogs), 1)
        self.act("close", task_id="T", round=2, reason="ok", lang="en")
        self.assertIn("Close this task?", self.dialogs[-1])
        self.assertEqual(self.one("SELECT status FROM tasks"), ("CLOSED",))

    def test_the_user_gets_an_explanation(self):
        self.new()
        self.check(self.handoff())
        self.check(self.review())
        good = {"done": "Bitti", "look_at": "Ekrana bak", "not_tested": "Telefon"}
        for bad in (None, {}, {**good, "done": " "}, {**good, "look_at": "a\nb"}, {**good, "not_tested": "x" * 601}, {**good, "more": "x"}):
            with self.subTest(bad):
                self.check(self.engine().pass_turn("T", "codex", "user", 1, self.sha, "ready", brief=bad), 2)
        self.assertEqual(self.one("SELECT status FROM tasks"), ("OPEN",))
        self.check(self.engine().pass_turn("T", "codex", "user", 1, self.sha, "ready", brief=good))
        self.assertEqual(self.state()["pending_decisions"][-1]["brief"], good)
        self.act("close", task_id="T", round=1, reason="ok")
        self.assertIn("kod değişmez", self.dialogs[-1])

    def test_a_task_merged_after_the_hand_over_is_only_a_record(self):
        git(self.root, "checkout", "-qb", "side")
        git(self.root, "branch", "-f", "main", git(self.root, "commit-tree", "HEAD^{tree}", "-m", "other"))
        self.awaiting_user()
        item = self.state()["pending_decisions"][-1]
        self.assertEqual((item["on_main"], item["merged_since"]), (False, False))
        git(self.root, "branch", "-f", "main", self.sha)
        item = self.state()["pending_decisions"][-1]
        self.assertEqual((item["on_main"], item["merged_since"]), (True, True))
        self.sql("UPDATE notifications SET payload_json = '{}'")  # As handed over by an older version.
        item = self.state()["pending_decisions"][-1]
        self.assertEqual((item["brief"], item["on_main"], item["merged_since"]), (None, True, False))
        for broken in ('{"brief": "x"}', '{"brief": {"done": "x"}}', "[]", "1"):
            self.sql(f"UPDATE notifications SET payload_json = '{broken}'")
            self.assertIsNone(self.state()["pending_decisions"][-1]["brief"])

    def test_a_silent_git_is_not_taken_for_a_merge(self):
        git(self.root, "branch", "-f", "main") if git(self.root, "branch", "--show-current") != "main" else None
        with patch("kommunai.decision._git", side_effect=subprocess.TimeoutExpired("git", 1)):
            self.awaiting_user()
            self.assertIsNone(self.state()["pending_decisions"][-1]["on_main"])
        item = self.state()["pending_decisions"][-1]
        self.assertEqual((item["on_main"], item["merged_since"]), (True, False))

    def test_nothing_changes_without_a_yes(self):
        self.awaiting_user()
        before = self.sql("SELECT * FROM tasks"), self.sql("SELECT * FROM agents"), self.sql("SELECT * FROM audit_log")
        self.answer = lambda: False
        self.act("close", "DECLINED", task_id="T", round=1, reason="ok")
        self.act("reopen", "DECLINED", task_id="T", round=1, reason="ok")
        self.act("configure", "DECLINED", agent_id="claude", model="x", locality="local", reason="ok")
        self.act("allow", "DECLINED", agents=["claude"], require_local=False)
        self.act("check", "DECLINED", agent_id="claude")
        self.assertEqual(len(self.dialogs), 5)
        self.assertEqual(self.jobs, [])
        after = self.sql("SELECT * FROM tasks"), self.sql("SELECT * FROM agents"), self.sql("SELECT * FROM audit_log")
        self.assertEqual(before, after)

    def test_change_while_the_dialog_is_open(self):
        self.awaiting_user()

        def answer():
            self.check(self.engine().reopen_task("T", "elsewhere"))
            return True

        self.answer = answer
        self.act("close", "CHANGED", task_id="T", round=1, reason="ok")
        self.assertEqual(self.one("SELECT status, current_round FROM tasks"), ("OPEN", 2))

    def test_change_between_the_answer_and_the_write(self):
        self.awaiting_user()
        real = KommunEngine._reconcile_internal

        def reopened_meanwhile(engine, *args, **kwargs):
            with patch.object(KommunEngine, "_reconcile_internal", real):
                self.check(self.engine().reopen_task("T", "elsewhere"))

        with patch.object(KommunEngine, "_reconcile_internal", reopened_meanwhile):
            self.act("close", "CHANGED", task_id="T", round=1, reason="ok")
        self.assertEqual(self.one("SELECT status, current_round FROM tasks"), ("OPEN", 2))

    def test_the_dialog_shows_everything_that_is_stored(self):
        for model in ("x" * 301, "x\u202ey", "a" + " " * 9 + "b"):
            self.post({"action": "configure", "agent_id": "claude", "model": model, "locality": "cloud",
                       "reason": "r", "lang": "tr"}, 400)
        self.act("allow", "EXIT_NOT_FOUND", agents=["claude", "nobody"], require_local=False)
        self.assertEqual(self.dialogs, [])
        self.act("allow", agents=[" " * n + "agy" for n in range(40)] + ["gemini"], require_local=False)
        self.assertIn("İzinli olacaklar: agy, gemini", self.dialogs[-1])
        self.act("configure", agent_id="claude", model="m" * 300, locality="cloud", reason="r")
        self.assertIn("m" * 300, self.dialogs[-1])

    def test_only_one_dialog_at_a_time(self):
        opened, release = threading.Event(), threading.Event()

        def answer():
            opened.set()
            return not release.wait(10)

        self.answer = answer
        first = threading.Thread(target=self.act, args=("check", "DECLINED"), kwargs={"agent_id": "claude"})
        first.start()
        self.assertTrue(opened.wait(10))
        self.act("check", "BUSY", agent_id="claude")
        other = PanelActions(self.root, self.ask, start_job=self.jobs.append)
        self.assertEqual(other.run({"action": "check", "agent_id": "claude", "lang": "tr"})["code"], "BUSY")
        release.set()
        first.join(10)
        self.assertEqual(len(self.dialogs), 1)

    def test_agent_settings(self):
        self.act("configure", agent_id="claude", model="claude-new", locality="cloud", reason="newer")
        self.assertIn("→ claude-new", self.dialogs[-1])
        self.assertEqual(
            self.one("SELECT configured_model, write_block_status FROM agents WHERE agent_id = 'claude'"),
            ("claude-new", "UNVERIFIED"))
        self.act("allow", agents=["claude", "agy"], require_local=True)
        self.assertEqual(self.sql("SELECT agent_id FROM agents WHERE allowed = 1 ORDER BY 1"), [("agy",), ("claude",)])
        self.assertTrue(self.state()["project"]["require_local"])
        self.act("allow", "EXIT_USAGE", agents=[], require_local=False)
        self.act("configure", "EXIT_NOT_FOUND", agent_id="nobody", model="x", locality="cloud", reason="r")

    def test_dialog_text_cannot_be_forged(self):
        self.awaiting_user()
        self.sql("UPDATE tasks SET title = ?", "A\nGerekçe: sahte\u202e" + "x" * 500)
        self.answer = lambda: False
        self.act("close", "DECLINED", task_id="T", round=1, reason="gerçek")
        lines = self.dialogs[-1].split("\n")
        self.assertEqual([line for line in lines if line.startswith("Gerekçe")], ["Gerekçe: gerçek"])
        self.assertNotIn("\u202e", self.dialogs[-1])
        self.assertLess(max(map(len, lines)), 350)

    def test_resume_stopped_review(self):
        self.new()
        self.check(self.handoff())
        log = review_log(self.root, "T", 1)
        self.addCleanup(lambda: [path.unlink(missing_ok=True) for path in (log, log.with_suffix(".pid"), log.with_suffix(".lock"))])
        task, = self.state()["tasks"]
        self.assertEqual(task["review_process"], "stopped")
        log.parent.mkdir(exist_ok=True)
        log.write_text(json.dumps({"ok": True, "data": {"mandatory_accepted": 1}}))
        self.assertIsNone(self.state()["tasks"][0]["review_error"])
        log.write_text(json.dumps({"ok": False, "exit_code": 6, "error": "claude accepted"}))
        self.assertEqual(self.state()["tasks"][0]["review_error"], "EXIT_PERMISSION_DENIED")

        def answer():
            self.sql("UPDATE review_assignments SET attempt_count = attempt_count + 1")
            return True

        self.answer = answer
        self.act("resume_review", "CHANGED", task_id="T", round=1)
        self.answer = lambda: True
        self.dialogs.clear()
        self.act("resume_review", task_id="T", round=1)
        self.assertEqual(self.jobs, [(self.root, log, "review", "--round", "1", "--", "T")])
        background.record_job(log, os.getpid())
        task, = self.state()["tasks"]
        self.assertEqual((task["review_process"], task["review_error"]), ("running", None))
        self.act("resume_review", "EXIT_CONFLICT", task_id="T", round=1)
        self.assertEqual((len(self.jobs), len(self.dialogs)), (1, 1))

    def test_check_progress_and_error(self):
        log = check_log(self.root, "claude")
        self.addCleanup(lambda: [path.unlink(missing_ok=True) for path in (log, log.with_suffix(".pid"), log.with_suffix(".lock"))])
        self.act("check", agent_id="claude")
        generation, = self.one("SELECT config_generation FROM agents WHERE agent_id = 'claude'")
        self.assertEqual(self.jobs[0][2:], ("check", "--generation", str(generation), "--", "claude"))
        self.check(self.engine().check_agents("claude", expected_generation=generation - 1), 5)
        read = KommunEngine._read_agent_policy

        def read_then_change(engine, *args, **kwargs):
            row = read(engine, *args, **kwargs)
            self.sql("UPDATE agents SET config_generation = config_generation + 1 WHERE agent_id = 'claude'")
            return row

        with patch.object(KommunEngine, "_read_agent_policy", read_then_change):
            self.check(self.engine().check_agents("claude", expected_generation=generation), 5)
        self.assertEqual(self.drivers["claude"].checks, [])
        self.sql("UPDATE agents SET configured_model = ? WHERE agent_id = 'claude'", "m" * 400)
        self.act("check", "EXIT_USAGE", agent_id="claude")
        self.sql("UPDATE agents SET configured_model = 'claude-test' WHERE agent_id = 'claude'")

        def claude():
            return next(item for item in self.state()["agents"] if item["agent_id"] == "claude")

        log.parent.mkdir(exist_ok=True)
        log.write_text(json.dumps({"ok": False, "exit_code": 6, "error": r"no model in C:\Users\someone\x"}))
        os.utime(log, (time.time() + 60,) * 2)
        self.assertIn("no model", claude()["check_error"])
        self.assertNotIn("someone", claude()["check_error"])
        background.record_job(log, os.getpid())
        self.assertEqual((claude()["check_running"], claude()["check_error"]), (True, None))
        self.act("check", "EXIT_CONFLICT", agent_id="claude")

    def test_foreign_and_malformed_requests(self):
        good = {"action": "check", "agent_id": "claude", "lang": "tr"}
        for change in ({"Origin": None}, {"Origin": "http://evil.example"}, {"Origin": f"http://localhost:{self.port}"},
                       {"X_KommunAI": None}, {"Content_Type": "text/plain"}, {"Host": "evil.example"}):
            with self.subTest(change=change):
                self.assertEqual(self.post(good, 403, **change)["code"], "BAD_REQUEST")
        for bad in (b"", b"{", b"[]", {}, {"action": "init"}, {"action": "check"}, {**good, "extra": 1},
                    {**good, "agent_id": 1}, {**good, "lang": "de"}, {**good, "lang": []}, {"action": "check", "agent_id": "claude"},
                    {"action": "configure", "agent_id": "claude", "model": "m", "locality": "LOCAL", "reason": "r", "lang": "tr"}, {"action": "allow", "agents": [1], "require_local": True, "lang": "tr"},
                    {"action": "close", "task_id": "T", "round": True, "reason": "r", "lang": "tr"}, {**good, "agent_id": "x" * 20000}):
            with self.subTest(bad=str(bad)[:60]):
                self.assertEqual(self.post(bad, 400)["code"], "BAD_REQUEST")
        self.post(good, 405, path="/api/state")
        self.assertEqual(self.dialogs, [])

    def test_unfinished_request_is_dropped(self):
        with patch.object(panel.PanelRequestHandler, "timeout", 0.3), \
                socket.create_connection(("127.0.0.1", self.port), 5) as client:
            head = (f"POST /api/action HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n"
                    f"Origin: http://127.0.0.1:{self.port}\r\nX-KommunAI: 1\r\n"
                    "Content-Type: application/json\r\nContent-Length: 100\r\n\r\n{")
            client.sendall(head.encode())
            self.assertIn(b" 400 ", client.recv(200))
        body = json.dumps({"action": "check", "agent_id": "claude", "lang": "tr"}).encode()
        with socket.create_connection(("127.0.0.1", self.port), 5) as client:
            client.sendall(head[:-1].encode() + body)
            client.shutdown(socket.SHUT_WR)
            self.assertIn(b" 400 ", client.recv(200))
        self.assertEqual(self.dialogs, [])

    def test_spawned_agent_cannot_open_the_panel(self):
        with patch.dict(os.environ, KOMMUNAI_SPAWNED="1"), patch.object(panel, "create_server") as create:
            self.assertEqual(panel.main(["--root", str(self.root), "--no-browser"]), 6)
        create.assert_not_called()

    def test_real_dialog_without_an_answer_means_no(self):
        started = time.monotonic()
        self.assertFalse(_win32.message_box_confirm("KommunAI test", "This test window closes by itself.", 0.3))
        self.assertLess(time.monotonic() - started, 10)


# The contract tests themselves run in test_core.
for _name in dir(CoreContract):
    if _name.startswith("test_"):
        setattr(PanelActionTest, _name, None)
del CoreContract
