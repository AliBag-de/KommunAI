import json
import os
import shutil
import tempfile
from pathlib import Path
from unittest.mock import patch

from kommunai import background, cli, panel, setup
from kommunai.core import KommunEngine
from kommunai.panel_actions import PanelActions, check_log
from tests.support import MODELS, FakeDriver
from tests.test_core import Contract as CoreContract


class Setup(CoreContract):
    """Starts in a Git project without coordination/."""

    def setUp(self):
        super().setUp()
        shutil.rmtree(self.coord)
        self.drivers = {agent: FakeDriver(agent) for agent in MODELS}
        for driver in self.drivers.values():
            driver.write_block = "VERIFIED"
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, KOMMUNAI_HOME=home))
        self.enterContext(patch.object(setup, "_installed", lambda agent: agent != "agy"))
        self.memory = Path(home) / "models.json"
        self.asked = []
        self.said = []

    def run_setup(self, *args, answer=lambda: True, **options):
        engine = KommunEngine(self.root, drivers=self.drivers, confirm_fn=lambda text: self.asked.append(text) or answer())
        return setup.run_setup(engine, *args, say=self.said.append, **options)

    def agents(self):
        return {row[0]: row[1:] for row in self.sql(
            "SELECT agent_id, configured_model, write_block_status FROM agents WHERE allowed = 1")}

    def test_one_answer_prepares_a_new_project(self):
        self.check(self.run_setup(answer=lambda: False), 6)
        self.assertFalse(self.coord.exists())
        self.assertFalse(self.memory.exists())
        self.asked.clear()
        self.check(self.run_setup())
        expected = {agent: setup.SUGGESTED_MODELS[agent] for agent in ("claude", "codex", "dsh")}
        self.assertEqual(self.agents(), {agent: (model, "VERIFIED") for agent, model in expected.items()})
        shown, = self.asked
        for agent, model in expected.items():
            self.assertIn(f"{agent}: {model} (cloud)", shown)
        self.assertIn("allow these agents", shown)
        self.assertEqual([len(self.drivers[agent].checks) for agent in MODELS], [int(agent in expected) for agent in MODELS])
        self.assertEqual(json.loads(self.memory.read_text("utf-8")), expected)
        self.assertEqual(self.one("SELECT command, actor FROM audit_log"), ("setup", "user"))
        again = self.run_setup()
        self.check(again)
        self.assertEqual(again.stdout_line, "SETUP_READY agents=claude,codex,dsh")
        self.assertEqual(len(self.asked), 1)

    def test_only_gaps_are_filled(self):
        self.check(self.run_setup(["claude"], {"claude": "mine"}))
        self.assertEqual(self.agents(), {"claude": ("mine", "VERIFIED")})
        self.check(self.run_setup(["codex"]))
        self.assertEqual(self.agents(), {"claude": ("mine", "VERIFIED"), "codex": (setup.SUGGESTED_MODELS["codex"], "VERIFIED")})
        self.assertEqual(len(self.drivers["claude"].checks), 1)
        self.check(self.run_setup(models={"codex": "other"}))
        self.assertEqual(self.agents()["codex"], ("other", "VERIFIED"))
        self.assertEqual(self.agents()["claude"], ("mine", "VERIFIED"))
        shutil.rmtree(self.coord)
        self.check(self.run_setup())
        self.assertEqual(self.agents(), {"claude": ("mine", "VERIFIED"), "codex": ("other", "VERIFIED")})

    def test_one_failing_agent_does_not_stop_the_others(self):
        self.drivers["codex"].write_block = "BREACHED"
        self.drivers["dsh"].write_block = "UNVERIFIED"
        result = self.run_setup()
        self.check(result, 6)
        self.assertEqual(result.data["not_ready"], ["codex", "dsh"])
        self.assertEqual({agent: row[1] for agent, row in self.agents().items()},
                         {"claude": "VERIFIED", "codex": "BREACHED", "dsh": "UNVERIFIED"})
        self.drivers["codex"].write_block = "UNVERIFIED"
        self.check(self.run_setup(models={"codex": "new"}), 6)
        self.assertEqual(self.agents()["codex"], ("new", "BREACHED"))

    def test_refused_without_a_question(self):
        for args, code in (((["gemini"],), 2), ((["nobody"],), 4), ((None, {"claude": "two\nlines"}), 2), ((None, {"claude": "x" * 301}), 2)):
            with self.subTest(args=str(args)[:60]):
                self.check(self.run_setup(*args), code)
        with patch.dict(os.environ, KOMMUNAI_SPAWNED="1"):
            self.check(self.run_setup(), 6)
        (self.root / ".git").rename(self.root / "git-away")
        self.check(self.run_setup(), 4)
        (self.root / ".git").write_text("gitdir: nowhere", encoding="utf-8")
        self.check(self.run_setup(), 4)
        (self.root / ".git").unlink()
        (self.root / "git-away").rename(self.root / ".git")
        inside = self.root / "inside"
        (inside / ".git").mkdir(parents=True)
        self.check(setup.run_setup(KommunEngine(inside, drivers=self.drivers, confirm_fn=self.fail)), 4)
        self.assertFalse(self.coord.exists())
        self.check(self.engine().init_project(["claude"], require_local=True))
        self.check(self.run_setup(), 6)
        self.assertEqual(self.agents(), {"claude": ("unknown", "UNVERIFIED")})
        self.assertEqual(self.asked, [])

    def test_change_during_the_question(self):
        def initialized():
            self.check(self.engine().init_project(["gemini"]))
            return True

        def configured():
            self.sql("UPDATE agents SET configured_model = 'theirs' WHERE agent_id = 'gemini'")
            return True

        def plain():
            self.check(self.engine().init_project())
            return True

        self.check(self.run_setup(answer=plain), 5)
        self.assertEqual(self.agents(), {})
        shutil.rmtree(self.coord)
        self.check(self.run_setup(answer=initialized), 5)
        self.assertEqual(self.agents(), {"gemini": ("unknown", "UNVERIFIED")})
        self.check(self.run_setup(models={"gemini": "ours"}, answer=configured), 5)
        self.assertEqual(self.agents(), {"gemini": ("theirs", "UNVERIFIED")})
        self.assertFalse(self.memory.exists())

    def test_agent_without_a_known_model(self):
        self.check(self.engine().init_project(["claude", "gemini"]))
        result = self.run_setup()
        self.check(result, 6)
        self.assertEqual(result.data["not_ready"], ["gemini"])
        self.assertIn("--model gemini=", result.error)
        self.assertEqual(self.agents(), {"claude": (setup.SUGGESTED_MODELS["claude"], "VERIFIED"), "gemini": ("unknown", "UNVERIFIED")})
        self.check(self.run_setup(), 2)
        self.check(self.run_setup(models={"gemini": "g"}))
        self.assertEqual(self.agents()["gemini"], ("g", "VERIFIED"))

    def test_remembered_agent_that_is_gone(self):
        setup.remember_models({"agy": "old"})
        self.check(self.run_setup())
        self.assertEqual(set(self.agents()), {"claude", "codex", "dsh"})

    def test_permission_taken_away_during_the_check(self):
        self.drivers["codex"].check_hook = lambda _: self.check(self.engine().agents_allow(["claude"]))
        result = self.run_setup(["claude", "codex"])
        self.check(result, 6)
        self.assertEqual(result.data["not_ready"], ["codex"])
        self.drivers["codex"].check_hook = lambda _: self.check(self.engine().agents_allow(["codex"], require_local=True))
        result = self.run_setup(["codex"], {"codex": "again"})
        self.check(result, 6)
        self.assertEqual(result.data["not_ready"], ["codex"])

    def test_ended_exception_is_shown(self):
        self.check(self.engine().init_project(["claude"]))
        self.check(self.engine().agents_allow(["claude"], allow_unverified_write_block=True, reason="x"))
        self.check(self.run_setup())
        self.assertIn("exception ends", self.asked[0])

    def test_damaged_memory_is_ignored(self):
        for text in ("{", "[]", '{"claude": 1, "codex": "a\\nb", "x": "y", "dsh": "fine"}'):
            self.memory.write_text(text, encoding="utf-8")
            self.assertEqual(setup.remembered_models(), {"dsh": "fine"} if "fine" in text else {})

    def test_command_line(self):
        with patch.object(cli, "run_setup") as run, patch.object(cli, "_emit_result", return_value=0):
            cli.main(["--root", str(self.root), "setup", "--agents", "agy,dsh", "--model", "agy=Gemini Neon (High)", "--model", "dsh=a=b"])
            self.assertEqual(run.call_args.kwargs["agents"], ["agy", "dsh"])
            self.assertEqual(run.call_args.kwargs["models"], {"agy": "Gemini Neon (High)", "dsh": "a=b"})
            run.reset_mock()
            cli.main(["--root", str(self.root), "setup", "--model", "agy"])
            run.assert_not_called()

    def test_panel(self):
        jobs, dialogs = [], []
        answers = iter((False, True))

        def ask(title, text):
            dialogs.append(text)
            return next(answers)

        actions = PanelActions(
            self.root, ask, lambda root, **options: KommunEngine(root, drivers=self.drivers, **options),
            lambda *job: jobs.append(job),
        )
        request = {"action": "setup", "lang": "tr"}
        self.assertEqual(actions.run(request)["code"], "DECLINED")
        self.assertFalse(self.coord.exists())
        self.assertTrue(actions.run(request)["ok"])
        self.assertIn(str(self.root), dialogs[-1])
        self.assertIn(f"codex: {setup.SUGGESTED_MODELS['codex']} (bulut)", dialogs[-1])
        self.assertEqual([job[2:] for job in jobs], [("check", "--generation", "2", "--", agent) for agent in ("claude", "codex", "dsh")])

        def decisions():
            return panel.read_panel_state(self.db)["pending_decisions"]

        card, = decisions()
        self.assertEqual((card["kind"], card["agents"]), ("setup", ["claude", "codex", "dsh"]))
        log = check_log(self.root, "codex")
        self.addCleanup(lambda: [path.unlink(missing_ok=True) for agent in setup.SUGGESTED_MODELS
                                 for path in (check_log(self.root, agent).with_suffix(end) for end in (".pid", ".lock"))])
        background.record_job(log, os.getpid())
        self.assertEqual(decisions(), [])
        log.with_suffix(".pid").unlink()
        self.sql("UPDATE agents SET write_block_status = 'VERIFIED'")
        self.assertEqual(decisions(), [])
        self.assertTrue(actions.run(request)["ok"])
        self.assertEqual((len(dialogs), len(jobs)), (2, 3))
        self.sql("UPDATE agents SET allowed = 0")
        self.assertEqual(decisions()[0]["agents"], [])

    def test_first_start_of_the_panel(self):
        def prepare(actions, request):
            self.assertEqual(request["action"], "setup")
            self.check(self.engine().init_project())
            return {"ok": True, "code": "EXIT_OK", "error": None}

        with patch.object(PanelActions, "run", lambda *_: {"ok": False, "code": "DECLINED", "error": "Not approved."}), \
                patch.object(panel, "create_server") as create:
            self.assertEqual(panel.main(["--root", str(self.root), "--no-browser"]), 3)
            create.assert_not_called()
        with patch.object(PanelActions, "run", prepare), patch.object(panel, "create_server") as create:
            self.assertEqual(panel.main(["--root", str(self.root), "--no-browser"]), 0)
            create.assert_called_once()


# The contract tests themselves run in test_core.
for _name in dir(CoreContract):
    if _name.startswith("test_"):
        setattr(Setup, _name, None)
del CoreContract
