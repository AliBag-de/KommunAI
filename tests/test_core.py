from functools import partial

from kommunai.core import KommunEngine
from tests.support import FakeDriver, MODELS, Repo, git, paused, race
from tests.windows import exited

OWNERS = "runner_pid, runner_started_at, active_pid, active_pid_started_at, claim_token"


class Contract(Repo):
    def engine(self):
        return KommunEngine(self.root, drivers=self.drivers, confirm_fn=lambda _: True)

    def check(self, result, code=0):
        self.assertEqual((result.exit_code, result.ok), (code, code == 0), result)

    def setUp(self):
        super().setUp()
        self.drivers = {a: FakeDriver(a) for a in MODELS}
        self.e = self.engine()
        self.check(self.e.init_project(list(MODELS)))
        for agent, (_, model) in MODELS.items():
            self.check(self.e.agents_configure(agent, model, reason="fixture"))
        self.check(self.e.agents_allow(list(MODELS), allow_unverified_write_block=True,
                                       reason="isolated fake drivers"))
        self.task = self.coord / "tasks/T.md"
        self.reports = self.coord / "reviews/T"

    def new(self, mandatory=("claude",), optional=()):
        self.check(self.e.new_task("T", "Test", "codex", list(mandatory), list(optional), True))

    def handoff(self, target="review", sha=None):
        return self.engine().pass_turn("T", "codex", target, 1, sha or self.sha, "ready")

    def start(self, *args):
        self.new(*args)
        self.check(self.handoff())

    def review(self, agent=None):
        return self.engine().run_review("T", 1, agent, timeout_sec=5)

    def test_lock_race(self):
        self.new()
        self.check(self.e.new_task("U", "Second", "gemini", ["claude"]))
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
        self.check(self.handoff(sha="0" * 40), 4)
        self.assertCountEqual([r.exit_code for r in race(self.handoff, self.handoff)], [0, 5])
        self.assertEqual(self.one("SELECT state, commit_sha, tree_sha FROM rounds"),
                         ("REVIEWING", self.sha, self.tree))
        self.assertEqual(self.one("SELECT state, attempt_count FROM review_assignments"),
                         ("PENDING", 0))

    def test_roles_and_reassignment(self):
        for agent in ("codex", "agy"):
            self.check(self.e.new_task("X", "Invalid", agent, [agent]), 6)
        self.check(self.e.new_task("X", "Family", "gemini", ["agy"], ["claude"], True), 6)
        self.new()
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
        self.check(self.review("gemini"))
        self.assertEqual(self.one("SELECT count(*) FROM review_submissions WHERE disposition='ACCEPTED'"), (2,))
        self.assertEqual(len(list(self.reports.rglob("*.md"))), 2)
        self.assertIn("claude-test (unverified / dogrulanmadi)", self.task.read_text("utf-8"))
        self.check(self.handoff(), 5)
        git(self.root, "commit", "--allow-empty", "-qm", "change")
        self.check(self.handoff("user", git(self.root, "rev-parse", "HEAD")), 5)
        self.check(self.handoff("user"))

    def test_seal_before_pid_commit(self):
        self.start(["claude"], ["gemini"])
        driver = self.drivers["gemini"]
        driver.marker = self.root / "resumed"
        with paused(driver, lambda: self.review("gemini"), "before_pid"):
            self.assertEqual(self.one("SELECT state, active_pid FROM review_assignments "
                                      "WHERE agent_id='gemini'"), ("RUNNING", None))
            self.check(self.review("claude"))
            self.assertEqual(self.one("SELECT state FROM review_assignments WHERE agent_id='gemini'"),
                             ("CLOSED_LATE",))
        self.assertEqual(self.one(f"SELECT state, attempt_count, finished_at IS NOT NULL, {OWNERS} "
                                  "FROM review_assignments WHERE agent_id='gemini'"),
                         ("SKIPPED", 1, 1) + (None,) * 5)
        self.assertEqual(len(driver.calls), 1)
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
        self.assertEqual(driver.finished[0].stdout.strip(), "resumed")
        sid, disposition, reason = self.one("SELECT submission_id, disposition, rejection_reason "
                                            "FROM review_submissions WHERE agent_id='gemini'")
        self.assertEqual((disposition, reason), ("LATE_IGNORED", "ROUND_ALREADY_CLOSED"))
        self.assertEqual(self.one("SELECT status FROM tasks"), ("CLOSED",))
        self.assertEqual(self.one(f"SELECT {OWNERS} FROM review_assignments WHERE agent_id='gemini'"),
                         (None,) * 5)
        self.assertTrue((self.reports / f"late/{sid}-gemini.md").is_file())
        self.assertIn("late_optional=1", self.task.read_text("utf-8"))

    def test_concurrent_reports(self):
        self.start(["claude", "gemini"])
        for result in race(partial(self.review, "claude"), partial(self.review, "gemini")):
            self.check(result)
        self.assertEqual(self.one("SELECT state FROM rounds"), ("REVIEWED",))
        self.assertEqual(self.one("SELECT count(*) FROM notifications WHERE event_type='ROUND_REVIEWED'"), (1,))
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
        self.check(self.e.reopen_task("T", "retry"))
        self.assertEqual(self.sql("SELECT state FROM rounds ORDER BY round_num"),
                         [("INCOMPLETE",), ("WRITING",)])

    def test_stale_attempt_does_not_clear_new_claim(self):
        self.start()
        with paused(self.drivers["claude"], self.review):
            self.sql("UPDATE review_assignments SET attempt_count=2, claim_token='replacement'")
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
        self.check(self.e.reconcile())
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
        self.check(self.e.reconcile())
        self.assertEqual(self.one(f"SELECT last_error, {OWNERS} FROM review_assignments WHERE agent_id='gemini'"),
                         ("RUNNER_CRASHED_LATE",) + (None,) * 5)
        self.assertEqual(self.one("SELECT state FROM rounds"), ("REVIEWED",))
        for path, data in snapshots.items():
            self.assertEqual(path.read_bytes(), data)
            self.assertNotIn(b"\r", data)
