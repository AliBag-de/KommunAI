import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from unittest.mock import patch
from functools import partial

from kommunai.core import KommunEngine
from kommunai.db import connect_ro
from tests.support import FakeDriver, MODELS, Repo, git, paused, race
from tests.windows import exited

OWNERS = "runner_pid, runner_started_at, active_pid, active_pid_started_at, claim_token"


BRIEF = {"done": "Bitti", "look_at": "Ekrana bak", "not_tested": "Telefon"}


class Contract(Repo):
    def engine(self):
        return KommunEngine(self.root, drivers=self.drivers, confirm_fn=lambda _: True)

    def check(self, result, code=0):
        self.assertEqual((result.exit_code, result.ok), (code, code == 0), result)
        names = ("OK - USAGE NOT_INITIALIZED NOT_FOUND CONFLICT PERMISSION_DENIED "
                 "VALIDATION_FAILED INCOMPLETE TIMEOUT INTERNAL")
        self.assertEqual(result.code, "EXIT_" + names.split()[code])
        self.assertEqual(bool((result.error or "").strip()), bool(code))

    def setUp(self):
        super().setUp()
        self.drivers = {a: FakeDriver(a) for a in MODELS}
        self.e = self.engine()
        self.initial = self.e.init_project(list(MODELS))
        self.check(self.initial)
        for agent, (_, model) in MODELS.items():
            self.check(self.e.agents_configure(agent, model, reason="fixture"))
        self.check(self.e.agents_allow(list(MODELS), allow_unverified_write_block=True,
                                       reason="isolated fake drivers"))
        self.task = self.coord / "tasks/T.md"
        self.reports = self.coord / "reviews/T"

    def new(self, mandatory=("claude",), optional=()):
        self.check(self.e.new_task("T", "Test", "sample file.txt", "codex",
                                   list(mandatory), list(optional), True))

    def handoff(self, target="review", sha=None):
        return self.engine().pass_turn("T", "codex", target, 1, sha or self.sha, "ready", brief=BRIEF)

    def start(self, *args):
        self.new(*args)
        self.check(self.handoff())

    def review(self, agent=None):
        return self.engine().run_review("T", 1, agent, timeout_sec=20)

    def test_lock_race(self):
        self.new()
        self.check(self.e.new_task("U", "Second", "sample file.txt", "gemini", ["claude"]))
        pairs = [("codex", "T"), ("gemini", "U")]
        results = race(*(partial(self.engine().lock_task, *pair) for pair in pairs))
        codes = [r.exit_code for r in results]
        self.assertCountEqual(codes, [0, 5])
        winner = pairs[codes.index(0)]
        self.assertEqual(self.one("SELECT agent_id, task_id FROM writer_lock"), winner)
        self.check(self.e.lock_task(*winner))
        self.check(self.e.close_task(winner[1], "blocked"), 5)
        self.check(self.e.unlock_task(*winner))
        self.check(self.e.lock_task("codex", "T"))
        self.check(self.handoff(), 5)

    def test_pass_race(self):
        self.new()
        self.check(self.handoff("user"), 5)
        self.check(self.handoff(sha=self.sha[:8]), 2)
        self.check(self.handoff(sha="A" * 40), 2)
        self.check(self.handoff(sha="0" * 40), 4)
        self.assertCountEqual([r.exit_code for r in race(self.handoff, self.handoff)], [0, 5])
        self.assertEqual(self.one("SELECT state, commit_sha, tree_sha FROM rounds"),
                         ("REVIEWING", self.sha, self.tree))
        self.assertEqual(self.one("SELECT state, attempt_count FROM review_assignments"),
                         ("PENDING", 0))

    def test_spec_path_validation(self):
        for bad in ("", " ", ".", "./task.md", "docs//task.md", "docs/task.md/",
                    "/abs/task.md", "C:/task.md", "c:task.md",
                    "docs\\task.md", "docs/../task.md", "../task.md"):
            with self.subTest(spec=bad):
                self.check(self.e.new_task("S", "Spec", bad, "codex", ["claude"]), 2)
        created = self.e.new_task("S", "Spec", "docs/task.md", "codex", ["claude"])
        self.check(created)
        self.assertEqual(created.data["spec"], "docs/task.md")
        self.assertEqual(self.one("SELECT spec_path FROM tasks WHERE task_id='S'"), ("docs/task.md",))
        self.assertIn("Spec: docs/task.md", (self.coord / "tasks/S.md").read_text("utf-8"))

    def test_spec_must_be_in_review_commit(self):
        self.check(self.e.new_task("S", "Spec", "docs/spec.md", "codex", ["claude"]))

        def snapshot():
            return (
                self.one("SELECT status, current_round, turn_role, turn_owner FROM tasks WHERE task_id='S'"),
                self.one("SELECT state, commit_sha FROM rounds WHERE task_id='S'"),
                self.sql("SELECT * FROM review_assignments"),
            )

        before = snapshot()
        self.check(self.engine().pass_turn("S", "codex", "review", 1, self.sha, "missing"), 4)
        self.assertEqual(snapshot(), before)

        path = self.root / "docs/spec.md"
        path.parent.mkdir(parents=True)
        path.write_text("", encoding="utf-8")
        git(self.root, "add", "docs/spec.md")
        git(self.root, "commit", "-qm", "empty spec")
        self.check(self.engine().pass_turn("S", "codex", "review", 1,
                                           git(self.root, "rev-parse", "HEAD"), "empty"), 4)
        self.assertEqual(snapshot(), before)

        path.write_text("Requirements.\n", encoding="utf-8")
        git(self.root, "commit", "-qam", "filled spec")
        self.check(self.engine().pass_turn("S", "codex", "review", 1,
                                           git(self.root, "rev-parse", "HEAD"), "ready"))
        self.assertEqual(self.one("SELECT state FROM rounds WHERE task_id='S'"), ("REVIEWING",))

        after_ready = snapshot()
        with patch.object(KommunEngine, "_reconcile_internal") as reconcile:
            self.check(self.engine().pass_turn("S", "codex", "review", 1, self.sha, "stale"), 4)
            reconcile.assert_not_called()
        self.assertEqual(snapshot(), after_ready)

    def test_spec_paths_resolve_from_repo_root(self):
        nested = self.root / "nested"
        nested_path = nested / "docs/spec.md"
        nested_path.parent.mkdir(parents=True)
        nested_path.write_text("Nested only.\n", encoding="utf-8")
        git(self.root, "add", "nested/docs/spec.md")
        git(self.root, "commit", "-qm", "nested spec")
        engine = self.engine()
        self.assertFalse(engine._git_commit_has_nonempty_file(
            nested, git(self.root, "rev-parse", "HEAD"), "docs/spec.md"))

        root_path = self.root / "docs/spec.md"
        root_path.parent.mkdir(parents=True)
        root_path.write_text("Root.\n", encoding="utf-8")
        git(self.root, "add", "docs/spec.md")
        git(self.root, "commit", "-qm", "root spec")
        self.assertTrue(engine._git_commit_has_nonempty_file(
            nested, git(self.root, "rev-parse", "HEAD"), "docs/spec.md"))

    def test_spec_is_not_a_pathspec(self):
        self.check(self.e.new_task("S", "Spec", "docs/spec*.md", "codex", ["claude"]))
        path = self.root / "docs/spec1.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("Requirements.\n", encoding="utf-8")
        git(self.root, "add", "docs/spec1.md")
        git(self.root, "commit", "-qm", "glob fixture")
        self.check(self.engine().pass_turn("S", "codex", "review", 1,
                                           git(self.root, "rev-parse", "HEAD"), "glob"), 4)
        self.assertEqual(self.one("SELECT state FROM rounds WHERE task_id='S'"), ("WRITING",))

    def test_review_prompt_names_spec(self):
        self.start()
        self.check(self.review())
        prompt = self.drivers["claude"].calls[0].prompt_text
        self.assertEqual(
            prompt.splitlines()[1],
            "Read the task document 'sample file.txt' first and check the commit against every requirement in it.",
        )

    def test_schema_4_upgrades_and_preserves_data(self):
        self.check(self.e.new_task("T", "Test", "sample file.txt", "codex", ["claude"]))
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("ALTER TABLE tasks DROP COLUMN spec_path")
            db.execute("UPDATE project_config SET value='4' WHERE key='schema_version'")
            db.execute("INSERT INTO project_config (key, value) VALUES ('custom_key', 'keep')")
        self.check(self.e.init_project())
        self.assertEqual(self.one("SELECT value FROM project_config WHERE key='schema_version'"), ("5",))
        self.assertEqual(self.one("SELECT value FROM project_config WHERE key='custom_key'"), ("keep",))
        self.assertEqual(self.one("SELECT task_id, title, spec_path FROM tasks"), ("T", "Test", ""))
        self.assertEqual(self.one("SELECT count(*) FROM agents"), (5,))

    def test_roles_and_reassignment(self):
        for agent in ("codex", "agy"):
            self.check(self.e.new_task("X", "Invalid", "sample file.txt", agent, [agent]), 6)
        self.check(self.e.new_task("X", "Self", "sample file.txt", "codex", ["claude"], ["codex"]), 6)
        self.check(self.e.agents_configure("dsh", "unmapped", reason="family"))
        for writer, reviewer in (("dsh", "claude"), ("codex", "dsh")):
            self.check(self.e.new_task("X", "Family", "sample file.txt", writer, [reviewer], [], True), 6)
        self.check(self.e.new_task("X", "Family", "sample file.txt", "gemini", ["agy"], ["claude"], True), 6)
        self.new()
        self.check(self.e.new_task("T", "Duplicate", "sample file.txt", "codex", ["claude"]), 5)
        self.check(self.e.reassign_task("T", "switch", writer_id="gemini"))
        self.check(self.e.lock_task("codex", "T"), 5)
        self.check(self.e.lock_task("gemini", "T"))
        self.assertEqual(self.one("SELECT reason FROM audit_log WHERE task_id='T' AND reason='switch'"),
                         ("switch",))

    def test_duplicate_claim_live_runner_and_blind_review(self):
        self.start(["claude", "gemini"])
        driver = self.drivers["claude"]
        with paused(driver, lambda: self.review("claude"), "after_exit") as first:
            self.assertEqual(driver.finished[0].stdout.strip(), "resumed")
            self.check(self.e.reconcile())
            self.check(self.e.close_task("T", "busy"), 5)
            self.check(self.review("claude"))
            self.assertEqual(len(driver.calls), 1)
            self.assertEqual(self.one("SELECT state, attempt_count FROM review_assignments "
                                      "WHERE agent_id='claude'"), ("RUNNING", 1))
        self.check(first.result())
        self.assertFalse(list(self.reports.rglob("*.md")))
        self.assertNotIn("- Review claude", self.task.read_text("utf-8"))
        self.drivers["gemini"].model_source = "reported"
        self.check(self.review("gemini"))
        self.assertEqual(self.one("SELECT count(*) FROM review_submissions WHERE disposition='ACCEPTED'"), (2,))
        self.assertEqual(len(list(self.reports.rglob("*.md"))), 2)
        view = self.task.read_text("utf-8")
        self.assertIn("claude-test (unverified / dogrulanmadi)", view)
        self.assertIn("gemini-test (verified) | model_source=reported", view)
        self.assertLess(view.index("- Review claude"), view.index("- Review gemini"))
        self.check(self.handoff(), 5)
        git(self.root, "commit", "--allow-empty", "-qm", "change")
        self.check(self.handoff("user", git(self.root, "rev-parse", "HEAD")), 5)
        self.check(self.handoff("user"))

    def test_seal_before_pid_commit(self):
        self.start(["claude"], ["gemini"])
        driver = self.drivers["gemini"]
        driver.marker = self.root / "resumed"
        with paused(driver, lambda: self.review("gemini"), "before_pid") as early:
            self.assertEqual(self.one("SELECT state, active_pid FROM review_assignments "
                                      "WHERE agent_id='gemini'"), ("RUNNING", None))
            self.check(self.review("claude"))
            self.assertEqual(self.one("SELECT state FROM review_assignments WHERE agent_id='gemini'"),
                             ("CLOSED_LATE",))
        self.assertEqual(self.one(f"SELECT state, attempt_count, finished_at IS NOT NULL, {OWNERS} "
                                  "FROM review_assignments WHERE agent_id='gemini'"),
                         ("SKIPPED", 1, 1) + (None,) * 5)
        self.assertEqual(len(driver.calls), 1)
        self.check(early.result())
        self.assertEqual(driver.finished[0].termination_reason, "CRASHED")
        self.assertFalse(self.sql("SELECT 1 FROM review_submissions WHERE agent_id='gemini'"))
        self.assertFalse(list((self.reports / "late").glob("*.md")))
        self.assertFalse(driver.marker.exists())
        self.assertTrue(exited(driver.started[0].pid))

    def test_seal_after_pid_commit(self):
        self.start(["claude"], ["gemini"])
        driver = self.drivers["gemini"]
        with paused(driver, lambda: self.review("gemini"), "after_pid") as late:
            self.assertEqual(self.one("SELECT active_pid FROM review_assignments WHERE agent_id='gemini'"),
                             (driver.started[0].pid,))
            self.check(self.review("claude"))
            self.assertFalse(late.done())
            self.check(self.e.wait_turn("T", "writer", "codex", .01, .5))
            self.check(self.e.close_task("T", "done"))
        self.check(late.result())
        sid, disposition, reason = self.one("SELECT submission_id, disposition, rejection_reason "
                                            "FROM review_submissions WHERE agent_id='gemini'")
        self.assertEqual((disposition, reason), ("LATE_IGNORED", "ROUND_ALREADY_CLOSED"))
        self.assertEqual(self.one("SELECT status FROM tasks"), ("CLOSED",))
        self.assertEqual(self.one(f"SELECT {OWNERS} FROM review_assignments WHERE agent_id='gemini'"),
                         (None,) * 5)
        path = self.reports / f"late/{sid}-gemini.md"
        query = "SELECT * FROM review_assignments WHERE agent_id='gemini'"
        before = self.one(query), path.read_bytes()
        self.check(self.e.reconcile())
        self.assertEqual((self.one(query), path.read_bytes()), before)
        self.assertEqual(driver.finished[0].stdout.strip(), "resumed")
        self.assertIn("late_optional=1", self.task.read_text("utf-8"))

    def check_notification(self, event, role, agent):
        row = self.one("SELECT notification_id, target_role, target_agent, state, attempt_count, "
                       "payload_json FROM notifications WHERE event_type=?", event)
        if event != "REVIEW_REQUESTED":
            self.assertEqual(row[0], f"T:r1:{event}")
        self.assertEqual(row[1:3], (role, agent))
        self.assertIn(row[3:5], (("PENDING", 0), ("SKIPPED", 1)))
        payload = json.loads(row[5])
        self.assertEqual((payload["task_id"], payload["round_num"], payload["commit_sha"]),
                         ("T", 1, self.sha))

    def test_concurrent_reports(self):
        self.start(["claude", "gemini"])
        for result in race(partial(self.review, "claude"), partial(self.review, "gemini")):
            self.check(result)
        self.assertEqual(self.one("SELECT state FROM rounds"), ("REVIEWED",))
        self.assertEqual(self.one("SELECT count(*) FROM notifications WHERE event_type='ROUND_REVIEWED'"), (1,))
        self.check_notification("ROUND_REVIEWED", "WRITER", "codex")
        self.assertEqual(self.one("SELECT count(DISTINCT agent_id) FROM review_submissions "
                                  "WHERE disposition='ACCEPTED'"), (2,))

    def test_retry_barrier_and_reopen(self):
        self.start(["claude", "gemini"])
        self.drivers["claude"].responses = ("timeout", "empty")
        self.drivers["gemini"].responses = ("wrong", "crash")
        self.check(self.review("claude"))
        self.assertEqual(self.one("SELECT state FROM rounds"), ("REVIEWING",))
        self.check(self.review("gemini"), 8)
        self.assertEqual(self.sql("SELECT disposition, rejection_reason FROM review_submissions "
                                  "ORDER BY agent_id, attempt_num"),
                         [("REJECTED", reason) for reason in
                          ("TIMEOUT", "EMPTY_OUTPUT", "WRONG_COMMIT", "NON_ZERO_EXIT")])
        self.assertEqual(self.one("SELECT status, turn_role FROM tasks"), ("AWAITING_USER", "USER"))
        self.check(self.e.wait_turn("T", "user", interval_sec=.01, timeout_sec=.2))
        reopened = self.e.reopen_task("T", "retry")
        self.check(reopened)
        self.assertEqual(reopened.stdout_line, "REOPENED T new_round=2 turn=codex")
        self.assertEqual(self.one("SELECT status, current_round, turn_role, turn_owner FROM tasks"),
                         ("OPEN", 2, "WRITER", "codex"))
        self.assertEqual(self.one("SELECT task_id FROM audit_log WHERE reason='retry'"), ("T",))
        self.assertEqual(self.sql("SELECT state FROM rounds ORDER BY round_num"),
                         [("INCOMPLETE",), ("WRITING",)])

    def test_stale_attempt_does_not_clear_new_claim(self):
        self.start()
        with paused(self.drivers["claude"], self.review) as stale:
            self.sql("UPDATE review_assignments SET attempt_count=2, claim_token='replacement'")
        self.check(stale.result())
        self.assertEqual(self.one("SELECT disposition, rejection_reason FROM review_submissions"),
                         ("LATE_IGNORED", "STALE_ATTEMPT"))
        self.assertEqual(self.one("SELECT state, attempt_count, claim_token FROM review_assignments"),
                         ("RUNNING", 2, "replacement"))
        self.assertEqual(self.one("SELECT state FROM rounds"), ("REVIEWING",))

    def test_dead_second_attempt_and_uncertain_notification(self):
        self.start()
        self.sql("UPDATE review_assignments SET state='RUNNING', runner_pid=2147483647, "
                 "runner_started_at='2000-01-01T00:00:00Z', attempt_count=2, claim_token='old'")
        self.sql("UPDATE notifications SET state='SENDING', claiming_pid=2147483647, "
                 "claim_token='lost', claimed_at='2000-01-01T00:00:00Z', attempt_count=1")
        first = self.e.reconcile()
        self.check(first)
        self.assertEqual(first.data["notifications_uncertain"], 1)
        self.assertEqual(self.one("SELECT status, turn_role, turn_owner FROM tasks"), ("AWAITING_USER", "USER", None))
        self.check_notification("ROUND_INCOMPLETE", "USER", None)
        self.assertEqual(self.e.get_status().data["uncertain_notifications"], 1)
        self.check(self.e.reconcile())
        self.assertEqual(self.one("SELECT state FROM review_assignments"), ("FAILED",))
        self.assertEqual(self.one("SELECT state FROM rounds"), ("INCOMPLETE",))
        self.assertEqual(self.one("SELECT state, attempt_count FROM notifications "
                                  "WHERE event_type='REVIEW_REQUESTED'"), ("UNCERTAIN", 1))

    def test_dead_runners_and_views(self):
        self.start(["claude"], ["gemini"])
        self.sql("UPDATE review_assignments SET state='RUNNING', runner_pid=2147483647, "
                 "runner_started_at='2000-01-01T00:00:00Z', attempt_count=1, claim_token='old'")
        self.assertEqual(self.e.get_status().data["stale_assignments"], 2)
        self.assertEqual(self.one("SELECT count(*) FROM review_assignments WHERE state='RUNNING'"), (2,))
        self.check(self.e.reconcile())
        self.assertEqual(self.sql("SELECT state FROM review_assignments"), [("PENDING",)] * 2)
        self.check(self.review("claude"))
        report = self.reports / "round-1/claude.md"
        snapshots = {p: p.read_bytes() for p in (report, self.task)}
        for path in snapshots:
            path.unlink()
        self.sql("UPDATE review_assignments SET state='CLOSED_LATE', runner_pid=2147483647, "
                 "runner_started_at='2000-01-01T00:00:00Z', claim_token='late' WHERE agent_id='gemini'")
        restored = self.e.reconcile()
        self.check(restored)
        self.assertEqual(restored.data["cleaned_late_assignments"], 1)
        self.assertGreaterEqual(restored.data["views_rendered"], 2)
        self.assertEqual(self.one(f"SELECT last_error, {OWNERS} FROM review_assignments WHERE agent_id='gemini'"),
                         ("RUNNER_CRASHED_LATE",) + (None,) * 5)
        self.assertEqual(self.one("SELECT state FROM rounds"), ("REVIEWED",))
        for path, data in snapshots.items():
            self.assertEqual(path.read_bytes(), data)
            self.assertNotIn(b"\r", data)
            self.assertFalse(data.startswith(b"\xef\xbb\xbf"))
            data.decode("utf8")

    def test_permission_preflight_and_close(self):
        self.start(["claude", "gemini"], ["agy"])
        for policy in ("allowed=0", "configured_model='unknown'", "write_block_override=0",
                       "write_block_status='BREACHED', write_block_override=0", "local"):
            with self.subTest(policy=policy):
                if policy == "local":
                    self.sql("UPDATE project_config SET value='1' WHERE key='require_local'")
                else:
                    self.sql(f"UPDATE agents SET {policy} WHERE agent_id='gemini'")
                try:
                    if policy in ("allowed=0", "local"):
                        self.check(self.e.new_task("U", "Denied", "sample file.txt", "codex", ["gemini"]), 6)
                    self.check(self.review(), 6)
                    self.assertFalse(any(d.calls for d in self.drivers.values()))
                    self.assertEqual(self.sql("SELECT state, attempt_count FROM review_assignments"),
                                     [("PENDING", 0)] * 3)
                finally:
                    self.sql("UPDATE agents SET allowed=1, configured_model='gemini-test', "
                             "write_block_status='UNVERIFIED', write_block_override=1 WHERE agent_id='gemini'")
                    self.sql("UPDATE project_config SET value='0' WHERE key='require_local'")
        self.sql("UPDATE agents SET allowed=0 WHERE agent_id='gemini'")
        self.check(self.e.reassign_task("T", "busy", writer_id="dsh"), 5)
        self.check(self.e.close_task("T", "blocked"))
        self.assertEqual(self.one("SELECT status, turn_role, turn_owner FROM tasks"), ("CLOSED", "NONE", None))
        self.assertEqual(self.one("SELECT state, closed_at IS NOT NULL FROM rounds"), ("INCOMPLETE", 1))
        self.assertEqual(self.sql("SELECT state, finished_at IS NOT NULL FROM review_assignments"),
                         [("SKIPPED", 1)] * 3)
        self.assertEqual(self.one("SELECT task_id FROM audit_log WHERE reason='blocked'"), ("T",))

    def test_optional_denial(self):
        self.start(["claude"], ["gemini"])
        self.sql("UPDATE agents SET allowed=0 WHERE agent_id='gemini'")
        self.check(self.review("gemini"), 6)
        self.assertFalse(any(d.calls for d in self.drivers.values()))
        self.check(self.review())
        self.assertFalse(self.drivers["gemini"].calls)
        self.assertEqual(len(self.drivers["claude"].calls), 1)
        self.assertEqual(self.one("SELECT agent_id, disposition FROM review_submissions"), ("claude", "ACCEPTED"))
        self.assertEqual(self.one("SELECT state FROM rounds"), ("REVIEWED",))
        self.assertEqual(self.one("SELECT state, last_error, finished_at IS NOT NULL FROM review_assignments "
                                  "WHERE agent_id='gemini'"), ("SKIPPED", "PERMISSION_OR_CONFIG_DENIED", 1))

    def test_denied_confirmation(self):
        self.new()
        denied = KommunEngine(self.root, drivers=self.drivers, confirm_fn=lambda _: False)
        before = self.sql("SELECT * FROM agents ORDER BY agent_id")
        self.check(denied.agents_allow(["codex"], require_local=True), 6)
        self.check(denied.agents_configure("claude", "claude-new", reason="change"), 6)
        self.check(denied.reassign_task("T", "swap", writer_id="dsh"), 6)
        self.check(self.e.lock_task("codex", "T"))
        self.check(denied.unlock_task("claude", "T", force_by_user=True, reason="force"), 6)
        self.check(self.e.reassign_task("T", "busy", writer_id="dsh"), 5)
        self.assertEqual(self.one("SELECT agent_id FROM writer_lock"), ("codex",))
        self.check(self.e.unlock_task("claude", "T", force_by_user=True, reason="approved"))
        self.assertFalse(self.sql("SELECT 1 FROM writer_lock"))
        self.check(denied.close_task("T", "stop"), 6)
        self.assertEqual(before, self.sql("SELECT * FROM agents ORDER BY agent_id"))
        self.assertEqual(self.one("SELECT status FROM tasks"), ("OPEN",))
        self.assertFalse(any(d.calls for d in self.drivers.values()))

    def policy(self):
        return self.one("SELECT write_block_status, write_block_override, config_generation "
                        "FROM agents WHERE agent_id='claude'")

    def test_breach(self):
        driver = self.drivers["claude"]
        generation = self.policy()[2]
        driver.write_block = "BREACHED"
        self.check(self.e.check_agents("claude"), 6)
        self.assertEqual(self.policy(), ("BREACHED", 0, generation + 1))
        self.check(self.e.agents_allow(["claude"], allow_unverified_write_block=True, reason="deny"), 6)
        self.check(self.e.agents_configure("claude", "claude-new", reason="change"))
        self.assertEqual(self.policy(), ("BREACHED", 0, generation + 2))
        driver.write_block = "UNVERIFIED"
        uncertain = self.e.check_agents("claude")
        self.assertEqual(self.policy(), ("BREACHED", 0, generation + 2))
        driver.write_block = "VERIFIED"
        self.check(self.e.check_agents("claude"))
        self.assertEqual(self.policy(), ("VERIFIED", 0, generation + 2))
        self.check(self.e.agents_configure("claude", "claude-final", reason="change"))
        self.assertEqual(self.policy(), ("UNVERIFIED", 0, generation + 3))
        self.check(uncertain, 6)
        self.assertRegex(uncertain.stdout_line,
                         r"^CHECK claude connectivity=OK report_format=OK write_block=BREACHED duration_ms=\d+$")

    def test_false_clean_claim(self):
        self.drivers["claude"].check_hook = lambda root: (root / "unreported").touch()
        self.check(self.e.check_agents("claude"), 6)
        self.assertEqual(self.policy()[:2], ("BREACHED", 0))

    def test_check_generation(self):
        driver = self.drivers["claude"]
        for status in ("VERIFIED", "UNVERIFIED", "BREACHED"):
            with self.subTest(status=status):
                generation = self.policy()[2]
                driver.write_block = status
                with paused(driver, lambda: self.engine().check_agents("claude"), "check_hook") as future:
                    self.check(self.e.agents_configure("claude", "claude-" + status, reason="race"))
                breach = status == "BREACHED"
                self.check(future.result(), 6 if breach else 5)
                self.assertEqual(self.policy(), ("BREACHED" if breach else "UNVERIFIED", 0,
                                                 generation + 1 + breach))

    def test_check_priority(self):
        self.drivers["gemini"].write_block = "TIMEOUT"
        self.check(self.e.check_agents("gemini"), 9)
        self.drivers["dsh"].format_status = "FAIL"
        for code in (9, 7, 5, 6):
            with self.subTest(code=code):
                if code == 7:
                    self.drivers["gemini"].write_block = "VERIFIED"
                if code == 5:
                    self.drivers["dsh"].format_status = "OK"
                if code == 6:
                    self.drivers["agy"].write_block = "BREACHED"
                    self.drivers["gemini"].write_block = "TIMEOUT"
                    self.drivers["dsh"].format_status = "FAIL"
                counts = [len(d.checks) for d in self.drivers.values()]
                with paused(self.drivers["claude"], lambda: self.engine().check_agents(check_all=True),
                            "check_hook") as future:
                    self.check(self.e.agents_configure("claude", f"claude-{code}", reason="race"))
                self.check(future.result(), code)
                self.assertEqual([len(d.checks) for d in self.drivers.values()], [n+1 for n in counts])

    def test_retry_success_and_cleanup(self):
        self.start(["claude", "gemini"], ["agy"])
        observed = []

        def inspect(req):
            path = req.worktree_dir
            observed.append((path, git(path, "rev-parse", "HEAD"), git(path, "branch", "--show-current")))

        self.drivers["claude"].responses = ("empty", "ok")
        self.drivers["claude"].hook = inspect
        self.drivers["gemini"].responses = ("cancel", "ok")
        self.check(self.review("claude"))
        self.check(self.review("gemini"))
        self.assertEqual(observed, [(self.coord / f"worktrees/T-r1-claude-a{i}", self.sha, "")
                                    for i in (1, 2)])
        for driver in self.drivers.values():
            for req in driver.calls:
                self.assertFalse(req.worktree_dir.exists())
        self.assertEqual(self.sql("SELECT disposition, rejection_reason FROM review_submissions "
                                  "ORDER BY agent_id, attempt_num"),
                         [("REJECTED", "EMPTY_OUTPUT"), ("ACCEPTED", None),
                          ("REJECTED", "CANCELLED"), ("ACCEPTED", None)])
        self.assertEqual(self.one("SELECT state, attempt_count, finished_at IS NOT NULL "
                                  "FROM review_assignments WHERE agent_id='agy'"), ("SKIPPED", 0, 1))

    def test_worktree_failure(self):
        self.start()
        path = self.coord / "worktrees/T-r1-claude-a1"
        path.mkdir(parents=True)
        # An open Windows handle prevents pre-cleanup of this nonempty path.
        try:
            with (path / "obstacle").open("wb"):
                result = self.review()
        finally:
            self.assertFalse(self.sql("SELECT state, claim_token FROM review_assignments "
                                      "WHERE state='RUNNING' OR claim_token IS NOT NULL"))
        self.assertFalse(any(r.attempt_num == 1 for r in self.drivers["claude"].calls))
        self.assertIn(result.exit_code, (0, 8, 10))
        self.check(result, result.exit_code)
        accepted = self.sql("SELECT attempt_num FROM review_submissions WHERE disposition='ACCEPTED'")
        state = self.one("SELECT state FROM rounds")[0]
        assignment = self.one("SELECT state FROM review_assignments")[0]
        if result.exit_code == 0:
            self.assertEqual((state, assignment, accepted), ("REVIEWED", "ACCEPTED", [(2,)]))
        elif result.exit_code == 8:
            self.assertEqual((state, assignment, accepted), ("INCOMPLETE", "FAILED", []))
        else:
            self.assertFalse(accepted)
            self.assertIn((state, assignment), [("REVIEWING", "PENDING"), ("INCOMPLETE", "FAILED")])

    def test_next_round(self):
        self.start(["claude"], ["gemini"])
        self.check(self.e.wait_turn("T", "writer", "codex", .01, .05), 9)
        self.check(self.review("gemini"))
        self.check(self.review("claude"))
        self.assertEqual(self.e.get_status("T").data["tasks"][0]["optional_accepted"], 1)
        git(self.root, "commit", "--allow-empty", "-qm", "next")
        sha = git(self.root, "rev-parse", "HEAD")
        self.check(self.e.pass_turn("T", "codex", "review", 2, sha, "next"), 5)
        self.check(self.e.pass_turn("T", "codex", "review", 1, sha, "two\nlines"), 2)
        git(self.root, "tag", "-a", "tagged", "-m", "tag")
        self.check(self.handoff(sha=git(self.root, "rev-parse", "tagged")), 4)
        result = self.handoff(sha=sha)
        self.check(result)
        self.assertEqual(result.stdout_line, f"PASSED T round=2 task_status=OPEN round_state=REVIEWING "
                                             f"turn_role=REVIEWERS commit={sha}")
        self.assertEqual(self.sql("SELECT state, commit_sha FROM rounds ORDER BY round_num"),
                         [("REVIEWED", self.sha), ("REVIEWING", sha)])
        self.assertEqual(self.one("SELECT current_round, turn_role FROM tasks"), (2, "REVIEWERS"))
        self.assertEqual(self.sql("SELECT state, attempt_count FROM review_assignments WHERE round_num=2"),
                         [("PENDING", 0)] * 2)

    def test_orphan_and_reused_pid(self):
        from tests.windows import started_at

        self.start(["claude", "gemini"])
        path = self.coord / "worktrees/T-r1-claude-a1"
        git(self.root, "worktree", "add", "-q", "--detach", str(path), self.sha)
        cmd = [sys.executable, "-B", "-c", "import sys; sys.stdin.read()"]
        old = "2000-01-01T00:00:00Z"
        with subprocess.Popen(cmd, stdin=subprocess.PIPE) as orphan, \
                subprocess.Popen(cmd, stdin=subprocess.PIPE) as reused:
            try:
                for agent, child, stamp in (("claude", orphan, started_at(orphan.pid)),
                                            ("gemini", reused, old)):
                    self.sql("UPDATE review_assignments SET state='RUNNING', attempt_count=1, "
                             "runner_pid=?, runner_started_at=?, active_pid=?, active_pid_started_at=?, "
                             "claim_token=? WHERE agent_id=?", reused.pid, old, child.pid, stamp, agent, agent)
                self.task.unlink()
                self.assertEqual(self.e.get_status().data["stale_assignments"], 2)
                self.assertFalse(self.task.exists())
                result = self.e.reconcile()
                self.check(result)
                self.assertIsNone(reused.poll())
                self.assertEqual(result.data["recovered_assignments"], 2)
                self.assertTrue(exited(orphan.pid, 3000))
                self.assertFalse(path.exists())
                self.assertEqual(self.sql(f"SELECT state, {OWNERS} FROM review_assignments"),
                                 [("PENDING",) + (None,) * 5] * 2)
            finally:
                for child in (orphan, reused):
                    if child.poll() is None:
                        child.kill()

    def test_notification_recovery(self):
        self.start()
        query = "SELECT * FROM notifications"
        self.check_notification("REVIEW_REQUESTED", "REVIEWER", None)
        self.sql("UPDATE notifications SET state='SENDING', claiming_pid=?, claim_token='live', "
                 "claimed_at=created_at, dispatched_at=NULL, attempt_count=1", os.getpid())
        before = self.one(query)
        result = self.e.reconcile()
        self.check(result)
        self.assertEqual(self.one(query), before)
        self.assertEqual(result.data["notifications_dispatched"], 0)
        self.sql("UPDATE notifications SET state='PENDING', claiming_pid=NULL, claim_token=NULL, "
                 "claimed_at=NULL, attempt_count=0")
        self.assertEqual(self.e.get_status().data["pending_notifications"], 1)
        for count in (1, 0):
            result = self.e.reconcile()
            self.check(result)
            self.assertEqual(result.data["notifications_dispatched"], count)
            self.assertEqual(self.one("SELECT state, attempt_count FROM notifications"), ("SKIPPED", 1))

    def mandatory_change(self, change, locality):
        self.start(["claude", "gemini"])
        self.check(self.review("gemini"))
        self.sql("UPDATE agents SET locality=? WHERE agent_id='claude'", locality)
        driver = self.drivers["claude"]
        driver.marker = self.root / "resumed"
        with paused(driver, lambda: self.review("claude"), "before_pid") as pending:
            self.sql(f"UPDATE agents SET {change} WHERE agent_id='claude'")
        self.assertEqual([req.expected_locality for req in driver.calls], [locality])
        with self.subTest(outcome="exit"):
            self.check(pending.result(), 6)
        self.assertFalse(driver.marker.exists())
        self.assertFalse(driver.calls[0].worktree_dir.exists())
        self.assertEqual(self.one("SELECT count(*) FROM review_submissions WHERE agent_id='claude'"), (0,))
        self.assertEqual(self.one("SELECT state FROM rounds"), ("REVIEWING",))
        self.assertEqual(self.one(f"SELECT state, attempt_count, {OWNERS} FROM review_assignments "
                                  "WHERE agent_id='claude'"), ("PENDING", 0) + (None,) * 5)

    def test_revoked_before_pid(self):
        self.mandatory_change("allowed=0", "cloud")

    def test_generation_before_pid(self):
        self.mandatory_change("config_generation=config_generation+1", "local")

    def test_orphan_failure(self):
        from tests.windows import started_at

        self.start(["claude", "gemini"])
        with subprocess.Popen([sys.executable, "-B", "-c", "input()"], stdin=subprocess.PIPE) as child:
            try:
                self.sql("UPDATE review_assignments SET state='RUNNING', attempt_count=1, "
                         "runner_pid=2147483647, runner_started_at='2000-01-01T00:00:00Z', claim_token=agent_id")
                self.sql("UPDATE review_assignments SET active_pid=?, active_pid_started_at=? "
                         "WHERE agent_id='claude'", child.pid, started_at(child.pid))
                # Simulate a Windows refusal only for our own child.
                with patch("kommunai.core.terminate_orphan_process_tree", side_effect=lambda pid, stamp: pid is None):
                    with self.subTest(command="reconcile"):
                        self.check(self.e.reconcile(), 10)
                    with self.subTest(command="recovery"):
                        self.assertEqual(self.sql("SELECT agent_id, state, active_pid, claim_token "
                                                  "FROM review_assignments ORDER BY agent_id"),
                                         [("claude", "RUNNING", child.pid, "claude"),
                                          ("gemini", "PENDING", None, None)])
                    for command in (self.handoff, partial(self.e.close_task, "T", "blocked")):
                        with self.subTest(command=command):
                            self.assertIn(command().exit_code, (5, 10))
            finally:
                if child.poll() is None:
                    child.kill()

    def test_command_results(self):
        agents = self.e.agents_list()
        self.check(agents)
        self.assertIn("AGENT claude model=claude-test family=anthropic locality=cloud allowed=1 "
                      "write_block=UNVERIFIED override=1 session=-", agents.stdout_line.splitlines())
        created = self.e.new_task("T", "Test", "sample file.txt", "codex", ["claude"])
        locked = self.e.lock_task("codex", "T")
        with closing(sqlite3.connect(self.db)) as db:
            version = db.execute("PRAGMA data_version").fetchone()
            status = self.e.get_status("T")
            self.assertEqual(db.execute("PRAGMA data_version").fetchone(), version)
        task, = status.data["tasks"]
        expected = dict(task_id="T", title="Test", status="OPEN", current_round=1, round_state="WRITING",
                        turn_role="WRITER", turn_owner="codex", writer_id="codex", mandatory_accepted=0,
                        mandatory_total=1, optional_accepted=0, optional_total=0, late_optional=0)
        self.assertEqual({key: task[key] for key in expected}, expected)
        stamp, = self.one("SELECT acquired_at FROM writer_lock")
        lock = dict(held=True, agent_id="codex", task_id="T", acquired_at=stamp)
        unlocked = self.e.unlock_task("codex", "T")
        passed = self.handoff()
        reviewed = self.review()
        wake = self.e.wait_turn("T", "writer", "codex", .01, .5)
        pending, = self.one("SELECT count(*) FROM notifications WHERE state='PENDING'")
        reconciled = self.e.reconcile()
        counters = ("recovered_assignments", "cleaned_late_assignments", "notifications_dispatched",
                    "notifications_uncertain", "views_rendered")
        counts = dict.fromkeys(counters, 0)
        counts["notifications_dispatched"] = pending
        counts["views_rendered"] = reconciled.data["views_rendered"]
        self.assertGreaterEqual(counts["views_rendered"], 0)
        for result, line, fields in [
            (self.initial, f"INITIALIZED {self.db} migrated_v1=0", dict(db_path=str(self.db), migrated_v1=False)),
            (created, "CREATED T round=1 writer=codex reviewers=claude turn=codex", {}),
            (locked, "LOCKED T by codex", {}),
            (status, "STATUS lock=codex:T pending_notifications=0 uncertain_notifications=0 stale_assignments=0\n"
                     "TASK T status=OPEN round=1 round_state=WRITING turn_role=WRITER turn_owner=codex "
                     "mandatory=0/1 optional=0/0 late_optional=0",
             dict(lock=lock, pending_notifications=0, uncertain_notifications=0, stale_assignments=0)),
            (unlocked, "UNLOCKED T", {}),
            (passed, "PASSED T round=1 task_status=OPEN round_state=REVIEWING turn_role=REVIEWERS "
                     f"commit={self.sha}", {}),
            (reviewed, "REVIEW_RESULT T round=1 round_state=REVIEWED claimed=1 mandatory_accepted=1/1 "
                       "optional_accepted=0/0", {}),
            (wake, "WAKE T task_status=OPEN round=1 round_state=REVIEWED turn_role=WRITER turn_owner=codex",
             dict(task_id="T", task_status="OPEN", round=1, round_state="REVIEWED",
                  turn_role="WRITER", turn_owner="codex")),
            (reconciled, "RECONCILED " + " ".join(f"{k}={v}" for k, v in counts.items()), counts),
        ]:
            with self.subTest(command=result.command):
                self.check(result)
                self.assertEqual(result.stdout_line, line)
                for key, value in fields.items():
                    self.assertEqual(result.data[key], value)

    def test_check_spawned_forbidden(self):
        with patch.dict(os.environ, {"KOMMUNAI_SPAWNED": "1", "KOMMUNAI_ACTIVE_AGENT": "claude"}):
            result = self.e.check_agents("claude")
            self.check(result, 6)
            self.assertIn("forbidden inside spawned reviewer subprocess", result.error)

    def test_check_agent_eligibility(self):
        # 1. Not allowed -> 6
        self.sql("UPDATE agents SET allowed=0 WHERE agent_id='claude'")
        res = self.e.check_agents("claude")
        self.check(res, 6)
        self.assertIn("not allowed", res.error)
        self.assertEqual(len(self.drivers["claude"].checks), 0)

        # 2. Model unknown -> 6
        self.sql("UPDATE agents SET allowed=1, configured_model='unknown' WHERE agent_id='claude'")
        res = self.e.check_agents("claude")
        self.check(res, 6)
        self.assertIn("unknown", res.error)
        self.assertEqual(len(self.drivers["claude"].checks), 0)

        # 3. require_local violation -> 6
        self.sql("UPDATE agents SET configured_model='claude-test', locality='cloud' WHERE agent_id='claude'")
        self.sql("INSERT OR REPLACE INTO project_config (key, value) VALUES ('require_local', '1')")
        res = self.e.check_agents("claude")
        self.check(res, 6)
        self.assertIn("require_local", res.error)
        self.assertEqual(len(self.drivers["claude"].checks), 0)

        # 4. BREACHED or UNVERIFIED is NOT an obstacle for check
        self.sql("INSERT OR REPLACE INTO project_config (key, value) VALUES ('require_local', '0')")
        self.sql("UPDATE agents SET write_block_status='BREACHED', write_block_override=0 WHERE agent_id='claude'")
        res = self.e.check_agents("claude")
        self.check(res, 0)
        self.assertEqual(len(self.drivers["claude"].checks), 1)

    def test_check_locality_of_mismatch(self):
        self.drivers["claude"].locality_of = lambda model: "local"
        self.sql("UPDATE agents SET locality='cloud' WHERE agent_id='claude'")
        res = self.e.check_agents("claude")
        self.check(res, 6)
        self.assertIn("locality", res.error)
        self.assertEqual(len(self.drivers["claude"].checks), 0)

    def test_check_all_fresh_read_and_skipped_unallowed(self):
        def revoke(_repo):
            self.sql("UPDATE agents SET allowed=0 WHERE agent_id='gemini'")

        self.drivers["agy"].check_hook = revoke
        res = self.e.check_agents(check_all=True)
        self.check(res, 6)
        self.assertIn("CHECK gemini SKIPPED write_block=UNVERIFIED reason=agent is not allowed",
                      res.stdout_line)
        self.assertEqual(len(self.drivers["gemini"].checks), 0)
        self.assertGreater(len(self.drivers["claude"].checks), 0)

    def test_agents_allow_confirmation_prompt(self):
        captured = []
        engine = KommunEngine(self.root, drivers=self.drivers,
                              confirm_fn=lambda prompt: (captured.append(prompt), True)[1])
        res = engine.agents_allow(["claude"], require_local=True,
                                  allow_unverified_write_block=True, reason="verified isolation")
        self.check(res, 0)
        self.assertTrue(captured)
        prompt = captured[0]
        self.assertIn("require_local: 0 -> 1", prompt)
        self.assertIn("allow_unverified_write_block", prompt)
        self.assertIn("verified isolation", prompt)

    def test_dirty_worktree_breach(self):
        self.start(["claude"])
        self.drivers["claude"].hook = lambda req: (req.worktree_dir / "stray.txt").touch()
        res = self.review("claude")
        self.check(res, 8)
        self.assertEqual(self.policy()[0], "BREACHED")
        self.assertEqual(self.one("SELECT state, attempt_count FROM review_assignments "
                                  "WHERE agent_id='claude'"), ("FAILED", 1))
        self.assertEqual(self.sql("SELECT disposition, rejection_reason FROM review_submissions "
                                  "WHERE agent_id='claude'"), [("REJECTED", "DIRTY_WORKTREE")])

    def test_codex_queue_policy_and_pair_path(self):
        self.start()
        self.sql("UPDATE agents SET session_id='codex-session' WHERE agent_id='codex'")
        self.sql("INSERT OR REPLACE INTO notifications (notification_id, task_id, round_num, "
                 "target_role, target_agent, event_type, payload_json, state, attempt_count, created_at) "
                 "VALUES ('T:r1:CODEX_QUEUE', 'T', 1, 'WRITER', 'codex', 'ROUND_REVIEWED', '{}', "
                 "'PENDING', 0, '2024-01-01T00:00:00Z')")

        def rearm():
            self.sql("UPDATE notifications SET state='PENDING', claim_token=NULL, claiming_pid=NULL, "
                     "claimed_at=NULL, dispatched_at=NULL, attempt_count=0 "
                     "WHERE notification_id='T:r1:CODEX_QUEUE'")

        state = "SELECT state FROM notifications WHERE notification_id='T:r1:CODEX_QUEUE'"
        with patch.object(KommunEngine, "_try_send_codex_queue", return_value="SENT") as sender:
            # 1. Unallowed codex: SKIPPED and no real Codex process is attempted.
            self.sql("UPDATE agents SET allowed=0 WHERE agent_id='codex'")
            rearm()
            self.e.reconcile()
            self.assertEqual(self.one(state), ("SKIPPED",))
            sender.assert_not_called()

            # 2. require_local violation: SKIPPED and no real Codex process is attempted.
            self.sql("UPDATE agents SET allowed=1, locality='cloud' WHERE agent_id='codex'")
            self.sql("INSERT OR REPLACE INTO project_config (key, value) VALUES ('require_local', '1')")
            rearm()
            self.e.reconcile()
            self.assertEqual(self.one(state), ("SKIPPED",))
            sender.assert_not_called()

            # 3. Allowed+local: exactly one queue attempt with the bound session id.
            self.sql("INSERT OR REPLACE INTO project_config (key, value) VALUES ('require_local', '0')")
            rearm()
            self.e.reconcile()
            self.assertEqual(self.one(state), ("SENT",))
            sender.assert_called_once()
            self.assertEqual(sender.call_args.kwargs["session_id"], "codex-session")

        # 4. Invalid PAIR_CODEX never falls back to PATH and never runs a process.
        with patch("kommunai.core.shutil.which") as which, patch("kommunai.core.subprocess.run") as run:
            with patch.dict(os.environ, {"PAIR_CODEX": "relative_or_non_existent.exe"}):
                self.assertEqual(self.e._try_send_codex_queue("codex-session", "msg"), "SKIPPED")
        which.assert_not_called()
        run.assert_not_called()

    def test_agents_bind_audit_and_confirmation(self):
        denied = KommunEngine(self.root, drivers=self.drivers, confirm_fn=lambda _: False)
        self.check(denied.agents_bind("codex", "session-123"), 6)

        self.sql("UPDATE agents SET session_id='old-session' WHERE agent_id='codex'")
        self.check(self.e.agents_bind("codex", "new-session"))
        self.assertEqual(self.one("SELECT session_id FROM agents WHERE agent_id='codex'"), ("new-session",))
        audit = self.one("SELECT command, details_json FROM audit_log "
                         "WHERE command='agents bind' ORDER BY audit_id DESC LIMIT 1")
        self.assertEqual(audit[0], "agents bind")
        details = json.loads(audit[1])
        self.assertEqual(details["agent_id"], "codex")
        self.assertEqual(details["old_session_id"], "old-session")
        self.assertEqual(details["new_session_id"], "new-session")

    def test_breach_on_write_with_retryable_error(self):
        self.start(["claude"])
        driver = self.drivers["claude"]
        driver.responses = ("empty", "ok")
        driver.hook = lambda req: (req.worktree_dir / "stray.txt").touch()
        self.check(self.review("claude"), 8)
        self.assertEqual(self.policy()[0], "BREACHED")
        self.assertEqual(len(driver.calls), 1)
        self.assertEqual(self.one("SELECT state, attempt_count FROM review_assignments "
                                  "WHERE agent_id='claude'"), ("FAILED", 1))
        self.assertEqual(self.one("SELECT rejection_reason FROM review_submissions "
                                  "WHERE agent_id='claude'"), ("EMPTY_OUTPUT",))

    def test_git_measurement_error_is_not_breach(self):
        self.start(["claude"])
        original = KommunEngine._git_status_porcelain_ignored
        measurements = []

        def flaky(engine_self, repo_dir):
            measurements.append(repo_dir)
            if len(measurements) == 1:
                raise RuntimeError("probe failed")
            return original(engine_self, repo_dir)

        with patch.object(KommunEngine, "_git_status_porcelain_ignored", new=flaky):
            # Tek review cagrisi iki denemeyi kendisi yapar: ilki olcum hatasiyla
            # DIRTY_WORKTREE olur, ikinci deneme temiz olcer ve kabul edilir.
            self.check(self.review("claude"))
        self.assertEqual(len(measurements), 2)
        self.assertEqual(self.policy()[0], "UNVERIFIED")
        self.assertEqual(self.sql("SELECT disposition, rejection_reason FROM review_submissions "
                                  "WHERE agent_id='claude' ORDER BY attempt_num"),
                         [("REJECTED", "DIRTY_WORKTREE"), ("ACCEPTED", None)])

    def test_head_change_is_write_evidence_when_status_fails(self):
        self.start(["claude"])
        driver = self.drivers["claude"]

        def commit_in_worktree(req):
            (req.worktree_dir / "stray.txt").write_text("x", encoding="utf-8")
            git(req.worktree_dir, "add", "stray.txt")
            git(req.worktree_dir, "commit", "-qm", "agent commit")

        driver.hook = commit_in_worktree
        with patch.object(KommunEngine, "_git_status_porcelain_ignored",
                          side_effect=RuntimeError("status failed")):
            self.review("claude")
        self.assertEqual(self.policy()[0], "BREACHED")

    def test_driver_exception_is_not_write_evidence(self):
        self.start(["claude"])
        with patch.object(self.drivers["claude"], "run_review",
                          side_effect=RuntimeError("driver failed")):
            self.review("claude")
        self.assertNotEqual(self.policy()[0], "BREACHED")

    def test_late_write_with_retryable_error_breaches(self):
        self.start(["claude"], ["gemini"])
        driver = self.drivers["gemini"]
        driver.responses = ("empty",)
        driver.hook = lambda req: (req.worktree_dir / "late.txt").touch()
        with paused(driver, lambda: self.review("gemini"), "after_pid") as late:
            self.check(self.review("claude"))
            self.check(self.e.close_task("T", "done"))
        self.check(late.result())
        self.assertEqual(self.one("SELECT write_block_status FROM agents "
                                  "WHERE agent_id='gemini'"), ("BREACHED",))

    def test_check_single_agent_fresh_read(self):
        original = self.e._git_init_empty_repo

        def prepare(path):
            original(path)
            self.sql("UPDATE agents SET allowed=0 WHERE agent_id='claude'")

        with patch.object(KommunEngine, "_git_init_empty_repo", side_effect=prepare):
            res = self.e.check_agents("claude")
        self.check(res, 6)
        self.assertIn("agent is not allowed", res.error)
        self.assertEqual(len(self.drivers["claude"].checks), 0)

    def test_check_reads_agent_and_policy_in_one_snapshot(self):
        statements = []

        def recorder(path):
            conn = connect_ro(path)

            class Proxy:
                def execute(self, sql, *args):
                    statements.append(sql)
                    return conn.execute(sql, *args)

                def __getattr__(self, name):
                    return getattr(conn, name)

            return Proxy()

        with patch("kommunai.core.connect_ro", side_effect=recorder):
            self.check(self.e.check_agents("claude"))
        self.assertFalse([s for s in statements
                          if s.strip().startswith("SELECT value FROM project_config")])
        self.assertTrue([s for s in statements
                         if "FROM agents a" in s and "require_local" in s])

    def test_skipped_line_carries_write_block_on_both_rejection_paths(self):
        self.sql("UPDATE agents SET allowed=0, write_block_override=0, "
                 "write_block_status='BREACHED' WHERE agent_id='claude'")
        res = self.e.check_agents("claude")
        self.check(res, 6)
        self.assertIn("CHECK claude SKIPPED write_block=BREACHED reason=agent is not allowed",
                      res.stdout_line)
        self.assertEqual(res.data["results"][0]["write_block"], "BREACHED")

        self.sql("UPDATE agents SET allowed=1 WHERE agent_id='claude'")
        original = self.e._git_init_empty_repo

        def revoke(path):
            original(path)
            self.sql("UPDATE agents SET allowed=0 WHERE agent_id='claude'")

        with patch.object(KommunEngine, "_git_init_empty_repo", side_effect=revoke):
            res = self.e.check_agents("claude")
        self.check(res, 6)
        self.assertIn("CHECK claude SKIPPED write_block=BREACHED reason=agent is not allowed",
                      res.stdout_line)

    def test_codex_queue_rechecks_before_send(self):
        self.start()
        self.sql("UPDATE agents SET session_id='codex-session' WHERE agent_id='codex'")
        self.sql("INSERT OR REPLACE INTO notifications (notification_id, task_id, round_num, "
                 "target_role, target_agent, event_type, payload_json, state, attempt_count, created_at) "
                 "VALUES ('T:r1:CODEX_QUEUE', 'T', 1, 'WRITER', 'codex', 'ROUND_REVIEWED', '{}', "
                 "'PENDING', 0, '2024-01-01T00:00:00Z')")
        codex = self.root / "codex.exe"
        codex.write_text("", encoding="utf-8")

        def probe(argv, **kwargs):
            self.sql("UPDATE agents SET allowed=0 WHERE agent_id='codex'")
            return subprocess.CompletedProcess(argv, 0, "", "")

        with patch.dict(os.environ, {"PAIR_CODEX": str(codex)}), \
                patch("kommunai.core.subprocess.run", side_effect=probe), \
                patch("kommunai.core._load_process_module", side_effect=ImportError):
            self.e.reconcile()
        self.assertEqual(self.one("SELECT state FROM notifications "
                                  "WHERE notification_id='T:r1:CODEX_QUEUE'"), ("SKIPPED",))

    def test_agents_bind_reads_old_session_inside_update(self):
        self.sql("UPDATE agents SET session_id='A' WHERE agent_id='codex'")

        def confirm(_prompt):
            self.sql("UPDATE agents SET session_id='B' WHERE agent_id='codex'")
            return True

        engine = KommunEngine(self.root, drivers=self.drivers, confirm_fn=confirm)
        self.check(engine.agents_bind("codex", "C"))
        details = json.loads(self.one("SELECT details_json FROM audit_log "
                                      "WHERE command='agents bind' ORDER BY audit_id DESC LIMIT 1")[0])
        self.assertEqual((details["old_session_id"], details["new_session_id"]), ("B", "C"))

    def test_agents_allow_conflict_when_policy_changed(self):
        self.sql("INSERT OR REPLACE INTO project_config (key, value) VALUES ('require_local', '0')")

        def confirm(_prompt):
            self.sql("INSERT OR REPLACE INTO project_config (key, value) VALUES ('require_local', '1')")
            return True

        engine = KommunEngine(self.root, drivers=self.drivers, confirm_fn=confirm)
        res = engine.agents_allow(["claude"], require_local=False)
        self.check(res, 5)
        self.assertEqual(self.one("SELECT value FROM project_config WHERE key='require_local'"), ("1",))
