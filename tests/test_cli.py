import json
import os
import subprocess
import sys
from pathlib import Path

from tests.support import Repo


class CommandLine(Repo):
    def invoke(self, *args, expected=0, spawned=False):
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
        if spawned:
            env["KOMMUNAI_SPAWNED"] = "1"
        result = subprocess.run(
            [sys.executable, "-B", "-m", "kommunai", "--root", str(self.root), "--json", *args],
            env=env, capture_output=True, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL)
        self.assertEqual(result.returncode, expected, result.stderr)
        line, = result.stdout.decode("utf-8").splitlines()
        envelope = json.loads(line)
        self.assertEqual((envelope["exit_code"], envelope["ok"], envelope["command"]),
                         (expected, expected == 0, args[0]))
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
        data = path.read_text("utf-8")
        self.assertIn("existing", data)
        self.assertEqual(data.count("coordination/RULES.md"), 1)
        self.assertEqual(self.one("PRAGMA journal_mode"), ("wal",))
        self.assertEqual(self.invoke("status")["data"]["tasks"], [])
