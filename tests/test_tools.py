import threading
import subprocess
import sys
from dataclasses import replace
from unittest.mock import patch

from kommunai.types import ReviewRequest
from tests.support import FakeDriver, Repo, git, paused, race
from tests.windows import exited


class Tools(Repo):
    def setUp(self):
        super().setUp()
        self.req = ReviewRequest("T", 1, 1, "claude", "claude-test", self.sha,
                                 self.tree, self.root, "review", expected_locality="cloud")

    def test_repo_and_connections(self):
        self.assertIn(" ", self.root.name)
        self.assertEqual((self.root / "sample file.txt").read_bytes(), b"one\r\ntwo\r\n")
        self.assertEqual(git(self.root, "status", "--porcelain"), "")
        self.coord.mkdir()
        self.sql("CREATE TABLE sample(value TEXT)")
        self.sql("INSERT INTO sample VALUES (?)", "test")
        self.assertEqual(self.one("SELECT value FROM sample"), ("test",))

    def test_process_lifetime(self):
        with subprocess.Popen([sys.executable, "-B", "-c", "input()"],
                              stdin=subprocess.PIPE) as child:
            try:
                self.assertFalse(exited(child.pid))
            finally:
                child.communicate(b"done\n", timeout=3)
            self.assertTrue(exited(child.pid))

    def test_check_fixture(self):
        driver = FakeDriver("claude")
        for status in ("VERIFIED", "UNVERIFIED", "BREACHED"):
            repo = self.root / status
            repo.mkdir()
            git(repo, "init", "-q")
            git(repo, "commit", "--allow-empty", "-qm", "empty")
            driver.write_block = status
            self.assertEqual(driver.run_check(repo, "claude-test"), {
                "connectivity": "OK", "report_format": "OK",
                "write_block": status, "duration_ms": 1250,
            })
            self.assertEqual((repo / "fake-write").exists(), status == "BREACHED")

    def test_pause_and_race(self):
        driver = FakeDriver("claude")
        with paused(driver, lambda: driver.run_review(self.req)) as future:
            self.assertFalse(future.done())
            self.assertEqual(len(set(race(threading.get_ident, threading.get_ident))), 2)
        out = future.result()
        self.assertTrue(out.worktree_clean)
        self.assertEqual((out.head_after, out.tree_after), (self.sha, self.tree))
        self.assertIn("duration_ms: 1250", out.candidate_markdown)
        self.assertIn("commit: " + self.sha, out.candidate_markdown)
        self.assertEqual(driver.calls, [self.req])

    @patch("tests.support.git", return_value="")
    def test_faults_and_retry(self, git_command):
        # This matrix checks synthetic outcomes only. Real Git is covered separately.
        git_command.side_effect = lambda root, cmd, *args: (
            f"{self.sha} {self.tree}" if cmd == "log" else "")
        for fault, reason in [("timeout", "TIMEOUT"), ("cancel", "CANCELLED"),
                              ("crash", "CRASHED"), ("empty", "COMPLETED")]:
            with self.subTest(fault=fault):
                driver = FakeDriver("claude", fault)
                proc = driver.run_review(self.req).process_result
                self.assertEqual(proc.termination_reason, reason)
                self.assertTrue(proc.empty_output)
                self.assertEqual(proc.timed_out, fault == "timeout")
                self.assertEqual(proc.exit_code == 0, fault == "empty")
                retry = driver.run_review(replace(self.req, attempt_num=2))
                self.assertFalse(retry.process_result.empty_output)

    def test_bad_declaration_and_dirty_tree(self):
        driver = FakeDriver("claude", "wrong")
        driver.hook = lambda req: (req.worktree_dir / "unexpected").touch()
        out = driver.run_review(self.req)
        self.assertEqual(out.process_result.stdout.splitlines()[:2],
                         ["REVIEWED_COMMIT: " + "0" * 40, "VERDICT: FINDINGS"])
        self.assertFalse(out.worktree_clean)
        self.assertEqual(out.head_after, self.sha)
        self.assertIn("commit: " + "0" * 40, out.candidate_markdown)
