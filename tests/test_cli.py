import io
import json
import runpy
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch
import os
import subprocess
import sys
from pathlib import Path

from tests.support import Repo


def cli_env():
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
    env.pop("KOMMUNAI_SPAWNED", None)
    return env


class CommandLine(Repo):
    def invoke(self, *args, expected=0, spawned=False):
        env = cli_env()
        if spawned:
            env["KOMMUNAI_SPAWNED"] = "1"
        argv = ["kommunai", "--root", str(self.root), "--json", *args]
        if args[:2] == ("agents", "allow") or args == ("init",):
            # Console absence must be tested in a real windowless process.
            result = subprocess.run(
                [sys.executable, "-B", "-m", *argv], env=env, capture_output=True,
                timeout=15, creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.DEVNULL)
            self.assertEqual(result.returncode, expected, result.stderr)
            line, = result.stdout.decode("utf-8").splitlines()
        else:
            with (patch.object(sys, "argv", argv), patch.dict(os.environ, env, clear=True),
                  redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err,
                  self.assertRaises(SystemExit) as exit_info):
                runpy.run_module("kommunai", run_name="__main__")
            self.assertEqual(exit_info.exception.code, expected, err.getvalue())
            line, = out.getvalue().splitlines()
        envelope = json.loads(line)
        self.assertEqual((envelope["exit_code"], envelope["ok"], envelope["command"]),
                         (expected, expected == 0, args[0]))
        codes = {0: "OK", 2: "USAGE", 3: "NOT_INITIALIZED", 4: "NOT_FOUND",
                 5: "CONFLICT", 6: "PERMISSION_DENIED", 9: "TIMEOUT"}
        self.assertEqual(envelope["code"], "EXIT_" + codes[expected])
        self.assertIsInstance(envelope["data"], dict)
        if expected:
            self.assertTrue(envelope["error"].strip())
        return envelope

    def test_console_and_spawn_guard(self):
        self.invoke("init", expected=6, spawned=True)
        self.assertFalse(self.db.exists())
        self.invoke("init")
        self.invoke("agents", "allow", "codex", expected=6)
        self.assertEqual(self.one("SELECT sum(allowed) FROM agents"), (0,))

    def test_crlf_and_idempotency(self):
        path = self.root / "AGENTS.md"
        path.write_bytes(b"existing\r\n")
        self.invoke("init")
        self.invoke("init")
        for file in (path, self.root / "GEMINI.md", self.root / "CLAUDE.md", self.coord / "RULES.md"):
            raw = file.read_bytes()
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
            self.assertNotIn(b"\r", raw)
            raw.decode("utf-8")
        data = path.read_text("utf-8")
        self.assertIn("existing", data)
        self.assertEqual(data.count("coordination/RULES.md"), 1)
        self.assertEqual(self.one("PRAGMA journal_mode"), ("wal",))
        self.assertEqual(self.invoke("status")["data"]["tasks"], [])

    def test_errors(self):
        self.invoke("status", expected=3)
        result = subprocess.run([sys.executable, "-B", "-m", "kommunai", "--root", str(self.root), "status"],
                                env=cli_env(), capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 3)
        self.assertRegex(result.stderr.decode().strip(), r"^ERROR \[EXIT_NOT_INITIALIZED\]: .+$")
        self.invoke("init")
        self.invoke("status", "missing", expected=4)
        self.invoke("wait", "T", "--for", "writer", expected=2)
        self.invoke("init", "--require-local", expected=5)

    def test_spawned(self):
        self.invoke("init")
        self.invoke("status", spawned=True)
        self.invoke("wait", "T", "--for", "user", spawned=True, expected=4)
        for command in ("agents list", "new T --title Test --spec AGENTS.md --writer codex --reviewers claude",
                        "lock codex T", "unlock codex T", "review T", "reconcile",
                        "pass T --from codex --to-review --expected-round 1 --commit " + self.sha + " --summary ok",
                        "close T --reason end", "reopen T --reason again", "reassign T --writer gemini --reason swap"):
            with self.subTest(command=command):
                self.invoke(*command.split(), spawned=True, expected=6)
        self.assertFalse(self.sql("SELECT * FROM tasks"))

    def test_migration(self):
        from kommunai.core import KommunEngine
        (self.coord / "tasks").mkdir(parents=True)
        task = self.coord / "tasks/T.md"
        rules = self.coord / "RULES.md"
        pair = self.coord / "pair.sh"
        ignore = self.coord / ".gitignore"
        rules.write_bytes(b"custom\n")
        pair.write_bytes(b"old\n")
        ignore.write_bytes(b"custom\n")
        task.write_bytes(b"Status: Closed\n")
        self.invoke("init", expected=5)
        lock = self.coord / ".lock"
        lock.touch()
        self.invoke("init", "--migrate-v1", expected=5)
        lock.unlink()
        task.write_bytes(b"Status: Open\n")
        self.invoke("init", "--migrate-v1", expected=5)
        self.assertFalse(self.db.exists())
        self.assertEqual(pair.read_bytes(), b"old\n")
        task.write_bytes(b"Status: Closed\n")
        self.assertTrue(self.invoke("init", "--migrate-v1")["data"]["migrated_v1"])
        self.assertIn("kommunai", pair.read_text("utf8"))
        self.assertEqual(rules.read_bytes(), b"custom\n")
        lines = ignore.read_text("utf8").splitlines()
        for line in ("custom", "state.db", "state.db-wal", "state.db-shm", "worktrees/"):
            self.assertEqual(lines.count(line), 1)
        engine = KommunEngine(self.root, confirm_fn=lambda _: True)
        self.assertEqual(engine.agents_allow(["codex", "claude"]).exit_code, 0)
        self.assertEqual(engine.new_task("T", "collision", "AGENTS.md", "codex", ["claude"]).exit_code, 5)
        self.assertEqual(task.read_bytes(), b"Status: Closed\n")
        self.assertFalse(self.sql("SELECT * FROM tasks"))
