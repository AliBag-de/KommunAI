import json
from pathlib import Path
import tempfile
from unittest.mock import patch

from kommunai import abilities, background, panel, writing
from kommunai.core import KommunEngine
from kommunai.drivers import get_default_drivers
from kommunai.drivers.base import AgentAnswer, CliDriver, Launch
from kommunai.panel_actions import PanelActions
from kommunai.types import ProcessResult
from tests.support import git
from tests.test_mcp import Mcp as McpBase


class Writer(CliDriver):
    """Stands in for the writing agent; `act` changes the project."""

    def __init__(self, act=lambda root: None, text="Done.", exit_code=0, stderr=""):
        self.act, self.text, self.exit_code, self.stderr, self.prompts = act, text, exit_code, stderr, []

    def _run(self, prompts, model, repo, timeout_sec, cancel_event=None, on_start=None):
        self.prompts += prompts
        self.act(repo)
        return ProcessResult(self.exit_code, "", self.stderr, 1, False, "COMPLETED", True), False

    def parse_output(self, result):
        return AgentAnswer(text=self.text)


class Writing(McpBase):
    def setUp(self):
        super().setUp()
        self.jobs, self.dialogs, self.answer = [], [], lambda: True
        self.server._start_job = lambda root, log, *command: self.jobs.append(command)
        self.sql("UPDATE agents SET allowed = 1, write_block_status = 'VERIFIED'")
        self.sql("UPDATE agents SET configured_model = 'some-model'")
        self.create()

    def give(self, error=False):
        return self.tool("let_agent_write", task_id="T", instructions="Fix the bell.", error=error)

    def work(self, job, driver):
        abilities.run_work(self.root, job, driver)
        return self.tool("wait_answer", job=job)

    def lock(self):
        return self.sql("SELECT task_id, agent_id FROM writer_lock")

    def state(self):
        return panel.read_panel_state(self.db)

    def reassign(self, code="EXIT_OK", writer="claude", round_num=1):
        def ask(_, text):
            self.dialogs.append(text)
            return self.answer()

        actions = PanelActions(self.root, ask, lambda root, **options: KommunEngine(root, drivers=self.drivers, **options))
        reply = actions.run({"action": "reassign", "lang": "tr", "task_id": "T", "round": round_num,
                             "writer_id": writer, "reason": "Panelden verildi"})
        self.assertEqual(reply["code"], code, reply)

    def test_the_writer_works_in_the_project_and_the_coordinator_hands_over(self):
        sent = self.give()
        self.assertEqual((sent["agent"], self.jobs, self.lock()), ("codex", [("work", sent["job"])], [("T", "codex")]))
        self.assertIn("already writes", self.give(error=True)["error"])
        driver = Writer(lambda root: (root / "new.txt").write_text("x", encoding="utf-8"))
        done = self.work(sent["job"], driver)
        self.assertEqual((done["state"], done["answer"], "?? new.txt" in done["changed"]), ("DONE", "Done.", True))
        self.assertIn("sample file.txt", driver.prompts[0])
        self.assertIn("Fix the bell.", driver.prompts[0])
        self.assertEqual(self.lock(), [("T", "codex")])
        self.assertEqual(self.submit()["round"], 1)  # Gives the lock of the writer back.
        self.assertEqual(self.lock(), [])

    def test_a_failed_writer_gives_the_lock_back_and_the_user_is_told(self):
        cases = {
            "no API key": Writer(text="", exit_code=1, stderr="no API key"),
            "CANNOT": Writer(text="CANNOT: too big"),
            "exit code 3": Writer(exit_code=3),
        }
        for expected, driver in cases.items():
            with self.subTest(expected):
                failed = self.work(self.give()["job"], driver)
                self.assertEqual(failed["state"], "FAILED")
                self.assertIn(expected, failed["error"])
                self.assertIn("panel", failed["next"])
                self.assertEqual(self.lock(), [])
        item, = [item for item in self.state()["pending_decisions"] if item["kind"] == "writer_failed"]
        self.assertEqual((item["task_id"], item["agent_id"]), ("T", "codex"))
        self.tool("start_writing", task_id="T", agent="codex")  # Somebody works again.
        self.assertNotIn("writer_failed", [item["kind"] for item in self.state()["pending_decisions"]])

    def test_no_second_writer_and_no_foreign_lock_is_taken_away(self):
        self.tool("start_writing", task_id="T", agent="codex")
        self.assertIn("already held", self.give(error=True)["error"])
        self.assertEqual((self.lock(), self.jobs), ([("T", "codex")], []))
        self.sql("DELETE FROM writer_lock")
        job = self.give()["job"]
        self.assertIn("already writes", self.tool("start_writing", task_id="T", agent="codex", error=True)["error"])
        self.sql("UPDATE writer_lock SET acquired_at = 'another start'")
        self.assertEqual(self.work(job, Writer())["state"], "FAILED")
        self.assertEqual(self.lock(), [("T", "codex")])

    def test_only_new_changes_are_reported_as_work(self):
        (self.root / "old.txt").write_text("1", encoding="utf-8")
        (self.root / "both.txt").write_text("1", encoding="utf-8")

        def act(root):
            (root / "both.txt").write_text("2", encoding="utf-8")
            git(root, "add", "old.txt")

        done = self.work(self.give()["job"], Writer(act))
        self.assertEqual(done["changed"], ["?? both.txt"])
        self.assertIn("A  old.txt", done["changed_before"])
        again = self.work(self.give()["job"], Writer())  # The lock of the finished start may be used again.
        self.assertEqual((again["state"], again["changed"]), ("DONE", []))

    def test_permission_is_read_again_after_the_driver_check(self):
        class Slow(Writer):
            def _run(inner, *args, **kwargs):
                self.sql("UPDATE agents SET allowed = 0")
                inner.verify_launch(None, 1)
                return super()._run(*args, **kwargs)

        driver = Slow()
        self.assertIn("not allowed", self.work(self.give()["job"], driver)["error"])
        self.assertEqual(driver.prompts, [])

    def test_a_writer_that_lives_without_a_recorded_process(self):
        job = self.give()["job"]
        with background.exclusive(self.root / "coordination" / "work" / job / "job"):
            with patch.object(writing, "_START_GRACE_SEC", -1.0):
                self.assertTrue(self.state()["tasks"][0]["writer_runs"])
                self.reassign("EXIT_CONFLICT")
        self.assertEqual(self.dialogs, [])

    def test_a_dead_writer_counts_as_failed(self):
        job = self.give()["job"]
        self.assertTrue(self.state()["tasks"][0]["writer_runs"])
        with patch.object(writing, "_START_GRACE_SEC", -1.0):
            self.assertFalse(self.state()["tasks"][0]["writer_runs"])
            self.assertIn("writer_failed", [item["kind"] for item in self.state()["pending_decisions"]])
            self.assertNotEqual(self.give()["job"], job)
            self.tool("wait_answer", job=self.jobs[-1][1])
            self.assertEqual(self.lock(), [])
            self.assertEqual(self.work(job, Writer())["state"], "FAILED")  # A dead job never starts again.

    def test_changed_git_settings_stop_the_work(self):
        def plant(root):
            (root / ".git" / "hooks").mkdir(exist_ok=True)
            (root / ".git" / "hooks" / "pre-commit").write_text("#!/bin/sh\n", encoding="utf-8")

        failed = self.work(self.give()["job"], Writer(plant))
        self.assertEqual(failed["state"], "FAILED")
        self.assertIn("pre-commit", failed["error"])
        self.assertFalse((self.root / ".git" / "hooks" / "pre-commit").exists())
        config = self.root / ".git" / "config"
        git(self.root, "config", "core.hooksPath", ".git/own")
        before = config.read_bytes()

        def break_settings(root):
            config.write_text("[broken", encoding="utf-8")
            (root / ".git" / "own").mkdir()
            (root / ".git" / "own" / "pre-commit").write_text("x", encoding="utf-8")

        self.assertIn("own", self.work(self.give()["job"], Writer(break_settings))["error"])
        self.assertEqual((config.read_bytes(), (self.root / ".git" / "own" / "pre-commit").exists()), (before, False))

    def test_what_changed_before_the_start_stops_it(self):
        for change, undo in (
            ("UPDATE agents SET allowed = 0 WHERE agent_id = 'codex'", "UPDATE agents SET allowed = 1"),
            ("UPDATE agents SET configured_model = 'other'", "UPDATE agents SET configured_model = 'some-model'"),
            ("UPDATE tasks SET turn_owner = 'claude'", "UPDATE tasks SET turn_owner = 'codex'"),
            ("DELETE FROM writer_lock", "SELECT 1"),
        ):
            with self.subTest(change):
                job = self.give()["job"]
                self.sql(change)
                driver = Writer()
                self.assertEqual(self.work(job, driver)["state"], "FAILED")
                self.assertEqual(driver.prompts, [])
                self.sql(undo)

    def test_who_may_not_write(self):
        self.sql("UPDATE agents SET write_block_status = 'UNVERIFIED', write_block_override = 0 WHERE agent_id = 'codex'")
        self.assertIn("not checked", self.give(error=True)["error"])
        self.assertEqual((self.jobs, self.lock()), ([], []))
        self.sql("UPDATE agents SET write_block_status = 'VERIFIED'")
        self.sql("INSERT INTO writer_lock VALUES (1, 'T', 'claude', 'now')")
        self.assertIn("already held", self.give(error=True)["error"])

    def test_a_start_that_fails_leaves_no_lock(self):
        def broken(*_):
            raise OSError("no process")

        self.server._start_job = broken
        self.assertIn("no process", self.give(error=True)["error"])
        self.assertEqual(self.lock(), [])

    def test_the_user_gives_the_task_to_another_agent(self):
        self.assertEqual(self.state()["tasks"][0]["successors"], ["agy", "dsh"])  # claude is the only reviewer.
        self.sql("INSERT INTO task_reviewers VALUES ('T', 'agy', 1)")
        self.assertEqual(self.state()["tasks"][0]["successors"], ["agy", "claude", "dsh"])
        self.answer = lambda: False
        self.reassign("DECLINED")
        self.answer = lambda: True
        self.reassign("EXIT_NOT_FOUND", writer="nobody")
        self.reassign("CHANGED", round_num=2)
        job = self.give()["job"]
        self.reassign("EXIT_CONFLICT")
        self.work(job, Writer(text=""))
        self.tool("start_writing", task_id="T", agent="codex")
        self.reassign()
        self.assertEqual(len(self.dialogs), 2)
        for part in ("codex → claude", "İnceleyecekler: agy\n", "Yazma kilidi kaldırılacak"):
            self.assertIn(part, self.dialogs[-1])
        self.assertEqual(self.one("SELECT writer_id, turn_owner FROM tasks"), ("claude", "claude"))
        self.assertEqual(self.sql("SELECT agent_id FROM task_reviewers"), [("agy",)])
        self.assertEqual(self.lock(), [])
        self.assertIn("released_lock_of", self.one("SELECT details_json FROM audit_log WHERE command = 'reassign'")[0])
        self.assertEqual([item for item in self.state()["pending_decisions"] if item["kind"] == "writer_failed"], [])
        self.assertEqual(self.give()["agent"], "claude")

    def test_a_change_during_the_dialog_is_noticed(self):
        def answer():
            self.check(self.engine().lock_task("codex", "T"))  # As from a terminal.
            return True

        self.answer = answer
        self.reassign("CHANGED", writer="dsh")
        self.assertEqual(self.one("SELECT writer_id FROM tasks"), ("codex",))

    def test_no_writer_starts_while_the_user_decides(self):
        with background.exclusive(background.job_log(self.root, "write")), patch.object(
            background.msvcrt, "locking", side_effect=OSError("taken")
        ):
            self.assertIn("deciding", self.give(error=True)["error"])

    def test_each_agent_may_write_only_in_the_project(self):
        with tempfile.TemporaryDirectory() as scratch:
            for agent, driver in get_default_drivers().items():
                if agent not in writing.WRITERS:
                    continue
                with self.subTest(agent), patch("kommunai.drivers.agents.resolve_command", return_value=[agent]):
                    place = Path(scratch) / agent
                    place.mkdir()
                    launch = writing.allow_writing(agent, driver.build_launch(["x"], "m", place, self.root), place, self.root)
                self.assertNotIn("read-only", launch.argv)
                if agent == "codex":
                    self.assertIn('approval_policy="never"', launch.argv)
                    self.assertEqual(launch.argv[-1], "-")
                if agent == "agy":
                    rules = json.loads((place / "settings.json").read_text("utf-8"))["permissions"]
                    self.assertIn("command(*)", rules["deny"])
                    self.assertIn(f"write_file({self.root / '.git'})", rules["deny"])
                    self.assertTrue(all(str(self.root) in rule for rule in rules["allow"]))


for name in [name for name in dir(McpBase) if name.startswith("test_")]:
    setattr(Writing, name, None)  # The inherited tests already run in their own module.
del McpBase
