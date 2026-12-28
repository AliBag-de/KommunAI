"""I06: old projects keep working, move to the new layout and back."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOME = Path(__file__).resolve().parents[1]
OLD = HOME / "legacy/pair-work-v1/scripts/pair.sh"


def find_sh() -> str:
    exec_path = subprocess.run(["git", "--exec-path"], capture_output=True, text=True, check=True).stdout.strip()
    return next(str(p / "bin/sh.exe") for p in Path(exec_path).parents if (p / "bin/sh.exe").is_file())


class LegacyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="I06 test ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.coord = self.root / "coordination"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "KOMMUNAI_"))}
        self.env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + self.env["PATH"]
        self.env.update(PYTHONDONTWRITEBYTECODE="1", PAIR_CODEX="", PYTHONIOENCODING="utf-8")
        self.sh = find_sh()
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True, env=self.env)
        self.run_script(OLD, "init")
        self.run_script("coordination/pair.sh", "new", "OLD-1", "Old task")
        self.task = self.coord / "tasks/OLD-1.md"

    def run_script(self, script, *args, code=0):
        done = subprocess.run([self.sh, Path(script).as_posix(), *args], cwd=self.root, env=self.env,
                              capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return done.stdout + done.stderr

    def new(self, *args, code=0):
        return self.run_script(HOME / "scripts/pair.sh", *args, code=code)

    def roll_back(self, code=0):
        done = subprocess.run([sys.executable, "-B", str(HOME / "legacy/rollback.py"), str(self.root)],
                              env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return done.stdout + done.stderr

    def close_and_migrate(self):
        self.task.write_bytes(self.task.read_bytes().replace(b"Status: Open", b"Status: Closed"))
        self.new("init", "--migrate-v1")

    def test_old_project_works_unchanged(self):
        before = self.task.read_bytes()
        self.assertIn("OLD-1 | turn: Claude | Open", self.new("status"))
        self.assertIn("LOCK_OK", self.new("lock", "claude", "OLD-1"))
        self.new("init", "--migrate-v1", code=5)  # Locked.
        self.assertIn("UNLOCKED", self.new("unlock", "claude", "OLD-1"))
        self.new("init", "--migrate-v1", code=5)  # Open task.
        self.new("init", code=5)
        self.assertEqual(self.task.read_bytes(), before)
        self.assertFalse((self.coord / "state.db").exists())

    def test_there_and_back(self):
        self.close_and_migrate()
        closed = self.task.read_bytes()
        self.assertIn("lock=free", self.new("status"))
        self.env["PYTHONPATH"] = str(HOME / "src")  # The project's own script needs kommunai installed.
        self.assertIn("lock=free", self.run_script("coordination/pair.sh", "status"))
        self.assertIn("ROLLED_BACK", self.roll_back())
        self.assertEqual((self.coord / "pair.sh").read_bytes(), OLD.read_bytes())
        self.assertEqual(self.task.read_bytes(), closed)
        self.assertEqual(len(list(self.coord.glob("v2-backup-*/state.db"))), 1)
        self.assertIn("LOCK_OK", self.new("lock", "claude", "OLD-1"))
        self.new("unlock", "claude", "OLD-1")
        self.new("init", "--migrate-v1")  # A second move works too.
        self.assertIn("lock=free", self.new("status"))

    def test_rollback_refuses_unfinished_work(self):
        import sqlite3
        self.close_and_migrate()
        db = sqlite3.connect(self.coord / "state.db")
        self.addCleanup(db.close)
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute("PRAGMA ignore_check_constraints=ON")
        columns = [(r[1], r[2], r[3], r[4]) for r in db.execute("PRAGMA table_info(tasks)")]
        values = {n: ("0" if "INT" in t else "x") for n, t, notnull, default in columns if notnull and default is None}
        values.update(task_id="NEW-1", status="OPEN")
        db.execute(f"INSERT INTO tasks ({','.join(values)}) VALUES ({','.join('?' * len(values))})", list(values.values()))
        db.commit()
        self.assertIn("not closed", self.roll_back(code=1))
        db.execute("UPDATE tasks SET status='CLOSED'")
        db.commit()
        db.execute("BEGIN")
        db.execute("SELECT * FROM tasks").fetchall()
        self.assertIn("in use", self.roll_back(code=1))  # Another program has it open.
        self.assertTrue((self.coord / "state.db").exists())
        self.assertFalse(list(self.coord.glob("v2-backup-*")))
        db.close()
        (self.coord / "tasks/NEW-1.md").write_text("view", "utf-8")
        self.roll_back()
        self.assertNotIn("NEW-1", self.new("status"))

    def test_project_without_old_layout_is_left_alone(self):
        self.close_and_migrate()
        (self.coord / "TEMPLATE.md").unlink()
        self.assertIn("never used", self.roll_back(code=1))
        self.assertTrue((self.coord / "state.db").exists())


if __name__ == "__main__":
    unittest.main()
