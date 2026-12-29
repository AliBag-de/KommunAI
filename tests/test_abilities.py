import json
from pathlib import Path
import unittest
from unittest.mock import patch
import wave

from kommunai import abilities, background
from kommunai.drivers.base import AgentAnswer, CliDriver
from kommunai.types import ProcessResult
from tests.support import git
from tests.test_core import BRIEF
from tests.test_mcp import Mcp as McpBase


class Listener(CliDriver):
    """Stands in for an agent; `answer` gets the folder and the check tones."""

    def __init__(self, answer, locality="cloud", reason="COMPLETED"):
        self.answer, self.locality, self.reason, self.prompts = answer, locality, reason, []

    def _run(self, prompts, model, repo, timeout_sec, cancel_event=None, on_start=None):
        self.prompts += prompts
        self.seen = sorted(path.name for path in repo.iterdir())
        self.text = self.answer(repo) if callable(self.answer) else self.answer
        return ProcessResult(0, "", "", 1, False, self.reason, True), False

    def parse_output(self, result):
        return AgentAnswer(text=self.text)


class Abilities(McpBase):
    def setUp(self):
        super().setUp()
        self.jobs = []
        self.server._start_job = lambda root, log, *command: self.jobs.append(command)
        self.sql_write("UPDATE agents SET allowed = 1, write_block_status = 'VERIFIED'")
        self.sql_write("UPDATE agents SET configured_model = 'Gemini Neon (High)' WHERE agent_id = 'agy'")
        (self.root / "bell.wav").write_bytes(b"RIFF-bell")

    def sql_write(self, statement):
        import sqlite3
        conn = sqlite3.connect(self.root / "coordination" / "state.db")
        with conn:
            conn.execute(statement)
        conn.close()

    def ask(self, ability="hear", files=("bell.wav",), error=False, **kwargs):
        return self.tool("ask_agent", ability=ability, instructions="Is it pleasant?", files=list(files), error=error, **kwargs)

    def work(self, job, driver):
        with patch.object(abilities, "_write_check", return_value=("rising", "noise")):
            return abilities.run_work(self.root, job, driver)

    def test_hearing_goes_to_the_agent_that_hears(self):
        shown = {agent["agent_id"]: agent["abilities"] for agent in self.tool("status")["agents"]}
        self.assertEqual((shown["agy"], "hear" in shown["claude"], "hear" in shown["codex"]), (["hear", "see"], False, False))
        sent = self.ask()
        self.assertEqual((sent["agent"], self.jobs), ("agy", [("work", sent["job"])]))
        driver = Listener("**CHECK: rising, then noise**\nIt sounds warm.")
        self.assertEqual(self.work(sent["job"], driver)["state"], "DONE")
        self.assertEqual(driver.seen, ["01-bell.wav"])  # Only copies, nothing else of the project.
        done = self.tool("wait_answer", job=sent["job"])
        self.assertEqual((done["state"], done["answer"]), ("DONE", "It sounds warm."))
        self.assertEqual(git(self.root, "status", "--porcelain", "--", "coordination/work"), "")

    def test_an_agent_that_did_not_hear_is_not_believed(self):
        for text in ("CHECK: noise rising\nWarm.", "CHECK: rising\nnoise\nWarm.", "It sounds warm.", "CANNOT: no audio", "",
                     "CHECK: rising noise", "CHECK: rising noise\nCANNOT open bell.wav"):
            with self.subTest(text):
                job = self.ask()["job"]
                self.assertEqual(self.work(job, Listener(text))["state"], "FAILED")
                failed = self.tool("wait_answer", job=job)
                self.assertNotIn("answer", failed)
                self.assertTrue(failed["error"])
        job = self.ask()["job"]
        self.assertEqual(self.work(job, Listener("CHECK: rising noise\nWarm.", reason="TIMEOUT"))["state"], "FAILED")

    def test_one_wrong_check_is_repeated(self):
        answers = iter(["CHECK: rising falling\nGuess.", "CHECK: rising noise\nWarm."])
        job = self.work(self.ask()["job"], Listener(lambda folder: next(answers)))
        self.assertEqual((job["state"], job["answer"]), ("DONE", "Warm."))

    def test_a_skipped_file_was_not_heard(self):
        (self.root / "horn.wav").write_bytes(b"RIFF-horn")
        files = ("bell.wav", "horn.wav")
        job = self.work(self.ask(files=files)["job"], Listener("CHECK: rising noise\n01-bell.wav is warm."))
        self.assertEqual(job["state"], "FAILED")
        self.assertIn("02-horn.wav", job["error"])
        full = Listener("CHECK: rising noise\n01-Bell.wav is warm, 02-horn.wav is loud.")
        self.assertEqual(self.work(self.ask(files=files)["job"], full)["state"], "DONE")

        (self.root / "en").mkdir()
        (self.root / "en" / "Bell.wav").write_bytes(b"RIFF-english")
        for text, state in (("01-bell.wav is warm.", "FAILED"), ("bell.wav is warm.", "FAILED"), ("01-bell.wav is warm, 02-bell.wav too.", "DONE")):
            job = self.ask(files=("bell.wav", "en/Bell.wav"))["job"]
            self.assertEqual(self.work(job, Listener("CHECK: rising noise\n" + text))["state"], state)

    def test_check_sounds(self):
        path = self.root / "check.wav"
        for _ in range(4):
            self.assertLessEqual(set(abilities._write_check(path)), set(abilities._CHECK_SOUNDS))
        with wave.open(str(path)) as sound:
            self.assertEqual(sound.getnframes(), 16_000 // 4 + 2 * 3 * 16_000)

    def test_nobody_able(self):
        self.assertIn("agy: cannot", self.with_agy("configured_model = 'Claude Opus 5.5'"))
        self.assertIn("agy: not allowed", self.with_agy("allowed = 0"))
        self.assertIn("agy: not checked", self.with_agy("write_block_status = 'UNVERIFIED', write_block_override = 0"))
        self.assertIn("codex: cannot", self.ask(agent="codex", error=True)["error"])
        self.sql_write("UPDATE project_config SET value = '1' WHERE key = 'require_local'")
        self.assertIn("local only", self.ask(error=True)["error"])
        self.assertEqual(self.jobs, [])

    def with_agy(self, change):
        row = self.sql("SELECT configured_model, allowed, write_block_status, write_block_override FROM agents WHERE agent_id = 'agy'")[0]
        self.sql_write(f"UPDATE agents SET {change} WHERE agent_id = 'agy'")
        error = self.ask(error=True)["error"]
        self.sql_write(
            "UPDATE agents SET configured_model = '{}', allowed = {}, write_block_status = '{}', write_block_override = {} "
            "WHERE agent_id = 'agy'".format(*tuple(row)))
        return error

    def test_permission_taken_back_before_the_start(self):
        job = self.ask()["job"]
        self.sql_write("UPDATE agents SET allowed = 0 WHERE agent_id = 'agy'")
        driver = Listener("CHECK: rising noise\nWarm.")
        self.assertEqual((self.work(job, driver)["state"], driver.prompts), ("FAILED", []))

    def test_permission_taken_back_before_the_second_try(self):
        def answer(folder):
            self.sql_write("UPDATE agents SET allowed = 0 WHERE agent_id = 'agy'")
            return "CHECK: noise noise\nGuess."

        driver = Listener(answer)
        job = self.work(self.ask()["job"], driver)
        self.assertEqual((job["state"], len(driver.prompts)), ("FAILED", 1))

    def test_changed_copy_or_other_place_is_refused(self):
        job = self.ask()["job"]
        (self.root / "coordination" / "work" / job / "in" / "01-bell.wav").write_bytes(b"other")
        driver = Listener("CHECK: rising noise\nWarm.")
        self.assertIn("changed", self.work(job, driver)["error"])
        elsewhere = Listener("CHECK: rising noise\nWarm.", locality="local")
        self.assertIn("does not run", self.work(self.ask()["job"], elsewhere)["error"])
        self.assertEqual(driver.prompts + elsewhere.prompts, [])

    def test_work_runs_once_and_not_from_an_agent(self):
        job = self.ask()["job"]
        with background.exclusive(self.root / "coordination" / "work" / job / "job"), self.assertRaises(abilities.WorkError):
            self.work(job, Listener("CHECK: rising noise\nWarm."))
        with patch.dict("os.environ", KOMMUNAI_SPAWNED="1"), self.assertRaises(abilities.WorkError):
            self.work(job, Listener("CHECK: rising noise\nWarm."))

    def test_refused_files(self):
        (self.root / "secret.env").write_text("x", encoding="utf-8")
        outside = self.root.parent / "outside.wav"
        outside.write_bytes(b"x")
        self.addCleanup(outside.unlink)
        for files in (["secret.env"], ["../outside.wav"], [str(outside)], ["missing.wav"], []):
            with self.subTest(files):
                self.ask(files=files, error=True)
        self.tool("wait_answer", job="../../x", error=True)
        self.ask(ability="smell", error=True)
        self.assertEqual(self.jobs, [])

    def test_pictures_come_back(self):
        sent = self.ask("make_image", files=())
        self.assertEqual(sent["agent"], "codex")

        def draw(folder: Path):
            (folder / "icon.png").write_bytes(b"\x89PNG\r\n\x1a\nrest")
            (folder / "empty.png").write_bytes(b"")
            (folder / "script.py").write_text("x", encoding="utf-8")
            return "Saved."

        self.work(sent["job"], Listener(draw))
        made = self.tool("wait_answer", job=sent["job"])["made"]
        self.assertEqual([(Path(path).name, Path(path).read_bytes()) for path in made], [("icon.png", b"\x89PNG\r\n\x1a\nrest")])
        job = self.ask("make_image", files=())["job"]
        self.assertIn("No picture", self.work(job, Listener("Saved."))["error"])

    def test_drawing_agent_writes_only_in_its_folder(self):
        with patch("kommunai.drivers.agents.resolve_command", return_value=["codex"]):
            argv = abilities._driver("codex", "make_image").build_launch(["p"], "m", self.root, self.root).argv
            looking = abilities._driver("codex", "see").build_launch(["p"], "m", self.root, self.root).argv
        self.assertEqual(argv[argv.index("--sandbox") + 1], "workspace-write")
        self.assertEqual(looking[looking.index("--sandbox") + 1], "read-only")
        self.assertIn("--skip-git-repo-check", looking)
        self.assertEqual(argv[-1], "-")

    def test_a_dead_work_is_reported(self):
        job = self.ask()["job"]
        self.assertEqual(self.tool("wait_answer", job=job)["state"], "FAILED")
        with patch.object(background, "job_alive", return_value=True):
            self.assertEqual(self.tool("wait_answer", job=job)["state"], "RUNNING")

    def test_unheard_sounds_do_not_reach_the_user_silently(self):
        self.create()
        self.tool("start_writing", task_id="T", agent="codex")
        git(self.root, "add", "bell.wav")
        git(self.root, "commit", "-qm", "sound")
        sha = git(self.root, "rev-parse", "HEAD")
        self.submit(1, sha)
        self.check(self.review())
        hand_over = dict(task_id="T", agent="codex", round=1, commit=sha, summary="done")
        self.assertEqual(self.tool("submit_to_user", error=True, **hand_over, **BRIEF)["not_heard"], ["bell.wav"])

        job = self.ask()["job"]
        self.work(job, Listener("CANNOT"))
        self.assertEqual(abilities.unheard_sounds(self.root, "T", sha), ["bell.wav"])
        self.work(self.ask()["job"], Listener("CHECK: rising noise\nWarm."))
        self.assertEqual(abilities.unheard_sounds(self.root, "T", sha), [])
        (self.root / "bell.wav").write_bytes(b"RIFF-other")
        git(self.root, "commit", "-qam", "changed")
        changed = git(self.root, "rev-parse", "HEAD")
        self.assertEqual(abilities.unheard_sounds(self.root, "T", changed), ["bell.wav"])
        self.tool("submit_to_user", **hand_over, **BRIEF)

    def test_reason_reaches_the_user(self):
        self.create()
        self.tool("start_writing", task_id="T", agent="codex")
        git(self.root, "add", "bell.wav")
        git(self.root, "commit", "-qm", "sound")
        sha = git(self.root, "rev-parse", "HEAD")
        self.submit(1, sha)
        self.check(self.review())
        self.tool("submit_to_user", task_id="T", agent="codex", round=1, commit=sha, summary="done", **{**BRIEF, "not_tested": ""}, not_heard_reason="agy is off", error=True)
        self.tool("submit_to_user", task_id="T", agent="codex", round=1, commit=sha, summary="done", **BRIEF, not_heard_reason="agy is off")
        told = json.dumps([tuple(row) for row in self.sql("SELECT * FROM audit_log")] + [tuple(row) for row in self.sql("SELECT * FROM notifications")])
        self.assertIn("agy is off", told)


for name in [name for name in dir(Abilities) if name.startswith("test_") and name not in vars(Abilities)]:
    setattr(Abilities, name, None)  # The inherited tests already run in their own module.
del McpBase

if __name__ == "__main__":
    unittest.main()
